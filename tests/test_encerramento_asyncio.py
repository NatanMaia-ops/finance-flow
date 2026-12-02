"""A1 (M4.2-E2.1) e E3.1: o encerramento do servidor local não pode ficar preso quando o ``sock.shutdown()`` do transporte Proactor
falha por conexão reiniciada, e a proteção NÃO pode esconder erros que vêm de outro lugar (o callback ``protocol.connection_lost``).

Cada cenário roda em subprocesso isolado, com tempo limite, sobre um transporte Proactor REAL (soquetes locais, nenhum dado). A falha é
injetada: no ``shutdown()`` do soquete e/ou no ``connection_lost`` do protocolo. Só vale no Windows (loop Proactor)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="o defeito está no loop Proactor do Windows")

CENARIO = r"""
import asyncio, json, socket, sys
sys.path.insert(0, sys.argv[3])
modo, caso = sys.argv[1], sys.argv[2]
if modo == "protegido":
    from casa_v2.encerramento import proteger_encerramento_asyncio
    proteger_encerramento_asyncio()

# caso -> (erro do callback connection_lost, erro do shutdown do soquete)
CASOS = {
    "A": (None, None),
    "B": (None, ConnectionResetError(10054, "sd")),
    "C": (ConnectionResetError(10054, "cb"), None),
    "D": (ValueError("cb"), None),
    "E": (ConnectionResetError(10054, "cb"), ConnectionResetError(10054, "sd")),
    "E2": (ValueError("cb"), ConnectionResetError(10054, "sd")),
    "F1": (None, OSError(9, "sd nao relacionado")),
    "F2": (None, None),
}
erro_cb, erro_sd = CASOS[caso]

class SoqueteInstrumentado:
    # soquete real; so o shutdown() levanta o erro injetado (sem depender da temporizacao do RST)
    def __init__(self, real, erro, cont): self._real, self._erro, self._cont = real, erro, cont
    def shutdown(self, *a):
        self._cont["shutdown"] += 1
        if self._erro is not None: raise self._erro
        return self._real.shutdown(*a)
    def __getattr__(self, nome): return getattr(self._real, nome)

async def principal():
    loop = asyncio.get_running_loop()
    excecoes = []
    loop.set_exception_handler(lambda l, ctx: excecoes.append(ctx.get("exception")))
    cont = {"callback": 0, "shutdown": 0}
    estado = {}
    feito = asyncio.Event()
    async def tratar(leitor, escritor):
        t = estado["t"] = escritor.transport
        real_cl = t._protocol.connection_lost
        def cl(exc):
            cont["callback"] += 1
            real_cl(exc)
            if erro_cb is not None: raise erro_cb
        t._protocol.connection_lost = cl
        estado["inst"] = t._sock = SoqueteInstrumentado(t._sock, erro_sd, cont)
        escritor.close()
        for _ in range(50):
            await asyncio.sleep(0.02)
        feito.set()
    servidor = await asyncio.start_server(tratar, "127.0.0.1", 0)
    cli = socket.create_connection(("127.0.0.1", servidor.sockets[0].getsockname()[1]))
    await asyncio.wait_for(feito.wait(), 5)
    t = estado["t"]
    antes = len(excecoes)
    if caso == "F2":
        t._call_connection_lost(None)                     # segunda chamada, transporte ja encerrado: nao pode fazer nada
    servidor.close()
    try:
        await asyncio.wait_for(servidor.wait_closed(), 2)
        espera = "ENCERROU"
    except asyncio.TimeoutError:
        espera = "TRAVOU"
    cli.close()
    print(json.dumps({
        "excecoes": [[type(e).__name__, str(e.args[-1]) if e.args else ""] for e in excecoes],
        "excecoes_na_rechamada": len(excecoes) - antes,
        "callback": cont["callback"], "shutdown": cont["shutdown"],
        "sock_fechado": t._sock is None, "server_desanexado": t._server is None,
        "marcado_encerrado": bool(t._called_connection_lost), "clientes": len(servidor._clients),
        "sock_e_o_instrumentado": type(t._sock).__name__ == "SoqueteInstrumentado",
        "soquete_real_fechado": estado["inst"]._real.fileno() == -1, "espera": espera}))
asyncio.run(principal())
"""


def rodar(modo: str, caso: str) -> dict:
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CENARIO, modo, caso, str(SRC)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-600:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def _limpo(r: dict) -> bool:
    return r["sock_fechado"] and r["soquete_real_fechado"] and r["server_desanexado"] and r["marcado_encerrado"] and r["clientes"] == 0 and r["espera"] == "ENCERROU"


def test_A_encerramento_sem_excecao():
    r = rodar("protegido", "A")
    assert r["excecoes"] == [] and r["callback"] == 1 and _limpo(r)


def test_B_conexao_reiniciada_no_shutdown_e_descartada_e_a_limpeza_e_concluida():
    r = rodar("protegido", "B")
    assert r["excecoes"] == [] and r["callback"] == 1 and r["shutdown"] == 1 and _limpo(r)


def test_C_erro_de_conexao_no_callback_NAO_e_suprimido():
    r = rodar("protegido", "C")
    assert r["excecoes"] == [["ConnectionResetError", "cb"]] and r["callback"] == 1 and _limpo(r)


def test_D_erro_nao_relacionado_no_callback_e_propagado():
    r = rodar("protegido", "D")
    assert r["excecoes"] == [["ValueError", "cb"]] and r["callback"] == 1 and _limpo(r)


def test_E_falha_simultanea_do_callback_e_do_shutdown_preserva_o_erro_do_callback():
    r = rodar("protegido", "E")
    assert r["excecoes"] == [["ConnectionResetError", "cb"]] and r["callback"] == 1 and r["shutdown"] == 1 and _limpo(r)
    r2 = rodar("protegido", "E2")
    assert r2["excecoes"] == [["ValueError", "cb"]] and r2["callback"] == 1 and _limpo(r2)


def test_F_falha_do_shutdown_nao_relacionada_e_propagada_e_o_soquete_original_e_restaurado():
    r = rodar("protegido", "F1")
    assert r["excecoes"] == [["OSError", "sd nao relacionado"]] and r["callback"] == 1
    assert r["sock_e_o_instrumentado"] and not r["sock_fechado"]               # comportamento da stdlib preservado (sem a proteção por baixo)


def test_F_transporte_ja_encerrado_nao_executa_nada_de_novo():
    r = rodar("protegido", "F2")
    assert r["callback"] == 1 and r["excecoes_na_rechamada"] == 0 and _limpo(r)


def test_G_protecao_e_idempotente_e_silenciosa():
    import warnings
    from asyncio import proactor_events
    from casa_v2.encerramento import proteger_encerramento_asyncio
    proteger_encerramento_asyncio()
    aplicado = proactor_events._ProactorBasePipeTransport._call_connection_lost
    with warnings.catch_warnings(record=True) as avisos:
        warnings.simplefilter("always")
        assert proteger_encerramento_asyncio() is False               # repetir não embrulha de novo
    assert not avisos and proactor_events._ProactorBasePipeTransport._call_connection_lost is aplicado


def test_H_controle_sem_a_protecao_o_wait_closed_trava():
    """Documenta o defeito (A1). Se este teste passar a falhar, o Python em uso corrigiu o problema: encerramento.py pode ser removido."""
    r = rodar("original", "B")
    assert r["espera"] == "TRAVOU" and r["clientes"] == 1


def test_controle_sem_a_protecao_o_erro_do_shutdown_esconde_o_do_callback():
    """Documenta por que a proteção não pode envolver a chamada inteira: na stdlib, o erro do shutdown sobrepõe o do callback."""
    r = rodar("original", "E")
    assert r["excecoes"] == [["ConnectionResetError", "sd"]]


def test_ponto_de_entrada_aplica_a_protecao_antes_de_abrir_a_janela(monkeypatch, tmp_path):
    from casa_v2 import main
    ordem = []
    monkeypatch.setattr(main, "proteger_encerramento_asyncio", lambda: ordem.append("protecao"))
    monkeypatch.setattr(main.ft, "run", lambda *a, **k: ordem.append("run"))
    assert main.executar(["--dados", str(tmp_path / "dados-sinteticos")]) == 0
    assert ordem == ["protecao", "run"]


def test_runtime_incompativel_nao_aplica_e_avisa(monkeypatch):
    """Sem o padrão esperado a proteção não é aplicada em silêncio: devolve False e emite RuntimeWarning."""
    import warnings
    from asyncio import proactor_events
    from casa_v2 import encerramento
    classe = proactor_events._ProactorBasePipeTransport

    def estranho(self, exc):                      # versão hipotética sem o padrão esperado (sem shutdown/_detach)
        self._protocol.connection_lost(exc)

    monkeypatch.setattr(classe, "_call_connection_lost", estranho)
    with warnings.catch_warnings(record=True) as avisos:
        warnings.simplefilter("always")
        assert encerramento.proteger_encerramento_asyncio() is False
    assert any(issubclass(a.category, RuntimeWarning) for a in avisos)
    assert classe._call_connection_lost is estranho
