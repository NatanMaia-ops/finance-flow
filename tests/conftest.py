import itertools
from datetime import date

import pytest

from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador


@pytest.fixture
def relogio():
    contador = itertools.count()
    return lambda: f"2026-10-13T12:00:{next(contador) % 60:02d}+00:00"


@pytest.fixture
def banco(tmp_path):
    return tmp_path / "v2.sqlite"


@pytest.fixture
def repo(banco, relogio):
    r = RepositorioSqlite.criar(banco, data_corte=date(2026, 1, 1), relogio=relogio)
    yield r
    r.fechar()


def op(n: int) -> str:
    """operation_id determinístico para os testes."""
    return gerador.uid(f"op{n}")


def semear(repo, ledger):
    """Carga inicial sintética (uma operação), para testes que precisam de catálogos/compromissos."""
    from casa_v2.aplicacao.servicos import hash_pedido
    return repo.executar(operation_id=op(0), tipo="carga_sintetica", request_hash=hash_pedido("carga", {"n": 0}),
                         transformar=lambda antigo: (ledger, {"carga": True}))
