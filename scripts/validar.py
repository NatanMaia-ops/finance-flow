"""Validacao de engenharia do Casa do Leite V2.

Ponto central da execucao da suite (local e CI). Verifica o nucleo protegido (HEAD,
indice, conteudo normalizado da working tree e hash fisico) antes e depois, roda o
pytest em laboratorio isolado e propaga o codigo de saida.

Local (padrao): alteracoes de desenvolvimento na working tree sao permitidas e
avisadas; os relatorios ficam no laboratorio temporario.

CI (`--ci`): a working tree precisa estar limpa antes e depois, e o HEAD nao pode
mudar. `--relatorios DIR` grava `resultado.json` e `junit.xml` em um diretorio novo
(ou vazio), fora do repositorio e fora de qualquer caminho de dados; os dados
financeiros de teste continuam no laboratorio, nunca no diretorio de relatorios.

Codigos de saida: o do pytest quando ele roda; 1 para falha de verificacao ou de
gravacao do relatorio; 2 para argumento ou diretorio de relatorios invalido (nada roda);
130 para interrupcao.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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

_SHA_GIT = re.compile(r"[0-9a-f]{40}", re.ASCII)


class ErroRelatorios(RuntimeError):
    """Diretorio de relatorios invalido ou nao criavel."""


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


def blob_do_indice(arquivo: str) -> str:
    """Blob do arquivo no indice (estagio 0). Conflito ou ausencia e erro."""
    linhas = git("ls-files", "--stage", "--", arquivo).splitlines()

    if len(linhas) != 1:
        raise RuntimeError(
            f"Indice protegido ausente ou em conflito: {arquivo}"
        )

    cabecalho, _, _ = linhas[0].partition("\t")
    partes = cabecalho.split()

    if len(partes) != 3 or partes[2] != "0":
        raise RuntimeError(
            f"Indice protegido em conflito: {arquivo}"
        )

    return partes[1]


def verificar_baseline() -> dict[str, str]:
    """HEAD, indice e conteudo normalizado da working tree contra o blob fixado.

    O conteudo da working tree e normalizado pelo Git conforme o .gitattributes
    (`hash-object --path`), entao CRLF de checkout no Windows nao e alteracao;
    os arquivos `-text` sao comparados byte a byte.
    """
    hashes = {}

    for arquivo, esperado in PROTEGIDOS.items():
        blob = git("rev-parse", f"HEAD:{arquivo}")

        if blob != esperado:
            raise RuntimeError(
                f"Baseline protegida alterada: {arquivo}"
            )

        if blob_do_indice(arquivo) != esperado:
            raise RuntimeError(
                f"Indice protegido alterado: {arquivo}"
            )

        atual = git(
            "hash-object", f"--path={arquivo}", "--", arquivo
        )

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


def alteracoes_na_arvore() -> list[str]:
    """Linhas de `git status --porcelain` (alterados, staged e nao rastreados nao ignorados)."""
    return [
        linha
        for linha in git("status", "--porcelain").splitlines()
        if linha.strip()
    ]


def verificar_arvore_limpa(quando: str) -> None:
    alteracoes = alteracoes_na_arvore()

    if alteracoes:
        raise RuntimeError(
            f"Working tree alterada {quando}: "
            f"{len(alteracoes)} entrada(s)."
        )


def verificar_final(
    commit_inicial: str,
    hashes: dict[str, str],
    ci: bool,
) -> None:
    """Depois da execucao: mesmo HEAD, protegidos intactos no Git e (CI) arvore limpa."""
    if git("rev-parse", "HEAD") != commit_inicial:
        raise RuntimeError("HEAD alterado durante a validacao.")

    if verificar_baseline() != hashes:
        raise RuntimeError(
            "Protegidos divergem do estado inicial."
        )

    if ci:
        verificar_arvore_limpa("durante a validacao")


def _normalizado(caminho: Path) -> Path:
    return Path(os.path.normcase(os.path.realpath(caminho)))


def _relacionados(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def caminhos_proibidos_para_relatorios(lab: Path) -> list[Path]:
    """Repositorio, laboratorio e pastas de dados (so comparacao de caminhos, nada e acessado)."""
    proibidos = [ROOT, lab, lab / "dados", lab / "localappdata"]

    dados = os.environ.get("CASA_DO_LEITE_DADOS")

    if dados and dados.strip():
        proibidos.append(Path(dados))

    local = os.environ.get("LOCALAPPDATA")

    if local and local.strip():
        proibidos.append(Path(local) / "Casa do Leite")

    return proibidos


def preparar_relatorios(destino, lab: Path) -> Path:
    """Diretorio dos relatorios: o laboratorio (padrao) ou um diretorio novo/vazio informado."""
    if destino is None:
        return lab

    caminho = Path(str(destino))

    if not caminho.is_absolute():
        raise ErroRelatorios("Diretorio de relatorios deve ser absoluto.")

    alvo = Path(os.path.realpath(caminho))  # caixa original preservada
    comparavel = _normalizado(alvo)

    for proibido in caminhos_proibidos_para_relatorios(lab):
        if _relacionados(comparavel, _normalizado(proibido)):
            raise ErroRelatorios(
                "Diretorio de relatorios em caminho nao permitido "
                "(repositorio, laboratorio ou dados)."
            )

    try:
        if alvo.exists():
            if not alvo.is_dir() or any(alvo.iterdir()):
                raise ErroRelatorios(
                    "Diretorio de relatorios deve ser novo ou vazio."
                )
        else:
            alvo.mkdir(parents=True)

    except OSError as exc:
        raise ErroRelatorios(
            f"Diretorio de relatorios nao pode ser criado: "
            f"{type(exc).__name__}."
        ) from None

    return alvo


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


def comando_pytest(
    modo: str, lab: Path, relatorios: Path | None = None
) -> list[str]:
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
        str((relatorios or lab) / "junit.xml"),
    ]


def validar(
    modo: str,
    *,
    ci: bool = False,
    relatorios=None,
    commit_esperado: str | None = None,
) -> int:
    inicio = time.monotonic()

    lab = Path(
        tempfile.mkdtemp(prefix="CDL-validacao-")
    ).resolve()

    print(f"LAB_PATH: {lab}", flush=True)
    print(f"MODO: {modo}", flush=True)

    try:
        pasta_relatorios = preparar_relatorios(relatorios, lab)
    except ErroRelatorios as exc:
        print(f"ERRO_RELATORIOS: {exc}", file=sys.stderr, flush=True)
        print("VALIDACAO_EXIT_CODE: 2", flush=True)
        return 2

    relatorio = {
        "modo": modo,
        "ci": ci,
        "relatorios_externos": relatorios is not None,
        "inicio_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "baseline": "PENDENTE",
        "integridade": "PENDENTE",
        "verificacao_final": "PENDENTE",
        "pytest_exit_code": None,
    }

    codigo = 1
    hashes = None
    commit = None

    try:
        commit = git("rev-parse", "HEAD")
        relatorio["commit"] = commit

        if commit_esperado is not None and commit != commit_esperado:
            raise RuntimeError("HEAD diferente do commit esperado.")

        alteracoes = alteracoes_na_arvore()

        relatorio["working_tree_limpa"] = not alteracoes

        if alteracoes:
            if ci:
                raise RuntimeError(
                    "Working tree alterada antes da validacao: "
                    f"{len(alteracoes)} entrada(s)."
                )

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
                comando_pytest(modo, lab, pasta_relatorios),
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

            try:
                verificar_final(commit, hashes, ci)

                relatorio["verificacao_final"] = "PASS"

                print("FINAL_STATE: PASS", flush=True)

            except Exception as exc:
                codigo = 1
                relatorio["verificacao_final"] = "FAIL"
                relatorio["erro_verificacao_final"] = str(exc)

        relatorio["exit_code"] = codigo
        relatorio["duracao_segundos"] = round(
            time.monotonic() - inicio, 3
        )

        texto = json.dumps(
            relatorio,
            ensure_ascii=False,
            indent=2,
        )

        arquivo = pasta_relatorios / "resultado.json"

        try:
            arquivo.write_text(texto, encoding="utf-8")

        except OSError as exc:
            # Sem relatorio nao ha evidencia: a validacao nao pode passar.
            print(
                f"ERRO_RELATORIO: {type(exc).__name__}",
                file=sys.stderr,
                flush=True,
            )

            if codigo == 0:
                codigo = 1

            relatorio["exit_code"] = codigo
            texto = json.dumps(
                relatorio, ensure_ascii=False, indent=2
            )

        print(texto, flush=True)

        print(f"RELATORIO: {arquivo}")
        print(f"VALIDACAO_EXIT_CODE: {codigo}")

    return codigo


def principal(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "--modo",
        choices=MODOS,
        default="completo",
    )

    parser.add_argument(
        "--ci",
        action="store_true",
        help="exige working tree limpa antes e depois e HEAD estavel",
    )

    parser.add_argument(
        "--relatorios",
        metavar="DIR",
        default=None,
        help="diretorio absoluto, novo ou vazio, para resultado.json e junit.xml",
    )

    parser.add_argument(
        "--commit-esperado",
        metavar="SHA",
        default=None,
        help="falha se o HEAD for diferente (40 hex minusculos)",
    )

    args = parser.parse_args(argv)

    if args.commit_esperado is not None and not _SHA_GIT.fullmatch(
        args.commit_esperado
    ):
        parser.error("--commit-esperado deve ter 40 hex minusculos.")

    return validar(
        args.modo,
        ci=args.ci,
        relatorios=args.relatorios,
        commit_esperado=args.commit_esperado,
    )


if __name__ == "__main__":
    sys.exit(principal())
