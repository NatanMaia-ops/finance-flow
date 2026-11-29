"""Demonstração temporária com dados sintéticos; não abre banco existente."""
import tempfile
from pathlib import Path
import sys

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

import flet as ft
from casa_v2.tela_funcionarios import TelaFuncionarios
from casa_v2.persistencia.repositorio import RepositorioSqlite
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from tests.apoio import gerador as g
from tests.conftest import op, semear


async def main(page):
    banco = Path(tempfile.mkdtemp(prefix="casa-c1-demo-")) / "sintetico.sqlite"
    repo = RepositorioSqlite.criar(banco, data_corte=g.CORTE)
    try:
        semear(repo, g.base())
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Funcionário exemplo")
        TelaFuncionarios(page, repo).montar()
    except BaseException:
        repo.fechar()
        raise

    async def fechar(e):
        repo.fechar()

    page.on_close = fechar


if __name__ == "__main__":
    ft.run(main)
