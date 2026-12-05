"""FIN-05B: anulação e retificação retroativas de pagamentos de fornecedor e de funcionário; cancelamento retroativo.

Só dados sintéticos. Cenário do fornecedor (o da M2): conta "Caixa" com 100,00 desde 01/11/2026, hoje 30/11/2026. Valores em
centavos. A semântica está em ``docs/FIN05_GERENCIAMENTO_RETROATIVO.md``.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao import vinculos_financeiros as vf
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.aplicacao.gestao_financeira import (ANULACAO_FORNECEDOR, ANULACAO_FUNCIONARIO, MOTIVO_SALDO_NEGATIVO,
                                                 RETIFICACAO_FORNECEDOR, RETIFICACAO_FUNCIONARIO, PreviaGestao,
                                                 ServicoGestaoFinanceira, _selo)
from casa_v2.aplicacao.historico_funcionarios import ServicoHistoricoFuncionarios
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia.repositorio import (CadeiaInvalida, HistoriaPendente, IdempotenciaConflito, RepositorioSqlite,
                                              RevisaoDesatualizada)
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _banco_pendente
from tests.test_movimentacoes import HOJE, INICIO, Cenario

PAG = date(2026, 11, 20)          # data do pagamento original
D10, D15, D25 = date(2026, 11, 10), date(2026, 11, 15), date(2026, 11, 25)


@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "fin05b.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        c.gestao = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        yield c


def _led(cen):
    return cen.repo.carregar().ledger


def _tipos(cen):
    return [r[0] for r in cen.repo._con.execute("SELECT tipo FROM auditoria ORDER BY seq")]


def _saldos(cen, *dias):
    led = _led(cen)
    return [calc.saldo_real(led, cen.conta, d) for d in dias]


def _pago(cen, valor_ob=10_000, valor_pag=4_000, data=PAG):
    oid = cen.obrigacao(valor_ob)
    pid = cen.pagar(oid, valor_pag, data=data).dados["pagamento_id"]
    return oid, pid


def _anular(cen, pid, *, motivo="Lancado por engano", n=None):
    previa = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo=motivo)
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)


def _previa_ret(cen, pid, *, data=D10, motivo="Data digitada errada", conta=None, meio=None, valor=4_000, obs=""):
    return cen.gestao.previa_retificacao_pagamento_fornecedor(
        pagamento_id=pid, data=data, motivo=motivo, conta_id=conta or cen.conta, meio_id=meio or cen.pix,
        valor_centavos=valor, observacao=obs)


def _retificar(cen, pid, *, n=None, confirmacao="auto", **kw):
    previa = _previa_ret(cen, pid, **kw)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.gestao.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _recusa(cen, chamada, trecho=None, exc=domain.ValidationError):
    marcas = cen.marcas()
    with pytest.raises(exc, match=trecho):
        chamada()
    assert cen.marcas() == marcas                                    # nada gravado: revisão, cabeça, Ledger e contagens


def _nova_conta(cen, nome, abertura=INICIO, saldo=50_000):
    cs = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    cs.abrir_conta(operation_id=cen.novo(), previa=cs.previa_abertura_conta(
        nome=nome, tipo="banco", saldo_abertura_centavos=saldo, data_abertura=abertura))
    return next(c.id for c in _led(cen).contas if c.nome == nome)


def _desativar_conta(cen, conta_id):
    e = cen.repo.carregar()
    ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE).alterar_situacao_conta(
        operation_id=cen.novo(), conta_id=conta_id, ativo=False, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)


# ================================================================== anulação de pagamento de fornecedor
def test_anulacao_estorna_na_data_do_pagamento_e_neutraliza_todas_as_datas(cen):
    oid, pid = _pago(cen)
    dias = (date(2026, 11, 19), PAG, D25, HOJE)
    assert _saldos(cen, *dias) == [Decimal("100.00"), Decimal("60.00"), Decimal("60.00"), Decimal("60.00")]
    antes = cen.marcas()
    res = _anular(cen, pid)
    led = _led(cen)
    est = led.estornos[0]
    assert (est.pagamento_id, est.data, est.valor, est.motivo) == (pid, PAG, Decimal("40.00"), "Lancado por engano")
    assert led.pagamentos[0].id == pid and len(led.pagamentos) == 1                  # o original fica
    assert res.dados == {"estorno_id": est.id, "pagamento_id": pid, "obrigacao_id": oid, "valor_centavos": 4_000,
                         "data": PAG.isoformat()}
    assert cen.marcas()[0] == antes[0] + 1 and _tipos(cen)[-1] == ANULACAO_FORNECEDOR
    assert _saldos(cen, *dias) == [Decimal("100.00")] * 4                             # como se nunca tivesse saído
    assert calc.saldo_aberto(led, oid, PAG) == Decimal("100.00")                     # a obrigação também, desde a data


def test_previa_da_anulacao_nao_escreve_e_mostra_as_datas_e_os_saldos(cen):
    oid, pid = _pago(cen)
    marcas = cen.marcas()
    p = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo="  Engano  ")
    assert cen.marcas() == marcas
    assert dict(p.pedido) == {"pagamento_id": pid, "motivo": "Engano"}               # a data NÃO é do chamador
    assert dict(p.datas) == {"original": PAG, "anulacao": PAG}
    assert p.tipo == ANULACAO_FORNECEDOR and p.exige_confirmacao is False and p.token_confirmacao is None
    assert p.valores == {"valor": 4_000, "saldo_aberto_antes": 6_000, "saldo_aberto_depois": 10_000}
    assert p.contas == (("Caixa", 6_000, 10_000),)
    with pytest.raises(TypeError):
        cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo="x", data=D25)


def test_anulacao_recusas_nao_gravam(cen):
    oid, pid = _pago(cen)
    for motivo in ("", "   ", None, "x" * 501):
        _recusa(cen, lambda m=motivo: _anular(cen, pid, motivo=m), "motivo")
    _recusa(cen, lambda: _anular(cen, g.uid("nao-existe")), "pagamento: inexistente")
    _recusa(cen, lambda: cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id="x", motivo="m"), "UUID")
    _anular(cen, pid)
    _recusa(cen, lambda: _anular(cen, pid), "ja estornado")                           # nem anula duas vezes
    _recusa(cen, lambda: _retificar(cen, pid), "ja estornado")


def test_anulacao_de_cheque_e_recusada(cen):
    oid = cen.obrigacao()
    cheque = domain.Pagamento(g.uid("pag-cheque"), oid, PAG, cen.conta, cen.cheque, Decimal("40.00"),
                              cheque_numero="1", cheque_bom_para=PAG)
    cen.semear(lambda led: replace(led, pagamentos=led.pagamentos + (cheque,)))
    _recusa(cen, lambda: _anular(cen, cheque.id), "cheque")
    _recusa(cen, lambda: _retificar(cen, cheque.id), "cheque")


def test_anulacao_aceita_conta_e_meio_inativos_mas_o_substituto_exige_ativos(cen):
    banco = _nova_conta(cen, "Banco")
    oid = cen.obrigacao()
    pid = cen.pagar(oid, 4_000, data=PAG, conta=banco).dados["pagamento_id"]
    pid2 = cen.pagar(oid, 1_000, data=PAG, conta=banco).dados["pagamento_id"]
    _desativar_conta(cen, banco)
    _recusa(cen, lambda: _retificar(cen, pid2, conta=banco), "conta: inativo")     # substituto: regra do pagamento comum
    _anular(cen, pid)                                                                 # o histórico pode ser anulado
    assert _led(cen).estornos[-1].pagamento_id == pid


def test_anulacao_de_pagamento_de_funcionario_nao_passa_pela_via_do_fornecedor(tmp_path, relogio):
    from tests.test_estornos_funcionarios import _pago as _pago_func
    with RepositorioSqlite.criar(tmp_path / "f.sqlite", data_corte=g.CORTE, relogio=relogio) as r:
        fid, pid = _pago_func(r)
        svc = ServicoGestaoFinanceira(r, hoje=lambda: date(2026, 10, 13))
        with pytest.raises(domain.ValidationError, match="nao e de fornecedor"):
            svc.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo="m")


def test_estorno_comum_no_mesmo_dia_continua_sendo_estorno(cen):
    """Um estorno real pode cair no dia do pagamento: a natureza vem da operação, nunca da coincidência de datas."""
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=PAG, motivo="Devolvido no dia")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    n = ServicoVinculosFinanceiros(cen.repo).por_registro()[pid]
    assert (n.natureza, n.data_registro, n.data_neutralizacao) == (vf.ESTORNO, PAG, PAG)


# ================================================================== retificação de pagamento de fornecedor
def test_retificacao_para_data_anterior_neutraliza_o_original_na_sua_data_e_cria_o_substituto(cen):
    oid, pid = _pago(cen)
    res = _retificar(cen, pid, data=D10)
    led = _led(cen)
    est, novo = led.estornos[-1], led.pagamentos[-1]
    assert (est.pagamento_id, est.data, est.valor) == (pid, PAG, Decimal("40.00"))            # anulação na data original
    assert (novo.id, novo.data, novo.valor, novo.corrige_id) == (res.dados["pagamento_id"], D10, Decimal("40.00"), pid)
    assert led.pagamentos[0].id == pid and res.dados["data_original"] == PAG.isoformat()
    assert _tipos(cen)[-1] == RETIFICACAO_FORNECEDOR and cen.repo.carregar().revisao == res.revisao
    # 09/11 intacto; de 10/11 a 19/11 a saída já aparece; de 20/11 em diante, igual ao antes (uma saída só, nunca duas)
    assert _saldos(cen, date(2026, 11, 9), D10, date(2026, 11, 19), PAG, HOJE) == [
        Decimal("100.00"), Decimal("60.00"), Decimal("60.00"), Decimal("60.00"), Decimal("60.00")]


def test_retificacao_para_data_posterior_devolve_o_saldo_entre_as_duas_datas(cen):
    oid, pid = _pago(cen)
    _retificar(cen, pid, data=D25)
    assert _saldos(cen, date(2026, 11, 19), PAG, date(2026, 11, 24), D25, HOJE) == [
        Decimal("100.00"), Decimal("100.00"), Decimal("100.00"), Decimal("60.00"), Decimal("60.00")]
    assert calc.saldo_aberto(_led(cen), oid, date(2026, 11, 22)) == Decimal("100.00")


def test_retificacao_na_mesma_data_altera_valor_conta_e_meio(cen):
    banco = _nova_conta(cen, "Banco")
    oid, pid = _pago(cen)
    previa = _previa_ret(cen, pid, data=PAG, valor=3_000, conta=banco, meio=cen.boleto, obs="ajustado")
    assert dict(previa.datas) == {"original": PAG, "anulacao": PAG, "substituto": PAG}
    assert previa.valores["valor_antigo"] == 4_000 and previa.valores["valor_novo"] == 3_000
    assert [c[0] for c in previa.contas] == ["Caixa", "Banco"]
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    led = _led(cen)
    novo = led.pagamentos[-1]
    assert (novo.conta_id, novo.meio_id, novo.valor, novo.observacao) == (banco, cen.boleto, Decimal("30.00"), "ajustado")
    assert calc.saldo_real(led, cen.conta, HOJE) == Decimal("100.00")
    assert calc.saldo_real(led, banco, HOJE) == Decimal("470.00")


def test_retificacao_sem_alteracao_e_recusada_mas_so_a_data_basta(cen):
    oid, pid = _pago(cen)
    _recusa(cen, lambda: _retificar(cen, pid, data=PAG), "retificacao: sem alteracao")
    _retificar(cen, pid, data=D15)                                                    # só a data muda: é retificação


def test_retificacao_respeita_hoje_origem_abertura_e_corte(cen):
    tardia = _nova_conta(cen, "Tardia", abertura=date(2026, 11, 12))
    oid, pid = _pago(cen)                                                              # origem da obrigação: 05/11
    _recusa(cen, lambda: _retificar(cen, pid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _retificar(cen, pid, data=date(2026, 11, 4)), "anterior a origem")
    _recusa(cen, lambda: _retificar(cen, pid, data=D10, conta=tardia), "anterior a abertura")
    _recusa(cen, lambda: _retificar(cen, pid, data=date(2026, 10, 31)), "anterior a")         # antes do início/corte
    _recusa(cen, lambda: _retificar(cen, pid, valor=10_001), "acima do saldo em aberto")


def test_retificacao_considera_outros_pagamentos_e_estornos_da_obrigacao_em_todas_as_datas(cen):
    """P1 quita a obrigação em 10/11 e é estornado em 25/11; P2 quita de novo em 26/11. Levar P2 para 15/11 faria a obrigação
    estar paga duas vezes entre 15/11 e 24/11: o domínio recusa (excedente em data histórica), sem gravar nada."""
    oid = cen.obrigacao(4_000)
    p1 = cen.pagar(oid, 4_000, data=D10).dados["pagamento_id"]
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=p1, data=D25, motivo="Devolvido")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    p2 = cen.pagar(oid, 4_000, data=date(2026, 11, 26)).dados["pagamento_id"]
    _recusa(cen, lambda: _retificar(cen, p2, data=D15), "excedente em data historica")
    _retificar(cen, p2, data=D25)                                                     # a partir do estorno de P1: cabe


def test_retificacao_para_tras_que_cria_negativo_intermediario_exige_confirmacao(cen):
    """Caixa 100,00; entrada de 50,00 em 18/11; pagamento de 120,00 em 22/11 (fica 30,00). Retificar para 15/11 deixa
    -20,00 de 15/11 a 17/11 e 30,00 hoje: o saldo final não muda, o intermediário fica negativo."""
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 18),
                              valor_centavos=5_000, descricao="Venda")
    oid = cen.obrigacao(12_000)
    pid = cen.pagar(oid, 12_000, data=date(2026, 11, 22)).dados["pagamento_id"]
    previa = _previa_ret(cen, pid, data=D15, valor=12_000)
    c = previa.ocorrencias[0]
    assert (c.hoje_antes, c.hoje_depois) == (3_000, 3_000)
    assert (c.pior_data, c.pior_antes, c.pior_depois) == (D15, 10_000, -2_000)
    assert previa.exige_confirmacao and previa.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=previa), "confirmacao",
            ConfirmacaoDeSaldoNegativoInvalida)
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert _saldos(cen, D15, date(2026, 11, 18), HOJE) == [Decimal("-20.00"), Decimal("30.00"), Decimal("30.00")]


def test_retificacao_para_frente_que_so_melhora_nao_exige_confirmacao(cen):
    """120,00 em 10/11 deixa a Caixa em -20,00 até 27/11 (preexistente, confirmado no pagamento); entrada de 50,00 em
    28/11. Levar o pagamento para 25/11 só encurta o negativo e hoje continua 30,00: nada a confirmar."""
    oid = cen.obrigacao(12_000)
    previa = cen.previa(oid, 12_000, data=D10)
    pid = cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa,
                                  confirmacao=previa.token_confirmacao).dados["pagamento_id"]
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 28),
                              valor_centavos=5_000, descricao="Venda")
    p = _previa_ret(cen, pid, data=D25, valor=12_000)
    assert not p.exige_confirmacao and p.token_confirmacao is None                    # negativo preexistente encurtado
    assert all(c.pior_data is None for c in p.ocorrencias)


def test_retificacao_mantem_a_regra_do_saldo_de_hoje(cen):
    """Regra anterior preservada: substituto que deixa o saldo de hoje negativo exige confirmação."""
    oid = cen.obrigacao(30_000)
    previa = cen.previa(oid, 9_000, data=D10)
    pid = cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa).dados["pagamento_id"]
    p = _previa_ret(cen, pid, data=D10, valor=15_000)
    assert p.exige_confirmacao and p.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO


# ================================================================== cadeias de correção
def test_cadeia_a_b_c_preserva_todos_os_registros_e_vinculos(cen):
    oid, a = _pago(cen)
    b = _retificar(cen, a, data=D15, valor=3_000).dados["pagamento_id"]
    _recusa(cen, lambda: _retificar(cen, a, data=D10), "ja estornado")                # o original já foi neutralizado
    prev = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=b, data=D25, motivo="Valor", conta_id=cen.conta,
                                                           meio_id=cen.pix, valor_centavos=2_500)
    c = cen.gestao.confirmar(operation_id=cen.novo(), previa=prev).dados["pagamento_id"]   # correção FIN-03 no meio
    d = _retificar(cen, c, data=D10, valor=2_000).dados["pagamento_id"]
    led = _led(cen)
    assert [p.id for p in led.pagamentos] == [a, b, c, d]
    assert [p.corrige_id for p in led.pagamentos] == [None, a, b, c]
    assert {e.pagamento_id for e in led.estornos} == {a, b, c}
    assert calc.saldo_real(led, cen.conta, HOJE) == Decimal("80.00")
    links = ServicoVinculosFinanceiros(cen.repo).por_registro()
    assert [(links[x].natureza, links[x].substituto_id) for x in (a, b, c)] == [
        (vf.RETIFICACAO, b), (vf.CORRECAO, c), (vf.RETIFICACAO, d)]
    assert d not in links
    _anular(cen, d)                                                                   # o último da cadeia pode ser anulado
    assert calc.saldo_real(_led(cen), cen.conta, HOJE) == Decimal("100.00")


# ================================================================== prévia, confirmação e segurança
def test_pedido_adulterado_e_recusado_pelo_selo_ou_pelo_contrato(cen):
    oid, pid = _pago(cen)
    p = _previa_ret(cen, pid, data=D15)
    for campo, valor in (("data", D10.isoformat()), ("motivo", "Outro"), ("valor_centavos", 3_000)):
        falsa = replace(p, pedido={**p.pedido, campo: valor})
        _recusa(cen, lambda f=falsa: cen.gestao.confirmar(operation_id=cen.novo(), previa=f), "diferente do apresentado")
    a = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo="Engano")
    com_data = replace(a, pedido={**a.pedido, "data": D25.isoformat()}, selo=_selo(ANULACAO_FORNECEDOR,
                                                                                  {**a.pedido, "data": D25.isoformat()}))
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=com_data), "pedido invalido")
    trocada = replace(a, tipo=RETIFICACAO_FORNECEDOR)
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=trocada), "pedido invalido")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(a, revisao=a.revisao - 1)),
            None, RevisaoDesatualizada)


def test_token_da_retificacao_amarrado_ao_pedido(cen):
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 18),
                              valor_centavos=5_000, descricao="Venda")
    oid = cen.obrigacao(12_000)
    pid = cen.pagar(oid, 12_000, data=date(2026, 11, 22)).dados["pagamento_id"]
    a, b = _previa_ret(cen, pid, data=D15, valor=12_000), _previa_ret(cen, pid, data=D10, valor=12_000)
    assert a.token_confirmacao != b.token_confirmacao
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=a, confirmacao=b.token_confirmacao),
            None, ConfirmacaoDeSaldoNegativoInvalida)


def test_replay_conflito_de_operation_id_e_previa_obsoleta(cen):
    oid, pid = _pago(cen)
    previa, n = _previa_ret(cen, pid, data=D15), cen.novo()
    r1 = cen.gestao.confirmar(operation_id=n, previa=previa)
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=n, previa=previa).replay is True and cen.marcas() == marcas
    oid2, pid2 = _pago(cen, valor_pag=1_000)
    outra = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid2, motivo="x")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=n, previa=outra), None, IdempotenciaConflito)
    velha = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid2, motivo="y")
    _anular(cen, r1.dados["pagamento_id"])                                            # o Ledger muda
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=velha), None, RevisaoDesatualizada)
    amanha = ServicoGestaoFinanceira(cen.repo, hoje=lambda: date(2026, 12, 1))
    atual = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid2, motivo="y")
    _recusa(cen, lambda: amanha.confirmar(operation_id=cen.novo(), previa=atual), "dia mudou", RevisaoDesatualizada)


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_grava_parte_da_retificacao(cen, ponto):
    oid, pid = _pago(cen)
    previa = _previa_ret(cen, pid, data=D15)
    marcas = cen.marcas()
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.gestao.confirmar(operation_id=op(8500), previa=previa)
    cen.repo._gancho = lambda nome: None
    assert cen.marcas() == marcas and _led(cen).estornos == ()


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_retificacao_vale_inteira_e_a_repeticao_e_replay(cen, ponto):
    oid, pid = _pago(cen)
    previa = _previa_ret(cen, pid, data=D15)
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.gestao.confirmar(operation_id=op(8501), previa=previa)
    cen.repo._gancho = lambda nome: None
    led = _led(cen)
    assert len(led.estornos) == 1 and len(led.pagamentos) == 2                        # as duas partes, juntas
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=op(8501), previa=previa).replay is True and cen.marcas() == marcas
    assert cen.repo.verificar_integridade()["foreign_key_violacoes"] == 0


def test_historia_pendente_bloqueia_anulacao_e_retificacao(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        e = r.carregar()
        u = g.uid
        for k, (tipo, pedido) in enumerate((
                (ANULACAO_FORNECEDOR, {"pagamento_id": u("p"), "motivo": "m"}),
                (RETIFICACAO_FORNECEDOR, {"pagamento_id": u("p"), "data": "2026-11-25", "motivo": "m", "conta_id": u("c"),
                                          "meio_id": u("m"), "valor_centavos": 100, "observacao": ""}),
                (ANULACAO_FUNCIONARIO, {"funcionario_id": u("f"), "pagamento_id": u("p"), "motivo": "m"}))):
            previa = PreviaGestao(tipo, pedido, HOJE, e.revisao, e.cabeca, selo=_selo(tipo, pedido))
            with pytest.raises(HistoriaPendente):
                svc.confirmar(operation_id=op(8600 + k), previa=previa)
        assert (r.carregar().revisao, r.carregar().cabeca) == (e.revisao, e.cabeca)


def test_tipos_novos_sao_financeiros_e_auditoria_e_chaves_ficam_integras(cen):
    for t in (ANULACAO_FORNECEDOR, RETIFICACAO_FORNECEDOR, ANULACAO_FUNCIONARIO, RETIFICACAO_FUNCIONARIO):
        assert t in rp.TIPOS_FINANCEIROS and t not in rp.TIPOS_CADASTRAIS
    oid, pid = _pago(cen)
    _retificar(cen, pid, data=D15)
    integ = cen.repo.verificar_integridade()
    assert integ["integrity_check"] == ["ok"] and integ["foreign_key_violacoes"] == 0


# ================================================================== relatórios e consultas
def test_relatorios_neutralizam_na_data_original_e_preservam_os_eventos(cen):
    oid, pid = _pago(cen)
    led0 = _led(cen)
    assert calc.pago_no_periodo(led0, INICIO, HOJE) == Decimal("40.00")
    _anular(cen, pid)
    led = _led(cen)
    assert calc.pago_no_periodo(led, INICIO, HOJE) == Decimal("0.00")                 # despesas do período: líquido zero
    assert calc.pago_no_periodo(led, PAG, PAG) == Decimal("0.00")                     # no próprio dia
    assert calc.compras_originadas_periodo(led, INICIO, HOJE) == Decimal("100.00")    # a compra continua existindo
    cs = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    hist = cs.historico_pagamentos()
    assert pid in {i.pagamento_id for i in hist.itens}                                # o original continua consultável
    extrato = cs.extrato_conta(cen.conta)
    assert sum(1 for m in extrato.linhas if m.data == PAG) == 2                   # saída e estorno no mesmo dia
    assert extrato.saldo_final_centavos == 10_000
    pend = cs.consultar_pendencias()
    assert any(getattr(i, "obrigacao_id", None) == oid for i in pend.itens)          # volta a ser pendência


def test_retificacao_altera_totais_de_periodos_passados_como_esperado(cen):
    oid, pid = _pago(cen, data=date(2026, 11, 20))
    _retificar(cen, pid, data=D10, valor=3_000)
    led = _led(cen)
    assert calc.pago_no_periodo(led, INICIO, date(2026, 11, 15)) == Decimal("30.00")  # o período anterior passa a ter a saída
    assert calc.pago_no_periodo(led, date(2026, 11, 16), HOJE) == Decimal("0.00")     # e o seguinte deixa de ter
    assert calc.pago_no_periodo(led, INICIO, HOJE) == Decimal("30.00")


# ================================================================== vínculos (contrato para a FIN-05C)
def test_vinculos_distinguem_anulacao_retificacao_estorno_e_indeterminada(cen):
    oid = cen.obrigacao(20_000)
    pa, pr, pe, ps = (cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"] for _ in range(4))
    _anular(cen, pa)
    novo = _retificar(cen, pr, data=D15, valor=1_000).dados["pagamento_id"]
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pe, data=D25, motivo="Devolvido")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    semeado = domain.Estorno(g.uid("est-semeado"), ps, PAG, Decimal("10.00"), "Legado")
    cen.semear(lambda led: replace(led, estornos=led.estornos + (semeado,)))
    v = ServicoVinculosFinanceiros(cen.repo).por_registro()
    assert (v[pa].natureza, v[pa].tipo_operacao, v[pa].data_neutralizacao, v[pa].substituto_id) == (
        vf.ANULACAO, ANULACAO_FORNECEDOR, PAG, None)
    assert (v[pr].natureza, v[pr].substituto_id, v[pr].data_registro, v[pr].data_neutralizacao, v[pr].data_substituto) == (
        vf.RETIFICACAO, novo, PAG, PAG, D15)
    assert (v[pe].natureza, v[pe].data_neutralizacao) == (vf.ESTORNO, D25)
    assert (v[ps].natureza, v[ps].tipo_operacao, v[ps].operation_id) == (vf.INDETERMINADA, None, None)  # sem marcador inventado
    assert v[pa].motivo == "Lancado por engano" and v[pa].valor_centavos == 1_000 and v[pa].especie == vf.PAGAMENTO


def test_vinculos_do_cancelamento_de_obrigacao(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=PAG, motivo="Compra desfeita")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    n = ServicoVinculosFinanceiros(cen.repo).por_registro()[pid]
    assert (n.natureza, n.data_neutralizacao) == (vf.CANCELAMENTO_OBRIGACAO, PAG)


def test_vinculos_falham_fechado_com_operacao_incoerente(cen, monkeypatch):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    estado, ops, proc = cen.repo.carregar_com_procedencia(vf.NATUREZA_POR_TIPO, vf._TABELAS_DE_ESTORNO)
    op_id, tipo, rev, dados = ops[-1]
    for ruim in ({**dados, "estorno_id": g.uid("fantasma")}, {**dados, "pagamento_id": g.uid("outro")}):
        monkeypatch.setattr(cen.repo, "carregar_com_procedencia",
                            lambda tipos, tabelas, r=ruim: (estado, ops[:-1] + ((op_id, tipo, rev, r),), proc))
        with pytest.raises(domain.ValidationError, match="incoerente"):
            ServicoVinculosFinanceiros(cen.repo).consultar_neutralizacoes()


def test_vinculos_recusam_substituto_que_nao_corrige_o_original(cen, monkeypatch):
    """A operação de retificação aponta para um pagamento existente que não tem ``corrige_id`` = original: erro."""
    oid, pid = _pago(cen)
    outro = cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"]
    _retificar(cen, pid, data=D15)
    estado, ops, proc = cen.repo.carregar_com_procedencia(vf.NATUREZA_POR_TIPO, vf._TABELAS_DE_ESTORNO)
    op_id, tipo, rev, dados = ops[-1]
    assert tipo == RETIFICACAO_FORNECEDOR
    for ruim in ({**dados, "pagamento_id": outro}, {**dados, "pagamento_corrigido_id": outro}):
        monkeypatch.setattr(cen.repo, "carregar_com_procedencia",
                            lambda tipos, tabelas, r=ruim: (estado, ops[:-1] + ((op_id, tipo, rev, r),), proc))
        with pytest.raises(domain.ValidationError, match="incoerente"):
            ServicoVinculosFinanceiros(cen.repo).consultar_neutralizacoes()


def test_carregar_com_operacoes_confere_a_auditoria(cen):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    _, ops = cen.repo.carregar_com_operacoes([ANULACAO_FORNECEDOR])
    assert [t for _, t, _, _ in ops] == [ANULACAO_FORNECEDOR]
    con = cen.repo._con
    # um registro de operação sem elo na auditoria (inserido por fora do repositório) é rejeitado
    con.execute("INSERT INTO operacao_registrada (operation_id, tipo, request_hash, revisao, resultado) VALUES (?,?,?,?,?)",
                (g.uid("intrusa"), ANULACAO_FORNECEDOR, "0" * 64, 999, "{}"))
    with pytest.raises(CadeiaInvalida):
        cen.repo.carregar_com_operacoes([ANULACAO_FORNECEDOR])


# ================================================================== pagamento de funcionário
@pytest.fixture
def func(tmp_path, relogio):
    from tests.test_estornos_funcionarios import _pago as _pago_func
    from tests.test_pagamentos_funcionarios import CONTA, MEIO, CATEGORIA
    with RepositorioSqlite.criar(tmp_path / "func.sqlite", data_corte=g.CORTE, relogio=relogio) as r:
        fid, pid = _pago_func(r)                                                     # 40,00 em 01/06/2026
        hoje = date(2026, 10, 13)
        yield type("F", (), dict(repo=r, fid=fid, pid=pid, hoje=hoje, conta=CONTA, meio=MEIO, categoria=CATEGORIA,
                                 dia=date(2026, 6, 1),
                                 svc=ServicoGestaoFinanceira(r, hoje=lambda: hoje, agora=lambda: "2026-10-13T12:00:00+00:00")))


def _ret_func(f, *, data, valor=4_000, n=8800, **kw):
    campos = dict(funcionario_id=f.fid, pagamento_id=f.pid, data=data, motivo="Data errada", conta_id=f.conta,
                  meio_id=f.meio, categoria_id=f.categoria, valor_centavos=valor, observacao="")
    campos.update(kw)
    previa = f.svc.previa_retificacao_pagamento_funcionario(**campos)
    return f.svc.confirmar(operation_id=op(n), previa=previa, confirmacao=previa.token_confirmacao), previa


def _marcas_f(f):
    e = f.repo.carregar()
    return e.revisao, e.cabeca, e.ledger


def test_anulacao_de_pagamento_de_funcionario_inclusive_inativo(func):
    from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
    f = func
    e = f.repo.carregar()
    ServicoFuncionarios(f.repo).alterar_situacao_funcionario(operation_id=op(8790), funcionario_id=f.fid, ativo=False,
                                                             esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    previa = f.svc.previa_anulacao_pagamento_funcionario(funcionario_id=f.fid, pagamento_id=f.pid, motivo="Engano")
    assert dict(previa.datas) == {"original": f.dia, "anulacao": f.dia}
    res = f.svc.confirmar(operation_id=op(8791), previa=previa)
    led = f.repo.carregar().ledger
    est = led.estornos[-1]
    assert (est.pagamento_id, est.data, res.dados["operacao_original_id"]) == (f.pid, f.dia, led.pagamentos[-1].operacao_id)
    assert calc.saldo_real(led, f.conta, f.dia) == calc.saldo_real(led, f.conta, date(2026, 5, 31))
    itens = {i.pagamento_id: i for i in ServicoHistoricoFuncionarios(f.repo).historico(f.fid).itens}
    assert (itens[f.pid].situacao, itens[f.pid].estorno_data) == ("estornado", f.dia)
    with pytest.raises(domain.ValidationError, match="ja estornado"):
        f.svc.previa_anulacao_pagamento_funcionario(funcionario_id=f.fid, pagamento_id=f.pid, motivo="De novo")
    with pytest.raises(domain.ValidationError, match="nao pertence|inexistente"):
        f.svc.previa_anulacao_pagamento_funcionario(funcionario_id=g.uid("outro"), pagamento_id=f.pid, motivo="x")


def test_retificacao_de_funcionario_na_mesma_data_e_em_data_posterior(func):
    f = func
    res, previa = _ret_func(f, data=f.dia, valor=3_000)
    led = f.repo.carregar().ledger
    est, novo, op_ = led.estornos[-1], led.pagamentos[-1], led.operacoes[-1]
    assert (est.data, novo.data, novo.corrige_id, novo.valor) == (f.dia, f.dia, f.pid, Decimal("30.00"))
    assert op_.tipo == "correcao_pagamento_funcionario" and op_.pagamento_id == novo.id
    assert [r[0] for r in f.repo._con.execute("SELECT tipo FROM auditoria ORDER BY seq")][-1] == RETIFICACAO_FUNCIONARIO
    # retificação seguinte, do substituto, para data posterior
    previa2 = f.svc.previa_retificacao_pagamento_funcionario(
        funcionario_id=f.fid, pagamento_id=novo.id, data=date(2026, 7, 1), motivo="Pago depois", conta_id=f.conta,
        meio_id=f.meio, categoria_id=f.categoria, valor_centavos=3_000)
    f.svc.confirmar(operation_id=op(8802), previa=previa2, confirmacao=previa2.token_confirmacao)
    led = f.repo.carregar().ledger
    assert (led.estornos[-1].pagamento_id, led.estornos[-1].data) == (novo.id, f.dia)
    assert (led.pagamentos[-1].data, led.pagamentos[-1].corrige_id) == (date(2026, 7, 1), novo.id)
    assert calc.saldo_real(led, f.conta, date(2026, 6, 15)) == calc.saldo_real(led, f.conta, date(2026, 5, 31))


def test_retificacao_de_funcionario_para_data_anterior_e_recusada_sem_gravar(func):
    f = func
    marcas = _marcas_f(f)
    with pytest.raises(domain.ValidationError, match="data anterior ao pagamento original ainda nao e suportada"):
        _ret_func(f, data=date(2026, 5, 20))
    for kw, trecho in ((dict(data=f.dia), "retificacao: sem alteracao"), (dict(data=date(2026, 10, 14)), "data futura"),
                       (dict(data=f.dia, motivo=" "), "motivo")):
        with pytest.raises(domain.ValidationError, match=trecho):
            _ret_func(f, **kw)
    assert _marcas_f(f) == marcas


def test_retificacao_de_funcionario_replay(func):
    f = func
    res, previa = _ret_func(f, data=date(2026, 6, 10))
    rev = f.repo.carregar().revisao
    assert f.svc.confirmar(operation_id=op(8800), previa=previa,
                           confirmacao=previa.token_confirmacao).replay is True
    assert f.repo.carregar().revisao == rev
    v = ServicoVinculosFinanceiros(f.repo).por_registro()[f.pid]
    assert (v.natureza, v.data_neutralizacao, v.data_substituto) == (vf.RETIFICACAO, f.dia, date(2026, 6, 10))


# ================================================================== cancelamento retroativo de obrigação
def test_cancelamento_retroativo_sem_pagamentos_na_data_de_origem(cen):
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 5))
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=date(2026, 11, 5), motivo="Lancada errada")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    assert (ob.estado_operacional, ob.data_cancelamento) == ("cancelada", date(2026, 11, 5))
    assert calc.compras_originadas_periodo(_led(cen), INICIO, HOJE) == Decimal("0.00")


def test_cancelamento_retroativo_com_pagamentos_respeita_as_datas_dos_eventos(cen):
    oid, pid = _pago(cen)
    _recusa(cen, lambda: cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D15, motivo="x"),
            "anterior a data de um pagamento")
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=PAG, motivo="Desfeita")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    est = _led(cen).estornos[-1]
    assert (est.pagamento_id, est.data) == (pid, PAG)                                 # nunca antes do próprio pagamento
    assert _saldos(cen, PAG, HOJE) == [Decimal("100.00"), Decimal("100.00")]
