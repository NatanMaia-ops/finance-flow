"""Interrupção real: o processo filho morre (os._exit, sem rollback nem fechamento) em cada ponto de cada operação.

Prova a propriedade de prefixo: depois de qualquer morte, o banco reabre íntegro e contém exatamente as operações
confirmadas antes dela (nenhuma pela metade); repetir tudo termina no mesmo estado final de uma execução sem falha.

NÃO prova: perda de energia nem falha de disco (os._exit não descarta o cache do sistema operacional).
"""
import subprocess
import sys
from pathlib import Path

import pytest

from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import filho, gerador as g
from tests.conftest import semear

FILHO = Path(filho.__file__)
N_OPS = 3                  # 6 operações de escrita (obrigação + pagamento por rodada)
GANCHOS_POR_OP = 20        # apos_begin, antes_gravar, 15 tabelas (13 do esquema 1 + 2 do esquema 2), antes_commit, apos_commit, apos_testemunha
GANCHOS_ATE_O_COMMIT = GANCHOS_POR_OP - 2   # índice (base 0) do primeiro gancho depois do COMMIT: apos_commit


def _preparar(caminho, relogio):
    with RepositorioSqlite.criar(caminho, data_corte=g.CORTE, relogio=relogio) as r:
        semear(r, g.base())


def _rodar(caminho, k):
    return subprocess.run([sys.executable, "-B", str(FILHO), str(caminho), str(k), str(N_OPS)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


@pytest.fixture(scope="module")
def prefixos(tmp_path_factory):
    """Digest do Ledger depois de 0..2*N_OPS operações, numa execução sem falha."""
    import itertools
    caminho = tmp_path_factory.mktemp("ref") / "ref.sqlite"
    c = itertools.count()
    rel = lambda: f"2026-10-13T12:00:{next(c) % 60:02d}+00:00"  # noqa: E731
    _preparar(caminho, rel)
    out = []
    with RepositorioSqlite.abrir(caminho) as r:
        out.append(digest_ledger(r.carregar().ledger))
        ops = []
        from casa_v2.aplicacao.servicos import ServicoFinanceiro
        svc = ServicoFinanceiro(r)
        original = r.executar

        def espiao(**kw):
            res = original(**kw)
            out.append(digest_ledger(r.carregar().ledger))
            return res
        r.executar = espiao
        filho.operacoes(svc, N_OPS)
    assert len(out) == 1 + 2 * N_OPS and len(set(out)) == len(out)
    return out


PONTOS = list(range(1, 2 * N_OPS * GANCHOS_POR_OP + 1))


@pytest.mark.lento
@pytest.mark.parametrize("k", PONTOS)
def test_morte_em_qualquer_ponto_deixa_so_operacoes_inteiras(tmp_path, relogio, prefixos, k):
    banco = tmp_path / "v2.sqlite"
    _preparar(banco, relogio)
    r1 = _rodar(banco, k)
    assert r1.returncode == 77, r1.stderr[-400:]
    with RepositorioSqlite.abrir(banco) as repo:             # sem autorização: a testemunha tem de aceitar
        rel = repo.verificar_integridade()
        assert rel["integrity_check"] == ["ok"] and rel["foreign_key_violacoes"] == 0
        digest = digest_ledger(repo.carregar().ledger)
        assert digest in prefixos                             # é um prefixo exato das operações
        confirmadas = prefixos.index(digest)
        assert confirmadas == (k - 1) // GANCHOS_POR_OP + (1 if (k - 1) % GANCHOS_POR_OP >= GANCHOS_ATE_O_COMMIT else 0)
    r2 = _rodar(banco, 0)                                     # refaz tudo: o que já valia vira replay
    assert r2.returncode == 0, r2.stderr[-400:]
    with RepositorioSqlite.abrir(banco) as repo:
        assert digest_ledger(repo.carregar().ledger) == prefixos[-1]
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_sem_morte_o_resultado_e_o_final_esperado(tmp_path, relogio, prefixos):
    banco = tmp_path / "v2.sqlite"
    _preparar(banco, relogio)
    assert _rodar(banco, 0).returncode == 0
    with RepositorioSqlite.abrir(banco) as repo:
        assert digest_ledger(repo.carregar().ledger) == prefixos[-1]
