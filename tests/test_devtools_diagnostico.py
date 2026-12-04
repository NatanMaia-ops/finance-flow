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


# =================================================================== relatorios, politica de falha e CI

import json
import os
import subprocess
import sys

from pathlib import Path


def _relatorio_falso(violacoes=(), ciclos=()):
    return {
        "commit": "c" * 40,
        "branch": "teste",
        "working_tree_limpa": True,
        "totais": {"arquivos_python": 1},
        "componentes_circulares": [list(c) for c in ciclos],
        "violacoes_dominio": list(violacoes),
        "grafo": {},
        "inventario": [],
    }


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    monkeypatch.setattr(d, "ROOT", repo)
    monkeypatch.delenv("CASA_DO_LEITE_DADOS", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    return tmp_path, repo


def test_relatorios_diretorio_novo_e_criado(pastas):
    base, _ = pastas

    destino = d.preparar_relatorios(base / "saida" / "diagnostico")

    assert destino.is_dir()
    assert destino == Path(os.path.realpath(base / "saida" / "diagnostico"))


def test_relatorios_diretorio_vazio_e_aceito(pastas):
    base, _ = pastas
    (base / "vazio").mkdir()

    assert d.preparar_relatorios(base / "vazio").is_dir()


def test_relatorios_diretorio_nao_vazio_e_recusado(pastas):
    base, _ = pastas
    (base / "usado").mkdir()
    (base / "usado" / "a.txt").write_text("x", encoding="utf-8")

    with pytest.raises(d.ErroRelatorios, match="novo ou vazio"):
        d.preparar_relatorios(base / "usado")


def test_relatorios_caminho_relativo_e_recusado(pastas):
    with pytest.raises(d.ErroRelatorios, match="absoluto"):
        d.preparar_relatorios("relativo")


@pytest.mark.parametrize("onde", ["repo", "repo/sub", "."])
def test_relatorios_no_repositorio_ou_acima_e_recusado(pastas, onde):
    base, _ = pastas

    with pytest.raises(d.ErroRelatorios, match="nao permitido"):
        d.preparar_relatorios(base / onde)


def test_relatorios_nunca_em_caminhos_de_dados(pastas, monkeypatch):
    base, _ = pastas
    dados = base / "dados-do-ambiente"
    local = base / "perfil"

    monkeypatch.setenv("CASA_DO_LEITE_DADOS", str(dados))
    monkeypatch.setenv("LOCALAPPDATA", str(local))

    for destino in (dados, dados / "r", local / "Casa do Leite", local / "Casa do Leite" / "r"):
        with pytest.raises(d.ErroRelatorios, match="nao permitido"):
            d.preparar_relatorios(destino)

    assert not dados.exists() and not local.exists()


def test_relatorios_erro_de_criacao_nao_vaza_caminho(pastas, monkeypatch):
    base, _ = pastas

    def negado(self, *a, **k):
        raise PermissionError("segredo-no-caminho")

    monkeypatch.setattr(Path, "mkdir", negado)

    with pytest.raises(d.ErroRelatorios) as exc:
        d.preparar_relatorios(base / "novo")

    assert "PermissionError" in str(exc.value)
    assert "segredo" not in str(exc.value)


def test_principal_grava_no_diretorio_informado(pastas, monkeypatch, capsys):
    base, _ = pastas
    monkeypatch.setattr(d, "diagnosticar", lambda: _relatorio_falso())

    codigo = d.principal(["--relatorios", str(base / "rel")])

    saida = capsys.readouterr().out

    assert codigo == 0
    assert (base / "rel" / "diagnostico.json").is_file()
    assert [p.name for p in (base / "rel").iterdir()] == ["diagnostico.json"]
    assert "DIAGNOSTICO_EXIT_CODE: 0" in saida


def test_principal_padrao_local_usa_laboratorio_temporario(pastas, monkeypatch, capsys):
    base, _ = pastas
    lab = base / "lab-temp"
    lab.mkdir()

    monkeypatch.setattr(d, "diagnosticar", lambda: _relatorio_falso())
    monkeypatch.setattr(d.tempfile, "mkdtemp", lambda **kw: str(lab))

    assert d.principal([]) == 0
    assert (lab / "diagnostico.json").is_file()


def test_diretorio_invalido_retorna_2_sem_analisar(pastas, monkeypatch, capsys):
    monkeypatch.setattr(
        d, "diagnosticar", lambda: pytest.fail("nao deve analisar")
    )

    assert d.principal(["--relatorios", "relativo"]) == 2

    saida = capsys.readouterr()

    assert "ERRO_RELATORIOS" in saida.err
    assert "DIAGNOSTICO_EXIT_CODE: 2" in saida.out


def test_erro_ao_gravar_o_relatorio_retorna_1(pastas, monkeypatch, capsys):
    base, _ = pastas
    monkeypatch.setattr(d, "diagnosticar", lambda: _relatorio_falso())

    def negado(self, *a, **k):
        raise OSError("disco cheio")

    monkeypatch.setattr(Path, "write_text", negado)

    assert d.principal(["--relatorios", str(base / "rel")]) == 1
    assert "ERRO_DIAGNOSTICO" in capsys.readouterr().err


VIOLACAO = {
    "origem": "casa_v2.dominio.domain",
    "destino": "casa_v2.interface",
    "regra": "dominio_independente",
}


@pytest.mark.parametrize("argumentos,violacoes,esperado", [
    ([], [], 0),
    ([], [VIOLACAO], 0),                          # sem a opcao, so relata
    (["--falhar-violacoes"], [], 0),
    (["--falhar-violacoes"], [VIOLACAO], 1),
])
def test_politica_de_falha_por_violacao_do_dominio(
    pastas, monkeypatch, capsys, argumentos, violacoes, esperado
):
    base, _ = pastas
    monkeypatch.setattr(
        d, "diagnosticar", lambda: _relatorio_falso(violacoes=violacoes)
    )

    codigo = d.principal(argumentos + ["--relatorios", str(base / "rel")])

    assert codigo == esperado
    assert f"DIAGNOSTICO_EXIT_CODE: {esperado}" in capsys.readouterr().out

    gravado = json.loads(
        (base / "rel" / "diagnostico.json").read_text(encoding="utf-8")
    )
    assert gravado["violacoes_dominio"] == violacoes  # o relatorio sai mesmo com falha


def test_ciclos_conhecidos_da_interface_nao_bloqueiam(pastas, monkeypatch):
    base, _ = pastas
    ciclos = [["casa_v2.interface.a", "casa_v2.interface.b"]]
    monkeypatch.setattr(
        d, "diagnosticar", lambda: _relatorio_falso(ciclos=ciclos)
    )

    assert d.principal(
        ["--falhar-violacoes", "--relatorios", str(base / "rel")]
    ) == 0


def test_ciclo_real_na_interface_nao_e_violacao_do_dominio():
    grafo = {
        "casa_v2.interface.a": {"casa_v2.interface.b"},
        "casa_v2.interface.b": {"casa_v2.interface.a"},
        "casa_v2.dominio.domain": {"casa_v2.dominio.calculations"},
        "casa_v2.dominio.calculations": set(),
    }

    assert d.componentes_circulares(grafo) != []
    assert d.violacoes_dominio(grafo) == []


def test_diagnostico_nao_executa_pytest(monkeypatch):
    comandos = []

    def so_git(comando, **kw):
        comandos.append(comando)
        assert comando[0] == "git"
        return subprocess.CompletedProcess(comando, 0, stdout="", stderr="")

    monkeypatch.setattr(d.subprocess, "run", so_git)
    monkeypatch.setattr(d, "arquivos_python", lambda: [])

    relatorio = d.diagnosticar()

    assert relatorio["violacoes_dominio"] == []
    assert comandos and all(c[0] == "git" for c in comandos)
    assert not any("pytest" in " ".join(c) for c in comandos)


def test_cli_real_sobre_o_repositorio_sem_violacoes_do_dominio(tmp_path):
    """Politica real: o repositorio atual nao viola a independencia do dominio."""
    destino = tmp_path / "diagnostico"

    resultado = subprocess.run(
        [
            sys.executable, "-B", str(d.ROOT / "scripts" / "diagnostico.py"),
            "--falhar-violacoes", "--relatorios", str(destino),
        ],
        cwd=d.ROOT, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"}, timeout=120,
    )

    assert resultado.returncode == 0, resultado.stdout[-400:] + resultado.stderr[-300:]

    relatorio = json.loads((destino / "diagnostico.json").read_text(encoding="utf-8"))

    assert relatorio["violacoes_dominio"] == []
    assert [p.name for p in destino.iterdir()] == ["diagnostico.json"]
