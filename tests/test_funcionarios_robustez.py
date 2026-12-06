"""DEV-01B1: robustez das três escritas de funcionários (cadastro, renomeação, situação).

Reaproveita os ganchos do repositório (como ``test_atomicidade``) e o processo filho com ``os._exit`` (como
``test_interrupcao_processo``). NÃO prova: perda de energia nem falha de disco.
"""
import itertools
import subprocess
import sys
from pathlib import Path

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import filho_funcionarios as filho, gerador as g
from tests.apoio.previa import previa
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em

FILHO = Path(filho.__file__)
GANCHOS_POR_OP = 20        # apos_begin, antes_gravar, 15 tabelas (13 do esquema 1 + 2 do 2), antes_commit, apos_commit, apos_testemunha

ESCRITAS = {
    "cadastro": (lambda svc, fid, vista: svc.cadastrar_funcionario(operation_id=op(9), nome="Bia"),
                 [("Ana", True), ("Bia", True)], "cadastrar_funcionario"),
    "renomear": (lambda svc, fid, vista: svc.renomear_funcionario(operation_id=op(9), funcionario_id=fid,
                                                                nome="Ana Souza", **vista),
                 [("Ana Souza", True)], "renomear_funcionario"),
    "mesmo_nome": (lambda svc, fid, vista: svc.renomear_funcionario(operation_id=op(9), funcionario_id=fid,
                                                                  nome="Ana", **vista),
                   [("Ana", True)], "renomear_funcionario"),
    "situacao": (lambda svc, fid, vista: svc.alterar_situacao_funcionario(operation_id=op(9), funcionario_id=fid,
                                                                        ativo=False, **vista),
                 [("Ana", False)], "alterar_situacao_funcionario"),
}


@pytest.fixture
def svc(repo):
    return ServicoFuncionarios(repo)


def _instantaneo(repo):
    e = repo.carregar()
    return e.revisao, e.cabeca, digest_ledger(e.ledger)


def _auditoria(repo):
    return repo._con.execute("SELECT seq, revisao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, "
                             "hash FROM auditoria ORDER BY seq").fetchall()


def _registradas(repo, operation_id):
    return repo._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?",
                             (operation_id,)).fetchone()[0]


def _situacao(svc):
    return [(f.nome, f.ativo) for f in svc.listar_funcionarios().funcionarios]


def _integro(repo):
    rel = repo.verificar_integridade()
    assert rel["integrity_check"] == ["ok"] and rel["foreign_key_violacoes"] == 0
    assert rel["elos"] == rel["revisao"] + 1             # um elo por revisão, a partir da criação
    return rel


def _com_uma_pessoa(svc):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    return fid, previa(svc)


# ------------------------------------------------------------------ falha antes do COMMIT

@pytest.mark.parametrize("escrita", ESCRITAS)
@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_deixa_rastro_e_a_repeticao_aplica_uma_vez(svc, repo, escrita, ponto):
    fazer, esperado, tipo = ESCRITAS[escrita]
    fid, vista = _com_uma_pessoa(svc)
    rev = vista["esperado_revisao"]
    antes, historico = _instantaneo(repo), _auditoria(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        fazer(svc, fid, vista)
    assert _instantaneo(repo) == antes and _auditoria(repo) == historico and _registradas(repo, op(9)) == 0
    _integro(repo)
    repo._gancho = lambda nome: None
    r = fazer(svc, fid, vista)                              # o operation_id não foi consumido
    assert not r.replay and r.revisao == rev + 1 and _situacao(svc) == esperado
    depois = _auditoria(repo)
    assert depois[:len(historico)] == historico and len(depois) == len(historico) + 1   # histórico preservado
    assert (depois[-1][1], depois[-1][2], depois[-1][3]) == (rev + 1, tipo, op(9))
    assert fazer(svc, fid, vista).replay and _auditoria(repo) == depois
    _integro(repo)


# ------------------------------------------------------------------ falha depois do COMMIT (resultado incerto)

@pytest.mark.parametrize("escrita", ESCRITAS)
@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_operacao_vale_e_repetir_e_seguro(svc, repo, banco, escrita, ponto):
    fazer, esperado, tipo = ESCRITAS[escrita]
    fid, vista = _com_uma_pessoa(svc)
    rev = vista["esperado_revisao"]
    historico = _auditoria(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        fazer(svc, fid, vista)
    repo._gancho = lambda nome: None
    assert repo.carregar().revisao == rev + 1 and _situacao(svc) == esperado        # o commit valeu
    depois = _auditoria(repo)
    assert depois[:len(historico)] == historico and len(depois) == len(historico) + 1
    b = fazer(svc, fid, vista)                              # mesma conexão, revisão esperada já velha: replay
    assert b.replay and b.revisao == rev + 1 and _auditoria(repo) == depois
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:           # e depois de reabrir, sem autorização
        c = fazer(ServicoFuncionarios(r2), fid, vista)
        assert c.replay and _auditoria(r2) == depois and _situacao(ServicoFuncionarios(r2)) == esperado
        _integro(r2)


# ------------------------------------------------------------------ recusas não deixam alteração parcial

@pytest.mark.parametrize("recusa", ["nome_invalido", "inexistente", "situacao_igual", "revisao_velha"])
def test_recusa_de_cada_escrita_nao_escreve_nada(svc, repo, recusa):
    fid, vista = _com_uma_pessoa(svc)
    rev = vista["esperado_revisao"]
    svc.cadastrar_funcionario(operation_id=op(2), nome="Bia")                          # a revisão avança
    antes, historico = _instantaneo(repo), _auditoria(repo)
    atual = previa(svc)
    chamadas = {
        "nome_invalido": lambda: svc.renomear_funcionario(operation_id=op(9), funcionario_id=fid, nome=" ",
                                                          **atual),
        "inexistente": lambda: svc.alterar_situacao_funcionario(operation_id=op(9), funcionario_id=g.uid("x"),
                                                                ativo=False, **atual),
        "situacao_igual": lambda: svc.alterar_situacao_funcionario(operation_id=op(9), funcionario_id=fid,
                                                                   ativo=True, **atual),
        "revisao_velha": lambda: svc.renomear_funcionario(operation_id=op(9), funcionario_id=fid, nome="Z",
                                                          **vista),
    }
    with pytest.raises(Exception):
        chamadas[recusa]()
    assert _instantaneo(repo) == antes and _auditoria(repo) == historico and _registradas(repo, op(9)) == 0
    _integro(repo)


# ------------------------------------------------------------------ interrupção real do processo

def _rodar(caminho, k):
    return subprocess.run([sys.executable, "-B", str(FILHO), str(caminho), str(k)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


def _criar(caminho, relogio):
    RepositorioSqlite.criar(caminho, data_corte=g.CORTE, relogio=relogio).fechar()


@pytest.fixture(scope="module")
def referencia(tmp_path_factory):
    """(digest, tipos da auditoria) depois de 0..4 escritas, numa execução sem falha."""
    caminho = tmp_path_factory.mktemp("ref_func") / "ref.sqlite"
    c = itertools.count()
    rel = lambda: f"2026-10-13T12:00:{next(c) % 60:02d}+00:00"  # noqa: E731
    _criar(caminho, rel)
    out = []
    with RepositorioSqlite.abrir(caminho) as r:
        out.append(digest_ledger(r.carregar().ledger))
        original = r.executar

        def espiao(**kw):
            res = original(**kw)
            out.append(digest_ledger(r.carregar().ledger))
            return res
        r.executar = espiao
        filho.escritas(ServicoFuncionarios(r))
    assert len(out) == 1 + filho.N_ESCRITAS
    assert out[3] == out[4]                                # renomear para o mesmo nome não muda o Ledger
    return out


PONTOS = list(range(1, filho.N_ESCRITAS * GANCHOS_POR_OP + 1))


@pytest.mark.lento
@pytest.mark.parametrize("k", PONTOS)
def test_morte_em_qualquer_ponto_deixa_so_escritas_inteiras_e_a_auditoria_fecha(tmp_path, relogio, referencia, k):
    banco = tmp_path / "v2.sqlite"
    _criar(banco, relogio)
    r1 = _rodar(banco, k)
    assert r1.returncode == 77, r1.stderr[-400:]
    confirmadas = (k - 1) // GANCHOS_POR_OP + (1 if (k - 1) % GANCHOS_POR_OP >= GANCHOS_POR_OP - 2 else 0)
    with RepositorioSqlite.abrir(banco) as repo:
        _integro(repo)
        e = repo.carregar()
        assert e.revisao == confirmadas and digest_ledger(e.ledger) == referencia[confirmadas]
        assert [a[2] for a in _auditoria(repo)] == ["criacao", *filho.TIPOS[:confirmadas]]
    r2 = _rodar(banco, 0)                                  # refaz tudo: o que já valia vira replay
    assert r2.returncode == 0, r2.stderr[-400:]
    with RepositorioSqlite.abrir(banco) as repo:
        _integro(repo)
        e = repo.carregar()
        assert e.revisao == filho.N_ESCRITAS and digest_ledger(e.ledger) == referencia[-1]
        assert [a[2] for a in _auditoria(repo)] == ["criacao", *filho.TIPOS]
        assert repo._con.execute("SELECT COUNT(*) FROM operacao_registrada").fetchone()[0] == filho.N_ESCRITAS


def test_sem_morte_o_resultado_e_o_final_esperado(tmp_path, relogio, referencia):
    banco = tmp_path / "v2.sqlite"
    _criar(banco, relogio)
    assert _rodar(banco, 0).returncode == 0
    with RepositorioSqlite.abrir(banco) as repo:
        assert digest_ledger(repo.carregar().ledger) == referencia[-1]
