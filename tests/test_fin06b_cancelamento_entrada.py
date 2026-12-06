from datetime import date
from decimal import Decimal
from dataclasses import replace

import pytest

from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.dominio import calculations as calc, domain
from casa_v2.persistencia.repositorio import RevisaoDesatualizada, RepositorioSqlite
from casa_v2.persistencia import repositorio as rp
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_tela_financeiro import Pagina, _textos_botoes
from casa_v2.tela_financeiro import TelaFinanceiro


def _achar_botao(controle, texto):
    """Procura o botão pelo texto, também dentro da linha de ações (Confirmar e Fechar ficam juntos)."""
    if getattr(controle, 'content', None) == texto:
        return controle
    filhos = list(getattr(controle, 'controls', None) or [])
    if getattr(controle, 'content', None) is not None and not isinstance(controle.content, str):
        filhos.append(controle.content)
    for filho in filhos:
        achado = _achar_botao(filho, texto)
        if achado is not None:
            return achado
    return None


def test_cancelamento_replay_saldo_e_reabertura(repo, banco):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    ledger = repo.carregar().ledger
    conta, meio = ledger.contas[0], ledger.meios[0]
    entrada = svc.registrar_entrada(operation_id=op(9001), conta_id=conta.id, meio_id=meio.id,
                                   data=date(2026, 2, 1), valor_centavos=10000, descricao='sintetica')
    entrada_id = entrada.dados['entrada_id']
    previa = svc.previa_cancelamento_entrada(entrada_id=entrada_id, data=date(2026, 2, 10), motivo='erro')
    resultado = svc.cancelar_entrada(operation_id=op(9002), previa=previa, confirmacao=previa.token)
    assert not resultado.replay
    assert svc.cancelar_entrada(operation_id=op(9002), previa=previa, confirmacao=previa.token).replay
    atual = repo.carregar().ledger
    assert len(atual.entradas) == 1 and len(atual.estornos_entrada) == 1
    assert calc.saldo_real(atual, conta.id, date(2026, 2, 1)) == conta.saldo_abertura + Decimal('100.00')
    assert calc.saldo_real(atual, conta.id, date(2026, 2, 10)) == conta.saldo_abertura
    consultas = ServicoConsultasFinanceiras(repo, hoje=lambda: date(2026, 2, 20))
    historico = consultas.historico_entradas()
    assert len(historico.itens) == 2 and historico.total_centavos == 0
    consultas.extrato_conta(conta.id, referencia=date(2026, 2, 20))
    with pytest.raises(domain.ValidationError, match='ja estornada'):
        svc.previa_cancelamento_entrada(entrada_id=entrada_id, data=date(2026, 2, 11), motivo='erro')
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as reaberto:
        assert len(reaberto.carregar().ledger.estornos_entrada) == 1


def test_cancelamento_recusa_revisao_desatualizada(repo):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    ledger = repo.carregar().ledger
    conta, meio = ledger.contas[0], ledger.meios[0]
    def registrar(n):
        return svc.registrar_entrada(operation_id=op(n), conta_id=conta.id, meio_id=meio.id,
                                     data=date(2026, 2, 1), valor_centavos=100, descricao='x')
    ident = registrar(9010).dados['entrada_id']
    previa = svc.previa_cancelamento_entrada(entrada_id=ident, data=date(2026, 2, 10), motivo='erro')
    registrar(9011)
    with pytest.raises(RevisaoDesatualizada):
        svc.cancelar_entrada(operation_id=op(9012), previa=previa)
    assert not repo.carregar().ledger.estornos_entrada


def test_previa_adulterada_recusada_sem_escrita(repo):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    conta, meio = repo.carregar().ledger.contas[0], repo.carregar().ledger.meios[0]
    resultado = svc.registrar_entrada(operation_id=op(9020), conta_id=conta.id, meio_id=meio.id,
                                      data=date(2026, 2, 1), valor_centavos=100, descricao='x')
    previa = svc.previa_cancelamento_entrada(entrada_id=resultado.dados['entrada_id'], data=date(2026, 2, 10), motivo='erro')
    with pytest.raises(domain.ValidationError, match='divergente'):
        svc.cancelar_entrada(operation_id=op(9021), previa=replace(previa, contas=()))
    assert not repo.carregar().ledger.estornos_entrada


@pytest.mark.parametrize('ponto', ['apos_inserir_estorno_entrada', 'antes_commit'])
def test_falha_transacional_reverte_estorno_e_auditoria(repo, ponto):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    ledger = repo.carregar().ledger
    r = svc.registrar_entrada(operation_id=op(9030), conta_id=ledger.contas[0].id, meio_id=ledger.meios[0].id,
                              data=date(2026, 2, 1), valor_centavos=100, descricao='x')
    previa = svc.previa_cancelamento_entrada(entrada_id=r.dados['entrada_id'], data=date(2026, 2, 10), motivo='erro')
    antes = repo.carregar()
    def falhar(nome):
        if nome == ponto:
            raise RuntimeError('falha sintetica')
    repo._gancho = falhar
    with pytest.raises(RuntimeError):
        svc.cancelar_entrada(operation_id=op(9031), previa=previa, confirmacao=previa.token)
    repo._gancho = lambda _: None
    depois = repo.carregar()
    assert (depois.revisao, depois.cabeca, depois.ledger) == (antes.revisao, antes.cabeca, antes.ledger)
    assert repo.verificar_integridade()['integrity_check'] == ['ok']


def test_interface_previa_fechar_confirmar_e_inelegibilidade(repo):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    ledger = repo.carregar().ledger
    svc.registrar_entrada(operation_id=op(9040), conta_id=ledger.contas[0].id, meio_id=ledger.meios[0].id,
                          data=date(2026, 2, 1), valor_centavos=100, descricao='entrada teste')
    tela = TelaFinanceiro(Pagina(), repo, hoje=lambda: date(2026, 2, 20))
    item = tela.consultas.consultar_entradas().itens[0]
    assert 'Cancelar entrada' in _textos_botoes(tela._renderizar_entrada(item))
    tela._abrir_cancelamento(item)
    tela._cancelamento_motivo.value = 'erro'
    tela._gerar_previa_cancelamento(None)
    assert tela._cancelamento_previa is not None
    tela._fechar_cancelamento(None)
    assert not repo.carregar().ledger.estornos_entrada
    tela._abrir_cancelamento(item)
    tela._cancelamento_motivo.value = 'erro'
    tela._gerar_previa_cancelamento(None)
    tela._confirmar_cancelamento(None)
    itens = tela.consultas.consultar_entradas().itens
    assert len(itens) == 2
    assert all('Cancelar entrada' not in _textos_botoes(tela._renderizar_entrada(i)) for i in itens)


def test_saldo_negativo_exige_token(repo):
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('-1.00'))
    semear(repo, replace(base, contas=(conta, *base.contas[1:])))
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    r = svc.registrar_entrada(operation_id=op(9050), conta_id=conta.id, meio_id=base.meios[0].id,
                              data=date(2026, 2, 1), valor_centavos=100, descricao='x')
    previa = svc.previa_cancelamento_entrada(entrada_id=r.dados['entrada_id'], data=date(2026, 2, 10), motivo='erro')
    assert previa.exige_confirmacao and previa.token
    antes = repo.carregar()
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.cancelar_entrada(operation_id=op(9051), previa=previa)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.cancelar_entrada(operation_id=op(9051), previa=previa, confirmacao='0' * 64)
    depois = repo.carregar()
    assert (antes.revisao, antes.cabeca, antes.ledger) == (depois.revisao, depois.cabeca, depois.ledger)
    assert not repo.carregar().ledger.estornos_entrada
    svc.cancelar_entrada(operation_id=op(9051), previa=previa, confirmacao=previa.token)
    assert len(repo.carregar().ledger.estornos_entrada) == 1


def test_flet_exige_checkbox_para_saldo_negativo(repo):
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('-1.00'))
    semear(repo, replace(base, contas=(conta, *base.contas[1:])))
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    svc.registrar_entrada(operation_id=op(9055), conta_id=conta.id, meio_id=base.meios[0].id,
                          data=date(2026, 2, 1), valor_centavos=100, descricao='entrada')
    tela = TelaFinanceiro(Pagina(), repo, hoje=lambda: date(2026, 2, 20))
    tela._abrir_cancelamento(tela.consultas.consultar_entradas().itens[0])
    tela._cancelamento_motivo.value = 'erro'
    tela._gerar_previa_cancelamento(None)
    assert tela._cancelamento_previa.exige_confirmacao
    controles = tela._cancelamento_painel.content.controls
    botao = _achar_botao(tela._cancelamento_painel, 'Confirmar cancelamento')
    checkbox = next(c for c in controles if c.__class__.__name__ == 'Checkbox')
    assert botao.disabled and not checkbox.value
    tela._confirmar_cancelamento(None)
    assert not repo.carregar().ledger.estornos_entrada
    checkbox.value = True
    tela._reconhecer_cancelamento(type('Evento', (), {'control': checkbox})())
    botao = _achar_botao(tela._cancelamento_painel, 'Confirmar cancelamento')
    assert not botao.disabled
    tela._confirmar_cancelamento(None)
    assert len(repo.carregar().ledger.estornos_entrada) == 1


def test_falha_ao_gravar_auditoria_reverte_e_permite_repeticao(repo, monkeypatch):
    semear(repo, g.base())
    svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 2, 20))
    base = repo.carregar().ledger
    entrada = svc.registrar_entrada(operation_id=op(9060), conta_id=base.contas[0].id, meio_id=base.meios[0].id,
                                    data=date(2026, 2, 1), valor_centavos=100, descricao='sintetica')
    previa = svc.previa_cancelamento_entrada(entrada_id=entrada.dados['entrada_id'], data=date(2026, 2, 10), motivo='erro')
    antes = repo.carregar()
    operacao = op(9061)
    real = rp._acrescentar_auditoria
    def falhar_depois_do_insert(con, **kw):
        assert con.execute('SELECT count(*) FROM estorno_entrada').fetchone()[0] == 1
        assert con.execute('SELECT count(*) FROM operacao_registrada WHERE operation_id=?', (operacao,)).fetchone()[0] == 1
        real(con, **kw)
        assert con.execute('SELECT count(*) FROM auditoria WHERE operation_id=?', (operacao,)).fetchone()[0] == 1
        raise RuntimeError('falha sintetica durante auditoria')
    with monkeypatch.context() as m:
        m.setattr(rp, '_acrescentar_auditoria', falhar_depois_do_insert)
        with pytest.raises(RuntimeError, match='falha sintetica durante auditoria'):
            svc.cancelar_entrada(operation_id=operacao, previa=previa, confirmacao=previa.token)
    depois = repo.carregar()
    assert (depois.revisao, depois.cabeca, depois.ledger) == (antes.revisao, antes.cabeca, antes.ledger)
    for tabela in ('operacao_registrada', 'auditoria'):
        assert repo._con.execute(f'SELECT count(*) FROM {tabela} WHERE operation_id=?', (operacao,)).fetchone()[0] == 0
    assert repo._con.execute('SELECT count(*) FROM estorno_entrada').fetchone()[0] == 0
    assert repo.verificar_integridade()['integrity_check'] == ['ok']
    resultado = svc.cancelar_entrada(operation_id=operacao, previa=previa, confirmacao=previa.token)
    assert not resultado.replay and len(repo.carregar().ledger.estornos_entrada) == 1
    assert repo.verificar_integridade()['integrity_check'] == ['ok']
