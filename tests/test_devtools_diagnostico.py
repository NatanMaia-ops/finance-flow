"""Testes isolados do diagnostico arquitetural."""

import ast

import pytest

from scripts import diagnostico as d


@pytest.mark.parametrize(
    "modulo,esperado",
    [
        ("casa_v2", "raiz"),
        ("casa_v2.main", "raiz"),
        ("casa_v2.dominio", "dominio"),
        ("casa_v2.dominio.domain", "dominio"),
        ("casa_v2.aplicacao", "aplicacao"),
        ("casa_v2.interface", "interface"),
        ("casa_v2.persistencia", "persistencia"),
        ("casa_v2.navegacao", "raiz"),
    ],
)
def test_camada(modulo, esperado):
    assert d.camada(modulo) == esperado


@pytest.mark.parametrize(
    "arquivo,esperado",
    [
        (
            "src/casa_v2/__init__.py",
            "casa_v2",
        ),
        (
            "src/casa_v2/dominio/domain.py",
            "casa_v2.dominio.domain",
        ),
        (
            "src/casa_v2/dominio/__init__.py",
            "casa_v2.dominio",
        ),
    ],
)
def test_nome_modulo(arquivo, esperado):
    assert d.nome_modulo(arquivo) == esperado


def test_inventario_git(monkeypatch):
    monkeypatch.setattr(
        d,
        "git",
        lambda *args: "b.py\0a.py\0",
    )

    assert d.arquivos_python() == ["a.py", "b.py"]


def test_analisar_arquivo(tmp_path):
    arquivo = tmp_path / "modulo.py"

    arquivo.write_text(
        "class Exemplo:\n"
        "    def metodo(self):\n"
        "        pass\n"
        "\n"
        "async def executar():\n"
        "    pass\n",
        encoding="utf-8",
    )

    resultado = d.analisar_arquivo(arquivo)

    assert resultado["linhas"] == 6
    assert resultado["classes"] == 1
    assert resultado["funcoes"] == 2
    assert isinstance(resultado["arvore"], ast.Module)


CONHECIDOS = {
    "casa_v2",
    "casa_v2.dominio",
    "casa_v2.dominio.domain",
    "casa_v2.dominio.calculations",
    "casa_v2.interface",
    "casa_v2.interface.tela",
}


@pytest.mark.parametrize(
    "codigo,esperado",
    [
        (
            "import casa_v2.dominio.domain",
            {"casa_v2.dominio.domain"},
        ),
        (
            "from casa_v2.dominio import domain",
            {"casa_v2.dominio.domain"},
        ),
        (
            "from .domain import Valor",
            {"casa_v2.dominio.domain"},
        ),
        (
            "from ..interface import tela",
            {"casa_v2.interface.tela"},
        ),
        (
            "import json\nimport pathlib",
            set(),
        ),
        (
            "import casa_v2.dominio.calculations",
            set(),
        ),
        (
            "from casa_v2.dominio import Valor",
            {"casa_v2.dominio"},
        ),
    ],
)
def test_resolver_imports(codigo, esperado):
    resultado = d.resolver_imports(
        ast.parse(codigo),
        "casa_v2.dominio.calculations",
        False,
        CONHECIDOS,
    )

    assert resultado == esperado


def test_import_relativo_em_pacote():
    resultado = d.resolver_imports(
        ast.parse("from . import domain"),
        "casa_v2.dominio",
        True,
        CONHECIDOS,
    )

    assert resultado == {"casa_v2.dominio.domain"}


def test_grafo_sem_ciclos():
    grafo = {
        "a": {"b"},
        "b": {"c"},
        "c": set(),
    }

    assert d.componentes_circulares(grafo) == []


def test_grafo_com_ciclo():
    grafo = {
        "a": {"b"},
        "b": {"c"},
        "c": {"a"},
        "d": {"a"},
    }

    assert d.componentes_circulares(grafo) == [
        ["a", "b", "c"],
    ]


def test_grafo_com_componentes_distintos():
    grafo = {
        "a": {"b"},
        "b": {"a", "c"},
        "c": {"d"},
        "d": {"c"},
        "e": set(),
    }

    assert d.componentes_circulares(grafo) == [
        ["a", "b"],
        ["c", "d"],
    ]


def test_grafo_vazio():
    assert d.componentes_circulares({}) == []


def test_dominio_independente():
    grafo = {
        "casa_v2.dominio.domain": {
            "casa_v2.dominio.calculations",
        },
        "casa_v2.aplicacao.servico": {
            "casa_v2.dominio.domain",
        },
    }

    assert d.violacoes_dominio(grafo) == []


@pytest.mark.parametrize(
    "destino",
    [
        "casa_v2.interface",
        "casa_v2.persistencia.repositorio",
        "casa_v2.aplicacao.servico",
        "casa_v2.main",
    ],
)
def test_violacao_dominio(destino):
    origem = "casa_v2.dominio.domain"

    grafo = {
        origem: {destino},
    }

    assert d.violacoes_dominio(grafo) == [
        {
            "origem": origem,
            "destino": destino,
            "regra": "dominio_independente",
        },
    ]


def test_violacao_originada_no_pacote_dominio():
    grafo = {
        "casa_v2.dominio": {
            "casa_v2.interface",
        },
    }

    assert len(d.violacoes_dominio(grafo)) == 1
