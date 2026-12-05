"""Transferências entre contas (FIN-04): registrar, consultar, ver detalhes, estornar e corrigir, na área Movimentações.

Sem SQL, sem cálculo e sem regra de dinheiro: tudo passa por ``interface/transferencias.py`` (e, por ele, pelo serviço), que
converte o que foi digitado, traduz as recusas e devolve os valores da prévia. Uma única seção reúne o botão "Nova
transferência", o painel de ação (recolhido até ser pedido; no máximo um aberto) e a lista. Depois de gravar, a lista e as
demais consultas são relidas do banco: nada é atualizado "no olho".
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .componentes import PESO_SEMIBOLD, cartao_interno, estilo_primario, estilo_secundario, painel, rotulo_valor, selo
from .interface import tema, tokens
from .interface.formatacao import formatar_data, formatar_reais
from .interface.mensagens import ler_seguro
from .interface.movimentacoes import cadastros_de_movimentacao
from .interface.transferencias import (ANULAR, CORRIGIR, ESTORNAR, EXPLICACAO_ANULACAO, EXPLICACAO_CORRECAO,
                                       EXPLICACAO_ESTORNO, EXPLICACAO_REGISTRO, EXPLICACAO_RETIFICACAO, REGISTRAR, RETIFICAR,
                                       ContextoTransferencia, FluxoTransferencia, LinhaTransferenciaVisao,
                                       contexto_de_transferencia, linhas_de_transferencias)
from .paginacao import TAMANHO_PAGINA, Paginador
from .tela_financeiro import COL_INTEIRA, COL_METADE, _campo_largo
from .tela_movimentacoes import _campo, _divisor, _dropdown, _grupo, _informar, _preencher

DETALHES = "detalhes"
LIMITE_LINHAS = TAMANHO_PAGINA           # linhas por página (só apresentação); todas as transferências ficam acessíveis pelas páginas
TITULOS = {REGISTRAR: "Nova transferência", ESTORNAR: "Estornar transferência", CORRIGIR: "Corrigir transferência",
           ANULAR: "Anular transferência lançada por engano", RETIFICAR: "Retificar transferência",
           DETALHES: "Detalhes da transferência"}
AJUDA = {REGISTRAR: EXPLICACAO_REGISTRO, ESTORNAR: EXPLICACAO_ESTORNO, CORRIGIR: EXPLICACAO_CORRECAO,
         ANULAR: EXPLICACAO_ANULACAO, RETIFICAR: EXPLICACAO_RETIFICACAO}
_COM_DATA_MOTIVO = {ESTORNAR, CORRIGIR}                  # data do estorno ou da correção (campo próprio) e motivo
_COM_MOTIVO = {ESTORNAR, CORRIGIR, ANULAR, RETIFICAR}    # anulação: sem data (é a da transferência, definida pelo serviço)
_COM_CONTAS = {REGISTRAR, CORRIGIR, RETIFICAR}
_COM_DATA_REGISTRO = {REGISTRAR, RETIFICAR}              # retificação: a data da transferência substituta (data corrigida)


class PainelTransferencias:
    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_gravar: Callable[[], None]):
        self.page, self.repo, self._hoje, self.ao_gravar = page, repo, hoje, ao_gravar
        self.fluxo = FluxoTransferencia(repo, hoje=hoje)
        self.modo: str | None = None
        self.transferencia: ContextoTransferencia | None = None
        self.itens: tuple[LinhaTransferenciaVisao, ...] = ()
        self.titulo = ft.Text(size=16, weight=ft.FontWeight.BOLD, color=tema.TEXTO)
        self.contexto = ft.Text(size=13, color=tema.SECUNDARIO)
        self.ajuda = ft.Text(size=13, color=tema.SECUNDARIO)
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.origem = _dropdown("Conta de origem", self.mudou)
        self.destino = _dropdown("Conta de destino", self.mudou)
        self.data = _campo("Data (dd/mm/aaaa)", on_change=self.mudou)                 # data da transferência (registro)
        self.data_evento = _campo("Data (dd/mm/aaaa)", on_change=self.mudou)          # data do estorno ou da correção
        self.valor = _campo("Valor (R$)", on_change=self.mudou)
        self.obs = _campo("Observação (opcional)", COL_INTEIRA, on_change=self.mudou)
        self.motivo = _campo("Motivo", COL_INTEIRA, on_change=self.mudou)
        self.detalhes = ft.Column([], spacing=tokens.ESPACO_XS, visible=False)
        self.grupo_contas = _grupo("Contas e valor", [_campo_largo(self.origem, COL_METADE),
                                                       _campo_largo(self.destino, COL_METADE), self.valor, self.data, self.obs])
        self.grupo_data_motivo = _grupo("Quando e por quê", [self.data_evento, self.motivo])
        self.previa = ft.Text(color=tema.TEXTO, weight=PESO_SEMIBOLD)
        self.previa_valores = ft.ResponsiveRow([], spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, visible=False)
        self.aviso = ft.Text(color=tema.ALERTA, weight=ft.FontWeight.BOLD, visible=False, expand=True)
        self.bloco_aviso = ft.Row([ft.Icon(ft.Icons.WARNING_AMBER, color=tema.ALERTA, size=tokens.ICONE_NAVEGACAO), self.aviso],
                                  spacing=tokens.ESPACO_S, visible=False)
        self.confirma = ft.Checkbox(label="", value=False, visible=False, on_change=self.mudou_confirmacao)
        self.btn_previa = ft.Button("Ver prévia", on_click=self.gerar_previa, style=estilo_primario())
        self.btn_confirmar = ft.Button("Confirmar", on_click=self.confirmar, style=estilo_primario(), disabled=True)
        self.btn_fechar = ft.OutlinedButton("Fechar", on_click=self.fechar)
        self.btn_nova = ft.Button("Nova transferência", icon=ft.Icons.SWAP_HORIZ, on_click=self.nova, style=estilo_primario())
        self.bloco_previa = ft.Container(
            content=ft.Column([ft.Text("Prévia financeira", size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
                               self.previa, self.previa_valores, self.bloco_aviso], spacing=tokens.ESPACO_S),
            padding=tokens.PADDING_CARTAO_INTERNO, bgcolor=tema.BRANCO, border=ft.Border.all(1, tema.BORDA),
            border_radius=tokens.RAIO_CARTAO)
        self.formulario = ft.Column([self.grupo_contas, self.grupo_data_motivo, ft.Row([self.btn_previa], wrap=True),
                                     self.bloco_previa, self.confirma, ft.Row([self.btn_confirmar], wrap=True)],
                                    spacing=tokens.ESPACO_M)
        self.painel_acao = ft.Container(
            content=ft.Column([self.titulo, self.contexto, self.ajuda, _divisor(), self.detalhes, self.formulario,
                               self.status, ft.Row([self.btn_fechar])], spacing=tokens.ESPACO_M),
            padding=tokens.PADDING_PAINEL, bgcolor=tema.SUPERFICIE, border_radius=tokens.RAIO_CARTAO,
            border=ft.Border.all(2, tema.DOURADO), visible=False)
        self.vazio = ft.Text(color=tema.ALERTA, visible=False)
        self.resumo = ft.Text(color=tema.SECUNDARIO)
        self.lista = ft.Column([], spacing=tokens.ESPACO_S)
        self.pag = Paginador(self._ao_mudar_pagina, tamanho=LIMITE_LINHAS)

    # ---------------------------------------------------------------- construção e carga
    def construir(self) -> ft.Column:
        self.carregar_opcoes()
        self.carregar()
        return ft.Column([
            painel("Transferências entre contas", [self.resumo, self.painel_acao, self.pag.barras[0], self.lista, self.pag.barras[1]],
                   "Move dinheiro entre contas financeiras. Não é receita nem despesa: o saldo consolidado não muda.",
                   acao=self.btn_nova),
        ], spacing=tokens.ESPACO_L, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def carregar_opcoes(self) -> None:
        cad, erro = ler_seguro(lambda: cadastros_de_movimentacao(self.repo))
        if erro:
            _informar(self.status, erro)
            return
        _preencher(self.origem, cad.contas)
        _preencher(self.destino, cad.contas)
        faltam = len(cad.contas) < 2
        self.vazio.value = "Para transferir é preciso ter duas contas financeiras ativas. Cadastre em Cadastros." if faltam else ""
        self.vazio.visible = faltam
        self.btn_nova.disabled = faltam

    def carregar(self) -> bool:
        itens, erro = ler_seguro(lambda: linhas_de_transferencias(self.repo, hoje=self._hoje))
        if erro:
            self.itens = ()
            self.pag.esvaziar()
            self.resumo.value = ""
            self.lista.controls = [ft.Text(f"Não foi possível exibir as transferências: {erro.mensagem}", color=tema.ALERTA)]
            return False
        self.itens = itens
        self._renderizar()
        return True

    def _renderizar(self) -> None:
        n = len(self.itens)
        self.pag.definir_total(n)                                  # página preservada; ajustada se a lista encolheu
        self.resumo.value = f"{n} transferência(s)."
        linhas = [self._linha(i) for i in self.pag.fatia(self.itens)]
        self.lista.controls = linhas or [ft.Text("Nenhuma transferência registrada.", color=tema.SECUNDARIO)]

    def _linha(self, item: LinhaTransferenciaVisao) -> ft.Container:
        esquerda = [
            ft.Row([selo("Transferência", ft.Icons.SWAP_HORIZ, cor=tema.MARROM, fundo=tema.HOVER),
                    selo(item.situacao, ft.Icons.CHECK_CIRCLE if not item.estornada else ft.Icons.UNDO,
                         cor=tema.SUCESSO if not item.estornada else tema.SECUNDARIO,
                         fundo=tema.SUPERFICIE_SUCESSO if not item.estornada else tema.HOVER),
                    ft.Text(item.data, color=tema.SECUNDARIO)], wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS),
            ft.Text(f"{item.origem} para {item.destino}", weight=PESO_SEMIBOLD, size=tokens.TAM_TITULO_COMPONENTE,
                    color=tema.TEXTO),
        ]
        if item.observacao:
            esquerda.append(ft.Text(f"Observação: {item.observacao}", size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        if item.detalhe_vinculo:
            esquerda.append(ft.Text(item.detalhe_vinculo, size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        botoes = [ft.OutlinedButton("Detalhes", icon=ft.Icons.LIST_ALT, style=estilo_secundario(),
                                    on_click=self._acao(item, DETALHES))]
        if not item.estornada:                 # neutralizada não oferece nova neutralização (Detalhes continua)
            botoes += [ft.OutlinedButton("Estornar", icon=ft.Icons.UNDO, style=estilo_secundario(),
                                         tooltip="Desfaz no sistema, com o valor voltando às contas na data informada",
                                         on_click=self._acao(item, ESTORNAR)),
                       ft.OutlinedButton("Corrigir", icon=ft.Icons.EDIT, style=estilo_secundario(),
                                         tooltip="Estorna e registra outra transferência, as duas na mesma data",
                                         on_click=self._acao(item, CORRIGIR)),
                       ft.OutlinedButton("Anular", icon=ft.Icons.BLOCK, style=estilo_secundario(),
                                         tooltip="Lançada por engano: deixa de valer desde a data original",
                                         on_click=self._acao(item, ANULAR)),
                       ft.OutlinedButton("Retificar", icon=ft.Icons.EDIT_CALENDAR, style=estilo_secundario(),
                                         tooltip="Dado errado (data, contas ou valor): substitui desde a data original",
                                         on_click=self._acao(item, RETIFICAR))]
        return cartao_interno(ft.Column([
            ft.ResponsiveRow([
                ft.Column(esquerda, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
                ft.Column([ft.Text(item.valor, size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.TEXTO,
                                   text_align=ft.TextAlign.RIGHT)], col={"xs": 12, "md": 4},
                          horizontal_alignment=ft.CrossAxisAlignment.END)], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
            ft.Row(botoes, wrap=True, spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S),
        ], spacing=tokens.ESPACO_M), fundo=tema.SUPERFICIE if not item.estornada else tema.HOVER,
            borda=ft.Border.all(1, tema.BORDA))

    def _acao(self, item: LinhaTransferenciaVisao, modo: str):
        async def abrir(e):
            self.abrir(item.transferencia_id, modo, f"{item.origem} para {item.destino} · {item.valor}")
            self.page.update()
        return abrir

    async def _ao_mudar_pagina(self) -> None:
        self._renderizar()
        self.page.update()

    # ---------------------------------------------------------------- estado
    @property
    def aberto(self) -> bool:
        return self.painel_acao.visible

    def _limpar_previa(self) -> None:
        self.fluxo.invalidar()
        self.previa.value = "Confira os dados e veja a prévia antes de confirmar."
        self.previa_valores.controls, self.previa_valores.visible = [], False
        self.aviso.value, self.aviso.visible, self.bloco_aviso.visible = "", False, False
        self.bloco_previa.bgcolor = tema.BRANCO
        self.bloco_previa.border = ft.Border.all(1, tema.BORDA)
        self.confirma.value, self.confirma.visible = False, False
        self.btn_confirmar.disabled = True

    def _preparar(self, modo: str, titulo: str) -> None:
        self.modo = modo
        self.fluxo.reiniciar()
        self.titulo.value, self.ajuda.value, self.contexto.value = titulo, AJUDA.get(modo, ""), ""
        self.status.value = ""
        self.detalhes.visible = modo == DETALHES
        self.formulario.visible = modo != DETALHES
        self.grupo_contas.visible = modo in _COM_CONTAS
        self.grupo_data_motivo.visible = modo in _COM_MOTIVO
        self.valor.visible = self.obs.visible = modo in _COM_CONTAS
        self.origem.visible = self.destino.visible = modo in _COM_CONTAS
        self.data.value = self.data_evento.value = formatar_data(self._hoje())
        self.motivo.value = ""
        self.data.visible = modo in _COM_DATA_REGISTRO
        self.data.label = "Data corrigida (dd/mm/aaaa)" if modo == RETIFICAR else "Data (dd/mm/aaaa)"
        self.data_evento.visible = modo in _COM_DATA_MOTIVO
        self.motivo.visible = modo in _COM_MOTIVO
        self._limpar_previa()

    # ---------------------------------------------------------------- abertura
    async def nova(self, e) -> None:
        self.abrir(None, REGISTRAR, "")
        self.page.update()

    def abrir(self, transferencia_id: str | None, modo: str, descricao: str) -> None:
        self.carregar_opcoes()
        if modo == REGISTRAR:
            self.transferencia = None
            self._preparar(modo, TITULOS[modo])
            self.valor.value = self.obs.value = ""
            self.origem.value = self.destino.value = None
            _preencher_unica(self.origem, self.destino)
            self.painel_acao.visible = True
            return
        ctx, erro = ler_seguro(lambda: contexto_de_transferencia(self.repo, transferencia_id))
        self.transferencia = ctx
        self._preparar(modo, f"{TITULOS[modo]}: {descricao}")
        if erro:
            _informar(self.status, erro)
            self.formulario.visible = self.detalhes.visible = False
        else:
            self.contexto.value = (f"Registro original: transferência de {formatar_reais(ctx.valor_centavos)} em "
                                   f"{formatar_data(ctx.data)}" + (" · estornada" if ctx.estornada else "") + ".")
            if modo == DETALHES:
                item = next((i for i in self.itens if i.transferencia_id == transferencia_id), None)
                self.detalhes.controls = [rotulo_valor(r, v, col={"xs": 12}) for r, v in (
                    ("Data", formatar_data(ctx.data)), ("Valor", formatar_reais(ctx.valor_centavos)),
                    ("Origem e destino", f"{item.origem} para {item.destino}" if item else ""),
                    ("Situação", item.situacao if item else ""), ("Observação", ctx.observacao or "—"),
                    *((("Motivo da neutralização", item.motivo),) if item and item.estornada and item.motivo else ()),
                    *((("Vínculo", item.detalhe_vinculo),) if item and item.detalhe_vinculo else ()))]
            elif modo in (CORRIGIR, RETIFICAR):
                self.origem.value, self.destino.value = ctx.origem_id, ctx.destino_id
                self.valor.value = formatar_reais(ctx.valor_centavos).removeprefix("R$ ")
                self.obs.value = ctx.observacao
                if modo == RETIFICAR:
                    self.data.value = formatar_data(ctx.data)     # parte da data original; o operador digita a corrigida
        self.painel_acao.visible = True

    async def fechar(self, e=None) -> None:
        self.painel_acao.visible = False
        self.modo = self.transferencia = None
        self.fluxo.invalidar()
        self.page.update()

    # ---------------------------------------------------------------- eventos
    async def mudou(self, e) -> None:
        self._limpar_previa()
        self.page.update()

    async def mudou_confirmacao(self, e) -> None:
        r = self.fluxo.resumo
        self.btn_confirmar.disabled = not (self.fluxo.tem_previa and r is not None
                                           and (not r.exige_confirmacao or self.confirma.value is True))
        self.page.update()

    def _campos(self) -> dict:
        c: dict = {"data": (self.data.value if self.modo in _COM_DATA_REGISTRO else self.data_evento.value) or "",
                   "motivo": self.motivo.value or "", "valor": self.valor.value or "",
                   "observacao": self.obs.value or "", "conta_origem_id": self.origem.value,
                   "conta_destino_id": self.destino.value}
        if self.transferencia is not None:
            c["transferencia_id"] = self.transferencia.transferencia_id
        return c

    async def gerar_previa(self, e) -> None:
        if self.modo is None or self.modo == DETALHES:
            return
        faltam = [rot for rot, v in (("a conta de origem", self.origem.value), ("a conta de destino", self.destino.value))
                  if self.modo in _COM_CONTAS and not v]
        if faltam:
            self.status.value, self.status.color = f"Escolha {faltam[0]}.", tema.ALERTA
            self.page.update()
            return
        d = self.fluxo.solicitar_previa(self.modo, **self._campos())
        _informar(self.status, d)
        r = self.fluxo.resumo
        if d.ok and r is not None:
            if r.aviso:
                self.status.value = ""
            self.previa.value = r.frase
            self.previa_valores.controls = [rotulo_valor(rot, val, col={"xs": 12, "md": 6}) for rot, val in r.linhas]
            self.previa_valores.visible = True
            self.aviso.value, self.aviso.visible, self.bloco_aviso.visible = r.aviso or "", bool(r.aviso), bool(r.aviso)
            self.bloco_previa.bgcolor = tema.SUPERFICIE_ALERTA if r.aviso else tema.BRANCO
            self.bloco_previa.border = ft.Border.all(2 if r.aviso else 1, tema.ALERTA if r.aviso else tema.BORDA)
            self.confirma.label = r.rotulo_confirmacao or ""
            self.confirma.visible, self.confirma.value = r.exige_confirmacao, False
            self.btn_confirmar.disabled = r.exige_confirmacao
        else:
            self._limpar_previa()
            if d.previa_obsoleta or d.recarregar:
                self.carregar()
                self.ao_gravar()
        self.page.update()

    async def confirmar(self, e) -> None:
        d = self.fluxo.confirmar(confirmou=self.confirma.value is True)
        _informar(self.status, d)
        if d.ok:
            self.formulario.visible = False                      # sucesso: só a mensagem e "Fechar"
            self.ajuda.value = ""
            self.pag.reiniciar()                                 # a nova transferência (ou a substituta) aparece no topo
            self.carregar()
            self.ao_gravar()
        else:
            if d.previa_obsoleta:
                self._limpar_previa()
            if d.previa_obsoleta or d.recarregar:
                self.carregar()
                self.ao_gravar()
        self.page.update()


def _preencher_unica(*dropdowns: ft.Dropdown) -> None:
    """Sem escolha automática no destino: o operador sempre escolhe as duas pontas (evita transferir para a conta errada)."""
    for d in dropdowns:
        d.value = None
