"""DEV-01C2: testes do serviço de consultas financeiras centralizadas (posição, pendências, histórico e cadastros).

Usa exclusivamente bancos SQLite temporários e dados sintéticos. Verifica equivalência com ``calculations``, exclusão de
obrigações técnicas de funcionários, distinção entre saldo real e cheques a compensar, estados de cheque e estornos,
disponibilidade durante história pendente e ausência absoluta de escrita/alteração de revisão.
"""
from dataclasses import fields, replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from casa_v2.aplicacao.consultas_financeiras import (
    SITUACAO_CHEQUE_CANCELADO,
    SITUACAO_CHEQUE_COMPENSADO,
    SITUACAO_CHEQUE_DEVOLVIDO,
    SITUACAO_CHEQUE_EMITIDO,
    SITUACAO_PAGAMENTO_ATIVO,
    SITUACAO_PAGAMENTO_ESTORNADO,
    TIPO_FORNECEDOR,
    TIPO_FUNCIONARIO,
    PosicaoConta,
    ServicoConsultasFinanceiras,
)
from casa_v2.aplicacao.estornos_funcionarios import ServicoEstornosFuncionarios
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.pagamentos_funcionarios import ServicoPagamentosFuncionarios
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain as d
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_historia_recuperacao import _evento_legado, _marcas

HOJE = date(2026, 10, 13)
AGORA = "2026-10-13T12:00:00+00:00"


@pytest.fixture
def repo_rico(tmp_path):
    r = demo.preparar_repositorio_demo(tmp_path)
    yield r
    r.fechar()


# ================================================================== posição financeira
def test_posicao_financeira_por_conta_e_consolidada_bate_com_calculations(repo_rico):
    antes = _marcas(repo_rico)
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    pos = svc.posicao_financeira()
    ledger = repo_rico.carregar().ledger

    assert pos.referencia == HOJE
    assert pos.revisao == antes[0] and pos.cabeca == antes[1]
    assert len(pos.contas) == 2

    # Caixa Interno: abertura 2500,00 - parcial PIX 750,00 -boleto 400,00 + estorno 400,00 - func 620,00 = 1130,00
    c0, c1 = pos.contas
    assert c0.nome == "Caixa Interno" and c0.ativo is True
    assert c0.saldo_real_centavos == 1130_00
    assert c0.cheques_a_compensar_centavos == 0
    assert c0.saldo_apos_cheques_centavos == 1130_00

    # Conta Cooperativa: 18000 + entrada 4200 - cheque comp 1100 - func(300)+est(300) = 21100; cheque emitido = 2600
    assert c1.nome == "Conta Cooperativa" and c1.ativo is True
    assert c1.saldo_real_centavos == 21100_00
    assert c1.cheques_a_compensar_centavos == 2600_00
    assert c1.saldo_apos_cheques_centavos == 18500_00

    # Consolidados batem exatamente com calculations
    assert pos.saldo_real_consolidado_centavos == int(calc.saldo_real_consolidado(ledger, HOJE).scaleb(2)) == 22230_00
    assert pos.cheques_a_compensar_total_centavos == int(calc.cheques_a_compensar_total(ledger, HOJE).scaleb(2)) == 2600_00
    # Pendências abertas: 3200 + 1450 + (2000-750=1250) + 1800 + 900 = 8600,00 (ob_cheque_pend tem saldo_aberto 0!)
    assert pos.total_pendencias_fornecedores_centavos == int(calc.total_pendencias_fornecedores(ledger, HOJE).scaleb(2)) == 8600_00
    assert pos.disponivel_operacional_centavos == int(calc.disponivel_operacional(ledger, HOJE).scaleb(2)) == 11030_00
    assert _marcas(repo_rico) == antes


def test_disponivel_operacional_nao_existe_como_campo_individual_de_conta():
    nomes_campos = {f.name for f in fields(PosicaoConta)}
    assert "disponivel_operacional" not in nomes_campos
    assert "disponivel_operacional_centavos" not in nomes_campos


def test_posicao_com_conta_aberta_no_futuro_sem_data_corte_ignora_conta_futura(tmp_path, relogio):
    banco = tmp_path / "sem_corte.sqlite"
    with RepositorioSqlite.criar(banco, data_corte=None, relogio=relogio) as r:
        led = d.Ledger(
            contas=(
                d.ContaFinanceira(g.uid("c_atual"), "Conta Hoje", "caixa", Decimal("500.00"), date(2026, 1, 1)),
                d.ContaFinanceira(g.uid("c_futura"), "Conta Futura", "banco", Decimal("900.00"), date(2026, 12, 1)),
            ),
        )
        semear(r, led)
        pos = ServicoConsultasFinanceiras(r, hoje=lambda: HOJE).posicao_financeira()
        assert [c.nome for c in pos.contas] == ["Conta Hoje"]
        assert pos.saldo_real_consolidado_centavos == 500_00


def test_cheque_devolvido_apos_compensacao_volta_ao_saldo_real_e_reabre_pendencia(repo):
    base = g.base()
    ob = d.Obrigacao(g.uid("ob1"), date(2026, 5, 1), g.uid("forn0"), g.uid("cat0"), "Insumo", Decimal("800.00"),
                     date(2026, 5, 20), "Cheque")
    pg = d.Pagamento(g.uid("pg1"), ob.id, date(2026, 5, 5), g.uid("conta1"), g.uid("cheque"), Decimal("800.00"),
                     cheque_numero="77")
    ev1 = d.ChequeEvento(g.uid("ev1"), pg.id, "COMPENSACAO", date(2026, 5, 10), "", AGORA)
    ev2 = d.ChequeEvento(g.uid("ev2"), pg.id, "DEVOLUCAO", date(2026, 5, 12), "Sem fundos", AGORA)
    semear(repo, replace(base, obrigacoes=(ob,), pagamentos=(pg,), cheque_eventos=(ev1, ev2)))

    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)
    # Em 11/05 estava compensado: saldo real descontado, obrigação quitada
    pos_comp = svc.posicao_financeira(referencia=date(2026, 5, 11))
    c_banco = next(c for c in pos_comp.contas if c.conta_id == g.uid("conta1"))
    assert c_banco.saldo_real_centavos == 500_000_00 - 800_00
    assert svc.consultar_pendencias(referencia=date(2026, 5, 11), situacao="QUITADA").itens[0].obrigacao_id == ob.id

    # Em 13/05 foi devolvido: saldo real restaurado, cheques a compensar zero, obrigação volta a PENDENTE
    pos_dev = svc.posicao_financeira(referencia=date(2026, 5, 13))
    c_banco_dev = next(c for c in pos_dev.contas if c.conta_id == g.uid("conta1"))
    assert c_banco_dev.saldo_real_centavos == 500_000_00 and c_banco_dev.cheques_a_compensar_centavos == 0
    pend_dev = svc.consultar_pendencias(referencia=date(2026, 5, 13))
    assert [(i.obrigacao_id, i.estado, i.saldo_aberto_centavos) for i in pend_dev.itens] == [
        (ob.id, "PENDENTE", 800_00)
    ]


# ================================================================== pendências e filtros
def test_pendencias_exclui_obrigacoes_tecnicas_de_funcionarios_mesmo_estornadas(repo_rico):
    ledger = repo_rico.carregar().ledger
    tecnicas = [o for o in ledger.obrigacoes if o.natureza == "pagamento_avulso_funcionario"]
    assert len(tecnicas) == 2  # um pagamento ativo e um estornado!

    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    res = svc.consultar_pendencias()
    ids_retornados = {i.obrigacao_id for i in res.itens}
    assert ids_retornados.isdisjoint({o.id for o in tecnicas})
    assert len(res.itens) == 8  # apenas as 8 obrigações reais de fornecedor


def test_pendencias_estados_e_valores_individuais(repo_rico):
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    por_id = {i.obrigacao_id: i for i in svc.consultar_pendencias().itens}

    parcial = por_id[g.uid("ob_parcial_7d")]
    assert (parcial.estado, parcial.valor_original_centavos, parcial.total_pago_liquido_centavos,
            parcial.saldo_aberto_centavos, parcial.em_aberto) == ("PARCIAL", 2000_00, 750_00, 1250_00, True)

    em_comp = por_id[g.uid("ob_cheque_pend")]
    assert (em_comp.estado, em_comp.cheques_pendentes_centavos, em_comp.total_pago_liquido_centavos,
            em_comp.saldo_aberto_centavos, em_comp.em_aberto, em_comp.janelas_vencimento) == (
        "EM_COMPENSACAO", 2600_00, 0, 0, False, ()
    )

    quitada = por_id[g.uid("ob_quitada")]
    assert (quitada.estado, quitada.total_pago_liquido_centavos, quitada.saldo_aberto_centavos,
            quitada.em_aberto, quitada.janelas_vencimento) == ("QUITADA", 1100_00, 0, False, ())

    cancelada = por_id[g.uid("ob_cancelada")]
    assert (cancelada.estado, cancelada.em_aberto, cancelada.data_cancelamento, cancelada.motivo_cancelamento) == (
        "CANCELADA", False, date(2026, 9, 12), "Serviço não realizado"
    )


def test_filtros_de_janela_situacao_fornecedor_e_periodo_nas_pendencias(repo_rico):
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)

    assert [i.obrigacao_id for i in svc.consultar_pendencias(janela="vencida").itens] == [g.uid("ob_vencida")]
    assert [i.obrigacao_id for i in svc.consultar_pendencias(janela="hoje").itens] == [g.uid("ob_hoje")]
    assert [i.obrigacao_id for i in svc.consultar_pendencias(janela="proximos_7").itens] == [g.uid("ob_parcial_7d")]
    # Próximos 30 dias inclui a de 7 dias (aninhada) + 25/10 + 02/11, e exclui EM_COMPENSACAO (20/10)
    assert [i.obrigacao_id for i in svc.consultar_pendencias(janela="proximos_30").itens] == [
        g.uid("ob_parcial_7d"), g.uid("ob_reaberta"), g.uid("ob_30d")
    ]

    for est, esperado in (
        ("PARCIAL", [g.uid("ob_parcial_7d")]),
        ("EM_COMPENSACAO", [g.uid("ob_cheque_pend")]),
        ("QUITADA", [g.uid("ob_quitada")]),
        ("CANCELADA", [g.uid("ob_cancelada")]),
    ):
        assert [i.obrigacao_id for i in svc.consultar_pendencias(situacao=est).itens] == esperado

    por_forn = svc.consultar_pendencias(fornecedor_id=g.uid("forn0"))
    assert [i.obrigacao_id for i in por_forn.itens] == [g.uid("ob_vencida"), g.uid("ob_cheque_pend")]
    assert por_forn.saldo_aberto_filtrado_centavos == 3200_00
    assert por_forn.total_pendencias_fornecedores_centavos == 8600_00

    por_periodo = svc.consultar_pendencias(vencimento_inicio=date(2026, 10, 13), vencimento_fim=date(2026, 10, 20))
    assert [i.obrigacao_id for i in por_periodo.itens] == [
        g.uid("ob_hoje"), g.uid("ob_parcial_7d"), g.uid("ob_cheque_pend")
    ]


def test_intersecao_conjuntiva_nao_vazia_nos_filtros_de_pendencias(repo):
    base = g.base()
    obrigacoes = (
        # Alvo: forn0, vencimento 17/10 (dentro de 15/10..19/10 e proximos_7), PARCIAL -> sobrevive a todos os filtros
        d.Obrigacao(g.uid("ob_alvo"), date(2026, 10, 1), g.uid("forn0"), g.uid("cat0"), "Alvo", Decimal("500.00"),
                    date(2026, 10, 17), "16d"),
        # Eliminada só por fornecedor_id (forn1, mas 17/10, proximos_7 e PARCIAL)
        d.Obrigacao(g.uid("ob_outro_forn"), date(2026, 10, 1), g.uid("forn1"), g.uid("cat0"), "Outro forn",
                    Decimal("500.00"), date(2026, 10, 17), "16d"),
        # Eliminada só por vencimento_inicio (forn0, 14/10 está em proximos_7 e é PARCIAL, mas < 15/10)
        d.Obrigacao(g.uid("ob_antes_ini"), date(2026, 10, 1), g.uid("forn0"), g.uid("cat0"), "Antes ini",
                    Decimal("500.00"), date(2026, 10, 14), "13d"),
        # Eliminada só por vencimento_fim (forn0, 20/10 ainda está em proximos_7 e é PARCIAL, mas > 19/10)
        d.Obrigacao(g.uid("ob_depois_fim"), date(2026, 10, 1), g.uid("forn0"), g.uid("cat0"), "Depois fim",
                    Decimal("500.00"), date(2026, 10, 20), "19d"),
        # Eliminada só por situacao (forn0, 17/10, proximos_7, mas PENDENTE sem pagamento)
        d.Obrigacao(g.uid("ob_pendente"), date(2026, 10, 1), g.uid("forn0"), g.uid("cat0"), "Pendente",
                    Decimal("500.00"), date(2026, 10, 17), "16d"),
        # Eliminada só por janela="proximos_7" quando o período vai de 13/10 a 19/10 (13/10 é janela "hoje", PARCIAL)
        d.Obrigacao(g.uid("ob_janela_hoje"), date(2026, 10, 1), g.uid("forn0"), g.uid("cat0"), "Hoje parcial",
                    Decimal("500.00"), HOJE, "12d"),
    )
    pagamentos = tuple(
        d.Pagamento(g.uid(f"pg_{nome}"), g.uid(nome), date(2026, 10, 5), g.uid("conta0"), g.uid("pix"),
                    Decimal("100.00"))
        for nome in ("ob_alvo", "ob_outro_forn", "ob_antes_ini", "ob_depois_fim", "ob_janela_hoje")
    )
    semear(repo, replace(base, obrigacoes=obrigacoes, pagamentos=pagamentos))
    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)

    # Interseção 1: forn0 + [15/10, 19/10] + proximos_7 + PARCIAL -> só ob_alvo (elimina forn1, <15/10, >19/10 e PENDENTE)
    r1 = svc.consultar_pendencias(
        fornecedor_id=g.uid("forn0"),
        vencimento_inicio=date(2026, 10, 15),
        vencimento_fim=date(2026, 10, 19),
        janela="proximos_7",
        situacao="PARCIAL",
    )
    assert [i.obrigacao_id for i in r1.itens] == [g.uid("ob_alvo")]

    # Interseção 2: forn0 + [13/10, 19/10] + proximos_7 + PARCIAL -> ob_janela_hoje (13/10) é eliminada exclusivamente por janela!
    r2 = svc.consultar_pendencias(
        fornecedor_id=g.uid("forn0"),
        vencimento_inicio=HOJE,
        vencimento_fim=date(2026, 10, 19),
        janela="proximos_7",
        situacao="PARCIAL",
    )
    assert [i.obrigacao_id for i in r2.itens] == [g.uid("ob_antes_ini"), g.uid("ob_alvo")]
    sem_janela = svc.consultar_pendencias(
        fornecedor_id=g.uid("forn0"),
        vencimento_inicio=HOJE,
        vencimento_fim=date(2026, 10, 19),
        janela="todas",
        situacao="PARCIAL",
    )
    assert [i.obrigacao_id for i in sem_janela.itens] == [
        g.uid("ob_janela_hoje"), g.uid("ob_antes_ini"), g.uid("ob_alvo")
    ]


def test_obrigacao_com_origem_futura_em_relacao_a_referencia_nao_aparece(repo_rico):
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    # Em 11/09/2026 apenas ob_quitada (01/09) e ob_cancelada (10/09, cancelada em 12/09 -> ainda PENDENTE em 11/09!) existem
    em_setembro = svc.consultar_pendencias(referencia=date(2026, 9, 11))
    assert [(i.obrigacao_id, i.estado) for i in em_setembro.itens] == [
        (g.uid("ob_quitada"), "PENDENTE"),
        (g.uid("ob_cancelada"), "PENDENTE"),
    ]


# ================================================================== histórico unificado
def test_historico_unificado_reune_fornecedores_e_funcionarios_sem_confundir_obrigacao_tecnica(repo_rico):
    antes = _marcas(repo_rico)
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    hist = svc.historico_pagamentos()

    assert len(hist.itens) == 7  # 5 de fornecedores + 2 de funcionários
    datas = [i.data for i in hist.itens]
    assert datas == sorted(datas)

    de_func = [i for i in hist.itens if i.tipo_beneficiario == TIPO_FUNCIONARIO]
    assert len(de_func) == 2
    for item in de_func:
        assert item.obrigacao_id is None and item.obrigacao_descricao is None and item.obrigacao_vencimento is None

    de_forn = [i for i in hist.itens if i.tipo_beneficiario == TIPO_FORNECEDOR]
    assert len(de_forn) == 5
    for item in de_forn:
        assert item.obrigacao_id is not None and item.obrigacao_descricao is not None

    por_pag = {i.pagamento_id: i for i in hist.itens}
    assert por_pag[g.uid("pg_parcial")].situacao == SITUACAO_PAGAMENTO_ATIVO
    assert por_pag[g.uid("pg_forn_est")].situacao == SITUACAO_PAGAMENTO_ESTORNADO
    assert por_pag[g.uid("pg_forn_est")].estorno_motivo == "Estorno sintético por erro de código"
    assert por_pag[g.uid("pg_ch_emitido")].situacao == SITUACAO_CHEQUE_EMITIDO
    assert por_pag[g.uid("pg_ch_emitido")].cheque_numero == "000412"
    assert por_pag[g.uid("pg_ch_comp")].situacao == SITUACAO_CHEQUE_COMPENSADO
    assert len(por_pag[g.uid("pg_ch_comp")].eventos_cheque) == 1
    assert por_pag[g.uid("pg_ch_canc")].situacao == SITUACAO_CHEQUE_CANCELADO
    assert por_pag[g.uid("pg_ch_canc")].eventos_cheque[0].motivo == "Folha rasurada antes da entrega"

    est_func = next(i for i in de_func if i.situacao == SITUACAO_PAGAMENTO_ESTORNADO)
    assert est_func.estorno_data == date(2026, 10, 5)
    assert "duplicidade" in est_func.estorno_motivo
    assert _marcas(repo_rico) == antes


def test_historico_com_cheque_devolvido_e_filtros_combinados(repo):
    base = g.base()
    ob = d.Obrigacao(g.uid("ob1"), date(2026, 5, 1), g.uid("forn0"), g.uid("cat0"), "Compra", Decimal("300.00"),
                     date(2026, 5, 15), "À vista")
    pg = d.Pagamento(g.uid("pg1"), ob.id, date(2026, 5, 2), g.uid("conta1"), g.uid("cheque"), Decimal("300.00"),
                     cheque_numero="99")
    ev = d.ChequeEvento(g.uid("ev1"), pg.id, "DEVOLUCAO", date(2026, 5, 6), "Alínea 11", AGORA)
    semear(repo, replace(base, obrigacoes=(ob,), pagamentos=(pg,), cheque_eventos=(ev,)))

    fid = ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Carlos").dados["funcionario_id"]
    svc_pf = ServicoPagamentosFuncionarios(repo, hoje=lambda: HOJE, agora=lambda: AGORA)
    prev = svc_pf.previa_pagamento(
        funcionario_id=fid, conta_id=g.uid("conta0"), meio_id=g.uid("pix"), categoria_id=g.uid("cat0"),
        data=date(2026, 6, 1), valor_centavos=150_00,
    )
    svc_pf.registrar_pagamento(operation_id=op(2), previa=prev)

    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)
    so_cheque = svc.historico_pagamentos(tipo_beneficiario="fornecedor")
    assert len(so_cheque.itens) == 1 and so_cheque.itens[0].situacao == SITUACAO_CHEQUE_DEVOLVIDO

    so_func = svc.historico_pagamentos(tipo_beneficiario="funcionario", beneficiario_id=fid)
    assert len(so_func.itens) == 1 and so_func.itens[0].beneficiario_nome == "Carlos"

    so_conta0 = svc.historico_pagamentos(conta_id=g.uid("conta0"))
    assert [i.beneficiario_nome for i in so_conta0.itens] == ["Carlos"]

    so_maio = svc.historico_pagamentos(data_inicio=date(2026, 5, 1), data_fim=date(2026, 5, 31))
    assert [i.pagamento_id for i in so_maio.itens] == [pg.id]


def test_intersecao_conjuntiva_nao_vazia_nos_filtros_do_historico(repo):
    base = g.base()
    ob0 = d.Obrigacao(g.uid("ob_f0"), date(2026, 6, 1), g.uid("forn0"), g.uid("cat0"), "Forn 0", Decimal("900.00"),
                      date(2026, 6, 30), "30d")
    ob1 = d.Obrigacao(g.uid("ob_f1"), date(2026, 6, 1), g.uid("forn1"), g.uid("cat0"), "Forn 1", Decimal("500.00"),
                      date(2026, 6, 30), "30d")
    pagamentos = (
        # Alvo: forn0, conta0, 10/06 (dentro de 05/06..20/06) -> permanece na interseção
        d.Pagamento(g.uid("pg_alvo"), ob0.id, date(2026, 6, 10), g.uid("conta0"), g.uid("pix"), Decimal("100.00")),
        # Eliminado só por data_inicio (< 05/06, mesmo forn0 e conta0)
        d.Pagamento(g.uid("pg_antes"), ob0.id, date(2026, 6, 4), g.uid("conta0"), g.uid("pix"), Decimal("100.00")),
        # Eliminado só por data_fim (> 20/06, mesmo forn0 e conta0)
        d.Pagamento(g.uid("pg_depois"), ob0.id, date(2026, 6, 21), g.uid("conta0"), g.uid("pix"), Decimal("100.00")),
        # Eliminado só por conta_id (conta1, mesmo forn0 e data 10/06)
        d.Pagamento(g.uid("pg_outra_conta"), ob0.id, date(2026, 6, 10), g.uid("conta1"), g.uid("pix"), Decimal("100.00")),
        # Eliminado só por beneficiario_id (forn1, mesma conta0 e data 10/06)
        d.Pagamento(g.uid("pg_outro_forn"), ob1.id, date(2026, 6, 10), g.uid("conta0"), g.uid("pix"), Decimal("100.00")),
    )
    semear(repo, replace(base, obrigacoes=(ob0, ob1), pagamentos=pagamentos))

    # Pagamento de funcionário na mesma data (10/06) e mesma conta (conta0): eliminado por tipo_beneficiario="fornecedor"
    fid = ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Roberto").dados["funcionario_id"]
    svc_pf = ServicoPagamentosFuncionarios(repo, hoje=lambda: HOJE, agora=lambda: AGORA)
    prev = svc_pf.previa_pagamento(
        funcionario_id=fid, conta_id=g.uid("conta0"), meio_id=g.uid("pix"), categoria_id=g.uid("cat0"),
        data=date(2026, 6, 10), valor_centavos=80_00,
    )
    pg_func_id = svc_pf.registrar_pagamento(operation_id=op(2), previa=prev).dados["pagamento_id"]

    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)

    # Interseção completa (período + tipo_beneficiario + conta + beneficiário)
    completo = svc.historico_pagamentos(
        data_inicio=date(2026, 6, 5),
        data_fim=date(2026, 6, 20),
        tipo_beneficiario="fornecedor",
        conta_id=g.uid("conta0"),
        beneficiario_id=g.uid("forn0"),
    )
    assert [i.pagamento_id for i in completo.itens] == [g.uid("pg_alvo")]

    # Sem beneficiario_id, tipo_beneficiario="fornecedor" elimina exclusivamente pg_func_id na mesma conta e período
    sem_ben = svc.historico_pagamentos(
        data_inicio=date(2026, 6, 5),
        data_fim=date(2026, 6, 20),
        tipo_beneficiario="fornecedor",
        conta_id=g.uid("conta0"),
    )
    assert [i.pagamento_id for i in sem_ben.itens] == [g.uid("pg_alvo"), g.uid("pg_outro_forn")]
    assert pg_func_id not in {i.pagamento_id for i in sem_ben.itens}


# ================================================================== cadastros, história pendente e recusas
def test_cadastros_auxiliares_e_disponibilidade_durante_historia_pendente(repo_rico):
    _evento_legado(repo_rico)  # ativa HistoriaPendente
    antes = _marcas(repo_rico)
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)

    cad_todos = svc.listar_cadastros(incluir_inativos=True)
    cad_ativos = svc.listar_cadastros(incluir_inativos=False)
    assert len(cad_todos.fornecedores) == 5 and len(cad_ativos.fornecedores) == 4
    assert len(cad_todos.funcionarios) == 2 and len(cad_ativos.funcionarios) == 1
    assert any(m.eh_cheque for m in cad_todos.meios)

    assert svc.posicao_financeira().saldo_real_consolidado_centavos == 22230_00
    assert len(svc.consultar_pendencias().itens) == 8
    assert len(svc.historico_pagamentos().itens) == 7
    assert _marcas(repo_rico) == antes


def test_entradas_invalidas_nas_consultas_falham_fechado_sem_escrever(repo_rico):
    antes = _marcas(repo_rico)
    svc = ServicoConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    fid = svc.listar_cadastros().funcionarios[0].id

    with pytest.raises(d.ValidationError, match="anterior ao corte"):
        svc.posicao_financeira(referencia=date(2025, 12, 31))
    with pytest.raises(d.ValidationError, match="date obrigatorio"):
        svc.posicao_financeira(referencia=datetime(2026, 10, 13, 10, 0))
    with pytest.raises(d.ValidationError, match="relogio"):
        ServicoConsultasFinanceiras(repo_rico, hoje=lambda: datetime(2026, 10, 13)).posicao_financeira()
    with pytest.raises(d.ValidationError, match="booleano"):
        svc.listar_cadastros(incluir_inativos=1)
    with pytest.raises(d.ValidationError, match="janela invalida"):
        svc.consultar_pendencias(janela="amanha")
    with pytest.raises(d.ValidationError, match="situacao invalida"):
        svc.consultar_pendencias(situacao="ABERTA")
    with pytest.raises(d.ValidationError, match="UUID canonico"):
        svc.consultar_pendencias(fornecedor_id="invalido")
    with pytest.raises(d.ValidationError, match="fornecedor inexistente"):
        svc.consultar_pendencias(fornecedor_id=g.uid("nao_existe"))
    with pytest.raises(d.ValidationError, match="inicio posterior ao fim"):
        svc.consultar_pendencias(vencimento_inicio=date(2026, 10, 20), vencimento_fim=date(2026, 10, 10))
    with pytest.raises(d.ValidationError, match="tipo_beneficiario invalido"):
        svc.historico_pagamentos(tipo_beneficiario="cliente")
    with pytest.raises(d.ValidationError, match="conta inexistente"):
        svc.historico_pagamentos(conta_id=g.uid("nao_existe"))
    with pytest.raises(d.ValidationError, match="beneficiario inexistente"):
        svc.historico_pagamentos(beneficiario_id=g.uid("nao_existe"))
    with pytest.raises(d.ValidationError, match="beneficiario inexistente"):
        svc.historico_pagamentos(tipo_beneficiario="fornecedor", beneficiario_id=fid)
    with pytest.raises(d.ValidationError, match="beneficiario inexistente"):
        svc.historico_pagamentos(tipo_beneficiario="funcionario", beneficiario_id=g.uid("forn0"))

    assert _marcas(repo_rico) == antes
