"""FIN-04B-R2: o pagamento projetado da prévia não pode colidir com um pagamento existente.

``calculations.construir_indice`` agrega pagamentos por id com ``setdefault``: se o id provisório da análise já existir no
Ledger, o pagamento projetado é descartado na agregação e o saldo projetado fica igual ao original, escondendo o saldo
negativo intermediário. Só dados sintéticos. Os ids abaixo são os que os serviços reservavam à simulação antes da correção.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_movimentacoes import HOJE, Cenario
from tests import test_pagamentos_funcionarios as pf

ID_RESERVADO_FORNECEDOR = "00000000-0000-4000-8000-000000000004"
ID_RESERVADO_FUNCIONARIO = "00000000-0000-4000-8000-000000000005"


def _ids_de_pagamentos(repo):
    return {p.id for p in repo.carregar().ledger.pagamentos}


# ================================================================== fornecedor
@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "r2.sqlite", data_corte=None, relogio=relogio) as r:
        yield Cenario(r)


def _semear_pagamento(cen, pid, valor, dia):
    """Pagamento legítimo (passa por ``validate_ledger`` em ``executar``) com um id escolhido."""
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 2))
    cen.semear(lambda l: replace(l, pagamentos=l.pagamentos + (domain.Pagamento(
        id=pid, obrigacao_id=oid, data=dia, conta_id=cen.conta, meio_id=cen.pix, valor=Decimal(valor)),)))


def _cenario_fornecedor(cen, ids_existentes):
    """Caixa 100,00. Pagamentos existentes (40,00 no total) em 10/11 com os ids dados; entrada de 30,00 em 25/11.
    Novo pagamento de 80,00 em 05/11: 05/11 = 20,00; 10/11 = -20,00 (intermediária); hoje = 10,00."""
    parte = Decimal("40.00") / len(ids_existentes)
    for pid in ids_existentes:
        _semear_pagamento(cen, pid, parte, date(2026, 11, 10))
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 25),
                              valor_centavos=3_000, descricao="Venda")
    domain.validate_ledger(cen.repo.carregar().ledger)                                # 1: cenário legítimo do domínio
    assert cen.saldo(date(2026, 11, 10)) == Decimal("60.00")                          # 2: o existente é considerado
    return cen.obrigacao(20_000, origem=date(2026, 11, 3))


def _verificar_fornecedor(cen, oid):
    antes_ids = _ids_de_pagamentos(cen.repo)
    previa = cen.previa(oid, 8_000, data=date(2026, 11, 5))
    c = previa.contas[0]
    # 3 e 4: o projetado também é considerado e coincide com o cálculo oficial esperado
    assert (c.data_antes, c.data_depois, c.hoje_antes, c.hoje_depois) == (10_000, 2_000, 9_000, 1_000)
    # 5 e 6: o negativo só intermediário não é ocultado e a confirmação é exigida
    assert (c.pior_data, c.pior_antes, c.pior_depois) == (date(2026, 11, 10), 6_000, -2_000)
    assert previa.exige_confirmacao and previa.token_confirmacao
    # 7: sem confirmação, recusa sem escrita
    marcas = cen.marcas()
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida, match="confirmacao explicita"):
        cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa)
    assert cen.marcas() == marcas
    # 8 e 9: confirmada, preserva os originais e grava só o id derivado da operação
    n = cen.novo()
    res = cen.svc.pagar_obrigacao(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    depois = cen.repo.carregar().ledger
    assert _ids_de_pagamentos(cen.repo) == antes_ids | {res.dados["pagamento_id"]}
    assert all(p in depois.pagamentos for p in marcas[2].pagamentos)
    assert cen.saldo(date(2026, 11, 10)) == Decimal("-20.00") and cen.saldo() == Decimal("10.00")
    assert cen.svc.pagar_obrigacao(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao).replay is True


def test_fornecedor_pagamento_existente_com_o_id_reservado_nao_esconde_o_projetado(cen):
    oid = _cenario_fornecedor(cen, [ID_RESERVADO_FORNECEDOR])
    _verificar_fornecedor(cen, oid)


def test_fornecedor_previa_e_token_estaveis_com_colisao(cen):
    oid = _cenario_fornecedor(cen, [ID_RESERVADO_FORNECEDOR])
    a, b = cen.previa(oid, 8_000, data=date(2026, 11, 5)), cen.previa(oid, 8_000, data=date(2026, 11, 5))
    assert (a.token_confirmacao, a.revisao, a.cabeca, a.contas) == (b.token_confirmacao, b.revisao, b.cabeca, b.contas)


# ================================================================== funcionário
def _ledger_funcionario(ids_existentes):
    """Saldo 150,00 (100,00 + entrada de 50,00 em 01/03); pagamentos existentes de 40,00 no total em 01/06 com os ids dados;
    entrada de 30,00 em 01/09. Novo pagamento de 120,00 em 01/05: 01/05 = 30,00; 01/06 = -10,00; hoje = 20,00."""
    base = pf._ledger_base()
    ob = domain.Obrigacao(g.uid("ob-colisao"), date(2026, 5, 1), g.uid("forn0"), pf.CATEGORIA, "Compra sintetica",
                          Decimal("100.00"), date(2026, 6, 30), "30 dias")
    parte = Decimal("40.00") / len(ids_existentes)
    pags = tuple(domain.Pagamento(pid, ob.id, date(2026, 6, 1), pf.CONTA, pf.MEIO, parte) for pid in ids_existentes)
    ent = domain.Entrada(g.uid("ent-colisao"), date(2026, 9, 1), pf.CONTA, pf.MEIO, Decimal("30.00"), "Entrada posterior")
    return replace(base, obrigacoes=base.obrigacoes + (ob,), pagamentos=base.pagamentos + pags,
                   entradas=base.entradas + (ent,))


def _verificar_funcionario(repo):
    fid = pf._montar(repo, None)
    domain.validate_ledger(repo.carregar().ledger)                                    # 1
    assert pf._saldo(repo, date(2026, 6, 1)) == Decimal("110.00")                     # 2
    svc = pf._servico(repo)
    antes = repo.carregar().ledger
    previa = pf._previa(svc, fid, data=date(2026, 5, 1), valor_centavos=12_000)
    c = previa.contas[0]
    assert (c.data_antes, c.data_depois, c.hoje_antes, c.hoje_depois) == (15_000, 3_000, 14_000, 2_000)   # 3 e 4
    assert (c.pior_data, c.pior_antes, c.pior_depois) == (date(2026, 6, 1), 11_000, -1_000)                # 5
    assert previa.exige_confirmacao                                                                        # 6
    marcas = pf._marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida, match="confirmacao explicita"):
        svc.registrar_pagamento(operation_id=op(11), previa=previa)
    assert pf._marcas(repo) == marcas                                                                      # 7
    res = svc.registrar_pagamento(operation_id=op(11), previa=previa, confirmacao=previa.token_confirmacao)
    depois = repo.carregar().ledger
    assert all(p in depois.pagamentos for p in antes.pagamentos) and all(o in depois.obrigacoes for o in antes.obrigacoes)  # 8
    assert {p.id for p in depois.pagamentos} == {p.id for p in antes.pagamentos} | {res.dados["pagamento_id"]}           # 9
    assert {o.id for o in depois.obrigacoes} == {o.id for o in antes.obrigacoes} | {res.dados["obrigacao_id"]}
    assert pf._saldo(repo, date(2026, 6, 1)) == Decimal("-10.00") and pf._saldo(repo) == Decimal("20.00")
    assert svc.registrar_pagamento(operation_id=op(11), previa=previa, confirmacao=previa.token_confirmacao).replay is True


def test_funcionario_pagamento_existente_com_o_id_reservado_nao_esconde_o_projetado(repo, monkeypatch):
    led = _ledger_funcionario([ID_RESERVADO_FUNCIONARIO])
    monkeypatch.setattr(pf, "_ledger_base", lambda **kw: led)
    _verificar_funcionario(repo)


# ================================================================== colisões sucessivas e o próprio id provisório
def test_fornecedor_colisoes_sucessivas_com_a_base_e_o_primeiro_candidato(cen):
    from casa_v2.aplicacao._saldos_temporais import id_provisorio
    from uuid import UUID, uuid5
    c1, c2 = (str(uuid5(UUID(ID_RESERVADO_FORNECEDOR), f"previa:{k}")) for k in (1, 2))
    oid = _cenario_fornecedor(cen, [ID_RESERVADO_FORNECEDOR, c1])
    assert id_provisorio(cen.repo.carregar().ledger, ID_RESERVADO_FORNECEDOR) == c2
    _verificar_fornecedor(cen, oid)


def test_funcionario_colisoes_sucessivas(repo, monkeypatch):
    from uuid import UUID, uuid5
    c1 = str(uuid5(UUID(ID_RESERVADO_FUNCIONARIO), "previa:1"))
    led = _ledger_funcionario([ID_RESERVADO_FUNCIONARIO, c1])
    monkeypatch.setattr(pf, "_ledger_base", lambda **kw: led)
    _verificar_funcionario(repo)


def test_id_provisorio_e_valido_ausente_de_todo_o_livro_e_deterministico():
    from casa_v2.aplicacao._saldos_temporais import id_provisorio, ids_do_livro
    led = g.com_obrigacoes(30)
    assert id_provisorio(led, ID_RESERVADO_FORNECEDOR) == ID_RESERVADO_FORNECEDOR          # livre: a base, como antes
    # base ocupada por registros de tipos diferentes (obrigação, entrada) e por referência: sempre outro id, sempre o mesmo
    for ocupado in (replace(led, obrigacoes=led.obrigacoes + (replace(led.obrigacoes[0], id=ID_RESERVADO_FORNECEDOR),)),
                    replace(led, entradas=(domain.Entrada(ID_RESERVADO_FORNECEDOR, g.CORTE, g.uid("conta0"), g.uid("pix"),
                                                          Decimal("1.00"), "x"),))):
        novo = id_provisorio(ocupado, ID_RESERVADO_FORNECEDOR)
        assert novo != ID_RESERVADO_FORNECEDOR and novo not in ids_do_livro(ocupado)
        assert domain.validate_id(novo) == novo and novo == id_provisorio(ocupado, ID_RESERVADO_FORNECEDOR)
    assert ID_RESERVADO_FORNECEDOR in ids_do_livro(replace(led, estornos=(domain.Estorno(
        g.uid("e1"), ID_RESERVADO_FORNECEDOR, g.CORTE, Decimal("1.00"), "x"),)))           # referência também conta
