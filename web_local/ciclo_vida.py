"""Coordenação segura do encerramento da sessão Web local."""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import flet as ft

logger = logging.getLogger(__name__)


class SupervisorEncerrando(RuntimeError):
    """A janela segura de reconexão já terminou."""


class SupervisorConexoes:
    """Conta apenas WebSockets já autenticados pela GuardaLocal."""

    def __init__(self, ao_ficar_sem_conexoes: Callable[[], object], *, tolerancia: float = 2.0,
                 registrar: Callable[[str], object] | None = None):
        if not 0.001 <= tolerancia <= 2.0:
            raise ValueError("A tolerância de reconexão deve ficar entre 0,001 e 2 segundos.")
        self._callback = ao_ficar_sem_conexoes
        self._tolerancia = tolerancia
        self._registrar = registrar
        self._trava = asyncio.Lock()
        self._conexoes: dict[int, bool] = {}
        self._proximo = 0
        self._temporizador: asyncio.Task | None = None
        self._encerrando = False

    @property
    def encerrando(self) -> bool:
        return self._encerrando

    @property
    def conexoes_ativas(self) -> int:
        return len(self._conexoes)

    def registrar_evento(self, evento: str) -> None:
        if self._registrar is not None:
            try:
                self._registrar(evento)
            except Exception:
                logger.warning("Falha ao registrar evento do supervisor: %s", evento)

    async def conectar(self) -> int:
        async with self._trava:
            if self._encerrando:
                raise SupervisorEncerrando()
            temporizador = self._temporizador
            self._temporizador = None
            if temporizador is not None and not temporizador.done():
                temporizador.cancel()
            self._proximo += 1
            identificador = self._proximo
            self._conexoes[identificador] = False
            self.registrar_evento("websocket_autorizado_conectado")
            return identificador

    async def registrar(self, identificador: int) -> None:
        async with self._trava:
            if identificador in self._conexoes and not self._conexoes[identificador]:
                self._conexoes[identificador] = True
                self.registrar_evento("flet_register_client")

    async def desconectar(self, identificador: int, motivo: str) -> None:
        async with self._trava:
            registrada = self._conexoes.pop(identificador, None)
            if registrada is None:
                return
            self.registrar_evento("websocket_desconectado_" + ("registrado" if registrada else "pre_registro"))
            if self._conexoes or self._encerrando:
                return
            if self._temporizador is None or self._temporizador.done():
                self._temporizador = asyncio.create_task(self._encerrar_se_ainda_vazio())

    async def _encerrar_se_ainda_vazio(self) -> None:
        try:
            await asyncio.sleep(self._tolerancia)
            async with self._trava:
                if self._conexoes or self._encerrando:
                    return
                self._encerrando = True
                self.registrar_evento("supervisor_sem_conexoes")
            resultado = self._callback()
            if inspect.isawaitable(resultado):
                await resultado
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Falha no callback do supervisor: %s", type(exc).__name__)


class OperacoesAtivas:
    """Acompanha dispatches Flet para aguardar handlers já iniciados."""

    def __init__(self):
        self._ativas = 0

    @property
    def quantidade(self) -> int:
        return self._ativas

    def instrumentar(self, pagina) -> None:
        referencia = getattr(pagina, "_Page__session", None)
        sessao = referencia() if callable(referencia) else None
        if sessao is None or not callable(getattr(sessao, "dispatch_event", None)):
            raise RuntimeError("Não foi possível supervisionar os eventos da sessão Flet 1.1.2.")
        atual = sessao.dispatch_event
        if getattr(atual, "_casa_operacao_supervisionada", False):
            return
        contador = self

        @functools.wraps(atual)
        async def supervisionado(*args, **kwargs):
            contador._ativas += 1
            try:
                return await atual(*args, **kwargs)
            finally:
                contador._ativas -= 1

        supervisionado._casa_operacao_supervisionada = True
        sessao.dispatch_event = supervisionado


class EncerramentoSessao:
    def __init__(self, servidor, fechar_banco: Callable[[], object], backup_ativo: Callable[[], bool], arquivo_log: Path,
                 *, operacoes_ativas: Callable[[], int] = lambda: 0,
                 aguardar_servidor: Callable[[float], object] | None = None, limite_shutdown: float = 3.0,
                 registrar: Callable[[str], object] | None = None, intervalo_espera: float = 0.1):
        self.servidor = servidor
        self.fechar_banco = fechar_banco
        self.backup_ativo = backup_ativo
        self.operacoes_ativas = operacoes_ativas
        self.aguardar_servidor = aguardar_servidor
        self.limite_shutdown = limite_shutdown
        self.arquivo_log = arquivo_log
        self.registrar = registrar
        self.intervalo_espera = intervalo_espera
        self._trava = asyncio.Lock()
        self._encerrada = False
        self.banco_fechado = False

    @property
    def encerrando(self) -> bool:
        return self._encerrada

    def _registrar_excecao(self, etapa: str, exc: Exception) -> None:
        # Nunca gravar mensagem/traceback: podem incluir URL, cookies ou conteúdo do pedido.
        registro = f"{datetime.now(timezone.utc).isoformat()} {etapa} {type(exc).__name__}\n"
        try:
            if self.registrar is not None:
                self.registrar(f"{etapa} {type(exc).__name__}")
            self.arquivo_log.parent.mkdir(parents=True, exist_ok=True)
            with self.arquivo_log.open("a", encoding="utf-8", newline="\n") as arquivo:
                arquivo.write(registro)
        except OSError:
            # A falha do log não pode interromper o fechamento de recursos.
            pass

    def registrar_erro_tarefa(self, exc: Exception) -> None:
        self._registrar_excecao("tarefa_encerramento", exc)

    def registrar_evento(self, evento: str) -> None:
        if not evento.replace("_", "").isalnum():
            evento = "evento_invalido"
        try:
            self.arquivo_log.parent.mkdir(parents=True, exist_ok=True)
            with self.arquivo_log.open("a", encoding="utf-8", newline="\n") as arquivo:
                arquivo.write(f"{datetime.now(timezone.utc).isoformat()} evento {evento}\n")
        except OSError:
            pass

    async def encerrar(self, pagina=None, *, atualizar_tela=False):
        async with self._trava:
            if self._encerrada:
                return
            self._encerrada = True
            self.registrar_evento("shutdown_coordenador_iniciado")
            if atualizar_tela and pagina is not None:
                try:
                    for controle in pagina.controls:
                        if hasattr(controle, "disabled"):
                            controle.disabled = True
                    pagina.add(ft.Text("Encerrando com segurança…"))
                    pagina.update()
                except Exception as exc:
                    self._registrar_excecao("atualizacao_visual", exc)
            try:
                while self.backup_ativo() or self.operacoes_ativas() > 0:
                    await asyncio.sleep(self.intervalo_espera)
                self.registrar_evento("operacoes_e_backup_drenados")
                self.fechar_banco()
                self.banco_fechado = True
                self.registrar_evento("banco_fechado")
            except Exception as exc:
                self._registrar_excecao("fechamento_recursos", exc)
                raise
            self.servidor.should_exit = True
            self.registrar_evento("uvicorn_shutdown_solicitado")
            # This limit begins only after financial work and backups have drained.
            if self.aguardar_servidor is not None:
                try:
                    resultado = self.aguardar_servidor(self.limite_shutdown)
                    if hasattr(resultado, "__await__"):
                        await asyncio.wait_for(resultado, timeout=self.limite_shutdown)
                    self.registrar_evento("uvicorn_shutdown_concluido")
                except asyncio.TimeoutError:
                    self._registrar_excecao("uvicorn_shutdown_timeout", TimeoutError())
                    self.servidor.force_exit = True
