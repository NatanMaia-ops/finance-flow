"""Estrutura compartilhada de layout e navegação lateral Flet (DEV-01C2).

Preserva a identidade visual aprovada no C1 (``tema.py``), oferece responsividade para janelas grandes, médias e
reduzidas (alternando entre barra lateral fixa e cabeçalho compacto quando a largura cai abaixo de ``LARGURA_COMPACTA``)
e hospeda os módulos principais:
1. Pendências e Pagamentos (módulo inicial prioritário).
2. Funcionários (funcionalidades integrais do C1 preservadas).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

import flet as ft

from .interface import tema

MODULO_PENDENCIAS = "pendencias_pagamentos"
MODULO_FUNCIONARIOS = "funcionarios"
LARGURA_COMPACTA = 760


@dataclass(frozen=True)
class ItemNavegacao:
    chave: str
    titulo: str
    icone: object


ITENS_PRINCIPAIS: tuple[ItemNavegacao, ...] = (
    ItemNavegacao(MODULO_PENDENCIAS, "Pendências e Pagamentos", ft.Icons.ACCOUNT_BALANCE_WALLET),
    ItemNavegacao(MODULO_FUNCIONARIOS, "Funcionários", ft.Icons.PEOPLE),
)


def configurar_pagina(page, titulo: str) -> None:
    page.title = titulo
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = ft.Theme(color_scheme_seed=tema.MARROM)
    page.bgcolor = tema.FUNDO
    page.padding = 0


def estilo_primario() -> ft.ButtonStyle:
    return ft.ButtonStyle(bgcolor=tema.MARROM, color=tema.BRANCO)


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
        self.botoes_laterais: dict[str, ft.Container] = {}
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

    def _montar_sidebar(self) -> ft.Container:
        controles_menu = []
        for item in self.itens:
            icone = ft.Icon(item.icone, size=20)
            rotulo = ft.Text(item.titulo, expand=True)
            bloco = ft.Container(
                content=ft.Row([icone, rotulo], spacing=10),
                padding=10,
                border_radius=8,
                ink=True,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
            )
            self.botoes_laterais[item.chave] = bloco
            controles_menu.append(bloco)

        return ft.Container(
            width=215,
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
            bloco.bgcolor = tema.DOURADO if selecionado else tema.MARROM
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
    """Aplicação desktop Flet integrada: Pendências e Pagamentos (inicial) + Funcionários (C1)."""

    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today):
        from .tela_financeiro import TelaFinanceiro
        from .tela_funcionarios import TelaFuncionarios

        self.page = page
        self.repo = repo
        self.financeiro = TelaFinanceiro(page, repo, hoje=hoje)
        self.funcionarios = TelaFuncionarios(page, repo, hoje=hoje)
        self.modulo_atual = MODULO_PENDENCIAS
        self.estrutura = EstruturaNavegacao(
            page,
            itens=ITENS_PRINCIPAIS,
            ativo_inicial=MODULO_PENDENCIAS,
            ao_selecionar=self.selecionar_modulo,
            ouvintes_largura=(self.financeiro.ajustar_largura,),
        )
        self.container_financeiro = ft.Container(expand=True, visible=True)
        self.container_funcionarios = ft.Container(expand=True, visible=False)

    async def selecionar_modulo(self, chave: str) -> None:
        if chave not in (MODULO_PENDENCIAS, MODULO_FUNCIONARIOS):
            return
        self.modulo_atual = chave
        self.estrutura.definir_ativo(chave)
        em_pendencias = chave == MODULO_PENDENCIAS
        self.container_financeiro.visible = em_pendencias
        self.container_funcionarios.visible = not em_pendencias
        if em_pendencias:
            self.page.title = "Casa do Leite · Pendências e Pagamentos"
            self.financeiro.carregar()
        else:
            self.page.title = "Casa do Leite · Funcionários"
            self.funcionarios.carregar()
            self.funcionarios.atualizar_historico()
        self.page.update()

    def montar(self) -> None:
        configurar_pagina(self.page, "Casa do Leite · Pendências e Pagamentos")
        self.container_financeiro.content = self.financeiro.construir_conteudo()
        self.container_funcionarios.content = self.funcionarios.construir_conteudo()
        pilha = ft.Column(
            [self.container_financeiro, self.container_funcionarios],
            expand=True,
            spacing=0,
        )
        self.page.add(self.estrutura.montar(pilha))
