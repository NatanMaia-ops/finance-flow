"""FIN-05B-R2 (B1): o conteúdo apresentado na prévia de gestão financeira tem de ser o que a confirmação executa.

Antes da R2 o selo protegia só o tipo e o pedido: ``valores`` era um dict mutável e ``datas``, ``contas``, ``ocorrencias`` e a
necessidade de confirmação podiam ser trocados por ``dataclasses.replace`` sem que a confirmação percebesse. Só dados
sintéticos. Cenário da M2: Caixa 100,00 desde 01/11/2026, hoje 30/11/2026.
"""
from dataclasses import replace
from datetime import date
from types import MappingProxyType

import pytest

from casa_v2.aplicacao._saldos_temporais import ContaAfetada
from casa_v2.aplicacao.gestao_financeira import ServicoGestaoFinanceira
from casa_v2.dominio import domain
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.test_atomicidade import DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_movimentacoes import HOJE, Cenario

PAG, D10, D15, D25 = date(2026, 11, 20), date(2026, 11, 10), date(2026, 11, 15), date(2026, 11, 25)
DIVERGE = "conteudo diferente do apresentado"


@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "r2g.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        c.gestao = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        yield c


def _testemunha(cen):
    return testemunha.caminho_de(cen.repo.caminho).read_bytes()


def _recusa(cen, previa, trecho=DIVERGE, confirmacao="auto"):
    marcas, test = cen.marcas(), _testemunha(cen)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    with pytest.raises(domain.ValidationError, match=trecho):
        cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=token)
    assert cen.marcas() == marcas and _testemunha(cen) == test       # Ledger, revisão, cabeça, auditoria e testemunha


def _pago(cen, valor=4_000, data=PAG):
    oid = cen.obrigacao(10_000)
    return oid, cen.pagar(oid, valor, data=data).dados["pagamento_id"]


def _ret(cen, pid, data=D15, valor=4_000):
    return cen.gestao.previa_retificacao_pagamento_fornecedor(pagamento_id=pid, data=data, motivo="Data errada",
                                                              conta_id=cen.conta, meio_id=cen.pix, valor_centavos=valor)


def _negativa(cen):
    """Retificação para trás que deixa a Caixa negativa entre 15/11 e 17/11 (exige confirmação)."""
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 18),
                              valor_centavos=5_000, descricao="Venda")
    oid = cen.obrigacao(12_000)
    pid = cen.pagar(oid, 12_000, data=date(2026, 11, 22)).dados["pagamento_id"]
    previa = _ret(cen, pid, valor=12_000)
    assert previa.exige_confirmacao
    return previa


# ================================================================== imutabilidade, sem alias
def test_valores_e_datas_da_previa_sao_somente_leitura(cen):
    oid, pid = _pago(cen)
    p = _ret(cen, pid)
    with pytest.raises(TypeError):
        p.valores["valor_novo"] = 1
    with pytest.raises(TypeError):
        p.datas["substituto"] = D25
    assert type(p.valores) is MappingProxyType and type(p.datas) is MappingProxyType
    assert type(p.contas) is tuple and all(type(c) is tuple for c in p.contas)
    assert type(p.ocorrencias) is tuple and all(type(c) is ContaAfetada for c in p.ocorrencias)


def test_duas_previas_nao_compartilham_estruturas(cen):
    oid, pid = _pago(cen)
    a, b = _ret(cen, pid), _ret(cen, pid)
    assert a.valores == b.valores and a.valores is not b.valores and a.datas is not b.datas


# ================================================================== substituição de campos por replace
@pytest.mark.parametrize("campo, valor", [
    ("valores", {"valor_antigo": 4_000, "valor_novo": 1, "saldo_aberto_antes": 6_000, "saldo_aberto_depois": 6_000}),
    ("valores", MappingProxyType({})),
    ("datas", MappingProxyType({"original": PAG, "anulacao": PAG, "substituto": D25})),
    ("datas", {}),
    ("contas", (("Caixa", 6_000, 9_999),)),
    ("contas", ()),
    ("ocorrencias", ()),
    ("avisos", ("Nada muda",)),
    ("mudancas", (("valor", "1", "2"),)),
    ("n_estornos", 3),
    ("motivo_confirmacao", "estornos"),
])
def test_resumo_substituido_e_recusado_sem_gravar(cen, campo, valor):
    oid, pid = _pago(cen)
    _recusa(cen, replace(_ret(cen, pid), **{campo: valor}))


def test_negativo_escondido_na_previa_e_recusado(cen):
    previa = _negativa(cen)
    sem_risco = replace(previa, exige_confirmacao=False, motivo_confirmacao=None, token_confirmacao=None,
                        ocorrencias=tuple(replace(c, pior_data=None, pior_antes=None, pior_depois=None, ocorrencias=0)
                                          for c in previa.ocorrencias))
    _recusa(cen, sem_risco, confirmacao=None)
    # nem com o token legítimo: o conteúdo mostrado não é o que seria executado
    _recusa(cen, replace(previa, ocorrencias=()), confirmacao=previa.token_confirmacao)


def test_objeto_com_igualdade_falsificada_e_recusado(cen):
    class SempreIgual(dict):
        def __eq__(self, outro):
            return True
    oid, pid = _pago(cen)
    p = _ret(cen, pid)
    _recusa(cen, replace(p, valores=SempreIgual()), "conteudo invalido")
    _recusa(cen, replace(p, valores=SempreIgual(p.valores)), "conteudo invalido")


def test_mapa_de_tipo_desconhecido_com_o_mesmo_conteudo_e_recusado(cen):
    """Um Mapping qualquer pode mostrar uma coisa e entregar outra: só tipos exatos são aceitos, mesmo com conteúdo igual."""
    from collections.abc import Mapping

    class Espelho(Mapping):
        def __init__(self, base):
            self._b = dict(base)

        def __getitem__(self, k):
            return self._b[k]

        def __iter__(self):
            return iter(self._b)

        def __len__(self):
            return len(self._b)
    oid, pid = _pago(cen)
    p = _ret(cen, pid)
    _recusa(cen, replace(p, valores=Espelho(p.valores)), "conteudo invalido")
    _recusa(cen, replace(p, datas=Espelho(p.datas)), "conteudo invalido")


def test_anulacao_com_datas_trocadas_e_recusada(cen):
    oid, pid = _pago(cen)
    p = cen.gestao.previa_anulacao_pagamento_fornecedor(pagamento_id=pid, motivo="Engano")
    _recusa(cen, replace(p, datas=MappingProxyType({"original": PAG, "anulacao": D25})))


def test_operacoes_anteriores_tambem_protegidas(cen):
    oid, pid = _pago(cen)
    est = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D25, motivo="Devolvido")
    _recusa(cen, replace(est, valores=MappingProxyType({**est.valores, "valor": 1})))
    canc = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=PAG, motivo="Desfeita")
    _recusa(cen, replace(canc, n_estornos=0))


# ================================================================== o legítimo continua funcionando
def test_confirmacao_e_replay_legitimos(cen):
    oid, pid = _pago(cen, 1_000)
    p, n = _ret(cen, pid, valor=1_000), cen.novo()
    r1 = cen.gestao.confirmar(operation_id=n, previa=p)
    marcas = cen.marcas()
    r2 = cen.gestao.confirmar(operation_id=n, previa=p)
    assert (r1.replay, r2.replay, r2.dados) == (False, True, r1.dados) and cen.marcas() == marcas
    neg = _negativa(cen)
    assert cen.gestao.confirmar(operation_id=cen.novo(), previa=neg, confirmacao=neg.token_confirmacao).replay is False


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_replay_depois_de_falha_posterior_ao_commit(cen, ponto):
    oid, pid = _pago(cen)
    p = _ret(cen, pid)
    n = cen.novo()
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.gestao.confirmar(operation_id=n, previa=p)
    cen.repo._gancho = lambda nome: None
    marcas = cen.marcas()
    assert cen.gestao.confirmar(operation_id=n, previa=p).replay is True and cen.marcas() == marcas


def test_operacoes_anteriores_legitimas_continuam(cen):
    oid, pid = _pago(cen)
    e = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D25, motivo="Devolvido")
    assert cen.gestao.confirmar(operation_id=cen.novo(), previa=e).replay is False
    oid2, pid2 = _pago(cen, 1_000)
    c = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid2, data=D25, motivo="Valor", conta_id=cen.conta,
                                                        meio_id=cen.pix, valor_centavos=900)
    assert cen.gestao.confirmar(operation_id=cen.novo(), previa=c).replay is False
    ed = cen.gestao.previa_edicao_obrigacao(obrigacao_id=oid, descricao="Nova", vencimento=date(2026, 12, 6),
                                            categoria_id=cen.categoria, fornecedor_id=cen.fornecedor, valor_centavos=10_000)
    assert cen.gestao.confirmar(operation_id=cen.novo(), previa=ed).replay is False
