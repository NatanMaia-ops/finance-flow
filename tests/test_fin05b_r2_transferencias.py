"""FIN-05B-R2 (B1): o conteúdo apresentado na prévia de transferência tem de ser o que a confirmação executa.

Cenário da FIN-04: Caixa 100,00 e Banco 500,00 (desde 01/11/2026), Reserva 10,00 e Tardia 200,00 (10/11). Hoje 30/11/2026.
Só dados sintéticos.
"""
from dataclasses import replace
from datetime import date
from types import MappingProxyType

import pytest

from casa_v2.aplicacao._saldos_temporais import ContaAfetada
from casa_v2.dominio import domain
from casa_v2.persistencia import testemunha
from tests.test_atomicidade import DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_fin04_transferencias import _tid, _transferir, cen  # noqa: F401

D10, D15, D20, D22, D25 = (date(2026, 11, d) for d in (10, 15, 20, 22, 25))
DIVERGE = "conteudo diferente do apresentado"


def _recusa(cen, previa, trecho=DIVERGE, confirmacao="auto"):
    marcas, test = cen.marcas(), testemunha.caminho_de(cen.repo.caminho).read_bytes()
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    with pytest.raises(domain.ValidationError, match=trecho):
        cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=token)
    assert cen.marcas() == marcas and testemunha.caminho_de(cen.repo.caminho).read_bytes() == test


def _ret(cen, tid, data=D15, o="Caixa", d="Banco", valor=2_000):
    return cen.tf.previa_retificacao(transferencia_id=tid, data=data, motivo="Data errada", conta_origem_id=cen.id[o],
                                     conta_destino_id=cen.id[d], valor_centavos=valor, observacao="")


def _obrigatorio(cen):
    """Cenário obrigatório da FIN-05B: retificar para 20/11 deixa a Caixa em -200,00 em 15/11."""
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    oid = cen.obrigacao(30_000)
    cen.pagar(oid, 30_000, data=D15)
    previa = _ret(cen, tid, data=D20, o="Banco", d="Caixa", valor=50_000)
    assert previa.exige_confirmacao
    return previa


def test_valores_datas_e_contas_somente_leitura_sem_alias(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    a, b = _ret(cen, tid), _ret(cen, tid)
    for p in (a,):
        with pytest.raises(TypeError):
            p.valores["valor_novo"] = 1
        with pytest.raises(TypeError):
            p.datas["substituto"] = D25
    assert type(a.valores) is MappingProxyType and a.valores is not b.valores and a.datas is not b.datas
    assert type(a.contas) is tuple and all(type(c) is ContaAfetada for c in a.contas)


@pytest.mark.parametrize("campo, valor", [
    ("valores", {"valor_antigo": 2_000, "valor_novo": 1}),
    ("valores", MappingProxyType({"valor_antigo": 2_000, "valor_novo": 9_999})),
    ("datas", MappingProxyType({"original": D20, "anulacao": D20, "substituto": D25})),
    ("datas", MappingProxyType({})),
    ("data_efetiva", D25),
    ("contas", ()),
])
def test_resumo_substituido_e_recusado_sem_gravar(cen, campo, valor):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    _recusa(cen, replace(_ret(cen, tid), **{campo: valor}))


def test_negativo_intermediario_escondido_e_recusado(cen):
    previa = _obrigatorio(cen)
    caixa = next(c for c in previa.contas if c.nome == "Caixa")
    limpa = tuple(replace(c, pior_data=None, pior_antes=None, pior_depois=None, ocorrencias=0) if c is caixa else c
                  for c in previa.contas)
    _recusa(cen, replace(previa, contas=limpa, exige_confirmacao=False, motivo_confirmacao=None, token_confirmacao=None),
            confirmacao=None)
    _recusa(cen, replace(previa, contas=limpa), confirmacao=previa.token_confirmacao)


def test_anulacao_com_data_efetiva_trocada_e_recusada(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    p = cen.tf.previa_anulacao(transferencia_id=tid, motivo="Engano")
    _recusa(cen, replace(p, data_efetiva=D25))
    _recusa(cen, replace(p, datas=MappingProxyType({"original": D20, "anulacao": D25})))


def test_registro_e_estorno_anteriores_tambem_protegidos(cen):
    reg = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=D20,
                                 valor_centavos=2_000, observacao="")
    _recusa(cen, replace(reg, valores=MappingProxyType({"valor": 1})))
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    est = cen.tf.previa_estorno(transferencia_id=tid, data=D25, motivo="Volta")
    _recusa(cen, replace(est, data_efetiva=D22))


def test_confirmacao_e_replay_legitimos(cen):
    previa = _obrigatorio(cen)
    n = cen.novo()
    r1 = cen.tf.confirmar(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    marcas = cen.marcas()
    r2 = cen.tf.confirmar(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    assert (r1.replay, r2.replay, r2.dados) == (False, True, r1.dados) and cen.marcas() == marcas


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_replay_depois_de_falha_posterior_ao_commit(cen, ponto):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    p, n = _ret(cen, tid), cen.novo()
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.tf.confirmar(operation_id=n, previa=p)
    cen.repo._gancho = lambda nome: None
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=n, previa=p).replay is True and cen.marcas() == marcas
