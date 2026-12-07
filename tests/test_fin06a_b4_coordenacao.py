"""Coordenação B4 isolada; nenhum teste promove ou altera a origem."""
import shutil
import msvcrt
import os
import sqlite3
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from casa_v2.persistencia import testemunha
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_origem import verificar_origem
from casa_v2.persistencia.migracao_coordenacao import CoordenacaoB4, CoordenacaoRecusada
from tests.apoio import fixtures_v1 as fx
from casa_v2.persistencia import migracao_coordenacao as mc


def test_l2_entre_processos_e_morte_do_proprietario(tmp_path):
    lock = tmp_path / "instalacao.lock"
    dono = ("import msvcrt,os,sys; f=open(sys.argv[1],'a+b',buffering=0); "
            "f.seek(1<<30); msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1); "
            "print('pronto',flush=True); sys.stdin.readline(); os._exit(23)")
    tentativa = ("import msvcrt,sys; f=open(sys.argv[1],'a+b',buffering=0); f.seek(1<<30); "
                 "\ntry: msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)\n"
                 "except OSError: sys.exit(2)\nsys.exit(0)")
    p = subprocess.Popen([sys.executable, '-B', '-c', dono, str(lock)], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == 'pronto'
        def tentar():
            return subprocess.run([sys.executable, '-B', '-c', tentativa, str(lock)], timeout=10).returncode
        assert tentar() == 2
        p.stdin.write('sair\n')
        p.stdin.flush()
        assert p.wait(timeout=10) == 23
        prazo = time.monotonic() + 5
        while True:
            resultado = tentar()
            if resultado == 0:
                break
            assert resultado == 2 and time.monotonic() < prazo
            time.sleep(0.05)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=10)


@pytest.mark.parametrize("erro", [OSError, KeyboardInterrupt, SystemExit])
def test_falha_aquisicao_libera_recursos(tmp_path, monkeypatch, erro):
    real = mc.os.fsync
    def falhar(_fd):
        raise erro()
    with monkeypatch.context() as m:
        m.setattr(mc.os, "fsync", falhar)
        esperado = CoordenacaoRecusada if erro is OSError else erro
        with pytest.raises(esperado):
            with CoordenacaoB4(tmp_path):
                pass
    assert mc.os.fsync is real
    with CoordenacaoB4(tmp_path):
        pass


@pytest.mark.parametrize("falha", ["busy", "begin"])
def test_l3_falha_fecha_conexao(par, monkeypatch, falha):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    eventos = []
    class Conexao:
        def execute(self, sql):
            eventos.append(sql)
            if sql.startswith("PRAGMA"):
                return self
            raise sqlite3.OperationalError("ocupado")
        def fetchone(self):
            return (1 if falha == "busy" else 0, 0, 0)
        def close(self):
            eventos.append("close")
    with CoordenacaoB4(base) as c:
        monkeypatch.setattr(mc, "verificar_origem", lambda *_: esperado)
        monkeypatch.setattr(mc.sqlite3, "connect", lambda *a, **k: Conexao())
        with pytest.raises(CoordenacaoRecusada):
            c.revalidar_f0(origem, manifesto, esperado)
    assert eventos[-1] == "close"
    assert ("BEGIN EXCLUSIVE" in eventos) == (falha == "begin")


def test_alteracao_de_hash_apos_l3_recusada(par, monkeypatch):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    with CoordenacaoB4(base) as c:
        monkeypatch.setattr(mc, "_sha256", lambda p: "alterado" if p == origem else esperado.sha256_manifesto)
        with pytest.raises(CoordenacaoRecusada, match="mudou durante L3"):
            c.revalidar_f0(origem, manifesto, esperado)


@pytest.fixture
def par(tmp_path):
    banco = fx.fx_historico(tmp_path / "fonte.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backups")
    origem = tmp_path / "dados" / "financeiro.sqlite3"
    origem.parent.mkdir()
    shutil.copyfile(manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo), origem)
    dados = vf.inspecionar_v1(origem).dados
    testemunha.gravar(origem, testemunha.Marco(dados.installation_id, dados.geracao, dados.revisao, dados.cabeca))
    return tmp_path, origem, manifesto


def test_revalidacao_exige_posse_e_preserva_origem(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    antes = origem.read_bytes()
    coordenador = CoordenacaoB4(base)
    with pytest.raises(CoordenacaoRecusada):
        coordenador.revalidar_f0(origem, manifesto, esperado)
    with coordenador:
        assert coordenador.revalidar_f0(origem, manifesto, esperado).origem == esperado
        with pytest.raises(CoordenacaoRecusada, match="L1 ocupado"):
            with CoordenacaoB4(base):
                pass
    with pytest.raises(CoordenacaoRecusada):
        coordenador.revalidar_f0(origem, manifesto, esperado)
    assert origem.read_bytes() == antes


def test_f1_alterado_e_autorizacao_obsoleta_falham_fechado(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    antes = origem.read_bytes()
    manifesto.write_bytes(b"{}")
    with CoordenacaoB4(base) as coordenador:
        with pytest.raises(CoordenacaoRecusada):
            coordenador.revalidar_f0(origem, manifesto, esperado)
    assert origem.read_bytes() == antes


def test_retrato_obsoleto_mesmo_com_arquivos_validos(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    with CoordenacaoB4(base) as coordenador:
        with pytest.raises(CoordenacaoRecusada, match="F0 ou F1 divergiu"):
            coordenador.revalidar_f0(origem, manifesto, replace(esperado, revisao=esperado.revisao + 1))


def test_auxiliar_e_conexao_concorrente_reprovam(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    auxiliar = Path(str(origem) + "-wal")
    auxiliar.write_bytes(b"x")
    with CoordenacaoB4(base) as coordenador:
        with pytest.raises(CoordenacaoRecusada, match="auxiliares"):
            coordenador.revalidar_f0(origem, manifesto, esperado)
    assert auxiliar.read_bytes() == b"x"


def test_l2_ocupado_libera_l1_e_permite_nova_tentativa(par):
    base, origem, manifesto = par
    controle = base / "controle"
    controle.mkdir()
    with (controle / "instalacao.lock").open("a+b") as arquivo:
        arquivo.seek(1 << 30)
        msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            with pytest.raises(CoordenacaoRecusada, match="L2"):
                with CoordenacaoB4(base):
                    pass
        finally:
            arquivo.seek(1 << 30)
            msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
    with CoordenacaoB4(base) as coordenador:
        assert coordenador.revalidar_f0(origem, manifesto, verificar_origem(origem, manifesto))


def test_l3_recusa_conexao_com_transacao_aberta(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    antes = origem.read_bytes()
    outra = sqlite3.connect(origem, isolation_level=None)
    try:
        outra.execute("BEGIN")
        outra.execute("SELECT * FROM meta").fetchone()
        with CoordenacaoB4(base) as coordenador:
            with pytest.raises(CoordenacaoRecusada):
                coordenador.revalidar_f0(origem, manifesto, esperado)
    finally:
        outra.execute("ROLLBACK")
        outra.close()
    assert origem.read_bytes() == antes


def test_segunda_instancia_em_processo_real_recusa(par):
    base, origem, manifesto = par
    codigo = ("from pathlib import Path; from casa_v2.persistencia.migracao_coordenacao "
              "import CoordenacaoB4, CoordenacaoRecusada; import sys; "
              "\ntry:\n with CoordenacaoB4(Path(sys.argv[1])): pass\nexcept CoordenacaoRecusada: sys.exit(2)")
    with CoordenacaoB4(base):
        filho = subprocess.run([sys.executable, "-B", "-c", codigo, str(base)],
                               capture_output=True, timeout=15, check=False,
                               env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")})
    assert filho.returncode == 2, filho.stderr.decode(errors="replace")
    with CoordenacaoB4(base) as coordenador:
        assert coordenador.revalidar_f0(origem, manifesto, verificar_origem(origem, manifesto))


# ---- FIN-06A, passo 3: L1 já detido pelo processo (lançador Web) ----

def _segurar_l1():
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateMutexW(None, False, mc._MUTEX)
    assert h and ctypes.get_last_error() != 183
    return k, h


def _l1_livre():
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateMutexW(None, False, mc._MUTEX)
    livre = ctypes.get_last_error() != 183
    k.CloseHandle(h)
    return livre


def test_l1_do_processo_nao_readquire_nem_libera_o_mutex_do_lancador(par):
    base, origem, manifesto = par
    esperado = verificar_origem(origem, manifesto)
    k, h = _segurar_l1()
    try:
        with pytest.raises(CoordenacaoRecusada, match="L1 ocupado"):      # sem a declaração, o próprio processo é recusado
            with CoordenacaoB4(base):
                pass
        with CoordenacaoB4(base, l1_do_processo=True) as coord:
            assert coord.revalidar_f0(origem, manifesto, esperado).origem == esperado
        assert not _l1_livre()                                             # o lançador continua dono de L1
    finally:
        k.CloseHandle(h)
    assert _l1_livre()


def test_l1_do_processo_continua_exigindo_l2_e_validando_o_argumento(par):
    base, origem, manifesto = par
    with CoordenacaoB4(base, l1_do_processo=True):
        with pytest.raises(CoordenacaoRecusada):                           # L2 ocupada por outra coordenação
            with CoordenacaoB4(base, l1_do_processo=True):
                pass
    for invalido in (1, "sim", None):
        with pytest.raises(ValueError):
            CoordenacaoB4(base, l1_do_processo=invalido)


def test_l1_do_processo_nao_fecha_mutex_alheio_ao_sair(par):
    base, _, _ = par
    assert _l1_livre()
    with CoordenacaoB4(base, l1_do_processo=True):
        pass
    assert _l1_livre()                                                     # nada foi criado nem ficou preso


def test_so_o_lancador_web_declara_posse_de_l1():
    """Guarda da ressalva da revisão: a coordenação não confere a posse de L1; só o lançador Web (que cria o mutex) a declara."""
    import ast
    raiz = Path(__file__).resolve().parents[1]
    repasses = {"l1_do_processo", "_l1_do_processo"}
    origens = [*(raiz / "src").rglob("*.py"), *(raiz / "web_local").rglob("*.py")]
    declaradores = set()
    for arq in origens:
        for no in ast.walk(ast.parse(arq.read_text(encoding="utf-8"))):
            if not isinstance(no, ast.Call):
                continue
            for kw in no.keywords:
                if kw.arg != "l1_do_processo":
                    continue
                v = kw.value
                nome = v.id if isinstance(v, ast.Name) else v.attr if isinstance(v, ast.Attribute) else None
                if nome not in repasses:      # valor próprio (constante ou expressão), não mero repasse
                    declaradores.add(arq.relative_to(raiz).as_posix())
    assert declaradores == {"web_local/iniciar_web.py"}
