"""Guarda de acesso da versão Web local (M5.1-E). Testes sobre o ASGI direto, sem Flet, sem rede e sem dados."""
import asyncio

import msgpack
import pytest

from web_local.guarda import GuardaLocal, NOME_COOKIE, TTL_TOKEN_PADRAO
from web_local.ciclo_vida import SupervisorConexoes

PORTA = 54321
HOST = f"127.0.0.1:{PORTA}"
ORIGEM = f"http://{HOST}"


class Relogio:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Interno:
    """Aplicação interna falsa: registra o que chegou até ela."""

    def __init__(self):
        self.chamadas = []

    async def __call__(self, scope, receive, send):
        self.chamadas.append(scope["type"])
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        elif scope["type"] == "websocket":
            await send({"type": "websocket.accept"})


def fazer(**kw):
    rel = kw.pop("relogio", Relogio())
    interno = Interno()
    g = GuardaLocal(interno, porta=PORTA, relogio=rel, **kw)
    return g, interno, rel


def chamar(g, tipo="http", path="/", metodo="GET", query=b"", host=HOST, origem=None, cookie=None, par=("127.0.0.1", 50000)):
    cab = [(b"host", host.encode())]
    if origem is not None:
        cab.append((b"origin", origem.encode()))
    if cookie is not None:
        cab.append((b"cookie", cookie if isinstance(cookie, bytes) else cookie.encode("latin1")))
    scope = {"type": tipo, "path": path, "method": metodo, "query_string": query, "headers": cab, "client": par}
    enviados = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        enviados.append(m)

    asyncio.run(g(scope, receive, send))
    return enviados


def status(env):
    for m in env:
        if m["type"] == "http.response.start":
            return m["status"]
        if m["type"] == "websocket.close":
            return ("ws-fechado", m["code"])
        if m["type"] == "websocket.accept":
            return "ws-aceito"
    return None


def cabecalhos(env):
    for m in env:
        if m["type"] == "http.response.start":
            return {k.lower(): v for k, v in m["headers"]}
    return {}


def cookie_da_resposta(env):
    c = cabecalhos(env).get(b"set-cookie")
    return c.decode() if c else None


def autorizar(g, **kw):
    return chamar(g, path="/autorizar", query=g.token_inicial_para_url().encode(), **kw)


def valor_do_cookie(env):
    return cookie_da_resposta(env).split(";")[0].split("=", 1)[1]


# ------------------------------------------------------------------ autorização inicial
def test_autorizar_valido_emite_cookie_de_sessao_distinto_do_token():
    g, _, _ = fazer()
    token = g.token_inicial_para_url()
    env = autorizar(g)
    assert status(env) == 303
    ck = cookie_da_resposta(env)
    assert "HttpOnly" in ck and "SameSite=Strict" in ck and "Path=/" in ck
    assert valor_do_cookie(env) != token          # credencial da sessão ≠ token descartável
    assert token not in ck
    h = cabecalhos(env)
    assert h[b"cache-control"] == b"no-store" and h[b"referrer-policy"] == b"no-referrer" and h[b"location"] == b"/"


@pytest.mark.parametrize("metodo", ["POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
def test_autorizar_so_aceita_get(metodo):
    g, _, _ = fazer()
    env = chamar(g, path="/autorizar", metodo=metodo, query=g.token_inicial_para_url().encode())
    assert status(env) == 405 and cookie_da_resposta(env) is None
    # o token não foi consumido pela tentativa com método errado
    assert status(autorizar(g)) == 303


def test_token_so_pode_ser_usado_uma_vez():
    g, _, _ = fazer()
    assert status(autorizar(g)) == 303
    segunda = chamar(g, path="/autorizar", query=b"qualquer")
    assert status(segunda) == 403
    # o token original, repetido, também é recusado
    g2, _, _ = fazer()
    token = g2.token_inicial_para_url().encode()
    assert status(chamar(g2, path="/autorizar", query=token)) == 303
    rep = chamar(g2, path="/autorizar", query=token)
    assert status(rep) == 403 and cookie_da_resposta(rep) is None


def test_token_expira():
    g, _, rel = fazer()
    token = g.token_inicial_para_url().encode()
    rel.t += TTL_TOKEN_PADRAO + 0.5
    env = chamar(g, path="/autorizar", query=token)
    assert status(env) == 403 and cookie_da_resposta(env) is None
    assert g.expirou_sem_uso()


def test_token_vale_ate_o_ultimo_instante_do_prazo():
    g, _, rel = fazer()
    token = g.token_inicial_para_url().encode()
    rel.t += TTL_TOKEN_PADRAO - 0.5
    assert status(chamar(g, path="/autorizar", query=token)) == 303
    assert not g.expirou_sem_uso()


def test_ttl_padrao_e_curto():
    assert 0 < TTL_TOKEN_PADRAO <= 120


def test_expirou_sem_uso_so_vale_se_nunca_autorizou():
    g, _, rel = fazer()
    assert not g.expirou_sem_uso()
    autorizar(g)
    rel.t += 10_000
    assert not g.expirou_sem_uso()


def test_falhas_repetidas_invalidam_o_token():
    g, _, _ = fazer(max_falhas=3)
    token = g.token_inicial_para_url().encode()
    for _ in range(3):
        assert status(chamar(g, path="/autorizar", query=b"errado")) == 403
    assert status(chamar(g, path="/autorizar", query=token)) == 403
    assert g.expirou_sem_uso()


@pytest.mark.parametrize("query", [b"", b"x", b"token=", ])
def test_token_ausente_ou_errado(query):
    g, _, _ = fazer()
    env = chamar(g, path="/autorizar", query=query)
    assert status(env) == 403 and cookie_da_resposta(env) is None


def test_token_como_parametro_nomeado_ou_com_sufixo_ou_truncado():
    g, _, _ = fazer()
    t = g.token_inicial_para_url().encode()
    for q in (b"token=" + t, t + b"x", t[:-1], b"x" + t):
        env = chamar(g, path="/autorizar", query=q)
        assert status(env) == 403 and cookie_da_resposta(env) is None
    assert status(autorizar(g)) == 303    # nenhuma das tentativas acima o consumiu (quatro falhas, abaixo do limite padrão de cinco)


def test_bytes_nao_ascii_nao_equivalem_ao_token():
    """O PoC descartava bytes não ASCII da query antes de comparar: token + 'é' passava. Aqui não pode."""
    g, _, _ = fazer()
    t = g.token_inicial_para_url().encode()
    for q in (t + "é".encode(), "é".encode() + t, t + b"%C3%A9"):
        env = chamar(g, path="/autorizar", query=q)
        assert status(env) == 403 and cookie_da_resposta(env) is None


def test_cookie_nao_ascii_nao_derruba_o_servidor():
    g, interno, _ = fazer()
    autorizar(g)
    env = chamar(g, cookie="casa_session=çé".encode("latin1"))
    assert status(env) == 403 and interno.chamadas == []


@pytest.mark.parametrize("kw", [
    dict(host="localhost:%d" % PORTA), dict(host="evil.example"), dict(host=f"127.0.0.1:{PORTA + 1}"),
    dict(origem="http://evil.example"), dict(origem=f"http://localhost:{PORTA}"),
    dict(par=("10.0.0.5", 4000)), dict(par=("::1", 4000)), dict(par=None),
])
def test_autorizar_com_token_correto_mas_origem_ou_host_ou_par_invalido(kw):
    g, _, _ = fazer()
    env = autorizar(g, **kw)
    assert status(env) == 403 and cookie_da_resposta(env) is None
    assert status(autorizar(g)) == 303    # e o token continua válido (foi rejeitado antes de ser considerado)


# ------------------------------------------------------------------ sessão
def _sessao():
    g, interno, rel = fazer()
    env = autorizar(g)
    return g, interno, rel, f"casa_session={valor_do_cookie(env)}"


def test_http_exige_cookie_de_sessao():
    g, interno, _, ck = _sessao()
    assert status(chamar(g, cookie=ck)) == 200
    assert status(chamar(g, path="/main.dart.js", cookie=ck)) == 200
    for outro in (None, "casa_session=" + "A" * 43, "outro=" + ck.split("=", 1)[1], ck[:-1], ck + "x"):
        assert status(chamar(g, cookie=outro)) == 403
    assert interno.chamadas == ["http", "http"]


def test_token_inicial_nao_serve_como_credencial_da_sessao():
    g, interno, _ = fazer()
    token = g.token_inicial_para_url()
    assert status(chamar(g, cookie=f"casa_session={token}")) == 403
    autorizar(g)
    assert status(chamar(g, cookie=f"casa_session={token}")) == 403
    assert interno.chamadas == []


def test_sessao_vale_apos_expirar_o_token_inicial():
    g, _, rel, ck = _sessao()
    rel.t += 10_000
    assert status(chamar(g, cookie=ck)) == 200


@pytest.mark.parametrize("kw", [
    dict(host="localhost:%d" % PORTA), dict(host="evil.example"), dict(origem="http://evil.example"),
    dict(par=("192.168.1.9", 1)),
])
def test_http_com_cookie_valido_mas_origem_invalida(kw):
    g, interno, _, ck = _sessao()
    assert status(chamar(g, cookie=ck, **kw)) == 403
    assert interno.chamadas == []


def test_http_com_origem_propria_passa():
    g, _, _, ck = _sessao()
    assert status(chamar(g, cookie=ck, origem=ORIGEM)) == 200


def test_websocket_exige_cookie_e_origem_exata():
    g, interno, _, ck = _sessao()
    ok = chamar(g, tipo="websocket", path="/ws", cookie=ck, origem=ORIGEM)
    assert status(ok) == "ws-aceito"
    for kw in (dict(cookie=None, origem=ORIGEM), dict(cookie="casa_session=" + "Z" * 43, origem=ORIGEM),
               dict(cookie=ck, origem=None), dict(cookie=ck, origem="null"),
               dict(cookie=ck, origem="http://evil.example"), dict(cookie=ck, origem=f"http://localhost:{PORTA}"),
               dict(cookie=ck, origem=ORIGEM, host="evil.example")):
        assert status(chamar(g, tipo="websocket", path="/ws", **kw)) == ("ws-fechado", 1008)
    assert interno.chamadas == ["websocket"]


def test_websocket_nao_aceita_token_inicial_na_query():
    g, interno, _ = fazer()
    t = g.token_inicial_para_url().encode()
    env = chamar(g, tipo="websocket", path="/ws", query=t, origem=ORIGEM)
    assert status(env) == ("ws-fechado", 1008) and interno.chamadas == []


def test_encerrando_bloqueia_tudo():
    estado = {"enc": False}
    g, interno, _ = fazer(encerrando=lambda: estado["enc"])
    ck = f"casa_session={valor_do_cookie(autorizar(g))}"
    assert status(chamar(g, cookie=ck)) == 200
    estado["enc"] = True
    assert status(chamar(g, cookie=ck)) == 403
    assert status(chamar(g, tipo="websocket", path="/ws", cookie=ck, origem=ORIGEM)) == ("ws-fechado", 1008)


def test_lifespan_passa_para_a_aplicacao_interna():
    g, interno, _ = fazer()
    scope = {"type": "lifespan"}
    asyncio.run(g(scope, None, None))
    assert interno.chamadas == ["lifespan"]


def test_tokens_nao_aparecem_em_repr_nem_em_resposta_de_erro():
    g, _, _ = fazer()
    t = g.token_inicial_para_url()
    assert t not in repr(g) and t not in str(g)
    env = chamar(g, path="/autorizar", query=b"errado")
    corpo = b"".join(m.get("body", b"") for m in env if m["type"] == "http.response.body")
    assert t.encode() not in corpo and b"errado" not in corpo


def test_tokens_nao_vao_para_o_log(caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    g, _, _ = fazer()
    t = g.token_inicial_para_url()
    autorizar(g)
    chamar(g, path="/autorizar", query=t.encode())
    chamar(g, path="/autorizar", query=b"errado")
    assert t not in caplog.text and "errado" not in caplog.text


def test_credencial_de_sessao_e_token_tem_entropia_e_sao_unicos():
    a, _, _ = fazer(); b, _, _ = fazer()
    ta, tb = a.token_inicial_para_url(), b.token_inicial_para_url()
    assert ta != tb and len(ta) >= 43 and len(tb) >= 43
    sa, sb = valor_do_cookie(autorizar(a)), valor_do_cookie(autorizar(b))
    assert sa != sb and len(sa) >= 43 and sa != ta


def test_websocket_disconnect_antes_do_register_client_libera_handler_downstream():
    """A Flet 1.1.2 pode ficar suspensa antes do REGISTER_CLIENT sem ler o disconnect."""
    class HandlerFletAntesDoRegistro:
        def __init__(self):
            self.cancelado = asyncio.Event()

        async def __call__(self, scope, receive, send):
            await send({"type": "websocket.accept"})
            try:
                await asyncio.Event().wait()  # reproduz __send_loop aguardando o sentinel da sessão
            finally:
                self.cancelado.set()

    async def executar():
        interno = HandlerFletAntesDoRegistro()
        acionamentos = []
        supervisor = SupervisorConexoes(lambda: acionamentos.append("shutdown"), tolerancia=0.05)
        guarda = GuardaLocal(interno, porta=PORTA, supervisor=supervisor)
        resposta = []

        async def enviar_autorizacao(mensagem):
            resposta.append(mensagem)

        async def sem_corpo():
            return {"type": "http.request", "body": b"", "more_body": False}

        token = guarda.token_inicial_para_url().encode("ascii")
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": token, "headers": [(b"host", HOST.encode())],
                      "client": ("127.0.0.1", 45678), "scheme": "http"},
                     sem_corpo, enviar_autorizacao)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(resposta)}"
        mensagens = iter((
            {"type": "websocket.connect"},
            {"type": "websocket.disconnect", "code": 1001},
        ))

        async def receber():
            await asyncio.sleep(0)
            return next(mensagens)

        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 45678), "scheme": "ws", "query_string": b""}
        await asyncio.wait_for(guarda(scope, receber, lambda _: asyncio.sleep(0)), timeout=0.5)
        assert interno.cancelado.is_set()
        await asyncio.sleep(0.07)
        assert supervisor.conexoes_ativas == 0
        assert acionamentos == ["shutdown"]

    asyncio.run(executar())


def test_register_client_e_desconexao_pos_registro_tem_contagem_unica():
    async def executar():
        recebidos = []
        eventos = []
        finalizou = asyncio.Event()
        class InternoFlet:
            async def __call__(self, scope, receive, send):
                await send({"type": "websocket.accept"})
                try:
                    while True:
                        mensagem = await receive()
                        recebidos.append(mensagem["type"])
                        if mensagem["type"] == "websocket.disconnect":
                            return
                finally:
                    finalizou.set()

        supervisor = SupervisorConexoes(lambda: eventos.append("shutdown"), tolerancia=0.03,
                                         registrar=eventos.append)
        guarda = GuardaLocal(InternoFlet(), porta=PORTA, supervisor=supervisor)
        resposta = []
        async def enviar(m):
            resposta.append(m)
        async def receber_http():
            return {"type": "http.request", "body": b"", "more_body": False}
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": guarda.token_inicial_para_url().encode(),
                      "headers": [(b"host", HOST.encode())], "client": ("127.0.0.1", 50001)},
                     receber_http, enviar)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(resposta)}"
        mensagens = iter((
            {"type": "websocket.connect"},
            {"type": "websocket.receive", "bytes": bytes([0]) + msgpack.packb([1, {}])},
            {"type": "websocket.disconnect", "code": 1000},
        ))
        async def receber_ws():
            await asyncio.sleep(0)
            return next(mensagens)
        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 50001), "scheme": "ws"}
        await guarda(scope, receber_ws, lambda _: asyncio.sleep(0))
        await asyncio.wait_for(finalizou.wait(), 0.1)
        await asyncio.sleep(0.05)
        return supervisor, recebidos, eventos

    supervisor, recebidos, eventos = asyncio.run(executar())
    assert recebidos == ["websocket.connect", "websocket.receive", "websocket.disconnect"]
    assert supervisor.conexoes_ativas == 0
    assert eventos.count("flet_register_client") == 1
    assert eventos.count("websocket_desconectado_registrado") == 1
    assert eventos.count("shutdown") == 1


def test_socket_nao_autorizado_nao_altera_o_supervisor():
    class SupervisorObservavel:
        chamadas = 0
        encerrando = False
        async def conectar(self):
            self.chamadas += 1
            raise AssertionError("socket rejeitado chegou ao supervisor")
    supervisor = SupervisorObservavel()
    interno = Interno()
    guarda = GuardaLocal(interno, porta=PORTA, supervisor=supervisor)
    token = guarda.token_inicial_para_url().encode()
    autorizacao = autorizar(guarda)
    cookie = f"{NOME_COOKIE}={valor_do_cookie(autorizacao)}"
    env = chamar(guarda, tipo="websocket", path="/ws", query=token,
                 origem="http://origem-invalida", cookie=cookie)
    assert status(env) == ("ws-fechado", 1008)
    assert supervisor.chamadas == 0
    assert interno.chamadas == []


def test_handler_registrado_bloqueado_e_cancelado_apos_limite():
    async def executar():
        cancelado = asyncio.Event()
        eventos = []
        class HandlerBloqueado:
            async def __call__(self, scope, receive, send):
                await send({"type": "websocket.accept"})
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelado.set()
        supervisor = SupervisorConexoes(lambda: None, tolerancia=0.01, registrar=eventos.append)
        guarda = GuardaLocal(HandlerBloqueado(), porta=PORTA, supervisor=supervisor,
                             limite_finalizacao_sessao=0.03)
        enviados = []
        async def enviar(m):
            enviados.append(m)
        async def receber_http():
            return {"type": "http.request", "body": b"", "more_body": False}
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": guarda.token_inicial_para_url().encode(),
                      "headers": [(b"host", HOST.encode())], "client": ("127.0.0.1", 50002)},
                     receber_http, enviar)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(enviados)}"
        mensagens = iter((
            {"type": "websocket.connect"},
            {"type": "websocket.receive", "bytes": bytes([0]) + msgpack.packb([1, {}])},
            {"type": "websocket.disconnect", "code": 1006},
        ))
        async def receive():
            await asyncio.sleep(0)
            return next(mensagens)
        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 50002), "scheme": "ws"}
        await asyncio.wait_for(guarda(scope, receive, lambda _: asyncio.sleep(0)), timeout=0.2)
        await asyncio.wait_for(cancelado.wait(), timeout=0.05)
        return eventos
    eventos = asyncio.run(executar())
    assert "flet_register_client" in eventos
    assert "handler_downstream_timeout_registrado" in eventos


def test_cancelamento_do_middleware_remove_socket_e_libera_downstream():
    async def executar():
        downstream_cancelado = asyncio.Event()
        eventos = []
        class Handler:
            async def __call__(self, scope, receive, send):
                await send({"type": "websocket.accept"})
                try:
                    await asyncio.Event().wait()
                finally:
                    downstream_cancelado.set()
        supervisor = SupervisorConexoes(lambda: None, tolerancia=0.01, registrar=eventos.append)
        guarda = GuardaLocal(Handler(), porta=PORTA, supervisor=supervisor)
        enviados = []
        async def enviar(m):
            enviados.append(m)
        async def receber_http():
            return {"type": "http.request", "body": b"", "more_body": False}
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": guarda.token_inicial_para_url().encode(),
                      "headers": [(b"host", HOST.encode())], "client": ("127.0.0.1", 50003)},
                     receber_http, enviar)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(enviados)}"
        conectou = asyncio.Event()
        primeira_mensagem = {"feita": False}
        async def receive():
            if not primeira_mensagem["feita"]:
                primeira_mensagem["feita"] = True
                conectou.set()
                return {"type": "websocket.connect"}
            await asyncio.Event().wait()
        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 50003), "scheme": "ws"}
        tarefa = asyncio.create_task(guarda(scope, receive, lambda _: asyncio.sleep(0)))
        await asyncio.wait_for(conectou.wait(), 0.1)
        await asyncio.sleep(0.01)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        await asyncio.wait_for(downstream_cancelado.wait(), 0.1)
        await asyncio.sleep(0.03)
        return supervisor, eventos
    supervisor, eventos = asyncio.run(executar())
    assert supervisor.conexoes_ativas == 0
    assert eventos.count("supervisor_sem_conexoes") == 1


def test_excecao_do_handler_remove_conexao_sem_decremento_duplicado():
    async def executar():
        eventos = []
        supervisor = SupervisorConexoes(lambda: eventos.append("shutdown"), tolerancia=0.01,
                                         registrar=eventos.append)
        class HandlerComFalha:
            async def __call__(self, scope, receive, send):
                await send({"type": "websocket.accept"})
                raise RuntimeError("falha simulada com dado privado")
        guarda = GuardaLocal(HandlerComFalha(), porta=PORTA, supervisor=supervisor)
        enviados = []
        async def send(m): enviados.append(m)
        async def receive_http(): return {"type": "http.request", "body": b"", "more_body": False}
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": guarda.token_inicial_para_url().encode(),
                      "headers": [(b"host", HOST.encode())], "client": ("127.0.0.1", 50004)},
                     receive_http, send)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(enviados)}"
        async def receive_ws():
            await asyncio.sleep(0)
            return {"type": "websocket.connect"}
        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 50004), "scheme": "ws"}
        with pytest.raises(RuntimeError, match="falha simulada"):
            await guarda(scope, receive_ws, lambda _: asyncio.sleep(0))
        await asyncio.sleep(0.03)
        return supervisor, eventos
    supervisor, eventos = asyncio.run(executar())
    assert supervisor.conexoes_ativas == 0
    assert eventos.count("websocket_desconectado_pre_registro") == 1
    assert eventos.count("shutdown") == 1


def test_erro_receive_abrupto_cancela_handler_e_libera_conexao():
    async def executar():
        cancelado = asyncio.Event()
        eventos = []
        supervisor = SupervisorConexoes(lambda: eventos.append("shutdown"), tolerancia=0.01,
                                         registrar=eventos.append)
        class Handler:
            async def __call__(self, scope, receive, send):
                await send({"type": "websocket.accept"})
                try:
                    while True:
                        await receive()
                finally:
                    cancelado.set()
        guarda = GuardaLocal(Handler(), porta=PORTA, supervisor=supervisor,
                             limite_cancelamento_handler=0.03)
        enviados = []
        async def send(m): enviados.append(m)
        async def receive_http(): return {"type": "http.request", "body": b"", "more_body": False}
        await guarda({"type": "http", "method": "GET", "path": "/autorizar",
                      "query_string": guarda.token_inicial_para_url().encode(),
                      "headers": [(b"host", HOST.encode())], "client": ("127.0.0.1", 50005)},
                     receive_http, send)
        cookie = f"{NOME_COOKIE}={valor_do_cookie(enviados)}"
        mensagens = {"feita": False}
        async def receive_ws():
            await asyncio.sleep(0)
            if not mensagens["feita"]:
                mensagens["feita"] = True
                return {"type": "websocket.connect"}
            raise ConnectionResetError("detalhe que não deve ser registrado")
        scope = {"type": "websocket", "path": "/ws", "method": "GET",
                 "headers": [(b"host", HOST.encode()), (b"origin", ORIGEM.encode()),
                             (b"cookie", cookie.encode())],
                 "client": ("127.0.0.1", 50005), "scheme": "ws"}
        await asyncio.wait_for(guarda(scope, receive_ws, lambda _: asyncio.sleep(0)), timeout=0.2)
        await asyncio.wait_for(cancelado.wait(), 0.1)
        await asyncio.sleep(0.03)
        return supervisor, eventos
    supervisor, eventos = asyncio.run(executar())
    assert supervisor.conexoes_ativas == 0
    assert eventos.count("supervisor_sem_conexoes") == 1
