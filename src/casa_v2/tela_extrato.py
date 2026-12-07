"""Painel do extrato individual da conta (FIN-01B), aberto em Cadastros > Contas financeiras > "Ver extrato".

Sem SQL, sem cálculo e sem regra de dinheiro: tudo vem de ``AdaptadorConsultasFinanceiras.consultar_extrato`` (uma leitura do Ledger por
consulta, que o serviço já conferiu contra ``calc.saldo_real``). Trocar de página só fatia a lista já lida; o Ledger só é relido ao
abrir, ao aplicar ou limpar o período e quando Cadastros é recarregado. Somente leitura: sem edição, exclusão nem exportação. Exceção (RC-05): cada linha de entrada, pagamento ou transferência ainda
validos oferece "Corrigir", que só leva ao fluxo de retificação que já existe em Movimentações; este painel não corrige nada.
"""
from __future__ import annotations

from datetime import date
from typing import Awaitable, Callable

import flet as ft

from .componentes import cartao_interno, estilo_secundario, painel, selo, PESO_SEMIBOLD
from .interface import tema, tokens
from .interface.consultas import AdaptadorConsultasFinanceiras, ExtratoVisao, LinhaExtratoVisao
from .interface.mensagens import ler_seguro
from .navegacao import estilo_primario
from .paginacao import Paginador
from .tela_financeiro import _bloco_metrica, _grade_de_cartoes

COL_PERIODO = {"xs": 12, "md": 6}
VAZIO_SEM_MOVIMENTO = "Nenhuma movimentação nesta conta."
VAZIO_NO_PERIODO = "Nenhuma movimentação no período escolhido."
AVISO_MESMA_DATA = ("Movimentações da mesma data aparecem em ordem fixa (entradas antes de saídas) e não indicam a ordem em que "
                    "ocorreram. O saldo de cada linha é o acumulado nessa ordem; o saldo exato é o do fim do dia.")


def _cor_saldo(texto: str) -> str:
    return tema.ALERTA if texto.startswith("-") else tema.TEXTO


def _linha(item: LinhaExtratoVisao, ao_corrigir: Callable[[str, str, str], Awaitable] | None = None) -> ft.Container:
    """Uma movimentação. O sentido é dito em texto ("Entrada"/"Saída"), com ícone e cor só como reforço."""
    if item.informativa:
        marca = selo(item.tipo, ft.Icons.INFO_OUTLINE, cor=tema.SECUNDARIO, fundo=tema.HOVER)
    elif item.entrada:
        marca = selo(item.tipo, ft.Icons.ARROW_DOWNWARD, cor=tema.SUCESSO, fundo=tema.SUPERFICIE_SUCESSO)
    else:
        marca = selo(item.tipo, ft.Icons.ARROW_UPWARD, cor=tema.ALERTA, fundo=tema.SUPERFICIE_ALERTA)
    esquerda = [ft.Row([marca, ft.Text(item.data, color=tema.SECUNDARIO)], wrap=True, spacing=tokens.ESPACO_S,
                       run_spacing=tokens.ESPACO_XS)]
    if item.descricao:
        esquerda.append(ft.Text(item.descricao, color=tema.TEXTO))
    if item.nota:
        esquerda.append(ft.Text(item.nota, size=tokens.TAM_AUXILIAR + 1, color=tema.SECUNDARIO))
    direita = []
    if item.entrada:
        direita.append(ft.Text(f"Entrada {item.entrada}", weight=PESO_SEMIBOLD, color=tema.SUCESSO, text_align=ft.TextAlign.RIGHT))
    if item.saida:
        direita.append(ft.Text(f"Saída {item.saida}", weight=PESO_SEMIBOLD, color=tema.ALERTA, text_align=ft.TextAlign.RIGHT))
    direita.append(ft.Text(f"Saldo acumulado {item.saldo}", size=13, color=_cor_saldo(item.saldo), text_align=ft.TextAlign.RIGHT))
    if item.acao and item.origem_id and ao_corrigir is not None:
        resumo = " · ".join(t for t in (item.descricao, item.entrada or item.saida) if t)

        async def corrigir(e, acao=item.acao, origem=item.origem_id):
            await ao_corrigir(acao, origem, resumo)
        direita.append(ft.OutlinedButton("Corrigir", icon=ft.Icons.EDIT, style=estilo_secundario(), on_click=corrigir,
                                         tooltip="Dado errado: abre a retificação deste lançamento, com prévia e confirmação"))
    return cartao_interno(ft.ResponsiveRow([
        ft.Column(esquerda, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
        ft.Column(direita, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 4}, horizontal_alignment=ft.CrossAxisAlignment.END),
    ], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S), borda=ft.Border.all(1, tema.BORDA))


class PainelExtrato:
    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today,
                 ao_corrigir: Callable[[str, str, str], Awaitable] | None = None):
        self.page = page
        self.ao_corrigir = ao_corrigir          # RC-05: (acao, origem_id, resumo); sem ele o extrato é só consulta
        self.consultas = AdaptadorConsultasFinanceiras(repo, hoje=hoje)
        self.conta_id: str | None = None
        self.aberto = False
        self.extrato: ExtratoVisao | None = None
        self.titulo = ft.Text("", size=tokens.TAM_TITULO_COMPONENTE, weight=PESO_SEMIBOLD, color=tema.TEXTO)
        self.identificacao = ft.Text("", color=tema.SECUNDARIO)
        self.filtro_inicio = ft.TextField(label="De (dd/mm/aaaa)", col=COL_PERIODO)
        self.filtro_fim = ft.TextField(label="Até (dd/mm/aaaa)", col=COL_PERIODO)
        self.btn_aplicar = ft.Button("Aplicar período", on_click=self.aplicar, style=estilo_primario())
        self.btn_limpar = ft.OutlinedButton("Limpar período", on_click=self.limpar, style=estilo_secundario())
        self.btn_fechar = ft.OutlinedButton("Fechar extrato", on_click=self.fechar, style=estilo_secundario())
        self.status = ft.Text(color=tema.ALERTA, weight=ft.FontWeight.W_500, visible=False)
        self.periodo = ft.Text("", color=tema.SECUNDARIO)
        self.resumo = ft.Column(spacing=tokens.ESPACO_S)
        self.aviso_cheques = ft.Text("", color=tema.SECUNDARIO, visible=False)
        self.vazio = ft.Text("", color=tema.SECUNDARIO, visible=False)
        self.aviso_ordem = ft.Text(AVISO_MESMA_DATA, size=tokens.TAM_AUXILIAR + 1, color=tema.SECUNDARIO, visible=False)
        self.lista = ft.Column(spacing=tokens.ESPACO_S)
        self.paginador = Paginador(self._mudou_pagina)
        self.container: ft.Container | None = None

    # ------------------------------------------------------------------ construção
    def construir(self) -> ft.Container:
        self.container = painel("Extrato da conta", [
            self.titulo, self.identificacao,
            ft.ResponsiveRow([self.filtro_inicio, self.filtro_fim], spacing=12, run_spacing=12),
            ft.Row([self.btn_aplicar, self.btn_limpar, self.btn_fechar], wrap=True, spacing=tokens.ESPACO_S),
            self.status, self.periodo, self.resumo, self.aviso_cheques, self.vazio, self.aviso_ordem,
            self.paginador.barras[0], self.lista, self.paginador.barras[1],
        ], "Somente consulta. Os saldos são conferidos com o saldo da conta antes de serem exibidos.")
        self.container.visible = self.aberto
        return self.container

    # ------------------------------------------------------------------ ações
    async def abrir(self, conta_id: str) -> None:
        if conta_id != self.conta_id:
            self.filtro_inicio.value = self.filtro_fim.value = ""
            self.paginador.reiniciar()
        self.conta_id, self.aberto = conta_id, True
        self.consultar()
        if self.container is not None:
            self.container.visible = True
        self.page.update()

    async def aplicar(self, e) -> None:
        self.paginador.reiniciar()
        self.consultar()
        self.page.update()

    async def limpar(self, e) -> None:
        self.filtro_inicio.value = self.filtro_fim.value = ""
        self.paginador.reiniciar()
        self.consultar()
        self.page.update()

    async def fechar(self, e) -> None:
        self.aberto = False
        if self.container is not None:
            self.container.visible = False
        self.page.update()

    async def _mudou_pagina(self) -> None:
        self._desenhar_pagina()
        self.page.update()

    def atualizar(self) -> None:
        """Relê o extrato aberto (Cadastros foi recarregado: nome, situação ou movimentações podem ter mudado)."""
        if self.aberto and self.conta_id:
            self.consultar()

    # ------------------------------------------------------------------ leitura e desenho
    def consultar(self) -> None:
        visao, erro = ler_seguro(lambda: self.consultas.consultar_extrato(
            self.conta_id, data_inicio=self.filtro_inicio.value or "", data_fim=self.filtro_fim.value or ""))
        if erro:
            self.extrato = None
            self.status.value, self.status.visible = f"Não foi possível exibir o extrato: {erro.mensagem}", True
            self.aviso_ordem.visible = False
            for controle in (self.periodo, self.aviso_cheques, self.vazio):
                controle.value, controle.visible = "", False
            self.titulo.value = self.identificacao.value = ""
            self.resumo.controls = []
            self.lista.controls = []
            self.paginador.esvaziar()
            return
        self.extrato = visao
        self.status.value, self.status.visible = "", False
        self.titulo.value = visao.nome
        self.identificacao.value = (f"Conta {visao.tipo_conta.lower()} · {visao.situacao} · aberta em {visao.data_abertura} "
                                    f"com saldo inicial {visao.saldo_abertura}")
        self.periodo.value = f"Período: {visao.periodo}" + ("" if visao.com_filtro else " (todo o histórico até hoje)")
        self.periodo.visible = True
        largura = getattr(self.page, "width", None)
        por_linha = 3 if isinstance(largura, (int, float)) and largura >= 1000 else 2
        self.resumo.controls = _grade_de_cartoes([
            _bloco_metrica(visao.rotulo_saldo_anterior, visao.saldo_anterior, "no início do período",
                           cor_valor=_cor_saldo(visao.saldo_anterior)),
            _bloco_metrica("Entradas no período", visao.total_entradas, "soma das entradas", cor_valor=tema.SUCESSO),
            _bloco_metrica("Saídas no período", visao.total_saidas, "soma das saídas", cor_valor=tema.ALERTA),
            _bloco_metrica("Saldo ao final do período", visao.saldo_final, visao.periodo.split(" a ")[1],
                           cor_valor=_cor_saldo(visao.saldo_final)),
            _bloco_metrica("Saldo atual", visao.saldo_atual, f"em {visao.referencia}", cor_valor=_cor_saldo(visao.saldo_atual)),
        ], largura, por_linha=por_linha)
        self.aviso_cheques.value = (f"Cheques emitidos e ainda não compensados: {visao.cheques_a_compensar}. "
                                    "Não entram no saldo até a compensação." if visao.cheques_a_compensar else "")
        self.aviso_cheques.visible = bool(visao.cheques_a_compensar)
        datas = [l.data for l in visao.linhas if not l.informativa]
        self.aviso_ordem.visible = len(datas) != len(set(datas))       # só quando há mais de uma movimentação na mesma data
        self.paginador.definir_total(len(visao.linhas))
        self._desenhar_pagina()

    def _desenhar_pagina(self) -> None:
        visao = self.extrato
        itens = self.paginador.fatia(visao.linhas) if visao else ()
        self.lista.controls = [_linha(i, self.ao_corrigir) for i in itens]
        vazio = visao is not None and not visao.linhas
        self.vazio.value = (VAZIO_NO_PERIODO if visao is not None and visao.com_filtro else VAZIO_SEM_MOVIMENTO) if vazio else ""
        self.vazio.visible = vazio
