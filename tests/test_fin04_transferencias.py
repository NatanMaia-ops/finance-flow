"""FIN-04: registro, estorno e correção de transferência entre contas financeiras. Só dados sintéticos.

Cenário: Caixa 100,00 e Banco 500,00 (desde 01/11/2026), Reserva 10,00 (desde 01/11) e Tardia 200,00 (aberta em 10/11/2026).
Hoje é 30/11/2026. Valores em centavos. A semântica temporal está em ``docs/FIN04_TRANSFERENCIAS.md``.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.consultas_financeiras import (EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA,
                                                     EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA,
                                                     EXTRATO_TRANSFERENCIA_ENVIADA, EXTRATO_TRANSFERENCIA_RECEBIDA,
                                                     ServicoConsultasFinanceiras)
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.aplicacao.gestao_financeira import MOTIVO_SALDO_NEGATIVO
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.servicos import hash_pedido
from casa_v2.aplicacao.transferencias import (CORRECAO, ESTORNO, REGISTRO, PreviaTransferencia, ServicoTransferencias,
                                              _selo)
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.persistencia.repositorio import HistoriaPendente, IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _banco_pendente
from tests.test_movimentacoes import HOJE, INICIO, Cenario

T0 = date(2026, 11, 20)           # data da transferência original
D = date(2026, 11, 25)            # data do estorno ou da correção


@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "fin04.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        cs = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        for nome, saldo, abertura in (("Banco", 50_000, INICIO), ("Reserva", 1_000, INICIO),
                                      ("Tardia", 20_000, date(2026, 11, 10))):
            cs.abrir_conta(operation_id=c.novo(), previa=cs.previa_abertura_conta(
                nome=nome, tipo="banco", saldo_abertura_centavos=saldo, data_abertura=abertura))
        c.id = {x.nome: x.id for x in r.carregar().ledger.contas}
        c.tf = ServicoTransferencias(r, hoje=lambda: HOJE)
        c.cs = ServicoConsultasFinanceiras(r, hoje=lambda: HOJE)
        yield c


def _led(cen):
    return cen.repo.carregar().ledger


def _tipos(cen):
    return [r[0] for r in cen.repo._con.execute("SELECT tipo FROM auditoria ORDER BY seq")]


def _s(cen, nome, dia=HOJE):
    return calc.saldo_real(_led(cen), cen.id[nome], dia)


def _total(cen, dia=HOJE):
    return sum((calc.saldo_real(_led(cen), c.id, dia) for c in _led(cen).contas if c.data_abertura <= dia), Decimal("0"))


def _transferir(cen, o="Caixa", d="Banco", valor=2_000, *, data=T0, obs="", n=None, confirmacao="auto"):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id[o], conta_destino_id=cen.id[d], data=data, valor_centavos=valor,
                                    observacao=obs)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.tf.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _tid(res):
    return res.dados["transferencia_id"]


def _estornar(cen, tid, *, data=D, motivo="Lancada por engano", n=None, confirmacao="auto"):
    previa = cen.tf.previa_estorno(transferencia_id=tid, data=data, motivo=motivo)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.tf.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _corrigir(cen, tid, *, o="Caixa", d="Banco", valor=3_000, obs="", data=D, motivo="Valor errado", n=None,
              confirmacao="auto"):
    previa = cen.tf.previa_correcao(transferencia_id=tid, data=data, motivo=motivo, conta_origem_id=cen.id[o],
                                    conta_destino_id=cen.id[d], valor_centavos=valor, observacao=obs)
    token = previa.token_confirmacao if confirmacao == "auto" else confirmacao
    return cen.tf.confirmar(operation_id=n or cen.novo(), previa=previa, confirmacao=token)


def _recusa(cen, chamada, trecho=None, exc=domain.ValidationError):
    marcas = cen.marcas()
    with pytest.raises(exc, match=trecho):
        chamada()
    assert cen.marcas() == marcas                                    # nada gravado: revisão, cabeça, Ledger e contagens


def _desativar(cen, nome):
    cs = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    e = cen.repo.carregar()
    cs.alterar_situacao_conta(operation_id=cen.novo(), conta_id=cen.id[nome], ativo=False,
                              esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)


# ================================================================== registro
def test_registro_move_o_valor_da_origem_para_o_destino_a_partir_da_data_e_preserva_o_consolidado(cen):
    total0 = _total(cen)
    antes = cen.marcas()
    r = _transferir(cen, "Caixa", "Banco", 2_500, data=T0, obs="Reforco do banco")
    t = _led(cen).transferencias[0]
    assert (t.id, t.data, t.conta_origem_id, t.conta_destino_id, t.valor, t.observacao, t.corrige_id) == (
        _tid(r), T0, cen.id["Caixa"], cen.id["Banco"], Decimal("25.00"), "Reforco do banco", None)
    assert _s(cen, "Caixa") == Decimal("75.00") and _s(cen, "Banco") == Decimal("525.00")
    assert _s(cen, "Caixa", date(2026, 11, 19)) == Decimal("100.00")        # antes da data: nada mudou
    assert _s(cen, "Caixa", T0) == Decimal("75.00") and _s(cen, "Banco", T0) == Decimal("525.00")   # no dia: já vale
    assert _total(cen) == total0 and _total(cen, T0) == total0 and _total(cen, date(2026, 11, 19)) == total0
    assert cen.marcas()[0] == antes[0] + 1 and _tipos(cen)[-1] == REGISTRO
    led = _led(cen)
    assert (led.entradas, led.pagamentos, led.obrigacoes) == (antes[2].entradas, antes[2].pagamentos, antes[2].obrigacoes)


def test_previa_do_registro_nao_escreve_e_mostra_as_duas_contas_nas_duas_datas(cen):
    marcas = cen.marcas()
    p = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                               valor_centavos=3_000, observacao="")
    assert cen.marcas() == marcas
    assert p.tipo == REGISTRO and p.data_efetiva == T0 and p.valores == {"valor": 3_000}
    assert [(c.nome, c.hoje_antes, c.hoje_depois, c.data_antes, c.data_depois) for c in p.contas] == [
        ("Caixa", 10_000, 7_000, 10_000, 7_000), ("Banco", 50_000, 53_000, 50_000, 53_000)]
    assert p.exige_confirmacao is False and p.token_confirmacao is None


@pytest.mark.parametrize("campo,valor,trecho", [
    ("valor", 0, "valor_centavos"), ("valor", -1, "valor_centavos"), ("valor", 10.5, "valor_centavos"),
    ("valor", True, "valor_centavos"), ("valor", "10", "valor_centavos"), ("valor", 10 ** 15, "valor_centavos"),
    ("data", "2026-11-20", "date obrigatorio"), ("data", date(2026, 12, 1), "data futura"),
    ("data", date(2026, 11, 9), "anterior a abertura da conta"),          # a conta Tardia só abre em 10/11
    ("obs", "x" * 501, "observacao"), ("obs", None, "observacao"),
])
def test_registro_recusa_entradas_invalidas_sem_gravar(cen, campo, valor, trecho):
    args = dict(o="Caixa", d="Tardia", valor=1_000, data=T0, obs="")
    args[campo] = valor
    _recusa(cen, lambda: _transferir(cen, **args), trecho)


def test_registro_recusa_contas_iguais_inexistentes_e_inativas(cen):
    _recusa(cen, lambda: _transferir(cen, "Caixa", "Caixa"), "origem e destino iguais")
    desconhecida = g.uid("conta-que-nao-existe")
    _recusa(cen, lambda: cen.tf.previa_registro(conta_origem_id=desconhecida, conta_destino_id=cen.id["Banco"], data=T0,
                                                valor_centavos=100), "conta de origem: inexistente")
    _recusa(cen, lambda: cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=desconhecida, data=T0,
                                                valor_centavos=100), "conta de destino: inexistente")
    _recusa(cen, lambda: cen.tf.previa_registro(conta_origem_id="nao-uuid", conta_destino_id=cen.id["Banco"], data=T0,
                                                valor_centavos=100), "conta_origem_id")
    _desativar(cen, "Reserva")
    _recusa(cen, lambda: _transferir(cen, "Reserva", "Banco"), "conta de origem: inativo")
    _recusa(cen, lambda: _transferir(cen, "Banco", "Reserva"), "conta de destino: inativo")


def test_data_igual_a_abertura_da_conta_e_aceita(cen):
    _transferir(cen, "Tardia", "Caixa", 500, data=date(2026, 11, 10))
    assert _s(cen, "Tardia", date(2026, 11, 10)) == Decimal("195.00")


def test_precisao_monetaria_em_centavos_sem_arredondamento(cen):
    _transferir(cen, "Caixa", "Banco", 1)
    _transferir(cen, "Caixa", "Banco", 3_333)
    assert _s(cen, "Caixa") == Decimal("66.66") and _s(cen, "Banco") == Decimal("533.34")


# ------------------------------------------------------------------ saldo negativo e confirmação
def test_saldo_negativo_na_origem_exige_confirmacao_amarrada_a_previa(cen):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=12_000)
    assert previa.exige_confirmacao and previa.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO and previa.token_confirmacao
    assert previa.contas[0].hoje_depois == -2_000
    marcas = cen.marcas()
    for token in (None, "1" * 64, previa.token_confirmacao[::-1]):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=token)
    assert cen.marcas() == marcas and _led(cen).transferencias == ()
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert _s(cen, "Caixa") == Decimal("-20.00")


def test_confirmacao_de_outra_previa_nao_vale(cen):
    p1 = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0, valor_centavos=12_000)
    p2 = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0, valor_centavos=13_000)
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=p2, confirmacao=p1.token_confirmacao),
            None, ConfirmacaoDeSaldoNegativoInvalida)


def test_saldo_negativo_so_na_data_efetiva_tambem_exige_confirmacao(cen):
    # Caixa recebe 50,00 em 22/11: em 20/11 tem 100,00. Uma saída de 120,00 em 20/11 deixa essa data negativa mas hoje positiva.
    _transferir(cen, "Banco", "Caixa", 5_000, data=date(2026, 11, 22))
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=12_000)
    assert previa.contas[0].hoje_depois == 3_000 and previa.contas[0].data_depois == -2_000
    assert previa.exige_confirmacao                                              # negativo na data efetiva, positivo hoje


def test_conta_ja_negativa_que_so_recebe_nao_exige_confirmacao(cen):
    _transferir(cen, "Caixa", "Banco", 12_000)                                   # Caixa fica em -20,00 (com token)
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Banco"], conta_destino_id=cen.id["Caixa"], data=T0,
                                    valor_centavos=500)
    assert previa.exige_confirmacao is False


# ------------------------------------------------------------------ proteção do pedido, replay e prévia obsoleta
def test_pedido_da_previa_e_somente_leitura_e_nao_compartilha_estruturas(cen):
    p = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0, valor_centavos=100)
    with pytest.raises(TypeError):
        p.pedido["valor_centavos"] = 999
    with pytest.raises(TypeError):
        del p.pedido["data"]
    assert all(type(v) in (str, int) for v in p.pedido.values())


@pytest.mark.parametrize("mudanca", [{"valor_centavos": 9_999}, {"data": "2026-11-21"}, {"observacao": "Outra"},
                                     {"conta_destino_id": "Reserva"}, {"conta_origem_id": "Banco"}])
def test_pedido_trocado_depois_da_previa_nao_e_executado_e_nao_consome_o_operation_id(cen, mudanca):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=100)
    mudanca = {k: cen.id.get(v, v) if isinstance(v, str) else v for k, v in mudanca.items()}
    op_id = cen.novo()
    forjada = replace(previa, pedido={**previa.pedido, **mudanca})
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=op_id, previa=forjada), "pedido diferente do apresentado")
    pe = replace(previa)
    object.__setattr__(pe, "pedido", {**previa.pedido, **mudanca})
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=op_id, previa=pe), "pedido diferente do apresentado")
    assert cen.tf.confirmar(operation_id=op_id, previa=previa).replay is False  # o operation_id continua livre


def test_pedido_trocado_com_token_valido_e_recusado_pelo_selo(cen):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=12_000)
    forjada = replace(previa, pedido={**previa.pedido, "valor_centavos": 500})
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=forjada, confirmacao=previa.token_confirmacao),
            "pedido diferente do apresentado")


def test_previa_adulterada_ou_malformada_nao_escapa_do_contrato(cen):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=100)
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(previa, pedido={"valor_centavos": 1})),
            "previa: pedido invalido")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(previa, pedido=["x"])), "previa: pedido invalido")
    for selo in ("", "zz", None):
        _recusa(cen, lambda selo=selo: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(previa, selo=selo)),
                "previa: pedido invalido")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(previa, tipo="outro")), "previa")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=replace(previa, cabeca="zz")), "identidade")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa="nao e previa"), "previa")
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao="nao-hex"), "confirmacao")


def test_replay_legitimo_conflito_de_operation_id_e_hash_canonico(cen):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=100, observacao="a")
    outra = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                   valor_centavos=200, observacao="a")
    r1 = cen.tf.confirmar(operation_id=op(8001), previa=previa)
    marcas = cen.marcas()
    r2 = cen.tf.confirmar(operation_id=op(8001), previa=previa)
    assert (r1.replay, r2.replay) == (False, True) and r1.dados == r2.dados and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.tf.confirmar(operation_id=op(8001), previa=outra)
    assert cen.marcas() == marcas
    guardado = cen.repo._con.execute("SELECT request_hash FROM operacao_registrada WHERE operation_id = ?",
                                     (op(8001),)).fetchone()[0]
    assert guardado == hash_pedido(REGISTRO, dict(previa.pedido))


def test_previa_obsoleta_por_alteracao_do_ledger_e_por_virada_do_dia(cen):
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=100)
    _transferir(cen, "Banco", "Reserva", 100)                                   # outra operação muda o Ledger
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, RevisaoDesatualizada)
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"], data=T0,
                                    valor_centavos=100)
    amanha = ServicoTransferencias(cen.repo, hoje=lambda: date(2026, 12, 1))
    _recusa(cen, lambda: amanha.confirmar(operation_id=cen.novo(), previa=previa), None, RevisaoDesatualizada)


# ================================================================== estorno
def test_estorno_cria_registro_novo_preserva_a_transferencia_e_devolve_na_data_do_estorno(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_500))
    total0 = _total(cen)
    marcas = cen.marcas()
    r = _estornar(cen, tid, data=D, motivo="Lancada por engano")
    led = _led(cen)
    assert len(led.transferencias) == 1 and led.transferencias[0].id == tid        # a original permanece
    e = led.estornos_transferencia[0]
    assert (e.id, e.transferencia_id, e.data, e.valor, e.motivo) == (
        r.dados["estorno_id"], tid, D, Decimal("25.00"), "Lancada por engano")
    assert _s(cen, "Caixa") == Decimal("100.00") and _s(cen, "Banco") == Decimal("500.00")
    assert _s(cen, "Caixa", date(2026, 11, 24)) == Decimal("75.00")                # entre as duas datas: a saída continua
    assert _s(cen, "Caixa", D) == Decimal("100.00") and _s(cen, "Banco", D) == Decimal("500.00")
    assert _total(cen) == total0 and _total(cen, date(2026, 11, 24)) == total0
    assert cen.marcas()[0] == marcas[0] + 1 and _tipos(cen)[-1] == ESTORNO


def test_estorno_duplicado_data_invalida_e_transferencia_inexistente_nao_gravam(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_500))
    _recusa(cen, lambda: _estornar(cen, tid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _estornar(cen, tid, data=date(2026, 11, 19)), "anterior a data da transferencia")
    _recusa(cen, lambda: _estornar(cen, tid, motivo=" "), "motivo")
    _recusa(cen, lambda: _estornar(cen, g.uid("nao-existe")), "transferencia: inexistente")
    _estornar(cen, tid, data=T0)                                                 # no mesmo dia da transferência: aceito
    _recusa(cen, lambda: _estornar(cen, tid), "transferencia ja estornada")
    assert _s(cen, "Caixa", T0) == Decimal("100.00")                             # estorno no próprio dia: sem efeito no saldo


def test_estorno_nao_e_bloqueado_por_conta_inativada_depois(cen):
    tid = _tid(_transferir(cen, "Caixa", "Reserva", 500))
    _desativar(cen, "Reserva")
    _estornar(cen, tid)
    assert _s(cen, "Reserva") == Decimal("10.00") and _s(cen, "Caixa") == Decimal("100.00")


def test_estorno_que_deixa_a_conta_de_destino_negativa_exige_confirmacao(cen):
    t1 = _tid(_transferir(cen, "Caixa", "Reserva", 8_000))                         # Reserva 90,00; Caixa 20,00
    _transferir(cen, "Reserva", "Banco", 8_500, data=date(2026, 11, 22))           # Reserva 5,00
    previa = cen.tf.previa_estorno(transferencia_id=t1, data=D, motivo="Engano")
    assert previa.exige_confirmacao and previa.motivo_confirmacao == MOTIVO_SALDO_NEGATIVO
    reserva = next(c for c in previa.contas if c.nome == "Reserva")
    assert (reserva.hoje_antes, reserva.hoje_depois) == (500, -7_500)
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert _s(cen, "Reserva") == Decimal("-75.00") and _s(cen, "Caixa") == Decimal("100.00")


def test_estorno_replay_conflito_e_previa_obsoleta(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 100))
    previa = cen.tf.previa_estorno(transferencia_id=tid, data=D, motivo="a")
    outra = cen.tf.previa_estorno(transferencia_id=tid, data=D, motivo="b")
    cen.tf.confirmar(operation_id=op(8100), previa=previa)
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=op(8100), previa=previa).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.tf.confirmar(operation_id=op(8100), previa=outra)
    assert cen.marcas() == marcas


# ================================================================== correção
def test_correcao_de_valor_e_estorno_mais_nova_transferencia_na_mesma_data_numa_so_operacao(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    total0, marcas = _total(cen), cen.marcas()
    r = _corrigir(cen, tid, valor=3_000, obs="Valor certo")
    led = _led(cen)
    assert len(led.transferencias) == 2 and len(led.estornos_transferencia) == 1
    nova = next(t for t in led.transferencias if t.id != tid)
    assert (nova.id, nova.data, nova.valor, nova.corrige_id, nova.observacao) == (
        r.dados["transferencia_id"], D, Decimal("30.00"), tid, "Valor certo")
    assert led.estornos_transferencia[0].data == D and led.estornos_transferencia[0].transferencia_id == tid
    assert _s(cen, "Caixa") == Decimal("70.00") and _s(cen, "Banco") == Decimal("530.00")
    assert _s(cen, "Caixa", date(2026, 11, 24)) == Decimal("80.00")                # a original ainda vale até a correção
    assert _total(cen) == total0 and _total(cen, date(2026, 11, 24)) == total0
    assert cen.marcas()[0] == marcas[0] + 1 and _tipos(cen)[-1] == CORRECAO       # uma única operação


def test_correcao_de_origem_e_destino_com_quatro_contas_distintas(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    previa = cen.tf.previa_correcao(transferencia_id=tid, data=D, motivo="Contas trocadas",
                                    conta_origem_id=cen.id["Reserva"], conta_destino_id=cen.id["Tardia"], valor_centavos=500)
    assert [c.nome for c in previa.contas] == ["Caixa", "Banco", "Reserva", "Tardia"]
    esperado = [(8_000, 10_000), (52_000, 50_000), (1_000, 500), (20_000, 20_500)]
    assert [(c.hoje_antes, c.hoje_depois) for c in previa.contas] == esperado
    assert [(c.data_antes, c.data_depois) for c in previa.contas] == esperado
    total0 = _total(cen)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa)
    assert (_s(cen, "Caixa"), _s(cen, "Banco"), _s(cen, "Reserva"), _s(cen, "Tardia")) == (
        Decimal("100.00"), Decimal("500.00"), Decimal("5.00"), Decimal("205.00"))
    assert _total(cen) == total0


@pytest.mark.parametrize("o,d", [("Banco", "Caixa"), ("Caixa", "Reserva"), ("Reserva", "Banco")])
def test_correcao_de_so_uma_ponta_ou_invertida_move_saldos_coerentes(cen, o, d):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    total0 = _total(cen)
    _corrigir(cen, tid, o=o, d=d, valor=2_000)
    t = next(x for x in _led(cen).transferencias if x.corrige_id == tid)
    assert (t.conta_origem_id, t.conta_destino_id) == (cen.id[o], cen.id[d])
    assert _total(cen) == total0
    for dia in (date(2026, 11, 19), T0, date(2026, 11, 24), D, HOJE):
        assert _total(cen, dia) == total0                                          # o consolidado nunca muda em nenhuma data


def test_correcao_recusas_nao_gravam(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    _recusa(cen, lambda: _corrigir(cen, tid, valor=2_000), "correcao sem alteracao")
    _recusa(cen, lambda: _corrigir(cen, tid, o="Caixa", d="Caixa"), "origem e destino iguais")
    _recusa(cen, lambda: _corrigir(cen, tid, data=date(2026, 11, 19)), "anterior a data da transferencia")
    _recusa(cen, lambda: _corrigir(cen, tid, data=date(2026, 12, 1)), "data futura")
    _recusa(cen, lambda: _corrigir(cen, tid, motivo=" "), "motivo")
    _recusa(cen, lambda: _corrigir(cen, tid, valor=0), "valor_centavos")
    _recusa(cen, lambda: _corrigir(cen, g.uid("nao-existe")), "transferencia: inexistente")
    _estornar(cen, tid)
    _recusa(cen, lambda: _corrigir(cen, tid), "transferencia ja estornada")


def test_correcao_para_conta_inativa_e_recusada_e_o_estorno_nao_fica_isolado(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    _desativar(cen, "Reserva")
    _recusa(cen, lambda: _corrigir(cen, tid, d="Reserva"), "conta de destino: inativo")
    assert _led(cen).estornos_transferencia == () and len(_led(cen).transferencias) == 1


def test_correcao_para_data_anterior_a_abertura_da_conta_nova_e_recusada_sem_estorno_isolado(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=date(2026, 11, 5)))
    _recusa(cen, lambda: _corrigir(cen, tid, d="Tardia", data=date(2026, 11, 9)), "anterior a abertura da conta")
    assert _led(cen).estornos_transferencia == ()


def test_correcao_com_saldo_negativo_em_qualquer_das_quatro_contas_exige_confirmacao(cen):
    t1 = _tid(_transferir(cen, "Caixa", "Reserva", 8_000))                         # Reserva 90,00
    _transferir(cen, "Reserva", "Banco", 8_500, data=date(2026, 11, 22))          # Reserva 5,00
    # Corrigir t1 para Caixa -> Tardia: o estorno tira 80,00 da Reserva (que só tem 5,00): negativa por causa do estorno.
    previa = cen.tf.previa_correcao(transferencia_id=t1, data=D, motivo="Destino errado", conta_origem_id=cen.id["Caixa"],
                                    conta_destino_id=cen.id["Tardia"], valor_centavos=8_000)
    assert previa.exige_confirmacao
    reserva = next(c for c in previa.contas if c.nome == "Reserva")
    assert reserva.hoje_depois == -7_500
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)
    cen.tf.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    # e por causa da transferência nova: a conta de origem nova não tem saldo
    nova = next(t for t in _led(cen).transferencias if t.corrige_id == t1)
    previa2 = cen.tf.previa_correcao(transferencia_id=nova.id, data=D, motivo="Valor", conta_origem_id=cen.id["Reserva"],
                                     conta_destino_id=cen.id["Caixa"], valor_centavos=900)
    assert previa2.exige_confirmacao and any(c.hoje_depois < 0 for c in previa2.contas)


def test_correcao_replay_e_conflito(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    previa = cen.tf.previa_correcao(transferencia_id=tid, data=D, motivo="a", conta_origem_id=cen.id["Caixa"],
                                    conta_destino_id=cen.id["Banco"], valor_centavos=3_000)
    outra = cen.tf.previa_correcao(transferencia_id=tid, data=D, motivo="a", conta_origem_id=cen.id["Caixa"],
                                   conta_destino_id=cen.id["Banco"], valor_centavos=3_100)
    cen.tf.confirmar(operation_id=op(8200), previa=previa)
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=op(8200), previa=previa).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        cen.tf.confirmar(operation_id=op(8200), previa=outra)


def test_transferencia_corrigida_pode_ser_estornada_e_a_original_nao(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    nova = _tid(_corrigir(cen, tid))
    _recusa(cen, lambda: _estornar(cen, tid), "transferencia ja estornada")
    _estornar(cen, nova)
    assert _s(cen, "Caixa") == Decimal("100.00") and _s(cen, "Banco") == Decimal("500.00")


# ================================================================== atomicidade, auditoria, testemunha, história pendente
def test_falha_antes_do_commit_nao_deixa_estorno_nem_transferencia_substituta(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    for ponto in ANTES_DO_COMMIT:
        previa = cen.tf.previa_correcao(transferencia_id=tid, data=D, motivo="Engano", conta_origem_id=cen.id["Caixa"],
                                        conta_destino_id=cen.id["Banco"], valor_centavos=3_000)
        marcas = cen.marcas()
        _falhar_em(cen.repo, ponto)
        with pytest.raises(Falha):
            cen.tf.confirmar(operation_id=op(8300), previa=previa)
        cen.repo._gancho = lambda nome: None
        assert cen.marcas() == marcas and _led(cen).estornos_transferencia == () and len(_led(cen).transferencias) == 1


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_correcao_vale_inteira_e_a_repeticao_e_replay(cen, ponto):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    previa = cen.tf.previa_correcao(transferencia_id=tid, data=D, motivo="Engano", conta_origem_id=cen.id["Caixa"],
                                    conta_destino_id=cen.id["Banco"], valor_centavos=3_000)
    _falhar_em(cen.repo, ponto)
    with pytest.raises(Falha):
        cen.tf.confirmar(operation_id=op(8301), previa=previa)
    cen.repo._gancho = lambda nome: None
    led = _led(cen)
    assert len(led.estornos_transferencia) == 1 and len(led.transferencias) == 2        # as duas partes, juntas
    marcas = cen.marcas()
    assert cen.tf.confirmar(operation_id=op(8301), previa=previa).replay is True and cen.marcas() == marcas


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_no_registro_e_no_estorno_nao_grava(cen, ponto):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    for chamada in (lambda n: _transferir(cen, n=n), lambda n: _estornar(cen, tid, n=n)):
        marcas = cen.marcas()
        _falhar_em(cen.repo, ponto)
        with pytest.raises(Falha):
            chamada(op(8302))
        cen.repo._gancho = lambda nome: None
        assert cen.marcas() == marcas


def test_integridade_auditoria_e_testemunha_depois_de_operacoes_e_recusas(cen, tmp_path):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000))
    _recusa(cen, lambda: _transferir(cen, "Caixa", "Caixa"), "iguais")
    nova = _tid(_corrigir(cen, tid))
    _recusa(cen, lambda: _estornar(cen, tid), "ja estornada")
    _estornar(cen, nova)
    assert _tipos(cen)[-3:] == [REGISTRO, CORRECAO, ESTORNO]
    v = cen.repo.verificar_integridade()
    assert v["integrity_check"] == ["ok"] and v["foreign_key_violacoes"] == 0
    with RepositorioSqlite.abrir(tmp_path / "fin04.sqlite") as r2:                # cadeia e testemunha conferidas na abertura
        assert r2.carregar().revisao == cen.repo.carregar().revisao


def test_operacoes_ficam_bloqueadas_durante_a_pendencia_de_historia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        e = r.carregar()
        u = g.uid
        svc = ServicoTransferencias(r, hoje=lambda: HOJE)
        pedido = {"conta_origem_id": u("a"), "conta_destino_id": u("b"), "data": "2026-11-20", "valor_centavos": 100,
                  "observacao": ""}
        previa = PreviaTransferencia(REGISTRO, pedido, HOJE, e.revisao, e.cabeca, date(2026, 11, 20),
                                     selo=_selo(REGISTRO, pedido))
        with pytest.raises(HistoriaPendente):
            svc.confirmar(operation_id=op(8400), previa=previa)
        e2 = r.carregar()
        assert (e2.revisao, e2.cabeca) == (e.revisao, e.cabeca)


# ================================================================== consultas: extratos, histórico, posição
def test_extratos_das_duas_contas_mostram_transferencia_e_estorno_e_conferem_com_o_saldo_real(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_500))
    _estornar(cen, tid)
    caixa, banco = cen.cs.extrato_conta(cen.id["Caixa"]), cen.cs.extrato_conta(cen.id["Banco"])
    assert [l.tipo for l in caixa.linhas if "TRANSFERENCIA" in l.tipo] == [
        EXTRATO_TRANSFERENCIA_ENVIADA, EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA]
    assert [l.tipo for l in banco.linhas if "TRANSFERENCIA" in l.tipo] == [
        EXTRATO_TRANSFERENCIA_RECEBIDA, EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA]
    assert caixa.saldo_atual_centavos == 10_000 and banco.saldo_atual_centavos == 50_000
    adaptador = AdaptadorConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    assert adaptador.consultar_extrato(cen.id["Caixa"]).saldo_atual == "R$ 100,00"      # confere cada saldo com saldo_real


def test_posicao_pendencias_e_totais_nao_sao_inflados_por_transferencias(cen):
    cons = AdaptadorConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    antes = cons.consultar_posicao()
    n_entradas, n_pag = len(_led(cen).entradas), len(_led(cen).pagamentos)
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_500))
    _corrigir(cen, tid, valor=1_000)
    pos = cons.consultar_posicao()
    assert pos.saldo_real_consolidado_centavos == antes.saldo_real_consolidado_centavos
    assert pos.total_pendencias_fornecedores_centavos == antes.total_pendencias_fornecedores_centavos
    assert pos.disponivel_operacional_centavos == antes.disponivel_operacional_centavos
    assert (len(_led(cen).entradas), len(_led(cen).pagamentos)) == (n_entradas, n_pag)
    por_conta = {c.nome: c.saldo_real_centavos for c in pos.contas}
    assert por_conta["Caixa"] == 9_000 and por_conta["Banco"] == 51_000


def test_historico_de_pagamentos_e_entradas_nao_recebe_transferencias(cen):
    _transferir(cen, "Caixa", "Banco", 2_500)
    cons = AdaptadorConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    assert cons.consultar_historico().itens == () and cons.consultar_entradas().itens == ()


def test_consultar_transferencias_lista_estado_vinculos_e_ordem(cen):
    t1 = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=T0))
    t2 = _tid(_corrigir(cen, t1, valor=3_000))
    t3 = _tid(_transferir(cen, "Banco", "Reserva", 700, data=date(2026, 11, 22)))
    _estornar(cen, t3, data=date(2026, 11, 28))
    linhas = cen.tf.consultar_transferencias()
    assert [l.transferencia_id for l in linhas] == [t2, t3, t1]                    # mais recente primeiro (25/11, 22/11, 20/11)
    por_id = {l.transferencia_id: l for l in linhas}
    assert (por_id[t1].estornada, por_id[t1].estorno_de_correcao, por_id[t1].corrigida_por_id) == (True, True, t2)
    assert (por_id[t2].estornada, por_id[t2].corrige_id, por_id[t2].valor_centavos) == (False, t1, 3_000)
    assert (por_id[t3].estornada, por_id[t3].estorno_de_correcao, por_id[t3].data_estorno) == (True, False, date(2026, 11, 28))
    assert (por_id[t3].origem, por_id[t3].destino) == ("Banco", "Reserva")


# ================================================================== reforço (sobreviventes da primeira campanha de mutação)
def test_abertura_da_conta_de_origem_tambem_limita_a_data(cen):
    _recusa(cen, lambda: _transferir(cen, "Tardia", "Caixa", 500, data=date(2026, 11, 9)), "anterior a abertura da conta")
    _recusa(cen, lambda: _transferir(cen, "Caixa", "Tardia", 500, data=date(2026, 11, 9)), "anterior a abertura da conta")


def test_saldo_negativo_so_hoje_exige_confirmacao_mesmo_com_saldo_positivo_na_data_efetiva(cen):
    _transferir(cen, "Caixa", "Banco", 9_000, data=date(2026, 11, 21))             # Caixa: 100,00 - 90,00 = 10,00 hoje
    previa = cen.tf.previa_registro(conta_origem_id=cen.id["Caixa"], conta_destino_id=cen.id["Banco"],
                                    data=date(2026, 11, 20), valor_centavos=5_000, observacao="")
    c = next(x for x in previa.contas if x.nome == "Caixa")
    assert c.data_depois == 5_000 and c.hoje_depois == -4_000                     # positivo na data, negativo hoje
    assert previa.exige_confirmacao and previa.token_confirmacao
    _recusa(cen, lambda: cen.tf.confirmar(operation_id=cen.novo(), previa=previa), None, ConfirmacaoDeSaldoNegativoInvalida)


def test_tipos_de_transferencia_sao_financeiros_e_nao_cadastrais():
    from casa_v2.persistencia import repositorio as rp
    for t in (REGISTRO, ESTORNO, CORRECAO):
        assert t in rp.TIPOS_FINANCEIROS and t not in rp.TIPOS_CADASTRAIS
