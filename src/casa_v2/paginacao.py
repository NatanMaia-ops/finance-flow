"""Paginação simples na camada de apresentação (A2.2).

Só a página atual vira controles Flet; os itens completos continuam em memória como dados leves. Totais e resumos são
sempre do conjunto completo (quem chama passa o total completo), nunca da página. Sem SQL e sem regra de dinheiro aqui.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Sequence

import flet as ft

from .componentes import estilo_secundario
from .interface import tema, tokens

TAMANHO_PAGINA = 50


def total_paginas(total: int, tamanho: int = TAMANHO_PAGINA) -> int:
    """Número de páginas: pelo menos 1, mesmo com lista vazia."""
    return max(1, -(-total // tamanho))


class Paginador:
    """Estado e controles (barra de cima e de baixo) de uma lista paginada. A página é 1-based."""

    def __init__(self, ao_mudar: Callable[[], Awaitable[None]], *, tamanho: int = TAMANHO_PAGINA) -> None:
        self._ao_mudar = ao_mudar
        self.tamanho = tamanho
        self.pagina = 1
        self.total = 0
        self._barras = [self._criar_barra(), self._criar_barra()]
        self.barras = [b["linha"] for b in self._barras]
        self._sincronizar()

    # ------------------------------------------------------------------ estado
    @property
    def paginas(self) -> int:
        return total_paginas(self.total, self.tamanho)

    def faixa(self) -> tuple[int, int]:
        """(a, b) 1-based da página atual; (0, 0) quando não há itens."""
        if self.total == 0:
            return 0, 0
        a = (self.pagina - 1) * self.tamanho + 1
        return a, min(self.total, a + self.tamanho - 1)

    def definir_total(self, total: int) -> None:
        """Ajusta a página quando o total encolheu (ou cresceu) e atualiza os controles."""
        self.total = max(0, total)
        self.pagina = min(max(1, self.pagina), self.paginas)
        self._sincronizar()

    def esvaziar(self) -> None:
        """Sem itens (falha ou lista indisponível): esconde a barra mas mantém a página, para a próxima leitura bem-sucedida."""
        self.total = 0
        self._sincronizar()

    def reiniciar(self) -> None:
        self.pagina = 1

    def fatia(self, itens: Sequence) -> Sequence:
        inicio = (self.pagina - 1) * self.tamanho
        return itens[inicio:inicio + self.tamanho]

    # ------------------------------------------------------------------ controles
    def _criar_barra(self) -> dict:
        anterior = ft.OutlinedButton("Anterior", on_click=self._anterior, style=estilo_secundario())
        proxima = ft.OutlinedButton("Próxima", on_click=self._proxima, style=estilo_secundario())
        numero = ft.Text("", color=tema.TEXTO, size=13)
        exibindo = ft.Text("", color=tema.SECUNDARIO, size=13)
        linha = ft.Row([anterior, numero, proxima, exibindo], wrap=True, spacing=tokens.ESPACO_M,
                       run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.CENTER, visible=False)
        return {"linha": linha, "anterior": anterior, "proxima": proxima, "numero": numero, "exibindo": exibindo}

    def _sincronizar(self) -> None:
        a, b = self.faixa()
        muitas = self.paginas > 1
        for barra in self._barras:
            barra["linha"].visible = self.total > 0
            barra["anterior"].visible = muitas
            barra["proxima"].visible = muitas
            barra["numero"].visible = muitas
            barra["anterior"].disabled = self.pagina <= 1
            barra["proxima"].disabled = self.pagina >= self.paginas
            barra["numero"].value = f"Página {self.pagina} de {self.paginas}"
            barra["exibindo"].value = f"Exibindo {a}–{b} de {self.total}" if self.total else ""

    async def _anterior(self, e) -> None:
        if self.pagina > 1:
            self.pagina -= 1
            self._sincronizar()
            await self._ao_mudar()

    async def _proxima(self, e) -> None:
        if self.pagina < self.paginas:
            self.pagina += 1
            self._sincronizar()
            await self._ao_mudar()
