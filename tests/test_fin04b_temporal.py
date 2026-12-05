"""FIN-04B: consistência temporal compartilhada (``aplicacao/_saldos_temporais.py``) nos fluxos que pagam ou corrigem.

Só dados sintéticos. Cenário-base: o saldo só fica negativo numa data INTERMEDIÁRIA (entre a data efetiva e hoje) e volta a
ser positivo, de modo que a regra antiga (saldo projetado de hoje < 0) não pedia confirmação e a nova pede.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao._saldos_temporais import avaliar_contas, chave_do_saldo, datas_de_eventos
from casa_v2.aplicacao.gestao_financeira import ServicoGestaoFinanceira
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.transferencias import ServicoTransferencias
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.interface.formatacao import texto_pior_saldo
from casa_v2.persistencia.repositorio import IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_movimentacoes import HOJE, Cenario
from tests import test_pagamentos_funcionarios as pf


# ================================================================== fornecedor: pagamento (cenário de referência)
@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "b.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        c.gestao = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        yield c


def _preparar_fornecedor(cen):
    """Caixa 100,00 (01/11). Pagamento existente de 40,00 em 10/11; entrada de 30,00 em 25/11. O novo pagamento de 80,00 em
    05/11 deixa: 05/11 = 20,00; 10/11 = -20,00 (intermediária); 25/11 = 10,00; hoje (30/11) = 10,00."""
    cen.pagar(cen.obrigacao(10_000, origem=date(2026, 11, 2)), 4_000, data=date(2026, 11, 10))
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 25),
                              valor_centavos=3_000, descricao="Venda")
    return cen.obrigacao(20_000, origem=date(2026, 11, 3))


def test_fornecedor_saldo_negativo_so_em_data_intermediaria_exige_confirmacao(cen):
    oid = _preparar_fornecedor(cen)
    previa = cen.previa(oid, 8_000, data=date(2026, 11, 5))
    assert previa.saldo_projetado_hoje_centavos == 1_000 and previa.exige_confirmacao       # a regra antiga não pediria
    c = previa.contas[0]
    assert (c.nome, c.pior_data, c.pior_antes, c.pior_depois, c.ocorrencias) == ("Caixa", date(2026, 11, 10), 6_000, -2_000, 1)
    assert (c.data_antes, c.data_depois, c.hoje_antes, c.hoje_depois) == (10_000, 2_000, 9_000, 1_000)
    marcas = cen.marcas()
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa)                   # sem token: nada é gravado
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa, confirmacao="0" * 64)
    assert cen.marcas() == marcas
    res = cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert not res.replay and cen.saldo(date(2026, 11, 10)) == Decimal("-20.00") and cen.saldo() == Decimal("10.00")
    domain.validate_ledger(cen.repo.carregar().ledger)


def test_fornecedor_replay_legitimo_e_conflito_de_operation_id(cen):
    oid = _preparar_fornecedor(cen)
    previa = cen.previa(oid, 8_000, data=date(2026, 11, 5))
    n = cen.novo()
    cen.svc.pagar_obrigacao(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao)
    marcas = cen.marcas()
    assert cen.svc.pagar_obrigacao(operation_id=n, previa=previa, confirmacao=previa.token_confirmacao).replay is True
    assert cen.marcas() == marcas
    outra = cen.previa(oid, 7_000, data=date(2026, 11, 5))
    with pytest.raises(IdempotenciaConflito):
        cen.svc.pagar_obrigacao(operation_id=n, previa=outra, confirmacao=outra.token_confirmacao)
    assert cen.marcas() == marcas


def test_fornecedor_previa_obsoleta_e_recusada_antes_de_gravar(cen):
    oid = _preparar_fornecedor(cen)
    previa = cen.previa(oid, 8_000, data=date(2026, 11, 5))
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 6),
                              valor_centavos=100, descricao="Outra")
    marcas = cen.marcas()
    with pytest.raises(RevisaoDesatualizada):
        cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert cen.marcas() == marcas


def test_fornecedor_pior_saldo_preexistente_mais_grave_nao_esconde_ocorrencia_nova(cen):
    """Preexistente: -200,00 em 12/11 (não alterado). A operação cria -50,00 em 14/11: a ocorrência é a nova."""
    ob_pre = cen.obrigacao(30_000, origem=date(2026, 11, 2))
    cen.semear(lambda l: replace(l, pagamentos=l.pagamentos + (domain.Pagamento(
        id=g.uid("pre"), obrigacao_id=ob_pre, data=date(2026, 11, 12), conta_id=cen.conta, meio_id=cen.pix,
        valor=Decimal("300.00")),)))
    for dia, v in ((13, 40_000), (20, 10_000)):
        cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, dia),
                                  valor_centavos=v, descricao="Venda")
    assert cen.saldo(date(2026, 11, 12)) == Decimal("-200.00")
    previa = cen.previa(cen.obrigacao(30_000, origem=date(2026, 11, 3)), 25_000, data=date(2026, 11, 14))
    c = previa.contas[0]
    assert previa.exige_confirmacao and previa.saldo_projetado_hoje_centavos == 5_000
    assert (c.pior_data, c.pior_antes, c.pior_depois, c.ocorrencias) == (date(2026, 11, 14), 20_000, -5_000, 1)


def test_fornecedor_saldo_exatamente_zero_nao_e_negativo(cen):
    oid = cen.obrigacao(20_000, origem=date(2026, 11, 3))
    previa = cen.previa(oid, 10_000, data=date(2026, 11, 5))
    assert previa.exige_confirmacao is False and previa.contas[0].data_depois == 0 and previa.contas[0].pior_data is None
    assert cen.previa(oid, 10_001, data=date(2026, 11, 5)).exige_confirmacao is True


def test_fornecedor_regra_antiga_preservada_quando_hoje_fica_negativo(cen):
    oid = cen.obrigacao(20_000, origem=date(2026, 11, 3))
    previa = cen.previa(oid, 15_000, data=date(2026, 11, 20))
    assert previa.exige_confirmacao and previa.saldo_projetado_hoje_centavos == -5_000
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa)
    cen.svc.pagar_obrigacao(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)


def test_token_sem_risco_temporal_adicional_nao_mudou(cen):
    """Com hoje negativo e nenhuma ocorrência fora de hoje, a chave é a do saldo projetado de hoje."""
    assert chave_do_saldo(-5_000, None) == chave_do_saldo(-5_000, -5_000) == chave_do_saldo(-5_000)
    assert chave_do_saldo(100, None) == chave_do_saldo(100)


# ================================================================== funcionário: pagamento
def _ledger_func():
    base = pf._ledger_base()
    ent2 = domain.Entrada(g.uid("ent2"), date(2026, 9, 1), pf.CONTA, pf.MEIO, Decimal("30.00"), "Entrada posterior")
    return replace(base, entradas=base.entradas + (ent2,))


def test_funcionario_negativo_so_em_data_intermediaria_exige_confirmacao(repo):
    """Saldo 150,00 (50,00 de entrada em 01/03); 40,00 em 01/06 e entrada de 30,00 em 01/09. Pagar 120,00 em 01/05:
    01/05 = 30,00; 01/06 = -10,00; 01/09 = 20,00; hoje (13/10) = 20,00."""
    fid = pf._montar(repo, _ledger_func())
    svc = pf._servico(repo)
    pf._pagar(svc, fid, 10, data=date(2026, 6, 1), valor_centavos=4_000)
    previa = pf._previa(svc, fid, data=date(2026, 5, 1), valor_centavos=12_000)
    assert previa.saldo_projetado_hoje_centavos == 2_000 and previa.exige_confirmacao
    assert (previa.contas[0].pior_data, previa.contas[0].pior_depois) == (date(2026, 6, 1), -1_000)
    marcas = pf._marcas(repo)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.registrar_pagamento(operation_id=op(11), previa=previa)
    assert pf._marcas(repo) == marcas
    svc.registrar_pagamento(operation_id=op(11), previa=previa, confirmacao=previa.token_confirmacao)
    assert pf._saldo(repo, date(2026, 6, 1)) == Decimal("-10.00") and pf._saldo(repo) == Decimal("20.00")
    assert svc.registrar_pagamento(operation_id=op(11), previa=previa, confirmacao=previa.token_confirmacao).replay is True


def test_funcionario_sem_risco_nao_pede_confirmacao_e_hoje_negativo_continua_pedindo(repo):
    fid = pf._montar(repo, _ledger_func())
    svc = pf._servico(repo)
    assert pf._previa(svc, fid, valor_centavos=5_000).exige_confirmacao is False
    assert pf._previa(svc, fid, valor_centavos=20_000).exige_confirmacao is True


# ================================================================== correções (resultado líquido)
def _preparar_correcao_fornecedor(cen):
    """Caixa 100,00. P1 = 40,00 em 05/11 (a corrigir); P2 = 50,00 em 15/11; entrada 30,00 em 25/11.
    Corrigir P1 em 10/11 para 55,00 (líquido -15,00 de 10/11 em diante): 10/11 = 45,00; 15/11 = -5,00; 25/11 = 25,00; hoje 25,00."""
    p1 = cen.pagar(cen.obrigacao(10_000, origem=date(2026, 11, 2)), 4_000, data=date(2026, 11, 5)).dados["pagamento_id"]
    cen.pagar(cen.obrigacao(10_000, origem=date(2026, 11, 3)), 5_000, data=date(2026, 11, 15))
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 25),
                              valor_centavos=3_000, descricao="Venda")
    return p1


def test_correcao_de_fornecedor_avalia_o_resultado_liquido_e_exige_confirmacao(cen):
    p1 = _preparar_correcao_fornecedor(cen)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=p1, data=date(2026, 11, 10), motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix,
        valor_centavos=5_500)
    assert previa.exige_confirmacao and any(c.pior_data for c in previa.ocorrencias)
    marcas = cen.marcas()
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    assert cen.marcas() == marcas
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert cen.saldo(date(2026, 11, 15)) == Decimal("-5.00") and cen.saldo() == Decimal("25.00")


def test_correcao_que_melhora_o_resultado_liquido_nao_gera_ocorrencia(cen):
    p1 = _preparar_correcao_fornecedor(cen)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=p1, data=date(2026, 11, 10), motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix,
        valor_centavos=3_000)                                                      # líquido +10,00
    assert not previa.exige_confirmacao and not any(c.pior_data for c in previa.ocorrencias)


def _pre_pagamento(cen, ob, dia, valor):
    cen.semear(lambda l: replace(l, pagamentos=l.pagamentos + (domain.Pagamento(
        id=g.uid(f"pre{dia}"), obrigacao_id=ob, data=date(2026, 11, dia), conta_id=cen.conta, meio_id=cen.pix,
        valor=Decimal(valor)),)))


def test_correcao_que_melhora_o_liquido_com_negativo_preexistente_intermediario_nao_exige_confirmacao(cen):
    """Caixa 100,00; P1 = 60,00 em 05/11; outro pagamento de 100,00 em 15/11 (-60,00 em 15/11); entrada de 200,00 em 25/11.
    Corrigir P1 em 10/11 para 30,00 melhora o saldo (-30,00 em 15/11): o negativo é preexistente e melhorou, sem ocorrência."""
    p1 = cen.pagar(cen.obrigacao(10_000, origem=date(2026, 11, 2)), 6_000, data=date(2026, 11, 5)).dados["pagamento_id"]
    _pre_pagamento(cen, cen.obrigacao(20_000, origem=date(2026, 11, 3)), 15, "100.00")
    cen.svc.registrar_entrada(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 25),
                              valor_centavos=20_000, descricao="Venda")
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=p1, data=date(2026, 11, 10), motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix,
        valor_centavos=3_000)
    assert not previa.exige_confirmacao and not any(c.pior_data for c in previa.ocorrencias)


def test_correcao_que_melhora_o_liquido_mas_deixa_hoje_negativo_mantem_a_confirmacao_antiga(cen):
    """Regra anterior preservada: o pagamento novo, sobre o livro estornado, deixa hoje negativo (-10,00 contra -20,00 antes).
    O resultado líquido melhorou (sem ocorrência temporal), mas a confirmação que já existia continua exigida."""
    p1 = cen.pagar(cen.obrigacao(10_000, origem=date(2026, 11, 2)), 9_000, data=date(2026, 11, 5)).dados["pagamento_id"]
    _pre_pagamento(cen, cen.obrigacao(3_000, origem=date(2026, 11, 3)), 20, "30.00")
    assert cen.saldo() == Decimal("-20.00")
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=p1, data=date(2026, 11, 25), motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix,
        valor_centavos=8_000)
    assert not any(c.pior_data for c in previa.ocorrencias)                   # nada criado nem agravado
    assert previa.exige_confirmacao                                           # e mesmo assim pede, como antes
    marcas = cen.marcas()
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.gestao.confirmar(operation_id=cen.novo(), previa=previa)
    assert cen.marcas() == marcas
    cen.gestao.confirmar(operation_id=cen.novo(), previa=previa, confirmacao=previa.token_confirmacao)
    assert cen.saldo() == Decimal("-10.00")


def test_correcao_de_fornecedor_para_outra_conta_avalia_as_duas_contas(cen):
    p1 = _preparar_correcao_fornecedor(cen)
    contas = cen.repo.carregar().ledger.contas
    from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
    sc = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    sc.abrir_conta(operation_id=cen.novo(), previa=sc.previa_abertura_conta(
        nome="Banco", tipo="banco", saldo_abertura_centavos=1_000, data_abertura=date(2026, 11, 1)))
    banco = next(c.id for c in cen.repo.carregar().ledger.contas if c.nome == "Banco")
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(
        pagamento_id=p1, data=date(2026, 11, 10), motivo="Conta errada", conta_id=banco, meio_id=cen.pix, valor_centavos=4_000)
    assert previa.exige_confirmacao                                               # o Banco (10,00) fica -30,00 em 10/11
    assert any(c.pior_data for c in previa.ocorrencias) and len(previa.ocorrencias) == 2   # as duas contas da operação


def test_correcao_de_funcionario_com_risco_intermediario_exige_confirmacao(repo):
    """Saldo 150,00; P1 = 40,00 em 01/05 (a corrigir); P2 = 90,00 em 01/07; entrada 30,00 em 01/09.
    Corrigir P1 em 01/06 para 65,00 (líquido -25,00): 01/06 = 85,00; 01/07 = -5,00; 01/09 = 25,00; hoje 25,00."""
    fid = pf._montar(repo, _ledger_func())
    svc = pf._servico(repo)
    p1 = pf._pagar(svc, fid, 10, data=date(2026, 5, 1), valor_centavos=4_000).dados["pagamento_id"]
    pf._pagar(svc, fid, 11, data=date(2026, 7, 1), valor_centavos=9_000)
    gest = ServicoGestaoFinanceira(repo, hoje=lambda: pf.HOJE, agora=lambda: pf.AGORA)
    campos = dict(funcionario_id=fid, pagamento_id=p1, data=date(2026, 6, 1), motivo="Valor errado", conta_id=pf.CONTA,
                  meio_id=pf.MEIO, categoria_id=pf.CATEGORIA, observacao="")
    previa = gest.previa_correcao_pagamento_funcionario(valor_centavos=6_500, **campos)
    assert previa.exige_confirmacao and any(c.pior_data for c in previa.ocorrencias)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        gest.confirmar(operation_id=op(20), previa=previa)
    gest.confirmar(operation_id=op(20), previa=previa, confirmacao=previa.token_confirmacao)
    assert pf._saldo(repo, date(2026, 7, 1)) == Decimal("-5.00") and pf._saldo(repo) == Decimal("25.00")
    melhor = gest.previa_correcao_pagamento_funcionario(
        valor_centavos=1_000, **{**campos, "pagamento_id": repo.carregar().ledger.pagamentos[-1].id, "data": date(2026, 7, 2)})
    assert melhor is not None


def test_correcao_de_funcionario_que_melhora_o_liquido_com_negativo_preexistente_nao_exige_confirmacao(repo):
    """Saldo 150,00; P1 = 60,00 em 01/03; outro pagamento de 200,00 em 01/05 (-110,00); entrada de 300,00 em 01/09.
    Corrigir P1 em 01/04 para 30,00 melhora o líquido (-80,00 em 01/05): negativo preexistente que melhorou, sem ocorrência."""
    base = pf._ledger_base()
    ent = domain.Entrada(g.uid("ent3"), date(2026, 9, 1), pf.CONTA, pf.MEIO, Decimal("300.00"), "Entrada posterior")
    fid = pf._montar(repo, replace(base, entradas=base.entradas + (ent,)))
    svc = pf._servico(repo)
    p1 = pf._pagar(svc, fid, 10, data=date(2026, 3, 1), valor_centavos=6_000).dados["pagamento_id"]
    pf._pagar(svc, fid, 11, data=date(2026, 5, 1), valor_centavos=20_000)
    assert pf._saldo(repo, date(2026, 5, 1)) == Decimal("-110.00")
    gest = ServicoGestaoFinanceira(repo, hoje=lambda: pf.HOJE, agora=lambda: pf.AGORA)
    previa = gest.previa_correcao_pagamento_funcionario(
        funcionario_id=fid, pagamento_id=p1, data=date(2026, 4, 1), motivo="Valor errado", conta_id=pf.CONTA, meio_id=pf.MEIO,
        categoria_id=pf.CATEGORIA, valor_centavos=3_000, observacao="")
    assert not previa.exige_confirmacao and not any(c.pior_data for c in previa.ocorrencias)


# ================================================================== estorno e cancelamento não criam saldo negativo
def test_estorno_e_cancelamento_so_acrescentam_entrada_e_nao_geram_ocorrencia(cen):
    p1 = _preparar_correcao_fornecedor(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=p1, data=date(2026, 11, 10), motivo="Engano")
    assert not previa.exige_confirmacao and not any(c.pior_data for c in previa.ocorrencias)
    ob = cen.repo.carregar().ledger.obrigacoes[0].id
    previa = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=ob, data=date(2026, 11, 10), motivo="Cancelada")
    assert not any(c.pior_data for c in previa.ocorrencias)


# ================================================================== helper compartilhado
def test_helper_deduplica_contas_e_datas_e_ignora_conta_sem_efeito(cen):
    _preparar_fornecedor(cen)
    led = cen.repo.carregar().ledger
    ped = domain.Pagamento(id=g.uid("proj"), obrigacao_id=led.obrigacoes[0].id, data=date(2026, 11, 5), conta_id=cen.conta,
                           meio_id=cen.pix, valor=Decimal("80.00"))
    depois = replace(led, pagamentos=led.pagamentos + (ped,))
    contas, pior = avaliar_contas(led, depois, HOJE, date(2026, 11, 5), (cen.conta, cen.conta))
    assert len(contas) == 1 and pior == -2_000 and contas[0].ocorrencias == 1
    sem_efeito, pior_nulo = avaliar_contas(led, led, HOJE, date(2026, 11, 5), (cen.conta,))
    assert pior_nulo is None and sem_efeito[0].ocorrencias == 0 and sem_efeito[0].pior_data is None


def test_helper_datas_de_eventos_cobre_entradas_pagamentos_e_estornos(cen):
    _preparar_fornecedor(cen)
    led = cen.repo.carregar().ledger
    datas = datas_de_eventos(led, cen.conta, date(2026, 11, 1), HOJE)
    assert {date(2026, 11, 10), date(2026, 11, 25)} <= set(datas)
    assert all(date(2026, 11, 1) <= d <= HOJE for d in datas)


# ================================================================== transferência (após a extração)
def test_transferencia_continua_pedindo_confirmacao_para_saldo_so_intermediario(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "t.sqlite", data_corte=None, relogio=relogio) as r:
        c = Cenario(r)
        c.pagar(c.obrigacao(10_000, origem=date(2026, 11, 2)), 4_000, data=date(2026, 11, 10))
        c.svc.registrar_entrada(operation_id=c.novo(), conta_id=c.conta, meio_id=c.pix, data=date(2026, 11, 25),
                                valor_centavos=3_000, descricao="Venda")
        from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
        sc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        sc.abrir_conta(operation_id=c.novo(), previa=sc.previa_abertura_conta(
            nome="Banco", tipo="banco", saldo_abertura_centavos=0, data_abertura=date(2026, 11, 1)))
        banco = next(x.id for x in r.carregar().ledger.contas if x.nome == "Banco")
        t = ServicoTransferencias(r, hoje=lambda: HOJE)
        previa = t.previa_registro(conta_origem_id=c.conta, conta_destino_id=banco, data=date(2026, 11, 5),
                                   valor_centavos=8_000)
        assert previa.exige_confirmacao


# ================================================================== interface
def test_texto_pior_saldo_identifica_conta_data_e_valor(cen):
    oid = _preparar_fornecedor(cen)
    previa = cen.previa(oid, 8_000, data=date(2026, 11, 5))
    texto = texto_pior_saldo(previa.contas)
    assert "Caixa" in texto and "10/11/2026" in texto and "20,00" in texto
    assert texto_pior_saldo(()) == ""


def test_fluxo_de_pagamento_mostra_conta_data_e_valor_exige_confirmacao_e_invalida_ao_mudar_campo(cen):
    from casa_v2.interface.movimentacoes import FluxoPagamentoFornecedor
    oid = _preparar_fornecedor(cen)
    fluxo = FluxoPagamentoFornecedor(cen.repo, hoje=lambda: HOJE)
    d = fluxo.solicitar_previa(obrigacao_id=oid, conta_id=cen.conta, meio_id=cen.pix, data="05/11/2026", valor="80,00")
    assert d.ok and fluxo.resumo.exige_confirmacao
    assert "Caixa" in fluxo.resumo.aviso and "10/11/2026" in fluxo.resumo.aviso and "20,00" in fluxo.resumo.aviso
    marcas = cen.marcas()
    d = fluxo.confirmar()                                                     # sem a confirmação explícita
    assert not d.ok and cen.marcas() == marcas
    fluxo.invalidar()                                                         # a tela mudou um campo
    assert not fluxo.tem_previa and not fluxo.confirmar(confirmou_saldo_negativo=True).ok and cen.marcas() == marcas
    assert fluxo.solicitar_previa(obrigacao_id=oid, conta_id=cen.conta, meio_id=cen.pix, data="05/11/2026", valor="80,00").ok
    assert fluxo.confirmar(confirmou_saldo_negativo=True).ok and cen.saldo(date(2026, 11, 10)) == Decimal("-20.00")


def test_fluxo_de_pagamento_sem_risco_nao_mostra_aviso_temporal(cen):
    from casa_v2.interface.movimentacoes import FluxoPagamentoFornecedor
    oid = cen.obrigacao(20_000, origem=date(2026, 11, 3))
    fluxo = FluxoPagamentoFornecedor(cen.repo, hoje=lambda: HOJE)
    assert fluxo.solicitar_previa(obrigacao_id=oid, conta_id=cen.conta, meio_id=cen.pix, data="05/11/2026", valor="50,00").ok
    assert not fluxo.resumo.exige_confirmacao and fluxo.resumo.aviso is None


def test_fluxo_de_pagamento_de_funcionario_mostra_data_do_pior_saldo(repo):
    from casa_v2.interface.fluxos import FluxoPagamento
    fid = pf._montar(repo, _ledger_func())
    pf._pagar(pf._servico(repo), fid, 10, data=date(2026, 6, 1), valor_centavos=4_000)
    fluxo = FluxoPagamento(repo, hoje=lambda: pf.HOJE, agora=lambda: pf.AGORA)
    d = fluxo.solicitar_previa(funcionario_id=fid, conta_id=pf.CONTA, meio_id=pf.MEIO, categoria_id=pf.CATEGORIA,
                               data="01/05/2026", valor="120,00")
    assert d.ok and fluxo.resumo.exige_confirmacao
    assert "Caixa" in fluxo.resumo.aviso and "01/06/2026" in fluxo.resumo.aviso and "10,00" in fluxo.resumo.aviso


def test_fluxo_de_gestao_mostra_o_risco_temporal_da_correcao(cen):
    from casa_v2.interface.gestao import CORRIGIR_FORNECEDOR, FluxoGestao
    p1 = _preparar_correcao_fornecedor(cen)
    fluxo = FluxoGestao(cen.repo, hoje=lambda: HOJE)
    campos = dict(pagamento_id=p1, data="10/11/2026", motivo="Valor errado", conta_id=cen.conta, meio_id=cen.pix, valor="55,00")
    d = fluxo.solicitar_previa(CORRIGIR_FORNECEDOR, **campos)
    assert d.ok and fluxo.resumo.exige_confirmacao
    assert "Caixa" in fluxo.resumo.aviso and "15/11/2026" in fluxo.resumo.aviso and "5,00" in fluxo.resumo.aviso
    marcas = cen.marcas()
    assert not fluxo.confirmar().ok and cen.marcas() == marcas                # sem a confirmação explícita
    assert fluxo.confirmar(confirmou=True).ok and cen.saldo(date(2026, 11, 15)) == Decimal("-5.00")
