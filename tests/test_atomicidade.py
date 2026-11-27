"""Falhas injetadas no mesmo processo, antes e depois do COMMIT (os ganchos nomeiam cada ponto da operação)."""
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.esquema import TABELAS
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import op, semear

ANTES_DO_COMMIT = ["apos_begin", "antes_gravar", *[f"apos_inserir_{t.nome}" for t in TABELAS], "antes_commit"]
DEPOIS_DO_COMMIT = ["apos_commit", "apos_testemunha"]


class Falha(Exception):
    pass


def _pedido(svc, n):
    return svc.criar_obrigacao(operation_id=op(n), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"),
                               categoria_id=g.uid("cat0"), descricao="Leite", valor_original=Decimal("700.00"),
                               vencimento=date(2026, 4, 1), condicao="30 dias")


def _instantaneo(repo):
    e = repo.carregar()
    return e.revisao, e.cabeca, digest_ledger(e.ledger)


def _falhar_em(repo, ponto):
    def gancho(nome):
        if nome == ponto:
            raise Falha(nome)
    repo._gancho = gancho


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_deixa_rastro_e_a_repeticao_aplica_uma_vez(repo, banco, ponto):
    semear(repo, g.base())
    svc = ServicoFinanceiro(repo)
    antes = _instantaneo(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        _pedido(svc, 1)
    assert _instantaneo(repo) == antes
    assert repo.verificar_integridade()["integrity_check"] == ["ok"]
    repo._gancho = lambda nome: None
    r = _pedido(svc, 1)
    assert not r.replay and len(repo.carregar().ledger.obrigacoes) == 1
    assert _pedido(svc, 1).replay


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_operacao_vale_e_a_repeticao_e_replay(repo, banco, ponto):
    semear(repo, g.base())
    svc = ServicoFinanceiro(repo)
    antes = _instantaneo(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        _pedido(svc, 1)
    assert _instantaneo(repo)[0] == antes[0] + 1            # o commit aconteceu apesar da exceção
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:               # abre sem autorização, mesmo com a testemunha atrasada
        r = _pedido(ServicoFinanceiro(r2), 1)
        assert r.replay and len(r2.carregar().ledger.obrigacoes) == 1
        assert r2.verificar_integridade()["foreign_key_violacoes"] == 0


def test_falha_na_validacao_do_dominio_desfaz_tudo(repo):
    semear(repo, g.base())
    antes = _instantaneo(repo)
    svc = ServicoFinanceiro(repo)
    with pytest.raises(Exception):
        svc.registrar_pagamento(operation_id=op(1), obrigacao_id=g.uid("nao-existe"), data=date(2026, 3, 1),
                                conta_id=g.uid("conta0"), meio_id=g.uid("pix"), valor=Decimal("1.00"))
    assert _instantaneo(repo) == antes
