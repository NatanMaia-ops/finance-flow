"""Guarda de acesso do servidor Web local: ASGI puro, sem Flet, testável sem rede.

Duas credenciais distintas:
- token inicial: descartável, de uso único, com validade curta; só serve em ``GET /autorizar?<token>``;
- credencial da sessão: gerada na autorização, entregue em cookie HttpOnly/SameSite=Strict, nunca igual ao token.

Todo o resto (HTTP e WebSocket) exige o par loopback, o Host exato, a origem exata (WebSocket) e o cookie da sessão.
Nenhum valor secreto é registrado em log nem aparece em corpo de resposta ou em ``repr``.
"""
from __future__ import annotations

import hmac
import asyncio
import logging
import secrets
import time
from http.cookies import SimpleCookie
from typing import Callable

import msgpack
from web_local.ciclo_vida import SupervisorEncerrando

TTL_TOKEN_PADRAO = 60.0
MAX_FALHAS_PADRAO = 5
NOME_COOKIE = "casa_session"
_FLET_FRAME = 0
_FLET_REGISTER_CLIENT = 1  # MessageAction.REGISTER_CLIENT em flet==1.1.2
logger = logging.getLogger(__name__)


def _igual(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


class GuardaLocal:
    def __init__(self, interna, *, porta: int, ttl_token: float = TTL_TOKEN_PADRAO, max_falhas: int = MAX_FALHAS_PADRAO,
                 relogio: Callable[[], float] = time.monotonic, encerrando: Callable[[], bool] = lambda: False,
                 supervisor=None, limite_cancelamento_handler: float = 0.25,
                 limite_finalizacao_sessao: float = 2.5):
        self._interna = interna
        self._porta = int(porta)
        self._host = f"127.0.0.1:{self._porta}"
        self._origem = f"http://{self._host}"
        self._relogio = relogio
        self._encerrando = encerrando
        self._supervisor = supervisor
        self._limite_cancelamento_handler = limite_cancelamento_handler
        self._limite_finalizacao_sessao = limite_finalizacao_sessao
        self._handlers: set[asyncio.Task] = set()
        self._max_falhas = max_falhas
        self._falhas = 0
        self._token: bytes | None = secrets.token_urlsafe(32).encode("ascii")
        self._validade = relogio() + ttl_token
        self._sessao: bytes | None = None
        self._autorizou = False

    def __repr__(self) -> str:  # nada secreto
        return f"GuardaLocal(porta={self._porta}, autorizada={self._autorizou})"

    # ------------------------------------------------------------------ interface para o lançador
    def token_inicial_para_url(self) -> str:
        """Só para montar a URL entregue ao navegador. Não registrar nem imprimir fora da validação manual."""
        if self._token is None:
            raise RuntimeError("Token inicial indisponível (já usado, expirado ou invalidado).")
        return self._token.decode("ascii")

    @property
    def autorizou(self) -> bool:
        return self._autorizou

    def expirou_sem_uso(self) -> bool:
        """Verdadeiro se o token deixou de valer sem que ninguém tenha se autorizado (nada mais pode abrir a aplicação)."""
        if self._autorizou:
            return False
        return self._token is None or self._relogio() > self._validade

    # ------------------------------------------------------------------ ASGI
    def _token_vivo(self) -> bool:
        if self._token is not None and self._relogio() > self._validade:
            self._token = None
        return self._token is not None

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self._interna(scope, receive, send)
        cab = {k.lower(): v for k, v in scope.get("headers", [])}
        host = cab.get(b"host", b"").decode("latin1")
        origem = cab.get(b"origin", b"").decode("latin1")
        par = scope.get("client")
        ws = scope["type"] == "websocket"
        valido = bool(par and par[0] == "127.0.0.1" and host == self._host
                      and (origem == self._origem if ws else (not origem or origem == self._origem)))

        if not ws and valido and scope.get("path") == "/autorizar":
            return await self._autorizar(scope, send)

        sessao_ok = False
        if self._sessao is not None:
            ck = SimpleCookie()
            try:
                ck.load(cab.get(b"cookie", b"").decode("latin1"))
            except Exception:
                ck = SimpleCookie()
            m = ck.get(NOME_COOKIE)
            sessao_ok = m is not None and _igual(m.value.encode("utf-8", "surrogatepass"), self._sessao)
        supervisor_encerrando = bool(self._supervisor and self._supervisor.encerrando)
        if not valido or not sessao_ok or self._encerrando() or supervisor_encerrando:
            return await self._negar(scope, send)
        if ws and self._supervisor is not None:
            try:
                identificador = await self._supervisor.conectar()
            except SupervisorEncerrando:
                return await self._negar(scope, send)
            return await self._supervisionar_websocket(scope, receive, send, identificador)
        await self._interna(scope, receive, send)

    @staticmethod
    def _eh_register_client(mensagem) -> bool:
        if mensagem.get("type") != "websocket.receive":
            return False
        bruto = mensagem.get("bytes")
        if not isinstance(bruto, bytes) or len(bruto) < 2 or bruto[0] != _FLET_FRAME:
            return False
        try:
            pacote = msgpack.unpackb(bruto[1:], raw=False)
        except Exception:
            return False
        return isinstance(pacote, (list, tuple)) and bool(pacote) and pacote[0] == _FLET_REGISTER_CLIENT

    @staticmethod
    def _consumir_tarefa(tarefa: asyncio.Task) -> None:
        if tarefa.cancelled():
            return
        try:
            tarefa.exception()
        except (asyncio.CancelledError, Exception):
            pass

    async def _supervisionar_websocket(self, scope, receive, send, identificador: int):
        fila = asyncio.Queue()
        estado = {"motivo": "handler_finalizado", "erro": None, "registrado": False}

        async def receber_em_seguranca():
            while True:
                try:
                    mensagem = await receive()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    estado["motivo"], estado["erro"] = "erro_receive", type(exc).__name__
                    return
                if self._eh_register_client(mensagem):
                    await self._supervisor.registrar(identificador)
                    estado["registrado"] = True
                if mensagem.get("type") == "websocket.disconnect":
                    estado["motivo"] = "disconnect"
                    await fila.put(mensagem)
                    return
                await fila.put(mensagem)

        async def receive_para_flet():
            return await fila.get()

        async def send_para_flet(mensagem):
            # ASGI proíbe envios depois de websocket.disconnect. Descarta apenas
            # quadros tardios para permitir que o handler Flet drene sua fila.
            if estado["motivo"] == "disconnect" and mensagem.get("type") in (
                "websocket.send", "websocket.close"
            ):
                return
            await send(mensagem)

        tarefa_flet = asyncio.create_task(self._interna(scope, receive_para_flet, send_para_flet))
        tarefa_receive = asyncio.create_task(receber_em_seguranca())
        self._handlers.update((tarefa_flet, tarefa_receive))
        for tarefa in (tarefa_flet, tarefa_receive):
            tarefa.add_done_callback(self._handlers.discard)
            tarefa.add_done_callback(self._consumir_tarefa)
        desconectado = False

        async def registrar_desconexao(motivo):
            nonlocal desconectado
            if desconectado:
                return
            desconectado = True
            await self._supervisor.desconectar(identificador, motivo)

        try:
            concluidas, _ = await asyncio.wait(
                (tarefa_flet, tarefa_receive), return_when=asyncio.FIRST_COMPLETED
            )
            if tarefa_receive in concluidas:
                await registrar_desconexao(estado["motivo"])
                if estado["erro"]:
                    logger.warning("WebSocket receive terminou: %s", estado["erro"])
                if not tarefa_flet.done():
                    # Sessões registradas precisam concluir o caminho de cleanup
                    # do Flet; antes do registro, a 1.1.2 pode aguardar para sempre.
                    prazo = (self._limite_finalizacao_sessao if estado["registrado"]
                             else self._limite_cancelamento_handler)
                    finalizada, _ = await asyncio.wait(
                        (tarefa_flet,), timeout=prazo
                    )
                    if not finalizada:
                        self._supervisor.registrar_evento(
                            "handler_downstream_timeout_registrado" if estado["registrado"]
                            else "handler_downstream_timeout_pre_registro"
                        )
                        tarefa_flet.cancel()
                        await asyncio.wait((tarefa_flet,), timeout=self._limite_cancelamento_handler)
                return

            # Handler downstream que termina primeiro também libera a conexão uma única vez.
            await registrar_desconexao("handler_finalizado")
            if tarefa_receive.done():
                return await tarefa_flet
            tarefa_receive.cancel()
            await asyncio.wait((tarefa_receive,), timeout=self._limite_cancelamento_handler)
            return await tarefa_flet
        finally:
            await registrar_desconexao(estado["motivo"])
            tarefas = (tarefa_flet, tarefa_receive)
            for tarefa in tarefas:
                if not tarefa.done():
                    tarefa.cancel()
            pendentes = [t for t in tarefas if not t.done()]
            if pendentes:
                _, pendentes = await asyncio.wait(pendentes, timeout=self._limite_cancelamento_handler)
                if pendentes:
                    self._supervisor.registrar_evento("tarefa_socket_orfa_apos_cancelamento")

    async def cancelar_handlers(self, *, timeout: float = 0.25) -> None:
        """Última limpeza após o encerramento limitado do servidor ASGI."""
        tarefas = tuple(t for t in self._handlers if not t.done())
        for tarefa in tarefas:
            tarefa.cancel()
        if tarefas:
            _, pendentes = await asyncio.wait(tarefas, timeout=timeout)
            if pendentes and self._supervisor is not None:
                self._supervisor.registrar_evento("handler_orfao_apos_shutdown")

    async def _negar(self, scope, send, status: int = 403, extra=()):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/plain; charset=utf-8"), (b"cache-control", b"no-store"), *extra]})
        await send({"type": "http.response.body", "body": b"Acesso negado"})

    async def _autorizar(self, scope, send):
        if scope.get("method", "GET") != "GET":
            return await self._negar(scope, send, 405, extra=[(b"allow", b"GET")])
        bruto = scope.get("query_string", b"")
        if self._token_vivo() and not self._encerrando() and _igual(bruto, self._token):
            self._token = None                       # uso único
            self._autorizou = True
            self._sessao = secrets.token_urlsafe(32).encode("ascii")
            cookie = f"{NOME_COOKIE}={self._sessao.decode('ascii')}; HttpOnly; SameSite=Strict; Path=/".encode("ascii")
            await send({"type": "http.response.start", "status": 303,
                        "headers": [(b"location", b"/"), (b"set-cookie", cookie), (b"cache-control", b"no-store"),
                                    (b"referrer-policy", b"no-referrer")]})
            await send({"type": "http.response.body", "body": b""})
            return
        if self._token is not None:
            self._falhas += 1
            if self._falhas >= self._max_falhas:
                self._token = None                   # excesso de tentativas: ninguém mais autoriza neste processo
        await self._negar(scope, send)
