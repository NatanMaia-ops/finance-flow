"""Testes isolados da ferramenta de validacao de engenharia."""

import hashlib
import json
import os
import subprocess
import sys

from pathlib import Path

import pytest

from scripts import validar as v


@pytest.fixture
def nucleo(tmp_path, monkeypatch):
    arquivo = "protegido.py"
    caminho = tmp_path / arquivo
    caminho.write_bytes(b"conteudo original\n")

    blob = "a" * 40

    monkeypatch.setattr(v, "ROOT", tmp_path)
    monkeypatch.setattr(v, "PROTEGIDOS", {arquivo: blob})

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: blob,
    )

    return arquivo, caminho, blob


def test_sha256(tmp_path):
    arquivo = tmp_path / "teste.txt"
    arquivo.write_bytes(b"abc")

    assert v.sha256(arquivo) == hashlib.sha256(b"abc").hexdigest()


def test_baseline_valida(nucleo):
    arquivo, caminho, _ = nucleo

    assert v.verificar_baseline() == {
        arquivo: v.sha256(caminho)
    }


def test_blob_versionado_incorreto(nucleo, monkeypatch):
    monkeypatch.setattr(
        v,
        "git",
        lambda *args: "b" * 40,
    )

    with pytest.raises(RuntimeError, match="Baseline protegida"):
        v.verificar_baseline()


def test_conteudo_local_incorreto(nucleo, monkeypatch):
    _, _, blob = nucleo

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: (
            blob if args[0] == "rev-parse" else "b" * 40
        ),
    )

    with pytest.raises(RuntimeError, match="Conteudo protegido"):
        v.verificar_baseline()


def test_integridade_preservada(nucleo):
    hashes = v.verificar_baseline()

    v.verificar_integridade(hashes)


def test_integridade_detecta_alteracao(nucleo):
    _, caminho, _ = nucleo

    hashes = v.verificar_baseline()
    caminho.write_bytes(b"conteudo alterado\n")

    with pytest.raises(RuntimeError, match="Arquivo alterado"):
        v.verificar_integridade(hashes)


def test_ambiente_isolado(tmp_path, monkeypatch):
    monkeypatch.setenv("CASA_DO_LEITE_DADOS", "dados-reais")
    monkeypatch.setenv("LOCALAPPDATA", "pasta-original")
    monkeypatch.setenv("CDL_ENGINE_ROOT", "motor-legado")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
    monkeypatch.setenv("PYTEST_PLUGINS", "plugin_externo")

    env = v.ambiente_isolado(tmp_path)

    assert env["CASA_DO_LEITE_DADOS"] == str(tmp_path / "dados")
    assert env["LOCALAPPDATA"] == str(tmp_path / "localappdata")

    assert (tmp_path / "dados").is_dir()
    assert (tmp_path / "localappdata").is_dir()

    assert "CDL_ENGINE_ROOT" not in env
    assert "PYTEST_ADDOPTS" not in env
    assert "PYTEST_PLUGINS" not in env

    assert os.environ["CASA_DO_LEITE_DADOS"] == "dados-reais"
    assert os.environ["LOCALAPPDATA"] == "pasta-original"


@pytest.mark.parametrize(
    "modo",
    ["completo", "rapido", "coleta"],
)
def test_comando_pytest(modo, tmp_path):
    comando = v.comando_pytest(modo, tmp_path)

    assert comando[:4] == [
        sys.executable, "-B", "-m", "pytest"
    ]

    assert str(tmp_path / "pytest") in comando

    if modo == "coleta":
        assert "--collect-only" in comando
        assert "--junitxml" not in comando
    else:
        assert "--collect-only" not in comando
        assert "--junitxml" in comando
        assert str(tmp_path / "junit.xml") in comando

    if modo == "rapido":
        assert comando[comando.index("-m", 4) + 1] == "not lento"
    else:
        assert "not lento" not in comando


@pytest.fixture
def execucao(tmp_path, monkeypatch):
    lab = tmp_path / "lab"
    lab.mkdir()

    monkeypatch.setattr(
        v.tempfile,
        "mkdtemp",
        lambda **kwargs: str(lab),
    )

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: "commit-sintetico",
    )

    monkeypatch.setattr(
        v,
        "verificar_baseline",
        lambda: {"protegido.py": "hash-sintetico"},
    )

    monkeypatch.setattr(
        v,
        "verificar_integridade",
        lambda hashes: None,
    )

    return lab


def ler_relatorio(lab):
    return json.loads(
        (lab / "resultado.json").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("codigo", [0, 1, 2, 3, 4, 5])
def test_propagacao_do_pytest(execucao, monkeypatch, codigo):
    def executar(comando, **kwargs):
        assert kwargs["check"] is False

        return subprocess.CompletedProcess(
            comando,
            codigo,
        )

    monkeypatch.setattr(v.subprocess, "run", executar)

    assert v.validar("completo") == codigo

    relatorio = ler_relatorio(execucao)

    assert relatorio["baseline"] == "PASS"
    assert relatorio["integridade"] == "PASS"
    assert relatorio["pytest_exit_code"] == codigo
    assert relatorio["exit_code"] == codigo


def test_modo_integridade_nao_executa_pytest(
    execucao, monkeypatch
):
    def proibido(*args, **kwargs):
        pytest.fail("Pytest nao deveria ser executado")

    monkeypatch.setattr(v.subprocess, "run", proibido)

    assert v.validar("integridade") == 0

    relatorio = ler_relatorio(execucao)

    assert relatorio["pytest_exit_code"] is None


def test_baseline_invalida_impede_execucao(
    execucao, monkeypatch
):
    def falhar():
        raise RuntimeError("Baseline invalida")

    def proibido(*args, **kwargs):
        pytest.fail("Pytest nao deveria ser executado")

    monkeypatch.setattr(v, "verificar_baseline", falhar)
    monkeypatch.setattr(v.subprocess, "run", proibido)

    assert v.validar("completo") == 1

    relatorio = ler_relatorio(execucao)

    assert relatorio["exit_code"] == 1
    assert relatorio["baseline"] != "PASS"
    assert relatorio["pytest_exit_code"] is None


def test_falha_de_integridade_reprova_validacao(
    execucao, monkeypatch
):
    monkeypatch.setattr(
        v.subprocess,
        "run",
        lambda comando, **kwargs:
            subprocess.CompletedProcess(comando, 0),
    )

    def falhar(hashes):
        raise RuntimeError("Integridade comprometida")

    monkeypatch.setattr(v, "verificar_integridade", falhar)

    assert v.validar("completo") == 1

    relatorio = ler_relatorio(execucao)

    assert relatorio["pytest_exit_code"] == 0
    assert relatorio["integridade"] == "FAIL"
    assert relatorio["exit_code"] == 1


def test_interrupcao_registra_relatorio(execucao, monkeypatch):
    def interromper(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        v.subprocess,
        "run",
        interromper,
    )

    assert v.validar("completo") == 130

    relatorio = ler_relatorio(execucao)

    assert relatorio["exit_code"] == 130
    assert relatorio["integridade"] == "PASS"
