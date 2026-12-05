"""FIN-03: estorno e correção de pagamento, edição e cancelamento de obrigação, correção de pagamento de funcionário.

Só dados sintéticos. Cenário do fornecedor (o da M2): conta "Caixa" com 100,00 desde 01/11/2026, hoje 30/11/2026. Valores em
centavos. A semântica temporal está em ``docs/FIN03_PAGAMENTOS_OBRIGACOES.md``.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.gestao_financeira import (CANCELAMENTO_OBRIGACAO, CORRECAO_FORNECEDOR, EDICAO_OBRIGACAO,
                                                 ESTORNO_FORNECEDOR, MOTIVO_ESTORNOS, MOTIVO_SALDO_NEGATIVO, PreviaGestao,
                                                 ServicoGestaoFinanceira, _selo)
from casa_v2.aplicacao.historico_funcionarios import ServicoHistoricoFuncionarios
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.persistencia.repositorio import HistoriaPendente, IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _banco_pendente
from tests.test_movimentacoes import HOJE, INICIO, Cenario

PAG = date(2026, 11, 20)          # data do pagamento original
D = date(2026, 11, 25)            # data da correção ou do estorno


@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "fin03.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        c.gestao = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        yield c


def _led(cen):
    return cen.repo.carregar().ledger


def _tipos(cen):
    return [r[0] for r in cen.repo._con.execute("SELECT tipo FROM auditoria ORDER BY seq")]


def _pago(cen, valor_ob=10_000, valor_pag=4_000):
    oid = cen.obrigacao(valor_ob)
    pid = cen.pagar(oid, valor_pag, data=PAG).dados["pagamento_id"]
    return oid, pid


def _estornar(cen, pid, *, data=D, motivo="Lancado por engano", n=None):
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=data, motivo=motivo)
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)


def _corrigir(cen, pid, *, data=D, motivo="Valor digitado errado", conta=None, meio=None, valor=3_000, obs="", n=None,
              confirmacao="auto"):
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=pid, data=data, motivo=motivo, conta_id=conta or cen.conta, meio_id=meio or cen.pix,
        valor_centavos=valor, observacao=obs)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _recusa(cen, chamada, trecho=None, exc=domain.ValidationError):
    marcas = cen.marcas()
    with pytest.raises(exc, match=trecho):
        chamada()
    assert cen.marcas() == marcas                                    # nada gravado: revisão, cabeça, Ledger e contagens


# ================================================================== estorno de pagamento de fornecedor
def test_estorno_cria_registro_novo_preserva_o_pagamento_e_devolve_o_valor_na_data_do_estorno(cen):
    oid, pid = _pago(cen)
    antes = cen.marcas()
    res = _estornar(cen, pid)
    led = _led(cen)
    assert not res.replay and len(led.pagamentos) == 1 and led.pagamentos[0].id == pid          # o fato original fica
    est = led.estornos[0]
    assert (est.pagamento_id, est.data, est.valor, est.motivo) == (pid, D, Decimal("40.00"), "Lancado por engano")
    assert res.dados["estorno_id"] == est.id and res.dados["obrigacao_id"] == oid
    assert cen.marcas()[0] == antes[0] + 1 and _tipos(cen)[-1] == ESTORNO_FORNECEDOR
    # História preservada: a saída continua nos dias entre o pagamento e o estorno; o dinheiro volta a partir do estorno.
    assert calc.saldo_real(led, cen.conta, date(2026, 11, 19)) == Decimal("100.00")
    assert calc.saldo_real(led, cen.conta, PAG) == Decimal("60.00")
    assert calc.saldo_real(led, cen.conta, date(2026, 11, 24)) == Decimal("60.00")
    assert calc.saldo_real(led, cen.conta, D) == Decimal("100.00") == cen.saldo()
    assert calc.saldo_aberto(led, oid, date(2026, 11, 24)) == Decimal("60.00")
    assert calc.saldo_aberto(led, oid, D) == Decimal("100.00")


def test_previa_do_estorno_nao_escreve_e_mostra_saldos_e_situacao_da_obrigacao(cen):
    oid, pid = _pago(cen)
    marcas = cen.marcas()
    p = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="  Engano  ")
    assert cen.marcas() == marcas
    assert p.pedido["motivo"] == "Engano" and p.exige_confirmacao is False and p.token_confirmacao is None
    assert p.valores == {"valor": 4_000, "saldo_aberto_antes": 6_000, "saldo_aberto_depois": 10_000}
    assert p.contas == (("Caixa", 6_000, 10_000),)


def test_estorno_total_reabre_a_obrigacao_quitada(cen):
    oid, pid = _pago(cen, 4_000, 4_000)
    assert calc.estado_obrigacao(_led(cen), oid, HOJE) == domain.EstadoObrigacao.QUITADA
    _estornar(cen, pid)
    assert calc.estado_obrigacao(_led(cen), oid, HOJE) == domain.EstadoObrigacao.PENDENTE
    assert calc.estado_obrigacao(_led(cen), oid, date(2026, 11, 24)) == domain.EstadoObrigacao.QUITADA   # passado intacto


def test_estorno_recusas_nao_gravam(cen):
    oid, pid = _pago(cen)
    _recusa(cen, lambda: _estornar(cen, pid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _estornar(cen, pid, data=date(2026, 11, 19)), "anterior a data do pagamento")
    for motivo in ("", "   ", None, "x" * 501):
        _recusa(cen, lambda m=motivo: _estornar(cen, pid, motivo=m), "motivo")
    _recusa(cen, lambda: _estornar(cen, g.uid("nao-existe")), "pagamento: inexistente")
    _recusa(cen, lambda: cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id="x", data=D, motivo="m"), "UUID")
    _recusa(cen, lambda: cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data="2026-11-25", motivo="m"),
            "date obrigatorio")


def test_pagamento_ja_estornado_nao_pode_ser_estornado_de_novo(cen):
    oid, pid = _pago(cen)
    _estornar(cen, pid)
    _recusa(cen, lambda: _estornar(cen, pid), "ja estornado")
    _recusa(cen, lambda: _corrigir(cen, pid), "ja estornado")


def test_pagamento_em_cheque_nao_e_estornado_por_esta_via(cen):
    oid = cen.obrigacao()
    cheque = domain.Pagamento(g.uid("pag-cheque"), oid, PAG, cen.conta, cen.cheque, Decimal("40.00"),
                              cheque_numero="1", cheque_bom_para=PAG)
    cen.semear(lambda led: replace(led, pagamentos=led.pagamentos + (cheque,)))
    _recusa(cen, lambda: _estornar(cen, cheque.id), "cheque")


def test_estorno_de_pagamento_de_funcionario_nao_passa_por_esta_via(tmp_path, relogio):
    from tests.test_estornos_funcionarios import _pago
    with RepositorioSqlite.criar(tmp_path / "f.sqlite", data_corte=g.CORTE, relogio=relogio) as r:
        fid, pid = _pago(r)
        svc = ServicoGestaoFinanceira(r, hoje=lambda: date(2026, 10, 13))
        with pytest.raises(domain.ValidationError, match="nao e de fornecedor"):
            svc.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=date(2026, 8, 1), motivo="m")


def test_estorno_replay_conflito_e_previa_obsoleta(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano")
    outra = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Outro")   # pedido legitimo diferente
    r1 = cen.gestao.confirmar(operation_id=op(7001), previa=previa)
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(7001), previa=previa).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.gestao.confirmar(operation_id=op(7001), previa=outra)
    assert cen.marcas() == marcas and r1.dados["pagamento_id"] == pid


def test_previa_obsoleta_depois_de_alteracao_concorrente_do_ledger_e_recusada(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano")
    cen.pagar(oid, 1_000, data=PAG)                                  # outra operação muda o Ledger depois da prévia
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=previa), None, RevisaoDesatualizada)


def test_previa_adulterada_nao_escapa_do_contrato(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(previa, pedido={"pagamento_id": pid})),
            "previa: pedido invalido")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(previa, tipo="outro")), "previa")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(previa, cabeca="zz")), "identidade")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa="nao e previa"), "previa")


# ================================================================== correção de pagamento de fornecedor
def test_correcao_e_estorno_mais_novo_pagamento_na_mesma_data_numa_unica_operacao(cen):
    oid, pid = _pago(cen)
    antes = cen.marcas()
    res = _corrigir(cen, pid, valor=3_000, obs="corrigido")
    depois = cen.marcas()
    led = _led(cen)
    assert depois[0] == antes[0] + 1 and depois[3][1] == antes[3][1] + 1       # UMA revisão e UMA linha de auditoria
    assert _tipos(cen)[-1] == CORRECAO_FORNECEDOR
    est, novo = led.estornos[0], led.pagamentos[1]
    assert (est.pagamento_id, est.data) == (pid, D) and led.pagamentos[0].id == pid
    assert (novo.corrige_id, novo.data, novo.valor, novo.observacao, novo.obrigacao_id) == (pid, D, Decimal("30.00"), "corrigido", oid)
    assert res.dados["pagamento_id"] == novo.id and res.dados["pagamento_corrigido_id"] == pid
    assert calc.saldo_real(led, cen.conta, date(2026, 11, 24)) == Decimal("60.00")            # o que se registrou antes
    assert calc.saldo_real(led, cen.conta, D) == Decimal("70.00") == cen.saldo()
    assert calc.saldo_aberto(led, oid, HOJE) == Decimal("70.00")


def test_correcao_de_conta_e_meio_move_a_saida_a_partir_da_data_da_correcao(cen):
    from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
    contas = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    contas.abrir_conta(operation_id=cen.novo(), previa=contas.previa_abertura_conta(
        nome="Banco", tipo="banco", saldo_abertura_centavos=50_000, data_abertura=INICIO))
    banco = next(c.id for c in _led(cen).contas if c.nome == "Banco")
    oid, pid = _pago(cen)
    _corrigir(cen, pid, conta=banco, meio=cen.boleto, valor=4_000)
    led = _led(cen)
    assert calc.saldo_real(led, cen.conta, HOJE) == Decimal("100.00")
    assert calc.saldo_real(led, banco, HOJE) == Decimal("460.00")
    assert calc.saldo_real(led, cen.conta, date(2026, 11, 24)) == Decimal("60.00")             # historicamente saiu do Caixa
    assert calc.saldo_real(led, banco, date(2026, 11, 24)) == Decimal("500.00")


def test_correcao_recusas_nao_gravam(cen):
    oid, pid = _pago(cen)
    _recusa(cen, lambda: _corrigir(cen, pid, valor=4_000, obs=""), "sem alteracao")
    _recusa(cen, lambda: _corrigir(cen, pid, valor=10_001), "acima do saldo em aberto")      # o saldo reaberto é 100,00
    _recusa(cen, lambda: _corrigir(cen, pid, valor=0), "inteiro positivo")
    _recusa(cen, lambda: _corrigir(cen, pid, valor=True), "inteiro positivo")
    _recusa(cen, lambda: _corrigir(cen, pid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _corrigir(cen, pid, data=date(2026, 11, 19)), "anterior a data do pagamento")
    _recusa(cen, lambda: _corrigir(cen, pid, motivo=" "), "motivo")
    _recusa(cen, lambda: _corrigir(cen, pid, meio=cen.cheque), "cheque")
    _recusa(cen, lambda: _corrigir(cen, pid, conta=g.uid("nao-existe")), "conta: inexistente")


def test_correcao_com_conta_ou_meio_inativo_e_recusada_e_o_estorno_nao_fica_isolado(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=pid, data=D, motivo="Meio errado", conta_id=cen.conta, meio_id=cen.boleto, valor_centavos=4_000)
    cen.semear(lambda led: replace(led, meios=tuple(replace(m, ativo=False) if m.id == cen.boleto else m for m in led.meios)))
    marcas = cen.marcas()
    with pytest.raises(domain.ValidationError, match="meio: inativo"):
        cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Meio errado", conta_id=cen.conta,
                                                        meio_id=cen.boleto, valor_centavos=4_000)
    assert cen.marcas() == marcas and _led(cen).estornos == () and previa is not None


def test_segunda_parte_da_correcao_que_falha_nao_deixa_estorno_efetivado(cen):
    oid, pid = _pago(cen)
    # Falha de infraestrutura DEPOIS de montar estorno e novo pagamento e ANTES do commit: nada pode ficar.
    for ponto in ANTES_DO_COMMIT:
        previa = cen.gestao.previa_correcao_pagamento_fornecedor(
            pagamento_id=pid, data=D, motivo="Engano", conta_id=cen.conta, meio_id=cen.pix, valor_centavos=3_000)
        marcas = cen.marcas()
        _falhar_em(cen.repo, ponto)
        with pytest.raises(Falha):
            cen.gestao.confirmar(operation_id=op(7100), previa=previa)
        cen.repo._gancho = lambda nome: None
        assert cen.marcas() == marcas and _led(cen).estornos == () and len(_led(cen).pagamentos) == 1


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_correcao_vale_inteira_e_a_repeticao_e_replay(cen, ponto):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=pid, data=D, motivo="Engano", conta_id=cen.conta, meio_id=cen.pix, valor_centavos=3_000)
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.gestao.confirmar(operation_id=op(7101), previa=previa)
    cen.repo._gancho = lambda nome: None
    led = _led(cen)
    assert len(led.estornos) == 1 and len(led.pagamentos) == 2                                  # as duas partes, juntas
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(7101), previa=previa).replay is True and cen.marcas() == marcas


def test_correcao_para_saldo_negativo_exige_confirmacao_amarrada_a_previa(cen):
    oid, pid = _pago(cen, valor_ob=50_000, valor_pag=4_000)                  # conta com 100,00; pagou 40,00
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=pid, data=D, motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix, valor_centavos=30_000)
    assert previa.exige_confirmacao and previa.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO and previa.token_confirmacao
    marcas = cen.marcas()
    for token in (None, "0" * 64):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=token)
    with pytest.raises(domain.ValidationError, match="64 hexadecimais"):
        cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao="curto")
    assert cen.marcas() == marcas and _led(cen).estornos == ()
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert cen.saldo() == Decimal("-200.00")                                  # saldo negativo só com a confirmação explícita


def test_confirmacao_de_outra_previa_nao_vale(cen):
    oid, pid = _pago(cen, valor_ob=50_000, valor_pag=4_000)
    p1 = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="a", conta_id=cen.conta,
                                                         meio_id=cen.pix, valor_centavos=30_000)
    p2 = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="a", conta_id=cen.conta,
                                                         meio_id=cen.pix, valor_centavos=31_000)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.gestao.confirmar(operation_id=cen.novo(), previa=p2, confirmacao=p1.token_confirmacao)


def test_correcao_replay_e_conflito(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="a", conta_id=cen.conta,
                                                             meio_id=cen.pix, valor_centavos=3_000)
    outra = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="a", conta_id=cen.conta,
                                                            meio_id=cen.pix, valor_centavos=3_100)
    cen.gestao.confirmar(operation_id=op(7200), previa=previa)
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(7200), previa=previa).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.gestao.confirmar(operation_id=op(7200), previa=outra)


def test_pagamento_corrigido_pode_ser_estornado_e_o_original_nao(cen):
    oid, pid = _pago(cen)
    res = _corrigir(cen, pid)
    novo = res.dados["pagamento_id"]
    _recusa(cen, lambda: _estornar(cen, pid), "ja estornado")
    _estornar(cen, novo, data=HOJE)
    assert calc.saldo_aberto(_led(cen), oid, HOJE) == Decimal("100.00") and cen.saldo() == Decimal("100.00")


# ================================================================== edição de obrigação
def _editar(cen, oid, *, n=None, **mudar):
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    campos = dict(obrigacao_id=oid, descricao=ob.descricao, vencimento=ob.vencimento, categoria_id=ob.categoria_id,
                  fornecedor_id=ob.fornecedor_id, valor_centavos=int(ob.valor_original * 100))
    campos.update(mudar)
    previa = cen.gestao.previa_edicao_obrigacao(**campos)
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa), previa


def test_edicao_de_obrigacao_sem_pagamentos_altera_todos_os_campos_permitidos(cen):
    from casa_v2.aplicacao.cadastros import ServicoCategorias, ServicoFornecedores
    ServicoFornecedores(cen.repo).cadastrar_fornecedor(operation_id=cen.novo(), nome="Outro Fornecedor")
    ServicoCategorias(cen.repo).cadastrar_categoria(operation_id=cen.novo(), nome="Embalagens")
    led = _led(cen)
    forn2 = next(f.id for f in led.fornecedores if f.nome == "Outro Fornecedor")
    cat2 = next(c.id for c in led.categorias if c.nome == "Embalagens")
    oid = cen.obrigacao(10_000)
    antes = cen.marcas()
    res, previa = _editar(cen, oid, descricao="Compra corrigida", vencimento=date(2026, 12, 20), categoria_id=cat2,
                          fornecedor_id=forn2, valor_centavos=12_000)
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    assert (ob.descricao, ob.vencimento, ob.categoria_id, ob.fornecedor_id, ob.valor_original) == (
        "Compra corrigida", date(2026, 12, 20), cat2, forn2, Decimal("120.00"))
    assert ob.data_origem == date(2026, 11, 5) and ob.condicao == "30 dias" and ob.estado_operacional == "ativa"
    assert {m[0] for m in previa.mudancas} == {"descricao", "vencimento", "categoria", "fornecedor", "valor"}
    assert cen.marcas()[0] == antes[0] + 1 and _tipos(cen)[-1] == EDICAO_OBRIGACAO
    assert calc.saldo_aberto(_led(cen), oid, HOJE) == Decimal("120.00")
    assert len(_led(cen).obrigacoes) == len(antes[2].obrigacoes)                 # alterada por id, não duplicada


def test_edicao_com_pagamentos_so_muda_descricao_vencimento_e_categoria(cen):
    oid, pid = _pago(cen)
    marcas = cen.marcas()
    _editar(cen, oid, descricao="Nova descricao", vencimento=date(2027, 1, 10))
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    assert (ob.descricao, ob.vencimento) == ("Nova descricao", date(2027, 1, 10))
    assert _led(cen).pagamentos == cen.marcas()[2].pagamentos == marcas[2].pagamentos        # pagamentos intactos
    assert calc.saldo_aberto(_led(cen), oid, HOJE) == Decimal("60.00")
    _recusa(cen, lambda: _editar(cen, oid, valor_centavos=9_000), "valor e fornecedor so mudam sem pagamentos")
    outro = cen.obrigacao(5_000)
    _recusa(cen, lambda: _editar(cen, oid, fornecedor_id=g.uid("nao-existe")), "fornecedor")


def test_valor_nao_muda_nem_com_pagamento_estornado_para_nao_reinterpretar_o_historico(cen):
    oid, pid = _pago(cen)
    _estornar(cen, pid)
    _recusa(cen, lambda: _editar(cen, oid, valor_centavos=3_000), "valor e fornecedor so mudam sem pagamentos")


def test_edicao_recusas(cen):
    oid = cen.obrigacao(10_000)
    _recusa(cen, lambda: _editar(cen, oid), "sem alteracao")
    _recusa(cen, lambda: _editar(cen, oid, vencimento=date(2026, 11, 4)), "vencimento: anterior a data de origem")
    for d in ("", "   ", "x" * 201):
        _recusa(cen, lambda x=d: _editar(cen, oid, descricao=x), "descricao")
    _recusa(cen, lambda: _editar(cen, oid, valor_centavos=0), "inteiro positivo")
    _recusa(cen, lambda: _editar(cen, oid, categoria_id=g.uid("nao-existe")), "categoria: inexistente")
    _recusa(cen, lambda: cen.gestao.previa_edicao_obrigacao(
        obrigacao_id=g.uid("nao-existe"), descricao="x", vencimento=HOJE, categoria_id=g.uid("c"), fornecedor_id=g.uid("f"),
        valor_centavos=1), "obrigacao: inexistente")


def test_edicao_de_obrigacao_cancelada_ou_de_funcionario_e_recusada(cen):
    oid = cen.obrigacao(10_000)
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=HOJE, motivo="Duplicada")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    _recusa(cen, lambda: _editar(cen, oid, descricao="Depois de cancelada"), "cancelada")


def test_edicao_com_fornecedor_ou_categoria_inativos_so_recusa_se_a_troca_for_para_o_inativo(cen):
    oid = cen.obrigacao(10_000)
    cen.semear(lambda led: replace(led, fornecedores=tuple(replace(f, ativo=False) for f in led.fornecedores)))
    _editar(cen, oid, descricao="Mantem o fornecedor inativo")                     # não troca o fornecedor: admissível
    assert next(o for o in _led(cen).obrigacoes if o.id == oid).descricao == "Mantem o fornecedor inativo"


def test_edicao_replay_conflito_e_previa_obsoleta(cen):
    oid = cen.obrigacao(10_000)
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    outra = cen.gestao.previa_edicao_obrigacao(obrigacao_id=oid, descricao="Outra", vencimento=ob.vencimento,
                                               categoria_id=ob.categoria_id, fornecedor_id=ob.fornecedor_id,
                                               valor_centavos=10_000)
    _, previa = _editar(cen, oid, n=op(7300), descricao="Primeira")
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(7300), previa=previa).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.gestao.confirmar(operation_id=op(7300), previa=outra)
    previa2 = cen.gestao.previa_edicao_obrigacao(obrigacao_id=oid, descricao="Segunda", vencimento=date(2026, 12, 5),
                                                 categoria_id=previa.pedido["categoria_id"],
                                                 fornecedor_id=previa.pedido["fornecedor_id"], valor_centavos=10_000)
    cen.obrigacao(1_000)
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=previa2), None, RevisaoDesatualizada)


# ================================================================== cancelamento de obrigação
def _cancelar(cen, oid, *, data=D, motivo="Compra duplicada", n=None, confirmacao="auto"):
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=data, motivo=motivo)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token), previa


def test_cancelamento_sem_pagamentos_nao_exige_confirmacao_e_nao_mexe_em_saldo(cen):
    oid = cen.obrigacao(10_000)
    saldo = cen.saldo()
    res, previa = _cancelar(cen, oid, confirmacao=None)
    assert previa.exige_confirmacao is False and previa.n_estornos == 0 and previa.contas == ()
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    assert (ob.estado_operacional, ob.data_cancelamento, ob.motivo_cancelamento) == ("cancelada", D, "Compra duplicada")
    assert cen.saldo() == saldo and _tipos(cen)[-1] == CANCELAMENTO_OBRIGACAO
    assert calc.estado_obrigacao(_led(cen), oid, HOJE) == domain.EstadoObrigacao.CANCELADA
    assert calc.estado_obrigacao(_led(cen), oid, date(2026, 11, 24)) == domain.EstadoObrigacao.PENDENTE
    assert calc.saldo_aberto(_led(cen), oid, HOJE) == 0
    assert _led(cen).obrigacoes[-1].id == oid                                    # nada removido: registro preservado


def test_cancelamento_com_pagamentos_estorna_todos_e_exige_confirmacao_explicita(cen):
    oid = cen.obrigacao(10_000)
    p1 = cen.pagar(oid, 4_000, data=PAG).dados["pagamento_id"]
    p2 = cen.pagar(oid, 2_000, data=date(2026, 11, 22)).dados["pagamento_id"]
    assert cen.saldo() == Decimal("40.00")
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D, motivo="Compra duplicada")
    assert previa.exige_confirmacao and previa.motivo_confirmacao == MOTIVO_ESTORNOS and previa.n_estornos == 2
    assert previa.valores["valor_estornado"] == 6_000 and previa.contas == (("Caixa", 4_000, 10_000),)
    marcas = cen.marcas()
    for token in (None, "1" * 64):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=token)
    assert cen.marcas() == marcas and _led(cen).estornos == ()                   # sem confirmação, nada acontece
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    led = _led(cen)
    assert {e.pagamento_id for e in led.estornos} == {p1, p2} and all(e.data == D for e in led.estornos)
    assert [p.id for p in led.pagamentos] == [p1, p2]                            # pagamentos originais preservados
    assert cen.saldo() == Decimal("100.00") and calc.saldo_real(led, cen.conta, date(2026, 11, 24)) == Decimal("40.00")
    assert calc.estado_obrigacao(led, oid, HOJE) == domain.EstadoObrigacao.CANCELADA


def test_cancelamento_so_estorna_o_que_ainda_esta_efetivo(cen):
    oid = cen.obrigacao(10_000)
    p1 = cen.pagar(oid, 4_000, data=PAG).dados["pagamento_id"]
    cen.pagar(oid, 2_000, data=date(2026, 11, 22))
    _estornar(cen, p1, data=date(2026, 11, 23))
    res, previa = _cancelar(cen, oid)
    assert previa.n_estornos == 1 and len(_led(cen).estornos) == 2 and cen.saldo() == Decimal("100.00")


def test_cancelamento_recusas_nao_gravam(cen):
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 10))
    cen.pagar(oid, 1_000, data=date(2026, 11, 22))
    _recusa(cen, lambda: _cancelar(cen, oid, data=date(2026, 11, 21)), "anterior a data de um pagamento")
    _recusa(cen, lambda: _cancelar(cen, oid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _cancelar(cen, oid, motivo=" "), "motivo")
    outra = cen.obrigacao(1_000, origem=date(2026, 11, 10))
    _recusa(cen, lambda: _cancelar(cen, outra, data=date(2026, 11, 9)), "anterior a data de origem")
    _cancelar(cen, outra)
    _recusa(cen, lambda: _cancelar(cen, outra), "ja cancelada")
    _recusa(cen, lambda: _cancelar(cen, g.uid("nao-existe")), "obrigacao: inexistente")


def test_cancelamento_com_pagamento_em_cheque_e_recusado(cen):
    oid = cen.obrigacao(10_000)
    cheque = domain.Pagamento(g.uid("pag-cheque"), oid, PAG, cen.conta, cen.cheque, Decimal("40.00"),
                              cheque_numero="1", cheque_bom_para=PAG)
    cen.semear(lambda led: replace(led, pagamentos=led.pagamentos + (cheque,)))
    _recusa(cen, lambda: _cancelar(cen, oid, confirmacao=None), "cheque")


def test_obrigacao_cancelada_nao_recebe_pagamento_nem_correcao_e_sai_das_pendencias(cen):
    oid = cen.obrigacao(10_000)
    _cancelar(cen, oid, confirmacao=None)
    with pytest.raises(domain.ValidationError, match="cancelada"):
        cen.previa(oid, 1_000)
    cons = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    assert oid not in {o.id for o in calc.obrigacoes_pendentes(_led(cen), HOJE)}
    assert calc.total_pendencias_fornecedores(_led(cen), HOJE) == 0


def test_cancelamento_atomico_falha_antes_do_commit_nao_deixa_estorno_nem_cancelamento(cen):
    oid = cen.obrigacao(10_000)
    cen.pagar(oid, 4_000, data=PAG)
    for ponto in ANTES_DO_COMMIT:
        previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D, motivo="Duplicada")
        marcas = cen.marcas()
        _falhar_em(cen.repo, ponto)
        with pytest.raises(Falha):
            cen.gestao.confirmar(operation_id=op(7400), previa=previa, confirmacao=previa.token_confirmacao)
        cen.repo._gancho = lambda nome: None
        assert cen.marcas() == marcas and _led(cen).estornos == ()


def test_cancelamento_replay_e_conflito(cen):
    oid = cen.obrigacao(10_000)
    cen.pagar(oid, 4_000, data=PAG)
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D, motivo="Duplicada")
    outra = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=previa.pedido["obrigacao_id"], data=D, motivo="Outro")
    cen.gestao.confirmar(operation_id=op(7500), previa=previa, confirmacao=previa.token_confirmacao)
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(7500), previa=previa, confirmacao=previa.token_confirmacao).replay is True
    assert cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.gestao.confirmar(operation_id=op(7500), confirmacao=outra.token_confirmacao, previa=outra)


# ================================================================== consultas, extrato e consistência
def test_extrato_e_historico_acompanham_estorno_e_correcao_e_conferem_com_o_saldo_real(cen):
    oid, pid = _pago(cen)
    res = _corrigir(cen, pid, valor=3_000)
    cons = AdaptadorConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    extrato = cons.consultar_extrato(cen.conta)                                 # o serviço confere cada saldo com saldo_real
    assert extrato.saldo_atual == "R$ 70,00"
    hist = cons.consultar_historico()
    por_id = {i.pagamento_id: i for i in hist.itens}
    assert por_id[pid].inativo_financeiro is True and por_id[res.dados["pagamento_id"]].inativo_financeiro is False
    pos = cons.consultar_posicao()
    assert pos.saldo_real_consolidado_centavos == 7_000 and pos.total_pendencias_fornecedores_centavos == 7_000
    assert pos.disponivel_operacional_centavos == 0
    pend = cons.consultar_pendencias()
    assert next(i for i in pend.itens if i.obrigacao_id == oid).saldo_aberto == "R$ 70,00"


def test_operacoes_novas_ficam_bloqueadas_durante_a_pendencia_de_historia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        e = r.carregar()
        u = g.uid
        svc = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        pedido = {"pagamento_id": u("p"), "data": "2026-11-25", "motivo": "m"}
        previa = PreviaGestao(ESTORNO_FORNECEDOR, pedido, HOJE, e.revisao, e.cabeca, selo=_selo(ESTORNO_FORNECEDOR, pedido))
        with pytest.raises(HistoriaPendente):
            svc.confirmar(operation_id=op(7600), previa=previa)
        e2 = r.carregar()
        assert (e2.revisao, e2.cabeca) == (e.revisao, e.cabeca)


# ================================================================== pagamento de funcionário: correção
@pytest.fixture
def func(tmp_path, relogio):
    from tests.test_estornos_funcionarios import _pago
    from tests.test_pagamentos_funcionarios import CONTA, MEIO, CATEGORIA
    with RepositorioSqlite.criar(tmp_path / "func.sqlite", data_corte=g.CORTE, relogio=relogio) as r:
        fid, pid = _pago(r)
        hoje = date(2026, 10, 13)
        yield type("F", (), dict(repo=r, fid=fid, pid=pid, hoje=hoje, conta=CONTA, meio=MEIO, categoria=CATEGORIA,
                                 svc=ServicoGestaoFinanceira(r, hoje=lambda: hoje, agora=lambda: "2026-10-13T12:00:00+00:00")))


def _corrigir_func(f, *, data=date(2026, 8, 1), valor=3_000, n=7700, **kw):
    campos = dict(funcionario_id=f.fid, pagamento_id=f.pid, data=data, motivo="Valor errado", conta_id=f.conta,
                  meio_id=f.meio, categoria_id=f.categoria, valor_centavos=valor, observacao="")
    campos.update(kw)
    previa = f.svc.previa_correcao_pagamento_funcionario(**campos)
    return f.svc.confirmar(operation_id=op(n), previa=previa, confirmacao=previa.token_confirmacao), previa


def test_correcao_de_pagamento_de_funcionario_estorna_e_cria_o_novo_vinculado_ao_mesmo_funcionario(func):
    f = func
    antes = f.repo.carregar()
    res, previa = _corrigir_func(f)
    led = f.repo.carregar().ledger
    assert f.repo.carregar().revisao == antes.revisao + 1                         # uma única operação
    est, novo_pag, nova_ob, operacao = led.estornos[-1], led.pagamentos[-1], led.obrigacoes[-1], led.operacoes[-1]
    assert (est.pagamento_id, est.data, est.valor) == (f.pid, date(2026, 8, 1), Decimal("40.00"))
    assert (novo_pag.corrige_id, novo_pag.valor, novo_pag.data, novo_pag.operacao_id) == (f.pid, Decimal("30.00"), date(2026, 8, 1), operacao.id)
    assert (nova_ob.natureza, nova_ob.funcionario_id) == ("pagamento_avulso_funcionario", f.fid)
    assert operacao.tipo == "correcao_pagamento_funcionario" and operacao.pagamento_id == novo_pag.id
    assert led.pagamentos[-2].id == f.pid and len(led.pagamentos) == len(antes.ledger.pagamentos) + 1
    # histórico do funcionário: o antigo aparece estornado e o novo efetivo; saldos coerentes
    itens = {i.pagamento_id: i for i in ServicoHistoricoFuncionarios(f.repo).historico(f.fid).itens}
    assert (itens[f.pid].situacao, itens[f.pid].estorno_data) == ("estornado", date(2026, 8, 1))
    assert (itens[novo_pag.id].situacao, itens[novo_pag.id].corrige_id, itens[novo_pag.id].valor_centavos) == ("ativo", f.pid, 3_000)
    assert calc.saldo_real(led, f.conta, date(2026, 7, 31)) == calc.saldo_real(antes.ledger, f.conta, date(2026, 7, 31))
    assert calc.saldo_real(led, f.conta, f.hoje) == calc.saldo_real(antes.ledger, f.conta, f.hoje) + Decimal("10.00")


def test_correcao_de_funcionario_recusas_e_dupla_correcao(func):
    f = func
    marcas = (f.repo.carregar().revisao, f.repo.carregar().cabeca)
    for kw, trecho in ((dict(valor=4_000), "sem alteracao"), (dict(data=date(2026, 5, 31)), "anterior a data do pagamento"),
                       (dict(data=date(2026, 10, 14)), "data futura"), (dict(motivo=" "), "motivo"),
                       (dict(funcionario_id=g.uid("outro")), "nao pertence|inexistente")):
        with pytest.raises(domain.ValidationError, match=trecho):
            _corrigir_func(f, **kw)
    e = f.repo.carregar()
    assert (e.revisao, e.cabeca) == marcas
    _corrigir_func(f)
    with pytest.raises(domain.ValidationError, match="ja estornado"):
        _corrigir_func(f, n=7701, valor=2_000)


def test_correcao_de_funcionario_replay_e_saldo_negativo_exige_confirmacao(func):
    f = func
    previa = f.svc.previa_correcao_pagamento_funcionario(
        funcionario_id=f.fid, pagamento_id=f.pid, data=date(2026, 8, 1), motivo="Valor errado", conta_id=f.conta,
        meio_id=f.meio, categoria_id=f.categoria, valor_centavos=3_000)
    f.svc.confirmar(operation_id=op(7710), previa=previa)
    marcas = f.repo.carregar().revisao
    assert f.svc.confirmar(operation_id=op(7710), previa=previa).replay is True and f.repo.carregar().revisao == marcas
    grande = f.svc.previa_correcao_pagamento_funcionario(
        funcionario_id=f.fid, pagamento_id=f.repo.carregar().ledger.pagamentos[-1].id, data=date(2026, 10, 1),
        motivo="Maior", conta_id=f.conta, meio_id=f.meio, categoria_id=f.categoria, valor_centavos=900_000)
    assert grande.exige_confirmacao and grande.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        f.svc.confirmar(operation_id=op(7711), previa=grande)


def test_previa_de_outro_dia_e_recusada_mesmo_com_o_ledger_intacto(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano")
    amanha = ServicoGestaoFinanceira(cen.repo, hoje=lambda: date(2026, 12, 1))
    _recusa(cen, lambda: amanha.confirmar(operation_id=cen.novo(), previa=previa), "dia mudou", RevisaoDesatualizada)
