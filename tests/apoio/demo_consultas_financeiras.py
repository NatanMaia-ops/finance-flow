"""Demonstração desktop sintética do DEV-01C2 (Pendências e Pagamentos + Funcionários).

Cria um banco SQLite exclusivamente em diretório temporário com dados sintéticos cobrindo:
- Contas financeiras com saldo bancário real e cheques emitidos a compensar.
- Obrigações de fornecedores em todos os estados (pendente vencida, vencendo hoje, próximos 7 e 30 dias, parcial,
  em compensação por cheque, quitada e cancelada).
- Pagamentos de fornecedores (comuns, estornado e cheques emitido, compensado e cancelado).
- Funcionários (ativo e inativo) com pagamento avulso ativo e pagamento avulso estornado.
Não abre nem acessa nenhum banco existente ou dado real.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
import sys
import tempfile

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

import flet as ft

from casa_v2.aplicacao.estornos_funcionarios import ServicoEstornosFuncionarios
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.pagamentos_funcionarios import ServicoPagamentosFuncionarios
from casa_v2.dominio import domain as d
from casa_v2.navegacao import AplicacaoCasaDoLeite
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import op, semear

HOJE_SINTETICO = date(2026, 10, 13)
AGORA_SINTETICO = "2026-10-13T12:00:00+00:00"


def construir_ledger_demo() -> d.Ledger:
    base = g.base()
    fornecedores = (
        d.Fornecedor(g.uid("forn0"), "Fazenda Bela Vista (Leite Cru)"),
        d.Fornecedor(g.uid("forn1"), "Cooperativa Agro Sul (Insumos)"),
        d.Fornecedor(g.uid("forn2"), "Embalagens Serra (Potes e Rótulos)"),
        d.Fornecedor(g.uid("forn3"), "Energia Rural Distribuidora"),
        d.Fornecedor(g.uid("forn4"), "Transporte Frio Antigo", ativo=False),
    )
    categorias = (
        d.Categoria(g.uid("cat0"), "Matéria-prima"),
        d.Categoria(g.uid("cat1"), "Embalagens e insumos"),
        d.Categoria(g.uid("cat2"), "Despesas operacionais"),
    )
    contas = (
        d.ContaFinanceira(g.uid("conta0"), "Caixa Interno", "caixa", Decimal("2500.00"), g.CORTE),
        d.ContaFinanceira(g.uid("conta1"), "Conta Cooperativa", "banco", Decimal("18000.00"), g.CORTE),
    )
    entradas = (
        d.Entrada(g.uid("ent1"), date(2026, 9, 25), g.uid("conta1"), g.uid("pix"), Decimal("4200.00"),
                  "Recebimento sintético lote queijo"),
    )
    obrigacoes = (
        # 1. Vencida (PENDENTE)
        d.Obrigacao(g.uid("ob_vencida"), date(2026, 9, 15), g.uid("forn0"), g.uid("cat0"),
                    "Coleta quinzenal setembro", Decimal("3200.00"), date(2026, 10, 5), "20 dias"),
        # 2. Vence hoje (PENDENTE)
        d.Obrigacao(g.uid("ob_hoje"), date(2026, 10, 1), g.uid("forn3"), g.uid("cat2"),
                    "Fatura energia outubro", Decimal("1450.00"), HOJE_SINTETICO, "À vista"),
        # 3. Próximos 7 dias (PARCIAL)
        d.Obrigacao(g.uid("ob_parcial_7d"), date(2026, 10, 2), g.uid("forn1"), g.uid("cat1"),
                    "Fermento lácteo e salmoura", Decimal("2000.00"), date(2026, 10, 18), "16 dias"),
        # 4. Próximos 30 dias (PENDENTE)
        d.Obrigacao(g.uid("ob_30d"), date(2026, 10, 5), g.uid("forn2"), g.uid("cat1"),
                    "Bobinas plásticas sintéticas", Decimal("1800.00"), date(2026, 11, 2), "28 dias"),
        # 5. Em compensação com cheque emitido
        d.Obrigacao(g.uid("ob_cheque_pend"), date(2026, 10, 3), g.uid("forn0"), g.uid("cat0"),
                    "Complemento leite primeira semana", Decimal("2600.00"), date(2026, 10, 20), "Cheque pré"),
        # 6. Quitada (com cheque já compensado)
        d.Obrigacao(g.uid("ob_quitada"), date(2026, 9, 1), g.uid("forn2"), g.uid("cat1"),
                    "Caixas térmicas sintéticas", Decimal("1100.00"), date(2026, 9, 20), "Cheque"),
        # 7. Cancelada sem saldo líquido
        d.Obrigacao(g.uid("ob_cancelada"), date(2026, 9, 10), g.uid("forn4"), g.uid("cat2"),
                    "Frete cancelado por reagendamento", Decimal("650.00"), date(2026, 9, 25), "15 dias",
                    estado_operacional="cancelada", data_cancelamento=date(2026, 9, 12),
                    motivo_cancelamento="Serviço não realizado"),
        # 8. Obrigação reaberta após cancelamento de cheque e estorno de boleto
        d.Obrigacao(g.uid("ob_reaberta"), date(2026, 9, 18), g.uid("forn1"), g.uid("cat1"),
                    " Embalagens retornadas ao aberto", Decimal("900.00"), date(2026, 10, 25), "30 dias"),
    )
    pagamentos = (
        # Pagamento parcial em PIX
        d.Pagamento(g.uid("pg_parcial"), g.uid("ob_parcial_7d"), date(2026, 10, 6), g.uid("conta0"), g.uid("pix"),
                    Decimal("750.00"), "Primeira parcela sintética"),
        # Cheque emitido pendente de compensação
        d.Pagamento(g.uid("pg_ch_emitido"), g.uid("ob_cheque_pend"), date(2026, 10, 8), g.uid("conta1"),
                    g.uid("cheque"), Decimal("2600.00"), "Cheque entregue ao fornecedor",
                    cheque_numero="000412", cheque_bom_para=date(2026, 10, 25)),
        # Cheque já compensado
        d.Pagamento(g.uid("pg_ch_comp"), g.uid("ob_quitada"), date(2026, 9, 15), g.uid("conta1"),
                    g.uid("cheque"), Decimal("1100.00"), "Quitação setembro",
                    cheque_numero="000398", cheque_bom_para=date(2026, 9, 20)),
        # Pagamento comum estornado de fornecedor
        d.Pagamento(g.uid("pg_forn_est"), g.uid("ob_reaberta"), date(2026, 9, 20), g.uid("conta0"), g.uid("boleto"),
                    Decimal("400.00"), "Boleto pago em duplicidade"),
        # Cheque cancelado de fornecedor
        d.Pagamento(g.uid("pg_ch_canc"), g.uid("ob_reaberta"), date(2026, 9, 22), g.uid("conta1"), g.uid("cheque"),
                    Decimal("500.00"), "Folha substituída", cheque_numero="000401"),
    )
    estornos = (
        d.Estorno(g.uid("est_forn1"), g.uid("pg_forn_est"), date(2026, 9, 21), Decimal("400.00"),
                  "Estorno sintético por erro de código"),
    )
    cheque_eventos = (
        d.ChequeEvento(g.uid("ev_comp"), g.uid("pg_ch_comp"), "COMPENSACAO", date(2026, 9, 22), "", AGORA_SINTETICO),
        d.ChequeEvento(g.uid("ev_canc"), g.uid("pg_ch_canc"), "CANCELAMENTO", date(2026, 9, 23),
                       "Folha rasurada antes da entrega", AGORA_SINTETICO),
    )
    return replace(
        base,
        fornecedores=fornecedores,
        categorias=categorias,
        contas=contas,
        entradas=entradas,
        obrigacoes=obrigacoes,
        pagamentos=pagamentos,
        estornos=estornos,
        cheque_eventos=cheque_eventos,
    )


def preparar_repositorio_demo(pasta: Path) -> RepositorioSqlite:
    banco = pasta / "sintetico_c2.sqlite"
    repo = RepositorioSqlite.criar(banco, data_corte=g.CORTE)
    try:
        semear(repo, construir_ledger_demo())
        svc_func = ServicoFuncionarios(repo)
        f_ativo = svc_func.cadastrar_funcionario(operation_id=op(1), nome="Funcionário Sintético Ativo").dados["funcionario_id"]
        f_inat = svc_func.cadastrar_funcionario(operation_id=op(2), nome="Funcionário Sintético Inativo").dados["funcionario_id"]

        svc_pag = ServicoPagamentosFuncionarios(repo, hoje=lambda: HOJE_SINTETICO, agora=lambda: AGORA_SINTETICO)
        p1 = svc_pag.previa_pagamento(
            funcionario_id=f_ativo, conta_id=g.uid("conta0"), meio_id=g.uid("pix"), categoria_id=g.uid("cat2"),
            data=date(2026, 10, 10), valor_centavos=620_00, observacao="Diária sintética outubro",
        )
        svc_pag.registrar_pagamento(operation_id=op(3), previa=p1)

        p2 = svc_pag.previa_pagamento(
            funcionario_id=f_inat, conta_id=g.uid("conta1"), meio_id=g.uid("pix"), categoria_id=g.uid("cat2"),
            data=date(2026, 10, 4), valor_centavos=300_00, observacao="Lançamento sintético estornado",
        )
        pg_est_id = svc_pag.registrar_pagamento(operation_id=op(4), previa=p2).dados["pagamento_id"]

        svc_est = ServicoEstornosFuncionarios(repo, hoje=lambda: HOJE_SINTETICO)
        prev_est = svc_est.previa_estorno(
            funcionario_id=f_inat, pagamento_id=pg_est_id, data=date(2026, 10, 5), motivo="Valor sintético lançado em duplicidade",
        )
        svc_est.registrar_estorno(operation_id=op(5), previa=prev_est)

        lista = svc_func.listar_funcionarios()
        svc_func.alterar_situacao_funcionario(
            operation_id=op(6), funcionario_id=f_inat, ativo=False,
            esperado_revisao=lista.revisao, esperado_cabeca=lista.cabeca,
        )
    except BaseException:
        repo.fechar()
        raise
    return repo


async def main(page):
    pasta = Path(tempfile.mkdtemp(prefix="casa-c2-demo-"))
    repo = preparar_repositorio_demo(pasta)
    try:
        AplicacaoCasaDoLeite(page, repo, hoje=lambda: HOJE_SINTETICO).montar()
    except BaseException:
        repo.fechar()
        raise

    async def fechar(e):
        repo.fechar()

    page.on_close = fechar


if __name__ == "__main__":
    ft.run(main)
