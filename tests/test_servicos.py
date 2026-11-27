from datetime import date
from decimal import Decimal
from uuid import UUID, uuid5

import pytest

from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.dominio import domain
from tests.apoio import gerador as g
from tests.conftest import op, semear


@pytest.fixture
def svc(repo):
    semear(repo, g.base())
    return ServicoFinanceiro(repo)


def _criar(svc, n=1, valor="1000.00"):
    return svc.criar_obrigacao(operation_id=op(n), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"),
                               categoria_id=g.uid("cat0"), descricao="Leite", valor_original=Decimal(valor),
                               vencimento=date(2026, 4, 1), condicao="30 dias")


def test_criar_obrigacao_e_consultar_pendencia(svc):
    r = _criar(svc)
    pos = svc.posicao(date(2026, 3, 15))
    assert [p["obrigacao_id"] for p in pos["pendencias"]] == [r.dados["obrigacao_id"]]
    assert pos["total_pendencias"] == "1000.00" and pos["pendencias"][0]["estado"] == "PENDENTE"


def test_pagamento_parcial_e_total_atualizam_saldos_e_pendencias(svc):
    ob = _criar(svc).dados["obrigacao_id"]
    svc.registrar_pagamento(operation_id=op(2), obrigacao_id=ob, data=date(2026, 3, 10), conta_id=g.uid("conta0"),
                            meio_id=g.uid("pix"), valor=Decimal("400.50"))
    pos = svc.posicao(date(2026, 3, 15))
    assert pos["total_pendencias"] == "599.50" and pos["pendencias"][0]["estado"] == "PARCIAL"
    saldo0 = next(c for c in pos["contas"] if c["conta_id"] == g.uid("conta0"))["saldo_real"]
    assert saldo0 == "999599.50"
    svc.registrar_pagamento(operation_id=op(3), obrigacao_id=ob, data=date(2026, 3, 11), conta_id=g.uid("conta0"),
                            meio_id=g.uid("pix"), valor=Decimal("599.50"))
    pos = svc.posicao(date(2026, 3, 15))
    assert pos["pendencias"] == [] and pos["total_pendencias"] == "0.00"


def test_pagamento_acima_do_saldo_e_recusado_sem_gravar(svc, repo):
    ob = _criar(svc).dados["obrigacao_id"]
    rev = repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.registrar_pagamento(operation_id=op(2), obrigacao_id=ob, data=date(2026, 3, 10),
                                conta_id=g.uid("conta0"), meio_id=g.uid("pix"), valor=Decimal("1000.01"))
    assert repo.carregar().revisao == rev and repo.carregar().ledger.pagamentos == ()


@pytest.mark.parametrize("campo,valor", [
    ("valor", Decimal("0.00")), ("valor", Decimal("-5.00")), ("valor", Decimal("10.005")),
    ("data", date(2026, 2, 1)),            # anterior à origem do compromisso
    ("conta_id", g.uid("inexistente")), ("meio_id", g.uid("inexistente")),
])
def test_pagamentos_invalidos_sao_recusados(svc, repo, campo, valor):
    ob = _criar(svc).dados["obrigacao_id"]
    args = dict(operation_id=op(2), obrigacao_id=ob, data=date(2026, 3, 10), conta_id=g.uid("conta0"),
                meio_id=g.uid("pix"), valor=Decimal("10.00"))
    args[campo] = valor
    rev = repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.registrar_pagamento(**args)
    assert repo.carregar().revisao == rev


def test_cheque_esta_fora_do_escopo(svc):
    ob = _criar(svc).dados["obrigacao_id"]
    with pytest.raises(domain.ValidationError, match="cheque"):
        svc.registrar_pagamento(operation_id=op(2), obrigacao_id=ob, data=date(2026, 3, 10),
                                conta_id=g.uid("conta0"), meio_id=g.uid("cheque"), valor=Decimal("10.00"))


def test_ids_derivam_do_operation_id(svc):
    a = _criar(svc, 5).dados["obrigacao_id"]
    assert a == str(uuid5(UUID(op(5)), "obrigacao"))
