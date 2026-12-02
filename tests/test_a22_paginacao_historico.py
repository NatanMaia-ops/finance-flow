"""A2.2: paginação do histórico financeiro (50 por página); somente dados sintéticos.

A paginação é de apresentação: a consulta devolve o conjunto completo e a tela materializa só a página atual. Os testes com
visões sintéticas fixam os limites (0, 1, 49, 50, 51, 100, 101...); os com banco real provam invalidação por revisão.
"""
import asyncio
from dataclasses import replace

import pytest

from casa_v2.aplicacao.cadastros import ServicoFornecedores
from casa_v2.interface.consultas import (HistoricoEntradasVisao, HistoricoPagamentosVisao, LinhaEntradaVisao,
                                         LinhaHistoricoPagamentoVisao)
from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes
from casa_v2.navegacao import MODULO_INICIO, MODULO_MOVIMENTACOES, MODULO_PENDENCIAS
from casa_v2.paginacao import TAMANHO_PAGINA, Paginador, total_paginas
from tests.conftest import op
from tests.test_a21_revisao_historico import _texto_historico
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_movimentacoes_interface import _app, _entrada


# ------------------------------------------------------------------------------------------------ unidade do paginador
@pytest.mark.parametrize("total,paginas", [(0, 1), (1, 1), (49, 1), (50, 1), (51, 2), (100, 2), (101, 3), (150, 3), (151, 4)])
def test_total_de_paginas_nos_limites(total, paginas):
    assert TAMANHO_PAGINA == 50 and total_paginas(total) == paginas


def test_paginador_faixa_limites_e_ajuste_de_pagina():
    async def nunca():
        raise AssertionError("não deveria navegar")
    pag = Paginador(nunca)
    pag.definir_total(0)
    assert pag.faixa() == (0, 0) and not pag.barras[0].visible
    pag.definir_total(101)
    assert pag.faixa() == (1, 50) and pag.barras[0].visible
    pag.pagina = 3
    pag.definir_total(101)
    assert pag.faixa() == (101, 101)
    pag.definir_total(60)                       # encolheu: a página 3 não existe mais
    assert pag.pagina == 2 and pag.faixa() == (51, 60)
    pag.definir_total(10)
    assert pag.pagina == 1 and pag.faixa() == (1, 10)
    assert pag.fatia(list(range(10))) == list(range(10))
    pag.esvaziar()                              # falha: some a barra, a página fica
    pag.pagina = 2
    pag.esvaziar()
    assert pag.pagina == 2 and not pag.barras[0].visible


def test_botoes_desabilitados_nas_pontas_e_navegacao_so_dentro_dos_limites():
    chamadas = []

    async def mudou():
        chamadas.append(1)
    pag = Paginador(mudou)
    pag.definir_total(120)                      # 3 páginas

    def botoes(barra):
        return barra.controls[0], barra.controls[2]

    async def fluxo():
        for barra in pag.barras:
            anterior, proxima = botoes(barra)
            assert anterior.disabled and not proxima.disabled
        await botoes(pag.barras[0])[0].on_click(None)       # anterior na primeira página: sem efeito
        assert pag.pagina == 1 and not chamadas
        await botoes(pag.barras[1])[1].on_click(None)
        await botoes(pag.barras[0])[1].on_click(None)
        assert pag.pagina == 3 and len(chamadas) == 2
        for barra in pag.barras:
            anterior, proxima = botoes(barra)
            assert not anterior.disabled and proxima.disabled
        await botoes(pag.barras[0])[1].on_click(None)       # próxima na última: sem efeito
        assert pag.pagina == 3 and len(chamadas) == 2
        assert pag.barras[0].controls[3].value == "Exibindo 101–120 de 120"
    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ tela com visões sintéticas
def _pagamento(n: int) -> LinhaHistoricoPagamentoVisao:
    return LinhaHistoricoPagamentoVisao(
        pagamento_id=f"pg{n:05d}", data="01/12/2026", valor="R$ 1,00", valor_centavos=100, conta_id="c", conta="Conta",
        meio="PIX", eh_cheque=False, tipo_beneficiario_codigo="fornecedor", tipo_beneficiario_rotulo="Fornecedor",
        beneficiario_id="b", beneficiario=f"Beneficiario {n:05d}", categoria="Cat", obrigacao_id=None,
        obrigacao_resumo="", observacao="", situacao_codigo="ativo", situacao_rotulo="Ativo (efetivado)",
        inativo_financeiro=False, pendente_compensacao=False, detalhe_eventos=None)


def _linha_entrada(n: int) -> LinhaEntradaVisao:
    return LinhaEntradaVisao(f"en{n:05d}", "01/12/2026", "R$ 2,00", 200, "Conta", "PIX", f"Descricao {n:05d}", "")


class _Consultas:
    """Substitui as consultas: devolve n pagamentos e m entradas, no formato real, e conta as chamadas."""

    def __init__(self, original, n_pagamentos, n_entradas):
        self.original, self.n_pagamentos, self.n_entradas = original, n_pagamentos, n_entradas
        self.chamadas_hist = self.chamadas_ent = 0
        self.falhar = False

    def consultar_historico(self, **kw):
        self.chamadas_hist += 1
        if self.falhar:
            raise ValueError("falha sintetica")
        itens = tuple(_pagamento(i) for i in range(self.n_pagamentos))
        return HistoricoPagamentosVisao(itens, len(itens))

    def consultar_entradas(self, **kw):
        self.chamadas_ent += 1
        itens = tuple(_linha_entrada(i) for i in range(self.n_entradas))
        return HistoricoEntradasVisao(itens, len(itens), f"R$ {2 * len(itens)},00", 200 * len(itens))

    def __getattr__(self, nome):
        return getattr(self.original, nome)


def _ids_pagina(lista, prefixo):
    return [t.split()[-1] for t in _textos_visiveis(lista) if prefixo in t]


async def _abrir(tmp_path, n_pag, n_ent):
    repo, page, app = _app(tmp_path)
    fin = app.financeiro
    falso = _Consultas(fin.consultas, n_pag, n_ent)
    fin.consultas = falso
    await app.selecionar_modulo(MODULO_MOVIMENTACOES)
    return repo, app, fin, falso


@pytest.mark.parametrize("n", [0, 1, 49, 50, 51, 100, 101, 130])
def test_cartoes_so_da_pagina_atual_sem_duplicados_nem_omitidos(tmp_path, n):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, n, n)
        try:
            esperado_paginas = total_paginas(n)
            assert fin.pag_historico.paginas == esperado_paginas and fin.pag_entradas.paginas == esperado_paginas
            vistos_p, vistos_e = [], []
            for pagina in range(1, esperado_paginas + 1):
                assert fin.pag_historico.pagina == pagina
                assert len(fin.lista_historico.controls) == (max(1, min(TAMANHO_PAGINA, n - (pagina - 1) * TAMANHO_PAGINA)))
                assert len(fin.lista_entradas.controls) <= TAMANHO_PAGINA
                vistos_p += _ids_pagina(fin.lista_historico, "Beneficiario")
                vistos_e += _ids_pagina(fin.lista_entradas, "Descricao")
                if n:
                    a, b = fin.pag_historico.faixa()
                    assert a == (pagina - 1) * TAMANHO_PAGINA + 1 and b == min(n, pagina * TAMANHO_PAGINA)
                    assert fin.pag_historico.barras[0].controls[3].value == f"Exibindo {a}–{b} de {n}"
                if pagina < esperado_paginas:
                    await fin.pag_historico.barras[1].controls[2].on_click(None)
                    await fin.pag_entradas.barras[0].controls[2].on_click(None)
            esperado = [f"{i:05d}" for i in range(n)]
            assert vistos_p == esperado and vistos_e == esperado            # ordem preservada, nada repetido, nada omitido
            if n == 0:
                assert "Nenhum pagamento encontrado" in _texto_historico(fin) and not fin.pag_historico.barras[0].visible
            for pag in (fin.pag_historico, fin.pag_entradas):
                assert pag.barras[0].visible == (n > 0)
                if n > TAMANHO_PAGINA:                 # última página: Próxima desabilitada, Anterior habilitada
                    assert pag.barras[0].controls[2].disabled and not pag.barras[0].controls[0].disabled
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_mudar_de_pagina_nao_consulta_de_novo_e_nao_altera_totais(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 120, 75)
        try:
            resumo_p, resumo_e = fin.resumo_historico.value, fin.resumo_entradas.value
            assert "120 pagamento(s)" in resumo_p and resumo_e == "75 entrada(s) · total R$ 150,00."
            antes = (falso.chamadas_hist, falso.chamadas_ent)
            await fin.pag_historico.barras[0].controls[2].on_click(None)
            await fin.pag_entradas.barras[1].controls[2].on_click(None)
            assert (falso.chamadas_hist, falso.chamadas_ent) == antes
            assert fin.resumo_historico.value == resumo_p and fin.resumo_entradas.value == resumo_e   # totais do conjunto completo
            assert len(fin.lista_entradas.controls) == 25 and len(fin.lista_historico.controls) == 50
            # Os dois painéis são independentes
            assert fin.pag_historico.pagina == 2 and fin.pag_entradas.pagina == 2
            await fin.pag_historico.barras[0].controls[2].on_click(None)
            assert fin.pag_historico.pagina == 3 and fin.pag_entradas.pagina == 2
            assert len(fin.lista_historico.controls) == 20
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_pagina_preservada_na_navegacao_entre_areas_sem_reconsultar(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 130, 130)
        try:
            await fin.pag_historico.barras[1].controls[2].on_click(None)
            visivel = _ids_pagina(fin.lista_historico, "Beneficiario")
            chamadas = (falso.chamadas_hist, falso.chamadas_ent)
            for area in (MODULO_INICIO, MODULO_PENDENCIAS, MODULO_MOVIMENTACOES):
                await app.selecionar_modulo(area)
            assert fin.pag_historico.pagina == 2 and fin.pag_entradas.pagina == 1
            assert _ids_pagina(fin.lista_historico, "Beneficiario") == visivel
            assert (falso.chamadas_hist, falso.chamadas_ent) == chamadas
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_filtro_novo_e_limpeza_voltam_para_a_primeira_pagina(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 130, 130)
        try:
            await fin.pag_historico.barras[0].controls[2].on_click(None)
            await fin.pag_entradas.barras[0].controls[2].on_click(None)
            await fin.pag_entradas.barras[0].controls[2].on_click(None)
            assert (fin.pag_historico.pagina, fin.pag_entradas.pagina) == (2, 3)
            fin.filtro_hist_inicio.value = "01/01/2026"
            await fin.aplicar_filtros_historico(None)
            assert (fin.pag_historico.pagina, fin.pag_entradas.pagina) == (1, 1)
            assert _ids_pagina(fin.lista_historico, "Beneficiario")[0] == "00000"
            await fin.pag_historico.barras[0].controls[2].on_click(None)
            await fin.aplicar_filtros_historico(None)          # mesmos filtros: a página continua
            assert fin.pag_historico.pagina == 2
            await fin.limpar_filtros_historico(None)
            assert fin.pag_historico.pagina == 1 and fin.filtro_hist_inicio.value == ""
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_falha_da_consulta_preserva_a_pagina_e_recupera(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 130, 130)
        try:
            await fin.pag_historico.barras[0].controls[2].on_click(None)
            falso.falhar = True
            fin._historico_chave = None
            assert not fin.garantir_historico()
            assert "Não foi possível" in _texto_historico(fin) and not fin.pag_historico.barras[0].visible
            assert fin.erros_secao[2]
            falso.falhar = False
            assert fin.garantir_historico()
            assert fin.pag_historico.pagina == 2 and fin.pag_historico.barras[0].visible
            assert _ids_pagina(fin.lista_historico, "Beneficiario")[0] == "00050"
            assert "Não foi possível" not in _texto_historico(fin) and fin.erros_secao[2] is None
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_volume_grande_materializa_no_maximo_uma_pagina_de_cartoes(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 8000, 8000)
        try:
            assert len(fin.lista_historico.controls) == TAMANHO_PAGINA and len(fin.lista_entradas.controls) == TAMANHO_PAGINA
            total = sum(1 for _ in _percorrer(fin.lista_historico)) + sum(1 for _ in _percorrer(fin.lista_entradas))
            # cada cartão tem poucos controles; 8000 cartões materializados passariam de 80 mil
            assert total < 2 * TAMANHO_PAGINA * 30
            assert "8000 pagamento(s)" in fin.resumo_historico.value and "8000 entrada(s)" in fin.resumo_entradas.value
            assert fin.pag_historico.barras[0].controls[3].value == "Exibindo 1–50 de 8000"
            for _ in range(159):                         # até a última: todos os registros acessíveis
                await fin.pag_historico.barras[0].controls[2].on_click(None)
            assert fin.pag_historico.pagina == 160 and len(fin.lista_historico.controls) == 50
            assert fin.pag_historico.barras[0].controls[2].disabled
        finally:
            repo.fechar()
    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ banco real
def _acrescentar_entradas(repo, app, quantidade, inicio=0):
    ad = AdaptadorMovimentacoes(repo, hoje=app.painel_inicio._hoje)
    for i in range(quantidade):
        assert _entrada(ad, descricao=f"Entrada real {inicio + i:04d}", valor="1,00").ok


def test_banco_real_invalida_por_revisao_e_acompanha_alteracoes_com_pagina_preservada(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            base = len(fin.pag_entradas.fatia(fin._itens_entradas)) + 0
            total0 = len(fin._itens_entradas)
            _acrescentar_entradas(repo, app, 52 - total0)         # 52 entradas no total: 2 páginas
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.pag_entradas.total == 52 and fin.pag_entradas.paginas == 2
            assert fin.resumo_entradas.value.startswith("52 entrada(s)")
            await fin.pag_entradas.barras[0].controls[2].on_click(None)
            assert fin.pag_entradas.pagina == 2 and len(fin.lista_entradas.controls) == 2
            _acrescentar_entradas(repo, app, 1, inicio=900)        # alteração financeira: a página 2 passa a ter 3
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.pag_entradas.pagina == 2 and len(fin.lista_entradas.controls) == 3
            assert any("Entrada real 0900" in t for t in _textos_visiveis(fin.lista_entradas))
            assert fin.resumo_entradas.value.startswith("53 entrada(s)")
            assert base <= TAMANHO_PAGINA
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_pagina_ajustada_quando_alteracao_reduz_os_registros(tmp_path):
    async def fluxo():
        repo, app, fin, falso = await _abrir(tmp_path, 101, 101)
        try:
            for _ in range(2):
                await fin.pag_historico.barras[0].controls[2].on_click(None)
            assert fin.pag_historico.pagina == 3 and len(fin.lista_historico.controls) == 1
            falso.n_pagamentos = 60                                  # menos registros disponíveis
            ad = AdaptadorMovimentacoes(repo, hoje=app.painel_inicio._hoje)
            assert _entrada(ad).ok                                   # muda a revisão: o cache é invalidado
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.pag_historico.pagina == 2 and fin.pag_historico.paginas == 2
            assert len(fin.lista_historico.controls) == 10
            assert _ids_pagina(fin.lista_historico, "Beneficiario")[0] == "00050"
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_renomear_fornecedor_atualiza_a_pagina_visivel(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            texto0 = _texto_historico(fin)
            alvo = next(f for f in repo.carregar().ledger.fornecedores if f.nome in texto0)
            est = repo.carregar()
            ServicoFornecedores(repo).renomear_fornecedor(
                operation_id=op(9301), fornecedor_id=alvo.id, nome="Nome Pagina Sintetico",
                esperado_revisao=est.revisao, esperado_cabeca=est.cabeca)
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            texto = _texto_historico(fin)
            assert "Nome Pagina Sintetico" in texto and alvo.nome not in texto
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_ordem_das_paginas_e_a_da_consulta_completa_no_banco_real(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            _acrescentar_entradas(repo, app, 120)
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            completo = [i.entrada_id for i in fin.consultas.consultar_entradas().itens]
            repetida = [i.entrada_id for i in fin.consultas.consultar_entradas().itens]
            assert completo == repetida and len(set(completo)) == len(completo)          # ordem determinística
            ids_tela = []
            for _ in range(fin.pag_entradas.paginas):
                ids_tela += [i.entrada_id for i in fin.pag_entradas.fatia(fin._itens_entradas)]
                assert len(fin.lista_entradas.controls) <= TAMANHO_PAGINA
                if fin.pag_entradas.pagina < fin.pag_entradas.paginas:
                    await fin.pag_entradas.barras[0].controls[2].on_click(None)
            assert ids_tela == completo
        finally:
            repo.fechar()
    asyncio.run(fluxo())
