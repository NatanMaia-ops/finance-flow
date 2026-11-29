"""DEV-01B3: estorno integral de pagamento de funcionário (E1 a E5) e histórico por funcionário.

Só dados sintéticos, em bancos temporários. Regras: docs/REGRAS_FUNCIONARIOS.md. Cenário padrão (o do B2): conta0 abre em
2026-01-01 com 100,00 e recebe 50,00 em 2026-03-01; hoje é 2026-10-13. Cada teste paga 40,00 em 2026-06-01 (saldo de hoje:
110,00) e estorna a partir daí. Valores em centavos inteiros.
"""
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from casa_v2.aplicacao.estornos_funcionarios import (
    MAX_MOTIVO, TIPO_ESTORNO, PreviaEstorno, ServicoEstornosFuncionarios,
)
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.historico_funcionarios import ATIVO, ESTORNADO, ServicoHistoricoFuncionarios
from casa_v2.aplicacao.servicos import ServicoFinanceiro, hash_pedido
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import (
    HistoriaPendente, IdempotenciaConflito, OperacaoDescartada, RepositorioSqlite, RevisaoDesatualizada,
)
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _evento_legado, _liberar, _marcas
from tests.test_pagamentos_funcionarios import (
    CONTA, HOJE, _ledger, _ledger_base, _montar, _pagar, _saldo, _servico,
)

DIA_PAGAMENTO = date(2026, 6, 1)
DIA_ESTORNO = date(2026, 8, 1)


# ------------------------------------------------------------------ apoio

def _est(repo, hoje=HOJE):
    return ServicoEstornosFuncionarios(repo, hoje=lambda: hoje)


def _hist(repo):
    return ServicoHistoricoFuncionarios(repo)


def _pago(repo, valor=4_000, n=10, data=DIA_PAGAMENTO):
    """Funcionário Ana e um pagamento de 40,00 (por padrão) em 2026-06-01. Devolve (fid, pagamento_id)."""
    fid = _montar(repo)
    res = _pagar(_servico(repo), fid, n, data=data, valor_centavos=valor)
    return fid, res.dados["pagamento_id"]


def _pedido(fid, pid, **kw):
    base = dict(funcionario_id=fid, pagamento_id=pid, data=DIA_ESTORNO, motivo="Lancado por engano")
    base.update(kw)
    return base


def _previa(repo, fid, pid, **kw):
    return _est(repo).previa_estorno(**_pedido(fid, pid, **kw))


def _estornar(repo, fid, pid, n=20, **kw):
    return _est(repo).registrar_estorno(operation_id=op(n), previa=_previa(repo, fid, pid, **kw))


def _instantaneo(repo):
    e = repo.carregar()
    return e.revisao, e.cabeca, digest_ledger(e.ledger)


def _recusa(repo, fid, pid, *, match, **kw):
    """O pedido é recusado na prévia e na confirmação, pela regra do SERVIÇO (a mensagem identifica quem recusou, e não
    o validador do domínio, que repete algumas), sem escrever nada."""
    antes = _instantaneo(repo), _marcas(repo)
    with pytest.raises(domain.ValidationError, match=match):
        _previa(repo, fid, pid, **kw)
    previa_ok = _previa(repo, fid, pid)
    with pytest.raises(domain.ValidationError, match=match):
        _est(repo).registrar_estorno(operation_id=op(20), previa=replace(previa_ok, **{
            k: v for k, v in kw.items() if k in ("data", "motivo", "funcionario_id", "pagamento_id")}))
    assert (_instantaneo(repo), _marcas(repo)) == antes


# ================================================================== estorno integral válido

def test_estorno_valido_cria_um_registro_novo_e_preserva_o_pagamento_e_a_operacao(repo):
    fid, pid = _pago(repo)
    antes = _ledger(repo)
    res = _estornar(repo, fid, pid)
    depois = _ledger(repo)
    assert not res.replay
    assert (depois.pagamentos, depois.obrigacoes, depois.operacoes) == (antes.pagamentos, antes.obrigacoes,
                                                                        antes.operacoes)      # nada mudou
    assert len(depois.estornos) == 1
    e = depois.estornos[0]
    assert (e.id, e.pagamento_id, e.data, e.valor, e.motivo) == (op(20), pid, DIA_ESTORNO, Decimal("40.00"),
                                                                 "Lancado por engano")
    assert res.dados == {"estorno_id": op(20), "pagamento_id": pid, "operacao_original_id": antes.pagamentos[0].operacao_id,
                         "valor_centavos": 4_000, "data": DIA_ESTORNO.isoformat()}
    domain.validate_ledger(depois)
    assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_estorno_registra_auditoria_e_operacao_registrada_com_o_tipo_financeiro(repo):
    fid, pid = _pago(repo)
    antes = _marcas(repo)
    res = _estornar(repo, fid, pid)
    rev, _, ops, aud = _marcas(repo)
    assert (rev, ops, aud) == (antes[0] + 1, antes[2] + 1, antes[3] + 1) and res.revisao == rev
    linha = repo._con.execute("SELECT tipo, request_hash, detalhe FROM auditoria WHERE operation_id = ?", (op(20),)).fetchone()
    esperado = hash_pedido(TIPO_ESTORNO, {"funcionario_id": fid, "pagamento_id": pid, "data": DIA_ESTORNO.isoformat(),
                                          "motivo": "Lancado por engano"})
    assert linha[0] == TIPO_ESTORNO and linha[1] == esperado and '"estorno": 1' in linha[2]
    assert repo._con.execute("SELECT tipo, request_hash FROM operacao_registrada WHERE operation_id = ?",
                             (op(20),)).fetchone() == (TIPO_ESTORNO, esperado)


def test_previa_nao_escreve_e_traz_o_efeito_no_saldo(repo):
    fid, pid = _pago(repo)
    antes = _instantaneo(repo), _marcas(repo)
    previa = _previa(repo, fid, pid)
    assert (_instantaneo(repo), _marcas(repo)) == antes
    assert isinstance(previa, PreviaEstorno)
    assert (previa.valor_centavos, previa.data_pagamento, previa.conta_id) == (4_000, DIA_PAGAMENTO, CONTA)
    assert (previa.saldo_real_hoje_centavos, previa.saldo_real_hoje_apos_centavos) == (11_000, 15_000)
    assert previa.referencia == HOJE and previa.motivo == "Lancado por engano"


def test_efeito_financeiro_no_saldo_devolve_o_valor_integral_a_partir_da_data_do_estorno(repo):
    fid, pid = _pago(repo)
    assert _saldo(repo) == Decimal("110.00")
    _estornar(repo, fid, pid)
    assert _saldo(repo) == Decimal("150.00")                                    # integral: volta tudo
    assert _saldo(repo, DIA_ESTORNO - timedelta(days=1)) == Decimal("110.00")   # antes do estorno o pagamento vale
    assert _saldo(repo, DIA_ESTORNO) == Decimal("150.00")
    assert _saldo(repo, DIA_PAGAMENTO - timedelta(days=1)) == Decimal("150.00")
    posicao = {c["conta_id"]: c["saldo_real"] for c in ServicoFinanceiro(repo).posicao(HOJE)["contas"]}
    assert posicao[CONTA] == "150.00"


def test_estornos_de_pagamentos_diferentes_sao_independentes_e_o_mesmo_valor_pode_ser_pago_de_novo(repo):
    fid, p1 = _pago(repo, valor=1_000, n=10)
    p2 = _pagar(_servico(repo), fid, 11, data=DIA_PAGAMENTO, valor_centavos=2_000).dados["pagamento_id"]
    _estornar(repo, fid, p1, n=20)
    assert _saldo(repo) == Decimal("130.00")                                    # só o de 20,00 continua descontado
    _estornar(repo, fid, p2, n=21)
    assert _saldo(repo) == Decimal("150.00")
    _pagar(_servico(repo), fid, 12, data=HOJE, valor_centavos=1_000)             # pagar de novo é um pagamento novo
    assert _saldo(repo) == Decimal("140.00") and len(_ledger(repo).estornos) == 2


# ================================================================== E4 e a data do estorno

def test_estorno_de_pagamento_feito_em_data_anterior_funciona_com_data_entre_o_pagamento_e_hoje(repo):
    fid, pid = _pago(repo, data=date(2026, 2, 1))
    _estornar(repo, fid, pid, data=date(2026, 9, 1))
    assert _saldo(repo, date(2026, 8, 31)) == Decimal("110.00") and _saldo(repo, date(2026, 9, 1)) == Decimal("150.00")
    assert _saldo(repo, date(2026, 1, 31)) == Decimal("100.00") and _saldo(repo, date(2026, 2, 1)) == Decimal("60.00")


@pytest.mark.parametrize("data", [DIA_PAGAMENTO, HOJE])
def test_fronteiras_validas_no_dia_do_pagamento_e_hoje(repo, data):
    fid, pid = _pago(repo)
    assert not _estornar(repo, fid, pid, data=data).replay


def test_e1_data_futura_e_recusada_e_a_fronteira_e_o_dia_seguinte(repo):
    fid, pid = _pago(repo)
    for data in (HOJE + timedelta(days=1), HOJE + timedelta(days=400)):
        _recusa(repo, fid, pid, data=data, match=r"\(E1\)")
    assert not _ledger(repo).estornos


def test_e4_data_anterior_ao_pagamento_e_recusada_e_a_fronteira_e_o_dia_anterior(repo):
    fid, pid = _pago(repo)
    for data in (DIA_PAGAMENTO - timedelta(days=1), date(2026, 1, 1)):
        _recusa(repo, fid, pid, data=data, match=r"\(E4\)")
    assert not _ledger(repo).estornos


@pytest.mark.parametrize("data", ["2026-08-01", None, 20260801, datetime(2026, 8, 1, 0, 0)])
def test_data_que_nao_e_date_e_recusada(repo, data):
    fid, pid = _pago(repo)
    antes = _instantaneo(repo)
    with pytest.raises(domain.ValidationError):
        _previa(repo, fid, pid, data=data)
    assert _instantaneo(repo) == antes


# ================================================================== E3 motivo obrigatório

@pytest.mark.parametrize("motivo", [None, 5, b"x", ["x"], "", " ", "   ", "\t\n ", "x" * (MAX_MOTIVO + 1)])
def test_e3_motivo_ausente_vazio_ou_invalido_e_recusado_sem_escrever(repo, motivo):
    fid, pid = _pago(repo)
    antes = _instantaneo(repo), _marcas(repo)
    with pytest.raises(domain.ValidationError, match=r"^motivo: ") as exc:           # a regra do servico, nao a do dominio
        _previa(repo, fid, pid, motivo=motivo)
    if isinstance(motivo, str):
        assert motivo.strip() not in str(exc.value) or not motivo.strip()                # nao ecoa a entrada
    previa = _previa(repo, fid, pid)
    with pytest.raises(domain.ValidationError, match=r"^motivo: "):
        _est(repo).registrar_estorno(operation_id=op(20), previa=replace(previa, motivo=motivo))
    assert (_instantaneo(repo), _marcas(repo)) == antes and not _ledger(repo).estornos


def test_motivo_e_aparado_e_o_limite_exato_e_aceito(repo):
    fid, pid = _pago(repo)
    _estornar(repo, fid, pid, motivo="  Valor errado \n")
    assert _ledger(repo).estornos[0].motivo == "Valor errado"
    pid2 = _pagar(_servico(repo), fid, 11, data=DIA_PAGAMENTO, valor_centavos=100).dados["pagamento_id"]
    _estornar(repo, fid, pid2, n=21, motivo="x" * MAX_MOTIVO)
    assert len(_ledger(repo).estornos[1].motivo) == MAX_MOTIVO


# ================================================================== E5 funcionário inativo

def test_e5_pagamento_de_funcionario_inativo_pode_ser_estornado(repo):
    fid, pid = _pago(repo)
    e = repo.carregar()
    ServicoFuncionarios(repo).alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False,
                                                           esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    assert not next(f for f in _ledger(repo).funcionarios if f.id == fid).ativo
    assert not _estornar(repo, fid, pid).replay
    assert _saldo(repo) == Decimal("150.00")
    h = _hist(repo).historico(fid)
    assert not h.ativo and h.itens[0].situacao == ESTORNADO


# ================================================================== E2 único e vínculos

def test_e2_segundo_estorno_do_mesmo_pagamento_com_outro_operation_id_e_recusado(repo):
    fid, pid = _pago(repo)
    _estornar(repo, fid, pid, n=20)
    antes = _instantaneo(repo), _marcas(repo)
    with pytest.raises(domain.ValidationError, match="ja estornado"):
        _previa(repo, fid, pid, data=HOJE)
    # mesmo uma previa velha, feita antes do primeiro estorno, nao consegue um segundo (revisao desatualizada ou recusa)
    assert (_instantaneo(repo), _marcas(repo)) == antes and len(_ledger(repo).estornos) == 1


def test_e2_previa_velha_nao_consegue_segundo_estorno_e_com_previa_nova_a_regra_recusa(repo):
    fid, pid = _pago(repo)
    velha = _previa(repo, fid, pid)
    _estornar(repo, fid, pid, n=20)
    antes = _marcas(repo)
    with pytest.raises(RevisaoDesatualizada):
        _est(repo).registrar_estorno(operation_id=op(21), previa=velha)
    # forja: previa com o estado atual, mas o pagamento ja estornado -> a regra recusa dentro da transacao
    atual = repo.carregar()
    forjada = replace(velha, revisao=atual.revisao, cabeca=atual.cabeca)
    with pytest.raises(domain.ValidationError, match="ja estornado"):
        _est(repo).registrar_estorno(operation_id=op(21), previa=forjada)
    assert _marcas(repo) == antes and len(_ledger(repo).estornos) == 1


def test_pagamento_de_outro_funcionario_inexistente_ou_de_fornecedor_e_recusado(repo):
    fid, pid = _pago(repo)
    outro = ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Bia").dados["funcionario_id"]
    ob = ServicoFinanceiro(repo).criar_obrigacao(
        operation_id=op(4), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"), categoria_id=g.uid("cat0"),
        descricao="Leite", valor_original=Decimal("70.00"), vencimento=date(2026, 4, 1), condicao="30 dias")
    pf = ServicoFinanceiro(repo).registrar_pagamento(
        operation_id=op(5), obrigacao_id=ob.dados["obrigacao_id"], data=date(2026, 3, 2), conta_id=CONTA,
        meio_id=g.uid("pix"), valor=Decimal("10.00")).dados["pagamento_id"]
    antes = _instantaneo(repo), _marcas(repo)
    casos = [(outro, pid, "nao pertence"), (g.uid("sem-funcionario"), pid, "funcionario inexistente"),
             (fid, g.uid("sem-pagamento"), "pagamento inexistente"), (fid, pf, "nao pertence"), (outro, pf, "nao pertence")]
    for f, p, msg in casos:
        with pytest.raises(domain.ValidationError, match=msg):
            _est(repo).previa_estorno(**_pedido(f, p))
    assert (_instantaneo(repo), _marcas(repo)) == antes


@pytest.mark.parametrize("campo", ["funcionario_id", "pagamento_id"])
@pytest.mark.parametrize("valor", [None, 1, "abc", "", g.uid("x").upper(), g.uid("x").replace("-", "")])
def test_ids_que_nao_sao_uuid_canonico_sao_recusados(repo, campo, valor):
    fid, pid = _pago(repo)
    with pytest.raises(domain.ValidationError) as exc:
        _est(repo).previa_estorno(**_pedido(fid, pid, **{campo: valor}))
    assert "UUID" in str(exc.value)


def test_previa_forjada_nao_e_confiada_o_valor_e_integral_do_pagamento(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    forjada = replace(previa, valor_centavos=1, saldo_real_hoje_apos_centavos=999_999, data_pagamento=HOJE,
                      conta_id=g.uid("conta1"))
    _est(repo).registrar_estorno(operation_id=op(20), previa=forjada)
    assert _ledger(repo).estornos[0].valor == Decimal("40.00") and _saldo(repo) == Decimal("150.00")


def test_previa_que_nao_e_previa_estorno_e_identidade_invalida_sao_recusadas(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    antes = _marcas(repo)
    for ruim in (None, {}, "x", replace(previa, cabeca="G" * 64), replace(previa, cabeca="a" * 63),
                 replace(previa, revisao=-1), replace(previa, revisao=True), replace(previa, referencia=None),
                 replace(previa, referencia="2026-10-13")):
        with pytest.raises(domain.ValidationError):
            _est(repo).registrar_estorno(operation_id=op(20), previa=ruim)
    with pytest.raises(domain.ValidationError):
        _est(repo).registrar_estorno(operation_id="nao-e-uuid", previa=previa)
    assert _marcas(repo) == antes


# ================================================================== idempotência

def test_replay_do_mesmo_pedido_devolve_o_resultado_e_nao_duplica(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    primeira = _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    antes = _marcas(repo)
    for _ in range(3):
        outra = _est(repo).registrar_estorno(operation_id=op(20), previa=previa)     # previa agora obsoleta
        assert outra.replay and outra.dados == primeira.dados and outra.revisao == primeira.revisao
    assert _marcas(repo) == antes and len(_ledger(repo).estornos) == 1


def test_replay_vem_antes_da_comparacao_de_precondicao_e_do_dia(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    primeira = _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Avanca")
    outro_dia = _est(repo, hoje=HOJE + timedelta(days=3))
    antes = _marcas(repo)
    outra = outro_dia.registrar_estorno(operation_id=op(20), previa=previa)
    assert outra.replay and outra.dados == primeira.dados and _marcas(repo) == antes


def test_mesmo_operation_id_com_pedido_diferente_e_conflito(repo):
    fid, pid = _pago(repo)
    _estornar(repo, fid, pid, n=20)
    # previa de um terceiro pagamento so para ter revisao e cabeca atuais; o pedido e trocado para o do primeiro
    p2 = _pagar(_servico(repo), fid, 90, data=DIA_PAGAMENTO, valor_centavos=100).dados["pagamento_id"]
    base = _previa(repo, fid, p2)
    antes = _marcas(repo)
    for kw in (dict(motivo="Outro motivo"), dict(data=HOJE), dict(pagamento_id=p2)):
        diferente = replace(base, **{"pagamento_id": pid, **kw})
        with pytest.raises(IdempotenciaConflito):
            _est(repo).registrar_estorno(operation_id=op(20), previa=diferente)
    assert _marcas(repo) == antes and len(_ledger(repo).estornos) == 1


def test_conflito_com_id_ja_usado_por_pagamento_nao_confunde_com_estorno(repo):
    """O operation_id do pagamento nao pode ser reusado como estorno (outro pedido)."""
    fid, pid = _pago(repo, n=10)
    with pytest.raises(IdempotenciaConflito):
        _estornar(repo, fid, pid, n=10)


# ================================================================== prévia obsoleta

def test_previa_obsoleta_por_qualquer_escrita_e_recusada_sem_escrever(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Avanca a cadeia")
    antes = _marcas(repo)
    with pytest.raises(RevisaoDesatualizada):
        _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    assert _marcas(repo) == antes and not _ledger(repo).estornos
    assert not _estornar(repo, fid, pid).replay                                  # com previa nova funciona


def test_previa_obsoleta_quando_o_dia_muda(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    antes = _marcas(repo)
    with pytest.raises(RevisaoDesatualizada):
        _est(repo, hoje=HOJE + timedelta(days=1)).registrar_estorno(operation_id=op(20), previa=previa)
    assert _marcas(repo) == antes


def test_relogio_que_nao_devolve_date_e_recusado(repo):
    fid, pid = _pago(repo)
    with pytest.raises(domain.ValidationError):
        ServicoEstornosFuncionarios(repo, hoje=lambda: "2026-10-13").previa_estorno(**_pedido(fid, pid))


def test_previa_anterior_a_uma_restauracao_com_a_mesma_revisao_e_outra_cabeca_e_recusada(repo, banco, tmp_path, relogio):
    """Mesma revisao, cabeca diferente: so a cabeca da auditoria distingue o banco restaurado do banco da previa."""
    fid = _montar(repo)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    pid = _pagar(_servico(repo), fid, 10, data=DIA_PAGAMENTO, valor_centavos=4_000).dados["pagamento_id"]
    velha = _previa(repo, fid, pid)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        # a restauracao grava um evento na cadeia e leva o banco a revisao da previa, com outra cabeca
        atual = r.carregar()
        assert atual.revisao == velha.revisao and atual.cabeca != velha.cabeca
        antes = _instantaneo(r), _marcas(r)
        with pytest.raises(RevisaoDesatualizada):                       # especificamente: nao ValidationError
            _est(r).registrar_estorno(operation_id=op(20), previa=velha)
        assert (_instantaneo(r), _marcas(r)) == antes and not r.carregar().ledger.estornos
        assert r._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?", (op(20),)).fetchone()[0] == 0
        # o operation_id nao foi consumido: com um pagamento novo e uma previa nova o mesmo id vale
        pid2 = _pagar(_servico(r), fid, 11, data=DIA_PAGAMENTO, valor_centavos=4_000).dados["pagamento_id"]
        res = _est(r).registrar_estorno(operation_id=op(20), previa=_previa(r, fid, pid2))
        assert not res.replay and len(r.carregar().ledger.estornos) == 1


# ================================================================== integração com o B0

def test_o_tipo_e_financeiro_e_nao_cadastral():
    assert TIPO_ESTORNO in rp.TIPOS_FINANCEIROS and TIPO_ESTORNO not in rp.TIPOS_CADASTRAIS


def test_historia_indeterminada_bloqueia_o_estorno_mas_nao_a_previa_nem_o_historico_e_a_liberacao_reabre(repo):
    fid, pid = _pago(repo)
    _evento_legado(repo)
    previa = _previa(repo, fid, pid)                                              # consulta: permitida
    assert _hist(repo).historico(fid).itens[0].situacao == ATIVO                  # consulta: permitida
    antes = _marcas(repo)
    with pytest.raises(HistoriaPendente):
        _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    assert _marcas(repo) == antes and not _ledger(repo).estornos
    _liberar(repo)
    assert not _estornar(repo, fid, pid).replay                                   # o id nao foi consumido


def test_a_guarda_do_b0_recusa_estorno_gravado_sob_tipo_cadastral_na_pendencia(repo):
    fid, pid = _pago(repo)
    _evento_legado(repo)
    antes = _marcas(repo)
    estorno = domain.Estorno(g.uid("estorno-x"), pid, DIA_ESTORNO, Decimal("40.00"), "x")
    with pytest.raises(HistoriaPendente):
        repo.executar(operation_id=op(99), tipo="cadastrar_funcionario", request_hash="f" * 64,
                      transformar=lambda ledger: (replace(ledger, estornos=(estorno,)), {}))
    assert _marcas(repo) == antes and not _ledger(repo).estornos


def test_operation_id_descartado_por_restauracao_e_recusado(repo, banco, tmp_path, relogio):
    fid, pid = _pago(repo)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _estornar(repo, fid, pid, n=20)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        antes = _marcas(r)
        with pytest.raises(OperacaoDescartada):
            _est(r).registrar_estorno(operation_id=op(20), previa=_previa(r, fid, pid))
        assert _marcas(r) == antes and not r.carregar().ledger.estornos
        assert not _est(r).registrar_estorno(operation_id=op(21), previa=_previa(r, fid, pid)).replay  # outro id vale


def test_banco_reaberto_mantem_o_estorno_o_replay_e_a_integridade(repo, banco):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r:
        assert len(r.carregar().ledger.estornos) == 1
        assert _est(r).registrar_estorno(operation_id=op(20), previa=previa).replay
        assert r.verificar_integridade()["integrity_check"] == ["ok"]


# ================================================================== atomicidade e falhas

@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_antes_do_commit_nao_deixa_rastro_e_o_id_pode_ser_reusado(repo, ponto):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    antes = _instantaneo(repo), _marcas(repo)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    assert (_instantaneo(repo), _marcas(repo)) == antes and not _ledger(repo).estornos
    repo._gancho = lambda nome: None
    assert not _est(repo).registrar_estorno(operation_id=op(20), previa=previa).replay
    assert len(_ledger(repo).estornos) == 1


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_a_operacao_vale_e_repetir_e_replay(repo, ponto):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    _falhar_em(repo, ponto)
    with pytest.raises(Falha):
        _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    repo._gancho = lambda nome: None
    assert len(_ledger(repo).estornos) == 1
    assert _est(repo).registrar_estorno(operation_id=op(20), previa=previa).replay
    assert len(_ledger(repo).estornos) == 1 and repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_falha_na_construcao_do_estorno_desfaz_a_transacao_inteira(repo):
    fid, pid = _pago(repo)
    previa = _previa(repo, fid, pid)
    antes = _instantaneo(repo), _marcas(repo)
    original = domain.Estorno

    class Quebrado(original):
        def __init__(self, *args, **kwargs):
            raise domain.ValidationError("estorno simulado invalido")

    import casa_v2.aplicacao.estornos_funcionarios as mod
    mod.domain.Estorno = Quebrado
    try:
        with pytest.raises(domain.ValidationError):
            _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    finally:
        mod.domain.Estorno = original
    assert (_instantaneo(repo), _marcas(repo)) == antes


def test_ledger_que_o_dominio_recusa_depois_da_transformacao_nao_grava_nada(repo):
    """O id do estorno e o operation_id. Se ele colide com outra entidade, validate_ledger recusa antes de gravar."""
    base = _ledger_base()
    fid = _montar(repo, replace(base, fornecedores=base.fornecedores + (domain.Fornecedor(op(20), "Colide com o id"),)))
    pid = _pagar(_servico(repo), fid, 10, data=DIA_PAGAMENTO, valor_centavos=4_000).dados["pagamento_id"]
    previa = _previa(repo, fid, pid)
    antes = _instantaneo(repo), _marcas(repo)
    repo._gancho = lambda nome: (_ for _ in ()).throw(AssertionError("chegou a gravar")) if nome == "antes_gravar" else None
    with pytest.raises(domain.ValidationError, match="ID tecnico duplicado"):
        _est(repo).registrar_estorno(operation_id=op(20), previa=previa)
    repo._gancho = lambda nome: None
    assert (_instantaneo(repo), _marcas(repo)) == antes
    assert not _est(repo).registrar_estorno(operation_id=op(21), previa=previa).replay


def test_erro_de_negocio_nao_ecoa_o_pedido(repo):
    fid, pid = _pago(repo)
    segredo = "valor-sensivel-" + "x" * 600
    with pytest.raises(domain.ValidationError) as exc:
        _previa(repo, fid, pid, motivo=segredo)
    assert segredo not in str(exc.value) and "valor-sensivel" not in str(exc.value)
    with pytest.raises(domain.ValidationError) as exc:
        _previa(repo, "nome-sensivel", pid)
    assert "nome-sensivel" not in str(exc.value)


# ================================================================== pendências depois do estorno

def test_obrigacao_tecnica_estornada_nao_vira_pendencia_de_fornecedor_nem_altera_o_total_e_a_posicao(repo):
    """Depois do estorno a obrigacao tecnica fica sem pagamento liquido. Em consulta INDIVIDUAL ela tem saldo aberto
    (comportamento de calculations, nao alterado), mas nao integra as pendencias operacionais de fornecedores."""
    fid = _montar(repo)
    fin = ServicoFinanceiro(repo)
    forn = fin.criar_obrigacao(operation_id=op(4), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"),
                               categoria_id=g.uid("cat0"), descricao="Leite", valor_original=Decimal("70.00"),
                               vencimento=date(2026, 4, 1), condicao="30 dias").dados["obrigacao_id"]
    antes = _ledger(repo)
    assert [o.id for o in calc.obrigacoes_pendentes(antes, HOJE)] == [forn]
    total0 = calc.total_pendencias_fornecedores(antes, HOJE)
    assert total0 == Decimal("70.00")
    disponivel0 = calc.disponivel_operacional(antes, HOJE)
    pago = _pagar(_servico(repo), fid, 10, data=DIA_PAGAMENTO, valor_centavos=4_000)
    pid, tecnica = pago.dados["pagamento_id"], pago.dados["obrigacao_id"]
    com_pagamento = _ledger(repo)
    assert calc.disponivel_operacional(com_pagamento, HOJE) == disponivel0 - Decimal("40.00")
    assert calc.saldo_aberto(com_pagamento, tecnica, HOJE) == 0                       # quitada enquanto o pagamento vale
    estorno = _estornar(repo, fid, pid)
    depois = _ledger(repo)
    # pagamento original preservado; estorno vinculado ao pagamento correto; efeito financeiro correto
    assert depois.pagamentos == com_pagamento.pagamentos and depois.operacoes == com_pagamento.operacoes
    assert [(e.id, e.pagamento_id, e.valor) for e in depois.estornos] == [(op(20), pid, Decimal("40.00"))]
    assert estorno.dados["pagamento_id"] == pid and _saldo(repo) == Decimal("150.00")
    # a obrigacao tecnica nao e pendencia de fornecedor; o total e o disponivel voltam ao valor sem o pagamento
    assert [o.id for o in calc.obrigacoes_pendentes(depois, HOJE)] == [forn]
    assert calc.total_pendencias_fornecedores(depois, HOJE) == total0
    assert calc.disponivel_operacional(depois, HOJE) == disponivel0
    # posicao operacional do servico financeiro: so a obrigacao do fornecedor e o saldo restaurado
    posicao = fin.posicao(HOJE)
    assert [p["obrigacao_id"] for p in posicao["pendencias"]] == [forn] and posicao["total_pendencias"] == "70.00"
    assert {c["conta_id"]: c["saldo_real"] for c in posicao["contas"]}[CONTA] == "150.00"
    # consulta individual (limite conhecido, documentado): a tecnica aparece com saldo aberto, mas fora das pendencias
    assert calc.saldo_aberto(depois, tecnica, HOJE) == Decimal("40.00")
    assert calc.estado_obrigacao(depois, tecnica, HOJE) == domain.EstadoObrigacao.PENDENTE
    assert tecnica not in {o.id for o in calc.obrigacoes_pendentes(depois, HOJE)}


# ================================================================== histórico por funcionário

def test_historico_de_funcionario_sem_pagamentos_e_vazio_e_nao_escreve(repo):
    fid = _montar(repo)
    antes = _instantaneo(repo), _marcas(repo)
    h = _hist(repo).historico(fid)
    assert (h.funcionario_id, h.nome, h.ativo, h.itens) == (fid, "Ana", True, ())
    assert (h.revisao, h.cabeca) == (repo.carregar().revisao, repo.carregar().cabeca)
    assert (_instantaneo(repo), _marcas(repo)) == antes


def test_historico_antes_e_depois_do_estorno(repo):
    fid, pid = _pago(repo)
    ledger = _ledger(repo)
    pg = ledger.pagamentos[0]
    antes = _hist(repo).historico(fid).itens
    assert len(antes) == 1
    i = antes[0]
    assert (i.funcionario_id, i.funcionario_nome, i.pagamento_id, i.operacao_id) == (fid, "Ana", pid, pg.operacao_id)
    assert (i.data, i.valor_centavos, i.conta_id, i.conta_nome, i.meio_id, i.meio_nome) == (
        DIA_PAGAMENTO, 4_000, CONTA, "Caixa", g.uid("pix"), "PIX")
    assert i.situacao == ATIVO and (i.estorno_data, i.estorno_motivo, i.estorno_operacao_id) == (None, None, None)
    _estornar(repo, fid, pid)
    depois = _hist(repo).historico(fid).itens
    assert len(depois) == 1
    j = depois[0]
    assert j.situacao == ESTORNADO
    assert (j.estorno_data, j.estorno_motivo, j.estorno_operacao_id) == (DIA_ESTORNO, "Lancado por engano", op(20))
    assert (j.pagamento_id, j.operacao_id, j.valor_centavos, j.data) == (i.pagamento_id, i.operacao_id, 4_000, DIA_PAGAMENTO)
    assert j.estorno_operacao_id != j.operacao_id


def test_historico_filtra_por_funcionario_ordena_por_data_e_ignora_pagamentos_de_fornecedor(repo):
    fid, p1 = _pago(repo, valor=1_000, n=10, data=date(2026, 7, 1))
    p0 = _pagar(_servico(repo), fid, 11, data=date(2026, 5, 1), valor_centavos=500).dados["pagamento_id"]
    outro = ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Bia").dados["funcionario_id"]
    pb = _pagar(_servico(repo), outro, 12, data=date(2026, 6, 1), valor_centavos=700).dados["pagamento_id"]
    ob = ServicoFinanceiro(repo).criar_obrigacao(
        operation_id=op(4), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"), categoria_id=g.uid("cat0"),
        descricao="Leite", valor_original=Decimal("70.00"), vencimento=date(2026, 4, 1), condicao="30 dias")
    ServicoFinanceiro(repo).registrar_pagamento(operation_id=op(5), obrigacao_id=ob.dados["obrigacao_id"],
                                                data=date(2026, 3, 2), conta_id=CONTA, meio_id=g.uid("pix"),
                                                valor=Decimal("10.00"))
    _estornar(repo, fid, p1, n=20, data=date(2026, 7, 2))
    ana = _hist(repo).historico(fid)
    assert [i.pagamento_id for i in ana.itens] == [p0, p1] and [i.situacao for i in ana.itens] == [ATIVO, ESTORNADO]
    bia = _hist(repo).historico(outro)
    assert [i.pagamento_id for i in bia.itens] == [pb] and bia.itens[0].situacao == ATIVO


def test_historico_recusa_funcionario_inexistente_e_id_invalido(repo):
    _pago(repo)
    for ruim in (g.uid("nao-existe"), "abc", None, 7):
        with pytest.raises(domain.ValidationError):
            _hist(repo).historico(ruim)


def test_historico_nao_guarda_estado_derivado(repo):
    """A situacao vem do Ledger: nada novo e gravado alem do proprio estorno (o historico nao e uma tabela)."""
    fid, pid = _pago(repo)
    _estornar(repo, fid, pid)
    tabelas = {r[0] for r in repo._con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not {t for t in tabelas if "historico" in t}
    antes = _instantaneo(repo), _marcas(repo)
    _hist(repo).historico(fid)
    assert (_instantaneo(repo), _marcas(repo)) == antes


def test_historico_compativel_com_pagamentos_feitos_antes_do_b3_e_com_o_saldo(repo):
    """Pagamentos do B2 (sem nenhum estorno) aparecem como ativos; o saldo e o historico concordam."""
    fid = _montar(repo)
    svc = _servico(repo)
    for n, v in ((10, 1_000), (11, 2_000), (12, 3_000)):
        _pagar(svc, fid, n, data=DIA_PAGAMENTO, valor_centavos=v)
    h = _hist(repo).historico(fid)
    assert [i.situacao for i in h.itens] == [ATIVO] * 3
    ativos = sum(i.valor_centavos for i in h.itens if i.situacao == ATIVO)
    assert calc.saldo_real(_ledger(repo), CONTA, HOJE) == Decimal("150.00") - Decimal(ativos).scaleb(-2)
    _estornar(repo, fid, h.itens[1].pagamento_id)
    h2 = _hist(repo).historico(fid)
    ativos2 = sum(i.valor_centavos for i in h2.itens if i.situacao == ATIVO)
    assert ativos2 == 4_000 and calc.saldo_real(_ledger(repo), CONTA, HOJE) == Decimal("110.00")
