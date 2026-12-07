"""RC-05: "Corrigir" nas linhas do extrato da conta (Cadastros > Contas). O extrato só leva ao fluxo de retificação que já
existe em Movimentações; nenhuma regra de correção é nova. Nenhum teste abre janela; dados sintéticos."""
import asyncio
from dataclasses import replace
from datetime import date

import flet as ft

from casa_v2.aplicacao import consultas_financeiras as cf
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.dominio import domain as d
from casa_v2.interface.consultas import (ACAO_DO_EXTRATO, ACAO_ENTRADA, ACAO_PAGAMENTO, ACAO_TRANSFERENCIA,
                                         AdaptadorConsultasFinanceiras)
from tests.apoio import gerador as g
from tests.conftest import semear
from tests.test_c2_ajustes_interface import _percorrer
from tests.test_cadastros_interface import HOJE
from tests.test_extrato_conta import C0, C1, ledger_sintetico
from tests.test_extrato_interface import _abrir, _app_sintetico

ENT_A, PG_BOLETO, PG_PIX = g.uid("ent_a"), g.uid("pg_boleto"), g.uid("pg_pix")
T1, T2, T3 = g.uid("t1"), g.uid("t2"), g.uid("t3")


def _rodar(corotina):
    return asyncio.run(corotina)


def _corrigir_botoes(raiz):
    return [c for c in _percorrer(raiz) if isinstance(c, ft.OutlinedButton) and c.content == "Corrigir"]


# ------------------------------------------------------------------ serviço: só o lançamento vivo é corrigível
def test_servico_marca_corrigivel_so_o_lancamento_vivo(repo):
    semear(repo, ledger_sintetico())
    e = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(C0)
    corrigivel = {(l.tipo, l.origem_id): l.corrigivel for l in e.linhas}
    assert corrigivel[(cf.EXTRATO_ENTRADA, ENT_A)] is True
    assert corrigivel[(cf.EXTRATO_PAGAMENTO_FORNECEDOR, PG_BOLETO)] is True
    assert corrigivel[(cf.EXTRATO_PAGAMENTO_FORNECEDOR, PG_PIX)] is False          # já estornado
    assert corrigivel[(cf.EXTRATO_TRANSFERENCIA_ENVIADA, T1)] is True
    assert corrigivel[(cf.EXTRATO_TRANSFERENCIA_ENVIADA, T3)] is False             # já estornada
    assert not any(l.corrigivel for l in e.linhas if l.tipo in (
        cf.EXTRATO_ESTORNO_PAGAMENTO, cf.EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA, cf.EXTRATO_CHEQUE_EMITIDO,
        cf.EXTRATO_CHEQUE_COMPENSADO, cf.EXTRATO_CHEQUE_DEVOLVIDO_APOS_COMPENSACAO, cf.EXTRATO_CHEQUE_CANCELADO))


def test_transferencia_recebida_tambem_e_corrigivel_na_conta_de_destino(repo):
    semear(repo, ledger_sintetico())
    e = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(C0)
    assert {(l.tipo, l.origem_id): l.corrigivel for l in e.linhas}[(cf.EXTRATO_TRANSFERENCIA_RECEBIDA, T2)] is True
    e1 = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(C1)         # a mesma transferência, vista do outro lado
    assert {(l.tipo, l.origem_id): l.corrigivel for l in e1.linhas}[(cf.EXTRATO_TRANSFERENCIA_RECEBIDA, T1)] is True


def test_entrada_estornada_e_transferencia_recebida_estornada_nao_sao_corrigiveis(repo):
    base = ledger_sintetico()
    estorno_entrada = d.EstornoEntrada(g.uid("est_ent_a"), ENT_A, date(2026, 3, 1), g.cents(30_000), "Erro")
    semear(repo, replace(base, estornos_entrada=(estorno_entrada,)))
    svc = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE)
    caixa = {(l.tipo, l.origem_id): l.corrigivel for l in svc.extrato_conta(C0).linhas}
    assert caixa[(cf.EXTRATO_ENTRADA, ENT_A)] is False                                     # estornada: já foi neutralizada
    banco = {(l.tipo, l.origem_id): l.corrigivel for l in svc.extrato_conta(C1).linhas}
    assert banco[(cf.EXTRATO_TRANSFERENCIA_RECEBIDA, T3)] is False                         # t3 estornada, vista pelo destino


# ------------------------------------------------------------------ adaptador: ação e origem por tipo de linha
def test_adaptador_diz_que_fluxo_cada_linha_abre(repo):
    semear(repo, ledger_sintetico())
    visao = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_extrato(C0)
    por_origem = {l.origem_id: l.acao for l in visao.linhas}
    assert por_origem[ENT_A] == ACAO_ENTRADA and por_origem[PG_BOLETO] == ACAO_PAGAMENTO
    assert por_origem[T1] == ACAO_TRANSFERENCIA and por_origem[T2] == ACAO_TRANSFERENCIA
    assert PG_PIX in por_origem and por_origem[PG_PIX] == "" and por_origem[T3] == ""           # estornados: sem ação
    assert all(l.acao == "" for l in visao.linhas if l.informativa or l.tipo.startswith(("Estorno", "Cheque")))
    assert ACAO_DO_EXTRATO[cf.EXTRATO_PAGAMENTO_FUNCIONARIO] == ACAO_PAGAMENTO               # o mesmo fluxo atende o funcionário


# ------------------------------------------------------------------ tela: botão por linha e despacho ao fluxo existente
def test_extrato_oferece_corrigir_so_nas_linhas_com_acao_e_so_com_destino(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, C0)
        com_acao = [l for l in contas.extrato.extrato.linhas if l.acao]
        assert len(com_acao) >= 4 and len(_corrigir_botoes(contas.extrato.lista)) == len(com_acao)
        contas.extrato.ao_corrigir = None                  # sem destino (extrato isolado): volta a ser só consulta
        contas.extrato._desenhar_pagina()
        assert _corrigir_botoes(contas.extrato.lista) == []
    finally:
        repo.fechar()


def test_botao_corrigir_da_entrada_abre_a_correcao_no_historico_mesmo_com_filtros(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, C0)
        app.financeiro.filtro_conta_historico.value = C1                  # um filtro que esconderia a entrada
        app.financeiro.filtro_hist_inicio.value = "01/09/2026"
        linhas = [l for l in contas.extrato.extrato.linhas if l.acao]
        botoes = _corrigir_botoes(contas.extrato.lista)
        i = next(n for n, l in enumerate(linhas) if l.origem_id == ENT_A)
        _rodar(botoes[i].on_click(None))
        assert app.modulo_atual == "movimentacoes" and app.financeiro.indice_secao == 2
        assert app.financeiro._correcao_item is not None and app.financeiro._correcao_item.entrada_id == ENT_A
        assert app.financeiro._correcao_painel is not None
        assert (app.financeiro.filtro_conta_historico.value, app.financeiro.filtro_hist_inicio.value) != (C1, "01/09/2026")
    finally:
        repo.fechar()


def test_botao_corrigir_do_pagamento_abre_a_retificacao_do_pagamento(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, C0)
        linhas = [l for l in contas.extrato.extrato.linhas if l.acao]
        botoes = _corrigir_botoes(contas.extrato.lista)
        i = next(n for n, l in enumerate(linhas) if l.origem_id == PG_BOLETO)
        _rodar(botoes[i].on_click(None))
        assert app.modulo_atual == "movimentacoes" and app.gestao_pagamento.aberto
        assert app.gestao_pagamento.modo == "retificar_fornecedor"
        assert app.gestao_pagamento.pagamento.pagamento_id == PG_BOLETO
    finally:
        repo.fechar()


def test_botao_corrigir_da_transferencia_abre_a_retificacao_na_subaba_transferencias(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, C0)
        linhas = [l for l in contas.extrato.extrato.linhas if l.acao]
        botoes = _corrigir_botoes(contas.extrato.lista)
        i = next(n for n, l in enumerate(linhas) if l.origem_id == T1)
        _rodar(botoes[i].on_click(None))
        assert app.modulo_atual == "movimentacoes" and app.financeiro.indice_secao == 5
        assert app.transferencias.aberto and app.transferencias.modo == "retificar"
        assert app.transferencias.transferencia.transferencia_id == T1
    finally:
        repo.fechar()


def test_despacho_desconhecido_nao_muda_de_tela(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        antes = app.modulo_atual
        _rodar(app._corrigir_lancamento("estorno", PG_PIX, "x"))
        assert app.modulo_atual == antes and not app.gestao_pagamento.aberto and not app.transferencias.aberto
    finally:
        repo.fechar()


def test_entrada_inexistente_avisa_sem_abrir_painel(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        _rodar(app._corrigir_lancamento(ACAO_ENTRADA, g.uid("nao_existe"), "x"))
        assert app.financeiro._correcao_painel is None and "não está no histórico" in app.financeiro._mensagem_entradas
    finally:
        repo.fechar()


# ------------------------------------------------------------------ estorno de entrada na interface (achado da homologação RC-05)
def test_extrato_da_interface_mostra_o_estorno_de_entrada_sem_acao(repo):
    """Depois de corrigir/retificar uma entrada, o extrato tem a linha de estorno; a interface tem de rotulá-la (antes: erro inesperado)."""
    base = ledger_sintetico()
    estorno_entrada = d.EstornoEntrada(g.uid("est_ent_a"), ENT_A, date(2026, 3, 1), g.cents(30_000), "Erro")
    semear(repo, replace(base, estornos_entrada=(estorno_entrada,)))
    visao = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_extrato(C0)
    linha = next(l for l in visao.linhas if l.origem_id == g.uid("est_ent_a"))
    assert linha.tipo == "Estorno de entrada" and linha.acao == "" and linha.saida and not linha.entrada


def test_todo_tipo_emitido_pelo_extrato_tem_rotulo():
    from casa_v2.interface.consultas import ROTULOS_EXTRATO
    tipos = {v for k, v in vars(cf).items() if k.startswith("EXTRATO_") and isinstance(v, str)}
    assert tipos <= set(ROTULOS_EXTRATO)
