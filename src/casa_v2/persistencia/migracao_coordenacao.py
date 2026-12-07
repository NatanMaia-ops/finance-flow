"""Núcleo isolado de coordenação B4. Não autoriza transformação nem promoção.

L1 exclui lançadores Web da mesma sessão; L2 exclui participantes B4 da
mesma pasta. L3 é uma sondagem pontual, não uma trava contra terceiros.
"""
from __future__ import annotations

import ctypes
import json
import msvcrt
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .identificacao import auxiliares_presentes
from .migracao_origem import OrigemVerificada, verificar_origem
from .migracao_origem import _sha256
from . import testemunha

_MUTEX = "Local\\CasaLeiteFinanceiroWeb"
_OFFSET = 1 << 30


class CoordenacaoRecusada(RuntimeError):
    """A exclusividade ou a origem está indeterminada; nada é autorizado."""


#: Posse de L1 deste processo: (pid, handle do mutex). Só ``adquirir_l1_do_processo`` a preenche.
_L1_PROCESSO: tuple[int, int] | None = None


def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.OpenMutexW.argtypes = (ctypes.c_uint32, ctypes.c_bool, ctypes.c_wchar_p)
    k.OpenMutexW.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    k.CloseHandle.restype = ctypes.c_bool
    return k


def adquirir_l1_do_processo() -> int:
    """Cria L1 (o mutex de instância única) NESTE processo e registra a posse. Chamado só pelo lançador Web; quem a
    declara depois (``l1_do_processo=True``) é conferido contra este registro. Recusa se L1 já existe (inclusive neste processo)."""
    global _L1_PROCESSO
    if _L1_PROCESSO is not None:
        raise CoordenacaoRecusada("L1 ocupado")
    k = _kernel()
    handle = k.CreateMutexW(None, False, _MUTEX)
    if not handle:
        raise CoordenacaoRecusada("falha em L1")
    if ctypes.get_last_error() == 183:
        k.CloseHandle(handle)
        raise CoordenacaoRecusada("L1 ocupado")
    _L1_PROCESSO = (os.getpid(), handle)
    return handle


def liberar_l1_do_processo() -> None:
    """Fecha o handle registrado (se houver) e apaga o registro. Idempotente."""
    global _L1_PROCESSO
    registro, _L1_PROCESSO = _L1_PROCESSO, None
    if registro is not None and registro[0] == os.getpid():
        _kernel().CloseHandle(registro[1])


def _l1_do_processo_comprovado() -> bool:
    """Verdadeiro só se este processo registrou a posse E o handle registrado ainda é o objeto do mutex L1 nomeado.
    Um mutex de outro dono, um registro herdado de outro processo ou um handle fechado não comprovam nada."""
    registro = _L1_PROCESSO
    if registro is None or registro[0] != os.getpid():
        return False
    try:
        k = _kernel()
        comparar = ctypes.WinDLL("kernelbase", use_last_error=True).CompareObjectHandles
        comparar.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
        comparar.restype = ctypes.c_bool
        aberto = k.OpenMutexW(0x00100000, False, _MUTEX)        # SYNCHRONIZE: abre o objeto nomeado atual
        if not aberto:
            return False
        try:
            return bool(comparar(registro[1], aberto))
        finally:
            k.CloseHandle(aberto)
    except (OSError, AttributeError):
        return False                                             # falhar fechado


@dataclass(frozen=True)
class RevalidacaoF0:
    """Diagnóstico pontual: não comprova posse atual nem autoriza migração ou promoção.

    Transições futuras exigem coordenação vigente e nova revalidação B4.
    """
    origem: OrigemVerificada
    base: Path


class CoordenacaoB4:
    """Posse efetiva de L1 e L2. Instância de uso único, sem transferência de posse."""

    def __init__(self, base: Path, *, papel: str = "manutencao", l1_do_processo: bool = False):
        """``l1_do_processo``: o chamador já detém L1 NESTE processo (o lançador Web cria o mutex ao subir e o segura até sair).
        Criar o mutex de novo daria "ocupado" contra o próprio processo; então L1 não é readquirido nem liberado aqui. L2
        continua sendo adquirida normalmente. ``True`` só vale se este processo registrou a posse por ``adquirir_l1_do_processo``
        (conferido em ``_l1_do_processo_comprovado``); senão a coordenação é recusada."""
        if papel not in ("manutencao", "aplicativo", "instalador"):
            raise ValueError("papel invalido")
        if not isinstance(l1_do_processo, bool):
            raise ValueError("l1_do_processo invalido")
        self._l1_do_processo = l1_do_processo
        self.base = Path(base).resolve()
        self.papel = papel
        self._mutex = None
        self._arquivo = None
        self._locked = False
        self._encerrada = False

    def __enter__(self) -> CoordenacaoB4:
        if self._encerrada or self._mutex is not None:
            raise CoordenacaoRecusada("coordenacao ja utilizada")
        if self._l1_do_processo:
            if not _l1_do_processo_comprovado():
                raise CoordenacaoRecusada("L1 do processo nao comprovado")
            self._mutex = True                  # posse de L1 é do lançador deste processo: não é adquirida nem fechada aqui
        else:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
            kernel.CreateMutexW.restype = ctypes.c_void_p
            handle = kernel.CreateMutexW(None, False, _MUTEX)
            if not handle:
                raise CoordenacaoRecusada("falha em L1")
            if ctypes.get_last_error() == 183:
                kernel.CloseHandle(ctypes.c_void_p(handle))
                raise CoordenacaoRecusada("L1 ocupado")
            self._mutex = handle
        adquirido = False
        try:
            controle = self.base / "controle"
            controle.mkdir(parents=True, exist_ok=True)
            if controle.is_symlink():
                raise CoordenacaoRecusada("controle invalido")
            arquivo = open(controle / "instalacao.lock", "a+b", buffering=0)
            self._arquivo = arquivo
            arquivo.seek(_OFFSET)
            msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
            self._locked = True
            # O JSON é só informativo. Falha de gravação não deixa posse parcial.
            arquivo.seek(0)
            arquivo.truncate()
            arquivo.write(json.dumps({"pid": os.getpid(), "papel": self.papel, "versao": "1.1.0",
                                      "iniciado_em": datetime.now(timezone.utc).isoformat()}).encode("ascii"))
            arquivo.flush()
            os.fsync(arquivo.fileno())
            adquirido = True
            return self
        except Exception as exc:
            raise CoordenacaoRecusada("L2 indisponivel") from exc
        finally:
            if not adquirido:
                self.__exit__(None, None, None)

    def __exit__(self, _tipo, _valor, _traceback) -> None:
        arquivo, mutex = self._arquivo, self._mutex
        self._arquivo = self._mutex = None
        self._encerrada = True
        try:
            if arquivo is not None:
                try:
                    arquivo.seek(_OFFSET)
                    if self._locked:
                        msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
                finally:
                    self._locked = False
                    arquivo.close()
        finally:
            if mutex is not None and not self._l1_do_processo:
                ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(ctypes.c_void_p(mutex))

    def revalidar_f0(self, origem: Path, manifesto: Path, esperado: OrigemVerificada) -> RevalidacaoF0:
        """L3 como última conexão própria; verifica F0/F1 novamente sob L1+L2."""
        if self._arquivo is None or self._mutex is None or self._encerrada:
            raise CoordenacaoRecusada("sem posse de L1 e L2")
        origem = Path(origem).resolve()
        if origem != (self.base / "dados" / "financeiro.sqlite3").resolve():
            raise CoordenacaoRecusada("origem fora da instalacao")
        try:
            if auxiliares_presentes(origem):
                raise CoordenacaoRecusada("auxiliares na origem")
            atual = verificar_origem(origem, manifesto)
            if atual != esperado:
                raise CoordenacaoRecusada("F0 ou F1 divergiu")
            con = sqlite3.connect(origem, isolation_level=None, timeout=0)
            try:
                busy = con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                if busy is None or busy[0] != 0:
                    raise CoordenacaoRecusada("L3 ocupado")
                con.execute("BEGIN EXCLUSIVE")
                con.execute("ROLLBACK")
            finally:
                con.close()
            # P1: nenhuma nova conexão SQLite à fonte depois de L3.
            if (auxiliares_presentes(origem) or _sha256(origem) != esperado.sha256_origem
                    or origem.stat().st_size != esperado.tamanho_origem
                    or _sha256(Path(manifesto)) != esperado.sha256_manifesto
                    or testemunha.ler(origem) != esperado.testemunha):
                raise CoordenacaoRecusada("F0 mudou durante L3")
            return RevalidacaoF0(atual, self.base)
        except CoordenacaoRecusada:
            raise
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise CoordenacaoRecusada("F0 nao revalidado") from exc
