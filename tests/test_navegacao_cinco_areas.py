"""M4.2-D1: navegação em cinco áreas (Sistema no rodapé do menu), faixa compacta, tokens e contraste do Rural Premium v1."""
import asyncio
import re
from datetime import date
from pathlib import Path

import flet as ft
import pytest

import casa_v2
from casa_v2 import componentes
from casa_v2.interface import tema, tokens
from casa_v2.navegacao import (
    ITENS_PRINCIPAIS,
    LARGURA_COMPACTA,
    LARGURA_ITEM_MENU,
    LARGURA_MENU,
    MODULO_CADASTROS,
    MODULO_INICIO,
    MODULO_MOVIMENTACOES,
    MODULO_PENDENCIAS,
    MODULO_SISTEMA,
    AplicacaoCasaDoLeite,
    EstruturaNavegacao,
    ItemNavegacao,
)
from tests.apoio import demo_consultas_financeiras as demo
from tests.test_contraste_tema import contraste
from tests.test_tela_financeiro import Pagina, _EventoResize

HOJE = date(2026, 10, 13)
CHAVES = [MODULO_INICIO, MODULO_MOVIMENTACOES, MODULO_PENDENCIAS, MODULO_CADASTROS, MODULO_SISTEMA]


def _app(tmp_path, largura=1280, com_backup=True):
    repo = demo.preparar_repositorio_demo(tmp_path)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE, pasta_backups=(tmp_path / "bk") if com_backup else None)
    app.montar()
    return repo, pagina, app


def test_cinco_destinos_na_ordem_com_sistema_no_rodape():
    assert [i.chave for i in ITENS_PRINCIPAIS] == CHAVES
    assert [i.titulo for i in ITENS_PRINCIPAIS] == ["Início", "Movimentações", "Pendências", "Cadastros", "Sistema"]
    assert [i.rodape for i in ITENS_PRINCIPAIS] == [False, False, False, False, True]
    assert len({str(i.icone) for i in ITENS_PRINCIPAIS}) == 5


def test_menu_lateral_agrupa_a_operacao_e_separa_sistema_embaixo(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        coluna = app.estrutura.sidebar.content
        filhos = coluna.controls
        botoes = [f for f in filhos if isinstance(f, ft.TextButton)]
        assert botoes == [app.estrutura.botoes_laterais[c] for c in CHAVES]                       # quatro operacionais e depois Sistema
        i_sistema = filhos.index(app.estrutura.botoes_laterais[MODULO_SISTEMA])
        i_cadastros = filhos.index(app.estrutura.botoes_laterais[MODULO_CADASTROS])
        assert i_sistema > i_cadastros and filhos[i_sistema - 1].value == "ADMINISTRAÇÃO"
        assert isinstance(filhos[i_sistema - 2], ft.Divider)
        assert isinstance(filhos[i_sistema - 3], ft.Container) and filhos[i_sistema - 3].expand
        assert coluna.expand and app.estrutura.sidebar.width == LARGURA_MENU
        assert LARGURA_ITEM_MENU == LARGURA_MENU - 2 * tokens.RESPIRO_MENU
        assert all(b.width == LARGURA_ITEM_MENU for b in botoes)
    finally:
        repo.fechar()


def test_menu_sem_item_de_rodape_nao_ganha_espacador_nem_divisor_extra():
    est = EstruturaNavegacao(Pagina(), itens=(ItemNavegacao(MODULO_INICIO, "Início", ft.Icons.HOME),), ativo_inicial=MODULO_INICIO)
    filhos = est.sidebar.content.controls
    assert not [f for f in filhos if isinstance(f, ft.Container)] and len([f for f in filhos if isinstance(f, ft.Divider)]) == 1


def test_cada_area_e_selecionada_com_dourado_texto_escuro_e_nome_acessivel_atual(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            est = app.estrutura
            for chave in CHAVES:
                await app.selecionar_modulo(chave)
                assert app.modulo_atual == chave
                for outra in CHAVES:
                    bloco = est.botoes_laterais[outra]
                    icone, rotulo = bloco.content.controls
                    titulo = next(i.titulo for i in ITENS_PRINCIPAIS if i.chave == outra)
                    if outra == chave:
                        assert rotulo.value == f"{titulo} (atual)" and bloco.style.bgcolor == tema.DOURADO
                        assert rotulo.color == tema.TEXTO and icone.color == tema.TEXTO
                        assert est.botoes_compactos[outra].content.controls[1].value == f"{titulo} (atual)"
                        assert est.botoes_compactos[outra].bgcolor == tema.DOURADO
                    else:
                        assert rotulo.value == titulo and bloco.style.bgcolor == tema.MARROM and rotulo.color == tema.BRANCO
                        assert est.botoes_compactos[outra].content.controls[1].value == titulo
            assert contraste(tema.TEXTO, tema.DOURADO) >= 7 and contraste(tema.BRANCO, tema.MARROM) >= 7
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_destinos_sao_botoes_nativos_acessiveis_por_mouse_e_teclado(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            est = app.estrutura
            for chave in CHAVES:
                lateral = est.botoes_laterais[chave]
                assert isinstance(lateral, ft.TextButton) and callable(lateral.on_click) and not lateral.disabled   # Tab, Enter, Invoke
                assert isinstance(est.botoes_compactos[chave], ft.Button) and callable(est.botoes_compactos[chave].on_click)
            for chave in reversed(CHAVES):                                                 # o clique de cada botão muda a área
                await est.botoes_laterais[chave].on_click(None)
                assert app.modulo_atual == chave
            await est.botoes_compactos[MODULO_SISTEMA].on_click(None)
            assert app.modulo_atual == MODULO_SISTEMA and app.container_sistema.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_faixa_compacta_tem_os_cinco_destinos_com_icone_e_rotulo_completo_e_quebra_linha(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, largura=640)
        try:
            est = app.estrutura
            await pagina.on_resize(_EventoResize(640))
            assert est.barra_compacta.visible and not est.sidebar.visible
            linha = est.barra_compacta.content.controls[1]
            assert not linha.wrap and [b.content.controls[1].value.replace(" (atual)", "") for b in linha.controls] == [i.titulo for i in ITENS_PRINCIPAIS]
            assert all(isinstance(b.content.controls[0], ft.Icon) for b in linha.controls)              # ícone e texto: nunca só ícone
            assert est.barra_compacta.width is None and not linha.scroll
        finally:
            repo.fechar()

    asyncio.run(fluxo())


@pytest.mark.parametrize("largura, compacto", [(LARGURA_COMPACTA - 1, True), (LARGURA_COMPACTA, False), (1280, False), (640, True)])
def test_transicao_ao_redor_do_ponto_de_quebra_e_sistema_continua_acessivel(tmp_path, largura, compacto):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, largura=1280)
        try:
            est = app.estrutura
            await pagina.on_resize(_EventoResize(largura))
            assert est.barra_compacta.visible is compacto and est.sidebar.visible is (not compacto)
            esperado = tokens.PADDING_CONTEUDO_COMPACTO if compacto else tokens.PADDING_CONTEUDO
            assert est.area_conteudo.padding == esperado
            botao = est.botoes_compactos[MODULO_SISTEMA] if compacto else est.botoes_laterais[MODULO_SISTEMA]
            await botao.on_click(None)
            assert app.modulo_atual == MODULO_SISTEMA and app.container_sistema.visible
            await pagina.on_resize(_EventoResize(1280 if compacto else 640))        # atravessa o ponto de quebra com Sistema aberto
            assert app.modulo_atual == MODULO_SISTEMA and app.container_sistema.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_atalhos_existentes_continuam_levando_as_mesmas_areas(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.ir_para("pendencias")
            assert app.modulo_atual == MODULO_PENDENCIAS
            await app.ir_para("entrada")
            assert app.modulo_atual == MODULO_MOVIMENTACOES and app.financeiro.indice_secao == 3
            await app.ir_para("fornecedores")
            assert app.modulo_atual == MODULO_CADASTROS
            await app.ir_para("inicio")
            assert app.modulo_atual == MODULO_INICIO
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ tokens, tema e componentes
def test_cores_novas_atendem_ao_contraste_de_texto_e_a_borda_de_controle_a_3_para_1():
    for texto, fundo in (("ATENCAO", "BRANCO"), ("ATENCAO", "SUPERFICIE"), ("ATENCAO", "FUNDO"), ("ATENCAO", "SUPERFICIE_ATENCAO"),
                         ("SUCESSO", "SUPERFICIE_SUCESSO"), ("ALERTA", "SUPERFICIE_ALERTA"), ("TEXTO", "SUPERFICIE_SUCESSO"),
                         ("TEXTO", "SUPERFICIE_ALERTA"), ("TEXTO", "SUPERFICIE_ATENCAO"), ("SECUNDARIO", "SUPERFICIE_SUCESSO"),
                         ("SECUNDARIO", "SUPERFICIE_ALERTA"), ("SECUNDARIO", "SUPERFICIE_ATENCAO")):
        assert contraste(getattr(tema, texto), getattr(tema, fundo)) >= 4.5, (texto, fundo)
    for fundo in ("BRANCO", "SUPERFICIE", "FUNDO"):
        assert contraste(tema.BORDA_CONTROLE, getattr(tema, fundo)) >= 3.0, fundo
    assert contraste(tema.BORDA, tema.BRANCO) < 3.0                      # BORDA continua decorativa, de propósito


def test_tokens_adotados_e_sem_hex_nas_telas():
    espacos = (tokens.ESPACO_XS, tokens.ESPACO_S, tokens.ESPACO_M, tokens.ESPACO_L, tokens.ESPACO_XL, tokens.ESPACO_XXL)
    assert espacos == (4, 8, 12, 16, 24, 32)
    assert (tokens.RAIO_CONTROLE, tokens.RAIO_CARTAO, tokens.ICONE_NAVEGACAO, tokens.CONTEUDO_MAXIMO) == (8, 12, 20, 1200)
    assert (tokens.TAM_SALDO_CONSOLIDADO, tokens.TAM_TITULO_PAGINA, tokens.TAM_TITULO_SECAO, tokens.TAM_TITULO_COMPONENTE,
            tokens.TAM_TEXTO, tokens.TAM_AUXILIAR) == (36, 28, 20, 16, 14, 12)
    raiz = Path(casa_v2.__file__).parent
    for arq in list(raiz.glob("*.py")) + list((raiz / "interface").glob("*.py")):
        if arq.name == "tema.py":
            continue
        assert not re.search(r"#[0-9A-Fa-f]{6}\b", arq.read_text(encoding="utf-8")), arq.name       # cores só em interface/tema.py


def test_tema_da_pagina_e_componentes_compartilhados():
    t = componentes.tema_da_pagina()
    assert t.font_family == tokens.FONTE_FAMILIA and t.color_scheme_seed == tema.MARROM
    p = componentes.painel("Título", [ft.Text("x")], "sub")
    assert p.bgcolor == tema.BRANCO and p.border_radius == tokens.RAIO_CARTAO and p.padding == tokens.PADDING_PAINEL
    assert p.content.controls[0].size == tokens.TAM_TITULO_SECAO
    b = componentes.aba("A", None, True)
    assert b.bgcolor == tema.DOURADO and b.color == tema.TEXTO
    componentes.marcar_aba(b, False)
    assert b.bgcolor == tema.SUPERFICIE
    assert componentes.titulo_pagina("T").size == tokens.TAM_TITULO_PAGINA
