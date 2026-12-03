"""M5.1-G: botão "Encerrar aplicação" no rodapé do menu lateral, presente nas cinco áreas, com confirmação e encerramento seguro.

Banco sintético em diretório temporário; nada de dados reais nem de %LOCALAPPDATA%.
"""
import asyncio
from datetime import date
from types import SimpleNamespace

import flet as ft

from casa_v2.inicializacao import caminhos_em
from casa_v2.interface import tema, tokens
from casa_v2.main import Inicializador
from casa_v2.navegacao import (
    ITENS_PRINCIPAIS,
    LARGURA_ITEM_MENU,
    AplicacaoCasaDoLeite,
    EstruturaNavegacao,
)
from tests.apoio import demo_consultas_financeiras as demo
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 11, 30)


class PaginaComDialogo(Pagina):
    def __init__(self, width=1280):
        super().__init__(width)
        self.dialogos = []
        self.fechada = []
        self.falha_ao_fechar = None

        async def fechar():
            if self.falha_ao_fechar:
                raise self.falha_ao_fechar
            self.fechada.append(True)

        self.window = SimpleNamespace(close=fechar)

    def show_dialog(self, dialogo):
        self.dialogos.append(dialogo)

    def pop_dialog(self):
        return self.dialogos.pop() if self.dialogos else None


def _app_demo(tmp_path, chamadas, largura=1280):
    repo = demo.preparar_repositorio_demo(tmp_path)

    async def encerrar():
        chamadas.append(1)

    pagina = PaginaComDialogo(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE, ao_encerrar=encerrar)
    app.montar()
    return repo, pagina, app


def test_botao_fica_abaixo_de_sistema_com_texto_icone_e_acabamento_do_menu(tmp_path):
    repo, pagina, app = _app_demo(tmp_path, [])
    try:
        est = app.estrutura
        filhos = est.sidebar.content.controls
        botao = est.botao_encerrar
        assert filhos.index(botao) == filhos.index(est.botoes_laterais["sistema"]) + 1       # imediatamente abaixo de Sistema
        icone, rotulo = botao.content.controls
        assert rotulo.value == "Encerrar aplicação" and icone.icon == ft.Icons.LOGOUT
        assert botao.width == LARGURA_ITEM_MENU and botao.height == tokens.ALTURA_BOTAO_REFERENCIA
        assert botao.style.shape.radius == tokens.RAIO_CONTROLE
        assert botao.style.side[ft.ControlState.DEFAULT].color == tema.DOURADO
        assert botao.style.bgcolor[ft.ControlState.DEFAULT] == tema.MARROM
        assert ft.ControlState.HOVERED in botao.style.bgcolor and ft.ControlState.PRESSED in botao.style.bgcolor
        # nada de vermelho de alerta nem de elemento fora da barra lateral
        assert tema.ALERTA not in str(botao.style.bgcolor) + str(botao.style.side) and icone.color == tema.DOURADO
        assert est.botao_encerrar_compacto is not None and est.botao_encerrar_compacto in est.barra_compacta.content.controls[0].controls
    finally:
        repo.fechar()


def test_botao_permanece_nas_cinco_areas(tmp_path):
    async def fluxo():
        repo, pagina, app = _app_demo(tmp_path, [])
        try:
            botao = app.estrutura.botao_encerrar
            for item in ITENS_PRINCIPAIS:
                await app.selecionar_modulo(item.chave)
                assert app.estrutura.botao_encerrar is botao and botao in app.estrutura.sidebar.content.controls
                assert botao.visible is not False and not botao.disabled
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_confirmacao_cancelar_nao_encerra_e_confirmar_encerra_uma_vez(tmp_path):
    async def fluxo():
        chamadas = []
        repo, pagina, app = _app_demo(tmp_path, chamadas)
        try:
            est = app.estrutura
            await est.botao_encerrar.on_click(None)
            assert len(pagina.dialogos) == 1
            dlg = pagina.dialogos[0]
            assert dlg.modal and "Encerrar" in dlg.title.value
            await est.botao_encerrar.on_click(None)                  # segundo clique com o diálogo aberto: inerte
            assert len(pagina.dialogos) == 1
            await dlg.actions[0].on_click(None)                      # cancelar
            assert not pagina.dialogos and chamadas == [] and not est.botao_encerrar.disabled
            await est.botao_encerrar.on_click(None)
            dlg = pagina.dialogos[0]
            await asyncio.gather(dlg.actions[1].on_click(None), dlg.actions[1].on_click(None))   # cliques repetidos
            assert chamadas == [1]                                   # uma única chamada ao encerramento
            assert est.botao_encerrar.disabled and est.botao_encerrar_compacto.disabled and app.estrutura.area_conteudo.disabled
            assert all(b.disabled for b in est.botoes_laterais.values())
            await est.botao_encerrar.on_click(None)                  # depois de confirmado: nem novo diálogo
            assert not pagina.dialogos and chamadas == [1]
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_falha_ao_encerrar_reabilita_o_menu_e_mostra_o_motivo(tmp_path):
    async def fluxo():
        repo = demo.preparar_repositorio_demo(tmp_path)

        async def encerrar():
            raise RuntimeError("falha simulada")

        pagina = PaginaComDialogo()
        app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE, ao_encerrar=encerrar)
        app.montar()
        try:
            est = app.estrutura
            await est.botao_encerrar.on_click(None)
            await pagina.dialogos[0].actions[1].on_click(None)
            assert est.aviso_encerramento.visible and "RuntimeError" in est.aviso_encerramento.value
            assert not est.botao_encerrar.disabled and not est.area_conteudo.disabled
            assert est.botao_encerrar.content.controls[1].value == "Encerrar aplicação"
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_sem_rotina_de_encerramento_tela_isolada_nao_ganha_botao():
    est = EstruturaNavegacao(Pagina())
    assert est.botao_encerrar is None and est.botao_encerrar_compacto is None


# ------------------------------------------------------------------ integração com o Inicializador (banco novo e existente)
def _tem_botao(pagina):
    achados = []

    def varrer(c):
        if isinstance(c, ft.OutlinedButton) and getattr(c.content, "controls", None):
            achados.append(c.content.controls[1].value)
        for f in (getattr(c, "controls", None) or []):
            varrer(f)
        if getattr(c, "content", None) is not None and not isinstance(c.content, str):
            varrer(c.content)
    for ctl in pagina.controls:
        varrer(ctl)
    return achados.count("Encerrar aplicação")


def test_banco_novo_criado_pela_tela_monta_o_botao_no_menu(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "novo")
        pagina = PaginaComDialogo()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        await ini.criar(None)
        assert ini.app is not None and _tem_botao(pagina) >= 1
        await ini.app.estrutura.botao_encerrar.on_click(None)
        await pagina.dialogos[0].actions[1].on_click(None)
        assert pagina.fechada == [True] and ini.repo is None         # janela fechada e banco fechado
    asyncio.run(fluxo())


def test_banco_existente_aberto_monta_o_botao_no_menu(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "ex")
        p1 = PaginaComDialogo()
        ini1 = Inicializador(p1, c, hoje=lambda: HOJE)
        ini1.iniciar()
        await ini1.criar(None)
        ini1.fechar_banco()
        p2 = PaginaComDialogo()
        ini2 = Inicializador(p2, c, hoje=lambda: HOJE)
        ini2.iniciar()
        assert ini2.app is not None and ini2.repo is not None and _tem_botao(p2) >= 1
        await ini2.encerrar_aplicacao()
        assert p2.fechada == [True] and ini2.repo is None
    asyncio.run(fluxo())


def test_encerramento_espera_o_backup_ativo_terminar(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "bk")
        pagina = PaginaComDialogo()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        await ini.criar(None)
        painel = ini.app.painel_backup
        painel._em_andamento = True
        tarefa = asyncio.create_task(ini.encerrar_aplicacao())
        await asyncio.sleep(0.35)
        assert not tarefa.done() and pagina.fechada == [] and ini.repo is not None      # backup ativo: nada foi fechado
        painel._em_andamento = False
        await asyncio.wait_for(tarefa, 3)
        assert pagina.fechada == [True] and ini.repo is None
    asyncio.run(fluxo())


def test_falha_ao_fechar_a_janela_mantem_o_banco_aberto_e_permite_nova_tentativa(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "f")
        pagina = PaginaComDialogo()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        await ini.criar(None)
        pagina.falha_ao_fechar = RuntimeError("sem janela")
        try:
            await ini.encerrar_aplicacao()
        except RuntimeError:
            pass
        else:
            raise AssertionError("a falha deveria subir")
        assert ini.repo is not None                                   # banco preservado e utilizável
        pagina.falha_ao_fechar = None
        await ini.encerrar_aplicacao()
        assert pagina.fechada == [True] and ini.repo is None
    asyncio.run(fluxo())
