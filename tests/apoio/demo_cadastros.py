"""Demonstração desktop sintética da M3.3 (Cadastros): a mesma da C2, com o início da operação já definido.

A abertura de conta exige o início da operação configurado; a tela para defini-lo ainda não existe (necessidade da M3.4), então
esta demonstração o configura por serviço, só para poder exercitar a abertura de conta. Banco exclusivamente temporário e
sintético; não abre nem acessa nenhum banco existente ou dado real.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

import flet as ft

from casa_v2.aplicacao.configuracao import ServicoConfiguracaoOperacao
from casa_v2.navegacao import AplicacaoCasaDoLeite
from tests.apoio import demo_consultas_financeiras as base
from tests.apoio import gerador as g
from tests.conftest import op


def preparar_repositorio_demo(pasta: Path):
    repo = base.preparar_repositorio_demo(pasta)
    try:
        ServicoConfiguracaoOperacao(repo, hoje=lambda: base.HOJE_SINTETICO).configurar_inicio_operacao(
            operation_id=op(90), data_inicio=g.CORTE)
    except BaseException:
        repo.fechar()
        raise
    return repo


async def main(page):
    pasta = Path(tempfile.mkdtemp(prefix="casa-m33-demo-"))
    repo = preparar_repositorio_demo(pasta)
    try:
        AplicacaoCasaDoLeite(page, repo, hoje=lambda: base.HOJE_SINTETICO).montar()
    except BaseException:
        repo.fechar()
        raise

    async def fechar(e):
        repo.fechar()

    page.on_close = fechar


if __name__ == "__main__":
    ft.run(main)
