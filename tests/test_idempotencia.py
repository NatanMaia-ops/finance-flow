from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.dominio.domain import ValidationError
from casa_v2.persistencia.repositorio import (
    IdempotenciaConflito, RepositorioError, RepositorioSqlite, RevisaoDesatualizada,
)
from tests.apoio import gerador as g
from tests.conftest import op, semear


def _pedido(svc, n, valor="500.00"):
    return svc.criar_obrigacao(operation_id=op(n), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"),
                               categoria_id=g.uid("cat0"), descricao="Leite", valor_original=Decimal(valor),
                               vencimento=date(2026, 4, 1), condicao="30 dias")


def test_repetir_a_mesma_operacao_devolve_o_mesmo_resultado_sem_duplicar(repo):
    semear(repo, g.base())
    svc = ServicoFinanceiro(repo)
    a = _pedido(svc, 1)
    estado = repo.carregar()
    b = _pedido(svc, 1)
    assert not a.replay and b.replay and a.dados == b.dados and a.revisao == b.revisao
    depois = repo.carregar()
    assert len(depois.ledger.obrigacoes) == 1
    assert (depois.revisao, depois.cabeca) == (estado.revisao, estado.cabeca)


def test_mesmo_operation_id_com_pedido_diferente_e_conflito(repo):
    semear(repo, g.base())
    svc = ServicoFinanceiro(repo)
    _pedido(svc, 1)
    with pytest.raises(IdempotenciaConflito):
        _pedido(svc, 1, valor="501.00")
    assert len(repo.carregar().ledger.obrigacoes) == 1


def test_repeticao_depois_de_reabrir_o_banco(repo, banco):
    semear(repo, g.base())
    _pedido(ServicoFinanceiro(repo), 1)
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:
        b = _pedido(ServicoFinanceiro(r2), 1)
        assert b.replay and len(r2.carregar().ledger.obrigacoes) == 1


def test_recusa_nao_consome_o_operation_id(repo):
    semear(repo, g.base())
    svc = ServicoFinanceiro(repo)
    with pytest.raises(ValidationError):
        _pedido(svc, 1, valor="0.00")
    assert not _pedido(svc, 1, valor="10.00").replay          # mesmo id, pedido novo e válido: aplica


def test_revisao_esperada_desatualizada_e_recusada(repo):
    semear(repo, g.base())
    with pytest.raises(RevisaoDesatualizada):
        repo.executar(operation_id=op(9), tipo="x", request_hash="a" * 64, transformar=lambda l: (l, {}),
                      esperado_revisao=0, esperado_cabeca="a" * 64)


def _marcas(repo, operation_id):
    con = repo._con
    e = repo.carregar()
    return (e.revisao, e.cabeca,
            con.execute("SELECT COUNT(*) FROM operacao_registrada").fetchone()[0],
            con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?", (operation_id,)).fetchone()[0],
            con.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0])


@pytest.mark.parametrize("rev, cab", [
    (1, None), (None, "a" * 64),                                   # incompleta
    (1, ""), (1, "abc"), (1, "A" * 64), (1, "g" * 64), (1, "a" * 63), (1, 5), (1, b"a" * 64),   # cabeca malformada
    (-1, "a" * 64), (True, "a" * 64), (1.0, "a" * 64), ("1", "a" * 64),                         # revisao malformada
])
def test_replay_com_precondicao_incompleta_ou_malformada_e_recusado_sem_escrever(repo, rev, cab):
    """O formato e o pareamento vêm antes da consulta de repetição; a operação original não é tocada."""
    semear(repo, g.base())
    vista = repo.carregar()
    pedido = dict(operation_id=op(9), tipo="x", request_hash="a" * 64, transformar=lambda l: (l, {"v": 1}))
    original = repo.executar(**pedido, esperado_revisao=vista.revisao, esperado_cabeca=vista.cabeca)
    assert not original.replay
    antes = _marcas(repo, op(9))
    assert antes[3] == 1                                            # a operação original está registrada
    with pytest.raises(RepositorioError) as exc:
        repo.executar(**pedido, esperado_revisao=rev, esperado_cabeca=cab)
    assert type(exc.value) is RepositorioError                      # recusa de formato, nao replay nem 'previa velha'
    assert _marcas(repo, op(9)) == antes                            # nenhuma escrita, revisão ou elo novo
    # continua valendo o replay com precondicao valida, ainda que obsoleta (a revisão já avançou)
    obsoleta = repo.executar(**pedido, esperado_revisao=vista.revisao, esperado_cabeca=vista.cabeca)
    assert obsoleta.replay and obsoleta.revisao == original.revisao and obsoleta.dados == original.dados
    assert _marcas(repo, op(9)) == antes


def test_operation_id_invalido_e_recusado(repo):
    with pytest.raises(ValidationError):
        repo.executar(operation_id="nao-e-uuid", tipo="x", request_hash="a" * 64, transformar=lambda l: (l, {}))
