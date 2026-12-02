"""Estrutura compartilhada de layout e navegação lateral Flet (DEV-01C2; quatro áreas na M3.1, cinco na M4.2-D1).

Preserva a identidade visual aprovada no C1 (``tema.py``), oferece responsividade para janelas grandes, médias e
reduzidas (alternando entre barra lateral fixa e cabeçalho compacto quando a largura cai abaixo de ``LARGURA_COMPACTA``)
e organiza a aplicação nas cinco áreas aprovadas, reaproveitando as telas existentes:
1. Início: preparo de primeiro acesso e atalhos (``tela_inicio``, M3.4) e posição financeira (``TelaFinanceiro``, seção
   Posição Financeira).
2. Movimentações: histórico de pagamentos e de entradas (``TelaFinanceiro``, seção Histórico) e os formulários de
   registrar entrada e registrar obrigação (``tela_movimentacoes``, M3.2).
3. Pendências: obrigações de fornecedores (``TelaFinanceiro``, seção Pendências), com a ação Pagar (parcial ou total).
4. Cadastros (M3.3): funcionários (``TelaFuncionarios``, C1 integral), fornecedores, categorias, contas financeiras e
   meios de pagamento (``tela_cadastros``).
5. Sistema (M4.2-D1): backup e segurança (``tela_backup``), separado das áreas operacionais no menu lateral.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

import flet as ft

from .interface import tema, tokens
from .componentes import PESO_NORMAL, PESO_SEMIBOLD, estilo_primario, painel, tema_da_pagina, titulo_pagina  # noqa: F401  (reexportados: as telas importam daqui)

MODULO_INICIO = "inicio"
MODULO_MOVIMENTACOES = "movimentacoes"
MODULO_PENDENCIAS = "pendencias_pagamentos"
MODULO_CADASTROS = "cadastros"
MODULO_SISTEMA = "sistema"
MODULO_FUNCIONARIOS = MODULO_CADASTROS  # os funcionários agora vivem em Cadastros; o nome antigo continua válido
LARGURA_COMPACTA = 800  # abaixo disso o menu lateral (250) deixaria os filtros estreitos demais
LARGURA_MENU = tokens.LARGURA_MENU  # cabe "Movimentações (atual)" em uma linha (240; a referência de projeto era 232)
LARGURA_ITEM_MENU = LARGURA_MENU - 2 * tokens.RESPIRO_MENU  # a barra lateral tem o respiro dos tokens de cada lado


@dataclass(frozen=True)
class ItemNavegacao:
    chave: str
    titulo: str
    icone: object
    rodape: bool = False   # True: fica na parte inferior do menu lateral, separado das áreas operacionais


ITENS_PRINCIPAIS: tuple[ItemNavegacao, ...] = (
    ItemNavegacao(MODULO_INICIO, "Início", ft.Icons.HOME),
    ItemNavegacao(MODULO_MOVIMENTACOES, "Movimentações", ft.Icons.SWAP_HORIZ),
    ItemNavegacao(MODULO_PENDENCIAS, "Pendências", ft.Icons.PENDING_ACTIONS),
    ItemNavegacao(MODULO_CADASTROS, "Cadastros", ft.Icons.FOLDER_SHARED),
    ItemNavegacao(MODULO_SISTEMA, "Sistema", ft.Icons.SETTINGS, rodape=True),
)

# Seção da TelaFinanceiro que cada área financeira mostra e o título da área; a descrição de cada seção, que inclui
# a clareza temporal do Histórico, continua sendo a da própria seção.
SECAO_DA_AREA: dict[str, tuple[int, str]] = {
    MODULO_INICIO: (1, "Início"),
    MODULO_MOVIMENTACOES: (2, "Movimentações"),
    MODULO_PENDENCIAS: (0, "Pendências"),
}
# Destinos dos atalhos: formulário de Movimentações, área inteira ou seção de Cadastros (índice em ``SECOES_CADASTROS``).
_DESTINO_FORMULARIO = {"entrada": 3, "obrigacao": 4}
_DESTINO_AREA = {"inicio": MODULO_INICIO, "pendencias": MODULO_PENDENCIAS}
_DESTINO_CADASTROS = {"cadastros": 0, "funcionarios": 0, "fornecedores": 1, "categorias": 2, "contas": 3, "meios": 4}
TITULOS_JANELA = {
    MODULO_INICIO: "Casa do Leite · Início",
    MODULO_MOVIMENTACOES: "Casa do Leite · Movimentações",
    MODULO_PENDENCIAS: "Casa do Leite · Pendências",
    MODULO_CADASTROS: "Casa do Leite · Cadastros",
    MODULO_SISTEMA: "Casa do Leite · Sistema",
}


def configurar_pagina(page, titulo: str) -> None:
    page.title = titulo
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = tema_da_pagina()
    page.bgcolor = tema.FUNDO
    page.padding = 0


class EstruturaNavegacao:
    """Shell visual compartilhado (barra lateral em telas médias/grandes e barra superior compacta em janela reduzida)."""

    def __init__(
        self,
        page,
        *,
        itens: tuple[ItemNavegacao, ...] = ITENS_PRINCIPAIS,
        ativo_inicial: str = MODULO_PENDENCIAS,
        ao_selecionar: Callable[[str], object] | None = None,
        ouvintes_largura: tuple[Callable[[int | float | None], object], ...] = (),
    ):
        self.page = page
        self.itens = itens
        self.ativo = ativo_inicial
        self._ao_selecionar = ao_selecionar
        self._ouvintes_largura = tuple(ouvintes_largura)
        self.botoes_laterais: dict[str, ft.TextButton] = {}
        self.botoes_compactos: dict[str, ft.Button] = {}
        self.sidebar = self._montar_sidebar()
        self.barra_compacta = self._montar_barra_compacta()
        self.area_conteudo = ft.Container(expand=True, max_width=tokens.CONTEUDO_MAXIMO, padding=tokens.PADDING_CONTEUDO,
                                          bgcolor=tema.FUNDO)
        self.atualizar_destaque()

    def _acao_item(self, chave: str):
        async def clicar(e):
            if self._ao_selecionar is not None:
                await self._ao_selecionar(chave)
        return clicar

    @staticmethod
    def _estilo_item(selecionado: bool) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            bgcolor=tema.DOURADO if selecionado else tema.MARROM,
            overlay_color=ft.Colors.with_opacity(0.14, tema.DOURADO),
            shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
            padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_M, vertical=tokens.ESPACO_M),
            alignment=ft.Alignment.CENTER_LEFT,
        )

    def _montar_sidebar(self) -> ft.Container:
        controles_menu, rodape = [], []
        for item in self.itens:
            icone = ft.Icon(item.icone, size=tokens.ICONE_NAVEGACAO)
            rotulo = ft.Text(item.titulo, expand=True)
            # TextButton (e não Container com clique): entra na ordem de foco do Tab, ativa com Enter/Espaço e expõe Invoke no UIA.
            # (Um invólucro ft.Semantics com exclude_semantics expunha um botão cujo Invoke não fazia nada: verificado.)
            bloco = ft.TextButton(
                content=ft.Row([icone, rotulo], spacing=10),
                style=self._estilo_item(False),
                width=LARGURA_ITEM_MENU,
                height=tokens.ALTURA_BOTAO_REFERENCIA,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
            )
            self.botoes_laterais[item.chave] = bloco
            (rodape if item.rodape else controles_menu).append(bloco)

        # Sistema (rodapé) fica abaixo de um espaço flexível e de um divisor: separado da operação financeira. Sem item de rodapé
        # (telas isoladas) o menu é o de sempre, sem espaçador.
        separacao = [ft.Container(expand=True), ft.Divider(height=1, color=tema.DOURADO),
                     ft.Text("ADMINISTRAÇÃO", color=tema.DOURADO, size=tokens.TAM_AUXILIAR), *rodape] if rodape else []
        return ft.Container(
            width=LARGURA_MENU,
            bgcolor=tema.MARROM,
            padding=ft.Padding.symmetric(horizontal=tokens.RESPIRO_MENU, vertical=tokens.ESPACO_XL),
            content=ft.Column([
                ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=34),
                ft.Text("Casa do Leite", color=tema.BRANCO, size=20, weight=PESO_SEMIBOLD),
                ft.Text("Gestão Financeira Rural", color=tema.DOURADO, size=tokens.TAM_AUXILIAR),
                ft.Divider(color=tema.DOURADO),
                ft.Text("OPERAÇÃO", color=tema.DOURADO, size=tokens.TAM_AUXILIAR),
                *controles_menu,
                *separacao,
            ], spacing=tokens.ESPACO_M, expand=bool(rodape)),
        )

    def _montar_barra_compacta(self) -> ft.Container:
        botoes = []
        for item in self.itens:
            # O nome completo e o estado permanecem no conteúdo semântico do botão nativo.
            btn = ft.Button(
                content=ft.Column([ft.Icon(item.icone, size=20),
                                   ft.Text(item.titulo, size=12, text_align=ft.TextAlign.CENTER)],
                                  spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                  alignment=ft.MainAxisAlignment.CENTER),
                expand=1,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
                style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
                                     padding=ft.Padding.symmetric(horizontal=2, vertical=tokens.ESPACO_S)),
            )
            self.botoes_compactos[item.chave] = btn
            botoes.append(btn)
        return ft.Container(
            visible=False,
            bgcolor=tema.MARROM,
            padding=tokens.ESPACO_M,
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=24),
                    ft.Text("Casa do Leite", color=tema.BRANCO, size=17, weight=ft.FontWeight.BOLD),
                    ft.Text("· Gestão Financeira Rural", color=tema.DOURADO, size=12),
                ], wrap=True, spacing=8),
                ft.Row(botoes, spacing=4, vertical_alignment=ft.CrossAxisAlignment.STRETCH, intrinsic_height=True),
            ], spacing=8),
        )

    def definir_ativo(self, chave: str) -> None:
        self.ativo = chave
        self.atualizar_destaque()

    def atualizar_destaque(self) -> None:
        for item in self.itens:
            selecionado = item.chave == self.ativo
            bloco = self.botoes_laterais[item.chave]
            icone, rotulo = bloco.content.controls
            bloco.style = self._estilo_item(selecionado)
            icone.color = tema.TEXTO if selecionado else tema.DOURADO
            rotulo.color = tema.TEXTO if selecionado else tema.BRANCO
            rotulo.weight = PESO_SEMIBOLD if selecionado else PESO_NORMAL
            rotulo.value = f"{item.titulo} (atual)" if selecionado else item.titulo

            btn = self.botoes_compactos[item.chave]
            btn.bgcolor = tema.DOURADO if selecionado else tema.SUPERFICIE
            btn.color = tema.TEXTO
            btn.content.controls[1].value = f"{item.titulo} (atual)" if selecionado else item.titulo
            btn.content.controls[1].weight = PESO_SEMIBOLD if selecionado else PESO_NORMAL

    def ajustar_largura(self, largura: int | float | None = None) -> None:
        largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
        atual = largura if largura_valida else getattr(self.page, "width", None)
        atual_valida = isinstance(atual, (int, float)) and not isinstance(atual, bool) and atual > 0
        compacto = atual_valida and atual < LARGURA_COMPACTA
        self.sidebar.visible = not compacto
        self.barra_compacta.visible = compacto
        self.area_conteudo.padding = tokens.PADDING_CONTEUDO_COMPACTO if compacto else tokens.PADDING_CONTEUDO
        for ouvinte in self._ouvintes_largura:
            ouvinte(atual if atual_valida else None)

    def montar(self, conteudo) -> ft.Column:
        self.area_conteudo.content = conteudo
        self.ajustar_largura()

        async def ao_redimensionar(e):
            self.ajustar_largura(getattr(e, "width", None))
            self.page.update()

        if hasattr(self.page, "on_resize") or hasattr(self.page, "__dict__"):
            self.page.on_resize = ao_redimensionar

        # STRETCH: a faixa compacta recebe a largura inteira da janela em vez de encolher ao tamanho do conteúdo.
        return ft.Column([
            self.barra_compacta,
            ft.Row(
                [self.sidebar, self.area_conteudo],
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                spacing=0,
            ),
        ], expand=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class AplicacaoCasaDoLeite:
    """Aplicação desktop Flet com as cinco áreas: Início, Movimentações, Pendências, Cadastros e Sistema."""

    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today, pasta_backups=None):
        from .tela_financeiro import TelaFinanceiro
        from .tela_funcionarios import TelaFuncionarios
        from .tela_cadastros import AreaCadastros
        from .tela_inicio import PainelInicio
        from .tela_movimentacoes import FormularioEntrada, FormularioObrigacao, PainelPagamentoFornecedor

        self.page = page
        self.repo = repo
        self.financeiro = TelaFinanceiro(page, repo, hoje=hoje)
        self.funcionarios = TelaFuncionarios(page, repo, hoje=hoje)
        self.modulo_atual = MODULO_INICIO
        self.estrutura = EstruturaNavegacao(
            page,
            itens=ITENS_PRINCIPAIS,
            ativo_inicial=MODULO_INICIO,
            ao_selecionar=self.selecionar_modulo,
            ouvintes_largura=(self.financeiro.ajustar_largura, lambda largura: self.area_cadastros.ajustar_largura(largura)),
        )
        self.container_financeiro = ft.Container(expand=True, visible=True)
        self.container_funcionarios = ft.Container(expand=True, visible=False)
        self.container_sistema = ft.Container(expand=True, visible=False)
        self.form_entrada = FormularioEntrada(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.form_obrigacao = FormularioObrigacao(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.painel_pagamento = PainelPagamentoFornecedor(
            page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas, ao_fechar=self._fechar_pagamento)

        self.area_cadastros = AreaCadastros(page, repo, hoje=hoje, ao_alterar=self.atualizar_apos_cadastro)
        # M4.1/M4.2-D1: com a pasta de backups da sessão, a área Sistema mostra o painel de backup (uma única instância, criada aqui
        # e nunca recriada ao navegar); sem ela (demonstrações, testes de tela isolada) Sistema só informa que não há pasta.
        self.painel_backup = None
        if pasta_backups is not None:
            from .tela_backup import PainelBackup
            self.painel_backup = PainelBackup(page, repo, pasta_backups)
        self.painel_inicio = PainelInicio(page, repo, hoje=hoje, ao_configurar=self.atualizar_apos_cadastro,
                                          ao_ir=self.ir_para)
        for formulario in (self.form_entrada, self.form_obrigacao):
            formulario.ao_ir = self.ir_para

    def atualizar_apos_cadastro(self) -> None:
        """Depois de uma alteração cadastral: as opções elegíveis dos formulários financeiros são relidas."""
        self.area_cadastros.carregar()          # a revisão do livro avançou: todas as seções releem a sua lista
        self.painel_inicio.carregar()
        self.form_entrada.carregar_opcoes()
        self.form_obrigacao.carregar_opcoes()
        self.painel_pagamento.recarregar_opcoes()
        self.financeiro.carregar(incluir_historico=self.modulo_atual == MODULO_MOVIMENTACOES and self.financeiro.indice_secao == 2)
        self.funcionarios.carregar()

    def atualizar_consultas(self) -> None:
        """Depois de gravar: Início, Pendências e Histórico releem o banco (nada é atualizado por conta própria)."""
        self.financeiro.carregar(incluir_historico=self.modulo_atual == MODULO_MOVIMENTACOES and self.financeiro.indice_secao == 2)
        self.painel_inicio.carregar()

    def _fechar_pagamento(self) -> None:
        self.financeiro.pagamento_obrigacao_id = None
        self.financeiro.atualizar_pendencias()

    async def _abrir_pagamento(self, item) -> None:
        self.painel_pagamento.abrir(item)
        self.financeiro.atualizar_pendencias()
        self.page.update()

    def _mostrar_area_financeira(self, chave: str) -> None:
        indice, titulo = SECAO_DA_AREA[chave]
        self.financeiro.mostrar_secao(indice, titulo)

    async def ir_para(self, destino: str) -> None:
        """Atalhos do Início e dos estados vazios: abre a área, a seção ou o formulário que resolve a necessidade."""
        if destino in _DESTINO_FORMULARIO:
            await self.selecionar_modulo(MODULO_MOVIMENTACOES, abrir_historico=False)
            self.financeiro.mostrar_secao(_DESTINO_FORMULARIO[destino], "Movimentações")
        elif destino in _DESTINO_AREA:
            await self.selecionar_modulo(_DESTINO_AREA[destino])
        elif destino in _DESTINO_CADASTROS:
            await self.selecionar_modulo(MODULO_CADASTROS)
            self.area_cadastros.mostrar(_DESTINO_CADASTROS[destino])
        else:
            return
        self.page.update()

    async def selecionar_modulo(self, chave: str, *, abrir_historico: bool = True) -> None:
        if chave not in TITULOS_JANELA:
            return
        self.modulo_atual = chave
        self.estrutura.definir_ativo(chave)
        em_cadastros = chave == MODULO_CADASTROS
        em_sistema = chave == MODULO_SISTEMA
        self.container_financeiro.visible = not (em_cadastros or em_sistema)
        self.container_funcionarios.visible = em_cadastros
        self.container_sistema.visible = em_sistema
        self.page.title = TITULOS_JANELA[chave]
        if em_sistema:
            pass          # o painel de backup mantém o próprio estado: navegar até aqui não reconfere nem recria nada
        elif em_cadastros:
            self.area_cadastros.carregar()
            self.funcionarios.carregar()
            self.funcionarios.atualizar_historico()
        else:
            self.financeiro.carregar(incluir_historico=chave == MODULO_MOVIMENTACOES and abrir_historico,
                                    incluir_pendencias=chave == MODULO_PENDENCIAS,
                                    incluir_posicao=chave == MODULO_INICIO)
            if chave == MODULO_INICIO:
                self.painel_inicio.carregar()
            self.financeiro.definir_inicio_visivel(chave == MODULO_INICIO)
            self._mostrar_area_financeira(chave)
            self.financeiro.definir_sub_abas_visiveis(chave == MODULO_MOVIMENTACOES)
            if chave == MODULO_MOVIMENTACOES:
                self.form_entrada.carregar_opcoes()
                self.form_obrigacao.carregar_opcoes()
        self.page.update()

    def _montar_area_cadastros(self) -> ft.Column:
        conteudo_funcionarios = self.funcionarios.construir_conteudo()
        # Dentro de Cadastros, "Funcionários" é uma seção: o título da área é "Cadastros".
        self.funcionarios.titulo_secao.size = 20
        # O cabeçalho (título, descrição, abas Cadastro/Pagamento/Histórico e mensagem) fica fixo; só o restante rola. Antes, a
        # coluna inteira rolava e as abas sumiam da tela ao rolar (rolagem aninhada).
        fixos, rolavel = conteudo_funcionarios.controls[:4], conteudo_funcionarios.controls[4:]
        conteudo_funcionarios.controls = [*fixos, ft.Column(rolavel, spacing=16, scroll=ft.ScrollMode.AUTO, expand=True,
                                                            horizontal_alignment=ft.CrossAxisAlignment.STRETCH)]
        conteudo_funcionarios.scroll = None
        return self.area_cadastros.construir(conteudo_funcionarios)

    def _montar_area_sistema(self) -> ft.Control:
        if self.painel_backup is not None:
            return self.painel_backup.construir_area()
        return ft.Column([titulo_pagina("Sistema"), ft.Text("Esta sessão não tem pasta de backups configurada.",
                                                            color=tema.SECUNDARIO)], spacing=tokens.ESPACO_M)

    def montar(self) -> None:
        configurar_pagina(self.page, TITULOS_JANELA[MODULO_INICIO])
        self.financeiro.definir_movimentacoes(
            entrada=self.form_entrada.construir(), obrigacao=self.form_obrigacao.construir(),
            painel_pagamento=self.painel_pagamento.conteudo, ao_pagar=self._abrir_pagamento,
            ao_nova_obrigacao=lambda: self.ir_para("obrigacao"))
        self.financeiro.definir_inicio(self.painel_inicio.construir(), self.painel_inicio.atalhos)
        self.container_financeiro.content = self.financeiro.construir_conteudo(incluir_historico=False)
        self.financeiro.definir_abas_visiveis(False)
        self._mostrar_area_financeira(MODULO_INICIO)
        self.container_funcionarios.content = self._montar_area_cadastros()
        self.container_sistema.content = self._montar_area_sistema()
        pilha = ft.Column(
            [self.container_financeiro, self.container_funcionarios, self.container_sistema],
            expand=True,
            spacing=0,
        )
        self.page.add(self.estrutura.montar(pilha))
        if self.painel_backup is not None and hasattr(self.page, "run_task"):
            self.page.run_task(self.painel_backup.conferir)      # a conferência das cópias roda fora da thread da tela
