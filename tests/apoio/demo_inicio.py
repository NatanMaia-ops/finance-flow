"""Demonstração desktop sintética da M3.4: banco NOVO, vazio e não configurado (só o esquema criado).

Diferente das demonstrações anteriores, nada é semeado nem configurado por script: o início da operação, os meios, a conta e
os cadastros precisam ser feitos pela interface. A pasta do banco vem da variável ``CASA_M34_PASTA`` (criada pelo teste, com o
prefixo ``casa-m34-demo-`` dentro da pasta temporária) para o teste poder fechar e reabrir o MESMO banco; sem ela, cria uma
pasta temporária própria. Recusa qualquer outra pasta: nunca abre nem cria um banco fora do temporário sintético.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

import flet as ft

from casa_v2.navegacao import AplicacaoCasaDoLeite
from casa_v2.persistencia.repositorio import RepositorioSqlite

PREFIXO = "casa-m34-demo-"
NOME_BANCO = "novo.sqlite"


def pasta_da_demonstracao() -> Path:
    informada = os.environ.get("CASA_M34_PASTA")
    if not informada:
        return Path(tempfile.mkdtemp(prefix=PREFIXO))
    pasta = Path(informada).resolve()
    temporario = Path(tempfile.gettempdir()).resolve()
    if pasta.parent != temporario or not pasta.name.startswith(PREFIXO) or not pasta.is_dir():
        raise SystemExit("CASA_M34_PASTA deve ser uma pasta casa-m34-demo-* dentro da pasta temporária")
    return pasta


def abrir_ou_criar(pasta: Path) -> RepositorioSqlite:
    caminho = pasta / NOME_BANCO
    if caminho.exists():
        return RepositorioSqlite.abrir(caminho)
    return RepositorioSqlite.criar(caminho, data_corte=None)


async def main(page):
    repo = abrir_ou_criar(pasta_da_demonstracao())
    try:
        AplicacaoCasaDoLeite(page, repo).montar()
    except BaseException:
        repo.fechar()
        raise

    async def fechar(e):
        repo.fechar()

    page.on_close = fechar


if __name__ == "__main__":
    ft.run(main)
