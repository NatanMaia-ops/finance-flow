"""Estrutura compartilhada de layout e navegação lateral Flet (DEV-01C2; quatro áreas na M3.1).

Preserva a identidade visual aprovada no C1 (``tema.py``), oferece responsividade para janelas grandes, médias e
reduzidas (alternando entre barra lateral fixa e cabeçalho compacto quando a largura cai abaixo de ``LARGURA_COMPACTA``)
e organiza a aplicação nas quatro áreas aprovadas, reaproveitando as telas existentes:
1. Início: preparo de primeiro acesso e atalhos (``tela_inicio``, M3.4) e posição financeira (``TelaFinanceiro``, seção
   Posição Financeira).
2. Movimentações: histórico de pagamentos e de entradas (``TelaFinanceiro``, seção Histórico) e os formulários de
   registrar entrada e registrar obrigação (``tela_movimentacoes``, M3.2).
3. Pendências: obrigações de fornecedores (``TelaFinanceiro``, seção Pendências), com a ação Pagar (parcial ou total).
4. Cadastros (M3.3): funcionários (``TelaFuncionarios``, C1 integral), fornecedores, categorias, contas financeiras e
   meios de pagamento (``tela_cadastros``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

import flet as ft

from .interface import tema

MODULO_INICIO = "inicio"
MODULO_MOVIMENTACOES = "movimentacoes"
MODULO_PENDENCIAS = "pendencias_pagamentos"
MODULO_CADASTROS = "cadastros"
MODULO_FUNCIONARIOS = MODULO_CADASTROS  # os funcionários agora vivem em Cadastros; o nome antigo continua válido
LARGURA_COMPACTA = 800  # abaixo disso o menu lateral (250) deixaria os filtros estreitos demais
LARGURA_MENU = 250  # cabe "Movimentações (atual)" em uma linha
LARGURA_ITEM_MENU = LARGURA_MENU - 2 * 20  # a barra lateral tem 20 de respiro de cada lado


@dataclass(frozen=True)
class ItemNavegacao:
    chave: str
    titulo: str
    icone: object


ITENS_PRINCIPAIS: tuple[ItemNavegacao, ...] = (
    ItemNavegacao(MODULO_INICIO, "Início", ft.Icons.HOME),
    ItemNavegacao(MODULO_MOVIMENTACOES, "Movimentações", ft.Icons.SWAP_HORIZ),
    ItemNavegacao(MODULO_PENDENCIAS, "Pendências", ft.Icons.PENDING_ACTIONS),
    ItemNavegacao(MODULO_CADASTROS, "Cadastros", ft.Icons.FOLDER_SHARED),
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
}


def configurar_pagina(page, titulo: str) -> None:
    page.title = titulo
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed=tema.MARROM)
    page.bgcolor = tema.FUNDO
    page.padding = 0


def estilo_primario() -> ft.ButtonStyle:
    # Desabilitado precisa parecer desabilitado: a cor fixa de antes deixava o botão inativo igual ao ativo.
    return ft.ButtonStyle(
        bgcolor={ft.ControlState.DISABLED: tema.BORDA, ft.ControlState.DEFAULT: tema.MARROM},
        color={ft.ControlState.DISABLED: tema.SECUNDARIO, ft.ControlState.DEFAULT: tema.BRANCO},
    )


def painel(titulo: str, controles: list, subtitulo: str | None = None, col: dict | None = None) -> ft.Container:
    conteudo = [ft.Text(titulo, size=18, weight=ft.FontWeight.BOLD, color=tema.TEXTO)]
    if subtitulo:
        conteudo.append(ft.Text(subtitulo, color=tema.SECUNDARIO, size=13))
    return ft.Container(
        content=ft.Column(conteudo + controles, spacing=12),
        padding=18,
        bgcolor=tema.BRANCO,
        border_radius=12,
        col=col or {"xs": 12},
    )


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
        self.area_conteudo = ft.Container(expand=True, max_width=1200, padding=24, bgcolor=tema.FUNDO)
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
            shape=ft.RoundedRectangleBorder(radius=8),
            padding=ft.Padding.all(10),
            alignment=ft.Alignment.CENTER_LEFT,
        )

    def _montar_sidebar(self) -> ft.Container:
        controles_menu = []
        for item in self.itens:
            icone = ft.Icon(item.icone, size=20)
            rotulo = ft.Text(item.titulo, expand=True)
            # TextButton (e não Container com clique): entra na ordem de foco do Tab, ativa com Enter/Espaço e expõe Invoke no UIA.
            # (Um invólucro ft.Semantics com exclude_semantics expunha um botão cujo Invoke não fazia nada: verificado.)
            bloco = ft.TextButton(
                content=ft.Row([icone, rotulo], spacing=10),
                style=self._estilo_item(False),
                width=LARGURA_ITEM_MENU,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
            )
            self.botoes_laterais[item.chave] = bloco
            controles_menu.append(bloco)

        return ft.Container(
            width=LARGURA_MENU,
            bgcolor=tema.MARROM,
            padding=20,
            content=ft.Column([
                ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=34),
                ft.Text("Casa do Leite", color=tema.BRANCO, size=20, weight=ft.FontWeight.BOLD),
                ft.Text("Gestão Financeira Rural", color=tema.DOURADO, size=12),
                ft.Divider(color=tema.DOURADO),
                *controles_menu,
            ], spacing=12),
        )

    def _montar_barra_compacta(self) -> ft.Container:
        botoes = []
        for item in self.itens:
            btn = ft.Button(
                item.titulo,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
            )
            self.botoes_compactos[item.chave] = btn
            botoes.append(btn)
        return ft.Container(
            visible=False,
            bgcolor=tema.MARROM,
            padding=12,
            content=ft.Column([
                ft.Row([
                    ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=24),
                    ft.Text("Casa do Leite", color=tema.BRANCO, size=17, weight=ft.FontWeight.BOLD),
                    ft.Text("· Gestão Financeira Rural", color=tema.DOURADO, size=12),
                ], wrap=True, spacing=8),
                ft.Row(botoes, wrap=True, spacing=8, run_spacing=8),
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
            icone.color = tema.MARROM if selecionado else tema.DOURADO
            rotulo.color = tema.MARROM if selecionado else tema.BRANCO
            rotulo.weight = ft.FontWeight.BOLD if selecionado else ft.FontWeight.NORMAL
            rotulo.value = f"{item.titulo} (atual)" if selecionado else item.titulo

            btn = self.botoes_compactos[item.chave]
            btn.bgcolor = tema.DOURADO if selecionado else tema.SUPERFICIE
            btn.color = tema.TEXTO
            btn.content = f"{item.titulo} (atual)" if selecionado else item.titulo

    def ajustar_largura(self, largura: int | float | None = None) -> None:
        largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
        atual = largura if largura_valida else getattr(self.page, "width", None)
        atual_valida = isinstance(atual, (int, float)) and not isinstance(atual, bool) and atual > 0
        compacto = atual_valida and atual < LARGURA_COMPACTA
        self.sidebar.visible = not compacto
        self.barra_compacta.visible = compacto
        self.area_conteudo.padding = 14 if compacto else 24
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
    """Aplicação desktop Flet com as quatro áreas: Início, Movimentações, Pendências e Cadastros."""

    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today):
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
            ouvintes_largura=(self.financeiro.ajustar_largura,),
        )
        self.container_financeiro = ft.Container(expand=True, visible=True)
        self.container_funcionarios = ft.Container(expand=True, visible=False)
        self.form_entrada = FormularioEntrada(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.form_obrigacao = FormularioObrigacao(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.painel_pagamento = PainelPagamentoFornecedor(
            page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas, ao_fechar=self._fechar_pagamento)

        self.area_cadastros = AreaCadastros(page, repo, hoje=hoje, ao_alterar=self.atualizar_apos_cadastro)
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
        self.financeiro.carregar()
        self.funcionarios.carregar()

    def atualizar_consultas(self) -> None:
        """Depois de gravar: Início, Pendências e Histórico releem o banco (nada é atualizado por conta própria)."""
        self.financeiro.carregar()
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
            await self.selecionar_modulo(MODULO_MOVIMENTACOES)
            self.financeiro.mostrar_secao(_DESTINO_FORMULARIO[destino], "Movimentações")
        elif destino in _DESTINO_AREA:
            await self.selecionar_modulo(_DESTINO_AREA[destino])
        elif destino in _DESTINO_CADASTROS:
            await self.selecionar_modulo(MODULO_CADASTROS)
            self.area_cadastros.mostrar(_DESTINO_CADASTROS[destino])
        else:
            return
        self.page.update()

    async def selecionar_modulo(self, chave: str) -> None:
        if chave not in TITULOS_JANELA:
            return
        self.modulo_atual = chave
        self.estrutura.definir_ativo(chave)
        em_cadastros = chave == MODULO_CADASTROS
        self.container_financeiro.visible = not em_cadastros
        self.container_funcionarios.visible = em_cadastros
        self.page.title = TITULOS_JANELA[chave]
        if em_cadastros:
            self.area_cadastros.carregar()
            self.funcionarios.carregar()
            self.funcionarios.atualizar_historico()
        else:
            self.financeiro.carregar()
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

    def montar(self) -> None:
        configurar_pagina(self.page, TITULOS_JANELA[MODULO_INICIO])
        self.financeiro.definir_movimentacoes(
            entrada=self.form_entrada.construir(), obrigacao=self.form_obrigacao.construir(),
            painel_pagamento=self.painel_pagamento.conteudo, ao_pagar=self._abrir_pagamento)
        self.financeiro.definir_inicio(self.painel_inicio.construir())
        self.container_financeiro.content = self.financeiro.construir_conteudo()
        self.financeiro.definir_abas_visiveis(False)
        self._mostrar_area_financeira(MODULO_INICIO)
        self.container_funcionarios.content = self._montar_area_cadastros()
        pilha = ft.Column(
            [self.container_financeiro, self.container_funcionarios],
            expand=True,
            spacing=0,
        )
        self.page.add(self.estrutura.montar(pilha))
