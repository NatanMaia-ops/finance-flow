"""Testes do supervisor Web de desenvolvimento (scripts/executar_web.py).

Tres familias, separadas por classe:

- Simulados: Popen e sondagem falsos; nao iniciam processo nem rede.
- Reais com launcher sintetico: subprocessos Python escritos em tmp_path e a
  GuardaLocal real sob uvicorn em 127.0.0.1. Nenhum usa o launcher de producao,
  dados operacionais ou o mutex real; portanto NAO comprovam a homologacao Web real.
- Os que dependem de console (entrega de CTRL_BREAK) pulam com motivo explicito
  quando o sinal nao pode ser entregue; os demais nao dependem de console.

Fidelidade: o launcher sintetico "real" imita o que foi observado no launcher de
producao: ao receber o sinal, encerra o servico e REEMITE o sinal com o handler
padrao (como o uvicorn), o que termina o processo com codigo diferente de zero no
Windows. Saida com codigo 0 so ocorre por saida espontanea, sem sinal.
"""

import io
import json
import math
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time

import pytest

from scripts import executar_web as ex


TOKEN = "T0kenSinteticoDeTeste_" + "x" * 21  # 43 caracteres urlsafe
URL = f"http://127.0.0.1:50123/autorizar?{TOKEN}"
WIN = sys.platform == "win32"


@pytest.fixture(autouse=True)
def lab_em_tmp(tmp_path, monkeypatch):
    original = tempfile.mkdtemp

    monkeypatch.setattr(
        ex.tempfile,
        "mkdtemp",
        lambda prefix="": original(prefix=prefix, dir=tmp_path),
    )


# ----------------------------------------------------------------- launcher falso

_CABECALHO = '''
import json, os, signal, sys, threading
from pathlib import Path

dados = Path(sys.argv[sys.argv.index("--dados") + 1])
(dados.parent / "env.json").write_text(json.dumps({
    "argv": sys.argv[1:],
    "LOCALAPPDATA": os.environ.get("LOCALAPPDATA"),
    "CASA_DO_LEITE_DADOS": os.environ.get("CASA_DO_LEITE_DADOS"),
    "CDL_ENGINE_ROOT": os.environ.get("CDL_ENGINE_ROOT"),
    "PYTHONPATH": os.environ.get("PYTHONPATH"),
    "PYTHONHOME": os.environ.get("PYTHONHOME"),
}))
TOKEN = "%s"
SINAL = signal.SIGBREAK if sys.platform == "win32" else signal.SIGINT
'''

_SERVIDOR = '''
import http.server

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(403)
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", "13")
        self.end_headers()
        self.wfile.write(b"Acesso negado")
    def log_message(self, *a):
        pass

srv = http.server.HTTPServer(("127.0.0.1", 0), H)
srv.timeout = 0.1
porta = srv.server_address[1]
'''

_MODOS = {
    # Imita o launcher real: sai sozinho com o codigo escrito no arquivo "sair"
    # (saida espontanea) e, ao receber o sinal, encerra o servico e reemite o
    # sinal com o handler padrao, como o uvicorn faz.
    "real": _SERVIDOR + '''
parar = False

def tratar(sig, frame):
    global parar
    parar = True

signal.signal(SINAL, tratar)
alvo = dados.parent / "sair"
print("ruido SEGREDO-NO-STDOUT", flush=True)
print(f"http://127.0.0.1:{porta}/autorizar?{TOKEN}", flush=True)
print("mais ruido cookie=SEGREDO", flush=True)
while not parar:
    srv.handle_request()
    if alvo.exists():
        texto = alvo.read_text().strip()
        if texto:
            sys.exit(int(texto))
signal.signal(SINAL, signal.SIG_DFL)
signal.raise_signal(SINAL)
''',
    # Ignora o pedido por sinal e gera um descendente que tambem o ignora e
    # grava o proprio PID: so o fallback forcado pode encerrar a arvore.
    "teimoso": _SERVIDOR + '''
import subprocess
signal.signal(SINAL, signal.SIG_IGN)
neto = subprocess.Popen([sys.executable, "-c",
    "import signal, sys, time\\n"
    "s = signal.SIGBREAK if sys.platform == 'win32' else signal.SIGINT\\n"
    "signal.signal(s, signal.SIG_IGN)\\n"
    "time.sleep(120)\\n"])
(dados.parent / "neto.pid").write_text(str(neto.pid))
print(f"http://127.0.0.1:{porta}/autorizar?{TOKEN}", flush=True)
srv.serve_forever()
''',
    # Imprime a URL e escuta, mas nunca atende: TCP conecta, HTTP nao responde.
    "semservidor": '''
import socket, time
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(8)
print(f"http://127.0.0.1:{s.getsockname()[1]}/autorizar?{TOKEN}", flush=True)
time.sleep(120)
''',
    "silencioso": "import time\nprint('sem url', flush=True)\ntime.sleep(120)\n",
    "morre": "sys.exit(5)\n",
    "mutex": "sys.exit(2)\n",
    "sai3": "sys.exit(3)\n",
    "url_ruim": 'print("http://evil.example:80/autorizar?" + TOKEN, flush=True)\nimport time\ntime.sleep(120)\n',
}


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """Fabrica um launcher falso por modo e o instala no lugar do real."""

    def instalar(modo):
        script = tmp_path / f"launcher_{modo}.py"
        script.write_text(
            (_CABECALHO % TOKEN) + textwrap.dedent(_MODOS[modo]),
            encoding="utf-8",
        )
        monkeypatch.setattr(ex, "LAUNCHER", script)
        return script

    return instalar


class InspecaoFalhou(RuntimeError):
    """A inspecao do processo falhou ou a saida nao foi compreendida.

    Nunca significa "processo inexistente": quem captura isto nao pode concluir
    que o processo morreu.
    """


def _pid_na_saida(pid: int, bruto: bytes, retorno: int) -> bool:
    """Interpreta a saida de `tasklist /FO CSV /NH` sem depender de idioma nem codificacao.

    A saida chega em bytes (o tasklist escreve na pagina OEM, por exemplo cp850, que nao e
    UTF-8 mesmo com PYTHONUTF8=1). Decodifica-se em latin-1, que nunca falha, so para
    separar os campos: o PID e ASCII. Compara-se o campo PID inteiro (coluna 2), nunca por
    substring. Sem linhas CSV, uma saida nao vazia e a mensagem localizada de "nenhuma
    tarefa" (retorno 0); saida vazia ou linha CSV malformada e erro, nao ausencia.
    """
    import csv

    if retorno != 0:
        raise InspecaoFalhou(f"tasklist retornou {retorno}")

    linhas = [
        l for l in bruto.decode("latin-1").splitlines() if l.strip()
    ]

    if not linhas:
        raise InspecaoFalhou("saida vazia do tasklist")

    registros = [l for l in linhas if l.lstrip().startswith('"')]

    if not registros:
        return False  # mensagem localizada de "nenhuma tarefa em execucao"

    encontrado = False

    for linha in registros:
        campos = next(csv.reader([linha]))

        if len(campos) < 2 or not campos[1].isascii() or not campos[1].isdigit():
            raise InspecaoFalhou("linha do tasklist fora do formato")

        if campos[1] == str(pid):
            encontrado = True

    return encontrado


def _viva(pid: int) -> bool:
    """True se o PID existe; False so se o tasklist confirma que nao existe.

    Falha ao executar ou interpretar levanta InspecaoFalhou.
    """
    try:
        resultado = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,  # bytes: sem decodificar com a codificacao do ambiente
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InspecaoFalhou(type(exc).__name__) from None

    return _pid_na_saida(pid, resultado.stdout, resultado.returncode)


def _pedir_saida(sessao, codigo=0):
    """Simula o fechamento pelo menu: o launcher sintetico sai sozinho."""
    (sessao.lab / "sair").write_text(str(codigo))


def _pular_sem_console(sessao):
    if "pedido_cooperativo_falhou" in sessao.avisos_limpeza:
        pytest.skip(
            "console indisponivel: CTRL_BREAK nao pode ser entregue neste ambiente"
        )


# ================================================================= SIMULADOS


class ProcFalso:
    def __init__(self, vivo=True, ao_esperar=None, stdout=None):
        self.pid = 4242
        self.returncode = None if vivo else 0
        self.stdout = stdout or io.StringIO("")
        self.chamadas = []
        self._ao_esperar = ao_esperar or []

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.chamadas.append(("wait", timeout))
        if self._ao_esperar:
            efeito = self._ao_esperar.pop(0)
            if isinstance(efeito, BaseException):
                raise efeito
            self.returncode = efeito
        elif self.returncode is None:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.returncode

    def send_signal(self, sinal):
        self.chamadas.append(("send_signal",))

    def terminate(self):
        self.chamadas.append(("terminate",))

    def kill(self):
        self.chamadas.append(("kill",))
        self.returncode = -9


def _sessao_com(proc, **kw):
    s = ex.SessaoWeb(**kw)
    s._iniciada = True
    s.processo = proc
    return s


def _tempo():
    return subprocess.TimeoutExpired("x", 1)


class TestSimuladosConfiguracao:
    def test_ambiente_isolado(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CDL_ENGINE_ROOT", "x")
        monkeypatch.setenv("PYTHONPATH", "x")
        monkeypatch.setenv("PYTHONHOME", "x")
        lab = tmp_path / "lab"
        lab.mkdir()

        env = ex.ambiente_isolado(lab)

        assert env["CASA_DO_LEITE_DADOS"] == str(lab / "ambiente")
        assert env["LOCALAPPDATA"] == str(lab / "localappdata")
        assert (lab / "ambiente").is_dir() and (lab / "localappdata").is_dir()
        for chave in ("CDL_ENGINE_ROOT", "PYTHONPATH", "PYTHONHOME"):
            assert chave not in env
        assert env["PYTHONDONTWRITEBYTECODE"] == "1"
        # o ambiente do processo atual nao e alterado
        assert ex.os.environ["PYTHONPATH"] == "x"
        assert ex.os.environ.get("LOCALAPPDATA") != str(lab / "localappdata")

    def test_ambiente_nao_reaproveita_pasta_existente(self, tmp_path):
        (tmp_path / "ambiente").mkdir()
        with pytest.raises(FileExistsError):
            ex.ambiente_isolado(tmp_path)

    def test_argumentos_do_launcher(self, monkeypatch):
        capturado = {}

        class P(ProcFalso):
            def __init__(self, comando, **kw):
                super().__init__(stdout=io.StringIO(URL + "\n"))
                capturado["comando"] = comando
                capturado["kw"] = kw

            def poll(self):
                return None

        monkeypatch.setattr(ex.subprocess, "Popen", P)
        monkeypatch.setattr(ex, "sondar_http", lambda *a, **k: True)
        s = ex.SessaoWeb()
        s._ler_saida = lambda: None  # a fila e preenchida abaixo

        s._mensagens.put(URL)
        s.iniciar(timeout=5)

        cmd = capturado["comando"]
        assert cmd[:3] == [sys.executable, "-B", str(ex.LAUNCHER)]
        assert cmd[3:] == [
            "--dados", str(s.dados),
            "--sem-navegador", "--mostrar-url-para-validacao",
        ]
        kw = capturado["kw"]
        assert kw["cwd"] == ex.ROOT
        assert kw["stderr"] == subprocess.STDOUT
        assert kw["env"]["LOCALAPPDATA"] == str(s.lab / "localappdata")
        assert "shell" not in kw
        if WIN:
            assert kw["creationflags"] == subprocess.CREATE_NEW_PROCESS_GROUP
        assert s.porta == 50123
        s.processo.returncode = 0  # permite encerrar sem espera

    # ---- interprete explicito do launcher (EME-04B)

    def _comando_do_launcher(self, monkeypatch, **kw):
        capturado = {}

        class P(ProcFalso):
            def __init__(self, comando, **k):
                super().__init__(stdout=io.StringIO(URL + "\n"))
                capturado["comando"] = comando
                capturado["kw"] = k

            def poll(self):
                return None

        monkeypatch.setattr(ex.subprocess, "Popen", P)
        monkeypatch.setattr(ex, "sondar_http", lambda *a, **k: True)
        s = ex.SessaoWeb(**kw)
        s._ler_saida = lambda: None
        s._mensagens.put(URL)
        s.iniciar(timeout=5)
        s.processo.returncode = 0  # permite encerrar sem espera
        return s, capturado

    def test_interprete_padrao_e_o_do_processo_atual(self, monkeypatch):
        s, cap = self._comando_do_launcher(monkeypatch)

        assert s._interprete is None
        assert cap["comando"][0] == sys.executable

    def test_interprete_explicito_substitui_apenas_o_primeiro_argumento(
        self, monkeypatch, tmp_path
    ):
        py = tmp_path / "outro-python.exe"
        py.write_bytes(b"")

        s, cap = self._comando_do_launcher(monkeypatch, interprete=py)

        cmd = cap["comando"]
        assert cmd[0] == str(py)
        assert cmd[1:3] == ["-B", str(ex.LAUNCHER)]
        assert cmd[3:] == [
            "--dados", str(s.dados),
            "--sem-navegador", "--mostrar-url-para-validacao",
        ]
        assert isinstance(cmd, list) and all(isinstance(a, str) for a in cmd)
        assert "shell" not in cap["kw"]
        assert cap["kw"]["cwd"] == ex.ROOT

    def test_interprete_aceita_texto_e_caminho_com_espacos(
        self, monkeypatch, tmp_path
    ):
        pasta = tmp_path / "pasta com espacos"
        pasta.mkdir()
        py = pasta / "meu python.exe"
        py.write_bytes(b"")

        s, cap = self._comando_do_launcher(monkeypatch, interprete=str(py))

        # um unico elemento da lista, sem aspas nem divisao
        assert cap["comando"][0] == str(py)
        assert cap["comando"].count(str(py)) == 1
        assert len(cap["comando"]) == 7

    def test_interprete_nao_altera_ambiente_nem_relatorio(
        self, monkeypatch, tmp_path
    ):
        py = tmp_path / "py-secreto-no-caminho.exe"
        py.write_bytes(b"")

        s, cap = self._comando_do_launcher(monkeypatch, interprete=py)

        assert cap["kw"]["env"]["LOCALAPPDATA"] == str(s.lab / "localappdata")
        assert "py-secreto-no-caminho" not in repr(s)
        assert "py-secreto-no-caminho" not in json.dumps(s.relatorio())

    @pytest.mark.parametrize("fabrica", [
        pytest.param(lambda p: p / "nao-existe.exe", id="inexistente"),
        pytest.param(lambda p: p, id="diretorio"),
        pytest.param(lambda p: "python.exe", id="relativo"),
        pytest.param(lambda p: "", id="vazio"),
        pytest.param(lambda p: "   ", id="so_espacos"),
        pytest.param(lambda p: str(p / "x") + chr(0), id="byte_nulo"),
        pytest.param(lambda p: 123, id="inteiro"),
        pytest.param(lambda p: True, id="booleano"),
        pytest.param(lambda p: b"python.exe", id="bytes"),
        pytest.param(lambda p: ["python.exe"], id="lista"),
    ])
    def test_interprete_invalido_e_recusado_sem_criar_laboratorio(
        self, fabrica, monkeypatch, tmp_path
    ):
        monkeypatch.setattr(
            ex.tempfile, "mkdtemp",
            lambda **k: pytest.fail("nao deve criar laboratorio"),
        )
        monkeypatch.setattr(
            ex.subprocess, "Popen",
            lambda *a, **k: pytest.fail("nao deve iniciar processo"),
        )

        with pytest.raises(ValueError) as exc:
            ex.SessaoWeb(interprete=fabrica(tmp_path))

        assert str(exc.value) == "Interprete invalido."
        assert str(tmp_path) not in str(exc.value)

    @pytest.mark.parametrize("url", [
        pytest.param(URL, id="porta_50123"),
        pytest.param(f"http://127.0.0.1:1/autorizar?{TOKEN}", id="porta_minima"),
        pytest.param(f"http://127.0.0.1:65535/autorizar?{TOKEN}", id="porta_maxima"),
    ])
    def test_url_valida(self, url):
        assert ex.porta_da_url(url) == int(url.split(":")[2].split("/")[0])

    @pytest.mark.parametrize("url", [
        pytest.param(f"https://127.0.0.1:5000/autorizar?{TOKEN}", id="esquema_https"),
        pytest.param(f"http://localhost:5000/autorizar?{TOKEN}", id="host_localhost"),
        pytest.param(f"http://0.0.0.0:5000/autorizar?{TOKEN}", id="host_zerado"),
        pytest.param(f"http://127.0.0.1.evil.com:5000/autorizar?{TOKEN}", id="host_com_sufixo_externo"),
        pytest.param(f"http://u:p@127.0.0.1:5000/autorizar?{TOKEN}", id="credenciais_na_url"),
        pytest.param(f"http://127.0.0.1/autorizar?{TOKEN}", id="sem_porta"),
        pytest.param(f"http://127.0.0.1:0/autorizar?{TOKEN}", id="porta_zero"),
        pytest.param(f"http://127.0.0.1:99999/autorizar?{TOKEN}", id="porta_acima_do_limite"),
        pytest.param(f"http://127.0.0.1:5000/outra?{TOKEN}", id="caminho_diferente"),
        pytest.param("http://127.0.0.1:5000/autorizar", id="sem_consulta"),
        pytest.param("http://127.0.0.1:5000/autorizar?", id="consulta_vazia"),
        pytest.param("http://127.0.0.1:5000/autorizar?curto", id="token_curto"),
        pytest.param(f"http://127.0.0.1:5000/autorizar?{TOKEN}&x=1", id="parametro_extra"),
        pytest.param(f"http://127.0.0.1:5000/autorizar?{TOKEN}#f", id="fragmento"),
        pytest.param(f"http://127.0.0.1:5000/autorizar;p?{TOKEN}", id="parametro_de_caminho"),
        pytest.param(f"http://127.0.0.1:5000/autorizar?{'é' * 20}", id="token_nao_ascii"),
        pytest.param("", id="vazia"),
        pytest.param("lixo", id="texto_livre"),
    ])
    def test_url_invalida_sem_eco(self, url):
        with pytest.raises(ex.FalhaSupervisor) as exc:
            ex.porta_da_url(url)

        assert exc.value.codigo == "url_invalida"
        assert str(exc.value) == "URL de autorizacao invalida."

    @pytest.mark.parametrize("valor", [
        0, -1, 30.1, 31, math.nan, math.inf, -math.inf, True, "5", None,
    ])
    def test_timeout_de_inicio_invalido(self, valor, monkeypatch):
        monkeypatch.setattr(
            ex.subprocess, "Popen",
            lambda *a, **k: pytest.fail("nao deve iniciar processo"),
        )
        s = ex.SessaoWeb()

        with pytest.raises(ValueError):
            s.iniciar(timeout=valor)

        assert s.processo is None
        assert not s._iniciada  # entrada invalida nao queima a sessao

    @pytest.mark.parametrize("valor", [0, -1, 61, math.nan, math.inf, True])
    def test_timeout_de_encerramento_invalido(self, valor):
        with pytest.raises(ValueError):
            ex.SessaoWeb().encerrar(timeout=valor)

    @pytest.mark.parametrize("campo", ["espera_espontanea", "espera_sinal"])
    @pytest.mark.parametrize("valor", [0, -1, 61, math.nan, True])
    def test_esperas_do_construtor_invalidas(self, campo, valor):
        with pytest.raises(ValueError):
            ex.SessaoWeb(**{campo: valor})


class TestSimuladosProntidao:
    def test_prontidao_exige_http_nao_tcp(self, monkeypatch):
        respostas = iter([False, False, True])
        monkeypatch.setattr(
            ex, "sondar_http", lambda *a, **k: next(respostas)
        )
        s = _sessao_com(ProcFalso())
        s.porta = 5000

        s._aguardar_prontidao(time.monotonic() + 5)

        assert next(respostas, "esgotado") == "esgotado"

    def test_timeout_de_prontidao_e_finito(self, monkeypatch):
        chamadas = []
        monkeypatch.setattr(
            ex, "sondar_http",
            lambda porta, timeout: chamadas.append(timeout) or False,
        )
        s = _sessao_com(ProcFalso())
        s.porta = 5000
        t0 = time.monotonic()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s._aguardar_prontidao(t0 + 0.5)

        assert exc.value.codigo == "timeout_prontidao"
        assert time.monotonic() - t0 < 2
        assert chamadas and all(0 < c <= ex.TIMEOUT_SONDAGEM for c in chamadas)

    def test_processo_morre_durante_prontidao(self, monkeypatch):
        monkeypatch.setattr(ex, "sondar_http", lambda *a, **k: False)
        p = ProcFalso(vivo=False)
        p.returncode = 7
        s = _sessao_com(p)
        s.porta = 5000

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s._aguardar_prontidao(time.monotonic() + 5)

        assert exc.value.codigo == "launcher_encerrou"
        assert "7" in str(exc.value)

    @pytest.mark.parametrize("codigo,esperado", [
        (2, "conflito_instancia"),
        (3, "launcher_encerrou"),   # o 3 nao e traduzido como expiracao de token
        (5, "launcher_encerrou"),
        (0, "launcher_encerrou"),
    ])
    def test_codigo_de_saida_na_fase_de_startup(self, codigo, esperado):
        p = ProcFalso(vivo=False)
        p.returncode = codigo
        s = _sessao_com(p)

        assert s._falha_de_saida("x").codigo == esperado

    def test_timeout_de_autorizacao(self):
        s = _sessao_com(ProcFalso())

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s._aguardar_url(time.monotonic() + 0.3)

        assert exc.value.codigo == "timeout_autorizacao"

    def test_saida_fechada_com_processo_vivo(self):
        s = _sessao_com(ProcFalso())
        s._mensagens.put(None)

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s._aguardar_url(time.monotonic() + 3)

        assert exc.value.codigo == "saida_encerrada"

    def test_espera_auxiliar_do_eof_respeita_o_prazo_restante(self):
        p = ProcFalso()
        s = _sessao_com(p)
        s._mensagens.put(None)
        t0 = time.monotonic()

        with pytest.raises(ex.FalhaSupervisor):
            s._aguardar_url(t0 + 0.3)

        esperas = [c[1] for c in p.chamadas if c[0] == "wait"]
        assert esperas and all(e <= 0.3 for e in esperas)

    def test_leitor_guarda_so_a_primeira_url_e_drena(self):
        p = ProcFalso(stdout=io.StringIO(
            f"{URL}\nruido\nhttp://127.0.0.1:1/outra\n"
        ))
        s = _sessao_com(p)

        s._ler_saida()

        assert s._mensagens.get_nowait() == URL
        assert s._mensagens.get_nowait() is None
        assert s._mensagens.empty()


class TestSimuladosEncerramento:
    """F1, F3, F5: sequencia espontaneo, sinal, forcado, confirmacao."""

    def test_processo_ja_encerrado_nao_recebe_sinal(self):
        p = ProcFalso(vivo=False)
        s = _sessao_com(p)

        assert s.encerrar(timeout=1) == 0
        assert p.chamadas == []
        assert s.modo_encerramento == "espontaneo"
        assert s.saida_limpa is True
        assert s.termino_confirmado
        assert p.stdout.closed

    def test_sinal_nao_e_enviado_dentro_do_prazo_espontaneo(self):
        """Regressao F1: o app que sai sozinho nao recebe sinal."""
        p = ProcFalso(ao_esperar=[0])
        s = _sessao_com(p)

        assert s.encerrar(timeout=3) == 0

        assert p.chamadas == [("wait", 3.0)]  # so a espera espontanea
        assert s.sinal_enviado is False
        assert s.modo_encerramento == "espontaneo"
        assert s.saida_limpa is True

    def test_saida_espontanea_anormal_nao_e_limpa(self):
        p = ProcFalso(ao_esperar=[7])
        s = _sessao_com(p)

        assert s.encerrar(timeout=1) == 7

        assert s.modo_encerramento == "espontaneo"
        assert s.saida_limpa is False
        assert s.relatorio()["codigo_saida"] == 7
        assert s.sinal_enviado is False

    def test_sinal_so_depois_do_prazo_e_com_codigo_diferente_de_zero(self):
        p = ProcFalso(ao_esperar=[_tempo(), 3])
        s = _sessao_com(p, espera_sinal=2)

        assert s.encerrar(timeout=1) == 3

        assert p.chamadas == [
            ("wait", 1.0), ("send_signal",), ("wait", 2.0),
        ]
        assert s.modo_encerramento == "sinal"
        assert s.sinal_enviado and not s.encerramento_forcado
        assert s.saida_limpa is False

    def test_sinal_com_codigo_zero_nao_e_saida_limpa(self):
        p = ProcFalso(ao_esperar=[_tempo(), 0])
        s = _sessao_com(p)

        assert s.encerrar(timeout=1) == 0

        assert s.modo_encerramento == "sinal"
        assert s.saida_limpa is False  # nao prova fechamento financeiro

    def test_imediato_pula_a_espera_espontanea(self):
        p = ProcFalso(ao_esperar=[3])
        s = _sessao_com(p, espera_sinal=2)

        s.encerrar(imediato=True)

        assert p.chamadas == [("send_signal",), ("wait", 2.0)]
        assert s.modo_encerramento == "sinal"

    def test_sinal_ignorado_leva_ao_forcado(self, monkeypatch):
        p = ProcFalso()
        s = _sessao_com(p, espera_sinal=1)
        forcou = []
        monkeypatch.setattr(
            s, "_forcar",
            lambda proc: forcou.append(proc.pid) or setattr(proc, "returncode", -9),
        )

        assert s.encerrar(timeout=1) == -9

        assert forcou == [4242]
        assert s.modo_encerramento == "forcado"
        assert s.sinal_enviado and s.encerramento_forcado
        assert s.saida_limpa is False
        assert s.relatorio()["encerramento_forcado"] is True

    def test_sinal_indisponivel_vai_direto_ao_forcado_sem_esperar_o_sinal(self, monkeypatch):
        """H1: sem console o CTRL_BREAK falha; nao se espera por um sinal que nao saiu."""

        class P(ProcFalso):
            def send_signal(self, sinal):
                raise OSError("sem console")

        p = P()
        s = _sessao_com(p, espera_sinal=30)
        monkeypatch.setattr(
            s, "_forcar", lambda proc: setattr(proc, "returncode", -9)
        )

        assert s.encerrar(timeout=1) == -9

        esperas = [c for c in p.chamadas if c[0] == "wait"]
        assert esperas == [("wait", 1.0)]  # nenhuma espera de 30 s pelo sinal
        assert s.sinal_enviado is False
        assert "pedido_cooperativo_falhou" in s.avisos_limpeza
        assert s.modo_encerramento == "forcado"

    @pytest.mark.skipif(not WIN, reason="ramo do Windows")
    def test_forcado_windows_usa_taskkill_de_arvore_so_do_pid(self, monkeypatch):
        p = ProcFalso()
        s = _sessao_com(p)
        executados = []

        def run(cmd, **kw):
            executados.append(cmd)
            p.returncode = 1

        monkeypatch.setattr(ex.subprocess, "run", run)
        s._forcar(p)

        assert executados == [["taskkill", "/PID", "4242", "/T", "/F"]]
        assert ("kill",) not in p.chamadas

    @pytest.mark.skipif(not WIN, reason="ramo do Windows")
    def test_forcado_windows_cai_para_kill_se_taskkill_falha(self, monkeypatch):
        p = ProcFalso()
        s = _sessao_com(p)

        def run(cmd, **kw):
            raise OSError("sem taskkill")

        monkeypatch.setattr(ex.subprocess, "run", run)
        s._forcar(p)

        assert ("kill",) in p.chamadas
        assert "arvore_nao_encerrada" in s.avisos_limpeza

    def test_processo_que_nao_morre_fica_nao_concluido_e_grava_relatorio(self, monkeypatch):
        p = ProcFalso()
        s = _sessao_com(p, espera_sinal=1)

        def forcar(proc):
            raise ex.FalhaSupervisor("x", "processo_nao_encerrou")

        monkeypatch.setattr(s, "_forcar", forcar)

        with pytest.raises(ex.FalhaSupervisor):
            s.encerrar(timeout=1)

        dados = json.loads(s.relatorio_caminho.read_text())
        assert dados["modo_encerramento"] == "nao_concluido"
        assert dados["termino_confirmado"] is False
        assert dados["falha_encerramento"] == "processo_nao_encerrou"
        assert dados["saida_limpa"] is False
        assert "processo_vivo_na_liberacao" in dados["avisos_limpeza"]
        assert not p.stdout.closed  # processo vivo: nao fecha o pipe

    def test_nova_tentativa_depois_de_falha_nao_devolve_sucesso_silencioso(self, monkeypatch):
        p = ProcFalso()
        s = _sessao_com(p, espera_sinal=1)
        tentativas = []

        def forcar(proc):
            tentativas.append(1)
            if len(tentativas) == 1:
                raise ex.FalhaSupervisor("x", "processo_nao_encerrou")
            proc.returncode = -9

        monkeypatch.setattr(s, "_forcar", forcar)

        with pytest.raises(ex.FalhaSupervisor):
            s.encerrar(timeout=1)

        # segunda chamada: tenta de novo, nao devolve None como se nada tivesse falhado
        assert s.encerrar(imediato=True) == -9
        assert len(tentativas) == 2
        assert s.relatorio()["tentativas_encerramento"] == 2
        assert s.termino_confirmado and s.modo_encerramento == "forcado"
        assert s.relatorio()["falha_encerramento"] is None

        # depois de confirmado, idempotente
        assert s.encerrar() == -9
        assert len(tentativas) == 2

    def test_segunda_falha_continua_levantando(self, monkeypatch):
        s = _sessao_com(ProcFalso(), espera_sinal=1)

        def forcar(proc):
            raise ex.FalhaSupervisor("x", "processo_nao_encerrou")

        monkeypatch.setattr(s, "_forcar", forcar)

        for _ in range(2):
            with pytest.raises(ex.FalhaSupervisor):
                s.encerrar(timeout=1, imediato=True)

        assert s.modo_encerramento == "nao_concluido"

    def test_reutilizacao_nao_depende_da_confirmacao_de_termino(self, monkeypatch):
        s = _sessao_com(ProcFalso(), espera_sinal=1)
        monkeypatch.setattr(
            s, "_forcar",
            lambda proc: (_ for _ in ()).throw(
                ex.FalhaSupervisor("x", "processo_nao_encerrou")
            ),
        )

        with pytest.raises(ex.FalhaSupervisor):
            s.encerrar(timeout=1, imediato=True)

        assert not s.termino_confirmado
        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar()
        assert exc.value.codigo == "reutilizacao"

    def test_falha_ao_fechar_stdout_vira_aviso(self):
        p = ProcFalso(vivo=False)

        class Ruim(io.StringIO):
            falhou = False

            def close(self):
                if not self.falhou:
                    self.falhou = True
                    raise OSError("boom")
                super().close()

        p.stdout = Ruim("")
        s = _sessao_com(p)

        assert s.encerrar(timeout=1) == 0
        assert "fechamento_stdout_falhou" in s.avisos_limpeza

    def test_falha_inesperada_na_liberacao_nao_oculta_o_resultado(self, monkeypatch):
        s = _sessao_com(ProcFalso(vivo=False))

        def ruim(proc):
            raise RuntimeError("inesperado")

        monkeypatch.setattr(s, "_liberar", ruim)

        assert s.encerrar(timeout=1) == 0
        assert "liberacao_falhou" in s.avisos_limpeza

    def test_leitor_vivo_impede_fechar_pipe(self):
        p = ProcFalso(vivo=False)
        s = _sessao_com(p)
        parar = threading.Event()
        s._leitor = threading.Thread(target=parar.wait, daemon=True)
        s._leitor.start()
        try:
            s._liberar(p)
            assert not p.stdout.closed
            assert "leitor_ativo" in s.avisos_limpeza
        finally:
            parar.set()
            s._leitor.join()

    def test_encerrar_sem_processo(self):
        s = ex.SessaoWeb()
        assert s.modo_encerramento is None  # nenhuma tentativa ainda
        assert s.encerrar() is None
        assert s.relatorio_caminho.exists()

        dados = json.loads(s.relatorio_caminho.read_text())
        assert dados["modo_encerramento"] == "nao_criado"
        assert dados["processo_criado"] is False
        assert dados["codigo_saida"] is None
        assert dados["termino_confirmado"] is False
        assert dados["saida_limpa"] is False
        assert dados["pid"] is None

    def test_modo_antes_de_qualquer_tentativa_e_none(self):
        assert _sessao_com(ProcFalso()).modo_encerramento is None

    def test_prazo_maximo_documentado(self):
        s = ex.SessaoWeb(espera_espontanea=1, espera_sinal=2)
        fixo = 2 + 3 * ex.ESPERA_FORCADO + ex.ESPERA_LEITOR

        assert s.prazo_maximo_encerramento() == 1 + fixo
        assert s.prazo_maximo_encerramento(imediato=True) == fixo
        assert ex.SessaoWeb().prazo_maximo_encerramento() == 37

    def test_prazo_maximo_com_timeout_personalizado(self):
        """F6: o timeout passado a encerrar() substitui o da sessao no calculo."""
        s = ex.SessaoWeb(espera_espontanea=15, espera_sinal=5)

        assert s.prazo_maximo_encerramento() == 37                   # padrao da sessao
        assert s.prazo_maximo_encerramento(0.5) == 0.5 + 5 + 15 + 2  # personalizado
        assert s.prazo_maximo_encerramento(30) == 30 + 5 + 15 + 2
        assert s.prazo_maximo_encerramento(0.5, imediato=True) == 5 + 15 + 2  # imediato ignora
        assert s.prazo_maximo_encerramento(timeout=60) == 82         # limite aceito

    @pytest.mark.parametrize("valor", [0, -1, 60.1, 61, math.nan, math.inf, True, "5"])
    def test_prazo_maximo_valida_como_encerrar(self, valor):
        s = ex.SessaoWeb()

        with pytest.raises(ValueError):
            s.prazo_maximo_encerramento(valor)
        with pytest.raises(ValueError):
            s.encerrar(timeout=valor)

    def test_prazo_maximo_de_iniciar_inclui_recuperacao_imediata(self):
        s = ex.SessaoWeb(espera_espontanea=15, espera_sinal=5)

        assert s.prazo_maximo_iniciar() == 20 + (5 + 15 + 2)
        assert s.prazo_maximo_iniciar(1) == 1 + (5 + 15 + 2)
        assert s.prazo_maximo_iniciar(30) == 30 + 22  # limite aceito
        for valor in (0, 31, math.nan, True):
            with pytest.raises(ValueError):
                s.prazo_maximo_iniciar(valor)

    def test_documentacao_do_modulo_bate_com_o_calculo(self):
        s = ex.SessaoWeb()
        doc = ex.__doc__

        assert f"15 + 5 + 15 + 2 = {s.prazo_maximo_encerramento():g}" in doc
        assert f"60 + 5 + 15 + 2 = {s.prazo_maximo_encerramento(60):g}" in doc
        assert "prazo_maximo_iniciar" in doc and "nao_criado" in doc
        assert ex.ESPERA_FORCADO == 5 and ex.ESPERA_LEITOR == 2
        assert ex.ESPERA_ESPONTANEA_PADRAO == 15 and ex.ESPERA_SINAL_PADRAO == 5

    def test_nunca_criado_e_distinto_de_saida_espontanea(self):
        """F3 (simulado): sem processo nao ha saida espontanea, nem codigo, nem termino."""
        s = ex.SessaoWeb()
        s._iniciada = True
        s._falha = "excecao:FileNotFoundError"

        s.encerrar(imediato=True)

        assert s.modo_encerramento == "nao_criado"
        assert s.modo_encerramento in ex.MODOS_ENCERRAMENTO
        assert s.saida_limpa is False
        assert s.termino_confirmado is False
        assert s.sinal_enviado is False and s.encerramento_forcado is False
        assert s.relatorio()["codigo_saida"] is None

        # idempotente e sem mudar de classificacao
        s.encerrar(imediato=True)
        assert s.modo_encerramento == "nao_criado"
        assert s.relatorio()["tentativas_encerramento"] == 1


class TestSimuladosFalhasOcultas:
    def test_falha_de_limpeza_nao_oculta_excecao_original(self, launcher, monkeypatch):
        launcher("morre")

        def ruim(self, timeout=None, *, imediato=False):
            raise OSError("limpeza quebrou")

        monkeypatch.setattr(ex.SessaoWeb, "encerrar", ruim)
        s = ex.SessaoWeb()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "launcher_encerrou"
        assert "limpeza_falhou_na_inicializacao" in s.avisos_limpeza

    def test_startup_falho_encerra_com_pedido_imediato(self, launcher, monkeypatch):
        launcher("morre")
        chamadas = []
        original = ex.SessaoWeb.encerrar

        def espiao(self, timeout=None, *, imediato=False):
            chamadas.append(imediato)
            return original(self, timeout, imediato=imediato)

        monkeypatch.setattr(ex.SessaoWeb, "encerrar", espiao)

        with pytest.raises(ex.FalhaSupervisor):
            ex.SessaoWeb().iniciar(timeout=10)

        assert chamadas == [True]

    def _sessao_com_limpeza_quebrada(self, monkeypatch, chamadas=None):
        s = ex.SessaoWeb()
        monkeypatch.setattr(s, "iniciar", lambda timeout=20: s)

        def encerrar(timeout=None, *, imediato=False):
            if chamadas is not None:
                chamadas.append(imediato)
            raise OSError("limpeza")

        monkeypatch.setattr(s, "encerrar", encerrar)
        return s

    def test_excecao_do_bloco_prevalece_sobre_falha_de_limpeza(self, monkeypatch):
        chamadas = []
        s = self._sessao_com_limpeza_quebrada(monkeypatch, chamadas)

        with pytest.raises(ValueError, match="do bloco"):
            with s:
                raise ValueError("do bloco")

        assert "limpeza_falhou_no_contexto" in s.avisos_limpeza
        assert chamadas == [True]  # excecao no bloco: sem espera espontanea

    def test_saida_normal_do_bloco_concede_a_espera_espontanea(self, monkeypatch):
        chamadas = []
        s = self._sessao_com_limpeza_quebrada(monkeypatch, chamadas)

        with pytest.raises(OSError):
            with s:
                pass

        assert chamadas == [False]

    def test_keyboardinterrupt_na_inicializacao_encerra_e_propaga(self, monkeypatch):
        p = ProcFalso(vivo=False)
        monkeypatch.setattr(ex.subprocess, "Popen", lambda *a, **k: p)

        def interrompe(self, limite):
            raise KeyboardInterrupt

        monkeypatch.setattr(ex.SessaoWeb, "_aguardar_url", interrompe)
        s = ex.SessaoWeb()

        with pytest.raises(KeyboardInterrupt):
            s.iniciar(timeout=5)

        assert s.termino_confirmado
        assert s.relatorio()["falha"] == "excecao:KeyboardInterrupt"


class TestSimuladosRelatorioECredenciais:
    def test_relatorio_tem_so_campos_fixos(self):
        s = _sessao_com(ProcFalso(vivo=False))
        s.porta = 5000
        s.encerrar(timeout=1)

        dados = json.loads(s.relatorio_caminho.read_text())

        assert set(dados) == {
            "versao", "laboratorio", "porta", "pid", "processo_criado", "iniciada",
            "modo_encerramento", "codigo_saida", "sinal_enviado",
            "encerramento_forcado", "termino_confirmado", "saida_limpa",
            "tentativas_encerramento", "falha", "falha_encerramento",
            "avisos_limpeza", "duracoes_s",
        }
        assert dados["porta"] == 5000
        assert dados["laboratorio"] == s.lab.name
        assert dados["modo_encerramento"] in ex.MODOS_ENCERRAMENTO
        assert str(s.lab) not in s.relatorio_caminho.read_text()

    def test_relatorio_rejeita_conteudo_sensivel(self):
        s = _sessao_com(ProcFalso(vivo=False))
        s.avisos_limpeza.append(URL)

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.escrever_relatorio()

        assert exc.value.codigo == "relatorio_sensivel"
        assert not s.relatorio_caminho.exists()

    def test_repr_e_url_nao_vazam(self):
        s = _sessao_com(ProcFalso())
        s._url = URL
        s.porta = 50123

        assert TOKEN not in repr(s)
        assert "autorizar" not in repr(s)
        assert s.url == URL  # acesso explicito continua possivel enquanto viva

    def test_url_indisponivel_apos_encerrar(self):
        s = _sessao_com(ProcFalso(vivo=False))
        s._url = URL
        s.encerrar(timeout=1)

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.url

        assert exc.value.codigo == "autorizacao_indisponivel"


# ================================================================= REAIS
# Subprocessos sinteticos e uvicorn local. Nao usam o launcher de producao.


class TestReaisSondagem:
    def test_tcp_conecta_mas_http_nao_responde_antes_do_servidor(self):
        """Reproduz a falha da sondagem TCP: o socket aceita, o ASGI ainda nao serve."""
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(8)
        porta = s.getsockname()[1]
        try:
            with socket.create_connection(("127.0.0.1", porta), timeout=1):
                pass  # TCP "pronto"

            assert ex.sondar_http(porta, timeout=0.3) is False
        finally:
            s.close()

    def test_porta_fechada(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        porta = s.getsockname()[1]
        s.close()

        assert ex.sondar_http(porta, timeout=0.3) is False

    def test_resposta_de_outro_servidor_nao_conta(self):
        import http.server

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("content-length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            assert ex.sondar_http(srv.server_address[1], timeout=1) is False
        finally:
            srv.shutdown()
            srv.server_close()
            t.join()

    def test_sondagem_nao_consome_token_nem_conta_falha_na_guarda_real(self):
        uvicorn = pytest.importorskip("uvicorn")
        from web_local.guarda import GuardaLocal

        async def interna(scope, receive, send):
            raise AssertionError("a sondagem nao pode chegar a aplicacao")

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(8)
        sock.setblocking(False)
        porta = sock.getsockname()[1]
        guarda = GuardaLocal(interna, porta=porta)
        servidor = uvicorn.Server(uvicorn.Config(
            guarda, host="127.0.0.1", port=porta,
            log_level="critical", access_log=False,
        ))
        t = threading.Thread(
            target=lambda: servidor.run(sockets=[sock]), daemon=True
        )
        t.start()
        try:
            limite = time.monotonic() + 10
            while not ex.sondar_http(porta, 0.5):
                assert time.monotonic() < limite, "guarda nao respondeu"
                time.sleep(0.05)

            for _ in range(10):  # mais que max_falhas (5)
                assert ex.sondar_http(porta, 0.5) is True

            assert guarda._falhas == 0
            assert guarda.autorizou is False
            assert guarda.expirou_sem_uso() is False
            assert guarda._sessao is None
            # o token continua utilizavel por quem o recebeu
            assert guarda.token_inicial_para_url()
        finally:
            servidor.should_exit = True
            t.join(timeout=10)
            sock.close()


class TestInspecaoDeProcesso:
    """Regressao EME-03C.6C: `_viva` nao pode depender de idioma nem de codificacao."""

    PRESENTE = b'"python.exe","1234","Console","1","12.345 K"\r\n'
    # tasklist em portugues, pagina OEM cp850: 0x80 e 0xE5 nao sao UTF-8 valido
    AUSENTE = (
        b"INFORMA\x80\xe5ES: nenhuma tarefa em execu\x87\xc6o correspondente "
        b"aos crit\x82rios\r\nespecificados.\r\n"
    )

    def test_pid_presente(self):
        assert _pid_na_saida(1234, self.PRESENTE, 0) is True

    def test_pid_ausente_com_mensagem_localizada_em_bytes_invalidos_para_utf8(self):
        with pytest.raises(UnicodeDecodeError):
            self.AUSENTE.decode("utf-8")  # a premissa do defeito original

        assert _pid_na_saida(1234, self.AUSENTE, 0) is False

    def test_pid_presente_com_nome_de_imagem_em_bytes_invalidos(self):
        bruto = b'"programa\x80\xe5.exe","1234","Console","1","1 K"\r\n'

        assert _pid_na_saida(1234, bruto, 0) is True

    @pytest.mark.parametrize("procurado,presentes,esperado", [
        (123, ["1234"], False),        # prefixo
        (234, ["1234"], False),        # sufixo
        (12, ["1234", "212"], False),
        (1234, ["1234"], True),
        (7, ["70", "7", "17"], True),
    ])
    def test_comparacao_exata_do_pid(self, procurado, presentes, esperado):
        bruto = "".join(
            f'"x.exe","{p}","Console","1","{procurado} K"\r\n' for p in presentes
        ).encode()

        assert _pid_na_saida(procurado, bruto, 0) is esperado

    def test_numero_em_outra_coluna_nao_conta(self):
        # PID procurado so aparece na coluna de memoria e na de sessao
        bruto = b'"x.exe","999","Console","123","123 K"\r\n'

        assert _pid_na_saida(123, bruto, 0) is False

    def test_idioma_ingles(self):
        bruto = b"INFO: No tasks are running which match the specified criteria.\r\n"

        assert _pid_na_saida(1, bruto, 0) is False

    @pytest.mark.parametrize("retorno", [1, 2, 255, -1])
    def test_retorno_diferente_de_zero_e_falha_nao_ausencia(self, retorno):
        with pytest.raises(InspecaoFalhou):
            _pid_na_saida(1234, self.AUSENTE, retorno)

    @pytest.mark.parametrize("bruto", [
        b"",
        b"\r\n\r\n",
        b'"so_um_campo"\r\n',
        b'"x.exe","abc","Console","1","1 K"\r\n',
        b'"x.exe","","Console","1","1 K"\r\n',
        b'"x.exe","12\xe5","Console","1","1 K"\r\n',
    ])
    def test_saida_inesperada_ou_indisponivel_e_falha_nao_ausencia(self, bruto):
        with pytest.raises(InspecaoFalhou):
            _pid_na_saida(1234, bruto, 0)

    def test_falha_de_execucao_do_tasklist_nao_vira_processo_inexistente(self, monkeypatch):
        def sem_tasklist(*a, **k):
            raise FileNotFoundError("tasklist")

        monkeypatch.setattr(subprocess, "run", sem_tasklist)

        with pytest.raises(InspecaoFalhou):
            _viva(1234)

    def test_tempo_esgotado_do_tasklist_nao_vira_processo_inexistente(self, monkeypatch):
        def lento(*a, **k):
            raise subprocess.TimeoutExpired("tasklist", 30)

        monkeypatch.setattr(subprocess, "run", lento)

        with pytest.raises(InspecaoFalhou):
            _viva(1234)

    def test_viva_captura_bytes_com_prazo(self, monkeypatch):
        capturado = {}

        def falso(cmd, **kw):
            capturado.update(kw, cmd=cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=self.PRESENTE, stderr=b"")

        monkeypatch.setattr(subprocess, "run", falso)

        assert _viva(1234) is True
        assert capturado["capture_output"] is True
        assert "text" not in capturado and "encoding" not in capturado
        assert capturado["timeout"] > 0
        assert capturado["cmd"][:3] == ["tasklist", "/FI", "PID eq 1234"]

    @pytest.mark.skipif(not WIN, reason="tasklist do Windows")
    def test_real_processo_vivo_e_depois_encerrado_sao_distinguidos(self):
        """Preserva a deteccao de orfaos: processo real, depois de morto, volta False."""
        filho = subprocess.Popen(
            [sys.executable, "-B", "-c", "import time; time.sleep(60)"]
        )
        try:
            assert _viva(filho.pid) is True
        finally:
            filho.kill()
            filho.wait(timeout=10)

        assert _viva(filho.pid) is False

    @pytest.fixture
    def pid_morto(self):
        """PID de um processo sintetico que existiu e foi encerrado (pertence ao teste)."""
        filho = subprocess.Popen(
            [sys.executable, "-B", "-c", "import time; time.sleep(60)"]
        )
        filho.kill()
        filho.wait(timeout=10)
        return filho.pid

    @pytest.mark.skipif(not WIN, reason="tasklist do Windows")
    def test_real_pid_sem_processo_nao_depende_da_codificacao(self, pid_morto):
        """A mensagem localizada do tasklist (OEM) nao pode quebrar a leitura."""
        assert _viva(pid_morto) is False

    @pytest.mark.skipif(not WIN, reason="tasklist do Windows")
    def test_real_em_modo_utf8_do_interpretador(self, pid_morto):
        """A mesma consulta real em um interpretador com -X utf8, como no validador."""
        codigo = "\n".join([
            "import sys",
            "from tests.test_devtools_executar_web import _viva",
            "assert sys.flags.utf8_mode == 1",
            f"print(_viva({pid_morto}))",
        ])
        saida = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", codigo],
            capture_output=True, timeout=60, cwd=ex.ROOT,
            env={**__import__("os").environ, "PYTHONPATH": str(ex.ROOT)},
        )

        assert saida.returncode == 0, saida.stderr[-300:]
        assert saida.stdout.strip() == b"False"

    def test_pid_fora_do_intervalo_do_tasklist_e_falha_nao_ausencia(self):
        """O tasklist recusa PIDs invalidos com codigo 1: isso nao e 'processo inexistente'."""
        if not WIN:
            pytest.skip("tasklist do Windows")

        with pytest.raises(InspecaoFalhou):
            _viva(4_000_000_000)


class TestReaisEncerramentoSemConsole:
    """Nao dependem de console: nada aqui exige a entrega de CTRL_BREAK."""

    def test_saida_espontanea_codigo_zero_sem_sinal(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=10)

        with s:
            assert s.porta and s.processo.poll() is None
            assert s.url.endswith(TOKEN)
            assert ex.sondar_http(s.porta, 1) is True
            pid = s.processo.pid
            _pedir_saida(s, 0)

        assert s.processo.returncode == 0
        assert s.modo_encerramento == "espontaneo"
        assert s.sinal_enviado is False
        assert s.encerramento_forcado is False
        assert s.saida_limpa is True
        assert s.termino_confirmado
        assert s.avisos_limpeza == []
        if WIN:
            assert not _viva(pid)

    def test_saida_anormal_sem_intervencao_nao_e_limpa(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=10)

        with s:
            _pedir_saida(s, 7)

        assert s.processo.returncode == 7
        assert s.modo_encerramento == "espontaneo"
        assert s.sinal_enviado is False
        assert s.saida_limpa is False
        assert json.loads(s.relatorio_caminho.read_text())["codigo_saida"] == 7

    def test_sinal_nao_e_enviado_enquanto_o_processo_sai_dentro_do_prazo(self, launcher, monkeypatch):
        """Regressao F1 com subprocesso real: o app fecha sozinho depois de 0,8 s."""
        launcher("real")
        enviados = []
        original = ex.SessaoWeb._solicitar_encerramento
        monkeypatch.setattr(
            ex.SessaoWeb, "_solicitar_encerramento",
            lambda self, p: enviados.append(1) or original(self, p),
        )
        s = ex.SessaoWeb()
        s.iniciar(timeout=15)
        threading.Timer(0.8, _pedir_saida, args=(s, 0)).start()
        t0 = time.monotonic()

        s.encerrar(timeout=10)

        assert enviados == []
        assert s.sinal_enviado is False
        assert s.modo_encerramento == "espontaneo"
        assert 0.5 < time.monotonic() - t0 < 8

    def test_mecanismo_de_sinal_indisponivel_cai_no_forcado(self, launcher, monkeypatch):
        """H1 com processo real: send_signal falha (como sem console)."""
        launcher("real")

        def sem_console(self, sinal):
            raise OSError("sem console")

        monkeypatch.setattr(subprocess.Popen, "send_signal", sem_console)
        s = ex.SessaoWeb(espera_sinal=20)
        s.iniciar(timeout=15)
        t0 = time.monotonic()

        s.encerrar(imediato=True)

        assert time.monotonic() - t0 < 15  # nao esperou os 20 s do sinal
        assert s.sinal_enviado is False
        assert "pedido_cooperativo_falhou" in s.avisos_limpeza
        assert s.modo_encerramento == "forcado"
        assert s.processo.poll() is not None
        assert s.saida_limpa is False

    @pytest.mark.skipif(not WIN, reason="usa tasklist/taskkill do Windows")
    def test_fallback_encerra_a_arvore_e_o_descendente_sobrevivia_ao_pedido(self, launcher, monkeypatch):
        launcher("teimoso")
        s = ex.SessaoWeb(espera_espontanea=1, espera_sinal=1)
        s.iniciar(timeout=15)
        neto = int((s.lab / "neto.pid").read_text())
        no_inicio_do_fallback = {}
        original = ex.SessaoWeb._forcar

        def espiao(self, processo):
            # Antes do taskkill: raiz e descendente ainda vivos, apesar do pedido.
            no_inicio_do_fallback["raiz"] = processo.poll() is None
            no_inicio_do_fallback["neto"] = _viva(neto)
            return original(self, processo)

        monkeypatch.setattr(ex.SessaoWeb, "_forcar", espiao)
        t0 = time.monotonic()
        try:
            s.encerrar()

            assert no_inicio_do_fallback == {"raiz": True, "neto": True}
            assert s.modo_encerramento == "forcado"
            assert s.encerramento_forcado is True
            assert s.processo.poll() is not None
            time.sleep(0.3)
            assert not _viva(neto), "descendente do laboratorio ficou orfao"
            assert time.monotonic() - t0 <= s.prazo_maximo_encerramento()
            assert json.loads(s.relatorio_caminho.read_text())["modo_encerramento"] == "forcado"
        finally:
            # Se o teste falhou antes do fallback, a raiz teimosa ainda estaria viva.
            if not s.termino_confirmado:
                try:
                    s.encerrar(imediato=True)
                except Exception:
                    pass

            # Limpeza so do PID gravado pelo proprio descendente do laboratorio, e so
            # com a existencia confirmada: falha de inspecao nao autoriza matar um PID
            # que pode ter sido reaproveitado.
            try:
                neto_vivo = _viva(neto)
            except InspecaoFalhou:
                neto_vivo = False

            if neto_vivo:
                subprocess.run(
                    ["taskkill", "/PID", str(neto), "/F"],
                    capture_output=True,
                )


class TestReaisSinalDependenteDeConsole:
    """Pulam, com motivo explicito, se o CTRL_BREAK nao puder ser entregue."""

    def test_sinal_termina_com_codigo_nao_zero_e_nao_e_limpo(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_sinal=10)
        s.iniciar(timeout=15)

        s.encerrar(imediato=True)

        _pular_sem_console(s)
        assert s.sinal_enviado is True
        assert s.modo_encerramento == "sinal"
        assert s.encerramento_forcado is False
        assert s.processo.returncode != 0  # o servico reemite o sinal, como o uvicorn
        if WIN:
            assert s.processo.returncode == 3
        assert s.saida_limpa is False

    def test_excecao_no_bloco_encerra_o_processo_de_imediato(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=30, espera_sinal=10)
        t0 = time.monotonic()

        with pytest.raises(RuntimeError, match="no bloco"):
            with s:
                raise RuntimeError("no bloco")

        assert time.monotonic() - t0 < 25  # nao concedeu os 30 s espontaneos
        assert s.processo.poll() is not None
        assert s.processo.stdout.closed
        assert not s._leitor.is_alive()
        assert s.modo_encerramento == (
            "forcado" if "pedido_cooperativo_falhou" in s.avisos_limpeza else "sinal"
        )


class TestReaisSupervisor:
    def test_isolamento_do_processo_filho(self, launcher, monkeypatch):
        launcher("real")
        monkeypatch.setenv("CDL_ENGINE_ROOT", "SEGREDO")
        monkeypatch.setenv("PYTHONPATH", "SEGREDO")
        s = ex.SessaoWeb(espera_espontanea=10)

        with s:
            _pedir_saida(s)

        env = json.loads((s.lab / "env.json").read_text())
        assert env["LOCALAPPDATA"] == str(s.lab / "localappdata")
        assert env["CASA_DO_LEITE_DADOS"] == str(s.dados)
        assert env["CDL_ENGINE_ROOT"] is None
        assert env["PYTHONPATH"] is None
        assert env["argv"] == [
            "--dados", str(s.dados), "--sem-navegador",
            "--mostrar-url-para-validacao",
        ]

    def test_processo_morre_antes_da_url(self, launcher):
        launcher("morre")
        s = ex.SessaoWeb()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "launcher_encerrou"
        assert "5" in str(exc.value)
        assert s.processo.poll() is not None
        assert s.processo.stdout.closed
        assert s._leitor is not None and not s._leitor.is_alive()
        relatorio = json.loads(s.relatorio_caminho.read_text())
        assert relatorio["falha"] == "launcher_encerrou"
        assert relatorio["modo_encerramento"] == "espontaneo"
        assert relatorio["sinal_enviado"] is False
        assert relatorio["saida_limpa"] is False

    def test_codigo_3_no_startup_nao_vira_expiracao_de_token(self, launcher):
        launcher("sai3")
        s = ex.SessaoWeb()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "launcher_encerrou"
        assert "codigo 3" in str(exc.value)
        assert s.relatorio()["codigo_saida"] == 3
        assert s.saida_limpa is False

    def test_falha_do_popen_real_nao_e_saida_espontanea(self, tmp_path, monkeypatch):
        """F3: o executavel nao existe, o Popen real falha; nenhum processo e criado."""
        monkeypatch.setattr(ex.sys, "executable", str(tmp_path / "inexistente.exe"))
        s = ex.SessaoWeb()

        with pytest.raises(OSError):
            s.iniciar(timeout=5)

        assert s.processo is None
        assert s.modo_encerramento == "nao_criado"
        assert s.saida_limpa is False
        assert s.sinal_enviado is False and s.encerramento_forcado is False
        relatorio = json.loads(s.relatorio_caminho.read_text())
        assert relatorio["processo_criado"] is False
        assert relatorio["pid"] is None
        assert relatorio["codigo_saida"] is None
        assert relatorio["termino_confirmado"] is False
        assert relatorio["modo_encerramento"] == "nao_criado"
        assert relatorio["saida_limpa"] is False
        assert relatorio["falha"].startswith("excecao:")
        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=5)
        assert exc.value.codigo == "reutilizacao"

    def test_falha_ao_criar_o_ambiente_nao_e_saida_espontanea(self, launcher, monkeypatch):
        launcher("real")

        def quebra(lab):
            raise FileExistsError("ambiente")

        monkeypatch.setattr(ex, "ambiente_isolado", quebra)
        s = ex.SessaoWeb()

        with pytest.raises(FileExistsError):
            s.iniciar(timeout=5)

        assert s.processo is None
        assert s.modo_encerramento == "nao_criado"
        assert s.saida_limpa is False
        assert s.relatorio()["falha"] == "excecao:FileExistsError"

    def test_timeout_personalizado_do_encerrar_respeita_o_prazo_calculado(self, launcher):
        """F6 com processo real: a sessao tem espera 10, a chamada usa 0,7."""
        launcher("teimoso")
        s = ex.SessaoWeb(espera_espontanea=10, espera_sinal=1)
        s.iniciar(timeout=15)
        limite = s.prazo_maximo_encerramento(0.7)
        t0 = time.monotonic()

        s.encerrar(timeout=0.7)
        gasto = time.monotonic() - t0

        assert 0.6 <= gasto <= limite
        assert gasto < s.prazo_maximo_encerramento()  # nao usou os 10 s da sessao
        assert s.modo_encerramento == "forcado"
        assert s.termino_confirmado

    def test_recuperacao_imediata_respeita_o_prazo_de_iniciar(self, launcher):
        launcher("semservidor")
        s = ex.SessaoWeb(espera_sinal=3)
        t0 = time.monotonic()

        with pytest.raises(ex.FalhaSupervisor):
            s.iniciar(timeout=1)

        assert time.monotonic() - t0 <= s.prazo_maximo_iniciar(1)
        assert s.relatorio()["tentativas_encerramento"] == 1

    def test_conflito_de_mutex_e_reportado(self, launcher):
        launcher("mutex")
        s = ex.SessaoWeb()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "conflito_instancia"
        assert s.encerramento_forcado is False
        assert s.sinal_enviado is False

    def test_timeout_de_autorizacao_real(self, launcher):
        launcher("silencioso")
        s = ex.SessaoWeb(espera_sinal=3)
        t0 = time.monotonic()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=1)

        assert exc.value.codigo == "timeout_autorizacao"
        assert time.monotonic() - t0 < 1 + s.prazo_maximo_encerramento(imediato=True)
        assert s.processo.poll() is not None
        assert s.termino_confirmado

    def test_timeout_de_prontidao_real_com_tcp_aberto(self, launcher):
        launcher("semservidor")
        s = ex.SessaoWeb(espera_sinal=3)
        t0 = time.monotonic()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=2)

        assert exc.value.codigo == "timeout_prontidao"
        assert time.monotonic() - t0 < 2 + s.prazo_maximo_encerramento(imediato=True)
        assert s.processo.poll() is not None
        with pytest.raises(ex.FalhaSupervisor):
            s.url

    def test_url_fora_do_contrato_e_rejeitada_sem_eco(self, launcher):
        launcher("url_ruim")
        s = ex.SessaoWeb(espera_sinal=3)

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "url_invalida"
        assert "evil" not in str(exc.value) and TOKEN not in str(exc.value)
        assert s.processo.poll() is not None

    def test_recursos_liberados(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=10)
        s.iniciar(timeout=15)
        leitor = s._leitor
        _pedir_saida(s)

        s.encerrar()

        assert s.processo.stdout.closed
        assert not leitor.is_alive()
        assert s.processo.poll() == 0

    def test_sessao_encerrada_nao_e_reutilizavel(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=10)
        s.iniciar(timeout=15)
        _pedir_saida(s)
        s.encerrar()

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar()
        assert exc.value.codigo == "reutilizacao"

        with pytest.raises(ex.FalhaSupervisor):
            s.url

        with pytest.raises(ex.FalhaSupervisor):
            s.__enter__()

        assert s.encerrar() == 0  # idempotente
        assert s.relatorio()["tentativas_encerramento"] == 1
        assert s.processo.poll() == 0

    def test_sessao_que_falhou_nao_e_reutilizavel(self, launcher):
        launcher("morre")
        s = ex.SessaoWeb()

        with pytest.raises(ex.FalhaSupervisor):
            s.iniciar(timeout=10)

        with pytest.raises(ex.FalhaSupervisor) as exc:
            s.iniciar(timeout=10)

        assert exc.value.codigo == "reutilizacao"

    def test_relatorio_e_saida_sem_credenciais(self, launcher):
        launcher("real")
        s = ex.SessaoWeb(espera_espontanea=10)

        with s:
            _pedir_saida(s)

        texto = s.relatorio_caminho.read_text()
        for proibido in (TOKEN, "SEGREDO", "://", "autorizar", "cookie"):
            assert proibido not in texto
        assert not list(s.lab.glob("*.log"))
        assert not list(s.lab.glob("*.tmp"))


class TestReaisPrincipal:
    @pytest.fixture
    def sessao_rapida(self, monkeypatch):
        """principal() cria SessaoWeb(); aqui com esperas curtas para nao alongar o teste."""
        original = ex.SessaoWeb
        monkeypatch.setattr(
            ex, "SessaoWeb", lambda: original(espera_espontanea=2, espera_sinal=2)
        )
        return original

    def test_principal_saida_espontanea_nao_imprime_credenciais(
        self, launcher, monkeypatch, capsys, sessao_rapida
    ):
        launcher("real")
        abertas = []
        monkeypatch.setattr(ex.webbrowser, "open", lambda u: abertas.append(u) or True)

        def aguardar(self, timeout=None):
            _pedir_saida(self, 0)  # operador fecha o app pelo menu
            return self.processo.wait(timeout=15)

        monkeypatch.setattr(sessao_rapida, "aguardar", aguardar)

        codigo = ex.principal(["--timeout", "15"])
        saida = capsys.readouterr().out

        assert codigo == 0
        assert "WEB_STARTUP: PASS" in saida
        assert "ENCERRAMENTO_MODO: espontaneo" in saida
        assert "ENCERRAMENTO_FORCADO: NAO" in saida
        assert "SAIDA_LIMPA: SIM" in saida
        assert "WEB_EXIT_CODE: 0" in saida
        assert "RELATORIO:" in saida
        for proibido in (TOKEN, "SEGREDO", "://", "autorizar"):
            assert proibido not in saida
        assert len(abertas) == 1 and abertas[0].endswith(TOKEN)

    def test_principal_popen_falho_informa_nao_criado(
        self, tmp_path, monkeypatch, capsys, sessao_rapida
    ):
        monkeypatch.setattr(ex.sys, "executable", str(tmp_path / "inexistente.exe"))

        codigo = ex.principal(["--timeout", "5"])
        saida = capsys.readouterr().out

        assert codigo == 1
        assert "ENCERRAMENTO_MODO: nao_criado" in saida
        assert "SAIDA_LIMPA: NAO" in saida
        assert "WEB_STARTUP" not in saida

    def test_principal_falha_controlada(self, launcher, capsys, sessao_rapida):
        launcher("morre")

        codigo = ex.principal(["--timeout", "10"])
        saida = capsys.readouterr().out

        assert codigo == 1
        assert "SUPERVISOR_ERROR:" in saida
        assert "WEB_STARTUP" not in saida
        assert "SAIDA_LIMPA: NAO" in saida

    def test_principal_ctrl_c_nao_e_saida_limpa(
        self, launcher, monkeypatch, capsys, sessao_rapida
    ):
        launcher("real")
        monkeypatch.setattr(ex.webbrowser, "open", lambda u: True)

        def interrompe(self, timeout=None):
            raise KeyboardInterrupt

        monkeypatch.setattr(sessao_rapida, "aguardar", interrompe)

        codigo = ex.principal(["--timeout", "15"])
        saida = capsys.readouterr().out

        assert "SAIDA_LIMPA: NAO" in saida
        if "ENCERRAMENTO_MODO: forcado" in saida:
            assert codigo == 1
        else:
            assert "ENCERRAMENTO_MODO: sinal" in saida
            assert codigo == 130

    def test_principal_forcado_retorna_erro(
        self, launcher, monkeypatch, capsys, sessao_rapida
    ):
        launcher("teimoso")
        monkeypatch.setattr(ex.webbrowser, "open", lambda u: True)
        monkeypatch.setattr(
            sessao_rapida, "aguardar", lambda self, timeout=None: 0
        )

        codigo = ex.principal(["--timeout", "15"])
        saida = capsys.readouterr().out

        assert codigo == 1
        assert "ENCERRAMENTO_FORCADO: SIM" in saida
        assert "ENCERRAMENTO_MODO: forcado" in saida

    @pytest.mark.parametrize("valor", ["0", "-1", "31", "nan", "abc"])
    def test_timeout_invalido_na_linha_de_comando(self, valor):
        with pytest.raises(SystemExit) as exc:
            ex.principal(["--timeout", valor])

        assert exc.value.code == 2
