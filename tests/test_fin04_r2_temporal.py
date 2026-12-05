"""FIN-04-R2: saldo negativo INTERMEDIÁRIO em transferências (registro, estorno e correção).

Antes da R2 só a data efetiva e hoje eram avaliadas: uma transferência retroativa podia deixar uma conta negativa entre as duas
datas, sem confirmação. Agora toda data de evento entre a data efetiva e hoje é avaliada com ``calculations.saldo_real``.
Cenário-base (Caixa 100,00, Banco 500,00, Reserva 10,00 desde 01/11/2026; hoje 30/11/2026).
"""
from datetime import date

import pytest

from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao._saldos_temporais import datas_de_eventos as _datas_de_eventos
from casa_v2.dominio import calculations as calc
from tests.apoio import demo_consultas_financeiras as demo
from tests.test_fin04_transferencias import (HOJE, _corrigir, _estornar, _led, _recusa, _s, _tid, _total, _transferir, cen)  # noqa: F401

D20, D21, D22, D24, D27 = (date(2026, 11, d) for d in (20, 21, 22, 24, 27))


def _eventos_base(cen):
    _transferir(cen, "Caixa", "Reserva", 4_000, data=D22)                 # Caixa 60,00 desde 22/11
    _transferir(cen, "Reserva", "Caixa", 3_000, data=D24)                 # Caixa 90,00 desde 24/11


def _previa(cen, o="Caixa", d="Banco", valor=8_000, data=D20):
    return cen.tf.previa_registro(conta_origem_id=cen.id[o], conta_destino_id=cen.id[d], data=data, valor_centavos=valor,
                                  observacao="")


def _conta(previa, nome):
    return next(c for c in previa.contas if c.nome == nome)


# ================================================================== o cenário obrigatório
def test_registro_retroativo_que_deixa_a_conta_negativa_so_no_meio_exige_confirmacao(cen):
    _eventos_base(cen)
    previa = _previa(cen)
    c = _conta(previa, "Caixa")
    # 20/11: 20,00 | 22/11: -20,00 | 24/11: 10,00 | hoje: 10,00 (positivo na data efetiva e hoje, negativo só no meio)
    assert (c.data_depois, c.hoje_depois) == (2_000, 1_000)
    assert (c.pior_data, c.pior_antes, c.pior_depois, c.ocorrencias) == (D22, 6_000, -2_000, 1)
    assert previa.exige_confirmacao and previa.token_confirmacao
    assert _conta(previa, "Banco").pior_data is None                      # quem recebe não fica negativo
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    assert not any(t.data == D20 for t in _led(cen).transferencias)       # sem token: nada gravado
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert [_s(cen, "Caixa", d) for d in (D20, D22, D24, HOJE)] == [20, -20, 10, 10]


def test_token_do_cenario_intermediario_nao_vale_para_outro_pedido(cen):
    _eventos_base(cen)
    a, b = _previa(cen, valor=8_000), _previa(cen, valor=7_000)
    assert a.exige_confirmacao and b.exige_confirmacao and a.token_confirmacao != b.token_confirmacao
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=a, confirmacao=b.token_confirmacao), None,
            ConfirmacaoDeSaldoNegativoInvalida)


def test_replay_legitimo_do_pedido_confirmado_com_saldo_intermediario(cen):
    _eventos_base(cen)
    previa, n = _previa(cen), cen.novo()
    r1 = cen.tf.confirmar(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    marcas = cen.marcas()
    r2 = cen.tf.confirmar(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    assert (r1.replay, r2.replay) == (False, True) and cen.marcas() == marcas


def test_consolidado_nao_muda_em_nenhuma_data_no_cenario_intermediario(cen):
    _eventos_base(cen)
    datas = (date(2026, 11, 1), D20, D22, D24, HOJE)
    antes = [_total(cen, d) for d in datas]
    previa = _previa(cen)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert [_total(cen, d) for d in datas] == antes


# ================================================================== estorno e correção
def test_estorno_que_cria_saldo_negativo_intermediario_exige_confirmacao(cen):
    tid = _tid(_transferir(cen, "Banco", "Caixa", 8_000, data=D20))       # Caixa 180,00 desde 20/11
    _transferir(cen, "Caixa", "Reserva", 12_000, data=D22)                # Caixa 60,00 desde 22/11
    _transferir(cen, "Reserva", "Caixa", 3_000, data=D24)                 # Caixa 90,00 desde 24/11
    previa = cen.tf.previa_estorno(transferencia_id=tid, data=D21, motivo="engano")
    c = _conta(previa, "Caixa")
    assert (c.data_depois, c.hoje_depois) == (10_000, 1_000)              # positivo em 21/11 e hoje
    assert (c.pior_data, c.pior_antes, c.pior_depois) == (D22, 6_000, -2_000)
    assert previa.exige_confirmacao
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert _s(cen, "Caixa", D22) == -20 and _s(cen, "Caixa") == 10


def test_correcao_composta_avalia_o_negativo_intermediario_de_contas_antigas_e_novas(cen):
    tid = _tid(_transferir(cen, "Banco", "Caixa", 2_000, data=D20))       # Caixa 120,00
    _transferir(cen, "Caixa", "Reserva", 11_000, data=D22)                # Caixa 10,00
    _transferir(cen, "Reserva", "Caixa", 10_000, data=D24)                # Caixa 110,00
    previa = cen.tf.previa_correcao(transferencia_id=tid, data=D21, motivo="conta errada", conta_origem_id=cen.id["Banco"],
                                    conta_destino_id=cen.id["Tardia"], valor_centavos=2_000, observacao="")
    assert [c.nome for c in previa.contas] == ["Banco", "Caixa", "Tardia"]      # contas coincidentes aparecem uma vez
    c = _conta(previa, "Caixa")
    assert (c.pior_data, c.pior_depois) == (D22, -1_000) and previa.exige_confirmacao
    assert _conta(previa, "Tardia").pior_data is None
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    antes = [_total(cen, d) for d in (D20, D22, HOJE)]
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert [_total(cen, d) for d in (D20, D22, HOJE)] == antes
    assert len(_led(cen).transferencias) == 4 and len(_led(cen).estornos_transferencia) == 1       # originais preservados


# ================================================================== o que NÃO exige confirmação
def test_negativo_preexistente_inalterado_ou_melhorado_nao_exige_confirmacao(cen):
    _transferir(cen, "Caixa", "Banco", 13_000, data=D22)
    assert _s(cen, "Caixa", D22) == -30
    outra = _previa(cen, "Banco", "Reserva", 1_000, data=D22)                # conta negativa fora da operação
    assert not outra.exige_confirmacao
    melhora = _previa(cen, "Banco", "Caixa", 1_000, data=D22)                # -30 -> -20: melhora, ainda negativo
    c = _conta(melhora, "Caixa")
    assert (c.data_antes, c.data_depois) == (-3_000, -2_000) and c.pior_data is None
    assert not melhora.exige_confirmacao


def test_estorno_que_recompoe_um_saldo_negativo_nao_exige_confirmacao(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 13_000, data=D22))
    previa = cen.tf.previa_estorno(transferencia_id=tid, data=D24, motivo="engano")
    assert not previa.exige_confirmacao and _conta(previa, "Caixa").pior_data is None


def test_saldo_so_positivo_continua_sem_confirmacao(cen):
    _eventos_base(cen)
    previa = _previa(cen, valor=5_000)                                     # 20/11: 50; 22/11: 10; 24/11: 40; hoje 40
    assert not previa.exige_confirmacao and all(c.pior_data is None for c in previa.contas)


# ================================================================== prévia e fontes de datas
def test_pior_ocorrencia_por_conta_resume_varias_datas(cen):
    _transferir(cen, "Caixa", "Reserva", 3_000, data=D22)                  # Caixa 70,00
    _transferir(cen, "Caixa", "Reserva", 3_000, data=D24)                  # Caixa 40,00
    previa = _previa(cen, valor=9_000)                                     # 20/11: 10; 22/11: -20; 24/11: -50; hoje -50
    c = _conta(previa, "Caixa")
    assert (c.pior_data, c.pior_depois, c.ocorrencias) == (D24, -5_000, 3)    # 22/11, 24/11 e hoje (a pior é a de 24/11)
    assert previa.exige_confirmacao


def test_datas_de_eventos_inclui_entradas_pagamentos_estornos_e_compensacao_de_cheque(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        led = repo.carregar().ledger
        for conta in led.contas:
            datas = _datas_de_eventos(led, conta.id, date(2026, 1, 1), date(2026, 12, 31))
            pag = {p.id for p in led.pagamentos if p.conta_id == conta.id}
            esperado = ({e.data for e in led.entradas if e.conta_id == conta.id} | {p.data for p in led.pagamentos if p.id in pag}
                        | {e.data for e in led.estornos if e.pagamento_id in pag}
                        | {e.data for e in led.cheque_eventos if e.pagamento_id in pag})
            assert esperado <= datas
        assert any(led.cheque_eventos), "a demonstração precisa ter evento de cheque para este teste valer"
        # fora do intervalo nada entra
        assert _datas_de_eventos(led, led.contas[0].id, date(2030, 1, 1), date(2030, 1, 2)) == set()
    finally:
        repo.fechar()


def test_saldo_real_oficial_e_a_unica_fonte_do_saldo_projetado(cen):
    _eventos_base(cen)
    previa = _previa(cen)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    led = _led(cen)
    c = _conta(previa, "Caixa")
    for d, esperado in ((D20, c.data_depois), (HOJE, c.hoje_depois)):
        assert int(calc.saldo_real(led, cen.id["Caixa"], d) * 100) == esperado


def test_data_de_estorno_de_transferencia_existente_e_data_relevante(cen):
    d19 = date(2026, 11, 19)
    tid = _tid(_transferir(cen, "Banco", "Caixa", 5_000, data=d19))        # Caixa 150,00 desde 19/11
    _estornar(cen, tid, data=D24)                                          # Caixa volta a 100,00 em 24/11
    _transferir(cen, "Banco", "Caixa", 10_000, data=D27)                   # Caixa 200,00 desde 27/11
    previa = _previa(cen, valor=12_000, data=D20)                          # 20/11: 30; 24/11: -20 (só o estorno muda); 27/11: 80
    c = _conta(previa, "Caixa")
    assert (c.data_depois, c.hoje_depois) == (3_000, 8_000)
    assert (c.pior_data, c.pior_antes, c.pior_depois, c.ocorrencias) == (D24, 10_000, -2_000, 1) and previa.exige_confirmacao


def test_saldo_exatamente_zero_nao_e_negativo_e_nao_exige_confirmacao(cen):
    _eventos_base(cen)                                                     # Caixa: 22/11 60,00 | 24/11 90,00
    previa = _previa(cen, valor=6_000, data=D20)                           # 20/11: 40; 22/11: 0 (zero exato); 24/11: 30
    c = _conta(previa, "Caixa")
    assert min(c.data_depois, c.hoje_depois) >= 0 and _s(cen, "Caixa", D22) == 60   # original em 22/11
    assert c.pior_data is None and not previa.exige_confirmacao
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa)               # sem token: zero não é negativo
    assert _s(cen, "Caixa", D22) == 0
