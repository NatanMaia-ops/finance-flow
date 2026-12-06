"""FIN-05C: anulações, retificações e vínculos financeiros na interface (Movimentações e sub-aba Transferências).

Nenhum teste abre janela. Bancos sintéticos: a demonstração do C2 (relógio fixo em 13/10/2026) para pagamentos, e o cenário da
FIN-04 (hoje 30/11/2026; Caixa 100,00, Banco 500,00, Reserva 10,00, Tardia 200,00) para transferências e para o negativo
intermediário. O efeito é conferido no livro financeiro, na auditoria e nos vínculos, nunca só pelo texto exibido.
"""
import asyncio
from datetime import date

import flet as ft
import pytest

from casa_v2.aplicacao import vinculos_financeiros as vf
from casa_v2.aplicacao.gestao_financeira import ServicoGestaoFinanceira
from casa_v2.aplicacao.transferencias import ServicoTransferencias
from casa_v2.aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from casa_v2.dominio import domain
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.transferencias import ANULAR, RETIFICAR
from casa_v2.navegacao import AplicacaoCasaDoLeite, MODULO_MOVIMENTACOES
from casa_v2.tela_financeiro import SECAO_TRANSFERENCIA
from tests.apoio import demo_consultas_financeiras as demo
from tests.test_atomicidade import Falha, _falhar_em
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_fin04_transferencias import HOJE as HOJE_TF
from tests.test_fin04_transferencias import _led, _s, _tid, _transferir, cen  # noqa: F401  (fixture)
from tests.test_historia_recuperacao import _marcas
from tests.test_movimentacoes_interface import HOJE
from tests.test_tela_financeiro import Pagina

PAG_FORNECEDOR = "965e0021"        # 750,00 em 06/10/2026, Caixa Interno, PIX (obrigação Fermento)
PAG_FUNCIONARIO = "0b007e92"       # 620,00 em 10/10/2026, funcionário, efetivo
D10, D15, D20 = date(2026, 11, 10), date(2026, 11, 15), date(2026, 11, 20)
REPLAY = "Esta operação já tinha sido registrada; nada foi duplicado."


# ------------------------------------------------------------------ apoio
def _r(c):
    return asyncio.run(c)


def _app_demo(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    app = AplicacaoCasaDoLeite(Pagina(width=1280), repo, hoje=lambda: HOJE)
    app.montar()
    _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
    return repo, app


def _app_tf(cen):
    app = AplicacaoCasaDoLeite(Pagina(width=1280), cen.repo, hoje=lambda: HOJE_TF)
    app.montar()
    _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
    _r(app.financeiro.navegar_movimentacoes(SECAO_TRANSFERENCIA)(None))
    return app


def _pg(app, prefixo):
    app.financeiro.atualizar_historico()
    return next(i for i in app.financeiro._itens_historico if i.pagamento_id.startswith(prefixo))


def _nomes(raiz):
    return [b.content for b in _percorrer(raiz) if isinstance(b, (ft.Button, ft.OutlinedButton))]


def _botao(raiz, nome):
    return next(b for b in _percorrer(raiz) if isinstance(b, (ft.Button, ft.OutlinedButton)) and b.content == nome)


def _linha_pag(app, item):
    for c in app.financeiro.lista_historico.controls:
        if c is app.gestao_pagamento.conteudo:
            continue
        t = _textos_visiveis(c)
        if any(item.beneficiario in x for x in t) and any(item.data in x for x in t) and any(item.valor in x for x in t):
            return c
    raise AssertionError("linha de pagamento nao encontrada")


def _texto(raiz):
    return " ".join(_textos_visiveis(raiz))


def _confirmar(painel):
    painel.confirma.value = True
    _r(painel.mudou_confirmacao(None))
    assert not painel.btn_confirmar.disabled
    _r(painel.confirmar(None))


def _vinculo(repo, registro_prefixo):
    vinc = ServicoVinculosFinanceiros(repo).por_registro()
    return next(n for k, n in vinc.items() if k.startswith(registro_prefixo))


def _saldo(repo, nome):
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    return next(c.saldo_real_centavos for c in pos.contas if c.nome == nome)


@pytest.fixture
def contador_vinculos(monkeypatch):
    chamadas = []
    original = ServicoVinculosFinanceiros.por_registro

    def contar(self, *a, **kw):
        chamadas.append(1)
        return original(self, *a, **kw)
    monkeypatch.setattr(ServicoVinculosFinanceiros, "por_registro", contar)
    return chamadas


# ================================================================== anulação de pagamento
def test_anulacao_de_pagamento_de_fornecedor_pela_tela(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        item = _pg(app, PAG_FORNECEDOR)
        saldo = _saldo(repo, "Caixa Interno")
        _r(app._gerir_pagamento(item, "anular_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "anular_fornecedor" and p.titulo.value.startswith("Anular pagamento lançado por engano")
        assert p.contexto.value == "Registro original: pagamento de R$ 750,00 em 06/10/2026."      # identifica o original
        assert "deixa de valer desde a data original" in p.ajuda.value and "nada é apagado" in p.ajuda.value
        assert "Não é devolução de dinheiro" in p.ajuda.value
        assert p.motivo.visible and not p.data.visible and not p.grupo_pagamento.visible        # a data é do serviço
        marcas = _marcas(repo)
        _r(p.gerar_previa(None))                                                                # motivo obrigatório
        assert not p.fluxo.tem_previa and "motivo" in p.status.value.lower() and _marcas(repo) == marcas
        p.motivo.value = "Lancado por engano"
        _r(p.gerar_previa(None))
        textos = _texto(p.conteudo)
        assert p.fluxo.tem_previa and "Data do pagamento original" in textos and "06/10/2026" in textos
        assert "Data da anulação (definida pelo sistema)" in textos and "R$ 750,00" in textos
        assert "Saldo hoje, Caixa Interno" in textos and "Em aberto da obrigação" in textos
        assert "períodos passados" in p.aviso.value and p.aviso.visible                          # aviso de alteração histórica
        assert p.confirma.visible and p.btn_confirmar.disabled and "06/10/2026" in p.confirma.label
        assert len(p.confirma.label) <= 100
        for proibido in ("excluí", "apagad", "devolvido pelo banco"):
            assert proibido not in p.previa.value.lower().replace("nada é apagado", "")
        _r(p.confirmar(None))                                                                   # sem a confirmação explícita
        assert "Marque a confirmação" in p.status.value and _marcas(repo) == marcas
        _confirmar(p)
        assert "anulado desde a data original" in p.status.value and not p.formulario.visible
        assert not p.status.value.startswith(REPLAY)
        led = repo.carregar().ledger
        est = next(e for e in led.estornos if e.pagamento_id.startswith(PAG_FORNECEDOR))
        assert est.data == date(2026, 10, 6) and est.motivo == "Lancado por engano"            # na data do original
        assert any(x.id.startswith(PAG_FORNECEDOR) for x in led.pagamentos)                    # o original fica
        assert _vinculo(repo, PAG_FORNECEDOR).natureza == vf.ANULACAO
        assert _saldo(repo, "Caixa Interno") == saldo + 75_000
        item2 = _pg(app, PAG_FORNECEDOR)                                                       # consulta recarregada
        assert item2.inativo_financeiro and item2.situacao_rotulo == "Anulado"
        assert "Anulado desde a data original (06/10/2026): Lancado por engano" in item2.detalhe_eventos
        assert _nomes(_linha_pag(app, item2)) == []                                             # sem nova neutralização
    finally:
        repo.fechar()


def test_anulacao_de_pagamento_de_funcionario_usa_o_modo_do_funcionario(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "anular_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "anular_funcionario" and p.pagamento.funcionario and not p.data.visible
        p.motivo.value = "Duplicado"
        _r(p.gerar_previa(None))
        textos = _texto(p.conteudo)
        assert "10/10/2026" in textos and "R$ 620,00" in textos and "Em aberto da obrigação" not in textos
        _confirmar(p)
        led = repo.carregar().ledger
        est = next(e for e in led.estornos if e.pagamento_id.startswith(PAG_FUNCIONARIO))
        assert est.data == date(2026, 10, 10) and _vinculo(repo, PAG_FUNCIONARIO).natureza == vf.ANULACAO
        assert _pg(app, PAG_FUNCIONARIO).situacao_rotulo == "Anulado"
    finally:
        repo.fechar()


# ================================================================== retificação de pagamento
def test_retificacao_de_fornecedor_para_data_anterior_mostra_datas_e_valores_e_liga_o_substituto(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "retificar_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "retificar_fornecedor" and p.data.visible and p.data.label.startswith("Data corrigida")
        assert p.data.value == "06/10/2026" and p.valor.value == "750,00" and p.conta.value and p.meio.value
        p.data.value, p.valor.value, p.motivo.value = "03/10/2026", "700,00", "Data e valor errados"
        _r(p.gerar_previa(None))
        textos = _texto(p.conteudo)
        assert p.fluxo.tem_previa, p.status.value
        for trecho in ("Data original", "06/10/2026", "Data corrigida", "03/10/2026", "Valor original", "R$ 750,00",
                       "Valor corrigido", "R$ 700,00", "Saldo hoje, Caixa Interno"):
            assert trecho in textos, trecho
        assert "períodos passados" in p.aviso.value and p.confirma.visible
        antes = repo.carregar()
        _confirmar(p)
        depois = repo.carregar()
        assert depois.revisao == antes.revisao + 1                                             # uma única operação
        assert "retificado" in p.status.value and "03/10/2026" in p.status.value and "R$ 700,00" in p.status.value
        led = depois.ledger
        sub = led.pagamentos[-1]
        assert sub.corrige_id.startswith(PAG_FORNECEDOR) and sub.data == date(2026, 10, 3)
        est = next(e for e in led.estornos if e.pagamento_id.startswith(PAG_FORNECEDOR))
        assert est.data == date(2026, 10, 6)                                                   # anulado na data original
        n = _vinculo(repo, PAG_FORNECEDOR)
        assert (n.natureza, n.substituto_id, n.data_substituto) == (vf.RETIFICACAO, sub.id, date(2026, 10, 3))
        original = _pg(app, PAG_FORNECEDOR)
        assert original.situacao_rotulo == "Retificado" and "substituído pelo pagamento de 03/10/2026" in original.detalhe_eventos
        substituto = _pg(app, sub.id[:8])
        assert substituto.vinculo == "Substitui o pagamento de 06/10/2026 (retificação)"
        assert set(_nomes(_linha_pag(app, substituto))) == {"Estornar", "Corrigir", "Anular", "Retificar"}  # efetivo
        assert _nomes(_linha_pag(app, original)) == []
    finally:
        repo.fechar()


def test_retificacao_de_funcionario_para_data_posterior_e_permitida_e_anterior_recusada(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "retificar_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "retificar_funcionario" and "não pode ser anterior à data original" in p.ajuda.value
        marcas = _marcas(repo)
        p.data.value, p.motivo.value = "08/10/2026", "Data errada"                             # anterior: FIN-06B
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and p.btn_confirmar.disabled
        assert "não pode ser anterior à data original" in p.status.value and "Traceback" not in p.status.value
        assert _marcas(repo) == marcas
        p.data.value = "12/10/2026"
        _r(p.mudou(None))
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa and "12/10/2026" in _texto(p.conteudo)
        _confirmar(p)
        led = repo.carregar().ledger
        assert led.pagamentos[-1].corrige_id.startswith(PAG_FUNCIONARIO) and led.pagamentos[-1].data == date(2026, 10, 12)
        assert _vinculo(repo, PAG_FUNCIONARIO).natureza == vf.RETIFICACAO
    finally:
        repo.fechar()


def test_estorno_e_correcao_continuam_distintos_de_anulacao_e_retificacao(tmp_path):
    """A situação exibida vem da natureza do serviço de vínculos: correção (mesma data) não vira retificação."""
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "corrigir_fornecedor"))
        p = app.gestao_pagamento
        assert "use Retificar" in p.ajuda.value
        p.valor.value, p.motivo.value = "700,00", "Valor errado"
        _r(p.gerar_previa(None))
        _r(p.confirmar(None))
        assert _vinculo(repo, PAG_FORNECEDOR).natureza == vf.CORRECAO
        original = _pg(app, PAG_FORNECEDOR)
        assert original.situacao_rotulo == "Corrigido" and original.detalhe_eventos.startswith("Corrigido em 13/10/2026")
        sub = repo.carregar().ledger.pagamentos[-1]
        assert _pg(app, sub.id[:8]).vinculo == "Substitui o pagamento de 06/10/2026 (correção)"
        # estorno simples do funcionário: natureza estorno, texto de estorno
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "estornar_fornecedor"))
        q = app.gestao_pagamento
        q.motivo.value = "Voltou"
        _r(q.gerar_previa(None))
        _r(q.confirmar(None))
        assert _pg(app, PAG_FUNCIONARIO).situacao_rotulo == "Estornado"
    finally:
        repo.fechar()


# ================================================================== prévia: invalidação e a prévia apresentada
def test_aviso_de_escopo_nao_nega_anulacao_e_retificacao(tmp_path):
    """Homologação (run5): o rodapé de Movimentações ainda dizia que retificação de transferência não existia."""
    repo, app = _app_demo(tmp_path)
    try:
        aviso = app.financeiro.aviso_escopo.value
        assert "retificação de transferências" not in aviso and "correção retroativa da data" not in aviso
        assert "eventos de cheque" in aviso and "funcionário para data anterior" in aviso
        assert "entradas" not in aviso                      # FIN-06B: cancelamento, correção e retificação de entradas existem
    finally:
        repo.fechar()


def test_alterar_campo_invalida_a_previa_e_a_confirmacao_usa_a_previa_apresentada_sem_muta_la(tmp_path, monkeypatch):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "retificar_fornecedor"))
        p = app.gestao_pagamento
        p.data.value, p.motivo.value = "07/10/2026", "Data errada"
        _r(p.gerar_previa(None))
        p.confirma.value = True
        _r(p.mudou_confirmacao(None))
        _r(p.mudou(None))                                                                       # editou um campo
        assert not p.fluxo.tem_previa and p.btn_confirmar.disabled and not p.confirma.visible and p.confirma.value is False
        marcas = _marcas(repo)
        _r(p.confirmar(None))
        assert "Gere a prévia" in p.status.value and _marcas(repo) == marcas
        _r(p.gerar_previa(None))
        apresentada = p.fluxo._previa
        retrato = (apresentada.pedido, dict(apresentada.valores), dict(apresentada.datas), apresentada.selo)
        recebidas = []
        original = ServicoGestaoFinanceira.confirmar

        def espiar(self, *, operation_id, previa, confirmacao=None):
            recebidas.append(previa)
            return original(self, operation_id=operation_id, previa=previa, confirmacao=confirmacao)
        monkeypatch.setattr(ServicoGestaoFinanceira, "confirmar", espiar)
        _confirmar(p)
        assert recebidas == [apresentada] and recebidas[0] is apresentada                     # a mesma prévia, objeto intacto
        assert (apresentada.pedido, dict(apresentada.valores), dict(apresentada.datas), apresentada.selo) == retrato
    finally:
        repo.fechar()


def test_previa_obsoleta_recebe_mensagem_controlada_e_nao_grava(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "anular_fornecedor"))
        p = app.gestao_pagamento
        p.motivo.value = "Engano"
        _r(p.gerar_previa(None))
        # outra sessão estorna o mesmo pagamento depois da prévia
        svc = ServicoGestaoFinanceira(repo, hoje=lambda: HOJE)
        pid = _pg(app, PAG_FORNECEDOR).pagamento_id
        outra = svc.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=HOJE, motivo="Outra sessao")
        svc.confirmar(operation_id="00000000-0000-4000-8000-00000000c501", previa=outra)
        marcas = _marcas(repo)
        p.confirma.value = True
        _r(p.confirmar(None))
        assert not p.status.value.startswith(REPLAY) and "Traceback" not in p.status.value
        assert "Gere uma nova prévia" in p.status.value
        assert _marcas(repo) == marcas and not p.fluxo.tem_previa
        assert _vinculo(repo, PAG_FORNECEDOR).natureza == vf.ESTORNO                         # nada anulado por cima
    finally:
        repo.fechar()


# ================================================================== replay e cliques repetidos
def test_replay_apos_falha_depois_do_commit_nao_duplica_e_recarrega_as_consultas(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "anular_fornecedor"))
        p = app.gestao_pagamento
        p.motivo.value = "Engano"
        _r(p.gerar_previa(None))
        _falhar_em(repo, "apos_commit")
        _confirmar(p)                                                                           # gravou, mas a tela não sabe
        repo._gancho = lambda nome: None
        assert p.fluxo.tem_previa and p.formulario.visible and "anulado" not in p.status.value.lower()
        led = repo.carregar().ledger
        assert sum(e.pagamento_id.startswith(PAG_FORNECEDOR) for e in led.estornos) == 1
        marcas = _marcas(repo)
        desfechos = []
        original = p.fluxo.confirmar

        def espiar(**kw):
            d = original(**kw)
            desfechos.append(d)
            return d
        p.fluxo.confirmar = espiar
        _r(p.confirmar(None))                                                                   # o operador repete
        assert desfechos[-1].ok and desfechos[-1].replay is True
        assert p.status.value.startswith(REPLAY) and "Situação registrada anteriormente" in p.status.value
        assert "06/10/2026" in p.status.value and "R$ 750,00" in p.status.value                # dados do serviço
        assert _marcas(repo) == marcas                                                          # nada novo gravado
        assert _pg(app, PAG_FORNECEDOR).situacao_rotulo == "Anulado"                            # consulta recarregada
        _r(p.confirmar(None))                                                                   # terceiro clique
        assert "Gere a prévia" in p.status.value and _marcas(repo) == marcas
        integ = repo.verificar_integridade()
        assert integ["integrity_check"] == ["ok"] and integ["foreign_key_violacoes"] == 0
    finally:
        repo.fechar()


def test_falha_na_recarga_depois_do_sucesso_nao_faz_a_operacao_parecer_desfeita(tmp_path, monkeypatch):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "anular_fornecedor"))
        p = app.gestao_pagamento
        p.motivo.value = "Engano"
        _r(p.gerar_previa(None))

        def falhar(self, **kw):
            raise domain.ValidationError("historico: leitura concorrente")
        monkeypatch.setattr(AdaptadorConsultasFinanceiras, "consultar_historico", falhar)
        _confirmar(p)
        assert "anulado desde a data original" in p.status.value and not p.formulario.visible   # sucesso continua anunciado
        assert _vinculo(repo, PAG_FORNECEDOR).natureza == vf.ANULACAO                         # e gravado
        texto = _texto(app.financeiro.lista_historico)
        assert "Os dados mudaram durante a consulta" in texto and app.financeiro._itens_historico == ()
        assert "Ativo (efetivado)" not in texto                                                # nada do estado antigo à vista
        monkeypatch.undo()
        assert _pg(app, PAG_FORNECEDOR).situacao_rotulo == "Anulado"
    finally:
        repo.fechar()


def test_cliques_repetidos_depois_do_sucesso_nao_gravam_de_novo(tmp_path):
    repo, app = _app_demo(tmp_path)
    try:
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "anular_fornecedor"))
        p = app.gestao_pagamento
        p.motivo.value = "Engano"
        _r(p.gerar_previa(None))
        _confirmar(p)
        marcas = _marcas(repo)
        for _ in range(3):
            _r(p.confirmar(None))
            assert "Gere a prévia" in p.status.value
        assert _marcas(repo) == marcas
    finally:
        repo.fechar()


# ================================================================== vínculos: lote, erros e incoerência
def test_vinculos_lidos_uma_vez_por_carregamento_e_paginacao_nao_reconsulta(tmp_path, contador_vinculos):
    repo, app = _app_demo(tmp_path)
    try:
        contador_vinculos.clear()
        assert app.financeiro.atualizar_historico()
        assert len(contador_vinculos) == 1                                                      # não é por linha
        contador_vinculos.clear()
        assert app.financeiro.garantir_historico()                                              # mesma revisão: reaproveita
        assert contador_vinculos == []
        assert app.transferencias.carregar() and len(contador_vinculos) == 1
        contador_vinculos.clear()
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "anular_fornecedor"))
        contador_vinculos.clear()
        p = app.gestao_pagamento
        p.motivo.value = "Engano"
        _r(p.gerar_previa(None))
        _confirmar(p)                                                                           # invalida e recarrega
        assert len(contador_vinculos) == 2, contador_vinculos                                  # histórico e transferências
    finally:
        repo.fechar()


def test_vinculos_incoerentes_escondem_o_historico_com_erro_controlado(tmp_path, monkeypatch):
    repo, app = _app_demo(tmp_path)
    try:
        def falhar(self):
            raise domain.ValidationError("vinculos: operacao registrada incoerente")
        monkeypatch.setattr(ServicoVinculosFinanceiros, "por_registro", falhar)
        assert not app.financeiro.atualizar_historico()
        texto = _texto(app.financeiro.lista_historico)
        assert "anulações e retificações não pôde ser conferido" in texto and "Traceback" not in texto
        assert app.financeiro._itens_historico == ()                                            # nada enganoso à vista
        assert not app.transferencias.carregar() and app.transferencias.itens == ()
        assert "não pôde ser conferido" in _texto(app.transferencias.lista)
    finally:
        repo.fechar()


def test_leitura_dos_vinculos_divergente_da_consulta_e_recusada(tmp_path, monkeypatch):
    repo, app = _app_demo(tmp_path)
    try:
        monkeypatch.setattr(ServicoVinculosFinanceiros, "por_registro", lambda self: {})   # demo tem estornos
        assert not app.financeiro.atualizar_historico()
        assert "Os dados mudaram durante a consulta" in _texto(app.financeiro.lista_historico)
        assert app.financeiro._itens_historico == ()
    finally:
        repo.fechar()


def test_estorno_antigo_sem_classificacao_mantem_o_texto_e_nao_inventa_natureza(tmp_path, monkeypatch):
    repo, app = _app_demo(tmp_path)
    try:
        original = ServicoVinculosFinanceiros.por_registro

        def indeterminar(self):
            from dataclasses import replace
            return {k: replace(n, natureza=vf.INDETERMINADA) for k, n in original(self).items()}
        monkeypatch.setattr(ServicoVinculosFinanceiros, "por_registro", indeterminar)
        app.financeiro.atualizar_historico()
        estornados = [i for i in app.financeiro._itens_historico if i.inativo_financeiro and not i.eh_cheque]
        assert estornados
        for i in estornados:
            assert i.situacao_rotulo == "Estornado" and i.detalhe_eventos.startswith("Estornado em ")
            assert not any(x in i.detalhe_eventos for x in ("Anulado", "Retificado", "Corrigido"))
    finally:
        repo.fechar()


# ================================================================== transferências
def _cenario_obrigatorio(cen):
    """Caixa 100,00 recebe 500,00 do Banco em 10/11 e paga 300,00 em 15/11 (o da FIN-05A-R1)."""
    tid = _tid(_transferir(cen, "Banco", "Caixa", 50_000, data=D10))
    oid = cen.obrigacao(30_000)
    cen.pagar(oid, 30_000, data=D15)
    return tid


def test_retificacao_de_transferencia_mostra_o_negativo_intermediario_com_saldo_final_positivo(cen):
    tid = _cenario_obrigatorio(cen)
    app = _app_tf(cen)
    p = app.transferencias
    assert p.itens[0].transferencia_id == tid
    p.abrir(tid, RETIFICAR, "x")
    assert p.data.visible and p.data.label.startswith("Data corrigida") and p.data.value == "10/11/2026"
    assert p.origem.value == cen.id["Banco"] and p.destino.value == cen.id["Caixa"] and p.valor.value == "500,00"
    p.data.value, p.motivo.value = "20/11/2026", "Data errada"
    _r(p.gerar_previa(None))
    assert p.fluxo.tem_previa, p.status.value
    textos = _texto(p.bloco_previa)
    assert "200,00 em 15/11/2026" in p.aviso.value and "Caixa" in p.aviso.value               # conta, data e valor
    assert "Pior saldo negativo, Caixa" in textos and "Não executa operação bancária real" in textos
    assert "saldo negativo" in p.confirma.label and p.btn_confirmar.disabled
    assert len(p.confirma.label) <= 100          # homologação (run4): rótulo longo era cortado a 1280 px
    marcas = cen.marcas()
    _r(p.confirmar(None))
    assert "Marque a confirmação" in p.status.value and cen.marcas() == marcas
    _confirmar(p)
    assert "Retificada" in p.status.value or "retificada" in p.status.value
    assert [_s(cen, "Caixa", d) for d in (D10, D15, D20, HOJE_TF)] == [100, -200, 300, 300]
    assert _vinculo(cen.repo, tid).natureza == vf.RETIFICACAO
    por_id = {i.transferencia_id: i for i in p.itens}
    assert por_id[tid].situacao == "Retificada (deixou de valer desde 10/11/2026)" and por_id[tid].estornada
    sub = _led(cen).transferencias[-1]
    assert por_id[sub.id].detalhe_vinculo == "Retifica a transferência de 10/11/2026"
    assert por_id[tid].detalhe_vinculo == "Retificada pela transferência de 20/11/2026"


def test_anulacao_de_transferencia_pela_tela_e_detalhes_continuam_acessiveis(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D10))
    app = _app_tf(cen)
    p = app.transferencias
    _r(_botao(p.lista.controls[0], "Anular").on_click(None))
    assert p.modo == ANULAR and p.motivo.visible and not p.data.visible and not p.data_evento.visible
    assert "Registro original: transferência de R$ 20,00 em 10/11/2026" in p.contexto.value
    _r(p.gerar_previa(None))
    assert not p.fluxo.tem_previa and "motivo" in p.status.value.lower()
    p.motivo.value = "Engano"
    _r(p.gerar_previa(None))
    assert p.fluxo.tem_previa and "10/11/2026" in _texto(p.bloco_previa)
    assert "nada é apagado" in p.ajuda.value and "Não executa nenhuma operação bancária real" in p.ajuda.value
    _confirmar(p)
    led = _led(cen)
    assert led.estornos_transferencia[-1].data == D10 and _vinculo(cen.repo, tid).natureza == vf.ANULACAO
    linha = p.lista.controls[0]
    assert set(_nomes(linha)) == {"Detalhes"}                                                   # sem nova neutralização
    assert "Anulada desde a data original (10/11/2026)" in _texto(linha)
    _r(_botao(linha, "Detalhes").on_click(None))
    det = _texto(p.detalhes)
    assert "Motivo da neutralização" in det and "Engano" in det


def test_replay_de_transferencia_nao_anuncia_nova_operacao(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D10))
    app = _app_tf(cen)
    p = app.transferencias
    p.abrir(tid, ANULAR, "x")
    p.motivo.value = "Engano"
    _r(p.gerar_previa(None))
    _falhar_em(cen.repo, "apos_commit")
    _confirmar(p)
    cen.repo._gancho = lambda nome: None
    assert p.fluxo.tem_previa and len(_led(cen).estornos_transferencia) == 1
    marcas = cen.marcas()
    _r(p.confirmar(None))
    assert p.status.value.startswith(REPLAY) and "Situação registrada anteriormente" in p.status.value
    assert cen.marcas() == marcas and len(_led(cen).estornos_transferencia) == 1
    assert p.itens[0].situacao.startswith("Anulada")                                            # lista recarregada
    _r(p.confirmar(None))
    assert "Gere a prévia" in p.status.value and cen.marcas() == marcas


def test_registro_alem_dos_50_primeiros_e_acessivel_e_neutralizavel(cen):
    primeira = _tid(_transferir(cen, "Banco", "Reserva", 100, data=D10))                       # a mais antiga
    for _ in range(54):
        _transferir(cen, "Banco", "Reserva", 100, data=D20)
    app = _app_tf(cen)
    p = app.transferencias
    assert p.pag.total == 55 and p.pag.paginas == 2 and len(p.lista.controls) == 50
    _r(p.pag._proxima(None))
    assert p.pag.pagina == 2 and len(p.lista.controls) == 5
    linha = next(c for c in p.lista.controls if "10/11/2026" in _texto(c))
    _r(_botao(linha, "Anular").on_click(None))
    assert p.transferencia.transferencia_id == primeira
    p.motivo.value = "Engano"
    _r(p.gerar_previa(None))
    _confirmar(p)
    assert _vinculo(cen.repo, primeira).natureza == vf.ANULACAO
    assert p.pag.total == 55                                                                    # nada some da lista
    assert next(i for i in p.itens if i.transferencia_id == primeira).situacao.startswith("Anulada")


def test_lista_de_transferencias_recusa_vinculos_divergentes_da_consulta(cen, monkeypatch):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D10))
    app = _app_tf(cen)
    p = app.transferencias
    p.abrir(tid, ANULAR, "x")
    p.motivo.value = "Engano"
    _r(p.gerar_previa(None))
    _confirmar(p)
    monkeypatch.setattr(ServicoVinculosFinanceiros, "por_registro", lambda self: {})      # anulada sem vínculo: incoerente
    assert not p.carregar() and p.itens == ()
    assert "Os dados mudaram durante a consulta" in _texto(p.lista)


def test_transferencia_retificada_para_data_anterior_e_igual(cen):
    tid = _tid(_transferir(cen, "Caixa", "Banco", 2_000, data=D15))
    app = _app_tf(cen)
    p = app.transferencias
    p.abrir(tid, RETIFICAR, "x")
    p.motivo.value = "Sem mudanca"
    _r(p.gerar_previa(None))                                                                    # nada mudou: recusa clara
    assert not p.fluxo.tem_previa and p.status.value and "Traceback" not in p.status.value
    p.data.value = "10/11/2026"
    _r(p.gerar_previa(None))
    assert p.fluxo.tem_previa
    _confirmar(p)
    assert _led(cen).transferencias[-1].data == D10 and _vinculo(cen.repo, tid).natureza == vf.RETIFICACAO
