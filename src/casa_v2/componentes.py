"""Componentes visuais compartilhados do Design System Rural Premium v1 (M4.2-D1).

Ficam fora de ``interface/`` porque usam Flet (aquele pacote é puro, sem Flet: ``tests/test_interface_consultas.py``).

Só o que mais de uma tela usa: painel, cartão interno, botões primário e secundário, abas, título de página e o tema da página.
Controles nativos do Flet; sem regra de negócio, sem SQL e sem layout de tela. ``navegacao`` reexporta ``painel`` e
``estilo_primario`` para preservar as importações existentes.
"""
from __future__ import annotations

import flet as ft

from .interface import tema, tokens

PESO_SEMIBOLD = ft.FontWeight.W_600
PESO_MEDIO = ft.FontWeight.W_500
PESO_NORMAL = ft.FontWeight.NORMAL


def tema_da_pagina() -> ft.Theme:
    """Tema Material da aplicação: semente marrom, fonte do sistema, botão secundário e campos com borda de controle."""
    borda = lambda cor, largura: ft.BorderSide(largura, cor)
    return ft.Theme(
        color_scheme_seed=tema.MARROM,
        font_family=tokens.FONTE_FAMILIA,
        outlined_button_theme=ft.OutlinedButtonTheme(style=estilo_secundario()),
        input_decoration_theme=ft.InputDecorationTheme(
            border=ft.OutlineInputBorder(side=borda(tema.BORDA_CONTROLE, 1), border_radius=tokens.RAIO_CONTROLE),
        ),
    )


def estilo_primario() -> ft.ButtonStyle:
    # Desabilitado precisa parecer desabilitado: a cor fixa de antes deixava o botão inativo igual ao ativo.
    return ft.ButtonStyle(
        bgcolor={ft.ControlState.DISABLED: tema.BORDA, ft.ControlState.DEFAULT: tema.MARROM},
        color={ft.ControlState.DISABLED: tema.SECUNDARIO, ft.ControlState.DEFAULT: tema.BRANCO},
        shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
        padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_L, vertical=tokens.ESPACO_M),
    )


def estilo_secundario() -> ft.ButtonStyle:
    """Botão de contorno: texto marrom, borda de controle (3:1) e o mesmo raio do primário."""
    return ft.ButtonStyle(
        color={ft.ControlState.DISABLED: tema.SECUNDARIO, ft.ControlState.DEFAULT: tema.MARROM},
        side={ft.ControlState.DEFAULT: ft.BorderSide(1, tema.BORDA_CONTROLE)},
        shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
        padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_L, vertical=tokens.ESPACO_M),
    )


def titulo_pagina(texto: str, *, tamanho: int = tokens.TAM_TITULO_PAGINA) -> ft.Text:
    return ft.Text(texto, size=tamanho, weight=PESO_SEMIBOLD, color=tema.TEXTO)


def painel(titulo: str, controles: list, subtitulo: str | None = None, col: dict | None = None) -> ft.Container:
    """Cartão de primeiro nível: fundo branco, raio de cartão, título de seção e subtítulo auxiliar."""
    conteudo = [ft.Text(titulo, size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.TEXTO)]
    if subtitulo:
        conteudo.append(ft.Text(subtitulo, color=tema.SECUNDARIO, size=13))
    return ft.Container(
        content=ft.Column(conteudo + controles, spacing=tokens.ESPACO_M),
        padding=tokens.PADDING_PAINEL,
        bgcolor=tema.BRANCO,
        border_radius=tokens.RAIO_CARTAO,
        col=col or {"xs": 12},
    )


def cartao_interno(conteudo: ft.Control, *, fundo: str = tema.SUPERFICIE, borda: ft.Border | None = None,
                   padding: int = tokens.PADDING_CARTAO_INTERNO, **kw) -> ft.Container:
    """Cartão dentro de um painel (linha de lista, cartão de conta, métrica). Um nível só: não aninhe outro cartão dentro."""
    return ft.Container(content=conteudo, padding=padding, bgcolor=fundo, border=borda, border_radius=tokens.RAIO_CARTAO, **kw)


def aba(texto: str, ao_clicar, selecionada: bool = False) -> ft.Button:
    """Botão de sub-seção (Cadastros, Movimentações, Funcionários): selecionada em dourado com texto escuro."""
    botao = ft.Button(texto, on_click=ao_clicar, style=ft.ButtonStyle(
        shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
        padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_L, vertical=tokens.ESPACO_M)))
    marcar_aba(botao, selecionada)
    return botao


def marcar_aba(botao: ft.Button, selecionada: bool) -> None:
    botao.bgcolor = tema.DOURADO if selecionada else tema.SUPERFICIE
    botao.color = tema.TEXTO
