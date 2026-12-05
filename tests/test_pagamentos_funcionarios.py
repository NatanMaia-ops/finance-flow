"""DEV-01B2: pagamentos de funcionários (prévia financeira, confirmação de saldo negativo, idempotência, integração B0).

Só dados sintéticos, em bancos temporários. Regras de negócio: docs/REGRAS_FUNCIONARIOS.md (P1 a P6). Estorno é do B3.

Cenário padrão: conta0 abre em 2026-01-01 com 100,00 e recebe uma entrada de 50,00 em 2026-03-01 (saldo real de hoje,
2026-10-13: 150,00; em 2026-02-01: 100,00). Valores em centavos inteiros.
"""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid5

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.pagamentos_funcionarios import (
    MAX_CENTAVOS, MAX_OBSERVACAO, ConfirmacaoDeSaldoNegativoInvalida, PreviaPagamento, ServicoPagamentosFuncionarios,
)
from casa_v2.aplicacao.recuperacao import ServicoRecuperacao
from casa_v2.aplicacao.servicos import ServicoFinanceiro, hash_pedido
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia.repositorio import (
    HistoriaPendente, IdempotenciaConflito, OperacaoDescartada, RepositorioError, RepositorioSqlite, RevisaoDesatualizada,
)
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _evento_legado, _liberar, _marcas

HOJE = date(2026, 10, 13)
AGORA = "2026-10-13T12:00:00+00:00"
CONTA, MEIO, CATEGORIA = g.uid("conta0"), g.uid("pix"), g.uid("cat0")


# ------------------------------------------------------------------ apoio

def _ledger_base(**ajustes):
    base = g.base()
    contas = (domain.ContaFinanceira(CONTA, "Caixa", "caixa", Decimal("100.00"), g.CORTE), base.contas[1])
    entrada = domain.Entrada(g.uid("ent1"), date(2026, 3, 1), CONTA, MEIO, Decimal("50.00"), "Entrada sintetica")
    return replace(base, contas=contas, entradas=(entrada,), **ajustes)


def _montar(repo, ledger=None):
    semear(repo, ledger or _ledger_base())
    return ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]


def _servico(repo, hoje=HOJE):
    return ServicoPagamentosFuncionarios(repo, hoje=lambda: hoje, agora=lambda: AGORA)


def _pedido(fid, **kw):
    base = dict(funcionario_id=fid, conta_id=CONTA, meio_id=MEIO, categoria_id=CATEGORIA, data=HOJE,
                valor_centavos=5_000, observacao="")
    base.update(kw)
    return base


def _previa(svc, fid, **kw):
    return svc.previa_pagamento(**_pedido(fid, **kw))


def _pagar(svc, fid, n=10, confirmacao=None, **kw):
    previa = _previa(svc, fid, **kw)
    return svc.registrar_pagamento(operation_id=op(n), previa=previa, confirmacao=confirmacao or previa.token_confirmacao)


def _ledger(repo):
    return repo.carregar().ledger


def _saldo(repo, referencia=HOJE):
    return calc.saldo_real(_ledger(repo), CONTA, referencia)


# ================================================================== pagamento válido

def test_pagamento_valido_registra_obrigacao_tecnica_pagamento_e_operacao_uma_unica_vez(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    antes = _saldo(repo)
    res = _pagar(svc, fid, valor_centavos=12_345, observacao="Adiantamento")
    assert not res.replay
    led = _ledger(repo)
    ob, pg, opr = led.obrigacoes[-1], led.pagamentos[-1], led.operacoes[-1]
    assert (ob.natureza, ob.funcionario_id, ob.fornecedor_id, ob.categoria_id) == (
        "pagamento_avulso_funcionario", fid, None, CATEGORIA)
    assert ob.valor_original == Decimal("123.45") and ob.data_origem == ob.vencimento == HOJE
    assert (pg.valor, pg.data, pg.conta_id, pg.meio_id, pg.observacao) == (Decimal("123.45"), HOJE, CONTA, MEIO,
                                                                            "Adiantamento")
    assert pg.obrigacao_id == ob.id and pg.operacao_id == opr.id
    assert (opr.tipo, opr.requisicao_versao, opr.criado_em, opr.obrigacao_id, opr.pagamento_id) == (
        "pagamento_avulso_funcionario", 1, AGORA, ob.id, pg.id)
    assert res.dados == {"obrigacao_id": ob.id, "pagamento_id": pg.id, "operacao_id": opr.id, "valor_centavos": 12_345,
                         "data": HOJE.isoformat()}
    assert _saldo(repo) == antes - Decimal("123.45")                                 # o saldo real cai o valor exato
    domain.validate_ledger(led)
    assert len(led.pagamentos) == 1 and repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_pagamentos_sucessivos_acumulam_no_saldo_e_a_previa_seguinte_parte_do_saldo_novo(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    _pagar(svc, fid, 10, valor_centavos=4_000)
    segunda = _previa(svc, fid, valor_centavos=3_000)
    assert segunda.saldo_real_hoje_centavos == 11_000 and segunda.saldo_projetado_hoje_centavos == 8_000


def test_valores_em_centavos_inteiros_sem_float_e_um_centavo_exato(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    antes = _saldo(repo)
    previa = _previa(svc, fid, valor_centavos=1)
    assert isinstance(previa.saldo_projetado_hoje_centavos, int) and previa.saldo_projetado_hoje_centavos == 14_999
    svc.registrar_pagamento(operation_id=op(10), previa=previa)
    assert _saldo(repo) == antes - Decimal("0.01") and isinstance(_ledger(repo).pagamentos[-1].valor, Decimal)


@pytest.mark.parametrize("valor", [0, -1, 1.5, 100.0, "100", None, True, False, MAX_CENTAVOS + 1])
def test_valor_que_nao_e_centavo_inteiro_positivo_e_recusado_sem_escrever(repo, valor):
    fid = _montar(repo)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError):
        _servico(repo).previa_pagamento(**_pedido(fid, valor_centavos=valor))
    assert _marcas(repo) == antes


# ================================================================== datas (P4, P5)

def test_data_futura_e_recusada_na_previa_e_na_confirmacao_sem_escrever(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    amanha = HOJE + timedelta(days=1)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError, match="futura"):
        _previa(svc, fid, data=amanha)
    previa = _previa(svc, fid)                                                       # uma previa valida, adulterada
    with pytest.raises(domain.ValidationError, match="futura"):
        svc.registrar_pagamento(operation_id=op(10), previa=replace(previa, data=amanha))
    assert _marcas(repo) == antes


def test_pagamento_anterior_a_abertura_da_conta_e_recusado(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError, match="abertura"):
        _previa(svc, fid, data=g.CORTE - timedelta(days=1))
    previa = _previa(svc, fid)
    with pytest.raises(domain.ValidationError, match="abertura"):
        svc.registrar_pagamento(operation_id=op(10), previa=replace(previa, data=g.CORTE - timedelta(days=1)))
    assert _marcas(repo) == antes


@pytest.mark.parametrize("data", [g.CORTE, date(2026, 2, 1), HOJE - timedelta(days=1), HOJE])
def test_pagamento_retroativo_desde_a_abertura_ate_hoje_e_permitido(repo, data):
    fid = _montar(repo)
    svc = _servico(repo)
    res = _pagar(svc, fid, valor_centavos=1_000, data=data)
    assert not res.replay and _ledger(repo).pagamentos[-1].data == data


def test_data_deve_ser_date_e_nao_datetime(repo):
    from datetime import datetime
    fid = _montar(repo)
    for data in (datetime(2026, 10, 13, 8, 0), "2026-10-13", None):
        with pytest.raises(domain.ValidationError):
            _servico(repo).previa_pagamento(**_pedido(fid, data=data))


# ================================================================== saldos projetados e confirmação (P1, P2, P3)

def test_previa_positiva_mostra_os_dois_saldos_e_nao_exige_confirmacao(repo):
    fid = _montar(repo)
    previa = _previa(_servico(repo), fid, valor_centavos=4_000)
    assert (previa.saldo_real_hoje_centavos, previa.saldo_projetado_hoje_centavos,
            previa.saldo_projetado_na_data_centavos) == (15_000, 11_000, 11_000)
    assert previa.exige_confirmacao is False and previa.token_confirmacao is None
    assert previa.referencia == HOJE


def test_previa_negativa_exige_confirmacao_e_traz_token_amarrado(repo):
    fid = _montar(repo)
    previa = _previa(_servico(repo), fid, valor_centavos=20_000)
    assert previa.saldo_projetado_hoje_centavos == -5_000 and previa.exige_confirmacao is True
    assert isinstance(previa.token_confirmacao, str) and len(previa.token_confirmacao) == 64


def test_saldo_de_hoje_continua_sendo_o_campo_principal_mas_negativo_na_data_agora_exige_confirmacao(repo):
    """Retroativo que fica negativo NA DATA mas positivo HOJE. Contrato anterior (P2 e P3): so informava. FIN-04B: o saldo
    negativo CRIADO em data relevante exige confirmacao; os campos de hoje e da data seguem iguais."""
    fid = _montar(repo)
    previa = _previa(_servico(repo), fid, data=date(2026, 2, 1), valor_centavos=12_000)
    assert previa.saldo_projetado_na_data_centavos == -2_000                         # 100,00 - 120,00 em 2026-02-01
    assert previa.saldo_projetado_hoje_centavos == 3_000                              # 150,00 - 120,00 hoje
    assert previa.exige_confirmacao is True and previa.token_confirmacao is not None
    assert (previa.contas[0].pior_data, previa.contas[0].pior_depois) == (date(2026, 2, 1), -2_000)


def test_retroativo_positivo_na_data_mas_negativo_hoje_por_saidas_posteriores_exige_confirmacao(repo):
    """P2: a referência principal é HOJE. Uma saída posterior à data do retroativo pode deixar hoje negativo."""
    fid = _montar(repo)
    svc = _servico(repo)
    _pagar(svc, fid, 10, data=date(2026, 6, 1), valor_centavos=10_000)               # 150,00 -> 50,00 hoje
    previa = _previa(svc, fid, data=date(2026, 2, 1), valor_centavos=6_000)
    assert previa.saldo_projetado_na_data_centavos == 4_000                           # 100,00 - 60,00 em 2026-02-01
    assert previa.saldo_projetado_hoje_centavos == -1_000                              # 50,00 - 60,00 hoje
    assert previa.exige_confirmacao is True and previa.token_confirmacao is not None


def test_saldo_projetado_exatamente_zero_nao_exige_confirmacao(repo):
    """Só o negativo exige confirmação (P1): zerar a conta é permitido sem aviso."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=15_000)                                 # 150,00 de saldo de hoje
    assert previa.saldo_projetado_hoje_centavos == 0 and previa.exige_confirmacao is False
    assert not svc.registrar_pagamento(operation_id=op(10), previa=previa).replay and _saldo(repo) == Decimal("0.00")
    um_centavo_a_mais = _previa(svc, fid, valor_centavos=1)                           # agora o saldo e 0,00: fica -0,01
    assert um_centavo_a_mais.saldo_projetado_hoje_centavos == -1 and um_centavo_a_mais.exige_confirmacao is True


def test_saldo_negativo_nao_e_bloqueado_mas_exige_confirmacao_valida(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=20_000)
    res = svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=previa.token_confirmacao)
    assert not res.replay and _saldo(repo) == Decimal("-50.00")


@pytest.mark.parametrize("confirmacao", [None, "0" * 64, "a" * 64])
def test_confirmacao_ausente_ou_incompativel_e_recusada_sem_escrever(repo, confirmacao):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=20_000)
    antes = _marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=confirmacao)
    assert _marcas(repo) == antes
    assert not svc.registrar_pagamento(operation_id=op(10), previa=previa,
                                       confirmacao=previa.token_confirmacao).replay   # o id nao foi consumido


@pytest.mark.parametrize("confirmacao", [True, False, 1, "sim", "A" * 64, "a" * 63, b"a" * 64, ["x"]])
def test_confirmacao_que_nao_e_o_token_da_previa_e_recusada_no_formato(repo, confirmacao):
    """Um booleano ou texto qualquer nao comprova nada: so o token (64 hexadecimais) da previa."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=20_000)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError):
        svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=confirmacao)
    assert _marcas(repo) == antes


def test_token_de_outra_previa_nao_confirma_este_pedido(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    de_outra = _previa(svc, fid, valor_centavos=30_000)                              # outro valor
    desta = _previa(svc, fid, valor_centavos=20_000)
    outra_data = _previa(svc, fid, valor_centavos=20_000, data=HOJE - timedelta(days=1))
    antes = _marcas(repo)
    for token in (de_outra.token_confirmacao, outra_data.token_confirmacao):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            svc.registrar_pagamento(operation_id=op(10), previa=desta, confirmacao=token)
    assert _marcas(repo) == antes


def test_a_conta_entra_no_token_a_confirmacao_de_uma_conta_nao_vale_para_outra(repo):
    base = _ledger_base()
    pequena = replace(base.contas[1], saldo_abertura=Decimal("10.00"))                # conta1 tambem fica negativa
    fid = _montar(repo, replace(base, contas=(base.contas[0], pequena)))
    svc = _servico(repo)
    c0 = _previa(svc, fid, valor_centavos=20_000)
    c1 = _previa(svc, fid, conta_id=pequena.id, valor_centavos=20_000)
    assert c0.exige_confirmacao and c1.exige_confirmacao and c0.token_confirmacao != c1.token_confirmacao
    antes = _marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=c1, confirmacao=c0.token_confirmacao)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=c0, confirmacao=c1.token_confirmacao)
    assert _marcas(repo) == antes
    assert not svc.registrar_pagamento(operation_id=op(10), previa=c1, confirmacao=c1.token_confirmacao).replay


def test_previa_forjada_dizendo_que_nao_exige_confirmacao_nao_engana_o_servico(repo):
    """O servico recalcula a necessidade de confirmacao do Ledger; o campo da previa nao e confiado."""
    fid = _montar(repo)
    svc = _servico(repo)
    verdadeira = _previa(svc, fid, valor_centavos=20_000)
    forjada = replace(verdadeira, exige_confirmacao=False, token_confirmacao=None, saldo_projetado_hoje_centavos=1)
    antes = _marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=forjada)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):                           # nem com um token que nao e o dela
        svc.registrar_pagamento(operation_id=op(10), previa=forjada, confirmacao="d" * 64)
    assert _marcas(repo) == antes


def test_previa_positiva_alterada_para_negativa_exige_a_confirmacao_do_novo_pedido(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    positiva = _previa(svc, fid, valor_centavos=4_000)
    adulterada = replace(positiva, valor_centavos=40_000)                             # agora negativa
    antes = _marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=adulterada)
    assert _marcas(repo) == antes


def test_token_desnecessario_e_ignorado_quando_nao_ha_saldo_negativo(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    assert not svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao="e" * 64).replay


def test_confirmacao_nao_e_valida_depois_que_o_estado_financeiro_muda(repo):
    """A prévia e o token vêm de um estado; se outra operação avança a cadeia, tudo fica obsoleto."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=20_000)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Outra operacao")   # a cadeia avanca
    antes = _marcas(repo)
    with pytest.raises(RevisaoDesatualizada):
        svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=previa.token_confirmacao)
    assert _marcas(repo) == antes


def test_o_dia_que_muda_entre_a_previa_e_a_confirmacao_torna_a_previa_obsoleta(repo):
    fid = _montar(repo)
    relogio = [HOJE]
    svc = ServicoPagamentosFuncionarios(repo, hoje=lambda: relogio[0], agora=lambda: AGORA)
    previa = _previa(svc, fid, valor_centavos=4_000)
    relogio[0] = HOJE + timedelta(days=1)
    antes = _marcas(repo)
    with pytest.raises(RevisaoDesatualizada, match="dia"):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    assert _marcas(repo) == antes
    assert _previa(svc, fid, data=HOJE, valor_centavos=4_000).referencia == HOJE + timedelta(days=1)


def test_o_relogio_injetavel_define_hoje_e_deve_devolver_date(repo):
    fid = _montar(repo)
    with pytest.raises(domain.ValidationError, match="relogio"):
        ServicoPagamentosFuncionarios(repo, hoje=lambda: "2026-10-13").previa_pagamento(**_pedido(fid))
    ontem = HOJE - timedelta(days=1)
    previa = ServicoPagamentosFuncionarios(repo, hoje=lambda: ontem).previa_pagamento(**_pedido(fid, data=ontem))
    assert previa.referencia == ontem
    with pytest.raises(domain.ValidationError, match="futura"):                        # com "hoje" = ontem, hoje e futuro
        ServicoPagamentosFuncionarios(repo, hoje=lambda: ontem).previa_pagamento(**_pedido(fid, data=HOJE))


# ================================================================== cheques (P6)

def _com_cheque_pendente(repo, valor="500.00"):
    base = _ledger_base()
    ob = domain.Obrigacao(g.uid("ob-ch"), date(2026, 3, 1), g.uid("forn0"), CATEGORIA, "Compra com cheque",
                          Decimal(valor), date(2026, 4, 1), "30")
    pg = domain.Pagamento(g.uid("pg-ch"), ob.id, date(2026, 3, 2), CONTA, g.uid("cheque"), Decimal(valor),
                          cheque_numero="123")
    return _montar(repo, replace(base, obrigacoes=(ob,), pagamentos=(pg,)))


def test_cheque_a_compensar_aparece_separado_e_nao_altera_o_saldo_real_nem_dispara_aviso(repo):
    fid = _com_cheque_pendente(repo)                                                  # 500,00 em cheque, nao compensado
    previa = _previa(_servico(repo), fid, valor_centavos=8_000)
    assert previa.saldo_real_hoje_centavos == 15_000                                  # o cheque nao foi descontado
    assert previa.cheques_a_compensar_hoje_centavos == 50_000                         # e aparece a parte
    assert previa.saldo_projetado_hoje_centavos == 7_000 and previa.exige_confirmacao is False


def test_cheque_compensado_passa_a_descontar_do_saldo_real(repo):
    base = _ledger_base()
    ob = domain.Obrigacao(g.uid("ob-ch"), date(2026, 3, 1), g.uid("forn0"), CATEGORIA, "Compra", Decimal("40.00"),
                          date(2026, 4, 1), "30")
    pg = domain.Pagamento(g.uid("pg-ch"), ob.id, date(2026, 3, 2), CONTA, g.uid("cheque"), Decimal("40.00"),
                          cheque_numero="9")
    ev = domain.ChequeEvento(g.uid("ev-ch"), pg.id, domain.TipoChequeEvento.COMPENSACAO, date(2026, 3, 5))
    fid = _montar(repo, replace(base, obrigacoes=(ob,), pagamentos=(pg,), cheque_eventos=(ev,)))
    previa = _previa(_servico(repo), fid, valor_centavos=1_000)
    assert previa.saldo_real_hoje_centavos == 11_000 and previa.cheques_a_compensar_hoje_centavos == 0


def test_pagamento_de_funcionario_em_cheque_e_proibido(repo):
    fid = _montar(repo)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError, match="cheque"):
        _servico(repo).previa_pagamento(**_pedido(fid, meio_id=g.uid("cheque")))
    assert _marcas(repo) == antes


# ================================================================== recusas de pedido

def test_funcionario_conta_meio_ou_categoria_inexistentes_sao_recusados(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    for campo in ("funcionario_id", "conta_id", "meio_id", "categoria_id"):
        with pytest.raises(domain.ValidationError, match="inexistente"):
            svc.previa_pagamento(**_pedido(fid, **{campo: g.uid("nao-existe")}))


@pytest.mark.parametrize("campo", ["funcionario_id", "conta_id", "meio_id", "categoria_id"])
@pytest.mark.parametrize("valor", ["", "nao-e-uuid", None, 5, "A" * 36])
def test_ids_que_nao_sao_uuid_canonico_sao_recusados(repo, campo, valor):
    fid = _montar(repo)
    with pytest.raises(domain.ValidationError):
        _servico(repo).previa_pagamento(**_pedido(fid, **{campo: valor}))


def test_cadastros_inativos_sao_recusados_decisao_conservadora(repo):
    base = _ledger_base()
    inativos = replace(base,
                       contas=(replace(base.contas[0], ativo=False), base.contas[1]),
                       meios=(replace(base.meios[0], ativo=False),) + base.meios[1:],
                       categorias=(replace(base.categorias[0], ativo=False),) + base.categorias[1:])
    fid = _montar(repo, inativos)
    svc = _servico(repo)
    for campo, valor in (("conta_id", CONTA), ("meio_id", MEIO), ("categoria_id", CATEGORIA)):
        with pytest.raises(domain.ValidationError, match="inativo"):
            svc.previa_pagamento(**_pedido(fid, **{campo: valor}))
    ServicoFuncionarios(repo).alterar_situacao_funcionario(
        operation_id=op(5), funcionario_id=fid, ativo=False, esperado_revisao=repo.carregar().revisao,
        esperado_cabeca=repo.carregar().cabeca)
    with pytest.raises(domain.ValidationError, match="inativo"):
        svc.previa_pagamento(**_pedido(fid, conta_id=g.uid("conta1")))


def test_meio_exclusivo_de_entrada_e_recusado(repo):
    base = _ledger_base()
    so_entrada = domain.MeioPagamento(g.uid("so-entrada"), "Deposito", "entrada", True, "comum")
    fid = _montar(repo, replace(base, meios=base.meios + (so_entrada,)))
    with pytest.raises(domain.ValidationError, match="entrada"):
        _servico(repo).previa_pagamento(**_pedido(fid, meio_id=so_entrada.id))


@pytest.mark.parametrize("observacao", [5, None, b"x", "x" * (MAX_OBSERVACAO + 1)])
def test_observacao_invalida_e_recusada(repo, observacao):
    fid = _montar(repo)
    with pytest.raises(domain.ValidationError):
        _servico(repo).previa_pagamento(**_pedido(fid, observacao=observacao))


def test_previa_que_nao_e_previa_ou_com_identidade_malformada_e_recusada(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid)
    antes = _marcas(repo)
    for ruim in (None, {"valor_centavos": 1}, "previa", replace(previa, cabeca="xyz"), replace(previa, cabeca=None),
                 replace(previa, revisao="1"), replace(previa, revisao=True), replace(previa, referencia="2026-10-13")):
        with pytest.raises(domain.ValidationError):
            svc.registrar_pagamento(operation_id=op(10), previa=ruim)
    with pytest.raises(domain.ValidationError):
        svc.registrar_pagamento(operation_id="nao-e-uuid", previa=previa)
    assert _marcas(repo) == antes


# ================================================================== previa nao escreve; obsolescencia

def test_a_previa_nao_escreve_nada_nem_quando_e_recusada(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    antes = _marcas(repo)
    _previa(svc, fid, valor_centavos=20_000)
    _previa(svc, fid, valor_centavos=1)
    with pytest.raises(domain.ValidationError):
        _previa(svc, fid, data=HOJE + timedelta(days=1))
    assert _marcas(repo) == antes


def test_previa_obsoleta_por_revisao_ou_cabeca_nao_autoriza_pagamento_novo(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    antes = _marcas(repo)
    for velha in (replace(previa, revisao=previa.revisao - 1), replace(previa, cabeca="c" * 64),
                  replace(previa, revisao=previa.revisao + 1)):
        with pytest.raises(RevisaoDesatualizada):
            svc.registrar_pagamento(operation_id=op(10), previa=velha)
    assert _marcas(repo) == antes
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Avanca a cadeia")
    with pytest.raises(RevisaoDesatualizada):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)


def test_previa_anterior_a_uma_restauracao_nao_autoriza_pagamento_mesmo_com_a_revisao_coincidente(repo, banco, tmp_path,
                                                                                                  relogio):
    fid = _montar(repo)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc = _servico(repo)
    _pagar(svc, fid, 10, valor_centavos=1_000)
    velha = _previa(svc, fid, valor_centavos=2_000)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        with pytest.raises(RevisaoDesatualizada):
            _servico(r).registrar_pagamento(operation_id=op(11), previa=velha)


# ================================================================== idempotência

def test_replay_do_mesmo_pedido_nao_duplica_o_pagamento(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    primeira = svc.registrar_pagamento(operation_id=op(10), previa=previa)
    antes = _marcas(repo)
    for _ in range(3):
        outra = svc.registrar_pagamento(operation_id=op(10), previa=previa)
        assert outra.replay and outra.dados == primeira.dados and outra.revisao == primeira.revisao
    assert _marcas(repo) == antes and len(_ledger(repo).pagamentos) == 1


def test_replay_vale_mesmo_com_previa_obsoleta_e_sem_a_confirmacao(repo):
    """A idempotencia vem antes: a operacao ja confirmada devolve o resultado, sem exigir de novo a confirmacao."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=20_000)                                # exigia confirmacao
    primeira = svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=previa.token_confirmacao)
    antes = _marcas(repo)
    for confirmacao in (None, "0" * 64, previa.token_confirmacao):                    # previa agora obsoleta
        outra = svc.registrar_pagamento(operation_id=op(10), previa=previa, confirmacao=confirmacao)
        assert outra.replay and outra.dados == primeira.dados
    assert _marcas(repo) == antes


def test_mesmo_operation_id_com_outro_pedido_e_conflito(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    svc.registrar_pagamento(operation_id=op(10), previa=_previa(svc, fid, valor_centavos=4_000))
    outra = _previa(svc, fid, valor_centavos=4_001)
    antes = _marcas(repo)
    with pytest.raises(IdempotenciaConflito):
        svc.registrar_pagamento(operation_id=op(10), previa=outra)
    assert _marcas(repo) == antes and len(_ledger(repo).pagamentos) == 1


def test_o_request_hash_nao_inclui_a_confirmacao_nem_a_previa(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    svc.registrar_pagamento(operation_id=op(10), previa=previa)
    esperado = hash_pedido("registrar_pagamento_funcionario",
                           {"funcionario_id": fid, "conta_id": CONTA, "meio_id": MEIO, "categoria_id": CATEGORIA,
                            "data": HOJE.isoformat(), "valor_centavos": 4_000, "observacao": ""})
    assert _ledger(repo).operacoes[-1].requisicao_hash == esperado
    assert repo._con.execute("SELECT request_hash FROM operacao_registrada WHERE operation_id = ?",
                             (op(10),)).fetchone()[0] == esperado


def test_dois_pagamentos_iguais_com_operation_id_diferentes_sao_dois_pagamentos(repo):
    """Limite documentado: nao ha deduplicacao semantica; a identidade do pedido e o operation_id."""
    fid = _montar(repo)
    svc = _servico(repo)
    _pagar(svc, fid, 10, valor_centavos=1_000)
    _pagar(svc, fid, 11, valor_centavos=1_000)
    assert len(_ledger(repo).pagamentos) == 2


# ================================================================== integração com o B0

def test_o_tipo_e_financeiro_e_nao_cadastral():
    assert "registrar_pagamento_funcionario" in rp.TIPOS_FINANCEIROS
    assert "registrar_pagamento_funcionario" not in rp.TIPOS_CADASTRAIS


def test_historia_pendente_bloqueia_o_pagamento_mas_nao_a_previa_e_a_liberacao_reabre(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    _evento_legado(repo)                                                              # historia indeterminada pendente
    previa = _previa(svc, fid, valor_centavos=4_000)                                 # consulta: permitida
    antes = _marcas(repo)
    with pytest.raises(HistoriaPendente):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    assert _marcas(repo) == antes
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Cadastro permitido")
    _liberar(repo)
    novo = _previa(svc, fid, valor_centavos=4_000)
    assert not svc.registrar_pagamento(operation_id=op(10), previa=novo).replay        # o id nao foi consumido


def test_operation_id_descartado_por_restauracao_e_recusado(repo, banco, tmp_path, relogio):
    fid = _montar(repo)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc = _servico(repo)
    _pagar(svc, fid, 10, valor_centavos=4_000)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s = _servico(r)
        antes = _marcas(r)
        with pytest.raises(OperacaoDescartada):
            s.registrar_pagamento(operation_id=op(10), previa=_previa(s, fid, valor_centavos=4_000))
        assert _marcas(r) == antes and not r.carregar().ledger.pagamentos


def test_a_protecao_de_tabelas_do_b0_continua_valendo_para_o_pagamento_sob_tipo_cadastral(repo):
    """Quem tentar gravar um pagamento de funcionario sob um tipo cadastral durante a pendencia e recusado."""
    fid = _montar(repo)
    svc = _servico(repo)
    _evento_legado(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    r_antes = _marcas(repo)

    def transformar(ledger):
        ob = domain.Obrigacao(g.uid("ob-x"), HOJE, None, CATEGORIA, "x", Decimal("10.00"), HOJE, "A vista",
                              natureza="pagamento_avulso_funcionario", funcionario_id=fid)
        pg = domain.Pagamento(g.uid("pg-x"), ob.id, HOJE, CONTA, MEIO, Decimal("10.00"), operacao_id=g.uid("op-x"))
        opr = domain.Operacao(g.uid("op-x"), "pagamento_avulso_funcionario", 1, "f" * 64, ob.id, pg.id, AGORA)
        return replace(ledger, obrigacoes=ledger.obrigacoes + (ob,), pagamentos=ledger.pagamentos + (pg,),
                       operacoes=ledger.operacoes + (opr,)), {}

    with pytest.raises(HistoriaPendente):
        repo.executar(operation_id=op(99), tipo="cadastrar_funcionario", request_hash="f" * 64, transformar=transformar)
    assert _marcas(repo) == r_antes and not _ledger(repo).pagamentos and previa.valor_centavos == 4_000


def test_posicao_do_servico_financeiro_enxerga_o_pagamento_de_funcionario(repo):
    fid = _montar(repo)
    _pagar(_servico(repo), fid, 10, valor_centavos=4_000)
    contas = {c["conta_id"]: c["saldo_real"] for c in ServicoFinanceiro(repo).posicao(HOJE)["contas"]}
    assert contas[CONTA] == "110.00"


# ================================================================== atomicidade e falhas

@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_deixa_rastro_e_o_id_pode_ser_reusado(repo, ponto):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    antes = _marcas(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    assert _marcas(repo) == antes and not _ledger(repo).pagamentos
    repo._gancho = lambda nome: None
    assert not svc.registrar_pagamento(operation_id=op(10), previa=previa).replay
    assert len(_ledger(repo).pagamentos) == 1


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_operacao_vale_e_repetir_e_replay(repo, ponto):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    repo._gancho = lambda nome: None
    assert len(_ledger(repo).pagamentos) == 1                                        # o commit valeu
    assert svc.registrar_pagamento(operation_id=op(10), previa=previa).replay
    assert len(_ledger(repo).pagamentos) == 1 and repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_falha_na_construcao_da_operacao_desfaz_a_transacao_inteira(repo):
    """A falha simulada e a do construtor de Operacao (dentro da transformacao); nao e a do validador do Ledger."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    antes = _marcas(repo)
    original = domain.Operacao

    class Quebrada(original):
        def __post_init__(self):
            raise domain.ValidationError("operacao simulada invalida")

    import casa_v2.aplicacao.pagamentos_funcionarios as mod
    mod.domain.Operacao = Quebrada
    try:
        with pytest.raises(domain.ValidationError):
            svc.registrar_pagamento(operation_id=op(10), previa=previa)
    finally:
        mod.domain.Operacao = original
    assert _marcas(repo) == antes and not _ledger(repo).pagamentos


def test_ids_do_pagamento_sao_derivados_do_operation_id_e_o_replay_nao_acrescenta_registros(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    uid = UUID(op(10))
    esperados = {nome: str(uuid5(uid, nome)) for nome in ("obrigacao", "pagamento", "operacao")}
    res = svc.registrar_pagamento(operation_id=op(10), previa=previa)
    led = _ledger(repo)
    ob, pg, opr = led.obrigacoes[-1], led.pagamentos[-1], led.operacoes[-1]
    assert (ob.id, pg.id, opr.id) == (esperados["obrigacao"], esperados["pagamento"], esperados["operacao"])
    assert len({ob.id, pg.id, opr.id}) == 3                                           # distintos entre si
    assert (pg.obrigacao_id, pg.operacao_id) == (ob.id, opr.id)                       # relacoes corretas
    assert (opr.obrigacao_id, opr.pagamento_id) == (ob.id, pg.id)
    assert res.dados == {"obrigacao_id": ob.id, "pagamento_id": pg.id, "operacao_id": opr.id, "valor_centavos": 4_000,
                         "data": HOJE.isoformat()}
    contagens = (len(led.obrigacoes), len(led.pagamentos), len(led.operacoes))
    antes = _marcas(repo)
    for _ in range(2):
        assert svc.registrar_pagamento(operation_id=op(10), previa=previa).replay
    led2 = _ledger(repo)
    assert (len(led2.obrigacoes), len(led2.pagamentos), len(led2.operacoes)) == contagens   # nenhum registro novo
    assert _marcas(repo) == antes
    # outro operation_id gera outros ids, e os do primeiro continuam intactos
    outra = _servico(repo).registrar_pagamento(operation_id=op(11), previa=_previa(svc, fid, valor_centavos=1_000))
    assert outra.dados["pagamento_id"] == str(uuid5(UUID(op(11)), "pagamento")) != res.dados["pagamento_id"]
    assert pg in _ledger(repo).pagamentos


@pytest.mark.parametrize("revisao", [-1, -100, True, False, 1.0, "1", None])
def test_revisao_invalida_na_previa_e_recusada_como_erro_de_validacao_sem_escrever(repo, revisao):
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError) as exc:
        svc.registrar_pagamento(operation_id=op(10), previa=replace(previa, revisao=revisao))
    assert not isinstance(exc.value, RepositorioError)                                # nao e erro do repositorio
    assert _marcas(repo) == antes


def test_revisao_zero_e_valida_no_formato_e_a_precedencia_do_replay_e_preservada(repo):
    """Zero e um inteiro nao negativo valido: com estado diferente do atual e RevisaoDesatualizada, e com a operacao
    ja confirmada o replay continua vindo antes da comparacao de estado."""
    fid = _montar(repo)
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)
    zero = replace(previa, revisao=0)
    with pytest.raises(RevisaoDesatualizada):
        svc.registrar_pagamento(operation_id=op(10), previa=zero)
    primeira = svc.registrar_pagamento(operation_id=op(10), previa=previa)
    antes = _marcas(repo)
    velha = replace(previa, revisao=0, cabeca="0" * 64)                                # formato valido, estado velho
    outra = svc.registrar_pagamento(operation_id=op(10), previa=velha)
    assert outra.replay and outra.dados == primeira.dados and _marcas(repo) == antes


def test_ledger_que_o_dominio_recusa_depois_da_transformacao_nao_grava_nada(repo):
    """Colisao de id: ja existe uma entidade com o id que o pagamento derivaria. A prévia passa (o Ledger de hoje e valido),
    a transformacao monta a estrutura, e e validate_ledger, depois dela, que recusa. Nada pode ficar gravado."""
    colisao = str(uuid5(UUID(op(10)), "pagamento"))
    base = _ledger_base()
    fid = _montar(repo, replace(base, fornecedores=base.fornecedores + (domain.Fornecedor(colisao, "Colide com o id"),)))
    svc = _servico(repo)
    previa = _previa(svc, fid, valor_centavos=4_000)                                  # a previa e valida
    antes = _marcas(repo)
    repo._gancho = lambda nome: (_ for _ in ()).throw(AssertionError("chegou a gravar")) if nome == "antes_gravar" else None
    with pytest.raises(domain.ValidationError, match="ID tecnico duplicado"):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    repo._gancho = lambda nome: None
    assert _marcas(repo) == antes and not _ledger(repo).pagamentos and not _ledger(repo).operacoes
    outro = svc.registrar_pagamento(operation_id=op(11), previa=previa)                # outro id: nao colide, e passa
    assert not outro.replay and len(_ledger(repo).pagamentos) == 1


def test_fronteira_monetaria_max_centavos_e_aceito_e_o_seguinte_e_recusado_pelo_limite(repo):
    fid = _montar(repo)
    svc = _servico(repo)
    ultimo = _previa(svc, fid, valor_centavos=MAX_CENTAVOS)                           # 999999999999,99
    assert ultimo.exige_confirmacao is True                                           # saldo fica muito negativo
    res = svc.registrar_pagamento(operation_id=op(10), previa=ultimo, confirmacao=ultimo.token_confirmacao)
    assert not res.replay and _ledger(repo).pagamentos[-1].valor == Decimal("999999999999.99")
    domain.validate_ledger(_ledger(repo))
    antes = _marcas(repo)
    with pytest.raises(domain.ValidationError, match="valor_centavos"):               # o limite, nao outra restricao
        svc.previa_pagamento(**_pedido(fid, valor_centavos=MAX_CENTAVOS + 1))
    with pytest.raises(domain.ValidationError, match="valor_centavos"):
        svc.registrar_pagamento(operation_id=op(11), previa=replace(ultimo, valor_centavos=MAX_CENTAVOS + 1))
    assert _marcas(repo) == antes


def test_saldo_consolidado_de_outras_contas_nao_elimina_a_confirmacao_da_conta_selecionada(repo):
    """Politica provisoria (a validar com o negocio): a confirmacao depende do saldo projetado DA CONTA escolhida."""
    fid = _montar(repo)
    svc = _servico(repo)
    ledger = _ledger(repo)
    consolidado = calc.saldo_real_consolidado(ledger, HOJE)
    assert consolidado > Decimal("500000.00")                                         # outras contas tem muito saldo
    previa = _previa(svc, fid, valor_centavos=20_000)                                 # a conta selecionada fica negativa
    assert previa.saldo_projetado_hoje_centavos == -5_000 and previa.exige_confirmacao is True
    assert calc.saldo_real_consolidado(ledger, HOJE) - Decimal("200.00") > 0          # o consolidado continuaria positivo
    antes = _marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(10), previa=previa)
    assert _marcas(repo) == antes


def test_banco_reaberto_mantem_o_pagamento_e_o_replay(repo, banco):
    fid = _montar(repo)
    previa = _previa(_servico(repo), fid, valor_centavos=4_000)
    _servico(repo).registrar_pagamento(operation_id=op(10), previa=previa)
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r:
        assert len(r.carregar().ledger.pagamentos) == 1
        assert _servico(r).registrar_pagamento(operation_id=op(10), previa=previa).replay
        assert r.verificar_integridade()["integrity_check"] == ["ok"]
        assert ServicoRecuperacao(r).situacao().pendente is False


def test_erro_de_negocio_nao_ecoa_o_pedido():
    ruins = ("nome-sensivel", "12345", "x" * 600)
    for r in ruins:
        with pytest.raises(domain.ValidationError) as exc:
            from casa_v2.aplicacao.pagamentos_funcionarios import _pedido_canonico
            _pedido_canonico(r, CONTA, MEIO, CATEGORIA, HOJE, 100, "")
        assert r not in str(exc.value)
