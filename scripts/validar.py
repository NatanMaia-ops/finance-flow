"""Validacao de engenharia do Casa do Leite V2."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

PROTEGIDOS = {
    "src/casa_v2/dominio/domain.py":
        "6f2d165cd8e40cca265c6394cffc736ca4c9622d",
    "src/casa_v2/dominio/calculations.py":
        "97af55bedbffe6441755167869bb4fd860ca241a",
    "src/casa_v2/persistencia/esquema.py":
        "2970e32726ed859fe6a2b713d8360d67199fe20a",
}

MODOS = (
    "completo",
    "rapido",
    "integridade",
    "coleta",
)


def git(*args: str) -> str:
    resultado = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return resultado.stdout.strip()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verificar_baseline() -> dict[str, str]:
    hashes = {}

    for arquivo, esperado in PROTEGIDOS.items():
        blob = git("rev-parse", f"HEAD:{arquivo}")

        if blob != esperado:
            raise RuntimeError(
                f"Baseline protegida alterada: {arquivo}"
            )

        atual = git("hash-object", "--", arquivo)

        if atual != esperado:
            raise RuntimeError(
                f"Conteudo protegido alterado: {arquivo}"
            )

        hashes[arquivo] = sha256(ROOT / arquivo)

    return hashes


def verificar_integridade(hashes: dict[str, str]) -> None:
    for arquivo, esperado in hashes.items():
        if sha256(ROOT / arquivo) != esperado:
            raise RuntimeError(
                f"Arquivo alterado durante validacao: {arquivo}"
            )


def ambiente_isolado(lab: Path) -> dict[str, str]:
    env = os.environ.copy()

    local = lab / "localappdata"
    dados = lab / "dados"

    local.mkdir()
    dados.mkdir()

    env["LOCALAPPDATA"] = str(local)
    env["CASA_DO_LEITE_DADOS"] = str(dados)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"

    env.pop("CDL_ENGINE_ROOT", None)
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("PYTEST_PLUGINS", None)

    return env


def comando_pytest(modo: str, lab: Path) -> list[str]:
    comando = [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "tests",
        "-q",
        "-ra",
        "--basetemp",
        str(lab / "pytest"),
    ]

    if modo == "coleta":
        return comando + ["--collect-only"]

    if modo == "rapido":
        comando += ["-m", "not lento"]

    return comando + [
        "--durations=30",
        "--junitxml",
        str(lab / "junit.xml"),
    ]


def validar(modo: str) -> int:
    inicio = time.monotonic()

    lab = Path(
        tempfile.mkdtemp(prefix="CDL-validacao-")
    ).resolve()

    relatorio = {
        "modo": modo,
        "inicio_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "baseline": "PENDENTE",
        "integridade": "PENDENTE",
        "pytest_exit_code": None,
    }

    codigo = 1
    hashes = None

    print(f"LAB_PATH: {lab}", flush=True)
    print(f"MODO: {modo}", flush=True)

    try:
        relatorio["commit"] = git("rev-parse", "HEAD")

        estado_git = git("status", "--porcelain")

        relatorio["working_tree_limpa"] = not bool(estado_git)

        if estado_git:
            print(
                "AVISO: validacao inclui alteracoes locais.",
                flush=True,
            )

        hashes = verificar_baseline()

        relatorio["baseline"] = "PASS"

        print("PROTECTED_BASELINE: PASS", flush=True)

        if modo == "integridade":
            codigo = 0
        else:
            env = ambiente_isolado(lab)

            resultado = subprocess.run(
                comando_pytest(modo, lab),
                cwd=ROOT,
                env=env,
                check=False,
            )

            codigo = resultado.returncode
            relatorio["pytest_exit_code"] = codigo

    except KeyboardInterrupt:
        codigo = 130
        relatorio["erro"] = "Validacao interrompida."

    except Exception as exc:
        codigo = 1
        relatorio["erro"] = str(exc)

    finally:
        if hashes is not None:
            try:
                verificar_integridade(hashes)

                relatorio["integridade"] = "PASS"

                print(
                    "PROTECTED_FILES_INTEGRITY: PASS",
                    flush=True,
                )

            except Exception as exc:
                codigo = 1
                relatorio["integridade"] = "FAIL"
                relatorio["erro_integridade"] = str(exc)

        relatorio["exit_code"] = codigo
        relatorio["duracao_segundos"] = round(
            time.monotonic() - inicio, 3
        )

        arquivo = lab / "resultado.json"

        arquivo.write_text(
            json.dumps(
                relatorio,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        print(
            json.dumps(
                relatorio,
                ensure_ascii=False,
                indent=2,
            ),
            flush=True,
        )

        print(f"RELATORIO: {arquivo}")
        print(f"VALIDACAO_EXIT_CODE: {codigo}")

    return codigo


def principal() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--modo",
        choices=MODOS,
        default="completo",
    )

    args = parser.parse_args()

    return validar(args.modo)


if __name__ == "__main__":
    sys.exit(principal())
