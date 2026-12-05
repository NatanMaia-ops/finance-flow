"""Painel de gestão de pagamentos e obrigações (FIN-03): estornar, corrigir, editar e cancelar, com prévia e confirmação.

Sem SQL, sem cálculo e sem regra de dinheiro: tudo passa por ``interface/gestao.py`` (e, por ele, pelos serviços), que converte o
que foi digitado, traduz as recusas e devolve os valores da prévia. Um painel fica recolhido até ser pedido pela linha do
registro; abrir outro fecha o anterior (nunca dois formulários abertos). Depois de gravar, ``ao_gravar`` pede às consultas que
releiam o banco: nada é atualizado "no olho". Uma instância serve Pendências (obrigação: detalhes, editar, cancelar) e outra o
Histórico de pagamentos (estornar, corrigir).
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .componentes import PESO_SEMIBOLD, rotulo_valor
from .interface import tema, tokens
from .interface.formatacao import formatar_data, formatar_reais
from .interface.gestao import (ANULACOES, ANULAR_FORNECEDOR, ANULAR_FUNCIONARIO, CANCELAR_OBRIGACAO, CORRIGIR_FORNECEDOR,
                               CORRIGIR_FUNCIONARIO, DO_FUNCIONARIO, EDITAR_OBRIGACAO, ESTORNAR_FORNECEDOR,
                               ESTORNAR_FUNCIONARIO, EXPLICACAO_ANULACAO, EXPLICACAO_CORRECAO, EXPLICACAO_ESTORNO,
                               EXPLICACAO_RETIFICACAO, LIMITE_FUNCIONARIO, RETIFICACOES, RETIFICAR_FORNECEDOR,
                               RETIFICAR_FUNCIONARIO, ContextoObrigacao, ContextoPagamento, FluxoGestao,
                               contexto_de_obrigacao, contexto_de_pagamento)
from .interface.mensagens import ler_seguro
from .interface.movimentacoes import cadastros_de_movimentacao
from .navegacao import estilo_primario
from .tela_financeiro import COL_INTEIRA, COL_METADE, _campo_largo
from .tela_movimentacoes import _campo, _divisor, _dropdown, _grupo, _informar, _preencher

DETALHES = "detalhes"
TITULOS = {
    ESTORNAR_FORNECEDOR: "Estornar pagamento", ESTORNAR_FUNCIONARIO: "Estornar pagamento",
    CORRIGIR_FORNECEDOR: "Corrigir pagamento", CORRIGIR_FUNCIONARIO: "Corrigir pagamento",
    EDITAR_OBRIGACAO: "Editar obrigação", CANCELAR_OBRIGACAO: "Cancelar obrigação", DETALHES: "Detalhes da obrigação",
    ANULAR_FORNECEDOR: "Anular pagamento lançado por engano", ANULAR_FUNCIONARIO: "Anular pagamento lançado por engano",
    RETIFICAR_FORNECEDOR: "Retificar pagamento", RETIFICAR_FUNCIONARIO: "Retificar pagamento",
}
AJUDA = {
    ESTORNAR_FORNECEDOR: EXPLICACAO_ESTORNO, ESTORNAR_FUNCIONARIO: EXPLICACAO_ESTORNO,
    CORRIGIR_FORNECEDOR: EXPLICACAO_CORRECAO, CORRIGIR_FUNCIONARIO: EXPLICACAO_CORRECAO,
    ANULAR_FORNECEDOR: EXPLICACAO_ANULACAO, ANULAR_FUNCIONARIO: EXPLICACAO_ANULACAO,
    RETIFICAR_FORNECEDOR: EXPLICACAO_RETIFICACAO, RETIFICAR_FUNCIONARIO: EXPLICACAO_RETIFICACAO + " " + LIMITE_FUNCIONARIO,
    EDITAR_OBRIGACAO: "Muda o cadastro da obrigação. Os pagamentos não são alterados. O valor e o fornecedor só mudam "
                      "enquanto não houve pagamento.",
    CANCELAR_OBRIGACAO: "Cancelar deixa a obrigação sem saldo em aberto. Se houver pagamentos, eles são estornados na "
                        "mesma data, e isso exige a sua confirmação.",
}
_DATA = {ESTORNAR_FORNECEDOR, ESTORNAR_FUNCIONARIO, CORRIGIR_FORNECEDOR, CORRIGIR_FUNCIONARIO, CANCELAR_OBRIGACAO,
         *RETIFICACOES}
_MOTIVO = _DATA | set(ANULACOES)          # anulação: só motivo; a data é a do próprio pagamento, definida pelo serviço
_CORRECAO = {CORRIGIR_FORNECEDOR, CORRIGIR_FUNCIONARIO, *RETIFICACOES}


class PainelGestao:
    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_gravar: Callable[[], None],
                 ao_fechar: Callable[[], None]):
        self.page, self.repo, self._hoje, self.ao_gravar, self.ao_fechar = page, repo, hoje, ao_gravar, ao_fechar
        self.fluxo = FluxoGestao(repo, hoje=hoje)
        self.modo: str | None = None
        self.pagamento: ContextoPagamento | None = None
        self.obrigacao: ContextoObrigacao | None = None
        self.titulo = ft.Text(size=16, weight=ft.FontWeight.BOLD, color=tema.TEXTO)
        self.contexto = ft.Text(size=13, color=tema.SECUNDARIO)
        self.ajuda = ft.Text(size=13, color=tema.SECUNDARIO)
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.data = _campo("Data (dd/mm/aaaa)", on_change=self.mudou)
        self.motivo = _campo("Motivo", COL_INTEIRA, on_change=self.mudou)
        self.valor = _campo("Valor (R$)", on_change=self.mudou)
        self.valor_ob = _campo("Valor (R$)", on_change=self.mudou)
        self.categoria_func = _dropdown("Categoria", self.mudou)
        self.conta = _dropdown("Conta financeira", self.mudou)
        self.meio = _dropdown("Meio de pagamento", self.mudou)
        self.obs = _campo("Observação (opcional)", COL_INTEIRA, on_change=self.mudou)
        self.descricao = _campo("Descrição", COL_INTEIRA, on_change=self.mudou)
        self.vencimento = _campo("Vencimento (dd/mm/aaaa)", on_change=self.mudou)
        self.fornecedor = _dropdown("Fornecedor", self.mudou)
        self.categoria = _dropdown("Categoria", self.mudou)
        self.nota_bloqueio = ft.Text(color=tema.SECUNDARIO, size=13, visible=False)
        self.detalhes = ft.Column([], spacing=tokens.ESPACO_XS, visible=False)
        self.grupo_data_motivo = _grupo("Quando e por quê", [self.data, self.motivo])
        self.grupo_pagamento = _grupo("Dados do pagamento corrigido", [
            self.valor, _campo_largo(self.conta, COL_METADE), _campo_largo(self.meio, COL_METADE),
            _campo_largo(self.categoria_func, COL_METADE), self.obs])
        self.grupo_obrigacao = _grupo("Dados da obrigação", [
            self.descricao, self.vencimento, self.valor_ob, _campo_largo(self.fornecedor, COL_METADE),
            _campo_largo(self.categoria, COL_METADE)])
        self.previa = ft.Text(color=tema.TEXTO, weight=PESO_SEMIBOLD)
        self.previa_valores = ft.ResponsiveRow([], spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, visible=False)
        self.aviso = ft.Text(color=tema.ALERTA, weight=ft.FontWeight.BOLD, visible=False, expand=True)
        self.bloco_aviso = ft.Row([ft.Icon(ft.Icons.WARNING_AMBER, color=tema.ALERTA, size=tokens.ICONE_NAVEGACAO), self.aviso],
                                  spacing=tokens.ESPACO_S, visible=False)
        self.confirma = ft.Checkbox(label="", value=False, visible=False, on_change=self.mudou_confirmacao)
        self.btn_previa = ft.Button("Ver prévia", on_click=self.gerar_previa, style=estilo_primario())
        self.btn_confirmar = ft.Button("Confirmar", on_click=self.confirmar, style=estilo_primario(), disabled=True)
        self.btn_fechar = ft.OutlinedButton("Fechar", on_click=self.fechar)
        self.bloco_previa = ft.Container(
            content=ft.Column([ft.Text("Prévia financeira", size=tokens.TAM_TEXTO, weight=PESO_SEMIBOLD, color=tema.MARROM),
                               self.previa, self.previa_valores, self.bloco_aviso], spacing=tokens.ESPACO_S),
            padding=tokens.PADDING_CARTAO_INTERNO, bgcolor=tema.BRANCO, border=ft.Border.all(1, tema.BORDA),
            border_radius=tokens.RAIO_CARTAO)
        self.formulario = ft.Column([
            self.grupo_data_motivo, self.grupo_pagamento, self.grupo_obrigacao, self.nota_bloqueio,
            ft.Row([self.btn_previa], wrap=True), self.bloco_previa, self.confirma, ft.Row([self.btn_confirmar], wrap=True),
        ], spacing=tokens.ESPACO_M)
        self.conteudo = ft.Container(
            content=ft.Column([self.titulo, self.contexto, self.ajuda, _divisor(), self.detalhes, self.formulario,
                               self.status, ft.Row([self.btn_fechar])], spacing=tokens.ESPACO_M),
            padding=tokens.PADDING_PAINEL, bgcolor=tema.SUPERFICIE, border_radius=tokens.RAIO_CARTAO,
            border=ft.Border.all(2, tema.DOURADO), visible=False)

    # ---------------------------------------------------------------- estado
    @property
    def aberto(self) -> bool:
        return self.conteudo.visible

    def _limpar_previa(self) -> None:
        self.fluxo.invalidar()
        self.previa.value = "Confira os dados e veja a prévia antes de confirmar."
        self.previa_valores.controls, self.previa_valores.visible = [], False
        self.aviso.value, self.aviso.visible, self.bloco_aviso.visible = "", False, False
        self.bloco_previa.bgcolor = tema.BRANCO
        self.bloco_previa.border = ft.Border.all(1, tema.BORDA)
        self.confirma.value, self.confirma.visible = False, False
        self.btn_confirmar.disabled = True

    def _opcoes_pagamento(self) -> None:
        cad, erro = ler_seguro(lambda: cadastros_de_movimentacao(self.repo))
        if erro:
            _informar(self.status, erro)
            return
        _preencher(self.conta, cad.contas)
        _preencher(self.meio, cad.meios_pagamento)
        _preencher(self.categoria_func, cad.categorias)

    def _preparar(self, modo: str, titulo: str, contexto: str) -> None:
        self.modo = modo
        self.valor_ob.disabled = self.fornecedor.disabled = False
        self.categoria_func.visible = True
        self.fluxo.reiniciar()
        self.titulo.value, self.contexto.value, self.ajuda.value = titulo, contexto, AJUDA.get(modo, "")
        self.status.value = ""
        self.detalhes.visible = modo == DETALHES
        self.grupo_data_motivo.visible = modo in _MOTIVO
        self.data.visible = modo in _DATA
        self.data.label = "Data corrigida (dd/mm/aaaa)" if modo in RETIFICACOES else "Data (dd/mm/aaaa)"
        self.grupo_pagamento.visible = modo in _CORRECAO
        self.grupo_obrigacao.visible = modo == EDITAR_OBRIGACAO
        self.formulario.visible = modo != DETALHES
        self.nota_bloqueio.visible = False
        self.data.value, self.motivo.value = formatar_data(self._hoje()), ""

    # ---------------------------------------------------------------- abertura
    def abrir_pagamento(self, pagamento_id: str, modo: str, descricao: str) -> None:
        ctx, erro = ler_seguro(lambda: contexto_de_pagamento(self.repo, pagamento_id))
        self.pagamento, self.obrigacao = ctx, None
        if erro:
            modo = ESTORNAR_FORNECEDOR
        else:
            modo = DO_FUNCIONARIO[modo] if ctx.funcionario else modo
        self._preparar(modo, f"{TITULOS[modo]}: {descricao}", "")
        if erro:
            _informar(self.status, erro)
            self.formulario.visible = False
        else:
            self.contexto.value = (f"Registro original: pagamento de {formatar_reais(ctx.valor_centavos)} em "
                                   f"{formatar_data(ctx.data)}.")
            if modo in RETIFICACOES:
                self.data.value = formatar_data(ctx.data)        # parte da data original; o operador digita a corrigida
            if modo in _CORRECAO:
                self._opcoes_pagamento()
                self.conta.value, self.meio.value, self.categoria_func.value = ctx.conta_id, ctx.meio_id, ctx.categoria_id
                self.categoria_func.visible = ctx.funcionario
                self.valor.value = formatar_reais(ctx.valor_centavos).removeprefix("R$ ")
                self.obs.value = ctx.observacao
        self._limpar_previa()
        self.conteudo.visible = True

    def abrir_obrigacao(self, obrigacao_id: str, modo: str, descricao: str) -> None:
        ctx, erro = ler_seguro(lambda: contexto_de_obrigacao(self.repo, obrigacao_id))
        self.obrigacao, self.pagamento = ctx, None
        self._preparar(modo, f"{TITULOS[modo]}: {descricao}", "")
        if erro:
            _informar(self.status, erro)
            self.formulario.visible = self.detalhes.visible = False
        else:
            self.contexto.value = (f"Valor {formatar_reais(ctx.valor_centavos)} · vencimento {formatar_data(ctx.vencimento)}"
                                   + (" · cancelada" if ctx.cancelada else ""))
            if modo == DETALHES:
                self.detalhes.controls = ([ft.Text("Pagamentos desta obrigação", weight=PESO_SEMIBOLD, color=tema.MARROM)] + (
                    [ft.Text(f"{p.data} · {p.valor} · {p.conta} · {p.meio} · {p.situacao}", color=tema.TEXTO)
                     for p in ctx.pagamentos] or [ft.Text("Nenhum pagamento registrado.", color=tema.SECUNDARIO)]))
            elif modo == EDITAR_OBRIGACAO:
                self.descricao.value = ctx.descricao
                self.vencimento.value = formatar_data(ctx.vencimento)
                self.valor_ob.value = formatar_reais(ctx.valor_centavos).removeprefix("R$ ")
                self.fornecedor.options = [ft.dropdown.Option(key=i, text=n) for i, n in ctx.opcoes_fornecedor]
                self.categoria.options = [ft.dropdown.Option(key=i, text=n) for i, n in ctx.opcoes_categoria]
                self.fornecedor.value, self.categoria.value = ctx.fornecedor_id, ctx.categoria_id
                bloqueado = ctx.tem_pagamentos
                self.valor_ob.disabled = self.fornecedor.disabled = bloqueado
                self.nota_bloqueio.value = ("Esta obrigação já teve pagamentos: o valor e o fornecedor não podem mudar."
                                            if bloqueado else "")
                self.nota_bloqueio.visible = bloqueado
        self._limpar_previa()
        self.conteudo.visible = True

    async def fechar(self, e=None) -> None:
        self.conteudo.visible = False
        self.modo = self.pagamento = self.obrigacao = None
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
                                           and (not r.exige_confirmacao or self.confirma.value is True))
        self.page.update()

    def _campos(self) -> dict:
        c: dict = {"data": self.data.value or "", "motivo": self.motivo.value or ""}
        if self.pagamento is not None:
            c.update(pagamento_id=self.pagamento.pagamento_id, funcionario_id=self.pagamento.funcionario_id,
                     conta_id=self.conta.value, meio_id=self.meio.value, categoria_id=self.categoria_func.value,
                     valor=self.valor.value or "", observacao=self.obs.value or "")
        if self.obrigacao is not None:
            c.update(obrigacao_id=self.obrigacao.obrigacao_id, descricao=self.descricao.value or "",
                     vencimento=self.vencimento.value or "", categoria_id=self.categoria.value,
                     fornecedor_id=self.fornecedor.value, valor=self.valor_ob.value or "")
        return c

    async def gerar_previa(self, e) -> None:
        if self.modo is None:
            return
        faltam = [rot for rot, v in (("a conta", self.conta.value), ("o meio de pagamento", self.meio.value))
                  if self.modo in _CORRECAO and not v]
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
                self.ao_gravar()
        self.page.update()

    async def confirmar(self, e) -> None:
        d = self.fluxo.confirmar(confirmou=self.confirma.value is True)
        _informar(self.status, d)
        if d.ok:
            self.formulario.visible = False                      # sucesso: só a mensagem e "Fechar"
            self.ajuda.value = ""
            self.ao_gravar()
        else:
            if d.previa_obsoleta:
                self._limpar_previa()
            if d.previa_obsoleta or d.recarregar:
                self.ao_gravar()
        self.page.update()
