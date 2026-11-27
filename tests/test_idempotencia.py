from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.dominio.domain import ValidationError
from casa_v2.persistencia.repositorio import IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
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
                      esperado_revisao=0)


def test_operation_id_invalido_e_recusado(repo):
    with pytest.raises(ValidationError):
        repo.executar(operation_id="nao-e-uuid", tipo="x", request_hash="a" * 64, transformar=lambda l: (l, {}))
