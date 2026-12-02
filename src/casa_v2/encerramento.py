"""Encerramento ordenado do processo após o fechamento da janela (M4.2-E2.1, achado A1; escopo refinado na E3.1).

Causa demonstrada: ao sair, o cliente Flet às vezes reinicia (RST) a conexão local com o processo Python. No loop Proactor do Windows,
``_ProactorBasePipeTransport._call_connection_lost`` faz, num bloco ``finally`` e nesta ordem: ``sock.shutdown()``, ``sock.close()``,
``server._detach()`` e a marcação de encerrado. Com o par resetado o ``shutdown()`` levanta ``ConnectionResetError``; ``close()`` e
``_detach()`` são pulados, o transporte nunca sai de ``Server._clients`` e o ``Server.wait_closed()`` que o Flet aguarda em
``conn.close()`` não termina: a janela some, mas o processo fica vivo.

Correção (E3.1): não se captura nada em volta do método original. Só durante a chamada, o soquete do transporte é trocado por um
envoltório cujo ``shutdown()`` tolera ``ConnectionError`` (e nada mais). O método original segue inteiro: o callback
``protocol.connection_lost`` roda uma vez e seus erros se propagam como sempre (inclusive ``ConnectionError``); ``close()``,
``_detach()`` e a marcação acontecem pelo próprio código da stdlib, sem limpeza duplicada. Não encerra nada à força.

Dependência de API privada do CPython (testada em 3.14.7): a proteção só é aplicada se o método tiver o padrão esperado; caso contrário
não é aplicada e um ``RuntimeWarning`` é emitido (nunca em silêncio). Remover quando o Python em uso não tiver mais o problema: o teste de
controle ``test_H_controle_sem_a_protecao_o_wait_closed_trava`` (``tests/test_encerramento_asyncio.py``) passará a falhar.
"""
from __future__ import annotations

import sys
import warnings

_MARCA = "_casa_v2_protegido"
# nomes que o método original usa; ausência de qualquer um indica uma versão diferente da validada
_NOMES_ESPERADOS = frozenset({"_called_connection_lost", "_protocol", "connection_lost", "_sock", "shutdown", "close",
                              "_server", "_detach"})


class _SoqueteProtegido:
    """Soquete real com ``shutdown()`` tolerante a conexão reiniciada pelo par; todo o resto é delegado sem alteração."""
    __slots__ = ("_real",)

    def __init__(self, real):
        self._real = real

    def shutdown(self, *args):
        try:
            return self._real.shutdown(*args)
        except ConnectionError:               # o par resetou a conexão: já está desfeita, e o que vem depois (close/_detach) tem de acontecer
            return None

    def fileno(self):
        return self._real.fileno()

    def close(self):
        return self._real.close()

    def __getattr__(self, nome):
        return getattr(self._real, nome)


def proteger_encerramento_asyncio() -> bool:
    """Aplica a proteção (idempotente). True se aplicou agora; False se não é Windows, já estava aplicada ou o runtime não é o esperado
    (neste último caso com ``RuntimeWarning``)."""
    if sys.platform != "win32":
        return False
    try:
        from asyncio import proactor_events
        classe = proactor_events._ProactorBasePipeTransport
        original = classe._call_connection_lost
    except (ImportError, AttributeError):
        warnings.warn("encerramento: transporte Proactor esperado não encontrado; proteção não aplicada (A1 pode reaparecer).",
                      RuntimeWarning, stacklevel=2)
        return False
    if getattr(original, _MARCA, False):
        return False
    codigo = getattr(original, "__code__", None)
    if codigo is None or not _NOMES_ESPERADOS <= set(codigo.co_names):
        warnings.warn("encerramento: _call_connection_lost difere do validado (CPython 3.14.7); proteção não aplicada (A1 pode reaparecer).",
                      RuntimeWarning, stacklevel=2)
        return False
    classe._call_connection_lost = _envolver(original)
    return True


def _envolver(original):
    """Devolve ``original`` chamado com o soquete protegido. Nada é capturado em volta: erros do callback e de outras origens se propagam."""
    def protegido(self, exc):
        sock = self._sock
        if self._called_connection_lost or sock is None:
            return original(self, exc)                # transporte já encerrado ou sem soquete: comportamento original
        envoltorio = self._sock = _SoqueteProtegido(sock)
        try:
            original(self, exc)
        except BaseException:
            if self._sock is envoltorio:              # a limpeza do original não chegou ao fim: devolve o soquete real, estado como na stdlib
                self._sock = sock
            raise

    setattr(protegido, _MARCA, True)
    return protegido
