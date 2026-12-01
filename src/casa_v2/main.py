"""Ponto de entrada operacional do Casa do Leite (Flet Desktop). Uso: ``python -m casa_v2 [--dados PASTA]``.

Abre o banco existente, ou, se não houver banco, pede a confirmação explícita para criar um novo, vazio e sem data de corte.
Não usa dados sintéticos nem os scripts de demonstração. Qualquer falha de abertura vira uma tela com mensagem e nenhuma
ação destrutiva: o arquivo é preservado. A lógica de caminho e de segurança está em ``inicializacao.py`` (testável sem Flet).
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from typing import Callable

import flet as ft

from .inicializacao import (
    AUSENTE,
    ERRO,
    CaminhosDados,
    FalhaInicializacao,
    abrir_banco,
    avaliar_banco,
    criar_banco_novo,
    resolver_caminhos,
)
from .interface import tema
from .navegacao import AplicacaoCasaDoLeite, configurar_pagina, estilo_primario, painel

TITULO_INICIAL = "Casa do Leite"


class Inicializador:
    """Decide o que a janela mostra ao abrir: o aplicativo, o pedido de criação do banco ou o erro."""

    def __init__(self, page, caminhos: CaminhosDados, *, hoje: Callable[[], date] = date.today):
        self.page, self.caminhos, self._hoje = page, caminhos, hoje
        self.repo = None
        self.app: AplicacaoCasaDoLeite | None = None
        self._criando = False
        self.btn_criar: ft.Button | None = None
        # Aviso visível quando a janela não puder ser fechada pelo botão (nunca silencioso).
        self.aviso_saida = ft.Text("", color=tema.ALERTA, visible=False)

    # ---------------------------------------------------------------- telas
    def _mostrar(self, titulo: str, corpo: list, acoes: list) -> None:
        configurar_pagina(self.page, TITULO_INICIAL)
        self.page.controls.clear()
        self.page.add(ft.Container(
            content=ft.Column([
                ft.Container(
                    content=ft.Column([
                        ft.Row([ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=32),
                                ft.Text("Casa do Leite", size=22, weight=ft.FontWeight.W_600, color=tema.MARROM)],
                               alignment=ft.MainAxisAlignment.CENTER),
                        ft.Text("Boas-vindas" if titulo == "Criar um banco novo?" else "Abertura do sistema",
                                size=28, weight=ft.FontWeight.W_600, color=tema.TEXTO,
                                text_align=ft.TextAlign.CENTER),
                        painel(titulo, corpo + [ft.Row(acoes, wrap=True, spacing=8, run_spacing=8), self.aviso_saida]),
                    ], spacing=16, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                    width=640,
                ),
            ], scroll=ft.ScrollMode.AUTO, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
               alignment=ft.MainAxisAlignment.CENTER, expand=True),
            padding=24, expand=True, bgcolor=tema.FUNDO, alignment=ft.Alignment.CENTER))

    def _mostrar_confirmacao(self) -> None:
        self.btn_criar = ft.Button("Criar banco novo", on_click=self.criar, style=estilo_primario())
        self._mostrar(
            "Criar um banco novo?",
            [ft.Text("Ainda não existe um banco de dados do Casa do Leite neste computador.", color=tema.TEXTO),
             ft.Text(f"Local: {self.caminhos.banco}", color=tema.SECUNDARIO),
             ft.Text("Será criado um banco novo e vazio, sem importar nada. O controle financeiro começa na data que você "
                     "definir na tela Início. Se você esperava encontrar dados existentes, feche esta janela e procure o "
                     "responsável antes de criar.", color=tema.SECUNDARIO)],
            [self.btn_criar, ft.OutlinedButton("Sair sem criar", on_click=self.sair)])

    def _mostrar_erro(self, mensagem: str) -> None:
        self._mostrar("Não foi possível abrir o banco",
                      [ft.Text(mensagem, color=tema.ALERTA),
                       ft.Text(f"Local: {self.caminhos.banco}", color=tema.SECUNDARIO),
                       ft.Text("Nenhum arquivo foi alterado, recriado ou apagado.", color=tema.SECUNDARIO)],
                      [ft.OutlinedButton("Fechar", on_click=self.sair)])

    # ---------------------------------------------------------------- fluxo
    def iniciar(self) -> None:
        situacao = avaliar_banco(self.caminhos)
        if situacao.estado == AUSENTE:
            self._mostrar_confirmacao()
        elif situacao.estado == ERRO:
            self._mostrar_erro(situacao.mensagem)
        else:
            self._abrir()

    def _abrir(self) -> None:
        try:
            repo = abrir_banco(self.caminhos)
        except FalhaInicializacao as exc:
            self._mostrar_erro(str(exc))
            return
        self._entrar(repo)

    def _entrar(self, repo) -> None:
        self.repo = repo
        self.page.controls.clear()
        self.app = AplicacaoCasaDoLeite(self.page, repo, hoje=self._hoje, pasta_backups=self.caminhos.backups)
        self.app.montar()

        async def fechar(e):
            self.fechar_banco()

        self.page.on_close = fechar

    def fechar_banco(self) -> None:
        if self.repo is not None:
            self.repo.fechar()
            self.repo = None

    async def criar(self, e) -> None:
        if self._criando:                       # um clique só: a criação não se repete
            return
        self._criando = True
        if self.btn_criar is not None:
            self.btn_criar.disabled = True
            self.page.update()
        try:
            repo = criar_banco_novo(self.caminhos, confirmado=True)
        except FalhaInicializacao as exc:
            self._mostrar_erro(str(exc))
            self.page.update()
            return
        self._entrar(repo)
        self.page.update()

    async def sair(self, e) -> None:
        self.fechar_banco()
        try:
            await self.page.window.close()
        except Exception as exc:                # nunca silencioso: o operador vê o que fazer e o motivo fica na tela
            self.aviso_saida.value = ("Não foi possível fechar a janela por este botão. Feche pelo botão da barra de título. "
                                      f"({type(exc).__name__})")
            self.aviso_saida.visible = True
            self.page.update()


def criar_principal(caminhos: CaminhosDados, *, hoje: Callable[[], date] = date.today):
    async def principal(page):
        Inicializador(page, caminhos, hoje=hoje).iniciar()
    return principal


def ler_argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="casa_v2", description="Casa do Leite Financeiro")
    p.add_argument("--dados", metavar="PASTA", default=None,
                   help="pasta base dos dados (padrão: %%LOCALAPPDATA%%\\Casa do Leite); usada nos testes")
    return p.parse_args(argv)


def executar(argv: list[str] | None = None) -> int:
    args = ler_argumentos(argv)
    try:
        caminhos = resolver_caminhos(base=args.dados)
    except FalhaInicializacao as exc:
        print(str(exc), file=sys.stderr)
        return 2
    ft.run(criar_principal(caminhos))
    return 0
