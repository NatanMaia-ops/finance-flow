"""Oráculo do pacote 1.0.2 em subprocesso (FIN-06A, doc 11). Só leitura do pacote: ``-I -B``, bytecode redirecionado
para a pasta temporária (``-X pycache_prefix``), pasta de trabalho e destino em pasta temporária. O pacote fica em
``entrega/`` (ignorada pelo Git).

Antes de usar o pacote, ``situacao`` confere o SHA-256 do manifesto E cada um dos 107 arquivos listados nele, e recusa
qualquer arquivo a mais dentro de ``src`` (um módulo ou ``.pyc`` plantado seria importado). Três estados:

* ``integro``: manifesto e todos os arquivos conferem; o oráculo pode rodar;
* ``indisponivel``: a pasta do pacote não existe (CI limpo); quem chama pula com motivo;
* ``adulterado``: o pacote existe, mas o manifesto, algum arquivo listado ou o conjunto de arquivos de ``src`` diverge
  (alterado ou incompleto); quem chama falha, nunca pula.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

RAIZ = Path(__file__).resolve().parents[2]
PACOTE = RAIZ / "entrega" / "M5-2" / "Casa-do-Leite-1.0.2"
SHA_MANIFESTO = "77046781bc21855c903d5c04a808f3b71c8ac93c0426912c291cc2fe79abb909"
ARQUIVOS_NO_MANIFESTO = 107
INTEGRO, INDISPONIVEL, ADULTERADO = "integro", "indisponivel", "adulterado"
_LINHA = re.compile(r"([0-9a-f]{64})  ([^\r\n]+)", re.ASCII)

_CODIGO = r'''
import hashlib, json, sys
from datetime import date
from pathlib import Path
src, raiz, destino = sys.argv[1], sys.argv[2], Path(sys.argv[3])
sys.path.insert(0, src)
sys.path.append(raiz)
import casa_v2
assert Path(casa_v2.__file__).resolve().is_relative_to(Path(src).resolve()), "pacote errado"
from casa_v2.persistencia.repositorio import RepositorioSqlite
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.esquema import MIGRACOES
from casa_v2.aplicacao.servicos import hash_pedido
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from tests.apoio import gerador as g
n = iter(range(10**6))
relogio = lambda: "2026-10-13T12:00:%02d+00:00" % (next(n) % 60)
repo = RepositorioSqlite.criar(destino / "oraculo.sqlite", data_corte=date(2026, 1, 1),
                               installation_id=g.uid("oraculo-102"), relogio=relogio)
repo.executar(operation_id=g.uid("op0"), tipo="carga_sintetica", request_hash=hash_pedido("carga", {"n": 0}),
              transformar=lambda antigo: (g.com_obrigacoes(12), {"carga": True}))
ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=g.uid("op1"), nome="Ana")
ServicoMovimentacoes(repo, hoje=lambda: date(2026, 10, 13)).registrar_entrada(
    operation_id=g.uid("op2"), conta_id=g.uid("conta0"), meio_id=g.uid("pix"), data=date(2026, 3, 2),
    valor_centavos=4_321, descricao="Entrada do oraculo")
manifesto = bk.criar_backup(repo, destino / "backups", relogio=lambda: "2026-10-13T13:00:00+00:00")
verificado = bk.verificar_backup(manifesto)
print(json.dumps({"manifesto": str(manifesto), "digest": digest_ledger(repo.carregar().ledger),
                  "digest_verificado": verificado.digest_ledger,
                  "ddl": hashlib.sha256("\n".join(MIGRACOES[1]).encode()).hexdigest(),
                  "banco": str(destino / "oraculo.sqlite")}))
repo.fechar()
'''


@dataclass(frozen=True)
class Situacao:
    estado: str
    motivo: str


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def situacao(pacote: Path = PACOTE) -> Situacao:
    """Confere o pacote inteiro sem alterar nada. Nunca devolve ``integro`` sem ter conferido todos os arquivos."""
    pacote = Path(pacote)
    if not pacote.is_dir():
        return Situacao(INDISPONIVEL, "pacote 1.0.2 ausente (entrega/ nao versionada)")
    manifesto = pacote / "MANIFESTO.sha256"
    try:
        bruto = manifesto.read_bytes()
    except OSError:
        return Situacao(ADULTERADO, "pacote 1.0.2 incompleto: MANIFESTO.sha256 ausente ou ilegivel")
    if hashlib.sha256(bruto).hexdigest() != SHA_MANIFESTO:
        return Situacao(ADULTERADO, "manifesto do pacote 1.0.2 com SHA-256 diferente do registrado")
    esperados: dict[str, str] = {}
    for linha in bruto.decode("ascii").splitlines():
        m = _LINHA.fullmatch(linha)
        rel = PurePosixPath(m.group(2)) if m else None
        if rel is None or rel.is_absolute() or ".." in rel.parts or "\\" in m.group(2) or str(rel) in esperados:
            return Situacao(ADULTERADO, "manifesto do pacote 1.0.2 com linha fora do formato")
        esperados[str(rel)] = m.group(1)
    if len(esperados) != ARQUIVOS_NO_MANIFESTO:
        return Situacao(ADULTERADO, "manifesto do pacote 1.0.2 com numero de arquivos inesperado")
    for rel, sha in esperados.items():
        arquivo = pacote / rel
        try:
            if not arquivo.is_file():
                return Situacao(ADULTERADO, "pacote 1.0.2 incompleto: arquivo listado ausente")
            if _sha256(arquivo) != sha:
                return Situacao(ADULTERADO, "pacote 1.0.2 alterado: arquivo com SHA-256 diferente do manifesto")
        except OSError:
            return Situacao(ADULTERADO, "pacote 1.0.2 com arquivo ilegivel")
    extras = [p for p in (pacote / "src").rglob("*")
              if p.is_file() and p.relative_to(pacote).as_posix() not in esperados]
    if extras:
        return Situacao(ADULTERADO, "pacote 1.0.2 alterado: arquivo nao listado dentro de src")
    return Situacao(INTEGRO, "manifesto e 107 arquivos conferidos")


def gerar_banco_e_backup(destino: Path, pacote: Path = PACOTE) -> dict:
    """O código do pacote 1.0.2 cria um banco sintético e um backup F1 em ``destino``. Recusa pacote não íntegro."""
    s = situacao(pacote)
    if s.estado != INTEGRO:
        raise RuntimeError(f"oraculo 1.0.2 {s.estado}: {s.motivo}")
    exe = getattr(sys, "_base_executable", None) or sys.executable
    cache = Path(destino) / "pycache_oraculo"
    p = subprocess.run([exe, "-I", "-B", "-X", f"pycache_prefix={cache}", "-c", _CODIGO, str(Path(pacote) / "src"),
                        str(RAIZ), str(destino)], capture_output=True, text=True, timeout=300, cwd=str(destino))
    if p.returncode != 0:
        raise RuntimeError("oraculo 1.0.2 falhou: " + p.stderr[-2000:])
    return json.loads(p.stdout.strip().splitlines()[-1])
