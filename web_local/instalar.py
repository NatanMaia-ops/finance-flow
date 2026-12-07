"""Instalação assistida do Casa do Leite Financeiro (versão Web local) no Windows 11, sem scripts PowerShell.

Rode DE DENTRO da pasta do pacote, com o Python oficial 3.14.7 de 64 bits (o próprio interpretador executa este arquivo):

    "C:\\Caminho\\do\\Python314\\python.exe" web_local\\instalar.py

Opções: --destino PASTA  --wheelhouse PASTA (sem internet)  --pasta-atalho PASTA  --sem-atalho  --recriar-ambiente
        --somente-verificar

Não usa ExecutionPolicy, Unblock-File nem altera política de segurança do Windows. Não cria banco, não toca na pasta dos dados
financeiros e recusa um destino dentro dela. A única chamada ao PowerShell é um comando inline (não um arquivo .ps1) para ler a
assinatura do Python e criar o atalho; se ele estiver bloqueado, o programa avisa e imprime o que fazer à mão.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

PACOTE = Path(__file__).resolve().parents[1]
VERSAO_PYTHON = (3, 14, 7)
NOME_ATALHO = "Casa do Leite.lnk"


def falhar(msg: str) -> None:
    print(f"ERRO: {msg}")
    raise SystemExit(1)


def passo(msg: str) -> None:
    print(f"== {msg}")


def conferir_manifesto(pacote: Path) -> tuple[int, list[str]]:
    """Confere cada linha de MANIFESTO.sha256 ("<sha256>  <caminho relativo>"). Devolve (conferem, problemas)."""
    man = pacote / "MANIFESTO.sha256"
    if not man.is_file():
        return 0, ["MANIFESTO.sha256 ausente"]
    ok, problemas = 0, []
    for linha in man.read_text(encoding="utf-8").splitlines():
        if not linha.strip():
            continue
        h, _, rel = linha.partition("  ")
        rel = rel.strip().lstrip("*")
        arq = pacote / rel
        if not arq.is_file():
            problemas.append(f"AUSENTE {rel}")
        elif hashlib.sha256(arq.read_bytes()).hexdigest().lower() != h.strip().lower():
            problemas.append(f"DIFERENTE {rel}")
        else:
            ok += 1
    return ok, problemas


def conferir_licenca(pacote: Path) -> list[str]:
    """O LICENSE é obrigatório: tem de existir, não ser vazio e constar no MANIFESTO.sha256 com o mesmo SHA-256."""
    arq = pacote / "LICENSE"
    if not arq.is_file():
        return ["LICENSE ausente no pacote"]
    bruto = arq.read_bytes()
    if not bruto.strip():
        return ["LICENSE vazio"]
    man = pacote / "MANIFESTO.sha256"
    esperado = None
    if man.is_file():
        for linha in man.read_text(encoding="utf-8").splitlines():
            h, _, rel = linha.partition("  ")
            if rel.strip().lstrip("*") == "LICENSE":
                esperado = h.strip().lower()
    if esperado is None:
        return ["LICENSE não consta no MANIFESTO.sha256"]
    if hashlib.sha256(bruto).hexdigest() != esperado:
        return ["LICENSE diferente do MANIFESTO.sha256"]
    return []


def copiar_licenca(pacote: Path, destino: Path) -> None:
    """Copia o LICENSE para a pasta instalada (sobrescreve numa atualização) e confere o resultado."""
    shutil.copy2(pacote / "LICENSE", destino / "LICENSE")
    if (destino / "LICENSE").read_bytes() != (pacote / "LICENSE").read_bytes():
        falhar("LICENSE copiado difere do pacote.")


def pasta_dados_padrao(ambiente=os.environ) -> Path:
    return Path(ambiente.get("LOCALAPPDATA", "")) / "Casa do Leite"


def destino_valido(destino: Path, dados: Path) -> str | None:
    """None se o destino é aceitável; senão, o motivo. O destino nunca pode ser a pasta dos dados nem ficar dentro dela."""
    d, p = destino.resolve(), dados.resolve()
    if d == p or p in d.parents:
        return f"O destino não pode ficar dentro da pasta dos dados financeiros ({p})."
    return None


def assinatura_do_python(exe: str) -> tuple[str, str]:
    """(situação, assinante) lidos por um comando PowerShell inline. ("INDISPONIVEL", "") se não for possível consultar."""
    cmd = ("$s = Get-AuthenticodeSignature -LiteralPath '" + exe.replace("'", "''") + "'; "
           "Write-Output $s.Status; if ($s.SignerCertificate) { Write-Output $s.SignerCertificate.Subject }")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return "INDISPONIVEL", ""
    linhas = [x.strip() for x in r.stdout.splitlines() if x.strip()]
    if r.returncode != 0 or not linhas:
        return "INDISPONIVEL", ""
    return linhas[0], (linhas[1] if len(linhas) > 1 else "")


def conferir_python() -> str:
    exe = getattr(sys, "_base_executable", sys.executable)
    if sys.version_info[:3] != VERSAO_PYTHON or struct.calcsize("P") != 8:
        falhar(f"É preciso o Python {'.'.join(map(str, VERSAO_PYTHON))} de 64 bits; este é {sys.version.split()[0]} "
               f"({struct.calcsize('P') * 8} bits). Instale o oficial em https://www.python.org/downloads/release/python-3147/ "
               "e rode este arquivo com ele.")
    situacao, assinante = assinatura_do_python(exe)
    if situacao == "INDISPONIVEL":
        print("AVISO: não foi possível consultar a assinatura do Python neste computador (PowerShell indisponível ou bloqueado). "
              "Confira à mão que o instalador veio de python.org.")
    elif situacao != "Valid" or "Python Software Foundation" not in assinante:
        falhar(f"O Python em uso não tem assinatura válida da Python Software Foundation (situação: {situacao}). "
               "Use o instalador oficial do python.org.")
    return exe


def desktop() -> Path:
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)  # CSIDL_DESKTOPDIRECTORY
    return Path(buf.value)


def criar_atalho(pasta: Path, destino: Path) -> bool:
    pasta.mkdir(parents=True, exist_ok=True)
    lnk = pasta / NOME_ATALHO
    alvo = destino / ".venv" / "Scripts" / "pythonw.exe"
    script = destino / "web_local" / "iniciar_web.py"
    q = lambda t: str(t).replace("'", "''")  # noqa: E731
    cmd = ("$sh = New-Object -ComObject WScript.Shell; $a = $sh.CreateShortcut('" + q(lnk) + "'); "
           "$a.TargetPath = '" + q(alvo) + "'; "
           "$a.Arguments = '\"" + q(script) + "\" --aviso-grafico'; "
           "$a.WorkingDirectory = '" + q(destino) + "'; $a.Description = 'Casa do Leite Financeiro (Web local)'; $a.Save()")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and lnk.is_file():
            print(f"Atalho: {lnk}")
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    print("AVISO: não foi possível criar o atalho automaticamente. Crie à mão: botão direito na área de trabalho > Novo > Atalho,")
    print(f'  Local do item: "{alvo}" "{script}" --aviso-grafico')
    print("  Nome: Casa do Leite")
    return False


def principal(argv=None) -> int:
    p = argparse.ArgumentParser(prog="instalar", description="Instalação assistida do Casa do Leite (Web local)")
    p.add_argument("--destino", default=str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "CasaDoLeiteWeb"))
    p.add_argument("--wheelhouse", default=None)
    p.add_argument("--pasta-atalho", default=None)
    p.add_argument("--sem-atalho", action="store_true")
    p.add_argument("--recriar-ambiente", action="store_true")
    p.add_argument("--somente-verificar", action="store_true")
    a = p.parse_args(argv)

    passo("Conferindo a integridade do pacote (MANIFESTO.sha256)")
    ok, problemas = conferir_manifesto(PACOTE)
    for x in problemas:
        print(x)
    print(f"{ok} arquivo(s) conferem, {len(problemas)} problema(s).")
    if problemas:
        falhar("Pacote alterado ou incompleto. Nada foi instalado.")
    problemas = conferir_licenca(PACOTE)
    for x in problemas:
        print(x)
    if problemas:
        falhar("LICENSE obrigatório ausente ou alterado. Nada foi instalado.")

    passo("Conferindo o Python oficial 3.14.7 (64 bits)")
    py = conferir_python()
    print(f"Python: {py}")

    passo("Conferindo o destino")
    destino = Path(a.destino).expanduser().resolve()
    dados = pasta_dados_padrao()
    motivo = destino_valido(destino, dados)
    if motivo:
        falhar(motivo)
    print(f"Aplicação em: {destino}")
    print(f"Dados financeiros (separados, nunca tocados por este instalador): {dados}")
    if a.somente_verificar:
        print("Verificação concluída (nada foi instalado).")
        return 0

    passo("Copiando os arquivos da aplicação")
    destino.mkdir(parents=True, exist_ok=True)
    for nome in ("src", "web_local"):
        shutil.copytree(PACOTE / nome, destino / nome, dirs_exist_ok=True)
    for nome in ("MANIFESTO.sha256", "LEIA-ME_INSTALACAO.md"):
        if (PACOTE / nome).is_file():
            shutil.copy2(PACOTE / nome, destino / nome)
    copiar_licenca(PACOTE, destino)

    passo("Criando o ambiente virtual dedicado")
    venv = destino / ".venv"
    if venv.exists() and a.recriar_ambiente:
        shutil.rmtree(venv)
    vpy = venv / "Scripts" / "python.exe"
    if not vpy.is_file():
        if subprocess.run([py, "-m", "venv", str(venv)]).returncode:
            falhar("Falha ao criar o ambiente virtual.")

    passo("Instalando as dependências (versões e SHA-256 fixados)")
    cmd = [str(vpy), "-m", "pip", "install", "--disable-pip-version-check", "--require-hashes", "--only-binary=:all:",
           "-r", str(destino / "web_local" / "requirements-web.txt")]
    if a.wheelhouse:
        cmd += ["--no-index", "--find-links", a.wheelhouse]
    if subprocess.run(cmd).returncode:
        falhar("Falha ao instalar as dependências. Nada foi alterado fora da pasta da aplicação.")
    if subprocess.run([str(vpy), "-m", "pip", "check", "--disable-pip-version-check"]).returncode:
        falhar("Dependências inconsistentes (pip check).")

    passo("Autoverificação (offline)")
    if subprocess.run([str(vpy), "-B", str(destino / "web_local" / "iniciar_web.py"), "--verificar"]).returncode:
        falhar("Autoverificação falhou.")

    if not a.sem_atalho:
        passo("Criando o atalho")
        criar_atalho(Path(a.pasta_atalho) if a.pasta_atalho else desktop(), destino)
    print()
    print("Instalação concluída. O banco de dados NÃO foi criado: na primeira abertura o sistema pergunta se deve criar um banco novo.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
