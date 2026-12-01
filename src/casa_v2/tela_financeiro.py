"""Tela Flet centralizada de Pendências e Pagamentos — consultas financeiras do DEV-01C2.

Oferece navegação interna entre:
1. Pendências (obrigações de fornecedores com filtros por fornecedor, período, janela e situação).
2. Posição Financeira (por conta e consolidada, distinguindo saldo bancário real, cheques a compensar e disponível operacional).
3. Histórico (unificado de pagamentos a fornecedores e avulsos a funcionários, com estornos e eventos de cheque).

Sem SQL, sem cálculos financeiros e sem regras de negócio: toda leitura passa por ``AdaptadorConsultasFinanceiras`` e
``ler_seguro``. Não inclui botões de pagamento, cancelamento ou estorno nesta etapa (somente consulta).
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .interface import tema, tokens
from .interface.consultas import (
    CHAVE_TODOS,
    JANELA_TODAS,
    OPCOES_JANELA,
    OPCOES_SITUACAO_PENDENCIA,
    OPCOES_TIPO_BENEFICIARIO,
    SITUACAO_TODAS,
    TIPO_BENEFICIARIO_TODOS,
    AdaptadorConsultasFinanceiras,
    LinhaHistoricoPagamentoVisao,
    LinhaPendenciaVisao,
    OpcaoFiltro,
    PosicaoContaVisao,
    PosicaoFinanceiraVisao,
)
from .componentes import aba, cartao_interno, marcar_aba, titulo_pagina
from .interface.mensagens import ler_seguro
from .navegacao import (
    EstruturaNavegacao,
    ItemNavegacao,
    MODULO_PENDENCIAS,
    configurar_pagina,
    estilo_primario,
    painel,
)

SECOES_METADATA = (
    ("Pendências", "Consulte e filtre as obrigações de fornecedores por janela de vencimento, período e situação."),
    ("Posição Financeira", "Acompanhe os saldos reais por conta, cheques emitidos a compensar e o disponível operacional consolidado."),
    (
        "Histórico",
        "O período filtra a data do pagamento e a data da entrada. A situação exibida representa o estado atual do "
        "livro financeiro (incluindo estornos e eventos posteriores de cheques) e não se altera pela data de "
        "referência do Início e das Pendências.",
    ),
)


# Seções de registro da área Movimentações (M3.2): índices 3 e 4, sem aba própria quando a tela roda isolada.
SECAO_ENTRADA, SECAO_OBRIGACAO = 3, 4
METADATA_SECOES = {
    **dict(enumerate(SECOES_METADATA)),
    SECAO_ENTRADA: (
        "Registrar entrada",
        "Registre o dinheiro que entrou em uma conta. O saldo sobe na data informada.",
    ),
    SECAO_OBRIGACAO: (
        "Registrar obrigação",
        "Registre uma conta a pagar de fornecedor. Isto não é um pagamento: nenhum saldo muda até pagar.",
    ),
}


# Larguras da janela (px) que decidem quantos cartões ficam lado a lado. A altura nunca é fixa: cada linha usa
# ``intrinsic_height`` e estica os cartões até o mais alto, de modo que nada é cortado em larguras menores.
LARGURA_CARTOES_EM_LINHA = 1100
LARGURA_CARTOES_EM_PARES = 576
RESPIRO_CARTOES = 12


def _bloco_metrica(titulo: str, valor: str, detalhe: str, *, cor_valor: str = tema.TEXTO,
                   destaque: bool = False) -> ft.Container:
    return ft.Container(
        content=ft.Column([
            ft.Text(titulo, size=13, color=tema.DOURADO if destaque else tema.SECUNDARIO, weight=ft.FontWeight.W_500),
            ft.Text(valor, size=tokens.TAM_SALDO_CONSOLIDADO if destaque else 20, weight=ft.FontWeight.BOLD,
                    color=tema.BRANCO if destaque else cor_valor),
            ft.Text(detalhe, size=12, color=tema.BRANCO if destaque else tema.SECUNDARIO),
        ], spacing=4),
        padding=14,
        bgcolor=tema.MARROM if destaque else tema.SUPERFICIE,
        border_radius=tokens.RAIO_CARTAO,
        border=ft.Border.all(2, tema.DOURADO) if destaque else None,
        expand=1,
    )


def _cartao_conta(conta: PosicaoContaVisao) -> ft.Container:
    """Cartão de uma conta: nome, tipo, saldo real (do serviço, sem cálculo aqui), situação e saldo negativo em texto."""
    negativo = conta.saldo_real_centavos < 0
    rotulo_saldo = "Saldo real (negativo)" if negativo else "Saldo real"
    corpo = [
        ft.Text(conta.nome, size=16, weight=ft.FontWeight.BOLD, color=tema.TEXTO),
        ft.Row([ft.Icon(ft.Icons.ACCOUNT_BALANCE if conta.natureza_conta.casefold() == "banco" else ft.Icons.POINT_OF_SALE,
                        color=tema.MARROM, size=20),
                ft.Text(f"Tipo: {conta.natureza_conta}", size=13, color=tema.SECUNDARIO),
                ft.Text("Ativa" if conta.ativo else "Inativa", size=12, color=tema.SECUNDARIO)], wrap=True, spacing=8),
        ft.Text(rotulo_saldo, size=12, color=tema.ALERTA if negativo else tema.SECUNDARIO, weight=ft.FontWeight.W_500),
        ft.Text(conta.saldo_real, size=tokens.TAM_SALDO_INDIVIDUAL, weight=ft.FontWeight.BOLD, color=tema.ALERTA if negativo else tema.TEXTO),
    ]
    if conta.cheques_a_compensar_centavos > 0:
        corpo.append(ft.Text(f"Cheques a compensar: {conta.cheques_a_compensar} · Saldo após cheques: "
                             f"{conta.saldo_apos_cheques}", size=12, color=tema.SECUNDARIO))
    if not conta.ativo:
        corpo.append(ft.Text("Conta inativa: não recebe novos lançamentos; o saldo continua valendo.", size=12,
                             color=tema.SECUNDARIO, italic=True))
    return cartao_interno(
        ft.Column(corpo, spacing=4),
        padding=14,
        fundo=tema.SUPERFICIE if conta.ativo else tema.BORDA,
        borda=ft.Border.all(2, tema.ALERTA) if negativo else ft.Border.all(1, tema.BORDA if conta.ativo else tema.SECUNDARIO),
        expand=1,
    )


def _colunas_de_cartoes(quantidade: int, largura) -> int:
    largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
    if not largura_valida or largura >= LARGURA_CARTOES_EM_LINHA:
        return max(1, quantidade)
    if largura >= LARGURA_CARTOES_EM_PARES:
        return quantidade if quantidade <= 3 else 2
    return 1


def _colunas_de_contas(largura) -> int:
    """Cartões de conta: no máximo 3 por linha (a quantidade de contas não muda a largura de cada cartão)."""
    largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
    if not largura_valida or largura >= LARGURA_CARTOES_EM_LINHA:
        return 3
    return 2 if largura >= LARGURA_CARTOES_EM_PARES else 1


def _grade_de_cartoes(cartoes: list[ft.Container], largura, por_linha: int | None = None) -> list[ft.Row]:
    if not cartoes:
        return []
    por_linha = por_linha or _colunas_de_cartoes(len(cartoes), largura)
    linhas = []
    for inicio in range(0, len(cartoes), por_linha):
        grupo = list(cartoes[inicio:inicio + por_linha])
        grupo += [ft.Container(expand=1, data="preenchimento") for _ in range(por_linha - len(grupo))]
        linhas.append(ft.Row(
            grupo,
            spacing=RESPIRO_CARTOES,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH if len(grupo) > 1 else ft.CrossAxisAlignment.START,
            intrinsic_height=len(grupo) > 1,
        ))
    return linhas


COL_METADE = {"xs": 12, "lg": 6}
COL_INTEIRA = {"xs": 12}


def _campo_largo(dropdown: ft.Dropdown, col: dict) -> ft.Row:
    """Dropdown ocupando a coluna inteira.

    O ``Dropdown`` do Flet dimensiona o campo pelo texto do menu (fonte menor), não pelo valor selecionado a 16 px, e
    por isso corta o valor mais longo. Dentro de um ``Row`` com ``expand`` ele passa a ocupar toda a largura da coluna.
    (``expanded_insets`` não tem efeito no cliente Flet 1.1.2; verificado em experimento isolado.)
    """
    dropdown.expand = True
    return ft.Row([dropdown], col=col)


def _cartao_erro(texto: str) -> ft.ResponsiveRow:
    """Cartão de erro com a largura inteira da seção (um ``Text`` solto encolheria ao tamanho do texto)."""
    return ft.ResponsiveRow([
        ft.Container(
            content=ft.Text(texto, color=tema.ALERTA, weight=ft.FontWeight.W_500),
            padding=14,
            bgcolor=tema.SUPERFICIE,
            border_radius=10,
            col={"xs": 12},
        ),
    ])


def _cor_estado_pendencia(item: LinhaPendenciaVisao) -> str:
    if item.vencida:
        return tema.ALERTA
    if item.estado_codigo == "QUITADA":
        return tema.SUCESSO
    return tema.SECUNDARIO


def _cor_situacao_pagamento(item: LinhaHistoricoPagamentoVisao) -> str:
    if item.inativo_financeiro:
        return tema.ALERTA
    if item.pendente_compensacao:
        return tema.SECUNDARIO
    return tema.SUCESSO


class TelaFinanceiro:
    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today):
        self.page = page
        self.repo = repo
        self.consultas = AdaptadorConsultasFinanceiras(repo, hoje=hoje)
        self.indice_secao = 0
        self.beneficiarios_todos: tuple[OpcaoFiltro, ...] = ()

        self.titulo_secao = titulo_pagina(SECOES_METADATA[0][0])
        self.descricao_secao = ft.Text(SECOES_METADATA[0][1], color=tema.SECUNDARIO)
        self.status = ft.Text(value="", color=tema.SECUNDARIO)
        # Erro geral (aparece no topo) e erro por seção. O erro de uma seção aparece uma única vez, no cartão da própria
        # seção, e nunca contamina as outras.
        self._erro_geral: str | None = None
        self.erros_secao: list[str | None] = [None, None, None]
        self._largura = getattr(page, "width", None)
        self.aviso_escopo = ft.Text(
            "Modo de consulta centralizada: o registro de novos pagamentos de fornecedores, cancelamentos e eventos de "
            "cheque entra nos próximos incrementos.",
            size=12,
            color=tema.SECUNDARIO,
        )

        # Data de referência compartilhada entre Pendências e Posição Financeira
        self.referencia = ft.TextField(
            label="Data de referência (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
        )
        self.btn_aplicar_referencia = ft.Button(
            "Atualizar referência",
            on_click=self.aplicar_referencia,
            style=estilo_primario(),
        )
        self.btn_hoje_referencia = ft.OutlinedButton("Usar data atual", on_click=self.usar_data_atual)

        # Controles de Pendências
        self.filtro_janela = ft.Dropdown(
            label="Janela de vencimento",
            options=[ft.dropdown.Option(key=k, text=t) for k, t in OPCOES_JANELA],
            value=JANELA_TODAS,
            on_select=self.aplicar_filtros_pendencias,
        )
        self.filtro_situacao = ft.Dropdown(
            label="Situação",
            options=[ft.dropdown.Option(key=k, text=t) for k, t in OPCOES_SITUACAO_PENDENCIA],
            value=SITUACAO_TODAS,
            on_select=self.aplicar_filtros_pendencias,
        )
        self.filtro_fornecedor = ft.Dropdown(
            label="Fornecedor",
            options=[ft.dropdown.Option(key=CHAVE_TODOS, text="Todos os fornecedores")],
            value=CHAVE_TODOS,
            on_select=self.aplicar_filtros_pendencias,
        )
        self.filtro_venc_inicio = ft.TextField(
            label="Vencimento inicial (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
        )
        self.filtro_venc_fim = ft.TextField(
            label="Vencimento final (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
        )
        self.btn_filtrar_pendencias = ft.Button(
            "Aplicar filtros",
            on_click=self.aplicar_filtros_pendencias,
            style=estilo_primario(),
        )
        self.btn_limpar_pendencias = ft.OutlinedButton("Limpar filtros", on_click=self.limpar_filtros_pendencias)
        self.cartoes_resumo_pendencias: list[ft.Container] = []
        self.resumo_pendencias = ft.Column(spacing=RESPIRO_CARTOES)
        self.lista_pendencias = ft.Column(spacing=10)

        # Controles de Posição Financeira
        self.resumo_referencia_posicao = ft.Text(color=tema.SECUNDARIO)
        self.cartoes_posicao: list[ft.Container] = []
        self.cards_consolidados = ft.Column(spacing=RESPIRO_CARTOES)
        self.situacao_disponivel_texto = ft.Text(weight=ft.FontWeight.BOLD)
        self.cartoes_contas: list[ft.Container] = []
        self.lista_contas_posicao = ft.Column(spacing=RESPIRO_CARTOES)

        # Controles de Histórico Unificado
        self.filtro_tipo_beneficiario = ft.Dropdown(
            label="Tipo de beneficiário",
            options=[ft.dropdown.Option(key=k, text=t) for k, t in OPCOES_TIPO_BENEFICIARIO],
            value=TIPO_BENEFICIARIO_TODOS,
            on_select=self.mudar_tipo_beneficiario,
        )
        self.filtro_beneficiario = ft.Dropdown(
            label="Beneficiário",
            options=[ft.dropdown.Option(key=CHAVE_TODOS, text="Todos os beneficiários")],
            value=CHAVE_TODOS,
            on_select=self.aplicar_filtros_historico,
        )
        self.filtro_conta_historico = ft.Dropdown(
            label="Conta financeira",
            options=[ft.dropdown.Option(key=CHAVE_TODOS, text="Todas as contas")],
            value=CHAVE_TODOS,
            on_select=self.aplicar_filtros_historico,
        )
        self.filtro_hist_inicio = ft.TextField(
            label="Data de (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
        )
        self.filtro_hist_fim = ft.TextField(
            label="Data até (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
        )
        self.btn_filtrar_historico = ft.Button(
            "Filtrar histórico",
            on_click=self.aplicar_filtros_historico,
            style=estilo_primario(),
        )
        self.btn_limpar_historico = ft.OutlinedButton("Limpar filtros", on_click=self.limpar_filtros_historico)
        self.resumo_historico = ft.Text(color=tema.SECUNDARIO)
        self.lista_historico = ft.Column(spacing=10)

        self.resumo_entradas = ft.Text(color=tema.SECUNDARIO)
        self.lista_entradas = ft.Column(spacing=10)

        # M3.2: formulários, painel de pagamento e ação "Pagar" são ligados pela aplicação (isolada, a tela só consulta).
        self.ao_pagar: Callable[[LinhaPendenciaVisao], object] | None = None
        self.painel_pagamento: ft.Control | None = None
        self.pagamento_obrigacao_id: str | None = None
        self.formulario_entrada: ft.Control | None = None
        self.formulario_obrigacao: ft.Control | None = None
        self.bloco_inicio: ft.Control | None = None       # M3.4: preparo e atalhos, só na área Início
        self.sub_botoes: dict[int, ft.Button] = {}
        self.barra_movimentacoes = ft.Row([], wrap=True, spacing=8, run_spacing=8, visible=False)

        self.secoes: list[ft.Column] = []
        self.navegacao: list[ft.Button] = []

    def definir_movimentacoes(self, *, entrada: ft.Control, obrigacao: ft.Control, painel_pagamento: ft.Control,
                              ao_pagar: Callable[[LinhaPendenciaVisao], object]) -> None:
        """Liga os formulários de registro e o pagamento a partir de Pendências (antes de ``construir_conteudo``)."""
        self.formulario_entrada, self.formulario_obrigacao = entrada, obrigacao
        self.painel_pagamento, self.ao_pagar = painel_pagamento, ao_pagar
        self.aviso_escopo.value = ("Ainda não existem: cancelamento e estorno de obrigação e de pagamento de fornecedor, "
                                   "correção de lançamento e eventos de cheque.")

    def definir_inicio(self, bloco: ft.Control, atalhos: ft.Control | None = None) -> None:
        """Liga o bloco de preparo e atalhos do Início (antes de ``construir_conteudo``)."""
        self.bloco_inicio = bloco
        self.atalhos_inicio = atalhos

    def definir_inicio_visivel(self, visivel: bool) -> None:
        if self.bloco_inicio is not None:
            self.bloco_inicio.visible = visivel and bool(self.bloco_inicio.controls[0].visible)
        if getattr(self, 'atalhos_inicio', None) is not None:
            self.atalhos_inicio.visible = visivel

    def definir_sub_abas_visiveis(self, visivel: bool) -> None:
        self.barra_movimentacoes.visible = visivel

    def _sincronizar_status_ativo(self) -> None:
        msg = self._erro_geral or ""
        self.status.value = msg
        self.status.color = tema.ALERTA if msg else tema.SECUNDARIO

    def _definir_erro_secao(self, indice: int, mensagem: str | None) -> None:
        self.erros_secao[indice] = mensagem
        self._sincronizar_status_ativo()

    def _montar_grades(self) -> None:
        self.resumo_pendencias.controls = _grade_de_cartoes(self.cartoes_resumo_pendencias, self._largura)
        self.cards_consolidados.controls = (_grade_de_cartoes(self.cartoes_posicao[:1], self._largura, 1)
                                           + _grade_de_cartoes(self.cartoes_posicao[1:], self._largura))
        if self.cartoes_contas:               # sem cartões, a mensagem (vazio ou erro) já está nos controles e é preservada
            self.lista_contas_posicao.controls = _grade_de_cartoes(
                self.cartoes_contas, self._largura, _colunas_de_contas(self._largura))

    def ajustar_largura(self, largura=None) -> None:
        """Reorganiza os grupos de cartões para a largura atual da janela (chamado pela estrutura de navegação)."""
        self._largura = largura if largura is not None else getattr(self.page, "width", None)
        self._montar_grades()

    def informar_erro(self, desfecho) -> None:
        self._erro_geral = desfecho.mensagem
        self._sincronizar_status_ativo()

    def limpar_status(self) -> None:
        self._erro_geral = None
        self._sincronizar_status_ativo()

    def _atualizar_opcoes_beneficiario(self) -> None:
        escolhido = self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS
        filtrados = [
            b for b in self.beneficiarios_todos
            if escolhido == TIPO_BENEFICIARIO_TODOS or b.tipo_beneficiario == escolhido
        ]
        self.filtro_beneficiario.options = (
            [ft.dropdown.Option(key=CHAVE_TODOS, text="Todos os beneficiários")]
            + [ft.dropdown.Option(key=b.id, text=b.rotulo) for b in filtrados]
        )
        if self.filtro_beneficiario.value not in {CHAVE_TODOS, *(b.id for b in filtrados)}:
            self.filtro_beneficiario.value = CHAVE_TODOS

    def carregar_opcoes_filtros(self) -> bool:
        filtros, erro = ler_seguro(self.consultas.carregar_filtros)
        if erro:
            self.informar_erro(erro)
            return False
        self.filtro_fornecedor.options = (
            [ft.dropdown.Option(key=CHAVE_TODOS, text="Todos os fornecedores")]
            + [ft.dropdown.Option(key=f.id, text=f.rotulo) for f in filtros.fornecedores]
        )
        if self.filtro_fornecedor.value not in {CHAVE_TODOS, *(f.id for f in filtros.fornecedores)}:
            self.filtro_fornecedor.value = CHAVE_TODOS

        self.filtro_conta_historico.options = (
            [ft.dropdown.Option(key=CHAVE_TODOS, text="Todas as contas")]
            + [ft.dropdown.Option(key=c.id, text=c.rotulo) for c in filtros.contas]
        )
        if self.filtro_conta_historico.value not in {CHAVE_TODOS, *(c.id for c in filtros.contas)}:
            self.filtro_conta_historico.value = CHAVE_TODOS

        self.beneficiarios_todos = filtros.beneficiarios
        self._atualizar_opcoes_beneficiario()
        return True

    def _renderizar_pendencia(self, item: LinhaPendenciaVisao) -> ft.Container:
        linhas = [
            ft.ResponsiveRow([
                ft.Column([
                    ft.Text(f"{item.descricao} · {item.fornecedor}", weight=ft.FontWeight.BOLD, size=15,
                            color=tema.TEXTO if item.em_aberto else tema.SECUNDARIO),
                    ft.Text(
                        f"ID: {item.obrigacao_id} · Categoria: {item.categoria} · Condição: {item.condicao}",
                        size=12,
                        color=tema.SECUNDARIO,
                    ),
                ], spacing=2, col={"xs": 12, "md": 7}),
                ft.Column([
                    ft.Text(
                        f"Situação: {item.estado_rotulo}",
                        weight=ft.FontWeight.BOLD,
                        color=_cor_estado_pendencia(item),
                    ),
                    ft.Text(
                        f"Vencimento: {item.vencimento} · Janela: {item.janela_rotulo}",
                        size=12,
                        color=tema.ALERTA if item.vencida else tema.SECUNDARIO,
                    ),
                ], spacing=2, col={"xs": 12, "md": 5}),
            ], spacing=8, run_spacing=6),
            ft.ResponsiveRow([
                ft.Text(f"Valor original: {item.valor_original}", col={"xs": 12, "sm": 6, "lg": 3}),
                ft.Text(f"Pago líquido: {item.total_pago_liquido}", col={"xs": 12, "sm": 6, "lg": 3}),
                ft.Text(f"Cheques pendentes: {item.cheques_pendentes}", col={"xs": 12, "sm": 6, "lg": 3}),
                ft.Text(
                    f"Saldo em aberto: {item.saldo_aberto}",
                    weight=ft.FontWeight.BOLD,
                    color=tema.TEXTO,
                    col={"xs": 12, "sm": 6, "lg": 3},
                ),
            ], spacing=8, run_spacing=4),
        ]
        if item.detalhe_cancelamento:
            linhas.append(ft.Text(item.detalhe_cancelamento, size=12, color=tema.SECUNDARIO))
        if (self.ao_pagar is not None and item.em_aberto and item.saldo_aberto_centavos > 0
                and item.estado_codigo != "CANCELADA"):
            linhas.append(ft.Row([ft.Button("Pagar", on_click=self._acao_pagar(item), style=estilo_primario())]))
        # Quitada ou cancelada (sem saldo a pagar): fundo recuado e título mais discreto, para o que está em aberto se destacar.
        return ft.Container(content=ft.Column(linhas, spacing=8), padding=14,
                            bgcolor=tema.SUPERFICIE if item.em_aberto else tema.HOVER, border_radius=10)

    def _acao_pagar(self, item: LinhaPendenciaVisao):
        async def pagar(e):
            self.pagamento_obrigacao_id = item.obrigacao_id
            await self.ao_pagar(item)
        return pagar

    def _lista_com_painel(self, linhas: list[tuple[str, ft.Control]]) -> list[ft.Control]:
        """Pendências com o painel de pagamento logo abaixo da obrigação escolhida (ou no topo, se ela saiu da lista)."""
        if self.painel_pagamento is None or self.pagamento_obrigacao_id is None:
            return [c for _, c in linhas]
        saida: list[ft.Control] = []
        achou = False
        for obrigacao_id, controle in linhas:
            saida.append(controle)
            if obrigacao_id == self.pagamento_obrigacao_id:
                saida.append(self.painel_pagamento)
                achou = True
        return saida if achou else [self.painel_pagamento, *saida]

    def atualizar_pendencias(self) -> bool:
        visao, erro = ler_seguro(lambda: self.consultas.consultar_pendencias(
            referencia=self.referencia.value or "",
            fornecedor_id=self.filtro_fornecedor.value,
            vencimento_inicio=self.filtro_venc_inicio.value or "",
            vencimento_fim=self.filtro_venc_fim.value or "",
            janela=self.filtro_janela.value or JANELA_TODAS,
            situacao=self.filtro_situacao.value or SITUACAO_TODAS,
        ))
        if erro:
            self.cartoes_resumo_pendencias = []
            self._montar_grades()
            self.lista_pendencias.controls = [
                _cartao_erro(f"Não foi possível exibir as pendências: {erro.mensagem}")
            ]
            self._definir_erro_secao(0, erro.mensagem)
            return False
        self._definir_erro_secao(0, None)
        self.cartoes_resumo_pendencias = [
            _bloco_metrica(
                "Obrigações exibidas no filtro",
                f"{visao.quantidade} registro(s)",
                f"Referência: {visao.referencia}",
            ),
            _bloco_metrica(
                "Saldo em aberto no filtro",
                visao.saldo_aberto_filtrado,
                "Soma em aberto dos itens listados abaixo.",
            ),
            _bloco_metrica(
                "Total de pendências de fornecedores",
                visao.total_pendencias_fornecedores,
                "Total geral em aberto de fornecedores na referência.",
            ),
        ]
        self._montar_grades()
        if visao.itens:
            self.lista_pendencias.controls = self._lista_com_painel(
                [(i.obrigacao_id, self._renderizar_pendencia(i)) for i in visao.itens])
        else:
            self.lista_pendencias.controls = [
                ft.Text("Nenhuma obrigação de fornecedor encontrada para os filtros selecionados.", color=tema.SECUNDARIO)
            ]
        return True

    def _preencher_posicao(self, pos: PosicaoFinanceiraVisao) -> None:
        if not pos.contas:
            # Sem conta aberta não há posição apurada: zero seria um valor inventado, então os totais não são exibidos.
            self.resumo_referencia_posicao.visible = True
            self.resumo_referencia_posicao.value = ("Posição ainda não apurada: nenhuma conta financeira foi aberta. "
                                                    "Abra a primeira conta em Cadastros.")
            self.cartoes_posicao = []
            self._montar_grades()
            self.situacao_disponivel_texto.value = ""
            self.cartoes_contas = []
            self.lista_contas_posicao.controls = [
                ft.Text("Nenhuma conta financeira cadastrada ou aberta até a data de referência.", color=tema.SECUNDARIO)]
            return
        self.resumo_referencia_posicao.visible = True
        self.resumo_referencia_posicao.value = (
            f"Posição apurada na data de referência {pos.referencia}. Cheques emitidos pendentes não saíram do saldo "
            "bancário real e são exibidos separadamente."
        )
        cor_disp = tema.ALERTA if pos.disponivel_negativo else tema.SUCESSO
        self.cartoes_posicao = [
            _bloco_metrica(
                "Saldo real consolidado",
                pos.saldo_real_consolidado,
                "Soma dos saldos reais das contas (complementa os cartões de cada conta).",
                destaque=True,
            ),
            _bloco_metrica(
                "Total de cheques a compensar",
                pos.cheques_a_compensar_total,
                "Cheques emitidos ainda pendentes de compensação.",
            ),
            _bloco_metrica(
                "Total de pendências de fornecedores",
                pos.total_pendencias_fornecedores,
                "Obrigações de fornecedores em aberto na referência.",
            ),
            _bloco_metrica(
                "Disponível operacional (consolidado)",
                pos.disponivel_operacional,
                "Saldo real consolidado menos cheques a compensar e pendências.",
                cor_valor=cor_disp,
            ),
        ]
        self._montar_grades()
        self.situacao_disponivel_texto.value = pos.situacao_disponivel
        self.situacao_disponivel_texto.color = cor_disp
        if pos.contas:
            self.cartoes_contas = [_cartao_conta(c) for c in pos.contas]
            self._montar_grades()
        else:
            self.cartoes_contas = []
            self.lista_contas_posicao.controls = [
                ft.Text("Nenhuma conta financeira cadastrada ou aberta até a data de referência.", color=tema.SECUNDARIO)
            ]

    def atualizar_posicao(self) -> bool:
        pos, erro = ler_seguro(lambda: self.consultas.consultar_posicao(referencia=self.referencia.value or ""))
        if erro:
            self.resumo_referencia_posicao.value = ""
            self.resumo_referencia_posicao.visible = False
            self.cartoes_posicao = []
            self.cartoes_contas = []
            self._montar_grades()
            self.situacao_disponivel_texto.value = ""
            self.lista_contas_posicao.controls = [
                _cartao_erro(f"Não foi possível exibir a posição financeira: {erro.mensagem}")
            ]
            self._definir_erro_secao(1, erro.mensagem)
            return False
        self._definir_erro_secao(1, None)
        self._preencher_posicao(pos)
        return True

    def _renderizar_item_historico(self, item: LinhaHistoricoPagamentoVisao) -> ft.Container:
        linhas = [
            ft.ResponsiveRow([
                ft.Text(f"{item.data} · {item.valor}", weight=ft.FontWeight.BOLD, size=15, col={"xs": 12, "sm": 5}),
                ft.Text(
                    f"Situação: {item.situacao_rotulo}",
                    weight=ft.FontWeight.BOLD,
                    color=_cor_situacao_pagamento(item),
                    col={"xs": 12, "sm": 7},
                ),
            ], spacing=8, run_spacing=4),
            ft.Text(
                f"{item.tipo_beneficiario_rotulo}: {item.beneficiario} · Categoria: {item.categoria}",
                weight=ft.FontWeight.W_500,
                color=tema.TEXTO,
            ),
            ft.Text(f"Conta: {item.conta} · Meio de pagamento: {item.meio}", size=13, color=tema.SECUNDARIO),
            ft.Text(item.obrigacao_resumo, size=13, color=tema.SECUNDARIO),
        ]
        if item.observacao:
            linhas.append(ft.Text(f"Observação: {item.observacao}", size=12, color=tema.SECUNDARIO))
        if item.detalhe_eventos:
            linhas.append(ft.Text(item.detalhe_eventos, size=12, color=_cor_situacao_pagamento(item)))
        return ft.Container(content=ft.Column(linhas, spacing=5), padding=14, bgcolor=tema.SUPERFICIE, border_radius=10)

    def atualizar_historico(self) -> bool:
        visao, erro = ler_seguro(lambda: self.consultas.consultar_historico(
            data_inicio=self.filtro_hist_inicio.value or "",
            data_fim=self.filtro_hist_fim.value or "",
            tipo_beneficiario=self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS,
            conta_id=self.filtro_conta_historico.value,
            beneficiario_id=self.filtro_beneficiario.value,
        ))
        if erro:
            self.resumo_historico.value = ""
            self.resumo_historico.visible = False
            self.lista_historico.controls = [
                _cartao_erro(f"Não foi possível exibir o histórico: {erro.mensagem}")
            ]
            self._definir_erro_secao(2, erro.mensagem)
            self.resumo_entradas.value = ""
            self.lista_entradas.controls = [ft.Text("Corrija o filtro para ver as entradas.", color=tema.SECUNDARIO)]
            return False
        self._definir_erro_secao(2, None)
        self.resumo_historico.visible = True
        self.resumo_historico.value = f"{visao.quantidade} pagamento(s) encontrado(s) no histórico."
        if visao.itens:
            self.lista_historico.controls = [self._renderizar_item_historico(i) for i in visao.itens]
        else:
            self.lista_historico.controls = [
                ft.Text("Nenhum pagamento encontrado para os filtros informados.", color=tema.SECUNDARIO)
            ]
        self.atualizar_entradas()
        return True

    def _renderizar_entrada(self, item) -> ft.Container:
        linhas = [
            ft.Text(f"{item.data} · {item.valor}", weight=ft.FontWeight.BOLD, size=15, color=tema.SUCESSO),
            ft.Text(item.descricao, weight=ft.FontWeight.W_500, color=tema.TEXTO),
            ft.Text(f"Conta: {item.conta} · Meio de recebimento: {item.meio}", size=13, color=tema.SECUNDARIO),
        ]
        if item.observacao:
            linhas.append(ft.Text(f"Observação: {item.observacao}", size=12, color=tema.SECUNDARIO))
        return ft.Container(content=ft.Column(linhas, spacing=5), padding=14, bgcolor=tema.SUPERFICIE, border_radius=10)

    def atualizar_entradas(self) -> bool:
        """Entradas no mesmo período e conta do histórico. Não têm beneficiário: com filtro de beneficiário, não se aplicam."""
        if ((self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS) != TIPO_BENEFICIARIO_TODOS
                or (self.filtro_beneficiario.value or CHAVE_TODOS) != CHAVE_TODOS):
            self.resumo_entradas.value = ""
            self.lista_entradas.controls = [ft.Text(
                "As entradas não têm beneficiário. Para vê-las, escolha todos os beneficiários.", color=tema.SECUNDARIO)]
            return True
        visao, erro = ler_seguro(lambda: self.consultas.consultar_entradas(
            data_inicio=self.filtro_hist_inicio.value or "",
            data_fim=self.filtro_hist_fim.value or "",
            conta_id=self.filtro_conta_historico.value,
        ))
        if erro:
            self.resumo_entradas.value = ""
            self.lista_entradas.controls = [_cartao_erro(f"Não foi possível exibir as entradas: {erro.mensagem}")]
            return False
        self.resumo_entradas.value = f"{visao.quantidade} entrada(s) · total {visao.total}."
        self.lista_entradas.controls = [self._renderizar_entrada(i) for i in visao.itens] or [
            ft.Text("Nenhuma entrada encontrada para os filtros informados.", color=tema.SECUNDARIO)]
        return True

    def carregar(self) -> None:
        if not (self.referencia.value or "").strip():
            hoje_fmt, erro = ler_seguro(self.consultas.data_hoje_formatada)
            if erro:
                self.informar_erro(erro)
                return
            self.referencia.value = hoje_fmt
        if self.carregar_opcoes_filtros():
            self.limpar_status()
        self.atualizar_pendencias()
        self.atualizar_posicao()
        self.atualizar_historico()
        self._sincronizar_status_ativo()

    async def aplicar_referencia(self, e) -> None:
        self._erro_geral = None
        self.atualizar_pendencias()
        self.atualizar_posicao()
        self._sincronizar_status_ativo()
        self.page.update()

    async def usar_data_atual(self, e) -> None:
        hoje_fmt, erro = ler_seguro(self.consultas.data_hoje_formatada)
        if erro:
            self.informar_erro(erro)
            self.page.update()
            return
        self._erro_geral = None
        self.referencia.value = hoje_fmt
        await self.aplicar_referencia(e)

    async def aplicar_filtros_pendencias(self, e) -> None:
        self.atualizar_pendencias()
        self.page.update()

    async def limpar_filtros_pendencias(self, e) -> None:
        self.filtro_janela.value = JANELA_TODAS
        self.filtro_situacao.value = SITUACAO_TODAS
        self.filtro_fornecedor.value = CHAVE_TODOS
        self.filtro_venc_inicio.value = ""
        self.filtro_venc_fim.value = ""
        self.atualizar_pendencias()
        self.page.update()

    async def mudar_tipo_beneficiario(self, e) -> None:
        self._atualizar_opcoes_beneficiario()
        self.atualizar_historico()
        self.page.update()

    async def aplicar_filtros_historico(self, e) -> None:
        self.atualizar_historico()
        self.page.update()

    async def limpar_filtros_historico(self, e) -> None:
        self.filtro_tipo_beneficiario.value = TIPO_BENEFICIARIO_TODOS
        self._atualizar_opcoes_beneficiario()
        self.filtro_beneficiario.value = CHAVE_TODOS
        self.filtro_conta_historico.value = CHAVE_TODOS
        self.filtro_hist_inicio.value = ""
        self.filtro_hist_fim.value = ""
        self.atualizar_historico()
        self.page.update()

    def mostrar_secao(self, indice: int, titulo: str | None = None, descricao: str | None = None) -> None:
        """Mostra a seção ``indice`` sem consultar nem atualizar a página (usada também pelo shell das áreas financeiras: Início, Movimentações e Pendências)."""
        self.indice_secao = indice
        for n, secao in enumerate(self.secoes):
            secao.visible = n == indice
        padrao_titulo, padrao_descricao = METADATA_SECOES[indice]
        self.titulo_secao.value = titulo or padrao_titulo
        self.descricao_secao.value = descricao or padrao_descricao
        self.descricao_secao.visible = indice != 1
        for n, botao in enumerate(self.navegacao):
            marcar_aba(botao, n == indice)
        for n, botao in self.sub_botoes.items():
            marcar_aba(botao, n == indice)
        self.barra_referencia.visible = indice in (0, 1)
        self.aviso_escopo.visible = indice != 1

    def definir_abas_visiveis(self, visivel: bool) -> None:
        """Esconde as abas internas quando o shell já oferece a navegação entre as áreas."""
        self.barra_abas.visible = visivel

    def navegar(self, indice: int):
        async def escolher(e):
            self.mostrar_secao(indice)
            if indice == 0:
                self.atualizar_pendencias()
            elif indice == 1:
                self.atualizar_posicao()
            elif indice == 2:
                self.atualizar_historico()
            self._sincronizar_status_ativo()
            self.page.update()
        return escolher

    def navegar_movimentacoes(self, indice: int):
        """Sub-abas da área Movimentações: o título da área não muda, só o que ela mostra."""
        async def escolher(e):
            self.mostrar_secao(indice, "Movimentações")
            if indice == 2:
                self.atualizar_historico()
            self._sincronizar_status_ativo()
            self.page.update()
        return escolher

    def construir_conteudo(self) -> ft.Column:
        self.carregar()
        self.barra_referencia = ft.Container(
            content=ft.ResponsiveRow([
                self.referencia,
                ft.Container(
                    content=ft.Row([self.btn_aplicar_referencia, self.btn_hoje_referencia], wrap=True, spacing=8),
                    col={"xs": 12, "lg": 6},
                ),
            ], spacing=12, run_spacing=8),
            padding=14,
            bgcolor=tema.BRANCO,
            border_radius=10,
        )

        secao_pendencias = ft.Column([
            self.resumo_pendencias,
            painel(
                "Filtrar pendências",
                [
                    ft.ResponsiveRow(
                        [
                            _campo_largo(self.filtro_janela, COL_METADE),
                            _campo_largo(self.filtro_situacao, COL_METADE),
                            _campo_largo(self.filtro_fornecedor, COL_INTEIRA),
                        ],
                        spacing=12,
                        run_spacing=12,
                    ),
                    ft.ResponsiveRow(
                        [self.filtro_venc_inicio, self.filtro_venc_fim],
                        spacing=12,
                        run_spacing=12,
                    ),
                    ft.Row([self.btn_filtrar_pendencias, self.btn_limpar_pendencias], wrap=True, spacing=8),
                ],
                "Obrigações técnicas de funcionários são excluídas automaticamente desta listagem.",
            ),
            painel("Obrigações de fornecedores", [self.lista_pendencias]),
        ], spacing=16, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        secao_posicao = ft.Column([
            painel(
                "Posição individual por conta financeira",
                [self.lista_contas_posicao],
                "Saldos reais, inclusive das contas inativas.",
            ),
            painel(
                "Posição consolidada",
                [self.resumo_referencia_posicao, self.cards_consolidados, self.situacao_disponivel_texto],
                "Resumo global das contas abertas até a data de referência e compromissos de fornecedores.",
            ),
        ], spacing=16, visible=False, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        secao_historico = ft.Column([
            painel(
                "Filtrar histórico unificado",
                [
                    ft.ResponsiveRow(
                        [
                            _campo_largo(self.filtro_tipo_beneficiario, COL_METADE),
                            _campo_largo(self.filtro_conta_historico, COL_METADE),
                            _campo_largo(self.filtro_beneficiario, COL_INTEIRA),
                        ],
                        spacing=12,
                        run_spacing=12,
                    ),
                    ft.ResponsiveRow(
                        [self.filtro_hist_inicio, self.filtro_hist_fim],
                        spacing=12,
                        run_spacing=12,
                    ),
                    ft.Row([self.btn_filtrar_historico, self.btn_limpar_historico], wrap=True, spacing=8),
                ],
            ),
            painel("Pagamentos registrados", [self.resumo_historico, self.lista_historico]),
            painel("Entradas registradas", [self.resumo_entradas, self.lista_entradas]),
        ], spacing=16, visible=False, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        self.secoes = [secao_pendencias, secao_posicao, secao_historico]
        if self.formulario_entrada is not None and self.formulario_obrigacao is not None:
            for formulario in (self.formulario_entrada, self.formulario_obrigacao):
                self.secoes.append(ft.Column([formulario], spacing=16, visible=False,
                                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH))
            self.sub_botoes = {
                indice: aba(texto, self.navegar_movimentacoes(indice))
                for indice, texto in ((SECAO_ENTRADA, "Registrar entrada"), (SECAO_OBRIGACAO, "Registrar obrigação"),
                                      (2, "Histórico"))
            }
            self.barra_movimentacoes.controls = list(self.sub_botoes.values())
        self.navegacao = [
            aba(texto, self.navegar(i), i == 0)
            for i, (texto, _) in enumerate(SECOES_METADATA)
        ]
        self.barra_abas = ft.Row(self.navegacao, wrap=True, spacing=8, run_spacing=8)

        return ft.Column(
            [
                self.titulo_secao,
                self.descricao_secao,
                self.barra_abas,
                self.barra_movimentacoes,
                self.aviso_escopo,
                self.status,
                *([self.bloco_inicio] if self.bloco_inicio is not None else []),
                self.barra_referencia,
                *self.secoes,
                *([self.atalhos_inicio] if getattr(self, 'atalhos_inicio', None) is not None else []),
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )

    def montar(self) -> None:
        """Monta apenas o módulo de Pendências e Pagamentos no shell isolado.

        A navegação integrada entre módulos é provida por ``AplicacaoCasaDoLeite``.
        """
        configurar_pagina(self.page, "Casa do Leite · Pendências e Pagamentos")
        conteudo = self.construir_conteudo()
        estrutura = EstruturaNavegacao(
            self.page,
            itens=(ItemNavegacao(MODULO_PENDENCIAS, "Pendências e Pagamentos", ft.Icons.ACCOUNT_BALANCE_WALLET),),
            ativo_inicial=MODULO_PENDENCIAS,
            ouvintes_largura=(self.ajustar_largura,),
        )
        self.page.add(estrutura.montar(conteudo))
