"""Estrutura compartilhada de layout e navegação lateral Flet (DEV-01C2; quatro áreas na M3.1, cinco na M4.2-D1).

Preserva a identidade visual aprovada no C1 (``tema.py``), oferece responsividade para janelas grandes, médias e
reduzidas (alternando entre barra lateral fixa e cabeçalho compacto quando a largura cai abaixo de ``LARGURA_COMPACTA``)
e organiza a aplicação nas cinco áreas aprovadas, reaproveitando as telas existentes:
1. Início: preparo de primeiro acesso e atalhos (``tela_inicio``, M3.4) e posição financeira (``TelaFinanceiro``, seção
   Posição Financeira).
2. Movimentações: histórico de pagamentos e de entradas (``TelaFinanceiro``, seção Histórico) e os formulários de
   registrar entrada e registrar obrigação (``tela_movimentacoes``, M3.2).
3. Pendências: obrigações de fornecedores (``TelaFinanceiro``, seção Pendências), com a ação Pagar (parcial ou total).
4. Cadastros (M3.3): funcionários (``TelaFuncionarios``, C1 integral), fornecedores, categorias, contas financeiras e
   meios de pagamento (``tela_cadastros``).
5. Sistema (M4.2-D1): backup e segurança (``tela_backup``), separado das áreas operacionais no menu lateral.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Awaitable, Callable

import flet as ft

from .interface import tema, tokens
from .componentes import PESO_NORMAL, PESO_SEMIBOLD, estilo_primario, estilo_secundario, painel, tema_da_pagina, titulo_pagina  # noqa: F401  (reexportados: as telas importam daqui)

MODULO_INICIO = "inicio"
MODULO_MOVIMENTACOES = "movimentacoes"
MODULO_PENDENCIAS = "pendencias_pagamentos"
MODULO_CADASTROS = "cadastros"
MODULO_SISTEMA = "sistema"
MODULO_FUNCIONARIOS = MODULO_CADASTROS  # os funcionários agora vivem em Cadastros; o nome antigo continua válido
LARGURA_COMPACTA = 800  # abaixo disso o menu lateral (250) deixaria os filtros estreitos demais
LARGURA_MENU = tokens.LARGURA_MENU  # cabe "Movimentações (atual)" em uma linha (240; a referência de projeto era 232)
LARGURA_ITEM_MENU = LARGURA_MENU - 2 * tokens.RESPIRO_MENU  # a barra lateral tem o respiro dos tokens de cada lado


@dataclass(frozen=True)
class ItemNavegacao:
    chave: str
    titulo: str
    icone: object
    rodape: bool = False   # True: fica na parte inferior do menu lateral, separado das áreas operacionais


ITENS_PRINCIPAIS: tuple[ItemNavegacao, ...] = (
    ItemNavegacao(MODULO_INICIO, "Início", ft.Icons.HOME),
    ItemNavegacao(MODULO_MOVIMENTACOES, "Movimentações", ft.Icons.SWAP_HORIZ),
    ItemNavegacao(MODULO_PENDENCIAS, "Pendências", ft.Icons.PENDING_ACTIONS),
    ItemNavegacao(MODULO_CADASTROS, "Cadastros", ft.Icons.FOLDER_SHARED),
    ItemNavegacao(MODULO_SISTEMA, "Sistema", ft.Icons.SETTINGS, rodape=True),
)

# Seção da TelaFinanceiro que cada área financeira mostra e o título da área; a descrição de cada seção, que inclui
# a clareza temporal do Histórico, continua sendo a da própria seção.
SECAO_DA_AREA: dict[str, tuple[int, str]] = {
    MODULO_INICIO: (1, "Início"),
    MODULO_MOVIMENTACOES: (2, "Movimentações"),
    MODULO_PENDENCIAS: (0, "Pendências"),
}
# Destinos dos atalhos: formulário de Movimentações, área inteira ou seção de Cadastros (índice em ``SECOES_CADASTROS``).
_DESTINO_FORMULARIO = {"entrada": 3, "obrigacao": 4}
_DESTINO_AREA = {"inicio": MODULO_INICIO, "pendencias": MODULO_PENDENCIAS}
_DESTINO_CADASTROS = {"cadastros": 0, "funcionarios": 0, "fornecedores": 1, "categorias": 2, "contas": 3, "meios": 4}
TITULOS_JANELA = {
    MODULO_INICIO: "Casa do Leite · Início",
    MODULO_MOVIMENTACOES: "Casa do Leite · Movimentações",
    MODULO_PENDENCIAS: "Casa do Leite · Pendências",
    MODULO_CADASTROS: "Casa do Leite · Cadastros",
    MODULO_SISTEMA: "Casa do Leite · Sistema",
}


def configurar_pagina(page, titulo: str) -> None:
    page.title = titulo
    page.theme_mode = ft.ThemeMode.LIGHT
    page.theme = tema_da_pagina()
    page.bgcolor = tema.FUNDO
    page.padding = 0


class EstruturaNavegacao:
    """Shell visual compartilhado (barra lateral em telas médias/grandes e barra superior compacta em janela reduzida)."""

    def __init__(
        self,
        page,
        *,
        itens: tuple[ItemNavegacao, ...] = ITENS_PRINCIPAIS,
        ativo_inicial: str = MODULO_PENDENCIAS,
        ao_selecionar: Callable[[str], object] | None = None,
        ouvintes_largura: tuple[Callable[[int | float | None], object], ...] = (),
        ao_encerrar: Callable[[], Awaitable[object]] | None = None,
    ):
        self.page = page
        self.itens = itens
        self.ativo = ativo_inicial
        self._ao_selecionar = ao_selecionar
        self._ouvintes_largura = tuple(ouvintes_largura)
        self.botoes_laterais: dict[str, ft.TextButton] = {}
        self.botoes_compactos: dict[str, ft.Button] = {}
        # Encerrar aplicação (M5.1-G): só existe quando a sessão fornece a rotina de encerramento seguro; telas isoladas não o têm.
        self._ao_encerrar = ao_encerrar
        self._encerrando = False
        self._dialogo_encerrar: ft.AlertDialog | None = None
        self.botao_encerrar: ft.OutlinedButton | None = None
        self.botao_encerrar_compacto: ft.OutlinedButton | None = None
        self.aviso_encerramento = ft.Text("", color=tema.DOURADO, size=tokens.TAM_AUXILIAR, visible=False)
        self.sidebar = self._montar_sidebar()
        self.barra_compacta = self._montar_barra_compacta()
        self.area_conteudo = ft.Container(expand=True, max_width=tokens.CONTEUDO_MAXIMO, padding=tokens.PADDING_CONTEUDO,
                                          bgcolor=tema.FUNDO)
        self.atualizar_destaque()

    def _acao_item(self, chave: str):
        async def clicar(e):
            if self._ao_selecionar is not None:
                await self._ao_selecionar(chave)
        return clicar

    @staticmethod
    def _estilo_item(selecionado: bool) -> ft.ButtonStyle:
        return ft.ButtonStyle(
            bgcolor=tema.DOURADO if selecionado else tema.MARROM,
            overlay_color=ft.Colors.with_opacity(0.14, tema.DOURADO),
            shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
            padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_M, vertical=tokens.ESPACO_M),
            alignment=ft.Alignment.CENTER_LEFT,
        )

    # ------------------------------------------------------------ encerrar aplicação
    @staticmethod
    def _estilo_encerrar() -> ft.ButtonStyle:
        """Contorno dourado sobre o marrom, mesma largura, altura e raio dos itens do menu; hover e pressionado em dourado translúcido."""
        return ft.ButtonStyle(
            bgcolor={ft.ControlState.PRESSED: ft.Colors.with_opacity(0.26, tema.DOURADO),
                     ft.ControlState.HOVERED: ft.Colors.with_opacity(0.14, tema.DOURADO),
                     ft.ControlState.DEFAULT: tema.MARROM},
            overlay_color=ft.Colors.TRANSPARENT,
            side={ft.ControlState.DISABLED: ft.BorderSide(1, ft.Colors.with_opacity(0.4, tema.DOURADO)),
                  ft.ControlState.DEFAULT: ft.BorderSide(1, tema.DOURADO)},
            shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
            padding=ft.Padding.symmetric(horizontal=tokens.ESPACO_M, vertical=tokens.ESPACO_M),
            alignment=ft.Alignment.CENTER_LEFT,
        )

    def _montar_botao_encerrar(self, *, compacto: bool) -> ft.OutlinedButton:
        icone = ft.Icon(ft.Icons.LOGOUT, size=tokens.ICONE_NAVEGACAO, color=tema.DOURADO)
        rotulo = ft.Text("Encerrar aplicação", color=tema.BRANCO, weight=PESO_NORMAL)
        return ft.OutlinedButton(
            content=ft.Row([icone, rotulo], spacing=10, tight=compacto),
            style=self._estilo_encerrar(),
            height=tokens.ALTURA_BOTAO_REFERENCIA,
            **({} if compacto else {"width": LARGURA_ITEM_MENU}),
            on_click=self._pedir_encerramento,
        )

    def _montar_dialogo_encerrar(self) -> ft.AlertDialog:
        self._botao_efetivar = ft.Button("Encerrar aplicação", style=estilo_primario(), on_click=self._efetivar_encerramento)
        return ft.AlertDialog(
            modal=True,
            bgcolor=tema.SUPERFICIE,
            shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CARTAO),
            title=ft.Text("Encerrar o Casa do Leite?", size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.TEXTO),
            content=ft.Text("O banco será fechado com segurança. Se uma cópia de segurança estiver em andamento, o sistema "
                            "espera ela terminar antes de fechar.", color=tema.SECUNDARIO, size=tokens.TAM_TEXTO),
            actions=[ft.OutlinedButton("Continuar trabalhando", on_click=self._cancelar_encerramento), self._botao_efetivar],
            actions_alignment=ft.MainAxisAlignment.END,
        )

    async def _pedir_encerramento(self, e) -> None:
        if self._encerrando or self._dialogo_encerrar is not None:
            return
        self._dialogo_encerrar = self._montar_dialogo_encerrar()
        self.page.show_dialog(self._dialogo_encerrar)

    async def _cancelar_encerramento(self, e) -> None:
        if self._encerrando:
            return
        self._fechar_dialogo()

    def _fechar_dialogo(self) -> None:
        self._dialogo_encerrar = None
        self.page.pop_dialog()

    def _definir_encerrando(self, ativo: bool) -> None:
        """Durante o encerramento o menu e o conteúdo ficam inertes: nenhum clique novo, nenhum segundo encerramento."""
        for botao in (self.botao_encerrar, self.botao_encerrar_compacto):
            if botao is not None:
                botao.disabled = ativo
                icone, rotulo = botao.content.controls
                icone.color = ft.Colors.with_opacity(0.6, tema.DOURADO) if ativo else tema.DOURADO
                rotulo.value = "Encerrando com segurança…" if ativo else "Encerrar aplicação"
                rotulo.color = ft.Colors.with_opacity(0.8, tema.BRANCO) if ativo else tema.BRANCO
        self.area_conteudo.disabled = ativo
        for botao in [*self.botoes_laterais.values(), *self.botoes_compactos.values()]:
            botao.disabled = ativo

    async def _efetivar_encerramento(self, e) -> None:
        if self._encerrando:                            # clique repetido: um único encerramento
            return
        self._encerrando = True
        self.aviso_encerramento.visible = False
        self._botao_efetivar.disabled = True
        self._definir_encerrando(True)
        self._fechar_dialogo()
        self.page.update()
        try:
            await self._ao_encerrar()
        except Exception as exc:                        # nunca silencioso: o menu volta a funcionar e o motivo fica à vista
            self._encerrando = False
            self._definir_encerrando(False)
            self.aviso_encerramento.value = ("Não foi possível encerrar por este botão. Feche pelo botão da barra de título. "
                                             f"({type(exc).__name__})")
            self.aviso_encerramento.visible = True
            self.page.update()

    def _montar_sidebar(self) -> ft.Container:
        controles_menu, rodape = [], []
        for item in self.itens:
            icone = ft.Icon(item.icone, size=tokens.ICONE_NAVEGACAO)
            rotulo = ft.Text(item.titulo, expand=True)
            # TextButton (e não Container com clique): entra na ordem de foco do Tab, ativa com Enter/Espaço e expõe Invoke no UIA.
            # (Um invólucro ft.Semantics com exclude_semantics expunha um botão cujo Invoke não fazia nada: verificado.)
            bloco = ft.TextButton(
                content=ft.Row([icone, rotulo], spacing=10),
                style=self._estilo_item(False),
                width=LARGURA_ITEM_MENU,
                height=tokens.ALTURA_BOTAO_REFERENCIA,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
            )
            self.botoes_laterais[item.chave] = bloco
            (rodape if item.rodape else controles_menu).append(bloco)

        # Sistema (rodapé) fica abaixo de um espaço flexível e de um divisor: separado da operação financeira; "Encerrar aplicação"
        # fecha o menu, abaixo de Sistema. Sem item de rodapé nem encerramento (telas isoladas) o menu é o de sempre, sem espaçador.
        encerrar = []
        if self._ao_encerrar is not None:
            self.botao_encerrar = self._montar_botao_encerrar(compacto=False)
            encerrar = [self.botao_encerrar, self.aviso_encerramento]
        separacao = []
        if rodape or encerrar:
            separacao = [ft.Container(expand=True), ft.Divider(height=1, color=tema.DOURADO)]
            if rodape:
                separacao.append(ft.Text("ADMINISTRAÇÃO", color=tema.DOURADO, size=tokens.TAM_AUXILIAR))
            separacao += [*rodape, *encerrar]
        return ft.Container(
            width=LARGURA_MENU,
            bgcolor=tema.MARROM,
            padding=ft.Padding.symmetric(horizontal=tokens.RESPIRO_MENU, vertical=tokens.ESPACO_XL),
            content=ft.Column([
                ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=34),
                ft.Text("Casa do Leite", color=tema.BRANCO, size=20, weight=PESO_SEMIBOLD),
                ft.Text("Gestão Financeira Rural", color=tema.DOURADO, size=tokens.TAM_AUXILIAR),
                ft.Divider(color=tema.DOURADO),
                ft.Text("OPERAÇÃO", color=tema.DOURADO, size=tokens.TAM_AUXILIAR),
                *controles_menu,
                *separacao,
            ], spacing=tokens.ESPACO_M, expand=bool(separacao)),
        )

    def _montar_barra_compacta(self) -> ft.Container:
        botoes = []
        for item in self.itens:
            # O nome completo e o estado permanecem no conteúdo semântico do botão nativo.
            btn = ft.Button(
                content=ft.Column([ft.Icon(item.icone, size=20),
                                   ft.Text(item.titulo, size=12, text_align=ft.TextAlign.CENTER)],
                                  spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                  alignment=ft.MainAxisAlignment.CENTER),
                expand=1,
                on_click=self._acao_item(item.chave) if self._ao_selecionar is not None else None,
                style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=tokens.RAIO_CONTROLE),
                                     padding=ft.Padding.symmetric(horizontal=2, vertical=tokens.ESPACO_S)),
            )
            self.botoes_compactos[item.chave] = btn
            botoes.append(btn)
        cabecalho = [
            ft.Icon(ft.Icons.AGRICULTURE, color=tema.DOURADO, size=24),
            ft.Text("Casa do Leite", color=tema.BRANCO, size=17, weight=ft.FontWeight.BOLD),
            ft.Text("· Gestão Financeira Rural", color=tema.DOURADO, size=12),
        ]
        if self._ao_encerrar is not None:      # janela reduzida: a mesma ação, no cabeçalho da faixa
            self.botao_encerrar_compacto = self._montar_botao_encerrar(compacto=True)
            cabecalho.append(self.botao_encerrar_compacto)
        return ft.Container(
            visible=False,
            bgcolor=tema.MARROM,
            padding=tokens.ESPACO_M,
            content=ft.Column([
                ft.Row(cabecalho, wrap=True, spacing=8),
                ft.Row(botoes, spacing=4, vertical_alignment=ft.CrossAxisAlignment.STRETCH, intrinsic_height=True),
            ], spacing=8),
        )

    def definir_ativo(self, chave: str) -> None:
        self.ativo = chave
        self.atualizar_destaque()

    def atualizar_destaque(self) -> None:
        for item in self.itens:
            selecionado = item.chave == self.ativo
            bloco = self.botoes_laterais[item.chave]
            icone, rotulo = bloco.content.controls
            bloco.style = self._estilo_item(selecionado)
            icone.color = tema.TEXTO if selecionado else tema.DOURADO
            rotulo.color = tema.TEXTO if selecionado else tema.BRANCO
            rotulo.weight = PESO_SEMIBOLD if selecionado else PESO_NORMAL
            rotulo.value = f"{item.titulo} (atual)" if selecionado else item.titulo

            btn = self.botoes_compactos[item.chave]
            btn.bgcolor = tema.DOURADO if selecionado else tema.SUPERFICIE
            btn.color = tema.TEXTO
            btn.content.controls[1].value = f"{item.titulo} (atual)" if selecionado else item.titulo
            btn.content.controls[1].weight = PESO_SEMIBOLD if selecionado else PESO_NORMAL

    def ajustar_largura(self, largura: int | float | None = None) -> None:
        largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
        atual = largura if largura_valida else getattr(self.page, "width", None)
        atual_valida = isinstance(atual, (int, float)) and not isinstance(atual, bool) and atual > 0
        compacto = atual_valida and atual < LARGURA_COMPACTA
        self.sidebar.visible = not compacto
        self.barra_compacta.visible = compacto
        self.area_conteudo.padding = tokens.PADDING_CONTEUDO_COMPACTO if compacto else tokens.PADDING_CONTEUDO
        for ouvinte in self._ouvintes_largura:
            ouvinte(atual if atual_valida else None)

    def montar(self, conteudo) -> ft.Column:
        self.area_conteudo.content = conteudo
        self.ajustar_largura()

        async def ao_redimensionar(e):
            self.ajustar_largura(getattr(e, "width", None))
            self.page.update()

        if hasattr(self.page, "on_resize") or hasattr(self.page, "__dict__"):
            self.page.on_resize = ao_redimensionar

        # STRETCH: a faixa compacta recebe a largura inteira da janela em vez de encolher ao tamanho do conteúdo.
        return ft.Column([
            self.barra_compacta,
            ft.Row(
                [self.sidebar, self.area_conteudo],
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.STRETCH,
                spacing=0,
            ),
        ], expand=True, spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class AplicacaoCasaDoLeite:
    """Aplicação desktop Flet com as cinco áreas: Início, Movimentações, Pendências, Cadastros e Sistema."""

    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today, pasta_backups=None,
                 ao_encerrar: Callable[[], Awaitable[object]] | None = None):
        from .tela_financeiro import TelaFinanceiro
        from .tela_funcionarios import TelaFuncionarios
        from .tela_cadastros import AreaCadastros
        from .tela_inicio import PainelInicio
        from .tela_gestao import PainelGestao
        from .tela_transferencias import PainelTransferencias
        from .tela_movimentacoes import FormularioEntrada, FormularioObrigacao, PainelPagamentoFornecedor

        self.page = page
        self.repo = repo
        self.financeiro = TelaFinanceiro(page, repo, hoje=hoje)
        self.funcionarios = TelaFuncionarios(page, repo, hoje=hoje)
        self.modulo_atual = MODULO_INICIO
        self.estrutura = EstruturaNavegacao(
            page,
            itens=ITENS_PRINCIPAIS,
            ativo_inicial=MODULO_INICIO,
            ao_selecionar=self.selecionar_modulo,
            ouvintes_largura=(self.financeiro.ajustar_largura, lambda largura: self.area_cadastros.ajustar_largura(largura)),
            ao_encerrar=ao_encerrar,
        )
        self.container_financeiro = ft.Container(expand=True, visible=True)
        self.container_funcionarios = ft.Container(expand=True, visible=False)
        self.container_sistema = ft.Container(expand=True, visible=False)
        self.form_entrada = FormularioEntrada(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.form_obrigacao = FormularioObrigacao(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)
        self.painel_pagamento = PainelPagamentoFornecedor(
            page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas, ao_fechar=self._fechar_pagamento)
        # FIN-03: gestão de pagamentos e obrigações. Um painel em Pendências (obrigação) e outro no Histórico (pagamento).
        self.gestao_obrigacao = PainelGestao(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas,
                                             ao_fechar=self._fechar_gestao_obrigacao)
        self.gestao_pagamento = PainelGestao(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas,
                                             ao_fechar=self._fechar_gestao_pagamento)

        self.transferencias = PainelTransferencias(page, repo, hoje=hoje, ao_gravar=self.atualizar_consultas)

        self.area_cadastros = AreaCadastros(page, repo, hoje=hoje, ao_alterar=self.atualizar_apos_cadastro,
                                            ao_corrigir_lancamento=self._corrigir_lancamento)
        # M4.1/M4.2-D1: com a pasta de backups da sessão, a área Sistema mostra o painel de backup (uma única instância, criada aqui
        # e nunca recriada ao navegar); sem ela (demonstrações, testes de tela isolada) Sistema só informa que não há pasta.
        self.painel_backup = None
        if pasta_backups is not None:
            from .tela_backup import PainelBackup
            self.painel_backup = PainelBackup(page, repo, pasta_backups)
        self.painel_inicio = PainelInicio(page, repo, hoje=hoje, ao_configurar=self.atualizar_apos_cadastro,
                                          ao_ir=self.ir_para)
        for formulario in (self.form_entrada, self.form_obrigacao):
            formulario.ao_ir = self.ir_para

    def atualizar_apos_cadastro(self) -> None:
        """Depois de uma alteração cadastral: as opções elegíveis dos formulários financeiros são relidas."""
        self.area_cadastros.carregar()          # a revisão do livro avançou: todas as seções releem a sua lista
        self.painel_inicio.carregar()
        self.form_entrada.carregar_opcoes()
        self.form_obrigacao.carregar_opcoes()
        self.painel_pagamento.recarregar_opcoes()
        self.transferencias.carregar_opcoes()
        self.transferencias.carregar()
        self.financeiro.carregar(incluir_historico=self.modulo_atual == MODULO_MOVIMENTACOES and self.financeiro.indice_secao == 2)
        self.funcionarios.carregar()

    def atualizar_consultas(self) -> None:
        """Depois de gravar: Início, Pendências e Histórico releem o banco (nada é atualizado por conta própria)."""
        self.financeiro.carregar(incluir_historico=self.modulo_atual == MODULO_MOVIMENTACOES and self.financeiro.indice_secao == 2)
        self.painel_inicio.carregar()
        self.transferencias.carregar_opcoes()
        self.transferencias.carregar()

    def _abrir_transferencias(self) -> None:
        self.transferencias.carregar_opcoes()
        self.transferencias.carregar()

    def _fechar_pagamento(self) -> None:
        self.financeiro.pagamento_obrigacao_id = None
        self.financeiro.atualizar_pendencias()

    def _fechar_gestao_obrigacao(self) -> None:
        self.financeiro.gestao_obrigacao_id = None
        self.financeiro.atualizar_pendencias()

    def _fechar_gestao_pagamento(self) -> None:
        self.financeiro._renderizar_pagamentos()

    def _recolher_outros_formularios(self, mantido) -> None:
        """Nunca dois formulários de gestão ou de pagamento abertos ao mesmo tempo."""
        for painel in (self.gestao_obrigacao, self.gestao_pagamento):
            if painel is not mantido and painel.aberto:
                painel.conteudo.visible = False
                painel.modo = painel.pagamento = painel.obrigacao = None
                painel.fluxo.invalidar()
        if mantido is not self.gestao_obrigacao:
            self.financeiro.gestao_obrigacao_id = None
        if self.painel_pagamento.conteudo.visible:
            self.painel_pagamento.conteudo.visible = False
            self.financeiro.pagamento_obrigacao_id = None

    async def _gerir_obrigacao(self, item, modo: str) -> None:
        self._recolher_outros_formularios(self.gestao_obrigacao)
        self.financeiro.gestao_obrigacao_id = item.obrigacao_id
        self.gestao_obrigacao.abrir_obrigacao(item.obrigacao_id, modo, item.descricao)
        self.financeiro.atualizar_pendencias()
        self.page.update()

    async def _gerir_pagamento(self, item, modo: str) -> None:
        self._abrir_gestao_pagamento(item.pagamento_id, modo, f"{item.beneficiario} · {item.valor}")
        self.page.update()

    def _abrir_gestao_pagamento(self, pagamento_id: str, modo: str, descricao: str) -> None:
        self._recolher_outros_formularios(self.gestao_pagamento)
        self.gestao_pagamento.abrir_pagamento(pagamento_id, modo, descricao)
        self.financeiro._renderizar_pagamentos()

    async def _corrigir_lancamento(self, acao: str, origem_id: str, resumo: str) -> None:
        """RC-05: "Corrigir" numa linha do extrato leva ao fluxo de RETIFICAÇÃO que já existe (prévia, motivo, confirmação do saldo
        negativo e auditoria são os dele): pagamento no Histórico, transferência na sub-aba Transferências e entrada no Histórico.
        Não há serviço nem regra nova aqui; estornar ou anular continuam nas linhas de Movimentações."""
        from .interface.consultas import ACAO_ENTRADA, ACAO_PAGAMENTO, ACAO_TRANSFERENCIA
        from .interface.gestao import RETIFICAR_FORNECEDOR
        from .interface.transferencias import RETIFICAR
        from .tela_financeiro import SECAO_TRANSFERENCIA
        if acao == ACAO_PAGAMENTO:
            await self.selecionar_modulo(MODULO_MOVIMENTACOES)
            self._abrir_gestao_pagamento(origem_id, RETIFICAR_FORNECEDOR, resumo)
        elif acao == ACAO_TRANSFERENCIA:
            await self.selecionar_modulo(MODULO_MOVIMENTACOES, abrir_historico=False)
            self.financeiro.mostrar_secao(SECAO_TRANSFERENCIA, "Movimentações")
            self._abrir_transferencias()
            self.transferencias.abrir(origem_id, RETIFICAR, resumo)
        elif acao == ACAO_ENTRADA:
            await self.selecionar_modulo(MODULO_MOVIMENTACOES)
            self.financeiro.abrir_correcao_de_entrada(origem_id)
        else:
            return
        self.page.update()

    async def _abrir_pagamento(self, item) -> None:
        self.painel_pagamento.abrir(item)
        self.financeiro.atualizar_pendencias()
        self.page.update()

    def _mostrar_area_financeira(self, chave: str) -> None:
        indice, titulo = SECAO_DA_AREA[chave]
        self.financeiro.mostrar_secao(indice, titulo)

    async def ir_para(self, destino: str) -> None:
        """Atalhos do Início e dos estados vazios: abre a área, a seção ou o formulário que resolve a necessidade."""
        if destino in _DESTINO_FORMULARIO:
            await self.selecionar_modulo(MODULO_MOVIMENTACOES, abrir_historico=False)
            self.financeiro.mostrar_secao(_DESTINO_FORMULARIO[destino], "Movimentações")
        elif destino in _DESTINO_AREA:
            await self.selecionar_modulo(_DESTINO_AREA[destino])
        elif destino in _DESTINO_CADASTROS:
            await self.selecionar_modulo(MODULO_CADASTROS)
            self.area_cadastros.mostrar(_DESTINO_CADASTROS[destino])
        else:
            return
        self.page.update()

    async def selecionar_modulo(self, chave: str, *, abrir_historico: bool = True) -> None:
        if chave not in TITULOS_JANELA:
            return
        self.modulo_atual = chave
        self.estrutura.definir_ativo(chave)
        em_cadastros = chave == MODULO_CADASTROS
        em_sistema = chave == MODULO_SISTEMA
        self.container_financeiro.visible = not (em_cadastros or em_sistema)
        self.container_funcionarios.visible = em_cadastros
        self.container_sistema.visible = em_sistema
        self.page.title = TITULOS_JANELA[chave]
        if em_sistema:
            pass          # o painel de backup mantém o próprio estado: navegar até aqui não reconfere nem recria nada
        elif em_cadastros:
            self.area_cadastros.carregar()
            self.funcionarios.carregar()
            self.funcionarios.atualizar_historico()
        else:
            self.financeiro.carregar(incluir_historico=chave == MODULO_MOVIMENTACOES and abrir_historico,
                                    incluir_pendencias=chave == MODULO_PENDENCIAS,
                                    incluir_posicao=chave == MODULO_INICIO)
            if chave == MODULO_INICIO:
                self.painel_inicio.carregar()
            self.financeiro.definir_inicio_visivel(chave == MODULO_INICIO)
            self._mostrar_area_financeira(chave)
            self.financeiro.definir_sub_abas_visiveis(chave == MODULO_MOVIMENTACOES)
            if chave == MODULO_MOVIMENTACOES:
                self.form_entrada.carregar_opcoes()
                self.form_obrigacao.carregar_opcoes()
        self.page.update()

    def _montar_area_cadastros(self) -> ft.Column:
        conteudo_funcionarios = self.funcionarios.construir_conteudo()
        # Dentro de Cadastros, "Funcionários" é uma seção: o título da área é "Cadastros".
        self.funcionarios.titulo_secao.size = 20
        # O cabeçalho (título, descrição, abas Cadastro/Pagamento/Histórico e mensagem) fica fixo; só o restante rola. Antes, a
        # coluna inteira rolava e as abas sumiam da tela ao rolar (rolagem aninhada).
        fixos, rolavel = conteudo_funcionarios.controls[:4], conteudo_funcionarios.controls[4:]
        conteudo_funcionarios.controls = [*fixos, ft.Column(rolavel, spacing=16, scroll=ft.ScrollMode.AUTO, expand=True,
                                                            horizontal_alignment=ft.CrossAxisAlignment.STRETCH)]
        conteudo_funcionarios.scroll = None
        return self.area_cadastros.construir(conteudo_funcionarios)

    def _montar_area_sistema(self) -> ft.Control:
        if self.painel_backup is not None:
            return self.painel_backup.construir_area()
        return ft.Column([titulo_pagina("Sistema"), ft.Text("Esta sessão não tem pasta de backups configurada.",
                                                            color=tema.SECUNDARIO)], spacing=tokens.ESPACO_M)

    def montar(self) -> None:
        configurar_pagina(self.page, TITULOS_JANELA[MODULO_INICIO])
        self.financeiro.definir_movimentacoes(
            entrada=self.form_entrada.construir(), obrigacao=self.form_obrigacao.construir(),
            painel_pagamento=self.painel_pagamento.conteudo, ao_pagar=self._abrir_pagamento,
            ao_nova_obrigacao=lambda: self.ir_para("obrigacao"))
        self.financeiro.definir_gestao(
            painel_obrigacao=self.gestao_obrigacao.conteudo, painel_pagamento=self.gestao_pagamento.conteudo,
            pagamento_aberto=lambda: self.gestao_pagamento.aberto, ao_gerir_obrigacao=self._gerir_obrigacao,
            ao_gerir_pagamento=self._gerir_pagamento)
        self.financeiro.definir_transferencias(self.transferencias.construir(), self._abrir_transferencias)
        self.financeiro.definir_inicio(self.painel_inicio.construir(), self.painel_inicio.atalhos)
        self.container_financeiro.content = self.financeiro.construir_conteudo(incluir_historico=False)
        self.financeiro.definir_abas_visiveis(False)
        self._mostrar_area_financeira(MODULO_INICIO)
        self.container_funcionarios.content = self._montar_area_cadastros()
        self.container_sistema.content = self._montar_area_sistema()
        pilha = ft.Column(
            [self.container_financeiro, self.container_funcionarios, self.container_sistema],
            expand=True,
            spacing=0,
        )
        self.page.add(self.estrutura.montar(pilha))
        if self.painel_backup is not None and hasattr(self.page, "run_task"):
            self.page.run_task(self.painel_backup.conferir)      # a conferência das cópias roda fora da thread da tela
