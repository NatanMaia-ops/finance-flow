"""FIN-04: transferências entre contas na área Movimentações (sub-aba). Nenhum teste abre janela.

Banco sintético da demonstração do C2 (relógio fixo em 13/10/2026; Caixa Interno e Conta Cooperativa). O que a tela faz é
conferido também pelo livro financeiro e pelas consultas, nunca só pelo texto exibido.
"""
import asyncio

import flet as ft

from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.transferencias import FluxoTransferencia, linhas_de_transferencias
from casa_v2.navegacao import AplicacaoCasaDoLeite, ITENS_PRINCIPAIS, MODULO_MOVIMENTACOES
from casa_v2.tela_financeiro import SECAO_TRANSFERENCIA
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_movimentacoes_interface import HOJE
from tests.test_tela_financeiro import Pagina

CAIXA, BANCO = g.uid("conta0"), g.uid("conta1")


def _app(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    pagina = Pagina(width=1280)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _r(c):
    return asyncio.run(c)


def _saldos(repo):
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    por_nome = {c.nome: c.saldo_real_centavos for c in pos.contas}
    return por_nome["Caixa Interno"], por_nome["Conta Cooperativa"], sum(por_nome.values())


def _nomes(raiz):
    return [b.content for b in _percorrer(raiz) if isinstance(b, (ft.Button, ft.OutlinedButton))]


def _linhas(app):
    return [c for c in app.transferencias.lista.controls if _nomes(c)]


def _registrar(app, origem=CAIXA, destino=BANCO, valor="100,00", data="13/10/2026", obs="sintetico"):
    p = app.transferencias
    _r(p.nova(None))
    p.origem.value, p.destino.value, p.valor.value, p.data.value, p.obs.value = origem, destino, valor, data, obs
    _r(p.gerar_previa(None))
    return p


def _abrir(app, modo):
    item = app.transferencias.itens[0]
    app.transferencias.abrir(item.transferencia_id, modo, "x")
    return app.transferencias


# ================================================================== navegação
def test_transferencias_e_sub_aba_de_movimentacoes_sem_nova_secao_principal(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        assert len(ITENS_PRINCIPAIS) == 5                                   # as cinco áreas aprovadas, nenhuma nova
        fin = app.financeiro
        assert SECAO_TRANSFERENCIA in fin.sub_botoes and not fin.secoes[SECAO_TRANSFERENCIA].visible
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(fin.navegar_movimentacoes(SECAO_TRANSFERENCIA)(None))
        assert fin.secoes[SECAO_TRANSFERENCIA].visible and fin.titulo_secao.value == "Movimentações"
        assert not app.transferencias.aberto                                # painel de ação recolhido até ser pedido
        assert "Nenhuma transferência registrada." in _textos_visiveis(app.transferencias.lista)
    finally:
        repo.fechar()


# ================================================================== registro
def test_registro_pela_tela_com_previa_move_saldos_e_mantem_o_consolidado(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        caixa, banco, total = _saldos(repo)
        p = _registrar(app)
        assert p.fluxo.tem_previa and not p.btn_confirmar.disabled and not p.confirma.visible
        textos = " ".join(_textos_visiveis(p.bloco_previa))
        assert "R$ 100,00" in textos and "Saldo hoje, Caixa Interno" in textos and "Saldo hoje, Conta Cooperativa" in textos
        assert "Não executa transferência bancária real" in textos          # a tela diz que não é transferência bancária
        marcas = _marcas(repo)
        _r(p.mudou(None))                                                   # editar um campo invalida a prévia
        assert not p.fluxo.tem_previa and p.btn_confirmar.disabled and _marcas(repo) == marcas
        _r(p.gerar_previa(None))
        _r(p.confirmar(None))
        assert "registrada" in p.status.value.lower() and not p.formulario.visible
        assert _saldos(repo) == (caixa - 10_000, banco + 10_000, total)     # consolidado intacto
        led = repo.carregar().ledger
        assert len(led.transferencias) == 1 and led.transferencias[0].conta_origem_id == CAIXA
        assert len(_linhas(app)) == 1
        assert set(_nomes(_linhas(app)[0])) == {"Detalhes", "Estornar", "Corrigir", "Anular", "Retificar"}  # FIN-05C: + Anular e Retificar
        assert "Efetiva" in " ".join(_textos_visiveis(_linhas(app)[0]))
    finally:
        repo.fechar()


def test_recusas_do_registro_mostram_mensagem_e_nao_gravam(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        marcas = _marcas(repo)
        casos = (({"origem": CAIXA, "destino": CAIXA}, "diferentes"),
                 ({"data": "14/10/2026"}, "futura"),
                 ({"valor": "0,00"}, ""),
                 ({"valor": "abc"}, ""),
                 ({"data": "31/02/2026"}, "inexistente"))
        for extra, trecho in casos:
            p = _registrar(app, **extra)
            assert not p.fluxo.tem_previa and p.btn_confirmar.disabled, extra
            assert p.status.value and trecho.lower() in p.status.value.lower(), (extra, p.status.value)
        p = app.transferencias
        p.origem.value = None
        _r(p.gerar_previa(None))
        assert "Escolha a conta de origem" in p.status.value
        assert _marcas(repo) == marcas and not repo.carregar().ledger.transferencias
    finally:
        repo.fechar()


def test_saldo_negativo_exige_confirmacao_marcada_e_so_entao_grava(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        caixa, banco, total = _saldos(repo)
        p = _registrar(app, valor="3.000,00")                               # o Caixa tem 2.500,00
        assert p.fluxo.tem_previa and p.confirma.visible and p.btn_confirmar.disabled
        assert "Caixa Interno" in p.aviso.value and "saldo negativo" in p.aviso.value
        _r(p.confirmar(None))                                               # sem marcar: recusa e não grava
        assert not repo.carregar().ledger.transferencias
        p.confirma.value = True
        _r(p.mudou_confirmacao(None))
        assert not p.btn_confirmar.disabled
        _r(p.confirmar(None))
        assert len(repo.carregar().ledger.transferencias) == 1
        assert _saldos(repo) == (caixa - 300_000, banco + 300_000, total)
    finally:
        repo.fechar()


# ================================================================== estorno
def test_estorno_pela_tela_preserva_o_original_e_nao_oferece_novo_estorno(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        caixa, banco, total = _saldos(repo)
        _r(_registrar(app).confirmar(None))
        p = _abrir(app, "estornar")
        assert p.titulo.value.startswith("Estornar transferência") and p.formulario.visible
        assert p.data_evento.visible and p.motivo.visible and not p.grupo_contas.visible   # a data do estorno é editável
        assert "Não executa" in p.ajuda.value
        p.motivo.value = "Lançada por engano"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa
        _r(p.confirmar(None))
        assert "estornada" in p.status.value.lower()
        led = repo.carregar().ledger
        assert len(led.transferencias) == 1 and len(led.estornos_transferencia) == 1       # original preservada
        assert led.estornos_transferencia[0].motivo == "Lançada por engano"
        assert _saldos(repo) == (caixa, banco, total)
        linha = _linhas(app)[0]
        assert set(_nomes(linha)) == {"Detalhes"}                                           # estornada: só consulta
        assert any(t.startswith("Estornada em") for t in _textos_visiveis(linha))
    finally:
        repo.fechar()


def test_estorno_com_data_invalida_ou_motivo_vazio_nao_grava(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(_registrar(app).confirmar(None))
        p = _abrir(app, "estornar")
        marcas = _marcas(repo)
        for data, motivo in (("14/10/2026", "x"), ("12/10/2026", "x"), ("13/10/2026", "  ")):
            p.data_evento.value, p.motivo.value = data, motivo
            _r(p.gerar_previa(None))
            assert not p.fluxo.tem_previa and p.status.value, (data, motivo)
        assert _marcas(repo) == marcas and not repo.carregar().ledger.estornos_transferencia
    finally:
        repo.fechar()


# ================================================================== correção
def test_correcao_pela_tela_estorna_e_registra_a_nova_na_mesma_operacao(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        caixa, banco, total = _saldos(repo)
        _r(_registrar(app, valor="100,00").confirmar(None))
        p = _abrir(app, "corrigir")
        assert p.origem.value == CAIXA and p.destino.value == BANCO and p.valor.value == "100,00"   # parte do original
        assert p.data_evento.visible and p.grupo_contas.visible and not p.data.visible
        p.valor.value = "250,00"
        p.motivo.value = "Valor digitado errado"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa
        textos = " ".join(_textos_visiveis(p.bloco_previa))
        assert "R$ 100,00" in textos and "R$ 250,00" in textos
        _r(p.confirmar(None))
        assert "corrigida" in p.status.value.lower()
        led = repo.carregar().ledger
        assert len(led.transferencias) == 2 and len(led.estornos_transferencia) == 1
        assert led.transferencias[1].corrige_id == led.transferencias[0].id
        assert _saldos(repo) == (caixa - 25_000, banco + 25_000, total)
        textos_lista = [t for c in app.transferencias.lista.controls for t in _textos_visiveis(c)]
        assert any(t.startswith("Estornada por correção") for t in textos_lista)
        assert any(t.startswith("Corrige a transferência") for t in textos_lista)
        assert sum(1 for c in _linhas(app) if "Estornar" in _nomes(c)) == 1                   # só a nova segue efetiva
    finally:
        repo.fechar()


def test_correcao_sem_alteracao_e_recusada(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(_registrar(app).confirmar(None))
        p = _abrir(app, "corrigir")
        p.motivo.value = "nada mudou"
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and "nada foi alterado" in p.status.value.lower()
        assert not repo.carregar().ledger.estornos_transferencia
    finally:
        repo.fechar()


# ================================================================== detalhes e leitura
def test_detalhes_mostram_o_registro_sem_formulario_e_sem_gravar(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(_registrar(app, obs="Reforço de caixa").confirmar(None))
        marcas = _marcas(repo)
        p = _abrir(app, "detalhes")
        assert p.detalhes.visible and not p.formulario.visible
        textos = " ".join(_textos_visiveis(p.detalhes))
        assert "R$ 100,00" in textos and "Caixa Interno para Conta Cooperativa" in textos and "Reforço de caixa" in textos
        assert _marcas(repo) == marcas
        _r(p.fechar())
        assert not p.aberto
    finally:
        repo.fechar()


def test_lista_mais_recente_primeiro_e_pagina_de_50_linhas(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        for dia in ("10/10/2026", "12/10/2026", "11/10/2026"):
            _r(_registrar(app, data=dia, valor="1,00").confirmar(None))
        assert [i.data for i in app.transferencias.itens] == ["12/10/2026", "11/10/2026", "10/10/2026"]
        from casa_v2 import tela_transferencias as t
        assert t.LIMITE_LINHAS == 50 and app.transferencias.pag.tamanho == 50
        from dataclasses import replace
        base = app.transferencias.itens[0]
        app.transferencias.itens = tuple(replace(base, transferencia_id=f"id{n}", observacao=f"obs{n:03d}") for n in range(120))
        app.transferencias._renderizar()
        assert len(app.transferencias.lista.controls) == 50 and "120 transferência(s)" in app.transferencias.resumo.value
        assert app.transferencias.pag.paginas == 3 and app.transferencias.pag.barras[0].visible
    finally:
        repo.fechar()


def test_transferencias_antigas_ficam_acessiveis_pelas_paginas(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        for n, dia in enumerate(("01/10/2026", "02/10/2026", "03/10/2026", "04/10/2026", "05/10/2026")):
            _r(_registrar(app, data=dia, valor="1,00", obs=f"mov{n}").confirmar(None))
        p = app.transferencias
        p.pag.tamanho = 2
        p._renderizar()
        assert p.pag.paginas == 3 and [i.data for i in p.pag.fatia(p.itens)] == ["05/10/2026", "04/10/2026"]
        _r(p.pag._proxima(None))
        _r(p.pag._proxima(None))                                              # última página: só a mais antiga
        linhas = _linhas(app)
        assert len(linhas) == 1 and any("mov0" in t for t in _textos_visiveis(linhas[0]))
        assert {"Detalhes", "Estornar", "Corrigir", "Anular", "Retificar"} == set(_nomes(linhas[0]))      # e ela continua operável
        _r(p.pag._anterior(None))
        assert p.pag.pagina == 2 and len(_linhas(app)) == 2
        p.carregar()                                                          # reler preserva a página
        assert p.pag.pagina == 2
    finally:
        repo.fechar()


def test_nova_transferencia_volta_para_a_primeira_pagina(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        for dia in ("01/10/2026", "02/10/2026", "03/10/2026"):
            _r(_registrar(app, data=dia, valor="1,00").confirmar(None))
        p = app.transferencias
        p.pag.tamanho = 2
        p._renderizar()
        _r(p.pag._proxima(None))
        assert p.pag.pagina == 2
        _r(_registrar(app, data="13/10/2026", valor="2,00").confirmar(None))
        assert p.pag.pagina == 1 and "R$ 2,00" in " ".join(_textos_visiveis(_linhas(app)[0]))
    finally:
        repo.fechar()


# ================================================================== adaptador sem Flet
def test_fluxo_exige_previa_e_descarta_prova_apos_mudar_de_pedido(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        fluxo = FluxoTransferencia(repo, hoje=lambda: HOJE)
        assert not fluxo.confirmar().ok and "Gere a prévia" in fluxo.confirmar().mensagem
        d = fluxo.solicitar_previa("registrar", data="13/10/2026", valor="10,00", observacao="",
                                   conta_origem_id=CAIXA, conta_destino_id=BANCO)
        assert d.ok and fluxo.tem_previa
        fluxo.invalidar()
        assert not fluxo.tem_previa and not fluxo.confirmar().ok
        assert not fluxo.solicitar_previa("inexistente").ok
        assert not repo.carregar().ledger.transferencias
        assert linhas_de_transferencias(repo, hoje=lambda: HOJE) == ()
    finally:
        repo.fechar()


def test_gravar_pela_tela_atualiza_posicao_e_nao_cria_receita_nem_despesa(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        led0 = repo.carregar().ledger
        antes = (len(led0.entradas), len(led0.pagamentos), len(led0.obrigacoes))
        _r(_registrar(app).confirmar(None))
        led = repo.carregar().ledger
        assert (len(led.entradas), len(led.pagamentos), len(led.obrigacoes)) == antes
    finally:
        repo.fechar()


def test_painel_isolado_relê_a_propria_lista_depois_de_gravar(tmp_path):
    from casa_v2.tela_transferencias import PainelTransferencias
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        p = PainelTransferencias(Pagina(width=1280), repo, hoje=lambda: HOJE, ao_gravar=lambda: None)   # ao_gravar nao ajuda
        p.construir()
        _r(p.nova(None))
        p.origem.value, p.destino.value, p.valor.value, p.data.value = CAIXA, BANCO, "10,00", "13/10/2026"
        _r(p.gerar_previa(None))
        _r(p.confirmar(None))
        assert len([c for c in p.lista.controls if _nomes(c)]) == 1
    finally:
        repo.fechar()


def test_saldo_negativo_intermediario_aparece_na_previa_com_conta_data_e_valor(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(_registrar(app, origem=BANCO, destino=CAIXA, valor="500,00", data="12/10/2026").confirmar(None))
        # Caixa Interno: 09/10 R$ 550,00 | 10/10 -R$ 70,00 (pagamento) | 12/10 R$ 430,00 | hoje R$ 430,00: negativo só no meio
        p = _registrar(app, origem=CAIXA, destino=BANCO, valor="1.200,00", data="09/10/2026")
        assert p.fluxo.tem_previa and p.confirma.visible and p.btn_confirmar.disabled
        assert "Caixa Interno" in p.aviso.value and "10/10/2026" in p.aviso.value and "-R$ 70,00" in p.aviso.value
        textos = " ".join(_textos_visiveis(p.bloco_previa))
        assert "Pior saldo negativo, Caixa Interno" in textos and "10/10/2026" in textos
        _r(p.confirmar(None))                                                 # sem marcar a confirmação: nada grava
        assert len(repo.carregar().ledger.transferencias) == 1
        p.confirma.value = True
        _r(p.mudou_confirmacao(None))
        _r(p.confirmar(None))
        assert len(repo.carregar().ledger.transferencias) == 2 and "registrada" in p.status.value.lower()
    finally:
        repo.fechar()
