"""FIN-05B-R2 (B2): correspondência bidirecional entre auditoria e ``operacao_registrada`` nos vínculos financeiros.

Antes da R2 só se conferia "toda operação dos tipos consultados tem elo"; um tipo trocado em ``operacao_registrada`` (ou uma
linha apagada) escondia a operação e o estorno virava ``indeterminada``. As adulterações abaixo só são possíveis derrubando as
travas (triggers) de imutabilidade; isso é feito SOMENTE no banco sintético temporário de cada teste, para provar que a leitura
falha fechado. Nenhum código de produção altera triggers. Só dados sintéticos.
"""
import json
from dataclasses import replace
from decimal import Decimal

import pytest

from casa_v2.aplicacao import vinculos_financeiros as vf
from casa_v2.aplicacao.gestao_financeira import ANULACAO_FORNECEDOR, RETIFICACAO_FORNECEDOR
from casa_v2.aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from casa_v2.dominio import domain
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia.mapeamento import linha_de, nomes_colunas
from casa_v2.persistencia.esquema import TABELAS
from casa_v2.persistencia.repositorio import CadeiaInvalida
from tests.apoio import gerador as g
from tests.test_fin05b_pagamentos import D15, D25, PAG, _anular, _pago, _retificar, cen  # noqa: F401

DETALHE_VAZIO = json.dumps({"atualizados": {}, "inseridos": {}}, sort_keys=True)


def _vinculos(cen):
    return ServicoVinculosFinanceiros(cen.repo).por_registro()


def _sem_trava(cen, *triggers):
    """SOMENTE no banco sintético do teste: derruba travas de imutabilidade para simular adulteração externa."""
    for t in triggers:
        cen.repo._con.execute(f"DROP TRIGGER {t}")


def _forjar_elo(cen, *, tipo, operation_id, request_hash, detalhe=DETALHE_VAZIO):
    """Acrescenta um elo de auditoria corretamente encadeado (a cadeia continua válida), como faria quem reescreve o banco."""
    con = cen.repo._con
    rev, ger, cab = con.execute("SELECT revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
    con.execute("BEGIN")
    h = rp._acrescentar_auditoria(con, revisao=rev + 1, geracao=ger, tipo=tipo, operation_id=operation_id,
                                  request_hash=request_hash, detalhe=detalhe, criado_em="2026-11-30T12:00:00+00:00",
                                  anterior=cab)
    con.execute("UPDATE meta SET revisao = ?, cabeca_cadeia = ? WHERE id = 1", (rev + 1, h))
    con.execute("COMMIT")


def _ultima_op(cen):
    return cen.repo._con.execute(
        "SELECT operation_id, tipo, request_hash, revisao FROM operacao_registrada ORDER BY seq DESC LIMIT 1").fetchone()


# ================================================================== reprodução do bloqueador
def test_tipo_trocado_na_operacao_registrada_falha_fechado(cen):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    assert _vinculos(cen)[pid].natureza == vf.ANULACAO
    op_id = _ultima_op(cen)[0]
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute("UPDATE operacao_registrada SET tipo = 'semente_sintetica' WHERE operation_id = ?", (op_id,))
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)                         # antes da R2: natureza "indeterminada", sem erro


def test_operacao_registrada_apagada_falha_fechado(cen):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    op_id = _ultima_op(cen)[0]
    _sem_trava(cen, "op_reg_sem_delete")
    cen.repo._con.execute("DELETE FROM operacao_registrada WHERE operation_id = ?", (op_id,))
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)                         # antes da R2: "indeterminada"


@pytest.mark.parametrize("coluna, valor", [("request_hash", "f" * 64), ("revisao", 999)])
def test_hash_ou_revisao_divergentes_falham_fechado(cen, coluna, valor):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    op_id = _ultima_op(cen)[0]
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute(f"UPDATE operacao_registrada SET {coluna} = ? WHERE operation_id = ?", (valor, op_id))
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)


def test_operacao_sem_elo_de_qualquer_tipo_falha_fechado(cen):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    cen.repo._con.execute("INSERT INTO operacao_registrada (operation_id, tipo, request_hash, revisao, resultado) "
                          "VALUES (?,?,?,?,?)", (g.uid("intrusa"), "semente_sintetica", "0" * 64, 999, "{}"))
    with pytest.raises(CadeiaInvalida):
        cen.repo.carregar_com_operacoes(vf.NATUREZA_POR_TIPO)     # antes da R2: ignorada pelo filtro de tipos


def test_elo_duplicado_para_a_mesma_operacao_falha_fechado(cen):
    oid, pid = _pago(cen)
    _anular(cen, pid)
    op_id, tipo, rh, _ = _ultima_op(cen)
    _forjar_elo(cen, tipo=tipo, operation_id=op_id, request_hash=rh)
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)                         # antes da R2: o conjunto de elos escondia a ambiguidade


def test_elo_sem_operacao_e_de_tipo_que_nao_e_criacao_nem_restauracao_falha_fechado(cen):
    oid, pid = _pago(cen)
    _forjar_elo(cen, tipo=ANULACAO_FORNECEDOR, operation_id=None, request_hash=None)
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)


def test_elo_duplicado_com_revisao_ajustada_falha_fechado(cen):
    """Mesmo com a revisão da operação ajustada ao elo forjado (correspondência perfeita com ele), o duplicado é recusado."""
    oid, pid = _pago(cen)
    _anular(cen, pid)
    op_id, tipo, rh, _ = _ultima_op(cen)
    _forjar_elo(cen, tipo=tipo, operation_id=op_id, request_hash=rh)
    nova = cen.repo._con.execute("SELECT revisao FROM meta WHERE id = 1").fetchone()[0]
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute("UPDATE operacao_registrada SET revisao = ? WHERE operation_id = ?", (nova, op_id))
    with pytest.raises(CadeiaInvalida, match="duplicado"):
        _vinculos(cen)


@pytest.mark.parametrize("detalhe", ["[]", "{}", json.dumps({"inseridos": {"estorno": -1}}),
                                     json.dumps({"inseridos": {"tabela_inexistente": 1}}), "nao e json"])
def test_elo_com_detalhe_ilegivel_falha_fechado(cen, detalhe):
    oid, pid = _pago(cen)
    _forjar_elo(cen, tipo="restauracao", operation_id=None, request_hash=None)    # legítimo: sem operação
    _vinculos(cen)
    rev = cen.repo._con.execute("SELECT revisao FROM meta WHERE id = 1").fetchone()[0] + 1
    cen.repo._con.execute("INSERT INTO operacao_registrada (operation_id, tipo, request_hash, revisao, resultado) "
                          "VALUES (?,?,?,?,?)", (g.uid("x1"), "semente_sintetica", "1" * 64, rev, "{}"))
    _forjar_elo(cen, tipo="semente_sintetica", operation_id=g.uid("x1"), request_hash="1" * 64, detalhe=detalhe)
    with pytest.raises(CadeiaInvalida, match="detalhe ilegivel"):
        _vinculos(cen)


def test_cancelamento_que_deixa_de_reivindicar_seus_estornos_falha_fechado(cen):
    """O resultado do cancelamento passa a apontar para outra obrigação (0 estornos): só a procedência revela."""
    oid = cen.obrigacao(10_000)
    outra = cen.obrigacao(1_000)
    cen.pagar(oid, 1_000, data=PAG)
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D25, motivo="Desfeita")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    op_id = _ultima_op(cen)[0]
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute("UPDATE operacao_registrada SET resultado = ? WHERE operation_id = ?",
                          (json.dumps({"estornos": 0, "obrigacao_id": outra}, sort_keys=True), op_id))
    with pytest.raises(domain.ValidationError, match="incoerente"):
        _vinculos(cen)                         # sem a procedência: o estorno viraria "indeterminada"


def test_cancelamento_que_reivindica_estorno_semeado_falha_fechado(cen):
    """Estorno semeado com o id que o cancelamento derivaria; o resultado adulterado conta os dois: a procedência desmente."""
    from uuid import UUID, uuid5
    from tests.conftest import op
    oid = cen.obrigacao(10_000)
    p1, p2 = (cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"] for _ in range(2))
    canc = op(9_999)
    semeado = domain.Estorno(str(uuid5(UUID(canc), f"estorno:{p1}")), p1, PAG, Decimal("10.00"), "Legado")
    cen.semear(lambda led: replace(led, estornos=led.estornos + (semeado,)))
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D25, motivo="Desfeita")
    cen.gestao.confirmar(operation_id=canc, previa=previa, confirmacao=previa.token_confirmacao)
    with pytest.raises(domain.ValidationError, match="incoerente"):
        _vinculos(cen)                         # já era incoerente pela contagem (1 estorno gravado, 2 achados)
    linha = cen.repo._con.execute("SELECT resultado FROM operacao_registrada WHERE operation_id = ?", (canc,)).fetchone()[0]
    dados = {**json.loads(linha), "estornos": 2}
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute("UPDATE operacao_registrada SET resultado = ? WHERE operation_id = ?",
                          (json.dumps(dados, sort_keys=True), canc))
    with pytest.raises(domain.ValidationError, match="incoerente"):
        _vinculos(cen)                         # contagem ajustada: só a procedência do semeado revela


def test_estorno_sem_procedencia_na_auditoria_falha_fechado(cen):
    """Estorno inserido por fora do repositório (nenhum elo o contabiliza): não é legado legítimo, é divergência."""
    oid, pid = _pago(cen)
    t = next(t for t in TABELAS if t.nome == "estorno")
    est = domain.Estorno(g.uid("est-intruso"), pid, PAG, Decimal("40.00"), "Intruso")
    marcas = ",".join("?" * (len(t.colunas) + 1))
    cen.repo._con.execute(f"INSERT INTO estorno (seq, {nomes_colunas(t)}) VALUES ({marcas})", (1, *linha_de(t, est)))
    with pytest.raises(CadeiaInvalida):
        _vinculos(cen)                         # antes da R2: "indeterminada"


def test_resultado_que_reivindica_estorno_de_outra_operacao_e_incoerente(cen):
    """A anulação passa a apontar para o estorno semeado (outra operação): a procedência na auditoria desmente."""
    oid, pid = _pago(cen)
    ps = cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"]
    semeado = domain.Estorno(g.uid("est-semeado"), ps, PAG, Decimal("10.00"), "Legado")
    cen.semear(lambda led: replace(led, estornos=led.estornos + (semeado,)))
    _anular(cen, pid)
    op_id = _ultima_op(cen)[0]
    linha = cen.repo._con.execute("SELECT resultado FROM operacao_registrada WHERE operation_id = ?", (op_id,)).fetchone()[0]
    dados = json.loads(linha)
    dados.update(estorno_id=semeado.id, pagamento_id=ps)
    _sem_trava(cen, "op_reg_sem_update")
    cen.repo._con.execute("UPDATE operacao_registrada SET resultado = ? WHERE operation_id = ?",
                          (json.dumps(dados, sort_keys=True), op_id))
    with pytest.raises(domain.ValidationError, match="incoerente"):
        _vinculos(cen)                         # antes da R2: anulação no semeado e a verdadeira "indeterminada"


# ================================================================== o legítimo continua
def test_naturezas_legitimas_e_legado_indeterminado(cen):
    oid = cen.obrigacao(10_000)
    pa, pr, pe, ps = (cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"] for _ in range(4))
    _anular(cen, pa)
    novo = _retificar(cen, pr, data=D15, valor=1_000).dados["pagamento_id"]
    neo = _retificar(cen, novo, data=D25, valor=1_000).dados["pagamento_id"]           # cadeia: retificação da retificação
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pe, data=PAG, motivo="Devolvido")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)                       # estorno convencional na data original
    semeado = domain.Estorno(g.uid("est-semeado"), ps, PAG, Decimal("10.00"), "Legado")
    cen.semear(lambda led: replace(led, estornos=led.estornos + (semeado,)))
    _forjar_elo(cen, tipo="restauracao", operation_id=None, request_hash=None)          # elo sem operação legítimo
    v = _vinculos(cen)
    assert (v[pa].natureza, v[pa].tipo_operacao) == (vf.ANULACAO, ANULACAO_FORNECEDOR)
    assert (v[pr].natureza, v[pr].substituto_id, v[novo].natureza, v[novo].substituto_id) == (
        vf.RETIFICACAO, novo, vf.RETIFICACAO, neo)
    assert v[novo].tipo_operacao == RETIFICACAO_FORNECEDOR
    assert (v[pe].natureza, v[pe].data_neutralizacao) == (vf.ESTORNO, PAG)
    assert (v[ps].natureza, v[ps].tipo_operacao, v[ps].operation_id) == (vf.INDETERMINADA, None, None)


def test_cancelamento_de_obrigacao_continua_reconhecido(cen):
    oid = cen.obrigacao(10_000)
    p1, p2 = (cen.pagar(oid, 1_000, data=PAG).dados["pagamento_id"] for _ in range(2))
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D25, motivo="Desfeita")
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    v = _vinculos(cen)
    assert v[p1].natureza == v[p2].natureza == vf.CANCELAMENTO_OBRIGACAO
    assert v[p1].operation_id == v[p2].operation_id is not None


def test_banco_sem_estornos_nem_operacoes(cen):
    assert _vinculos(cen) == {}
