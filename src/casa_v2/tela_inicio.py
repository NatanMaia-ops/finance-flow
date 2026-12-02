"""Bloco de preparo e atalhos da tela Início (M3.4).

Mostra, com o estado real lido pelos serviços, o que falta para a operação registrar movimentações (início da operação, meios
padrão, primeira conta) e oferece o formulário para definir o início, com as consequências da data e confirmação explícita.
Configurada, a data aparece somente para leitura. Os atalhos levam às seções existentes; nada aqui calcula saldo nem grava
por conta própria.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .interface import tema, tokens
from .componentes import cartao_interno, selo
from .interface.inicio import (
    DESTINO_CONTAS,
    DESTINO_INICIO,
    DESTINO_MEIOS,
    EstadoOperacao,
    FluxoInicioOperacao,
    consultar_estado_operacao,
)
from .interface.formatacao import formatar_data
from .interface.mensagens import Desfecho, ler_seguro
from .navegacao import estilo_primario, painel

ROTULO_DESTINO = {DESTINO_MEIOS: "Ir para Meios de pagamento", DESTINO_CONTAS: "Ir para Contas financeiras"}


class PainelInicio:
    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today, ao_configurar: Callable[[], None],
                 ao_ir: Callable[[str], object]):
        self.page, self.repo, self._hoje, self.ao_configurar, self.ao_ir = page, repo, hoje, ao_configurar, ao_ir
        self.fluxo = FluxoInicioOperacao(repo, hoje=hoje)
        self.estado: EstadoOperacao | None = None
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.passos = ft.Column(spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.progresso = ft.Text(color=tema.SECUNDARIO, weight=ft.FontWeight.W_600)
        # D5 (UX-09): a barra repete o texto "N de 3 etapas concluídas", derivada dos mesmos passos pendentes do serviço.
        self.barra = ft.ProgressBar(value=0, color=tema.SUCESSO, bgcolor=tema.BORDA, bar_height=tokens.ESPACO_S,
                                    border_radius=tokens.ESPACO_XS)
        self.data = ft.TextField(label="Data de início da operação (dd/mm/aaaa)", on_change=self.mudou, col={"xs": 12, "md": 6})
        self.previa = ft.Text(color=tema.TEXTO)
        self.btn_previa = ft.Button("Ver consequências da data", on_click=self.gerar_previa, style=estilo_primario())
        self.btn_confirmar = ft.Button("Confirmar início da operação", on_click=self.confirmar, style=estilo_primario(),
                                       disabled=True)
        self.btn_cancelar = ft.OutlinedButton("Cancelar", on_click=self.cancelar, visible=False)
        # Sugestão, nunca gravação: o botão só preenche o campo; gravar exige a prévia e a confirmação explícita.
        self.btn_hoje = ft.OutlinedButton("Usar a data de hoje", on_click=self.usar_hoje)
        self.sugestao = ft.Text(color=tema.SECUNDARIO, size=12)
        self.formulario = ft.Column([
            ft.ResponsiveRow([self.data], spacing=12),
            ft.Row([self.btn_hoje, self.sugestao], wrap=True, spacing=8, run_spacing=4),
            ft.Row([self.btn_previa, self.btn_confirmar, self.btn_cancelar], wrap=True, spacing=8, run_spacing=8),
            self.previa,
        ], spacing=10, visible=False)
        self.lido = ft.Text(color=tema.TEXTO, visible=False)
        self.painel_preparo = painel("Preparar a operação", [self.progresso, self.barra, self.passos, self.formulario, self.status],
                                     "O que falta para começar a registrar. Cadastre fornecedores, categorias e "
                                     "funcionários só quando precisar deles.")
        self.btn_entrada = ft.Button("Registrar entrada", icon=ft.Icons.ADD_CIRCLE_OUTLINE, on_click=self._ir("entrada"), style=estilo_primario())
        self.btn_obrigacao = ft.Button("Registrar obrigação", icon=ft.Icons.NOTE_ADD_OUTLINED, on_click=self._ir("obrigacao"), style=estilo_primario())
        self.btn_pendencias = ft.OutlinedButton("Ver pendências", icon=ft.Icons.PENDING_ACTIONS, on_click=self._ir("pendencias"))
        self.btn_cadastros = ft.OutlinedButton("Abrir Cadastros", icon=ft.Icons.FOLDER_SHARED, on_click=self._ir("cadastros"))
        self.atalhos = painel("Atalhos", [self.lido, ft.Row([self.btn_entrada, self.btn_obrigacao, self.btn_pendencias,
                                                   self.btn_cadastros], wrap=True, spacing=8, run_spacing=8)])
        self.conteudo = ft.Column([self.painel_preparo], spacing=16,
                                  horizontal_alignment=ft.CrossAxisAlignment.STRETCH, visible=False)

    def _ir(self, destino: str):
        async def ir(e):
            await self.ao_ir(destino)
        return ir

    # ---------------------------------------------------------------- estado
    def _limpar_previa(self) -> None:
        self.fluxo.cancelar()
        self.previa.value = ""
        self.btn_confirmar.disabled = True
        self.btn_cancelar.visible = False

    def _linha_passo(self, chave, numero, titulo, passo) -> ft.Control:
        concluido = passo is None
        estado = (selo("Concluído", ft.Icons.CHECK_CIRCLE, cor=tema.SUCESSO, fundo=tema.SUPERFICIE_SUCESSO) if concluido else
                  selo("Pendente", ft.Icons.HOURGLASS_EMPTY, cor=tema.ATENCAO, fundo=tema.SUPERFICIE_ATENCAO))
        itens = [ft.Row([ft.Text(f"{numero}. {titulo}", weight=ft.FontWeight.W_600, color=tema.TEXTO), estado], wrap=True,
                        spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if passo is not None:
            itens.append(ft.Text(passo.texto, color=tema.SECUNDARIO))
            if chave != DESTINO_INICIO:
                itens.append(ft.OutlinedButton(ROTULO_DESTINO[chave], on_click=self._ir(chave)))
        return cartao_interno(ft.Column(itens, spacing=tokens.ESPACO_S),
                              fundo=tema.SUPERFICIE_SUCESSO if concluido else tema.SUPERFICIE,
                              borda=ft.Border.all(1, tema.BORDA if concluido else tema.ATENCAO),
                              data="concluido" if concluido else "pendente")

    def carregar(self) -> None:
        estado, erro = ler_seguro(lambda: consultar_estado_operacao(self.repo, self._hoje))
        if erro:
            self.status.value, self.status.color = erro.mensagem, tema.ALERTA
            return
        self.estado = estado
        self.sugestao.value = f"Sugestão: a data de hoje, {formatar_data(self._hoje())}. Nada é gravado até você confirmar."
        pendentes = {p.chave: p for p in estado.passos}
        self.progresso.value = f"{3 - len(pendentes)} de 3 etapas concluídas"
        self.barra.value = (3 - len(pendentes)) / 3
        etapas = ((DESTINO_INICIO, "Definir início da operação"), (DESTINO_MEIOS, "Inicializar meios de pagamento"),
                  (DESTINO_CONTAS, "Abrir primeira conta"))
        self.passos.controls = [self._linha_passo(chave, n, titulo, pendentes.get(chave))
                                for n, (chave, titulo) in enumerate(etapas, 1)]
        pendente_inicio = not estado.inicio_definido
        self.formulario.visible = pendente_inicio
        if not pendente_inicio:
            self._limpar_previa()
        corte = f" Data de corte do banco: {estado.corte}." if estado.corte else ""
        self.lido.value = (f"Início da operação: {estado.inicio}. Esta data não pode ser alterada.{corte}"
                           if estado.inicio_definido else "")
        self.lido.visible = estado.inicio_definido
        # Preparada: o bloco de preparo some e ficam os atalhos, com a data de início somente para leitura.
        self.painel_preparo.visible = not estado.preparada
        self.conteudo.visible = not estado.preparada
        if estado.preparada:
            self.status.value = ""

    # ---------------------------------------------------------------- ações
    def _informar(self, d: Desfecho) -> None:
        self.status.value = d.mensagem
        self.status.color = tema.SUCESSO if d.ok else tema.ALERTA

    async def usar_hoje(self, e) -> None:
        self.data.value = formatar_data(self._hoje())
        self._limpar_previa()
        self.status.value = "A data de hoje foi só preenchida. Veja as consequências e confirme para gravar."
        self.status.color = tema.SECUNDARIO
        self.page.update()

    async def mudou(self, e) -> None:
        self._limpar_previa()
        self.page.update()

    async def gerar_previa(self, e) -> None:
        d = self.fluxo.solicitar_previa(self.data.value or "")
        if d.ok and self.fluxo.resumo is not None:
            self.status.value = ""
            self.previa.value = self.fluxo.resumo.aviso
            self.btn_confirmar.disabled = False
            self.btn_cancelar.visible = True
        else:
            self._informar(d)
            self._limpar_previa()
            if d.recarregar:
                self.carregar()
        self.page.update()

    async def cancelar(self, e) -> None:
        self._limpar_previa()
        self.status.value = "Nada foi gravado. Informe a data de novo quando quiser."
        self.status.color = tema.SECUNDARIO
        self.page.update()

    async def confirmar(self, e) -> None:
        d = self.fluxo.confirmar()
        self._informar(d)
        if d.ok:
            self.data.value = ""
            self._limpar_previa()
            self.carregar()
            self.ao_configurar()
            self._informar(d)
        elif d.previa_obsoleta or d.recarregar:
            self._limpar_previa()
            self.carregar()
        self.page.update()

    def construir(self) -> ft.Column:
        self._limpar_previa()
        self.carregar()
        return self.conteudo
