from datetime import date, datetime
from decimal import Decimal

import pytest

from casa_v2.persistencia import esquema
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.mapeamento import MapeamentoError, para_celula
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import semear


def test_ledger_volta_identico_depois_de_fechar_e_reabrir(repo, banco):
    original = g.com_obrigacoes(300)
    semear(repo, original)
    antes = repo.carregar()
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:
        depois = r2.carregar()
    assert depois.ledger == original                       # igualdade campo a campo, na mesma ordem
    assert digest_ledger(depois.ledger) == digest_ledger(original)
    assert (depois.revisao, depois.cabeca) == (antes.revisao, antes.cabeca)


def test_dinheiro_volta_como_decimal_com_duas_casas(repo):
    semear(repo, g.com_obrigacoes(20))
    for o in repo.carregar().ledger.obrigacoes:
        assert isinstance(o.valor_original, Decimal) and o.valor_original.as_tuple().exponent == -2


def test_ordem_do_ledger_e_preservada(repo):
    led = g.com_obrigacoes(30)
    inv = type(led)(**{**led.__dict__, "obrigacoes": tuple(reversed(led.obrigacoes)), "pagamentos": ()})
    semear(repo, inv)
    assert [o.id for o in repo.carregar().ledger.obrigacoes] == [o.id for o in inv.obrigacoes]


def _col(tabela, nome):
    return next(c for c in esquema.POR_NOME[tabela].colunas if c.nome == nome)


@pytest.mark.parametrize("tabela,coluna,valor", [
    ("obrigacao", "valor_original", 1.5), ("obrigacao", "valor_original", Decimal("1.234")),
    ("obrigacao", "valor_original", Decimal("NaN")), ("obrigacao", "valor_original", "10.00"),
    ("obrigacao", "data_origem", datetime(2026, 1, 1)), ("obrigacao", "data_origem", "2026-01-01"),
    ("fornecedor", "ativo", 1), ("obrigacao", "descricao", 5), ("obrigacao", "descricao", None),
])
def test_mapeamento_recusa_tipos_inesperados(tabela, coluna, valor):
    with pytest.raises(MapeamentoError):
        para_celula(_col(tabela, coluna), valor)


def test_toda_coluna_monetaria_e_inteira_em_tabela_strict():
    for t in esquema.TABELAS:
        assert "STRICT" in esquema.ddl_tabela(t)
        for c in t.colunas:
            if c.tipo == "dinheiro":
                assert "INTEGER" in esquema._ddl_coluna(c) and "REAL" not in esquema._ddl_coluna(c)
