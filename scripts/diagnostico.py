"""Diagnostico estatico da arquitetura do Casa do Leite V2."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
import tempfile
import tokenize

from collections import Counter
from pathlib import Path
from importlib.util import resolve_name


ROOT = Path(__file__).resolve().parents[1]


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


def arquivos_python() -> list[str]:
    saida = git("ls-files", "-z", "--", "*.py")

    return sorted(
        arquivo
        for arquivo in saida.split("\0")
        if arquivo
    )


def camada(modulo: str) -> str:
    partes = modulo.split(".")

    camadas = {
        "dominio",
        "aplicacao",
        "interface",
        "persistencia",
    }

    if len(partes) >= 2 and partes[1] in camadas:
        return partes[1]

    return "raiz"


def nome_modulo(arquivo: str) -> str:
    partes = list(
        Path(arquivo).with_suffix("").parts
    )

    if partes[0] == "src":
        partes.pop(0)

    if partes[-1] == "__init__":
        partes.pop()

    return ".".join(partes)


def analisar_arquivo(arquivo: Path) -> dict:
    with tokenize.open(arquivo) as stream:
        conteudo = stream.read()

    arvore = ast.parse(
        conteudo,
        filename=str(arquivo),
    )

    nos = list(ast.walk(arvore))

    return {
        "linhas": len(conteudo.splitlines()),
        "classes": sum(
            isinstance(no, ast.ClassDef)
            for no in nos
        ),
        "funcoes": sum(
            isinstance(
                no,
                (ast.FunctionDef, ast.AsyncFunctionDef),
            )
            for no in nos
        ),
        "arvore": arvore,
    }


def resolver_imports(
    arvore: ast.AST,
    modulo: str,
    pacote: bool,
    conhecidos: set[str],
) -> set[str]:

    dependencias = set()

    contexto = (
        modulo if pacote
        else modulo.rpartition(".")[0]
    )

    for no in ast.walk(arvore):
        candidatos = []

        if isinstance(no, ast.Import):
            candidatos.extend(
                alias.name for alias in no.names
            )

        elif isinstance(no, ast.ImportFrom):
            base = no.module or ""

            if no.level:
                base = resolve_name(
                    "." * no.level + base,
                    contexto,
                )

            for alias in no.names:
                candidato = f"{base}.{alias.name}"

                if candidato in conhecidos:
                    candidatos.append(candidato)
                else:
                    candidatos.append(base)

        for candidato in candidatos:
            while candidato:
                if candidato in conhecidos:
                    if candidato != modulo:
                        dependencias.add(candidato)

                    break

                candidato = candidato.rpartition(".")[0]

    return dependencias


def componentes_circulares(
    grafo: dict[str, set[str]],
) -> list[list[str]]:
    """Encontra componentes fortemente conexos."""

    visitados = set()
    ordem = []

    def visitar(modulo):
        if modulo in visitados:
            return

        visitados.add(modulo)

        for destino in sorted(grafo[modulo]):
            visitar(destino)

        ordem.append(modulo)

    for modulo in sorted(grafo):
        visitar(modulo)

    inverso = {
        modulo: set()
        for modulo in grafo
    }

    for origem, destinos in grafo.items():
        for destino in destinos:
            inverso[destino].add(origem)

    visitados.clear()
    componentes = []

    def agrupar(modulo, grupo):
        if modulo in visitados:
            return

        visitados.add(modulo)
        grupo.append(modulo)

        for destino in sorted(inverso[modulo]):
            agrupar(destino, grupo)

    for modulo in reversed(ordem):
        if modulo in visitados:
            continue

        grupo = []
        agrupar(modulo, grupo)

        if len(grupo) > 1:
            componentes.append(sorted(grupo))

    return sorted(componentes)


def violacoes_dominio(
    grafo: dict[str, set[str]],
) -> list[dict]:
    violacoes = []

    for origem, destinos in sorted(grafo.items()):
        if camada(origem) != "dominio":
            continue

        for destino in sorted(destinos):
            if camada(destino) != "dominio":
                violacoes.append({
                    "origem": origem,
                    "destino": destino,
                    "regra": "dominio_independente",
                })

    return violacoes


def diagnosticar() -> dict:
    arquivos = arquivos_python()

    inventario = []
    analisados = {}

    grupos = Counter()
    linhas_grupos = Counter()

    for arquivo in arquivos:
        info = analisar_arquivo(ROOT / arquivo)

        arvore = info.pop("arvore")

        inventario.append({
            "arquivo": arquivo,
            **info,
        })

        grupo = arquivo.split("/")[0]

        grupos[grupo] += 1
        linhas_grupos[grupo] += info["linhas"]

        if arquivo.startswith("src/casa_v2/"):
            modulo = nome_modulo(arquivo)

            analisados[modulo] = (
                arvore,
                arquivo.endswith("/__init__.py"),
            )

    conhecidos = set(analisados)

    grafo = {
        modulo: resolver_imports(
            arvore,
            modulo,
            pacote,
            conhecidos,
        )
        for modulo, (arvore, pacote)
        in analisados.items()
    }

    dependencias_camadas = Counter(
        f"{camada(origem)} -> {camada(destino)}"
        for origem, destinos in grafo.items()
        for destino in destinos
        if camada(origem) != camada(destino)
    )

    return {
        "commit": git("rev-parse", "HEAD"),
        "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "working_tree_limpa": not bool(
            git("status", "--porcelain")
        ),
        "totais": {
            "arquivos_python": len(inventario),
            "linhas": sum(
                item["linhas"] for item in inventario
            ),
            "classes": sum(
                item["classes"] for item in inventario
            ),
            "funcoes": sum(
                item["funcoes"] for item in inventario
            ),
            "modulos_produto": len(grafo),
            "dependencias_internas": sum(
                len(destinos)
                for destinos in grafo.values()
            ),
        },
        "arquivos_por_grupo": dict(sorted(grupos.items())),
        "linhas_por_grupo": dict(
            sorted(linhas_grupos.items())
        ),
        "dependencias_entre_camadas": dict(
            sorted(dependencias_camadas.items())
        ),
        "componentes_circulares": componentes_circulares(
            grafo
        ),
        "violacoes_dominio": violacoes_dominio(grafo),
        "grafo": {
            origem: sorted(destinos)
            for origem, destinos in sorted(grafo.items())
        },
        "inventario": inventario,
    }


def principal() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--falhar-violacoes",
        action="store_true",
        help="Retorna erro se o dominio violar a arquitetura.",
    )

    args = parser.parse_args()

    try:
        relatorio = diagnosticar()

        lab = Path(
            tempfile.mkdtemp(prefix="CDL-diagnostico-")
        )

        destino = lab / "diagnostico.json"

        destino.write_text(
            json.dumps(
                relatorio,
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        resumo = {
            chave: valor
            for chave, valor in relatorio.items()
            if chave not in {"inventario", "grafo"}
        }

        print(
            json.dumps(
                resumo,
                indent=2,
                ensure_ascii=False,
            )
        )

        print(f"RELATORIO: {destino}")

        codigo = int(
            args.falhar_violacoes
            and bool(relatorio["violacoes_dominio"])
        )

        print(f"DIAGNOSTICO_EXIT_CODE: {codigo}")

        return codigo

    except Exception as exc:
        print(
            f"ERRO_DIAGNOSTICO: {exc}",
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":
    sys.exit(principal())
