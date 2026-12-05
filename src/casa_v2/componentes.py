"""Componentes visuais compartilhados do Design System Rural Premium v1 (M4.2-D1).

Ficam fora de ``interface/`` porque usam Flet (aquele pacote é puro, sem Flet: ``tests/test_interface_consultas.py``).

Só o que mais de uma tela usa: painel, cartão interno, botões primário e secundário, abas, título de página, o tema da página e,
desde a D3, o selo de estado, o par rótulo/valor e o painel de filtros recolhível; desde a D4, a linha de cadastro; na D5, a aba com borda de seleção e nível secundário, o painel com ação no título
e o painel de filtros compacto.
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


def painel(titulo: str, controles: list, subtitulo: str | None = None, col: dict | None = None,
           acao: ft.Control | None = None) -> ft.Container:
    """Cartão de primeiro nível: fundo branco, raio de cartão, título de seção e subtítulo auxiliar. ``acao`` (opcional) fica na
    mesma linha do título, à direita, e quebra para baixo em largura estreita (D5)."""
    texto = ft.Text(titulo, size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.TEXTO)
    conteudo = [texto if acao is None else ft.Row([texto, acao], wrap=True, spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S,
                                                  alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                                  vertical_alignment=ft.CrossAxisAlignment.CENTER)]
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


def _estilo_aba(selecionada: bool, secundaria: bool) -> ft.ButtonStyle:
    """Todas as sub-abas dividem o mesmo estilo (D5). A selecionada ganha, além do dourado, borda marrom de 2 px: o destino atual
    não depende só da cor. A secundária (abas dentro de uma aba) tem o mesmo desenho, só com menos altura."""
    return ft.ButtonStyle(
        shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
        side={ft.ControlState.DEFAULT: ft.BorderSide(2, tema.MARROM)} if selecionada else None,
        padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_L, vertical=tokens.ESPACO_S if secundaria else tokens.ESPACO_M))


def aba(texto: str, ao_clicar, selecionada: bool = False, icone=None, secundaria: bool = False) -> ft.Button:
    """Botão de sub-seção (Cadastros, Movimentações, Funcionários): selecionada em dourado com texto escuro e borda marrom. ``icone``
    é opcional e só acompanha o texto (que continua sendo o rótulo do botão); ``secundaria`` é para abas dentro de uma aba."""
    botao = ft.Button(texto, icon=icone, on_click=ao_clicar, data={"secundaria": secundaria}, style=_estilo_aba(selecionada, secundaria))
    marcar_aba(botao, selecionada)
    return botao


def marcar_aba(botao: ft.Button, selecionada: bool) -> None:
    botao.bgcolor = tema.DOURADO if selecionada else tema.SUPERFICIE
    botao.color = tema.TEXTO
    secundaria = bool(isinstance(botao.data, dict) and botao.data.get("secundaria"))
    botao.style = _estilo_aba(selecionada, secundaria)


# ------------------------------------------------------------------------------------------------ D3: selo, rótulo/valor, filtros
def selo(texto: str, icone, *, cor: str = tema.SECUNDARIO, fundo: str = tema.HOVER) -> ft.Container:
    """Marca de estado ou de tipo: ícone + TEXTO sobre superfície suave. A cor reforça; o texto e o ícone dizem."""
    return ft.Container(
        content=ft.Row([ft.Icon(icone, color=cor, size=tokens.TAM_TEXTO + 2), ft.Text(texto, color=cor, weight=PESO_SEMIBOLD,
                                                                                   size=tokens.TAM_AUXILIAR + 1)],
                       spacing=tokens.ESPACO_XS, tight=True, wrap=False),
        padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_S, vertical=tokens.ESPACO_XS),
        bgcolor=fundo, border_radius=tokens.RAIO_CONTROLE)


def linha_cadastro(titulo: str, situacao: str, ativo: bool, *, detalhe: str = "", selecionado: bool = False,
                   acoes: list | None = None) -> ft.Container:
    """Linha de listagem dos Cadastros (D4): identificação principal, detalhe secundário e situação por selo (ícone + TEXTO).

    Ativo em verde discreto; inativo em tratamento neutro, com o texto ainda legível (SECUNDARIO sobre HOVER). O item escolhido no
    seletor ganha um selo "Selecionado" e fundo de destaque; a cor nunca é o único sinal.
    """
    marcas = [selo(situacao, ft.Icons.CHECK_CIRCLE if ativo else ft.Icons.PAUSE_CIRCLE,
                   cor=tema.SUCESSO if ativo else tema.SECUNDARIO,
                   fundo=tema.SUPERFICIE_SUCESSO if ativo else tema.HOVER)]
    if selecionado:
        marcas.insert(0, selo("Selecionado", ft.Icons.RADIO_BUTTON_CHECKED, cor=tema.TEXTO, fundo=tema.DOURADO))
    texto = [ft.Text(titulo, weight=PESO_SEMIBOLD, size=tokens.TAM_TITULO_COMPONENTE, color=tema.TEXTO if ativo else tema.SECUNDARIO)]
    if detalhe:
        texto.append(ft.Text(detalhe, size=tokens.TAM_AUXILIAR + 1, color=tema.SECUNDARIO))
    corpo = ft.ResponsiveRow(
        [ft.Column(texto, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
         ft.Row(marcas, wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S, alignment=ft.MainAxisAlignment.START,
                col={"xs": 12, "md": 4})],
        spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    if acoes:          # FIN-02: ações do registro (editar, inativar/reativar...), abaixo da identificação e do selo
        corpo = ft.Column([corpo, ft.Row(acoes, wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S)],
                          spacing=tokens.ESPACO_S)
    return cartao_interno(corpo, fundo=tema.HOVER if selecionado else tema.SUPERFICIE,
                          borda=ft.Border.all(2 if selecionado else 1, tema.DOURADO if selecionado else tema.BORDA))


def rotulo_valor(rotulo: str, valor: str, *, cor: str = tema.TEXTO, destaque: bool = False, col: dict | None = None,
                 alinhar_direita: bool = False) -> ft.Column:
    """Par rótulo pequeno + valor, para quadros de valores. O valor vem pronto do serviço; aqui só se apresenta."""
    return ft.Column(
        [ft.Text(rotulo, size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO),
         ft.Text(valor, size=tokens.TAM_TITULO_COMPONENTE + (2 if destaque else 0), color=cor,
                 weight=PESO_SEMIBOLD if destaque else PESO_MEDIO)],
        spacing=tokens.ESPACO_XS, col=col or {"xs": 12},
        horizontal_alignment=ft.CrossAxisAlignment.END if alinhar_direita else ft.CrossAxisAlignment.START)


class PainelFiltros:
    """Painel de filtros recolhível. Recolhido, mostra só o RESUMO do que está efetivamente aplicado; um aviso próprio diz quando há
    valores editados que ainda não foram aplicados. Recolher e expandir só trocam a visibilidade do corpo: não consultam, não
    limpam campos e não alteram resultados (o corpo, com os mesmos controles, apenas fica oculto)."""

    def __init__(self, page, titulo: str, corpo: list | None = None, subtitulo: str | None = None):
        self.page = page
        self.expandido = False
        self.resumo = ft.Text("", color=tema.TEXTO)
        self.aviso = ft.Text("", color=tema.ATENCAO, weight=PESO_SEMIBOLD, visible=False)
        self.botao = ft.OutlinedButton("Mostrar filtros", icon=ft.Icons.FILTER_LIST, on_click=self.alternar)
        self.corpo = ft.Column(list(corpo or []), spacing=tokens.ESPACO_M, visible=False)
        # D5: recolhido, o painel ocupa título + resumo (+ aviso e nota) à esquerda e o botão à direita, na mesma altura.
        # ResponsiveRow (e não Row com Column expandida): uma coluna ``expand`` dentro de ``Row(wrap=True)`` virou, no aplicativo
        # real, um retângulo cinza sem conteúdo (visto na validação desktop da D3).
        esquerda = [ft.Text(titulo, size=tokens.TAM_TITULO_COMPONENTE, weight=PESO_SEMIBOLD, color=tema.TEXTO), self.resumo, self.aviso]
        if subtitulo:
            esquerda.append(ft.Text(subtitulo, size=tokens.TAM_AUXILIAR + 1, color=tema.SECUNDARIO))
        cabecalho = ft.ResponsiveRow(
            [ft.Column(esquerda, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
             ft.Row([self.botao], alignment=ft.MainAxisAlignment.END, col={"xs": 12, "md": 4})],
            spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.painel = ft.Container(content=ft.Column([cabecalho, self.corpo], spacing=tokens.ESPACO_M),
                                   padding=tokens.PADDING_PAINEL, bgcolor=tema.BRANCO, border_radius=tokens.RAIO_CARTAO,
                                   col={"xs": 12})

    def definir_resumo(self, texto: str, *, nao_aplicado: bool = False) -> None:
        self.resumo.value = texto
        self.aviso.value = ("Há valores editados que ainda não foram aplicados. Abra os filtros e use Aplicar." if nao_aplicado else "")
        self.aviso.visible = nao_aplicado

    async def alternar(self, e=None) -> None:
        self.expandido = not self.expandido
        self.corpo.visible = self.expandido
        self.botao.content = "Ocultar filtros" if self.expandido else "Mostrar filtros"
        self.page.update()
