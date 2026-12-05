"""FIN-01B: extrato individual da conta (``ServicoConsultasFinanceiras.extrato_conta``). Só dados sintéticos.

O Ledger sintético cobre entrada, pagamento comum e estornado, transferência nos dois sentidos (inclusive estornada) e quatro
cheques (devolvido depois de compensado, emitido, cancelado e compensado), mais uma entrada futura. Os saldos esperados foram
contados à mão (centavos) e, além disso, sempre conferidos contra ``calc.saldo_real`` no mesmo snapshot.
"""
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from casa_v2.aplicacao import consultas_financeiras as cf
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.pagamentos_funcionarios import _centavos
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain as d
from casa_v2.persistencia import testemunha
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import semear
from tests.test_historia_recuperacao import _marcas

HOJE = date(2026, 10, 13)
C0, C1 = g.uid("conta0"), g.uid("conta1")
PIX, BOLETO, CHEQUE = g.uid("pix"), g.uid("boleto"), g.uid("cheque")
AGORA = "2026-10-13T12:00:00+00:00"


def _pag(nome, data, conta, meio, centavos, **kw):
    return d.Pagamento(g.uid(nome), g.uid("ob1"), data, conta, meio, g.cents(centavos), nome, **kw)


def _ev(nome, pagamento, tipo, data, motivo=""):
    return d.ChequeEvento(g.uid(nome), g.uid(pagamento), tipo, data, motivo, AGORA)


def ledger_sintetico() -> d.Ledger:
    base = g.base()
    contas = (d.ContaFinanceira(C0, "Caixa Teste", "caixa", g.cents(100_000), g.CORTE),
              d.ContaFinanceira(C1, "Banco Teste", "banco", g.cents(50_000), g.CORTE))
    ob = d.Obrigacao(g.uid("ob1"), date(2026, 2, 1), g.uid("forn0"), g.uid("cat0"), "Compra sintética",
                     g.cents(1_000_000), date(2026, 12, 1), "30 dias")
    pagamentos = (
        _pag("pg_boleto", date(2026, 2, 10), C0, BOLETO, 10_000),
        _pag("pg_pix", date(2026, 3, 5), C0, PIX, 20_000),
        _pag("ch1", date(2026, 6, 1), C0, CHEQUE, 40_000, cheque_numero="1"),
        _pag("ch2", date(2026, 7, 1), C0, CHEQUE, 70_000, cheque_numero="2"),
        _pag("ch3", date(2026, 7, 5), C0, CHEQUE, 5_000, cheque_numero="3"),
        _pag("ch4", date(2026, 8, 1), C0, CHEQUE, 9_000, cheque_numero="4"),
    )
    return replace(
        base, contas=contas, obrigacoes=(ob,), pagamentos=pagamentos,
        entradas=(d.Entrada(g.uid("ent_a"), date(2026, 2, 10), C0, PIX, g.cents(30_000), "Venda A"),
                  d.Entrada(g.uid("ent_futura"), date(2026, 11, 1), C0, PIX, g.cents(99_900), "Venda futura")),
        estornos=(d.Estorno(g.uid("est_pix"), g.uid("pg_pix"), date(2026, 3, 7), g.cents(20_000), "Duplicidade"),),
        transferencias=(
            d.Transferencia(g.uid("t1"), date(2026, 4, 1), C0, C1, g.cents(15_000), "Reforço banco"),
            d.Transferencia(g.uid("t2"), date(2026, 4, 10), C1, C0, g.cents(8_000), "Retorno"),
            d.Transferencia(g.uid("t3"), date(2026, 5, 1), C0, C1, g.cents(6_000), "Engano"),
        ),
        estornos_transferencia=(d.EstornoTransferencia(g.uid("et3"), g.uid("t3"), date(2026, 5, 3), g.cents(6_000), "Corrigido"),),
        cheque_eventos=(
            _ev("e1c", "ch1", "COMPENSACAO", date(2026, 6, 10)),
            _ev("e1d", "ch1", "DEVOLUCAO", date(2026, 6, 20), "Sem fundos"),
            _ev("e3", "ch3", "CANCELAMENTO", date(2026, 7, 6), "Rasurado"),
            _ev("e4", "ch4", "COMPENSACAO", date(2026, 8, 5)),
        ),
    )


@pytest.fixture
def svc(repo):
    semear(repo, ledger_sintetico())
    return ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)


def _saldo_real(repo, conta, dia):
    ledger = repo.carregar().ledger
    return _centavos(calc.saldo_real(ledger, conta, dia))


# ------------------------------------------------------------------ 1. só abertura
def test_conta_so_com_abertura(repo):
    semear(repo, g.base())
    e = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(C1)
    assert e.linhas == () and e.nome == "Banco" and e.tipo_conta == "banco" and e.ativo is True
    assert e.data_abertura == g.CORTE and e.saldo_abertura_centavos == 500_000_00
    assert e.saldo_anterior_centavos == e.saldo_final_centavos == e.saldo_atual_centavos == 500_000_00
    assert (e.total_entradas_centavos, e.total_saidas_centavos, e.cheques_a_compensar_centavos) == (0, 0, 0)
    assert (e.periodo_inicio, e.periodo_fim, e.referencia) == (g.CORTE, HOJE, HOJE)


# ------------------------------------------------------------------ 3 a 7. composição das linhas e saldo acumulado
def test_linhas_da_conta_caixa_na_ordem_e_com_saldo_acumulado(svc):
    e = svc.extrato_conta(C0)
    visto = [(l.data.isoformat(), l.tipo, l.entrada_centavos, l.saida_centavos, l.saldo_centavos, l.informativa)
             for l in e.linhas]
    assert visto == [
        ("2026-02-10", cf.EXTRATO_ENTRADA, 30_000, 0, 130_000, False),
        ("2026-02-10", cf.EXTRATO_PAGAMENTO_FORNECEDOR, 0, 10_000, 120_000, False),     # crédito antes do débito no dia
        ("2026-03-05", cf.EXTRATO_PAGAMENTO_FORNECEDOR, 0, 20_000, 100_000, False),
        ("2026-03-07", cf.EXTRATO_ESTORNO_PAGAMENTO, 20_000, 0, 120_000, False),
        ("2026-04-01", cf.EXTRATO_TRANSFERENCIA_ENVIADA, 0, 15_000, 105_000, False),
        ("2026-04-10", cf.EXTRATO_TRANSFERENCIA_RECEBIDA, 8_000, 0, 113_000, False),
        ("2026-05-01", cf.EXTRATO_TRANSFERENCIA_ENVIADA, 0, 6_000, 107_000, False),
        ("2026-05-03", cf.EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA, 6_000, 0, 113_000, False),
        ("2026-06-01", cf.EXTRATO_CHEQUE_EMITIDO, 0, 0, 113_000, True),
        ("2026-06-10", cf.EXTRATO_CHEQUE_COMPENSADO, 0, 40_000, 73_000, False),
        ("2026-06-20", cf.EXTRATO_CHEQUE_DEVOLVIDO_APOS_COMPENSACAO, 40_000, 0, 113_000, False),
        ("2026-07-01", cf.EXTRATO_CHEQUE_EMITIDO, 0, 0, 113_000, True),
        ("2026-07-05", cf.EXTRATO_CHEQUE_EMITIDO, 0, 0, 113_000, True),
        ("2026-07-06", cf.EXTRATO_CHEQUE_CANCELADO, 0, 0, 113_000, True),
        ("2026-08-01", cf.EXTRATO_CHEQUE_EMITIDO, 0, 0, 113_000, True),
        ("2026-08-05", cf.EXTRATO_CHEQUE_COMPENSADO, 0, 9_000, 104_000, False),
    ]
    assert e.saldo_atual_centavos == e.saldo_final_centavos == 104_000
    assert e.cheques_a_compensar_centavos == 70_000            # só o cheque 2: o 1 foi devolvido e o 3 cancelado
    assert e.total_entradas_centavos == 30_000 + 20_000 + 8_000 + 6_000 + 40_000
    assert e.total_saidas_centavos == 10_000 + 20_000 + 15_000 + 6_000 + 40_000 + 9_000
    assert e.saldo_anterior_centavos + e.total_entradas_centavos - e.total_saidas_centavos == e.saldo_final_centavos


def test_linhas_informativas_trazem_o_valor_nominal_do_cheque_sem_efeito(svc):
    e = svc.extrato_conta(C0)
    emitidos = [l for l in e.linhas if l.tipo == cf.EXTRATO_CHEQUE_EMITIDO]
    assert [l.valor_informativo_centavos for l in emitidos] == [40_000, 70_000, 5_000, 9_000]
    assert all(l.entrada_centavos == l.saida_centavos == 0 for l in e.linhas if l.informativa)
    assert all(l.valor_informativo_centavos is None for l in e.linhas if not l.informativa)


def test_transferencias_nos_dois_sentidos_e_estornada_na_conta_de_destino(svc):
    e = svc.extrato_conta(C1)
    assert [(l.tipo, l.entrada_centavos, l.saida_centavos, l.saldo_centavos) for l in e.linhas] == [
        (cf.EXTRATO_TRANSFERENCIA_RECEBIDA, 15_000, 0, 65_000),
        (cf.EXTRATO_TRANSFERENCIA_ENVIADA, 0, 8_000, 57_000),
        (cf.EXTRATO_TRANSFERENCIA_RECEBIDA, 6_000, 0, 63_000),
        (cf.EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA, 0, 6_000, 57_000),
    ]
    assert e.saldo_atual_centavos == 57_000
    assert [l.descricao for l in e.linhas][0].startswith("De Caixa Teste")


def test_descricao_identifica_beneficiario_e_meio(svc):
    e = svc.extrato_conta(C0)
    pg = next(l for l in e.linhas if l.data == date(2026, 3, 5))
    assert "Fornecedor 0" in pg.descricao and "Compra sintética" in pg.descricao and "PIX" in pg.descricao
    est = next(l for l in e.linhas if l.tipo == cf.EXTRATO_ESTORNO_PAGAMENTO)
    assert "Duplicidade" in est.descricao


# ------------------------------------------------------------------ 8. ordenação determinística
def test_mesma_data_ordena_creditos_antes_de_debitos_e_pela_posicao_do_ledger(repo):
    base = ledger_sintetico()
    dia = date(2026, 9, 1)
    id_maior, id_menor = sorted((g.uid("ord_1"), g.uid("ord_2")), reverse=True)     # a ordem NÃO pode vir do id
    entradas = base.entradas + (
        d.Entrada(id_maior, dia, C0, PIX, g.cents(1_000), "Primeiro no ledger"),
        d.Entrada(id_menor, dia, C0, PIX, g.cents(2_000), "Depois no ledger"))
    pag = d.Pagamento(g.uid("pg_dia"), g.uid("ob1"), dia, C0, PIX, g.cents(500), "dia")
    semear(repo, replace(base, entradas=entradas, pagamentos=base.pagamentos + (pag,)))
    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)
    e1 = svc.extrato_conta(C0, data_inicio=dia, data_fim=dia)
    assert [l.tipo for l in e1.linhas] == [cf.EXTRATO_ENTRADA, cf.EXTRATO_ENTRADA, cf.EXTRATO_PAGAMENTO_FORNECEDOR]
    assert [l.entrada_centavos for l in e1.linhas] == [1_000, 2_000, 0]          # posição do ledger, e o débito por último
    assert svc.extrato_conta(C0, data_inicio=dia, data_fim=dia) == e1             # repetível, sem aleatoriedade


# ------------------------------------------------------------------ 9, 10, 2. períodos
def test_periodo_historico_tem_saldo_anterior_e_final_do_proprio_periodo(svc, repo):
    e = svc.extrato_conta(C0, data_inicio=date(2026, 3, 6), data_fim=date(2026, 4, 30))
    assert e.saldo_anterior_centavos == 100_000                   # fim de 05/03: 1000 + 300 - 100 - 200
    assert [l.tipo for l in e.linhas] == [cf.EXTRATO_ESTORNO_PAGAMENTO, cf.EXTRATO_TRANSFERENCIA_ENVIADA,
                                          cf.EXTRATO_TRANSFERENCIA_RECEBIDA]
    assert e.saldo_final_centavos == 113_000 != e.saldo_atual_centavos   # o final do período não é o saldo de hoje
    assert e.saldo_atual_centavos == 104_000
    assert e.saldo_anterior_centavos == _saldo_real(repo, C0, date(2026, 3, 5))
    assert e.saldo_final_centavos == _saldo_real(repo, C0, date(2026, 4, 30))
    assert (e.total_entradas_centavos, e.total_saidas_centavos) == (28_000, 15_000)


def test_periodo_sem_movimentacao_mantem_o_saldo(svc):
    e = svc.extrato_conta(C0, data_inicio=date(2026, 9, 1), data_fim=date(2026, 9, 30))
    assert e.linhas == () and e.saldo_anterior_centavos == e.saldo_final_centavos == 104_000
    assert (e.total_entradas_centavos, e.total_saidas_centavos) == (0, 0)


def test_inicio_no_primeiro_dia_de_um_evento_o_inclui_e_o_fim_tambem(svc):
    e = svc.extrato_conta(C0, data_inicio=date(2026, 3, 7), data_fim=date(2026, 3, 7))
    assert [l.tipo for l in e.linhas] == [cf.EXTRATO_ESTORNO_PAGAMENTO]
    assert e.saldo_anterior_centavos == 100_000 and e.saldo_final_centavos == 120_000


def test_inicio_anterior_a_abertura_comeca_na_abertura(svc):
    e = svc.extrato_conta(C0, data_inicio=date(2025, 6, 1), data_fim=date(2026, 2, 9))
    assert e.periodo_inicio == g.CORTE and e.saldo_anterior_centavos == e.saldo_abertura_centavos == 100_000
    assert e.linhas == () and e.saldo_final_centavos == 100_000


def test_abertura_no_primeiro_dia_do_periodo_e_eventos_do_dia_da_abertura(repo):
    base = ledger_sintetico()
    entrada = d.Entrada(g.uid("ent_abertura"), g.CORTE, C0, PIX, g.cents(500), "No dia da abertura")
    semear(repo, replace(base, entradas=(entrada,) + base.entradas))
    e = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(C0, data_inicio=g.CORTE, data_fim=g.CORTE)
    assert [l.saldo_centavos for l in e.linhas] == [100_500] and e.saldo_anterior_centavos == 100_000
    assert e.saldo_final_centavos == _saldo_real(repo, C0, g.CORTE)


# ------------------------------------------------------------------ 11. eventos posteriores à referência
def test_eventos_posteriores_a_referencia_ficam_de_fora(svc):
    e = svc.extrato_conta(C0, data_fim=date(2026, 12, 31))
    assert e.periodo_fim == HOJE                                  # o período é cortado na referência
    assert all(l.data <= HOJE for l in e.linhas) and e.saldo_final_centavos == e.saldo_atual_centavos == 104_000
    assert not any(l.descricao.startswith("Venda futura") for l in e.linhas)


def test_estornos_posteriores_a_referencia_nao_entram(svc, repo):
    e = svc.extrato_conta(C0, referencia=date(2026, 3, 6))             # pago em 05/03, estornado só em 07/03
    assert e.saldo_atual_centavos == 100_000 == _saldo_real(repo, C0, date(2026, 3, 6))
    assert cf.EXTRATO_ESTORNO_PAGAMENTO not in {l.tipo for l in e.linhas}
    e = svc.extrato_conta(C0, referencia=date(2026, 5, 2))             # transferida em 01/05, estornada só em 03/05
    assert e.saldo_atual_centavos == 107_000 == _saldo_real(repo, C0, date(2026, 5, 2))
    assert cf.EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA not in {l.tipo for l in e.linhas}
    assert svc.extrato_conta(C1, referencia=date(2026, 5, 2)).saldo_atual_centavos == 63_000


def test_referencia_explicita_muda_o_estado_dos_cheques_e_o_saldo(svc, repo):
    e = svc.extrato_conta(C0, referencia=date(2026, 6, 15))
    assert e.saldo_atual_centavos == 73_000                       # cheque 1 compensado e ainda não devolvido
    assert e.cheques_a_compensar_centavos == 0 and e.linhas[-1].data == date(2026, 6, 10)
    assert e.saldo_atual_centavos == _saldo_real(repo, C0, date(2026, 6, 15))
    depois = svc.extrato_conta(C0, referencia=date(2026, 11, 2))  # a entrada futura passa a valer
    assert depois.saldo_atual_centavos == 104_000 + 99_900 == _saldo_real(repo, C0, date(2026, 11, 2))


# ------------------------------------------------------------------ 12 e 13. parâmetros inválidos e limites
@pytest.mark.parametrize("conta", ["x", "", None, 7, "00000000-0000-0000-0000-00000000000"])
def test_conta_com_identificador_invalido(svc, conta):
    with pytest.raises(d.ValidationError):
        svc.extrato_conta(conta)


def test_conta_ausente_e_recusada_como_identificador_invalido_e_nao_como_inexistente(svc):
    with pytest.raises(d.ValidationError, match="UUID canonico"):
        svc.extrato_conta(None)


def test_conta_inexistente(svc):
    with pytest.raises(d.ValidationError, match="conta inexistente"):
        svc.extrato_conta(g.uid("nao_existe"))


@pytest.mark.parametrize("kw", [
    {"data_inicio": datetime(2026, 3, 1)}, {"data_fim": "2026-03-01"}, {"data_inicio": 20260301}, {"referencia": datetime(2026, 3, 1)}])
def test_datas_que_nao_sao_date_sao_recusadas(svc, kw):
    with pytest.raises(d.ValidationError):
        svc.extrato_conta(C0, **kw)


def test_periodo_invertido_inicio_futuro_fim_antes_da_abertura_e_conta_ainda_nao_aberta(svc):
    with pytest.raises(d.ValidationError, match="inicio posterior ao fim"):
        svc.extrato_conta(C0, data_inicio=date(2026, 5, 2), data_fim=date(2026, 5, 1))
    with pytest.raises(d.ValidationError, match="inicio posterior a referencia"):
        svc.extrato_conta(C0, data_inicio=date(2026, 10, 14))
    with pytest.raises(d.ValidationError, match="anterior a abertura"):
        svc.extrato_conta(C0, data_fim=date(2025, 12, 31))
    with pytest.raises(d.ValidationError, match="aberta depois da referencia"):
        svc.extrato_conta(C0, referencia=date(2025, 12, 31))


# ------------------------------------------------------------------ 14. igualdade com saldo_real em muitas datas
def _dias(inicio: date, fim: date, passo: int):
    n = (fim - inicio).days
    return [date.fromordinal(inicio.toordinal() + k) for k in range(0, n + 1, passo)]


def test_saldo_final_igual_a_saldo_real_em_toda_data_relevante(svc, repo):
    ledger = repo.carregar().ledger
    datas = set(_dias(g.CORTE, HOJE, 3))
    for conta in (C0, C1):
        datas |= {x.data for x in ledger.entradas} | {x.data for x in ledger.pagamentos} | {x.data for x in ledger.estornos}
        datas |= {x.data for x in ledger.transferencias} | {x.data for x in ledger.estornos_transferencia}
        datas |= {x.data for x in ledger.cheque_eventos}
    datas |= {date.fromordinal(x.toordinal() - 1) for x in datas if x > g.CORTE}
    for conta in (C0, C1):
        for dia in sorted(x for x in datas if g.CORTE <= x <= HOJE):
            e = svc.extrato_conta(conta, data_fim=dia)
            assert e.saldo_final_centavos == _saldo_real(repo, conta, dia), (conta, dia)
            assert e.saldo_atual_centavos == _saldo_real(repo, conta, HOJE)


def test_saldo_anterior_igual_a_saldo_real_da_vespera_em_toda_data_de_inicio(svc, repo):
    for dia in _dias(date(2026, 1, 2), HOJE, 5):
        e = svc.extrato_conta(C0, data_inicio=dia)
        assert e.saldo_anterior_centavos == _saldo_real(repo, C0, date.fromordinal(dia.toordinal() - 1)), dia
        assert e.saldo_anterior_centavos + e.total_entradas_centavos - e.total_saidas_centavos == e.saldo_final_centavos


def test_contas_da_demonstracao_com_funcionario_cheque_e_estorno_fecham_com_saldo_real(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        svc = ServicoConsultasFinanceiras(repo, hoje=lambda: demo.HOJE_SINTETICO)
        vistos = set()
        for conta in (g.uid("conta0"), g.uid("conta1")):
            for dia in _dias(g.CORTE, demo.HOJE_SINTETICO, 4) + [demo.HOJE_SINTETICO]:
                e = svc.extrato_conta(conta, data_fim=dia)
                assert e.saldo_final_centavos == _saldo_real(repo, conta, dia), (conta, dia)
                vistos |= {l.tipo for l in e.linhas}
        assert {cf.EXTRATO_PAGAMENTO_FUNCIONARIO, cf.EXTRATO_PAGAMENTO_FORNECEDOR, cf.EXTRATO_ESTORNO_PAGAMENTO,
                cf.EXTRATO_CHEQUE_COMPENSADO, cf.EXTRATO_CHEQUE_CANCELADO, cf.EXTRATO_ENTRADA} <= vistos
    finally:
        repo.fechar()


# ------------------------------------------------------------------ 15. falha controlada em divergência
def test_divergencia_com_saldo_real_falha_sem_devolver_valores(svc, monkeypatch):
    real = calc.saldo_real
    monkeypatch.setattr(cf.calc, "saldo_real", lambda *a, **k: real(*a, **k) + Decimal("0.01"))
    with pytest.raises(d.ValidationError, match="divergencia") as erro:
        svc.extrato_conta(C0)
    assert not any(ch.isdigit() for ch in str(erro.value).replace("extrato", ""))      # nenhum valor na mensagem


def test_divergencia_do_saldo_anterior_e_do_final_tambem_falham(svc, monkeypatch):
    real = calc.saldo_real
    alvo = date(2026, 3, 5)                                       # a véspera do início pedido
    monkeypatch.setattr(cf.calc, "saldo_real",
                        lambda l, c, dia, **k: real(l, c, dia, **k) + (Decimal("1.00") if dia == alvo else 0))
    with pytest.raises(d.ValidationError, match=r"divergencia.*anterior"):
        svc.extrato_conta(C0, data_inicio=date(2026, 3, 6))
    monkeypatch.setattr(cf.calc, "saldo_real",
                        lambda l, c, dia, **k: real(l, c, dia, **k) + (Decimal("1.00") if dia == date(2026, 4, 30) else 0))
    with pytest.raises(d.ValidationError, match=r"divergencia.*final"):
        svc.extrato_conta(C0, data_fim=date(2026, 4, 30))


def test_divergencia_so_do_saldo_atual_tambem_falha_com_periodo_anterior_a_hoje(svc, monkeypatch):
    real = calc.saldo_real
    monkeypatch.setattr(cf.calc, "saldo_real",
                        lambda l, c, dia, **k: real(l, c, dia, **k) + (Decimal("1.00") if dia == HOJE else 0))
    with pytest.raises(d.ValidationError, match=r"divergencia.*atual"):
        svc.extrato_conta(C0, data_fim=date(2026, 4, 30))


def test_evento_omitido_na_composicao_e_detectado(svc, monkeypatch):
    original = cf._eventos_do_extrato
    monkeypatch.setattr(cf, "_eventos_do_extrato", lambda *a: [e for e in original(*a) if e.tipo != cf.EXTRATO_ESTORNO_PAGAMENTO])
    with pytest.raises(d.ValidationError, match="divergencia"):
        svc.extrato_conta(C0)


# ------------------------------------------------------------------ 16 e 17. somente leitura
def test_consulta_nao_escreve_e_preserva_revisao_cabeca_e_testemunha(svc, repo):
    marcas = _marcas(repo)
    arquivo = testemunha.caminho_de(repo.caminho)
    antes = arquivo.read_bytes()
    marco = testemunha.ler(repo.caminho)
    e = svc.extrato_conta(C0, data_inicio=date(2026, 3, 1))
    svc.extrato_conta(C1)
    assert (e.revisao, e.cabeca) == marcas[:2]
    assert _marcas(repo) == marcas and arquivo.read_bytes() == antes and testemunha.ler(repo.caminho) == marco
    assert repo._con.in_transaction is False
    assert repo.verificar_integridade()["revisao"] == marcas[0]


def test_resultado_e_imutavel(svc):
    e = svc.extrato_conta(C0)
    with pytest.raises(Exception):
        e.saldo_final_centavos = 1
    with pytest.raises(Exception):
        e.linhas[0].saldo_centavos = 1
    assert isinstance(e.linhas, tuple) and all(type(v) is int for v in (e.saldo_final_centavos, e.saldo_atual_centavos))


def test_consulta_continua_disponivel_com_historia_pendente(svc, repo):
    from tests.test_historia_recuperacao import _evento_legado
    _evento_legado(repo)
    assert repo.situacao_recuperacao().pendente is True
    assert svc.extrato_conta(C0).saldo_atual_centavos == 104_000
