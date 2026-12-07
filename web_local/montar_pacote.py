"""Monta a PASTA do pacote de instalação assistida a partir do repositório (não gera instalador nem executável).

    python web_local\\montar_pacote.py --saida D:\\Entrega\\CasaDoLeiteWeb

A saída deve ser pasta nova (ou vazia) FORA do repositório. O pacote leva só src\\casa_v2, web_local (sem as ferramentas de
manutenção e sem scripts PowerShell descontinuados), licenças, o LICENSE da raiz (fonte única) e o manifesto. Falha se encontrar banco, testemunha, backup,
dado sintético ou caminho da máquina de desenvolvimento.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FORA_DO_PACOTE = {"mutacao_guarda.py", "montar_pacote.py", "New-Pacote.ps1", "instalar.ps1", "iniciar.ps1"}
EXT_DADOS = re.compile(r"\.(sqlite|sqlite3|db|sqlite-wal|sqlite-shm|wal|shm|bak|zip|7z|xlsx|xlsm|csv)$", re.I)
MARCAS_MAQUINA = ("C:\\Projetos", "C:\\Users\\", "natan", "dados_sinteticos")


def varrer(pasta: Path) -> list[str]:
    """Problemas de conteúdo: arquivos de dados/backup e referências à máquina de desenvolvimento (fora de licencas/)."""
    ruins = []
    for f in sorted(pasta.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(pasta).as_posix()
        if EXT_DADOS.search(f.name) or (re.search(r"testemunha|backup", f.name, re.I) and f.suffix != ".py"):
            ruins.append(f"dado/backup: {rel}")
            continue
        if f.suffix in (".py", ".ps1", ".md", ".txt") and not rel.startswith("web_local/licencas/"):
            texto = f.read_text(encoding="utf-8", errors="replace")
            if any(m.lower() in texto.lower() for m in MARCAS_MAQUINA):
                ruins.append(f"referência à máquina de desenvolvimento: {rel}")
    return ruins


def montar(saida: Path) -> tuple[int, str]:
    saida = saida.resolve()
    if saida == REPO or REPO in saida.parents:
        raise SystemExit("A saída deve ficar fora do repositório.")
    if saida.exists() and any(saida.iterdir()):
        raise SystemExit("A pasta de saída deve estar vazia ou não existir.")
    if not (REPO / "LICENSE").is_file():
        raise SystemExit("LICENSE ausente na raiz do repositório: o pacote não pode ser montado sem ele.")
    ign = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(REPO / "src" / "casa_v2", saida / "src" / "casa_v2", ignore=ign)
    shutil.copytree(REPO / "web_local", saida / "web_local",
                    ignore=lambda d, n: set(ign(d, n)) | {x for x in n if x in FORA_DO_PACOTE})
    shutil.copy2(REPO / "web_local" / "LEIA-ME_INSTALACAO.md", saida / "LEIA-ME_INSTALACAO.md")
    shutil.copy2(REPO / "LICENSE", saida / "LICENSE")
    ruins = varrer(saida)
    if ruins:
        raise SystemExit("Pacote reprovado:\n" + "\n".join(ruins))
    linhas = []
    for f in sorted(saida.rglob("*")):
        if f.is_file() and f.name != "MANIFESTO.sha256":
            linhas.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(saida).as_posix()}")
    man = saida / "MANIFESTO.sha256"
    man.write_text("\n".join(linhas) + "\n", encoding="utf-8", newline="\n")
    return len(linhas), hashlib.sha256(man.read_bytes()).hexdigest()


def principal(argv=None) -> int:
    p = argparse.ArgumentParser(prog="montar_pacote")
    p.add_argument("--saida", required=True)
    a = p.parse_args(argv)
    n, h = montar(Path(a.saida))
    print(f"Pacote montado em {Path(a.saida).resolve()} ({n} arquivos).")
    print(f"SHA-256 do manifesto: {h}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
