"""Ponto de entrada operacional do Casa do Leite (Flet Desktop). Uso: ``python -m casa_v2 [--dados PASTA]``.

Abre o banco existente, ou, se não houver banco, pede a confirmação explícita para criar um novo, vazio e sem data de corte.
Não usa dados sintéticos nem os scripts de demonstração. Qualquer falha de abertura vira uma tela com mensagem e nenhuma
ação destrutiva: o arquivo é preservado. A lógica de caminho e de segurança está em ``inicializacao.py`` (testável sem Flet).
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date
from typing import Callable

import flet as ft

from . import atualizacao as at
from .encerramento import proteger_encerramento_asyncio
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
from .interface import tema, tokens
from .navegacao import AplicacaoCasaDoLeite, configurar_pagina, estilo_primario, painel

TITULO_INICIAL = "Casa do Leite"

# Trechos que a camada de inicialização usa para apontar o arquivo ou a pasta; na tela de erro eles vão para os detalhes técnicos.
_MARCAS_DE_LOCAL = (" O arquivo foi preservado, sem alteração, em: ", " Pasta: ")


def separar_detalhe(mensagem: str) -> tuple[str, str]:
    """Divide a mensagem de falha em (texto para o operador, trecho técnico com o local). Sem marca conhecida, a mensagem inteira
    continua visível (nada é escondido nem reescrito) e o trecho técnico fica vazio."""
    for marca in _MARCAS_DE_LOCAL:
        i = mensagem.find(marca)
        if i > 0:
            return mensagem[:i].strip(), mensagem[i:].strip()
    return mensagem, ""


class Inicializador:
    """Decide o que a janela mostra ao abrir: o aplicativo, o pedido de criação do banco ou o erro."""

    def __init__(self, page, caminhos: CaminhosDados, *, hoje: Callable[[], date] = date.today,
                 l1_do_processo: bool = False):
        self.page, self.caminhos, self._hoje = page, caminhos, hoje
        self._l1_do_processo = l1_do_processo       # o lançador Web já detém L1 neste processo (ver CoordenacaoB4)
        self.repo = None
        self.app: AplicacaoCasaDoLeite | None = None
        self._criando = False
        self._encerrando = False
        self._atualizando = False
        self._situacao_atualizacao: at.SituacaoAtualizacao | None = None
        self.chk_atualizar: ft.Checkbox | None = None
        self.btn_atualizar: ft.Button | None = None
        self.txt_andamento: ft.Text | None = None
        self.btn_criar: ft.Button | None = None
        self.detalhes_erro: ft.Column | None = None
        self.btn_detalhes: ft.TextButton | None = None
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
        """Erro de abertura (D5): a mensagem para o operador e a garantia de preservação ficam à vista; o local do banco e o
        trecho técnico ficam em "detalhes técnicos", recolhidos, mas completos e legíveis pela UIA (para suporte)."""
        principal, extra = separar_detalhe(mensagem)
        self.detalhes_erro = ft.Column(
            [ft.Text(f"Local do banco: {self.caminhos.banco}", color=tema.SECUNDARIO),
             *([ft.Text(extra, color=tema.SECUNDARIO)] if extra else [])],
            spacing=tokens.ESPACO_XS, visible=False)

        async def alternar(e):
            self.detalhes_erro.visible = not self.detalhes_erro.visible
            self.btn_detalhes.content = "Ocultar detalhes técnicos" if self.detalhes_erro.visible else "Mostrar detalhes técnicos"
            self.page.update()

        self.btn_detalhes = ft.TextButton("Mostrar detalhes técnicos", icon=ft.Icons.INFO_OUTLINE, on_click=alternar)
        self._mostrar("Não foi possível abrir o banco",
                      [ft.Text(principal, color=tema.ALERTA),
                       ft.Text("Nenhum arquivo foi alterado, recriado ou apagado; o arquivo existente foi preservado.", color=tema.SECUNDARIO),
                       ft.Row([self.btn_detalhes]), self.detalhes_erro],
                      [ft.OutlinedButton("Fechar", on_click=self.sair)])

    def _mostrar_atualizacao(self, sit: at.SituacaoAtualizacao) -> None:
        """FIN-06A, passo 3: banco do esquema 1. Nada é alterado até o operador confirmar; sem backup verificado ou com auxiliares
        ao lado do banco, a tela só orienta."""
        self._situacao_atualizacao = sit
        pronta = sit.estado == at.PRONTA
        corpo = [
            ft.Text("Os dados deste computador estão no formato da versão anterior do sistema. Para usar esta versão eles precisam "
                    "ser atualizados. A atualização nunca é feita sozinha: só depois da sua confirmação.", color=tema.TEXTO),
            ft.Text(f"Local: {self.caminhos.banco}", color=tema.SECUNDARIO)]
        self.chk_atualizar = self.btn_atualizar = self.txt_andamento = None
        acoes = []
        if pronta:
            quando = f" em {sit.quando}" if sit.quando else ""
            corpo += [
                ft.Text(f"Backup verificado do estado atual encontrado{quando} (revisão {sit.revisao}). Ele continuará intacto.",
                        color=tema.SUCESSO),
                ft.Text("O banco atual também será preservado, sem alteração, na pasta anteriores. Se algo falhar, o banco anterior "
                        "é restaurado e conferido.", color=tema.SECUNDARIO)]
            self.chk_atualizar = ft.Checkbox(
                label="Este é o único Casa do Leite aberto (a versão anterior está fechada) e quero atualizar agora.", value=False,
                on_change=self.confirmacao_mudou)
            self.btn_atualizar = ft.Button("Atualizar agora", on_click=self.atualizar, disabled=True, style=estilo_primario())
            self.txt_andamento = ft.Text("", color=tema.SECUNDARIO, visible=False)
            corpo += [self.chk_atualizar, self.txt_andamento]
            acoes.append(self.btn_atualizar)
        else:
            corpo.append(ft.Text(sit.mensagem, color=tema.ALERTA))
            acoes.append(ft.OutlinedButton("Verificar de novo", on_click=self.reverificar))
        acoes.append(ft.OutlinedButton("Sair sem atualizar", on_click=self.sair))
        self._mostrar("Atualização necessária", corpo, acoes)

    def _mostrar_resultado_atualizacao(self, r: at.ResultadoAtualizacao) -> None:
        corpo = [ft.Text(r.mensagem, color=tema.SUCESSO if r.estado == at.CONCLUIDA else tema.ALERTA)]
        if r.estado == at.CONCLUIDA:
            corpo.append(ft.Text(f"Banco anterior preservado em: {r.anterior}", color=tema.SECUNDARIO))
            acoes = [ft.Button("Abrir o sistema", on_click=self.abrir_depois_da_atualizacao, style=estilo_primario())]
            titulo = "Atualização concluída"
        else:
            corpo += [ft.Text(p, color=tema.SECUNDARIO) for p in r.preservados]
            acoes = [ft.OutlinedButton("Fechar", on_click=self.sair)]
            titulo = "A atualização não foi concluída"
        self._mostrar(titulo, corpo, acoes)

    # ---------------------------------------------------------------- fluxo
    def iniciar(self) -> None:
        situacao = avaliar_banco(self.caminhos)
        if situacao.estado == AUSENTE:
            self._mostrar_confirmacao()
        elif situacao.estado == ERRO:
            self._mostrar_erro(situacao.mensagem)
        else:
            sit = at.avaliar_atualizacao(self.caminhos)
            if sit.estado in (at.PRONTA, at.SEM_BACKUP, at.BLOQUEADA):
                self._mostrar_atualizacao(sit)
            else:
                self._abrir()

    async def confirmacao_mudou(self, e) -> None:
        if self.btn_atualizar is not None and self.chk_atualizar is not None:
            self.btn_atualizar.disabled = self.chk_atualizar.value is not True or self._atualizando
            self.page.update()

    async def reverificar(self, e) -> None:
        if not self._atualizando:
            self.iniciar()
            self.page.update()

    async def atualizar(self, e) -> None:
        """Um clique só, e só com a caixa de confirmação marcada. O trabalho roda fora da thread da tela."""
        if self._atualizando or self.chk_atualizar is None or self.chk_atualizar.value is not True:
            return
        self._atualizando = True
        self.btn_atualizar.disabled = True
        self.chk_atualizar.disabled = True
        self.txt_andamento.value = "Atualizando... não feche esta janela."
        self.txt_andamento.visible = True
        self.page.update()
        try:
            resultado = await asyncio.to_thread(at.executar_atualizacao, self.caminhos, confirmado=True,
                                                l1_do_processo=self._l1_do_processo)
        finally:
            self._atualizando = False
        self._mostrar_resultado_atualizacao(resultado)
        self.page.update()

    async def abrir_depois_da_atualizacao(self, e) -> None:
        self._abrir()
        self.page.update()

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
        self.app = AplicacaoCasaDoLeite(self.page, repo, hoje=self._hoje, pasta_backups=self.caminhos.backups,
                                    ao_encerrar=self.encerrar_aplicacao)
        self.app.montar()

        async def fechar(e):
            self.fechar_banco()

        self.page.on_close = fechar

    def fechar_banco(self) -> None:
        if self.repo is not None:
            self.repo.fechar()
            self.repo = None

    async def encerrar_aplicacao(self) -> None:
        """Rotina do botão "Encerrar aplicação" do menu: espera o backup em andamento terminar, fecha a janela e fecha o banco.
        A janela é fechada antes do banco para que uma falha ao fechá-la deixe a aplicação funcionando (o erro sobe para o menu);
        ``on_close`` também fecha o banco, e ``fechar_banco`` é idempotente."""
        if self._encerrando:
            return
        self._encerrando = True
        try:
            painel = getattr(self.app, "painel_backup", None)
            while painel is not None and painel.em_andamento:
                await asyncio.sleep(0.1)
            await self.page.window.close()
        except BaseException:
            self._encerrando = False
            raise
        self.fechar_banco()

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
    proteger_encerramento_asyncio()             # A1: sem isso o processo pode ficar vivo após fechar a janela (ver encerramento.py)
    ft.run(criar_principal(caminhos))
    return 0
