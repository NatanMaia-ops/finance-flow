"""FIN-06B.1: correção e retificação de entradas (serviço, auditoria, transação e Flet). Dados sintéticos."""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.movimentacoes import (MODALIDADE_CORRECAO, MODALIDADE_RETIFICACAO, PreviaCorrecaoEntrada,
                                             ServicoMovimentacoes)
from casa_v2.aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.aplicacao.transferencias import ServicoTransferencias
from casa_v2.dominio import calculations as calc, domain
from casa_v2.interface.mensagens import traduzir
from casa_v2.persistencia.repositorio import IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_tela_financeiro import Pagina, _textos_botoes
from casa_v2.tela_financeiro import TelaFinanceiro

HOJE = date(2026, 2, 20)
ORIGINAL = date(2026, 2, 1)


def _cenario(repo, valor=10000, base=None):
    base = base or g.base()
    semear(repo, base)
    svc = ServicoMovimentacoes(repo, hoje=lambda: HOJE)
    conta, meio = base.contas[0], base.meios[0]
    r = svc.registrar_entrada(operation_id=op(100), conta_id=conta.id, meio_id=meio.id, data=ORIGINAL,
                              valor_centavos=valor, descricao='original')
    return svc, conta, meio, r.dados['entrada_id']


def _previa(svc, ident, conta, meio, modalidade=MODALIDADE_CORRECAO, data=date(2026, 2, 10), valor=25000,
            descricao='corrigida', motivo='erro de digitacao'):
    return svc.previa_correcao_entrada(modalidade=modalidade, entrada_id=ident, data=data, conta_id=conta.id,
                                       meio_id=meio.id, valor_centavos=valor, descricao=descricao, motivo=motivo)


def _saldo(repo, conta, dia):
    return calc.saldo_real(repo.carregar().ledger, conta.id, dia) - conta.saldo_abertura


def test_correcao_legitima_replay_historico_e_reabertura(repo, banco):
    svc, conta, meio, ident = _cenario(repo)
    previa = _previa(svc, ident, conta, meio)
    assert previa.data_estorno == previa.data == date(2026, 2, 10) and not previa.exige_confirmacao
    r = svc.corrigir_entrada(operation_id=op(101), previa=previa)
    assert not r.replay and svc.corrigir_entrada(operation_id=op(101), previa=previa).replay
    led = repo.carregar().ledger
    assert len(led.entradas) == 2 and len(led.estornos_entrada) == 1
    nova = next(e for e in led.entradas if e.id == r.dados['entrada_id'])
    assert nova.corrige_id == ident and led.estornos_entrada[0].entrada_id == ident
    assert next(e for e in led.entradas if e.id == ident).valor == Decimal('100.00')      # original preservada
    assert _saldo(repo, conta, date(2026, 2, 9)) == Decimal('100.00')                    # ainda a original
    assert _saldo(repo, conta, date(2026, 2, 10)) == Decimal('250.00')                   # substituída na data
    assert calc.entrou_no_periodo(led, ORIGINAL, HOJE) == Decimal('250.00')
    hist = ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).historico_entradas()
    assert sorted(i.situacao for i in hist.itens) == ['EFETIVA', 'ESTORNADA', 'ESTORNO']
    assert next(i for i in hist.itens if i.entrada_id == nova.id).corrige_id == ident
    assert hist.total_centavos == 25000
    ServicoConsultasFinanceiras(repo, hoje=lambda: HOJE).extrato_conta(conta.id, referencia=HOJE)
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as reaberto:
        assert reaberto.carregar().ledger == led
        assert reaberto.verificar_integridade()['integrity_check'] == ['ok']


def test_retificacao_retroativa_e_posterior_diferem_da_correcao(repo):
    svc, conta, meio, ident = _cenario(repo)
    # retificação para data anterior: o estorno fica na data original, o valor novo vale desde a data corrigida
    p = _previa(svc, ident, conta, meio, MODALIDADE_RETIFICACAO, data=date(2026, 1, 15), valor=25000)
    assert p.data_estorno == ORIGINAL and p.data == date(2026, 1, 15)
    r = svc.corrigir_entrada(operation_id=op(110), previa=p)
    assert _saldo(repo, conta, date(2026, 1, 20)) == Decimal('250.00')
    assert _saldo(repo, conta, ORIGINAL) == Decimal('250.00')
    assert repo.carregar().ledger.estornos_entrada[0].data == ORIGINAL
    # retificação seguinte, para data posterior: some da data original e volta na nova data
    p2 = _previa(svc, r.dados['entrada_id'], conta, meio, MODALIDADE_RETIFICACAO, data=date(2026, 2, 10), valor=25000)
    svc.corrigir_entrada(operation_id=op(111), previa=p2)
    assert _saldo(repo, conta, date(2026, 1, 20)) == Decimal('0.00')
    assert _saldo(repo, conta, date(2026, 2, 9)) == Decimal('0.00')
    assert _saldo(repo, conta, date(2026, 2, 10)) == Decimal('250.00')


def test_mesma_data_correcao_mantem_original_ate_a_data_e_retificacao_nao(repo):
    svc, conta, meio, ident = _cenario(repo)
    c = _previa(svc, ident, conta, meio, MODALIDADE_CORRECAO, data=date(2026, 2, 10))
    r = _previa(svc, ident, conta, meio, MODALIDADE_RETIFICACAO, data=date(2026, 2, 10))
    assert c.data_estorno == date(2026, 2, 10) and r.data_estorno == ORIGINAL


@pytest.mark.parametrize('ajuste, trecho', [
    ({'modalidade': 'xpto'}, 'modalidade'),
    ({'data': date(2026, 1, 31)}, 'anterior a data da entrada original'),
    ({'data': date(2026, 2, 21)}, 'data futura'),
    ({'valor': 10000, 'descricao': 'original'}, 'sem alteracao'),
    ({'valor': 0}, 'valor_centavos'),
    ({'motivo': '  '}, 'motivo'),
])
def test_recusas_do_pedido(repo, ajuste, trecho):
    svc, conta, meio, ident = _cenario(repo)
    kw = dict(modalidade=MODALIDADE_CORRECAO, data=date(2026, 2, 10), valor=25000, descricao='x', motivo='m')
    kw.update(ajuste)
    with pytest.raises(domain.ValidationError, match=trecho):
        _previa(svc, ident, conta, meio, **kw)


def test_inelegiveis_inexistente_estornada_e_meio_de_saida(repo):
    svc, conta, meio, ident = _cenario(repo)
    saida = next(m for m in repo.carregar().ledger.meios if m.natureza == 'saida')
    with pytest.raises(domain.ValidationError):
        _previa(svc, ident, conta, saida)
    with pytest.raises(domain.ValidationError, match='inexistente'):
        _previa(svc, op(999), conta, meio)
    cancel = svc.previa_cancelamento_entrada(entrada_id=ident, data=date(2026, 2, 5), motivo='erro')
    svc.cancelar_entrada(operation_id=op(120), previa=cancel)
    with pytest.raises(domain.ValidationError, match='ja estornada'):          # estorno duplicado
        _previa(svc, ident, conta, meio)


def test_sucessor_duplicado_e_ciclo_barrados_pelo_dominio(repo):
    svc, conta, meio, ident = _cenario(repo)
    svc.corrigir_entrada(operation_id=op(130), previa=_previa(svc, ident, conta, meio))
    led = repo.carregar().ledger
    nova = next(e for e in led.entradas if e.corrige_id == ident)
    with pytest.raises(domain.ValidationError):                                    # segundo sucessor da mesma original
        domain.validate_ledger(replace(led, entradas=led.entradas + (replace(nova, id=g.uid('dup')),)))
    original = next(e for e in led.entradas if e.id == ident)
    outro = domain.EstornoEntrada(g.uid('x2'), nova.id, nova.data, nova.valor, 'erro')
    with pytest.raises(domain.ValidationError):                                    # ciclo
        domain.validate_ledger(replace(led, entradas=(replace(original, corrige_id=nova.id), nova),
                                       estornos_entrada=led.estornos_entrada + (outro,)))
    with pytest.raises(domain.ValidationError, match='ja estornada'):              # original corrigida não corrige de novo
        _previa(svc, ident, conta, meio, valor=30000)


def test_cadeia_de_correcoes_e_cancelamento_do_sucessor(repo):
    svc, conta, meio, ident = _cenario(repo)
    a = svc.corrigir_entrada(operation_id=op(140), previa=_previa(svc, ident, conta, meio, valor=20000))
    b = svc.corrigir_entrada(operation_id=op(141), previa=_previa(svc, a.dados['entrada_id'], conta, meio, valor=30000,
                                                                  data=date(2026, 2, 12)))
    led = repo.carregar().ledger
    assert len(led.entradas) == 3 and len(led.estornos_entrada) == 2
    c = svc.previa_cancelamento_entrada(entrada_id=b.dados['entrada_id'], data=date(2026, 2, 15), motivo='erro')
    svc.cancelar_entrada(operation_id=op(142), previa=c)           # compatível com o cancelamento anterior
    assert _saldo(repo, conta, HOJE) == Decimal('0.00')


def test_revisao_obsoleta_previa_adulterada_e_token(repo):
    svc, conta, meio, ident = _cenario(repo)
    previa = _previa(svc, ident, conta, meio)
    for campo in (dict(contas=()), dict(data_estorno=date(2026, 2, 11)), dict(exige_confirmacao=True),
                  dict(token='a' * 64), dict(referencia=date(2026, 2, 19)), dict(modalidade=MODALIDADE_RETIFICACAO)):
        with pytest.raises((domain.ValidationError, RevisaoDesatualizada)):
            svc.corrigir_entrada(operation_id=op(150), previa=replace(previa, **campo))
    with pytest.raises(domain.ValidationError):
        svc.corrigir_entrada(operation_id=op(150), previa=replace(previa, cabeca='zz'))
    with pytest.raises(domain.ValidationError):
        svc.corrigir_entrada(operation_id=op(150), previa='nao e previa')
    assert len(repo.carregar().ledger.entradas) == 1 and not repo.carregar().ledger.estornos_entrada
    svc.registrar_entrada(operation_id=op(151), conta_id=conta.id, meio_id=meio.id, data=ORIGINAL, valor_centavos=1,
                          descricao='outra')
    with pytest.raises(RevisaoDesatualizada):
        svc.corrigir_entrada(operation_id=op(152), previa=previa)
    assert not repo.carregar().ledger.estornos_entrada


def test_saldo_negativo_hoje_exige_token(repo):
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('-1.00'))
    svc, conta, meio, ident = _cenario(repo, base=replace(base, contas=(conta, *base.contas[1:])), valor=100)
    previa = _previa(svc, ident, conta, meio, valor=50, data=date(2026, 2, 10))
    assert previa.exige_confirmacao and previa.token
    antes = repo.carregar()
    for tok in (None, '0' * 64, 'xx'):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            svc.corrigir_entrada(operation_id=op(160), previa=previa, confirmacao=tok)
    assert (repo.carregar().revisao, repo.carregar().cabeca) == (antes.revisao, antes.cabeca)
    svc.corrigir_entrada(operation_id=op(160), previa=previa, confirmacao=previa.token)
    assert len(repo.carregar().ledger.estornos_entrada) == 1


def _negativo_intermediario(repo):
    """Conta de saldo zero: a entrada de 100 é gasta numa transferência; adiar a entrada gera negativo no meio, não hoje."""
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('0.00'))
    base = replace(base, contas=(conta, *base.contas[1:]))
    svc, conta, meio, ident = _cenario(repo, base=base, valor=10000)
    trf = ServicoTransferencias(repo, hoje=lambda: HOJE)
    p = trf.previa_registro(conta_origem_id=conta.id, conta_destino_id=base.contas[1].id, data=date(2026, 2, 5),
                            valor_centavos=10000)
    trf.confirmar(operation_id=op(170), previa=p, confirmacao=p.token_confirmacao)
    return svc, conta, meio, ident


def test_negativo_intermediario_exige_confirmacao_mesmo_com_hoje_positivo(repo):
    svc, conta, meio, ident = _negativo_intermediario(repo)
    previa = _previa(svc, ident, conta, meio, MODALIDADE_RETIFICACAO, data=date(2026, 2, 10), valor=10000)
    c = previa.contas[0]
    assert c.hoje_depois == 0 and c.pior_data == date(2026, 2, 5) and previa.exige_confirmacao
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.corrigir_entrada(operation_id=op(171), previa=previa)
    svc.corrigir_entrada(operation_id=op(171), previa=previa, confirmacao=previa.token)
    assert len(repo.carregar().ledger.estornos_entrada) == 1


@pytest.mark.parametrize('ponto', ['apos_inserir_estorno_entrada', 'apos_inserir_entrada', 'antes_commit'])
def test_falha_transacional_reverte_tudo(repo, ponto):
    svc, conta, meio, ident = _cenario(repo)
    previa = _previa(svc, ident, conta, meio)
    antes = repo.carregar()

    def falhar(nome):
        if nome == ponto:
            raise RuntimeError('falha sintetica')
    repo._gancho = falhar
    with pytest.raises(RuntimeError):
        svc.corrigir_entrada(operation_id=op(180), previa=previa)
    repo._gancho = lambda _: None
    depois = repo.carregar()
    assert (depois.revisao, depois.cabeca, depois.ledger) == (antes.revisao, antes.cabeca, antes.ledger)
    for tabela in ('operacao_registrada', 'auditoria'):
        assert repo._con.execute(f'SELECT count(*) FROM {tabela} WHERE operation_id=?', (op(180),)).fetchone()[0] == 0
    assert repo.verificar_integridade()['integrity_check'] == ['ok']
    assert not svc.corrigir_entrada(operation_id=op(180), previa=previa).replay


@pytest.mark.parametrize('modalidade, tipo', [(MODALIDADE_CORRECAO, 'corrigir_entrada'),
                                              (MODALIDADE_RETIFICACAO, 'retificar_entrada')])
def test_auditoria_registra_o_tipo_da_modalidade(repo, modalidade, tipo):
    svc, conta, meio, ident = _cenario(repo)
    svc.corrigir_entrada(operation_id=op(190), previa=_previa(svc, ident, conta, meio, modalidade))
    assert repo._con.execute('SELECT count(*) FROM auditoria WHERE operation_id=?', (op(190),)).fetchone()[0] == 1
    assert repo._con.execute('SELECT tipo FROM operacao_registrada WHERE operation_id=?', (op(190),)).fetchone()[0] == tipo
    assert repo.verificar_integridade()['integrity_check'] == ['ok']


def test_mesma_operacao_com_pedido_diferente_e_recusada(repo):
    svc, conta, meio, ident = _cenario(repo)
    svc.corrigir_entrada(operation_id=op(195), previa=_previa(svc, ident, conta, meio))
    led = repo.carregar().ledger
    nova = next(e for e in led.entradas if e.corrige_id == ident)
    p2 = _previa(svc, nova.id, conta, meio, valor=99999, data=date(2026, 2, 12))
    with pytest.raises(IdempotenciaConflito):
        svc.corrigir_entrada(operation_id=op(195), previa=p2)


def _recusa(chamada):
    with pytest.raises(domain.ValidationError) as erro:
        chamada()
    return traduzir(erro.value)


def test_recusas_de_negocio_chegam_ao_usuario_com_mensagem_propria(repo):
    """Cada recusa do serviço tem tradução própria (não cai na mensagem genérica) e a já estornada pede recarga."""
    svc, conta, meio, ident = _cenario(repo)
    generica = traduzir(domain.ValidationError('texto sem regra')).mensagem
    sem_alterar = dict(valor=10000, descricao='original')
    esperado = [
        (lambda: _previa(svc, ident, conta, meio, **sem_alterar), 'Nada foi alterado'),
        (lambda: _previa(svc, ident, conta, meio, modalidade=MODALIDADE_RETIFICACAO, data=ORIGINAL, **sem_alterar),
         'Nada foi alterado'),
        (lambda: _previa(svc, ident, conta, meio, data=date(2026, 1, 31)), 'anterior à data da entrada original'),
    ]
    for chamada, trecho in esperado:
        t = _recusa(chamada)
        assert t.mensagem != generica and trecho in t.mensagem, (t.mensagem, trecho)
    assert 'use Retificar' in _recusa(esperado[0][0]).mensagem
    svc.corrigir_entrada(operation_id=op(196), previa=_previa(svc, ident, conta, meio))
    t = _recusa(lambda: _previa(svc, ident, conta, meio))
    assert t.mensagem == 'Esta entrada já foi estornada.' and t.recarregar and t.previa_obsoleta
    divergente = traduzir(domain.ValidationError('previa: divergente da operacao'))
    assert divergente.mensagem != generica and divergente.previa_obsoleta


# ------------------------------------------------------------------------------------------------ Flet
def _tela(repo, valor=10000, base=None):
    svc, conta, meio, ident = _cenario(repo, valor=valor, base=base)
    tela = TelaFinanceiro(Pagina(), repo, hoje=lambda: HOJE)
    item = next(i for i in tela.consultas.consultar_entradas().itens if i.entrada_id == ident)
    return tela, item, svc


def _botao(painel, texto):
    def varrer(c):
        if getattr(c, 'content', None) == texto:
            return c
        for filho in (getattr(c, 'controls', None) or []) + ([c.content] if hasattr(c, 'content') and not isinstance(c.content, str) and c.content is not None else []):
            achado = varrer(filho)
            if achado is not None:
                return achado
    return varrer(painel)


def test_flet_corrigir_previa_editar_confirmar_e_mensagem_na_lista(repo):
    tela, item, svc = _tela(repo)
    assert 'Corrigir entrada' in _textos_botoes(tela._renderizar_entrada(item))
    tela._abrir_correcao(item)
    c = tela._correcao_campos
    assert c['valor'].value == '100,00' and c['conta'].value == item.conta_id and c['meio'].value == item.meio_id
    c['valor'].value, c['motivo'].value = '250,00', 'erro'
    tela._gerar_previa_correcao(None)
    assert tela._correcao_previa is not None and c['valor'].disabled
    assert _botao(tela._correcao_painel, 'Confirmar correção') is not None
    tela._editar_correcao(None)
    assert tela._correcao_previa is None and not c['valor'].disabled
    tela._gerar_previa_correcao(None)
    tela._confirmar_correcao(None)
    assert len(repo.carregar().ledger.estornos_entrada) == 1
    primeiro = tela.lista_entradas.controls[0]
    assert getattr(primeiro, 'value', '') == 'Correção registrada com sucesso.'      # junto da lista, não só no topo
    itens = tela.consultas.consultar_entradas().itens
    assert len(itens) == 3
    for i in itens:
        botoes = _textos_botoes(tela._renderizar_entrada(i))
        assert ('Corrigir entrada' in botoes) == (i.situacao == 'EFETIVA')


def test_flet_modalidade_ajusta_data_recusa_sem_motivo_e_fechar(repo):
    tela, item, svc = _tela(repo)
    tela._abrir_correcao(item)
    tela._correcao_modalidade.value = MODALIDADE_RETIFICACAO
    tela._mudar_modalidade_correcao(None)
    assert tela._correcao_campos['data'].value == item.data
    tela._correcao_campos['valor'].value = '120,00'
    tela._gerar_previa_correcao(None)                       # sem motivo
    assert tela._correcao_previa is None
    tela._correcao_campos['valor'].value = 'abc'
    tela._correcao_campos['motivo'].value = 'm'
    tela._gerar_previa_correcao(None)
    assert tela._correcao_previa is None
    tela._fechar_correcao(None)
    assert tela._correcao_painel is None and not repo.carregar().ledger.estornos_entrada
    tela._abrir_correcao(item)
    tela._abrir_cancelamento(item)                          # abrir o cancelamento fecha a correção
    assert tela._correcao_painel is None and tela._cancelamento_painel is not None


def test_flet_saldo_negativo_exige_checkbox(repo):
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('-1.00'))
    tela, item, svc = _tela(repo, valor=100, base=replace(base, contas=(conta, *base.contas[1:])))
    tela._abrir_correcao(item)
    tela._correcao_campos['valor'].value, tela._correcao_campos['motivo'].value = '0,50', 'erro'
    tela._gerar_previa_correcao(None)
    assert tela._correcao_previa.exige_confirmacao
    botao = _botao(tela._correcao_painel, 'Confirmar correção')
    assert botao.disabled
    tela._confirmar_correcao(None)
    assert not repo.carregar().ledger.estornos_entrada
    caixa = next(c for c in tela._correcao_painel.content.controls if c.__class__.__name__ == 'Checkbox')
    caixa.value = True
    tela._reconhecer_correcao(type('E', (), {'control': caixa})())
    assert not _botao(tela._correcao_painel, 'Confirmar correção').disabled
    tela._confirmar_correcao(None)
    assert len(repo.carregar().ledger.estornos_entrada) == 1


def test_rodape_nao_nega_mais_a_correcao_de_entradas(repo):
    tela, _, _ = _tela(repo)
    texto = TelaFinanceiro.definir_gestao.__code__.co_consts
    assert not any(isinstance(c, str) and 'estorno e retificação' in c and 'entradas' in c for c in texto)


def test_mover_entrada_para_outra_conta_avalia_a_conta_original(repo):
    svc, conta, meio, ident = _negativo_intermediario(repo)
    destino = repo.carregar().ledger.contas[1]
    previa = svc.previa_correcao_entrada(modalidade=MODALIDADE_CORRECAO, entrada_id=ident, data=date(2026, 2, 10),
                                         conta_id=destino.id, meio_id=meio.id, valor_centavos=10000,
                                         descricao='na outra conta', motivo='conta errada')
    assert [c.nome for c in previa.contas] == [conta.nome, destino.nome]
    assert previa.contas[0].hoje_depois == -10000 and previa.exige_confirmacao
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        svc.corrigir_entrada(operation_id=op(200), previa=previa)
    svc.corrigir_entrada(operation_id=op(200), previa=previa, confirmacao=previa.token)
