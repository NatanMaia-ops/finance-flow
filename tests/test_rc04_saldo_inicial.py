"""RC-04: correção do saldo inicial da conta (prévia selada, confirmação, auditoria, idempotência). Dados sintéticos."""
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.contas_financeiras import PreviaCorrecaoSaldoInicial, ServicoContasFinanceiras
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.dominio import calculations as calc, domain
from casa_v2.persistencia.repositorio import IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op, semear

HOJE = date(2026, 2, 20)
CORTE = date(2026, 1, 1)


def _cenario(repo):
    """Banco (conta1, saldo inicial 500.000,00) com um pagamento de 200.000,00 em 01/02: saldo atual 300.000,00."""
    base = g.base()
    ob = domain.Obrigacao(g.uid("ob0"), date(2026, 1, 20), g.uid("forn0"), g.uid("cat0"), "Compra", g.cents(200_000_00),
                          date(2026, 2, 5), "30 dias")
    pg = domain.Pagamento(g.uid("pg0"), ob.id, date(2026, 2, 1), g.uid("conta1"), g.uid("pix"), g.cents(200_000_00), "")
    semear(repo, replace(base, obrigacoes=(ob,), pagamentos=(pg,)))
    return ServicoContasFinanceiras(repo, hoje=lambda: HOJE), g.uid("conta1")


def _saldo(repo, conta_id, dia=HOJE):
    return calc.saldo_real(repo.carregar().ledger, conta_id, dia)


def test_correcao_sem_negativo_grava_audita_preserva_datas_e_replay(repo, banco):
    svc, cid = _cenario(repo)
    antes = repo.carregar().ledger
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="conferido no extrato")
    assert not previa.exige_confirmacao and previa.token is None
    assert (previa.saldo_anterior_centavos, previa.saldo_novo_centavos) == (500_000_00, 400_000_00)
    assert (previa.contas[0].hoje_antes, previa.contas[0].hoje_depois) == (300_000_00, 200_000_00)
    r = svc.corrigir_saldo_inicial(operation_id=op(1), previa=previa)
    assert not r.replay and svc.corrigir_saldo_inicial(operation_id=op(1), previa=previa).replay
    assert r.dados == {"conta_id": cid, "saldo_anterior_centavos": 500_000_00, "saldo_novo_centavos": 400_000_00,
                       "motivo": "conferido no extrato"}
    novo = repo.carregar().ledger
    conta_antes = next(c for c in antes.contas if c.id == cid)
    conta_nova = next(c for c in novo.contas if c.id == cid)
    assert conta_nova == replace(conta_antes, saldo_abertura=Decimal("400000.00"))          # só o saldo mudou
    assert (conta_nova.data_abertura, novo.data_corte) == (CORTE, antes.data_corte)
    assert replace(novo, contas=antes.contas) == antes                                        # nada mais mudou
    assert _saldo(repo, cid) == Decimal("200000.00")
    aud = repo._con.execute("SELECT tipo, operation_id FROM auditoria WHERE tipo = 'corrigir_saldo_inicial_conta'").fetchall()
    assert aud == [("corrigir_saldo_inicial_conta", op(1))]
    guardado = repo._con.execute("SELECT resultado FROM operacao_registrada WHERE operation_id = ?", (op(1),)).fetchone()[0]
    assert json.loads(guardado)["saldo_anterior_centavos"] == 500_000_00
    ext = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(cid, referencia=HOJE)
    assert ext.saldo_abertura_centavos == 400_000_00
    assert repo.verificar_integridade()["integrity_check"] == ["ok"]
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as reaberto:
        assert reaberto.carregar().ledger == novo


def test_saldo_negativo_exige_confirmacao_selada(repo):
    svc, cid = _cenario(repo)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=100_000_00, motivo="erro de digitacao")
    assert previa.exige_confirmacao and previa.token and previa.contas[0].hoje_depois == -100_000_00
    assert previa.contas[0].pior_data == date(2026, 2, 1) and previa.contas[0].ocorrencias >= 1
    antes = repo.carregar()
    for ruim in (None, "", "0" * 64, previa.token.upper(), 7):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            svc.corrigir_saldo_inicial(operation_id=op(2), previa=previa, confirmacao=ruim)
    assert repo.carregar().ledger == antes.ledger and repo.carregar().revisao == antes.revisao      # nada gravado
    r = svc.corrigir_saldo_inicial(operation_id=op(2), previa=previa, confirmacao=previa.token)
    assert not r.replay and _saldo(repo, cid) == Decimal("-100000.00")


def test_negativo_intermediario_recomposto_exige_confirmacao(repo):
    """Saldo de hoje positivo, mas negativo no dia do pagamento (entrada posterior recompõe): ainda exige confirmação."""
    svc, cid = _cenario(repo)
    from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
    mov = ServicoMovimentacoes(repo, hoje=lambda: HOJE)
    mov.registrar_entrada(operation_id=op(50), conta_id=cid, meio_id=g.uid("pix"), data=date(2026, 2, 10),
                          valor_centavos=300_000_00, descricao="recomposicao")
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=100_000_00, motivo="m")
    assert previa.contas[0].hoje_depois == 200_000_00 and previa.contas[0].pior_data == date(2026, 2, 1)
    assert previa.exige_confirmacao


def test_aumentar_saldo_nao_exige_confirmacao(repo):
    svc, cid = _cenario(repo)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=900_000_00, motivo="m")
    assert not previa.exige_confirmacao
    svc.corrigir_saldo_inicial(operation_id=op(3), previa=previa)
    assert _saldo(repo, cid) == Decimal("700000.00")


@pytest.mark.parametrize("novo", [-1, 1.5, True, "10", None, 10**15])
def test_saldo_novo_invalido(repo, novo):
    svc, cid = _cenario(repo)
    with pytest.raises(domain.ValidationError):
        svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=novo, motivo="m")


def test_recusas_de_pedido(repo):
    svc, cid = _cenario(repo)
    with pytest.raises(domain.ValidationError, match="sem alteracao"):
        svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=500_000_00, motivo="m")
    for motivo in ("", "   ", None, "x" * 501):
        with pytest.raises(domain.ValidationError):
            svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=1, motivo=motivo)
    with pytest.raises(domain.ValidationError, match="inexistente"):
        svc.previa_correcao_saldo_inicial(conta_id=g.uid("fantasma"), saldo_novo_centavos=1, motivo="m")
    with pytest.raises(domain.ValidationError):
        svc.previa_correcao_saldo_inicial(conta_id="nao-e-uuid", saldo_novo_centavos=1, motivo="m")
    with pytest.raises(domain.ValidationError):
        svc.corrigir_saldo_inicial(operation_id=op(4), previa="previa")


def test_previa_obsoleta_ou_de_outro_dia_e_recusada(repo):
    svc, cid = _cenario(repo)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
    est = repo.carregar()
    svc.renomear_conta(operation_id=op(5), conta_id=cid, nome="Banco Novo", esperado_revisao=est.revisao,
                       esperado_cabeca=est.cabeca)
    with pytest.raises(RevisaoDesatualizada):
        svc.corrigir_saldo_inicial(operation_id=op(6), previa=previa)
    previa2 = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
    amanha = ServicoContasFinanceiras(repo, hoje=lambda: date(2026, 2, 21))
    with pytest.raises(RevisaoDesatualizada):
        amanha.corrigir_saldo_inicial(operation_id=op(7), previa=previa2)


def test_previa_adulterada_e_recusada(repo):
    svc, cid = _cenario(repo)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
    antes = repo.carregar().ledger
    for adulterada in (replace(previa, saldo_novo_centavos=450_000_00), replace(previa, saldo_anterior_centavos=1),
                       replace(previa, contas=()), replace(previa, exige_confirmacao=True),
                       replace(previa, token="a" * 64), replace(previa, conta_id=g.uid("conta0"))):
        with pytest.raises(domain.ValidationError):
            svc.corrigir_saldo_inicial(operation_id=op(8), previa=adulterada)
        assert repo.carregar().ledger == antes
    assert isinstance(previa, PreviaCorrecaoSaldoInicial)


def test_mesmo_operation_id_com_outro_pedido_conflita(repo):
    svc, cid = _cenario(repo)
    p1 = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
    svc.corrigir_saldo_inicial(operation_id=op(9), previa=p1)
    est = repo.carregar()
    p2 = ServicoContasFinanceiras(repo, hoje=lambda: HOJE).previa_correcao_saldo_inicial(
        conta_id=cid, saldo_novo_centavos=350_000_00, motivo="m")
    assert est.revisao == p2.revisao
    with pytest.raises(IdempotenciaConflito):
        svc.corrigir_saldo_inicial(operation_id=op(9), previa=p2)


def test_conta_inativa_pode_ter_o_saldo_corrigido_sem_reativar(repo):
    svc, cid = _cenario(repo)
    est = repo.carregar()
    svc.alterar_situacao_conta(operation_id=op(10), conta_id=cid, ativo=False, esperado_revisao=est.revisao,
                               esperado_cabeca=est.cabeca)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=450_000_00, motivo="m")
    svc.corrigir_saldo_inicial(operation_id=op(11), previa=previa)
    conta = next(c for c in repo.carregar().ledger.contas if c.id == cid)
    assert conta.saldo_abertura == Decimal("450000.00") and conta.ativo is False


def test_confirmacao_nao_ascii_e_recusada_como_confirmacao_invalida(repo):
    svc, cid = _cenario(repo)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=100_000_00, motivo="m")
    for ruim in ("é" * 64, "ç"):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            svc.corrigir_saldo_inicial(operation_id=op(12), previa=previa, confirmacao=ruim)
    assert _saldo(repo, cid) == Decimal("300000.00")


def test_melhorar_negativo_que_continua_negativo_ainda_exige_confirmacao(repo):
    svc, cid = _cenario(repo)
    p1 = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=100_000_00, motivo="m")
    svc.corrigir_saldo_inicial(operation_id=op(13), previa=p1, confirmacao=p1.token)
    p2 = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=150_000_00, motivo="m")
    assert p2.contas[0].hoje_antes == -100_000_00 and p2.contas[0].hoje_depois == -50_000_00
    assert p2.contas[0].ocorrencias == 0 and p2.exige_confirmacao and p2.token       # conservador: segue negativo
    p3 = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=250_000_00, motivo="m")
    assert not p3.exige_confirmacao and p3.token is None                              # saiu do negativo


def test_transferencia_posterior_define_o_pior_saldo_e_a_outra_conta_nao_muda(repo):
    from casa_v2.aplicacao.transferencias import ServicoTransferencias
    svc, cid = _cenario(repo)
    outra = g.uid("conta0")
    tf = ServicoTransferencias(repo, hoje=lambda: HOJE)
    pt = tf.previa_registro(conta_origem_id=cid, conta_destino_id=outra, data=date(2026, 2, 5), valor_centavos=250_000_00)
    tf.confirmar(operation_id=op(14), previa=pt, confirmacao=pt.token_confirmacao)
    antes_outra = _saldo(repo, outra)
    previa = svc.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=100_000_00, motivo="m")
    c = previa.contas[0]
    assert previa.exige_confirmacao and c.hoje_depois == -350_000_00
    assert (c.pior_data, c.pior_depois) == (date(2026, 2, 5), -350_000_00) and c.ocorrencias >= 2
    svc.corrigir_saldo_inicial(operation_id=op(15), previa=previa, confirmacao=previa.token)
    assert _saldo(repo, outra) == antes_outra                                          # só a conta corrigida muda


def test_correcao_bloqueada_durante_historia_pendente_e_volta_apos_liberacao(tmp_path, relogio):
    from casa_v2.aplicacao.recuperacao import ServicoRecuperacao
    from casa_v2.persistencia.backup import criar_backup, restaurar_backup
    from casa_v2.persistencia.repositorio import HistoriaPendente
    b = tmp_path / "pend.sqlite"
    with RepositorioSqlite.criar(b, data_corte=date(2026, 1, 1), relogio=relogio) as r:
        svc, cid = _cenario(r)
        manifesto = criar_backup(r, tmp_path / "bkp", relogio=relogio)
    dest = tmp_path / "dest" / "v2.sqlite"
    dest.parent.mkdir()
    dest.write_bytes(b"nao e sqlite")
    restaurar_backup(manifesto, dest, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    with RepositorioSqlite.abrir(dest, relogio=relogio) as rp:
        sp = ServicoContasFinanceiras(rp, hoje=lambda: HOJE)
        previa = sp.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
        with pytest.raises(HistoriaPendente):
            sp.corrigir_saldo_inicial(operation_id=op(16), previa=previa)
        assert next(c for c in rp.carregar().ledger.contas if c.id == cid).saldo_abertura == Decimal("500000.00")
        s = ServicoRecuperacao(rp).situacao()
        ServicoRecuperacao(rp).liberar_historia_indeterminada(
            operation_id=op(17), responsavel="Admin", justificativa="Conferido", confirmo=True,
            esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
        previa = sp.previa_correcao_saldo_inicial(conta_id=cid, saldo_novo_centavos=400_000_00, motivo="m")
        assert not sp.corrigir_saldo_inicial(operation_id=op(16), previa=previa).replay
