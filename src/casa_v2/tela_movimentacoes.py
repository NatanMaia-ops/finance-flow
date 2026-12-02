"""Formulários de movimentação da M3.2: registrar entrada, registrar obrigação de fornecedor e pagar uma obrigação.

Sem SQL, sem cálculo financeiro e sem regra de negócio: tudo passa por ``interface/movimentacoes.py`` (e, por ele, por
``ServicoMovimentacoes``), que converte o que foi digitado e traduz as recusas. Os valores mostrados na prévia vêm do serviço.
Depois de uma gravação, ``ao_gravar`` pede às consultas que releiam o banco; nada é atualizado "no olho". Os cadastros
(contas, meios, fornecedores, categorias) têm tela própria em Cadastros (M3.3): quando não há opção elegível, o formulário explica, oferece o atalho "Ir para Cadastros" e não grava.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .componentes import PESO_SEMIBOLD, rotulo_valor
from .interface import tema, tokens
from .interface.consultas import LinhaPendenciaVisao
from .interface.formatacao import formatar_data
from .interface.mensagens import Desfecho, ler_seguro
from .interface.movimentacoes import (
    AdaptadorMovimentacoes,
    CadastrosMovimentacao,
    FluxoPagamentoFornecedor,
    cadastros_de_movimentacao,
)
from .interface.submissao import Intencao, SubmissaoEmAndamento
from .navegacao import estilo_primario, painel
from .tela_financeiro import COL_INTEIRA, COL_METADE, _campo_largo



def _grupo(titulo: str, controles: list) -> ft.Column:
    """Grupo semântico de um formulário: título curto e os campos em até duas colunas (uma só em largura reduzida)."""
    return ft.Column([ft.Text(titulo, size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
                      ft.ResponsiveRow(controles, spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_M)],
                     spacing=tokens.ESPACO_S)


def _divisor() -> ft.Divider:
    return ft.Divider(height=1, color=tema.BORDA)


def _dropdown(rotulo: str, on_select=None) -> ft.Dropdown:
    return ft.Dropdown(label=rotulo, options=[], on_select=on_select)


def _campo(rotulo: str, col: dict = COL_METADE, **kw) -> ft.TextField:
    return ft.TextField(label=rotulo, col=col, **kw)


def _preencher(dropdown: ft.Dropdown, opcoes) -> None:
    """Só opções elegíveis; mantém a escolha atual se ainda for válida e escolhe sozinho quando só há uma."""
    dropdown.options = [ft.dropdown.Option(key=o.id, text=o.nome) for o in opcoes]
    validos = {o.id for o in opcoes}
    if dropdown.value not in validos:
        dropdown.value = opcoes[0].id if len(opcoes) == 1 else None


def _renovar(intencao: Intencao) -> None:
    try:
        intencao.nova()
    except SubmissaoEmAndamento:
        pass


def _informar(texto: ft.Text, desfecho: Desfecho) -> None:
    texto.value = desfecho.mensagem
    texto.color = tema.SUCESSO if desfecho.ok else tema.ALERTA


class _FormularioBase:
    """Opções elegíveis e estado vazio compartilhados pelos dois formulários de registro."""

    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_gravar: Callable[[], None]):
        self.page, self.repo, self._hoje, self.ao_gravar = page, repo, hoje, ao_gravar
        self.adaptador = AdaptadorMovimentacoes(repo, hoje=hoje)
        self.intencao = Intencao()
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.vazio = ft.Text(color=tema.ALERTA, visible=False)
        # Atalho do estado vazio para a seção de Cadastros que resolve a falta (ligado pela aplicação; sem ele, some).
        self.ao_ir: Callable[[str], object] | None = None
        self._destino_vazio = ""
        self.btn_cadastros = ft.OutlinedButton("Ir para Cadastros", on_click=self._ir_cadastros, visible=False)

    async def _ir_cadastros(self, e) -> None:
        if self.ao_ir is not None and self._destino_vazio:
            await self.ao_ir(self._destino_vazio)

    def _mostrar_vazio(self, faltam: list[str], destino: str) -> None:
        self._destino_vazio = destino
        self.btn_cadastros.visible = bool(faltam) and self.ao_ir is not None

    def _cadastros(self) -> CadastrosMovimentacao | None:
        cad, erro = ler_seguro(lambda: cadastros_de_movimentacao(self.repo))
        if erro:
            _informar(self.status, erro)
        return cad

    def _pedido_enviado(self, desfecho: Desfecho) -> bool:
        _informar(self.status, desfecho)
        if desfecho.ok:
            _renovar(self.intencao)
            self.ao_gravar()
        elif desfecho.recarregar:
            self.carregar_opcoes()
        self.page.update()
        return desfecho.ok


class FormularioEntrada(_FormularioBase):
    def __init__(self, page, repo, *, hoje, ao_gravar):
        super().__init__(page, repo, hoje=hoje, ao_gravar=ao_gravar)
        self.descricao = _campo("Descrição", COL_INTEIRA)
        self.valor = _campo("Valor (R$)")
        self.data = _campo("Data da entrada (dd/mm/aaaa)", value=formatar_data(hoje()))
        self.conta = _dropdown("Conta financeira")
        self.meio = _dropdown("Meio de recebimento")
        self.obs = _campo("Observação (opcional)", COL_INTEIRA)
        self.btn = ft.Button("Registrar entrada", icon=ft.Icons.ADD_CIRCLE_OUTLINE, on_click=self.registrar,
                             style=estilo_primario())

    def carregar_opcoes(self) -> None:
        cad = self._cadastros()
        if cad is None:
            return
        _preencher(self.conta, cad.contas)
        _preencher(self.meio, cad.meios_entrada)
        faltam = [t for t, o in (("uma conta financeira", cad.contas), ("um meio de recebimento", cad.meios_entrada)) if not o]
        self.vazio.value = ("Para registrar entradas é preciso ter " + " e ".join(faltam) +
                            " ativo(a). Cadastre em Cadastros.") if faltam else ""
        self.vazio.visible = bool(faltam)
        self.btn.disabled = bool(faltam)
        self._mostrar_vazio(faltam, "contas" if not cad.contas else "meios")

    async def registrar(self, e) -> None:
        d = self.adaptador.registrar_entrada(
            self.intencao, conta_id=self.conta.value, meio_id=self.meio.value, data=self.data.value or "",
            valor=self.valor.value or "", descricao=self.descricao.value or "", observacao=self.obs.value or "")
        if self._pedido_enviado(d):
            self.descricao.value = self.valor.value = self.obs.value = ""   # só o que identifica a entrada; conta, meio e data ficam
            self.page.update()

    def construir(self) -> ft.Container:
        self.carregar_opcoes()
        return painel("Registrar entrada", [
            self.vazio, self.btn_cadastros,
            _grupo("Identificação da movimentação", [self.descricao]),
            _divisor(),
            _grupo("Valor e data", [self.valor, self.data]),
            _divisor(),
            _grupo("Conta e meio de recebimento", [_campo_largo(self.conta, COL_METADE), _campo_largo(self.meio, COL_METADE)]),
            _divisor(),
            _grupo("Informações complementares", [self.obs]),
            ft.Row([self.btn], wrap=True),
            self.status,
        ], "Dinheiro que entrou em uma conta. O saldo da conta sobe na data informada.")


class FormularioObrigacao(_FormularioBase):
    def __init__(self, page, repo, *, hoje, ao_gravar):
        super().__init__(page, repo, hoje=hoje, ao_gravar=ao_gravar)
        self.fornecedor = _dropdown("Fornecedor")
        self.categoria = _dropdown("Categoria")
        self.descricao = _campo("Descrição", COL_INTEIRA)
        self.valor = _campo("Valor ainda devido (R$)")
        self.condicao = _campo("Condição de pagamento (ex.: À vista, 30 dias)")
        self.origem = _campo("Data de origem (dd/mm/aaaa)", value=formatar_data(hoje()))
        self.vencimento = _campo("Vencimento (dd/mm/aaaa)")
        self.btn = ft.Button("Registrar obrigação", icon=ft.Icons.NOTE_ADD_OUTLINED, on_click=self.registrar,
                             style=estilo_primario())

    def carregar_opcoes(self) -> None:
        cad = self._cadastros()
        if cad is None:
            return
        _preencher(self.fornecedor, cad.fornecedores)
        _preencher(self.categoria, cad.categorias)
        faltam = [t for t, o in (("um fornecedor", cad.fornecedores), ("uma categoria", cad.categorias)) if not o]
        self.vazio.value = ("Para registrar obrigações é preciso ter " + " e ".join(faltam) +
                            " ativo(a). Cadastre em Cadastros.") if faltam else ""
        self.vazio.visible = bool(faltam)
        self.btn.disabled = bool(faltam)
        self._mostrar_vazio(faltam, "fornecedores" if not cad.fornecedores else "categorias")

    async def registrar(self, e) -> None:
        d = self.adaptador.criar_obrigacao(
            self.intencao, fornecedor_id=self.fornecedor.value, categoria_id=self.categoria.value,
            descricao=self.descricao.value or "", valor=self.valor.value or "", data_origem=self.origem.value or "",
            vencimento=self.vencimento.value or "", condicao=self.condicao.value or "")
        if self._pedido_enviado(d):
            self.descricao.value = self.valor.value = self.vencimento.value = self.condicao.value = ""
            self.page.update()

    def construir(self) -> ft.Container:
        self.carregar_opcoes()
        return painel("Registrar obrigação de fornecedor", [
            self.vazio, self.btn_cadastros,
            _grupo("Identificação da obrigação", [_campo_largo(self.fornecedor, COL_METADE),
                                                  _campo_largo(self.categoria, COL_METADE), self.descricao]),
            _divisor(),
            _grupo("Valor e condição de pagamento", [self.valor, self.condicao]),
            _divisor(),
            _grupo("Datas", [self.origem, self.vencimento]),
            ft.Row([self.btn], wrap=True),
            self.status,
        ], "Conta a pagar. Registrar a obrigação não é um pagamento: nenhum saldo muda até pagá-la. Para uma dívida "
           "que já existia, informe só o que ainda falta pagar.")


class PainelPagamentoFornecedor:
    """Pagamento parcial ou total de uma obrigação, aberto a partir da linha da pendência (ela preenche o contexto)."""

    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_gravar: Callable[[], None],
                 ao_fechar: Callable[[], None]):
        self.page, self.repo, self._hoje, self.ao_gravar, self.ao_fechar = page, repo, hoje, ao_gravar, ao_fechar
        self.fluxo = FluxoPagamentoFornecedor(repo, hoje=hoje)
        self.item: LinhaPendenciaVisao | None = None
        self.titulo = ft.Text(size=16, weight=ft.FontWeight.BOLD, color=tema.TEXTO)
        self.contexto = ft.Text(size=13, color=tema.SECUNDARIO)
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.vazio = ft.Text(color=tema.ALERTA, visible=False)
        self.valor = _campo("Valor a pagar (R$)", on_change=self.mudou)
        self.data = _campo("Data do pagamento (dd/mm/aaaa)", on_change=self.mudou)
        self.conta = _dropdown("Conta financeira", self.mudou)
        self.meio = _dropdown("Meio de pagamento", self.mudou)
        self.obs = _campo("Observação (opcional)", COL_INTEIRA, on_change=self.mudou)
        self.previa = ft.Text(color=tema.TEXTO, weight=PESO_SEMIBOLD)          # a frase da prévia; os valores ficam no quadro abaixo
        self.previa_valores = ft.ResponsiveRow([], spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, visible=False)
        self.aviso_saldo = ft.Text(color=tema.ALERTA, weight=ft.FontWeight.BOLD, visible=False, expand=True)
        self.bloco_aviso = ft.Row([ft.Icon(ft.Icons.WARNING_AMBER, color=tema.ALERTA, size=tokens.ICONE_NAVEGACAO), self.aviso_saldo],
                                  spacing=tokens.ESPACO_S, visible=False)
        self.saldo_negativo = ft.Checkbox(label="Confirmo o saldo negativo", value=False, visible=False,
                                          on_change=self.mudou_confirmacao)
        self.btn_total = ft.OutlinedButton("Pagar o saldo total", on_click=self.preencher_saldo_total)
        self.btn_previa = ft.Button("Ver prévia", on_click=self.gerar_previa, style=estilo_primario())
        self.btn_confirmar = ft.Button("Confirmar pagamento", on_click=self.confirmar, style=estilo_primario(),
                                       disabled=True)
        self.btn_fechar = ft.OutlinedButton("Fechar", on_click=self.fechar)
        self.formulario = ft.Column([
            self.vazio,
            _grupo("Dados do pagamento", [self.valor, self.data, _campo_largo(self.conta, COL_METADE),
                                          _campo_largo(self.meio, COL_METADE), self.obs]),
            ft.Row([self.btn_total, self.btn_previa], wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
            self._montar_bloco_previa(),
            ft.Text("Confirmação", size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
            self.saldo_negativo,
            ft.Row([self.btn_confirmar], wrap=True),
        ], spacing=tokens.ESPACO_M)
        self.bloco_obrigacao = ft.Column([
            ft.Text("Obrigação selecionada", size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
            self.titulo, self.contexto], spacing=tokens.ESPACO_XS)
        self.conteudo = ft.Container(
            content=ft.Column([self.bloco_obrigacao, _divisor(), self.formulario, self.status,
                               ft.Row([self.btn_fechar])], spacing=tokens.ESPACO_M),
            padding=tokens.PADDING_PAINEL, bgcolor=tema.SUPERFICIE, border_radius=tokens.RAIO_CARTAO,
            border=ft.Border.all(2, tema.DOURADO), visible=False)

    def _montar_bloco_previa(self) -> ft.Container:
        """Painel próprio da prévia financeira: frase, quadro de valores do serviço e, se houver, o aviso de saldo negativo."""
        self.bloco_previa = ft.Container(
            content=ft.Column([ft.Text("Prévia financeira", size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
                               self.previa, self.previa_valores, self.bloco_aviso], spacing=tokens.ESPACO_S),
            padding=tokens.PADDING_CARTAO_INTERNO, bgcolor=tema.BRANCO, border=ft.Border.all(1, tema.BORDA),
            border_radius=tokens.RAIO_CARTAO)
        return self.bloco_previa

    def _pintar_previa(self, *, alerta: bool) -> None:
        self.bloco_previa.bgcolor = tema.SUPERFICIE_ALERTA if alerta else tema.BRANCO
        self.bloco_previa.border = ft.Border.all(2 if alerta else 1, tema.ALERTA if alerta else tema.BORDA)

    # ---------------------------------------------------------------- estado
    def _limpar_previa(self) -> None:
        self.fluxo.invalidar()
        self.previa.value = "Confira os dados e veja a prévia antes de confirmar."
        self.previa_valores.controls, self.previa_valores.visible = [], False
        self.aviso_saldo.value, self.aviso_saldo.visible = "", False
        self.bloco_aviso.visible = False
        self._pintar_previa(alerta=False)
        self.saldo_negativo.value, self.saldo_negativo.visible = False, False
        self.btn_confirmar.disabled = True

    def _opcoes(self) -> None:
        cad, erro = ler_seguro(lambda: cadastros_de_movimentacao(self.repo))
        if erro:
            _informar(self.status, erro)
            return
        _preencher(self.conta, cad.contas)
        _preencher(self.meio, cad.meios_pagamento)
        faltam = [t for t, o in (("uma conta financeira", cad.contas), ("um meio de pagamento", cad.meios_pagamento))
                  if not o]
        self.vazio.value = ("Para pagar é preciso ter " + " e ".join(faltam) +
                            " ativo(a). Cadastre em Cadastros.") if faltam else ""
        self.vazio.visible = bool(faltam)
        self.btn_previa.disabled = self.btn_total.disabled = bool(faltam)

    def recarregar_opcoes(self) -> None:
        """Depois de uma alteração cadastral: o painel aberto relê as contas e os meios elegíveis."""
        if self.conteudo.visible:
            self._opcoes()
            self._limpar_previa()

    def abrir(self, item: LinhaPendenciaVisao) -> None:
        self.item = item
        self.fluxo.reiniciar()
        self.titulo.value = f"Pagar: {item.descricao} · {item.fornecedor}"
        self.contexto.value = (f"Vencimento {item.vencimento} · Valor original {item.valor_original} · "
                               f"Pago {item.total_pago_liquido} · Em aberto {item.saldo_aberto}")
        self.valor.value = item.saldo_aberto.removeprefix("R$ ")
        self.data.value = formatar_data(self._hoje())
        self.obs.value = ""
        self.status.value = ""
        self.contexto.visible = True
        self.formulario.visible = True
        self._opcoes()
        self._limpar_previa()
        self.conteudo.visible = True

    async def fechar(self, e=None) -> None:
        self.conteudo.visible = False
        self.item = None
        self.fluxo.invalidar()
        self.ao_fechar()
        self.page.update()

    # ---------------------------------------------------------------- eventos
    async def mudou(self, e) -> None:
        self._limpar_previa()
        self.page.update()

    async def mudou_confirmacao(self, e) -> None:
        r = self.fluxo.resumo
        self.btn_confirmar.disabled = not (self.fluxo.tem_previa and r is not None
                                           and (not r.exige_confirmacao or self.saldo_negativo.value is True))
        self.page.update()

    async def preencher_saldo_total(self, e) -> None:
        if self.item is not None:
            self.valor.value = self.item.saldo_aberto.removeprefix("R$ ")
            self._limpar_previa()
        self.page.update()

    async def gerar_previa(self, e) -> None:
        if self.item is None:
            return
        d = self.fluxo.solicitar_previa(
            obrigacao_id=self.item.obrigacao_id, conta_id=self.conta.value, meio_id=self.meio.value,
            data=self.data.value or "", valor=self.valor.value or "", observacao=self.obs.value or "")
        _informar(self.status, d)
        r = self.fluxo.resumo
        if d.ok and r is not None:
            if r.aviso:                                  # o aviso de saldo negativo aparece uma vez só, em destaque abaixo
                self.status.value = ""
            self.previa.value = (f"Pagar {r.valor} em {r.data}. " + ("Este pagamento quita a obrigação." if r.quita
                                                                  else "Pagamento parcial: o restante continua em aberto."))
            celulas = [("Valor original", r.valor_original), ("Já pago", r.ja_pago), ("Em aberto", r.saldo_aberto),
                       ("Saldo da conta hoje", r.saldo_real_hoje), ("Saldo projetado hoje", r.saldo_projetado_hoje)]
            if r.saldo_projetado_na_data != r.saldo_projetado_hoje:            # só quando a data muda a projeção (valores do serviço)
                celulas.append((f"Saldo projetado em {r.data}", r.saldo_projetado_na_data))
            self.previa_valores.controls = [rotulo_valor(rot, val, col={"xs": 6, "md": 4}) for rot, val in celulas]
            self.previa_valores.visible = True
            self.aviso_saldo.value, self.aviso_saldo.visible = r.aviso or "", bool(r.aviso)
            self.bloco_aviso.visible = bool(r.aviso)
            self._pintar_previa(alerta=bool(r.aviso))
            self.saldo_negativo.visible = r.exige_confirmacao
            self.saldo_negativo.value = False
            self.btn_confirmar.disabled = r.exige_confirmacao
        else:
            self._limpar_previa()
            if d.previa_obsoleta or d.recarregar:
                self.ao_gravar()
        self.page.update()

    async def confirmar(self, e) -> None:
        d = self.fluxo.confirmar(confirmou_saldo_negativo=self.saldo_negativo.value is True)
        _informar(self.status, d)
        if d.ok:
            self.formulario.visible = False            # sucesso: só a mensagem e "Fechar"
            self.contexto.visible = False              # o contexto era o de antes do pagamento; a linha da obrigação já mostra o novo
            self.ao_gravar()
        else:
            if d.previa_obsoleta:
                self._limpar_previa()
            if d.previa_obsoleta or d.recarregar:
                self.ao_gravar()
        self.page.update()
