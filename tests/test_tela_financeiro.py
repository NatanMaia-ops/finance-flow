"""DEV-01C2: testes de integração das telas Flet, navegação compartilhada, responsividade e preservação do C1."""
import asyncio
from datetime import date

import flet as ft

from casa_v2.interface import tema
from casa_v2.navegacao import (
    AplicacaoCasaDoLeite,
    LARGURA_COMPACTA,
    MODULO_CADASTROS,
    MODULO_FUNCIONARIOS,
    MODULO_INICIO,
    MODULO_MOVIMENTACOES,
    MODULO_PENDENCIAS,
)
from casa_v2.tela_financeiro import TelaFinanceiro
from casa_v2.tela_funcionarios import TelaFuncionarios
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.test_historia_recuperacao import _marcas

HOJE = date(2026, 10, 13)


class Pagina:
    def __init__(self, width=1280):
        self.controls = []
        self.width = width
        self.on_resize = None
        self.title = ""

    def add(self, controle):
        self.controls.append(controle)

    def update(self):
        pass


class _EventoResize:
    def __init__(self, width):
        self.width = width


def _texto_do_cartao_de_erro(controle) -> str:
    """Texto do cartão de erro de uma seção (ResponsiveRow > Container > Text)."""
    assert isinstance(controle, ft.ResponsiveRow) and len(controle.controls) == 1
    return controle.controls[0].content.value


def _textos_botoes(controle) -> list[str]:
    achados = []
    if isinstance(controle, (ft.Button, ft.OutlinedButton, ft.TextButton)):
        conteudo = getattr(controle, "content", None)
        if isinstance(conteudo, str):
            achados.append(conteudo)
    filhos = []
    if hasattr(controle, "controls") and controle.controls:
        filhos.extend(controle.controls)
    if hasattr(controle, "content") and controle.content is not None and not isinstance(controle.content, str):
        filhos.append(controle.content)
    for filho in filhos:
        achados.extend(_textos_botoes(filho))
    return achados


def test_aplicacao_abre_no_inicio_navega_pelas_cinco_areas_e_nao_altera_revisao(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)
        try:
            antes = _marcas(repo)
            pagina = Pagina(width=1280)
            app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
            app.montar()
            est = app.estrutura
            fin = app.financeiro

            # As cinco áreas aprovadas, nesta ordem, e nenhuma aba interna duplicando a navegação.
            assert [i.titulo for i in est.itens] == ["Início", "Movimentações", "Pendências", "Cadastros", "Sistema"]
            assert not fin.barra_abas.visible

            # Início: posição financeira.
            assert app.modulo_atual == MODULO_INICIO
            assert app.container_financeiro.visible and not app.container_funcionarios.visible
            assert pagina.title == "Casa do Leite · Início"
            assert fin.titulo_secao.value == "Início"
            assert fin.secoes[1].visible and not fin.secoes[0].visible and not fin.secoes[2].visible
            assert fin.barra_referencia.visible
            assert len(fin.cartoes_posicao) == 4
            assert len(fin.cartoes_contas) == 2
            assert est.botoes_compactos[MODULO_INICIO].content.controls[1].value == "Início (atual)"
            # Acessibilidade: cada área é um botão nativo (foco por Tab, Enter e Invoke do UIA) com o estado no nome.
            assert all(isinstance(est.botoes_laterais[i.chave], ft.TextButton) for i in est.itens)
            assert est.botoes_laterais[MODULO_INICIO].content.controls[1].value == "Início (atual)"
            assert est.botoes_laterais[MODULO_MOVIMENTACOES].content.controls[1].value == "Movimentações"

            # Movimentações: histórico de pagamentos, com a clareza temporal preservada.
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.titulo_secao.value == "Movimentações"
            assert fin.secoes[2].visible and not fin.secoes[1].visible and not fin.barra_referencia.visible
            assert len(fin.lista_historico.controls) == 7
            assert "data do pagamento" in fin.descricao_secao.value
            assert "estado atual do livro financeiro" in fin.descricao_secao.value
            assert "data de referência" in fin.descricao_secao.value
            assert est.botoes_compactos[MODULO_INICIO].content.controls[1].value == "Início"
            assert est.botoes_compactos[MODULO_MOVIMENTACOES].content.controls[1].value == "Movimentações (atual)"
            assert est.botoes_laterais[MODULO_MOVIMENTACOES].content.controls[1].value == "Movimentações (atual)"
            assert est.botoes_laterais[MODULO_INICIO].content.controls[1].value == "Início"

            # Pendências.
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            assert pagina.title == "Casa do Leite · Pendências"
            assert fin.titulo_secao.value == "Pendências"
            assert fin.secoes[0].visible and not fin.secoes[1].visible and not fin.secoes[2].visible
            assert fin.barra_referencia.visible
            assert len(fin.lista_pendencias.controls) == 8

            # Cadastros: funcionários (C1) preservados e acessíveis.
            await app.selecionar_modulo(MODULO_CADASTROS)
            assert app.container_funcionarios.visible and not app.container_financeiro.visible
            assert pagina.title == "Casa do Leite · Cadastros"
            assert est.botoes_compactos[MODULO_CADASTROS].content.controls[1].value == "Cadastros (atual)"
            assert app.funcionarios.titulo_secao.size < 28  # subtítulo dentro de Cadastros, sem competir com o título da área

            # Área desconhecida é ignorada sem alterar o estado.
            await app.selecionar_modulo("inexistente")
            assert app.modulo_atual == MODULO_CADASTROS

            # FIN-03: estorno, correção, edição e cancelamento existem; exclusão física de registro continua inexistente.
            rotulos = " | ".join(_textos_botoes(app.container_financeiro)).lower()
            for esperado in ("cancelar obrigação", "estornar", "corrigir", "editar", "detalhes"):
                assert esperado in rotulos
            for proibido in ("excluir", "apagar", "remover", "deletar"):
                assert proibido not in rotulos

            assert _marcas(repo) == antes
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_filtros_erros_e_estados_vazios_na_tela_financeiro(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)
        try:
            pagina = Pagina()
            fin = TelaFinanceiro(pagina, repo, hoje=lambda: HOJE)
            fin.montar()

            fin.filtro_janela.value = "vencida"
            await fin.aplicar_filtros_pendencias(None)
            assert len(fin.lista_pendencias.controls) == 1
            await fin.limpar_filtros_pendencias(None)
            assert len(fin.lista_pendencias.controls) == 8

            fin.filtro_situacao.value = "QUITADA"
            fin.filtro_janela.value = "vencida"
            await fin.aplicar_filtros_pendencias(None)
            assert len(fin.lista_pendencias.controls) == 1
            assert "Nenhuma obrigação" in fin.lista_pendencias.controls[0].value
            await fin.limpar_filtros_pendencias(None)

            fin.referencia.value = "31/02/2026"
            await fin.aplicar_referencia(None)
            assert "inexistente" in fin.erros_secao[0] and fin.status.value == ""
            assert "inexistente" in _texto_do_cartao_de_erro(fin.lista_pendencias.controls[0])
            assert fin.resumo_pendencias.controls == []

            fin.referencia.value = "31/12/2025"
            await fin.aplicar_referencia(None)
            assert "data de corte" in fin.erros_secao[0]
            assert "data de corte" in _texto_do_cartao_de_erro(fin.lista_pendencias.controls[0])

            await fin.usar_data_atual(None)
            assert fin.referencia.value == "13/10/2026" and fin.status.value == ""
            assert len(fin.lista_pendencias.controls) == 8

            await fin.navegar(2)(None)
            fin.filtro_tipo_beneficiario.value = "funcionario"
            await fin.mudar_tipo_beneficiario(None)
            assert len(fin.lista_historico.controls) == 2
            assert all("Funcionário:" in o.text for o in fin.filtro_beneficiario.options[1:])

            fin.filtro_hist_inicio.value = "20/10/2026"
            fin.filtro_hist_fim.value = "01/10/2026"
            await fin.aplicar_filtros_historico(None)
            assert "posterior" in fin.erros_secao[2] and fin.status.value == ""
            assert len(fin.lista_historico.controls) == 1
            texto = _texto_do_cartao_de_erro(fin.lista_historico.controls[0])
            assert "Não foi possível exibir o histórico" in texto and "posterior" in texto

            await fin.limpar_filtros_historico(None)
            assert fin.status.value == "" and len(fin.lista_historico.controls) == 7
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_isolamento_de_erros_por_secao_sem_lista_desatualizada_e_revalidacao_ao_navegar(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)
        try:
            fin = TelaFinanceiro(Pagina(), repo, hoje=lambda: HOJE)
            fin.montar()

            # 1. Filtro inválido em Pendências não mantém lista antiga de 8 itens
            fin.filtro_venc_inicio.value = "25/10/2026"
            fin.filtro_venc_fim.value = "05/10/2026"
            await fin.aplicar_filtros_pendencias(None)
            assert fin.erros_secao[0] and "posterior" in fin.erros_secao[0]
            assert fin.resumo_pendencias.controls == []
            assert len(fin.lista_pendencias.controls) == 1
            assert "Não foi possível exibir as pendências" in _texto_do_cartao_de_erro(fin.lista_pendencias.controls[0])

            # 2. Navegar para Histórico: Histórico está íntegro e não herda o erro de Pendências, mas Pendências preserva seu erro
            await fin.navegar(2)(None)
            assert fin.status.value == "" and fin.erros_secao[2] is None
            assert len(fin.lista_historico.controls) == 7
            assert fin.erros_secao[0] is not None

            # 3. Filtro inválido em Histórico limpa a lista antiga de 7 pagamentos
            fin.filtro_hist_inicio.value = "31/02/2026"
            await fin.aplicar_filtros_historico(None)
            assert "inexistente" in fin.erros_secao[2]
            assert len(fin.lista_historico.controls) == 1
            assert "Não foi possível exibir o histórico" in _texto_do_cartao_de_erro(fin.lista_historico.controls[0])

            # 4. Voltar para Pendências revalida Pendências (mantendo seu erro) e corrigir Pendências limpa SÓ Pendências
            await fin.navegar(0)(None)
            assert "posterior" in fin.erros_secao[0]
            assert "posterior" in _texto_do_cartao_de_erro(fin.lista_pendencias.controls[0])
            await fin.limpar_filtros_pendencias(None)
            assert fin.erros_secao[0] is None
            assert len(fin.lista_pendencias.controls) == 8
            assert fin.erros_secao[2] is not None  # erro do Histórico preservado!

            # 5. Retornar ao Histórico revalida o filtro inválido e reapresenta o erro sem lista desatualizada
            await fin.navegar(2)(None)
            assert "inexistente" in fin.erros_secao[2]
            assert len(fin.lista_historico.controls) == 1
            assert "Não foi possível exibir o histórico" in _texto_do_cartao_de_erro(fin.lista_historico.controls[0])

            # 6. Filtro válido posterior no Histórico limpa o erro correspondente e restaura os itens
            await fin.limpar_filtros_historico(None)
            assert fin.status.value == "" and fin.erros_secao[2] is None
            assert len(fin.lista_historico.controls) == 7
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_financeiro_em_banco_vazio_mostra_estados_vazios_sem_erro(repo):
    async def fluxo():
        fin = TelaFinanceiro(Pagina(), repo, hoje=lambda: HOJE)
        fin.montar()
        assert fin.status.value == ""
        assert "Nenhuma obrigação" in fin.lista_pendencias.controls[0].value
        assert "Nenhuma conta" in fin.lista_contas_posicao.controls[0].value
        assert "Nenhum pagamento" in fin.lista_historico.controls[0].value

    asyncio.run(fluxo())


def test_sincronizacao_do_relogio_injetado_entre_modulos_e_padrao_date_today(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)
        try:
            # Comportamento padrão (sem hoje=) continua usando date.today em TelaFuncionarios e AplicacaoCasaDoLeite
            tela_padrao = TelaFuncionarios(Pagina(), repo)
            assert tela_padrao.pagamento._svc._hoje == date.today
            assert tela_padrao.estorno._svc._hoje == date.today
            assert tela_padrao.pagamento._svc._hoje() == date.today()
            app_padrao = AplicacaoCasaDoLeite(Pagina(), repo)
            assert app_padrao.funcionarios.pagamento._svc._hoje == date.today
            assert app_padrao.financeiro.consultas._svc._hoje == date.today

            # Com relógio sintético injetado em AplicacaoCasaDoLeite (sem sobrescrita manual de fluxos!)
            pagina = Pagina(width=1024)
            app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
            app.montar()
            assert app.financeiro.referencia.value == "13/10/2026"

            await app.selecionar_modulo(MODULO_FUNCIONARIOS)
            assert app.modulo_atual == MODULO_FUNCIONARIOS
            tela_f = app.funcionarios
            tela_f.nome.value = "Beatriz Nova"
            await tela_f.cadastrar(None)
            novo_id = next(i.id for i in tela_f.itens if i.nome == "Beatriz Nova")
            tela_f.selecao.value = novo_id
            await tela_f.selecionar(None)
            tela_f.conta.value = g.uid("conta0")
            tela_f.meio.value = g.uid("pix")
            tela_f.categoria.value = g.uid("cat2")

            # Validação de data futura em pagamento usa o relógio injetado HOJE (13/10/2026 -> 14/10/2026 é recusada!)
            tela_f.data_pag.value = "14/10/2026"
            tela_f.valor.value = "130,00"
            await tela_f.gerar_pagamento(None)
            assert "não pode ser futura" in tela_f.status.value
            assert tela_f.btn_confirmar_pagamento.disabled

            # Pagamento na data sintética de referência (13/10/2026) é aceito e confirmado
            tela_f.data_pag.value = "13/10/2026"
            await tela_f.gerar_pagamento(None)
            await tela_f.confirmar_pagamento(None)

            # Validação de data futura no estorno também usa o relógio injetado HOJE (14/10/2026 é recusada!)
            tela_f.pagamento_selecionado.value = tela_f.linhas_historico[0].pagamento_id
            await tela_f.mudar_estorno(None)
            tela_f.data_est.value = "14/10/2026"
            tela_f.motivo.value = "Teste relógio"
            await tela_f.gerar_estorno(None)
            assert "estorno não pode ser futura" in tela_f.status.value
            assert tela_f.btn_confirmar_estorno.disabled

            # Retornar para Pendências e Pagamentos: Posição Financeira (em 13/10/2026) e Histórico refletem o pagamento!
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            assert app.container_financeiro.visible and not app.container_funcionarios.visible
            assert len(app.financeiro.lista_pendencias.controls) == 8
            await app.selecionar_modulo(MODULO_INICIO)
            assert app.financeiro.cartoes_posicao[0].content.controls[1].value == "R$ 22.100,00"
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert len(app.financeiro.lista_historico.controls) == 8
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_responsividade_evento_width_fallback_e_clique_na_barra_compacta(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)
        try:
            pagina = Pagina(width=1366)
            app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
            app.montar()
            est = app.estrutura

            # Janela grande inicial (1366px)
            assert est.sidebar.visible and not est.barra_compacta.visible and est.area_conteudo.padding == 24

            # M3: e.width tem prioridade mesmo quando page.width ainda marca 1366
            await pagina.on_resize(_EventoResize(width=LARGURA_COMPACTA - 100))
            assert not est.sidebar.visible and est.barra_compacta.visible and est.area_conteudo.padding == 14

            # I3: acionar efetivamente on_click dos botões da barra compacta em largura < 760px
            await est.botoes_compactos[MODULO_FUNCIONARIOS].on_click(None)
            assert app.modulo_atual == MODULO_FUNCIONARIOS
            assert app.container_funcionarios.visible and not app.container_financeiro.visible
            assert "(atual)" in est.botoes_compactos[MODULO_FUNCIONARIOS].content.controls[1].value

            await est.botoes_compactos[MODULO_PENDENCIAS].on_click(None)
            assert app.modulo_atual == MODULO_PENDENCIAS
            assert app.container_financeiro.visible and not app.container_funcionarios.visible
            assert "(atual)" in est.botoes_compactos[MODULO_PENDENCIAS].content.controls[1].value

            # M3: transição de volta acima de 760px via e.width (mesmo com page.width desatualizado em 500)
            pagina.width = 500
            await pagina.on_resize(_EventoResize(width=920))
            assert est.sidebar.visible and not est.barra_compacta.visible and est.area_conteudo.padding == 24

            # M3: fallback seguro para page.width quando o evento é None ou e.width é None
            pagina.width = 620
            await pagina.on_resize(_EventoResize(width=None))
            assert not est.sidebar.visible and est.barra_compacta.visible and est.area_conteudo.padding == 14

            pagina.width = 1200
            await pagina.on_resize(None)
            assert est.sidebar.visible and not est.barra_compacta.visible and est.area_conteudo.padding == 24
        finally:
            repo.fechar()

    asyncio.run(fluxo())
