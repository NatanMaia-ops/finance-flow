"""Diagnostico estatico da arquitetura do Casa do Leite V2.

Somente analise estatica (nao executa pytest). O relatorio JSON vai para um
laboratorio temporario ou, com `--relatorios DIR`, para um diretorio absoluto novo
ou vazio, fora do repositorio e de qualquer pasta de dados.

Politica de falha (`--falhar-violacoes`): so as violacoes de independencia do dominio
reprovam. Os ciclos conhecidos da interface sao relatados e nao bloqueiam.

Codigos de saida: 0 ok; 1 violacao do dominio (com a opcao) ou erro; 2 diretorio de
relatorios invalido (nada e analisado).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
import tempfile
import tokenize

from collections import Counter
from pathlib import Path
from importlib.util import resolve_name


ROOT = Path(__file__).resolve().parents[1]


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


def _normalizado(caminho: Path) -> Path:
    return Path(os.path.normcase(os.path.realpath(caminho)))


def _relacionados(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def preparar_relatorios(destino) -> Path:
    """Diretorio novo ou vazio, absoluto, fora do repositorio e dos caminhos de dados.

    So compara caminhos: nada de dados e acessado.
    """
    caminho = Path(str(destino))

    if not caminho.is_absolute():
        raise ErroRelatorios("Diretorio de relatorios deve ser absoluto.")

    alvo = Path(os.path.realpath(caminho))  # caixa original preservada
    comparavel = _normalizado(alvo)

    proibidos = [ROOT]

    dados = os.environ.get("CASA_DO_LEITE_DADOS")

    if dados and dados.strip():
        proibidos.append(Path(dados))

    local = os.environ.get("LOCALAPPDATA")

    if local and local.strip():
        proibidos.append(Path(local) / "Casa do Leite")

    for proibido in proibidos:
        if _relacionados(comparavel, _normalizado(proibido)):
            raise ErroRelatorios(
                "Diretorio de relatorios em caminho nao permitido "
                "(repositorio ou dados)."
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


def principal(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "--relatorios",
        metavar="DIR",
        default=None,
        help="diretorio absoluto, novo ou vazio, para diagnostico.json",
    )

    parser.add_argument(
        "--falhar-violacoes",
        action="store_true",
        help="Retorna erro se o dominio violar a arquitetura.",
    )

    args = parser.parse_args(argv)

    try:
        if args.relatorios is not None:
            lab = preparar_relatorios(args.relatorios)
        else:
            lab = None

    except ErroRelatorios as exc:
        print(f"ERRO_RELATORIOS: {exc}", file=sys.stderr)
        print("DIAGNOSTICO_EXIT_CODE: 2")

        return 2

    try:
        relatorio = diagnosticar()

        if lab is None:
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
