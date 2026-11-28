"""Backup consistente, verificação e restauração do banco da V2.

Backup: ``VACUUM INTO`` (cópia transacionalmente consistente, mesmo com o banco em uso), convertida para um único
arquivo (journal_mode=DELETE), verificada por completo e só então publicada junto com um manifesto. O manifesto é a
última coisa gravada: backup sem manifesto não vale.

Restauração: nunca apaga. O banco substituído é movido para ``anteriores/``. Restaurar algo diferente do estado
conhecido exige ``autorizado=True`` e fica registrado na auditoria (com o estado descartado), o que permite à
testemunha reconhecer a troca como legítima.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from ..dominio import domain
from . import testemunha
from .canonico import digest_ledger
from .repositorio import (
    RepositorioError, RepositorioSqlite, _acrescentar_auditoria, _conectar, _conferir_cabecalho, agora_utc,
    ler_estado, verificar_cadeia,
)


class BackupInvalido(RepositorioError):
    pass


class RestauracaoNaoAutorizada(RepositorioError):
    pass


@dataclass(frozen=True)
class Manifesto:
    arquivo: str
    sha256: str
    tamanho: int
    installation_id: str
    geracao: int
    revisao: int
    cabeca: str
    digest_ledger: str
    criado_em: str


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _fsync(path: Path) -> None:
    with open(path, "rb+") as f:
        os.fsync(f.fileno())


def _inspecionar(path: Path):
    """Verificação completa de um arquivo de banco. Levanta BackupInvalido; devolve (estado, digest)."""
    try:
        con = _conectar(path, somente_leitura=True)
    except sqlite3.Error as exc:
        raise BackupInvalido("nao abre como SQLite") from exc
    try:
        try:
            _conferir_cabecalho(con)
            integ = [r[0] for r in con.execute("PRAGMA integrity_check")]
            if integ != ["ok"]:
                raise BackupInvalido("integrity_check falhou")
            if con.execute("PRAGMA foreign_key_check").fetchall():
                raise BackupInvalido("foreign_key_check falhou")
            estado = ler_estado(con)
            verificar_cadeia(con)
            domain.validate_ledger(estado.ledger)
        except BackupInvalido:
            raise
        except (RepositorioError, sqlite3.Error, domain.ValidationError, ValueError) as exc:
            raise BackupInvalido(f"verificacao falhou: {type(exc).__name__}") from exc
        return estado, digest_ledger(estado.ledger)
    finally:
        con.close()


def _gravar_manifesto(caminho: Path, m: Manifesto) -> None:
    tmp = caminho.with_name(caminho.name + ".tmp")
    corpo = dict(m.__dict__)
    corpo["selo"] = hashlib.sha256(json.dumps(m.__dict__, sort_keys=True).encode()).hexdigest()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(corpo, sort_keys=True, indent=1))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, caminho)


def _ler_manifesto(caminho: Path) -> Manifesto:
    try:
        corpo = json.loads(Path(caminho).read_text(encoding="utf-8"))
        selo = corpo.pop("selo")
        m = Manifesto(**corpo)
        if hashlib.sha256(json.dumps(m.__dict__, sort_keys=True).encode()).hexdigest() != selo:
            raise ValueError
        return m
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BackupInvalido("manifesto ausente ou corrompido") from exc


def criar_backup(repo: RepositorioSqlite, pasta, *, relogio=agora_utc) -> Path:
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    tmp = pasta / f".backup-{os.getpid()}-{time.monotonic_ns()}.sqlite.tmp"
    leitor = _conectar(repo.caminho)
    try:
        leitor.execute("VACUUM INTO ?", (str(tmp),))
    finally:
        leitor.close()
    try:
        c = sqlite3.connect(str(tmp), isolation_level=None)
        try:
            c.execute("PRAGMA journal_mode = DELETE")
        finally:
            c.close()
        estado, digest = _inspecionar(tmp)
        _fsync(tmp)
        # A cabeça distingue estados divergentes que repetem (geração, revisão). Backups no formato anterior (sem a
        # cabeça no nome) continuam válidos: quem manda é o ``arquivo`` do manifesto.
        nome = f"backup-g{estado.geracao:03d}-r{estado.revisao:08d}-{estado.cabeca[:12]}.sqlite"
        final = pasta / nome
        if final.exists() or final.with_suffix(".json").exists():
            raise RepositorioError("backup com esse estado ja existe: nunca sobrescrever")
        m = Manifesto(nome, _sha256(tmp), tmp.stat().st_size, estado.installation_id, estado.geracao,
                      estado.revisao, estado.cabeca, digest, relogio())
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    manifesto = final.with_suffix(".json")
    _gravar_manifesto(manifesto, m)
    return manifesto


def verificar_backup(manifesto) -> Manifesto:
    manifesto = Path(manifesto)
    m = _ler_manifesto(manifesto)
    arquivo = manifesto.with_name(m.arquivo)
    if not arquivo.is_file():
        raise BackupInvalido("arquivo do backup ausente")
    if arquivo.stat().st_size != m.tamanho or _sha256(arquivo) != m.sha256:
        raise BackupInvalido("sha256 ou tamanho nao confere")
    estado, digest = _inspecionar(arquivo)
    if (estado.installation_id, estado.geracao, estado.revisao, estado.cabeca, digest) != (
            m.installation_id, m.geracao, m.revisao, m.cabeca, m.digest_ledger):
        raise BackupInvalido("conteudo diverge do manifesto")
    return m


def _mover_para_anteriores(destino: Path, estado_txt: str) -> Path:
    pasta = destino.parent / "anteriores"
    pasta.mkdir(exist_ok=True)
    marca = f"{time.time_ns()}-{estado_txt}"
    for sufixo in ("", "-wal", "-shm"):
        origem = destino.with_name(destino.name + sufixo)
        if origem.exists():
            os.replace(origem, pasta / f"{marca}-{destino.name}{sufixo}")
    return pasta


_GERACAO_MAX = 2 ** 31 - 1


def _proxima_geracao(*conhecidas) -> int:
    """Maior geração conhecida e confiável, mais um. Valor ausente, não inteiro, booleano ou fora de [1, 2**31-1] é
    ignorado: não vira ponto de partida da numeração."""
    validas = [g for g in conhecidas if type(g) is int and 1 <= g <= _GERACAO_MAX]
    if not validas:
        raise RepositorioError("nenhuma geracao confiavel para numerar a restauracao")
    return max(validas) + 1


def restaurar_backup(manifesto, destino, *, autorizado: bool = False, relogio=agora_utc):
    """Restaura ``manifesto`` em ``destino`` (que não pode estar aberto por outro processo). Devolve o novo estado."""
    destino = Path(destino)
    m = verificar_backup(manifesto)
    origem = Path(manifesto).with_name(m.arquivo)

    descartado = None
    geracao_destino = None                             # só de um destino que abriu e foi lido como banco da V2
    existe = destino.exists()
    if existe:
        try:
            lock = sqlite3.connect(str(destino), isolation_level=None, timeout=0.2)
            try:
                lock.execute("BEGIN EXCLUSIVE")       # falha se outro processo estiver usando
                lock.execute("ROLLBACK")
            finally:
                lock.close()
        except sqlite3.OperationalError as exc:
            raise RepositorioError("banco de destino em uso") from exc
        try:
            con = _conectar(destino, somente_leitura=True)
            try:
                e = ler_estado(con)
                descartado = {"installation_id": e.installation_id, "geracao": e.geracao, "revisao": e.revisao,
                              "cabeca": e.cabeca}
                geracao_destino = e.geracao
            finally:
                con.close()
        except Exception:                              # destino corrompido: o estado descartado vem da testemunha
            descartado = None
    try:
        marco = testemunha.ler(destino)
    except testemunha.TestemunhaInvalida:
        marco = None
    if descartado is None and marco is not None:
        descartado = {"installation_id": marco.installation_id, "geracao": marco.geracao, "revisao": marco.revisao,
                      "cabeca": marco.cabeca}

    mesmo = descartado is not None and (descartado["installation_id"], descartado["geracao"],
                                        descartado["revisao"], descartado["cabeca"]) == (
        m.installation_id, m.geracao, m.revisao, m.cabeca)
    if (existe or marco is not None) and not mesmo and not autorizado:
        raise RestauracaoNaoAutorizada("restaurar estado diferente do atual exige autorizacao explicita")

    candidato = destino.with_name(destino.name + ".restauracao.tmp")
    candidato.unlink(missing_ok=True)
    shutil.copyfile(origem, candidato)
    con = sqlite3.connect(str(candidato), isolation_level=None)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("BEGIN IMMEDIATE")
        try:
            rev, ger, cab = con.execute("SELECT revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
            nova_rev = rev + 1
            # A geração nunca repete nem regride: parte do maior valor confiável entre o backup, o destino lido e a
            # testemunha válida. Destino ilegível ou testemunha inválida não entram como valor confiável.
            nova_ger = _proxima_geracao(ger, geracao_destino, marco.geracao if marco is not None else None)
            detalhe = json.dumps({"backup": {"geracao": m.geracao, "revisao": m.revisao, "cabeca": m.cabeca},
                                  "descartado": descartado, "autorizado": bool(autorizado)}, sort_keys=True)
            h = _acrescentar_auditoria(con, revisao=nova_rev, geracao=nova_ger, tipo="restauracao",
                                       operation_id=None, request_hash=None, detalhe=detalhe,
                                       criado_em=relogio(), anterior=cab)
            con.execute("UPDATE meta SET revisao = ?, geracao = ?, cabeca_cadeia = ? WHERE id = 1",
                        (nova_rev, nova_ger, h))
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        con.execute("PRAGMA journal_mode = DELETE")
    except BaseException:
        con.close()
        candidato.unlink(missing_ok=True)
        raise
    con.close()
    _fsync(candidato)
    if existe:
        _mover_para_anteriores(destino, f"g{descartado['geracao']}-r{descartado['revisao']}" if descartado else "ilegivel")
    os.replace(candidato, destino)
    testemunha.gravar(destino, testemunha.Marco(m.installation_id, nova_ger, nova_rev, h))
    with RepositorioSqlite.abrir(destino, relogio=relogio) as repo:
        return repo.carregar()
