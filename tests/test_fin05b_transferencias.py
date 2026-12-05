"""FIN-05B: anulação e retificação retroativas de transferências e a janela temporal pela menor data afetada.

Cenário (o da FIN-04): Caixa 100,00 e Banco 500,00 (desde 01/11/2026), Reserva 10,00 (desde 01/11) e Tardia 200,00 (aberta em
10/11/2026). Hoje é 30/11/2026. Só dados sintéticos; valores em centavos.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao import vinculos_financeiros as vf
from casa_v2.aplicacao._saldos_temporais import avaliar_contas, inicio_da_janela
from casa_v2.aplicacao.gestao_financeira import MOTIVO_SALDO_NEGATIVO
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.transferencias import ANULACAO, RETIFICACAO, ServicoTransferencias, _selo
from casa_v2.aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia.repositorio import IdempotenciaConflito, RevisaoDesatualizada
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_fin04_transferencias import (HOJE, _desativar, _led, _recusa, _s, _tid, _tipos, _total, _transferir,  # noqa: F401
                                             cen)

D05, D10, D12, D15, D20, D22, D25 = (date(2026, 11, d) for d in (5, 10, 12, 15, 20, 22, 25))


def _anular(cen, tid, *, motivo="Lancada por engano", n=None, confirmacao="auto"):
    previa = cen.tf.previa_anulacao(transferencia_id=tid, motivo=motivo)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.tf.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _previa_ret(cen, tid, *, o="Banco", d="Caixa", valor=50_000, data=D20, obs="", motivo="Data errada"):
    return cen.tf.previa_retificacao(transferencia_id=tid, data=data, motivo=motivo, conta_origem_id=cen.id[o],
                                     conta_destino_id=cen.id[d], valor_centavos=valor, observacao=obs)


def _retificar(cen, tid, *, n=None, confirmacao="auto", **kw):
    previa = _previa_ret(cen, tid, **kw)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.tf.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _conta(previa, nome):
    return next(c for c in previa.contas if c.nome == nome)


def _pagar_da_caixa(cen, valor, data):
    oid = cen.obrigacao(valor)
    return cen.pagar(oid, valor, data=data).dados["pagamento_id"]


# ================================================================== o cenário obrigatório (FIN-05A-R1)
def _cenario_obrigatorio(cen):
    """Caixa (destino) 100,00; recebe 500,00 do Banco em 10/11; paga 300,00 em 15/11."""
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    _pagar_da_caixa(cen, 30_000, D15)
    assert [_s(cen, "Caixa", d) for d in (D10, D15, D20, HOJE)] == [600, 300, 300, 300]
    return tid


def test_retificacao_para_data_posterior_revela_o_negativo_intermediario_do_destino(cen):
    tid = _cenario_obrigatorio(cen)
    marcas = cen.marcas()
    previa = _previa_ret(cen, tid, data=D20)
    c = _conta(previa, "Caixa")
    assert (c.hoje_antes, c.hoje_depois) == (30_000, 30_000)                          # saldo final permanece 300,00
    assert (c.pior_data, c.pior_antes, c.pior_depois, c.ocorrencias) == (D15, 30_000, -20_000, 1)   # conta, data e valor
    assert previa.exige_confirmacao and previa.token_confirmacao and previa.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO
    assert dict(previa.datas) == {"original": D10, "anulacao": D10, "substituto": D20} and previa.data_efetiva == D20
    assert cen.marcas() == marcas
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao="0" * 64), None,
            ConfirmacaoDeSaldoNegativoInvalida)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert [_s(cen, "Caixa", d) for d in (D10, D15, D20, HOJE)] == [100, -200, 300, 300]
    led = _led(cen)
    assert (led.estornos_transferencia[0].transferencia_id, led.estornos_transferencia[0].data) == (tid, D10)
    assert (led.transferencias[-1].data, led.transferencias[-1].corrige_id) == (D20, tid)
    assert _tipos(cen)[-1] == RETIFICACAO


def test_a_janela_iniciada_na_data_substituta_esconderia_o_negativo(cen):
    """Regressão do bloqueador: o mesmo par de livros, avaliado só a partir da data substituta, não vê o -200,00 de 15/11."""
    tid = _cenario_obrigatorio(cen)
    antes = _led(cen)
    trf = antes.transferencias[0]
    depois = replace(antes, estornos_transferencia=(domain.EstornoTransferencia(
        "00000000-0000-4000-8000-0000000000e1", tid, D10, trf.valor, "x"),),
        transferencias=antes.transferencias + (replace(trf, id="00000000-0000-4000-8000-0000000000e2", data=D20,
                                                        corrige_id=tid),))
    caixa = cen.id["Caixa"]
    assert avaliar_contas(antes, depois, HOJE, D20, (caixa,))[1] is None             # sem a data original: escondido
    assert avaliar_contas(antes, depois, HOJE, D20, (caixa,), datas_afetadas=(D10,))[1] == -20_000
    assert inicio_da_janela(D20, (D10, D10)) == D10 and inicio_da_janela(D10, (D20,)) == D10
    assert inicio_da_janela(D15) == D15


def test_limite_inicial_e_inclusivo(cen):
    """O negativo cai exatamente na data original (o primeiro dia da janela): tem de ser visto."""
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    _pagar_da_caixa(cen, 30_000, D10)                                                 # mesmo dia da transferência
    previa = _previa_ret(cen, tid, data=D20)
    c = _conta(previa, "Caixa")
    assert (c.pior_data, c.pior_depois) == (D10, -20_000) and previa.exige_confirmacao


# ================================================================== anulação
def test_anulacao_estorna_na_data_original_e_neutraliza_todas_as_datas(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    res = _anular(cen, tid)
    led = _led(cen)
    est = led.estornos_transferencia[0]
    assert (est.transferencia_id, est.data, est.valor) == (tid, D20, Decimal("20.00"))
    assert res.dados == {"estorno_id": est.id, "transferencia_id": tid, "valor_centavos": 2_000, "data": D20.isoformat()}
    assert [_s(cen, "Caixa", d) for d in (D20, D25, HOJE)] == [100, 100, 100]
    assert [_s(cen, "Banco", d) for d in (D20, HOJE)] == [500, 500]
    assert len(led.transferencias) == 1 and _tipos(cen)[-1] == ANULACAO


def test_anulacao_que_deixa_o_destino_negativo_no_meio_exige_confirmacao(cen):
    tid = _cenario_obrigatorio(cen)
    _transferir(cen, "Banco", "Caixa", 40_000, data=D22)                              # hoje a Caixa fica positiva
    previa = cen.tf.previa_anulacao(transferencia_id=tid, motivo="Nao houve")
    c = _conta(previa, "Caixa")
    assert (c.pior_data, c.pior_depois) == (D15, -20_000) and c.hoje_depois == 20_000 and previa.exige_confirmacao
    assert previa.data_efetiva == D10 and dict(previa.datas) == {"original": D10, "anulacao": D10}
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert _s(cen, "Caixa", D15) == -200


def test_anulacao_recusas_e_conta_inativa(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    for motivo in ("", "  ", None, "x" * 501):
        _recusa(cen, lambda m=motivo: _anular(cen, tid, motivo=m), "motivo")
    _recusa(cen, lambda: _anular(cen, "00000000-0000-4000-8000-00000000dead"), "inexistente")
    _desativar(cen, "Banco")
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D22), "inativ")
    _anular(cen, tid)                                                                 # histórico com conta inativa: pode
    _recusa(cen, lambda: _anular(cen, tid), "ja estornada")
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Reserva", valor=2_000), "ja estornada")


def test_anulacao_nao_aceita_data_do_chamador(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    with pytest.raises(TypeError):
        cen.tf.previa_anulacao(transferencia_id=tid, motivo="x", data=D25)
    p = cen.tf.previa_anulacao(transferencia_id=tid, motivo="x")
    assert dict(p.pedido) == {"transferencia_id": tid, "motivo": "x"}
    com_data = {**p.pedido, "data": D25.isoformat()}
    falsa = replace(p, pedido=com_data, selo=_selo(ANULACAO, com_data))
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=falsa), "pedido invalido")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(p, pedido={**p.pedido, "motivo": "y"})),
            "diferente do apresentado")


# ================================================================== retificação
def test_retificacao_para_data_anterior_e_troca_de_contas_preserva_o_consolidado(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    dias = (D05, D12, D20, HOJE)
    antes = [_total(cen, d) for d in (D12, D20, HOJE)]
    res = _retificar(cen, tid, o="Reserva", d="Tardia", valor=500, data=D12)
    led = _led(cen)
    assert (led.estornos_transferencia[0].data, led.transferencias[-1].data) == (D20, D12)
    assert res.dados["transferencia_corrigida_id"] == tid and res.dados["data_original"] == D20.isoformat()
    assert [_s(cen, "Caixa", d) for d in dias] == [100, 100, 100, 100]
    assert [_s(cen, "Reserva", d) for d in dias] == [10, 5, 5, 5]
    assert [_total(cen, d) for d in (D12, D20, HOJE)] == antes                        # neutra no consolidado


def test_retificacao_abertura_hoje_iguais_e_sem_alteracao(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Tardia", valor=2_000, data=D05), "abertura")
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Banco", valor=2_000, data=date(2026, 12, 1)), "futura")
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Caixa", valor=2_000), "iguais")
    _recusa(cen, lambda: _retificar(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D20), "retificacao sem alteracao")
    _retificar(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D22)                # só a data: é retificação


def test_janela_respeita_a_abertura_de_conta_que_so_existe_num_dos_lados(cen):
    """Original Caixa -> Tardia em 15/11 (Tardia aberta em 10/11); retificada para Caixa -> Reserva em 05/11. A janela começa
    em 05/11, antes da abertura da Tardia: para ela a avaliação começa na abertura, sem erro."""
    tid = _tid(_transferir(cen, "Caixa", "Tardia", 2_000, data=D15))
    previa = _previa_ret(cen, tid, o="Caixa", d="Reserva", valor=2_000, data=D05)
    t = _conta(previa, "Tardia")
    assert (t.data_antes, t.data_depois) == (20_000, 20_000)                          # lido na abertura (10/11)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert [_s(cen, "Tardia", d) for d in (D10, D15, HOJE)] == [200, 200, 200]


def test_retificacao_que_so_melhora_ou_mantem_negativo_preexistente_nao_exige(cen):
    _transferir(cen, "Caixa", "Banco", 13_000, data=D12, confirmacao="auto")         # Caixa -30,00 desde 12/11
    tid = _tid(_transferir(cen, "Banco", "Caixa", 5_000, data=D20))                  # Caixa 20,00 desde 20/11
    previa = _previa_ret(cen, tid, valor=5_000, data=D15)                             # recompõe antes: melhora
    assert not previa.exige_confirmacao and all(c.pior_data is None for c in previa.contas)


def test_multiplas_contas_afetadas_sem_duplicar(cen):
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    _pagar_da_caixa(cen, 30_000, D15)
    previa = _previa_ret(cen, tid, o="Banco", d="Reserva", valor=50_000, data=D20)
    assert [c.nome for c in previa.contas] == ["Banco", "Caixa", "Reserva"]
    assert _conta(previa, "Caixa").pior_depois == -20_000 and _conta(previa, "Reserva").pior_data is None


def test_cadeia_de_retificacoes_e_vinculos(cen):
    a = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    b = _retificar(cen, a, o="Caixa", d="Banco", valor=2_000, data=D15).dados["transferencia_id"]
    c = _retificar(cen, b, o="Caixa", d="Reserva", valor=1_500, data=D22).dados["transferencia_id"]
    _recusa(cen, lambda: _retificar(cen, a, o="Caixa", d="Banco", valor=2_000, data=D10), "ja estornada")
    led = _led(cen)
    assert [t.corrige_id for t in led.transferencias] == [None, a, b]
    assert [(e.transferencia_id, e.data) for e in led.estornos_transferencia] == [(a, D20), (b, D15)]
    v = ServicoVinculosFinanceiros(cen.repo).por_registro()
    assert [(v[x].natureza, v[x].especie, v[x].substituto_id, v[x].data_substituto) for x in (a, b)] == [
        (vf.RETIFICACAO, vf.TRANSFERENCIA, b, D15), (vf.RETIFICACAO, vf.TRANSFERENCIA, c, D22)]
    linhas = {l.transferencia_id: l for l in cen.tf.consultar_transferencias()}
    assert linhas[a].estornada and linhas[a].corrigida_por_id == b and linhas[c].corrige_id == b


# ================================================================== segurança e persistência
def test_replay_conflito_e_previa_obsoleta(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    previa, n = _previa_ret(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D15), cen.novo()
    cen.tf.confirmar(operation_id=n, previa=previa)
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=n, previa=previa).replay is True and cen.marcas() == marcas
    outra_t = _tid(_transferir(cen, "Caixa", "Banco", 1_000, data=D20))
    outra = cen.tf.previa_anulacao(transferencia_id=outra_t, motivo="x")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=n, previa=outra), None, IdempotenciaConflito)
    _transferir(cen, "Caixa", "Reserva", 100, data=D22)
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=outra), None, RevisaoDesatualizada)
    amanha = ServicoTransferencias(cen.repo, hoje=lambda: date(2026, 12, 1))
    atual = cen.tf.previa_anulacao(transferencia_id=outra_t, motivo="x")
    _recusa(cen, lambda: amanha.confirmar(operation_id=cen.novo(), previa=atual), "dia mudou", RevisaoDesatualizada)


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_grava_parte_da_retificacao(cen, ponto):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    previa = _previa_ret(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D15)
    marcas = cen.marcas()
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.tf.confirmar(operation_id=op(8900), previa=previa)
    cen.repo._gancho = lambda nome: None
    assert cen.marcas() == marcas and _led(cen).estornos_transferencia == ()


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_vale_inteira_e_repete_como_replay(cen, ponto):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D20))
    previa = _previa_ret(cen, tid, o="Caixa", d="Banco", valor=2_000, data=D15)
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.tf.confirmar(operation_id=op(8901), previa=previa)
    cen.repo._gancho = lambda nome: None
    led = _led(cen)
    assert len(led.estornos_transferencia) == 1 and len(led.transferencias) == 2
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=op(8901), previa=previa).replay is True and cen.marcas() == marcas
    integ = cen.repo.verificar_integridade()
    assert integ["integrity_check"] == ["ok"] and integ["foreign_key_violacoes"] == 0


def test_tipos_novos_sao_financeiros(cen):
    for t in (ANULACAO, RETIFICACAO):
        assert t in rp.TIPOS_FINANCEIROS and t not in rp.TIPOS_CADASTRAIS


def test_previa_com_id_provisorio_ocupado_nao_esconde_o_projetado(cen):
    """O id derivado do operation_id fixo da prévia já existe no Ledger: o substituto projetado usa outro id livre."""
    from casa_v2.aplicacao.gestao_financeira import _ids
    from casa_v2.aplicacao.transferencias import _ID_PREVIA
    (ocupado,) = _ids(_ID_PREVIA, "substituta")
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    _pagar_da_caixa(cen, 30_000, D15)
    falsa = domain.Transferencia(ocupado, D22, cen.id["Reserva"], cen.id["Tardia"], Decimal("1.00"), "")
    cen.semear(lambda led: replace(led, transferencias=led.transferencias + (falsa,)))
    previa = _previa_ret(cen, tid, data=D20)
    assert _conta(previa, "Caixa").pior_depois == -20_000 and previa.exige_confirmacao
