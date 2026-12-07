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
from uuid import uuid4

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
from .paginacao import Paginador
from .componentes import (PESO_SEMIBOLD, PainelFiltros, aba, cartao_interno, estilo_secundario, marcar_aba, rotulo_valor,
                          selo, titulo_pagina)
from .interface.gestao import ids_obrigacoes_com_cheque
from .interface.mensagens import ler_seguro
from .interface.formatacao import formatar_reais
from .aplicacao.movimentacoes import (MODALIDADE_CORRECAO, MODALIDADE_RETIFICACAO, ServicoMovimentacoes)
from .interface.formatacao import converter_data, converter_reais, formatar_data
from .interface.movimentacoes import cadastros_de_movimentacao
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
SECAO_TRANSFERENCIA = 5          # FIN-04: transferências entre contas, sub-aba de Movimentações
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
    SECAO_TRANSFERENCIA: (
        "Transferências entre contas",
        "Mova dinheiro de uma conta para outra no sistema. Não é receita nem despesa e não executa transferência bancária real.",
    ),
}


# Larguras da janela (px) que decidem quantos cartões ficam lado a lado. A altura nunca é fixa: cada linha usa
# ``intrinsic_height`` e estica os cartões até o mais alto, de modo que nada é cortado em larguras menores.
LARGURA_CARTOES_EM_LINHA = 1100
LARGURA_CARTOES_EM_PARES = 576
RESPIRO_CARTOES = 12


def _tamanho_valor_destaque(valor: str) -> int:
    """Corpo do valor do cartão em destaque conforme o comprimento do TEXTO já formatado (só apresentação): valores extensos descem de
    36 para caber em uma linha numa coluna estreita; um número quebrado no meio ("R$ 4.573." / "667,12") é ilegível."""
    n = len(valor)
    return tokens.TAM_SALDO_CONSOLIDADO if n <= 10 else tokens.TAM_SALDO_INDIVIDUAL if n <= 12 else 24 if n <= 13 else 20


def _bloco_metrica(titulo: str, valor: str, detalhe: str, *, cor_valor: str = tema.TEXTO,
                   destaque: bool = False, ajustar_valor: bool = False) -> ft.Container:
    return ft.Container(
        content=ft.Column([
            ft.Text(titulo, size=13, color=tema.DOURADO if destaque else tema.SECUNDARIO, weight=ft.FontWeight.W_500),
            ft.Text(valor, size=(_tamanho_valor_destaque(valor) if ajustar_valor else tokens.TAM_SALDO_CONSOLIDADO) if destaque else 20,
                    weight=ft.FontWeight.BOLD, color=tema.BRANCO if destaque else cor_valor),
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


def _grade_resumo_pendencias(cartoes: list[ft.Container], largura) -> list[ft.Row]:
    """Indicadores de Pendências (D5). Larga (>= 1100 px) ou sem largura válida: os três lado a lado, como antes. Mais estreita: o total
    (o último cartão, em destaque) em linha própria e os dois indicadores secundários em duas colunas, ou empilhados se não couberem.
    Só reorganiza os cartões que já existem; a ordem da lista ``cartoes`` e os valores não mudam."""
    largura_valida = isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0
    if len(cartoes) != 3 or not largura_valida or largura >= LARGURA_CARTOES_EM_LINHA:
        return _grade_de_cartoes(cartoes, largura)
    secundarios = 2 if largura >= LARGURA_CARTOES_EM_PARES else 1
    return _grade_de_cartoes(cartoes[2:], largura, 1) + _grade_de_cartoes(cartoes[:2], largura, secundarios)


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


COL_VALOR = {"xs": 6, "lg": 3}            # quadro de valores da obrigação: dois por linha em largura reduzida, quatro em larga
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


def _rotulo_dropdown(dropdown: ft.Dropdown) -> str:
    """Texto da opção escolhida (o que o operador vê), nunca o identificador."""
    return next((o.text for o in dropdown.options if o.key == dropdown.value), "")


def resumo_de_filtros(partes: tuple[tuple[str, str], ...], vazio: str) -> str:
    """Resumo compacto do que está aplicado: só os filtros que restringem. Sem nenhum, diz que nada restringe."""
    if not partes:
        return vazio
    return "Filtros aplicados: " + " · ".join(f"{nome}: {valor}" for nome, valor in partes)


def _periodo(inicio: str, fim: str, nome: str) -> tuple[str, str] | None:
    inicio, fim = (inicio or "").strip(), (fim or "").strip()
    if inicio and fim:
        return nome, f"de {inicio} até {fim}"
    if inicio:
        return nome, f"a partir de {inicio}"
    if fim:
        return nome, f"até {fim}"
    return None


# Estado da obrigação: ícone + rótulo do serviço + par de cores. O texto é sempre o rótulo do serviço; a cor só reforça.
_ESTILO_ESTADO = {
    "PENDENTE": (ft.Icons.SCHEDULE, tema.TEXTO, tema.HOVER),
    "PARCIAL": (ft.Icons.TIMELAPSE, tema.ATENCAO, tema.SUPERFICIE_ATENCAO),
    "EM_COMPENSACAO": (ft.Icons.HOURGLASS_EMPTY, tema.ATENCAO, tema.SUPERFICIE_ATENCAO),
    "QUITADA": (ft.Icons.CHECK_CIRCLE, tema.SUCESSO, tema.SUPERFICIE_SUCESSO),
    "CANCELADA": (ft.Icons.CANCEL, tema.SECUNDARIO, tema.BORDA),
}


def _selo_estado(item: LinhaPendenciaVisao) -> ft.Container:
    if item.vencida and item.em_aberto:                      # vencida e ainda em aberto (do serviço): prioridade sobre pendente/parcial
        return selo(f"Vencida · {item.estado_rotulo}", ft.Icons.WARNING_AMBER, cor=tema.ALERTA, fundo=tema.SUPERFICIE_ALERTA)
    icone, cor, fundo = _ESTILO_ESTADO.get(item.estado_codigo, (ft.Icons.SCHEDULE, tema.TEXTO, tema.HOVER))
    return selo(item.estado_rotulo, icone, cor=cor, fundo=fundo)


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
        self._hoje = hoje
        self._cancelar_entrada_servico = ServicoMovimentacoes(repo, hoje=hoje)
        self._cancelamento_item = None
        self._cancelamento_previa = None
        self._cancelamento_operacao = None
        self._cancelamento_motivo = ft.TextField(label="Motivo do cancelamento", max_length=500)
        self._cancelamento_reconhecido = False
        self._cancelamento_painel = None
        self._mensagem_entradas = ""                 # resultado da última ação sobre entrada, mostrado junto da lista
        self._correcao_item = None
        self._correcao_previa = None
        self._correcao_operacao = None
        self._correcao_reconhecido = False
        self._correcao_painel = None
        self._correcao_modalidade = ft.Dropdown(
            label="Modalidade", on_select=self._mudar_modalidade_correcao,
            options=[ft.dropdown.Option(key=MODALIDADE_CORRECAO, text="Correção: estorno e nova entrada na data informada"),
                     ft.dropdown.Option(key=MODALIDADE_RETIFICACAO,
                                        text="Retificação: estorno na data original, nova entrada na data informada")])
        self._correcao_campos = {
            "descricao": ft.TextField(label="Descrição", max_length=200),
            "valor": ft.TextField(label="Valor (R$)"),
            "data": ft.TextField(label="Data da nova entrada (dd/mm/aaaa)"),
            "conta": ft.Dropdown(label="Conta financeira", options=[]),
            "meio": ft.Dropdown(label="Meio de recebimento", options=[]),
            "observacao": ft.TextField(label="Observação (opcional)", max_length=500),
            "motivo": ft.TextField(label="Motivo da correção", max_length=500),
        }
        self.consultas = AdaptadorConsultasFinanceiras(repo, hoje=hoje)
        self._historico_chave = None
        self._itens_historico: tuple = ()
        self._itens_entradas: tuple = ()
        self._aviso_entradas: str | None = None
        self._filtros_vistos: tuple | None = None
        self._paginas_renderizadas: tuple | None = None
        self.indice_secao = 0
        self.beneficiarios_todos: tuple[OpcaoFiltro, ...] = ()

        self.titulo_secao = titulo_pagina(SECOES_METADATA[0][0])
        self.descricao_secao = ft.Text(SECOES_METADATA[0][1], color=tema.SECUNDARIO)
        self.status = ft.Text(value="", color=tema.SECUNDARIO, visible=False)      # D5: sem mensagem, não ocupa linha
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
            on_change=self._editou_pendencias,
        )
        self.filtro_venc_fim = ft.TextField(
            label="Vencimento final (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
            on_change=self._editou_pendencias,
        )
        self.btn_filtrar_pendencias = ft.Button(
            "Aplicar filtros",
            on_click=self.aplicar_filtros_pendencias,
            style=estilo_primario(),
        )
        self.btn_limpar_pendencias = ft.OutlinedButton("Limpar filtros", on_click=self.limpar_filtros_pendencias)
        # D3: painéis recolhíveis. O resumo mostra o que está APLICADO (instantâneo da última consulta bem-sucedida); a diferença
        # para os campos atuais vira o aviso de "editado e não aplicado".
        self.filtros_pendencias = PainelFiltros(
            page, "Filtrar pendências", subtitulo="Obrigações técnicas de funcionários são excluídas automaticamente desta listagem.")
        self.filtros_historico = PainelFiltros(page, "Filtrar histórico")
        self._aplicados_pendencias: tuple[tuple[str, str], ...] | None = None
        self._aplicados_historico: tuple[tuple[str, str], ...] | None = None
        self.ao_nova_obrigacao: Callable[[], object] | None = None
        self.btn_nova_obrigacao = ft.Button("Nova obrigação", icon=ft.Icons.NOTE_ADD_OUTLINED, on_click=self._abrir_nova_obrigacao,
                                            style=estilo_primario(), visible=False)
        self.cartoes_resumo_pendencias: list[ft.Container] = []
        self.resumo_pendencias = ft.Column(spacing=RESPIRO_CARTOES)
        self.lista_pendencias = ft.Column(spacing=tokens.ESPACO_M)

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
            on_change=self._editou_historico,
        )
        self.filtro_hist_fim = ft.TextField(
            label="Data até (dd/mm/aaaa)",
            col={"xs": 12, "lg": 6},
            on_change=self._editou_historico,
        )
        self.btn_filtrar_historico = ft.Button(
            "Filtrar histórico",
            on_click=self.aplicar_filtros_historico,
            style=estilo_primario(),
        )
        self.btn_limpar_historico = ft.OutlinedButton("Limpar filtros", on_click=self.limpar_filtros_historico)
        self.resumo_historico = ft.Text(color=tema.SECUNDARIO)
        self.lista_historico = ft.Column(spacing=tokens.ESPACO_M)

        self.resumo_entradas = ft.Text(color=tema.SECUNDARIO)
        self.lista_entradas = ft.Column(spacing=tokens.ESPACO_M)
        self.pag_historico = Paginador(self._ao_mudar_pagina)
        self.pag_entradas = Paginador(self._ao_mudar_pagina)

        # M3.2: formulários, painel de pagamento e ação "Pagar" são ligados pela aplicação (isolada, a tela só consulta).
        self.ao_pagar: Callable[[LinhaPendenciaVisao], object] | None = None
        self.painel_pagamento: ft.Control | None = None
        self.pagamento_obrigacao_id: str | None = None
        self.formulario_entrada: ft.Control | None = None
        self.formulario_obrigacao: ft.Control | None = None
        # FIN-03: painéis de gestão (obrigação em Pendências; pagamento no Histórico), ligados pela aplicação.
        self.painel_gestao_obrigacao: ft.Control | None = None
        self.painel_gestao_pagamento: ft.Control | None = None
        self.gestao_obrigacao_id: str | None = None
        self.gestao_pagamento_aberto: Callable[[], bool] = lambda: False
        self.ao_gerir_obrigacao: Callable | None = None
        self._com_cheque: frozenset[str] = frozenset()
        self.ao_gerir_pagamento: Callable | None = None
        self.bloco_inicio: ft.Control | None = None       # M3.4: preparo e atalhos, só na área Início
        self.sub_botoes: dict[int, ft.Button] = {}
        self.barra_movimentacoes = ft.Row([], wrap=True, spacing=8, run_spacing=8, visible=False)

        self.secoes: list[ft.Column] = []
        self.painel_transferencias: ft.Control | None = None
        self.ao_abrir_transferencias: Callable[[], None] | None = None
        self.navegacao: list[ft.Button] = []

    def definir_movimentacoes(self, *, entrada: ft.Control, obrigacao: ft.Control, painel_pagamento: ft.Control,
                              ao_pagar: Callable[[LinhaPendenciaVisao], object],
                              ao_nova_obrigacao: Callable[[], object] | None = None) -> None:
        """Liga os formulários de registro e o pagamento a partir de Pendências (antes de ``construir_conteudo``).
        ``ao_nova_obrigacao`` só leva ao formulário que já existe em Movimentações: Pendências não tem formulário próprio."""
        self.formulario_entrada, self.formulario_obrigacao = entrada, obrigacao
        self.painel_pagamento, self.ao_pagar = painel_pagamento, ao_pagar
        self.ao_nova_obrigacao = ao_nova_obrigacao
        self.btn_nova_obrigacao.visible = ao_nova_obrigacao is not None
        self.aviso_escopo.value = ("Ainda não existem: cancelamento e estorno de obrigação e de pagamento de fornecedor, "
                                   "correção de lançamento e eventos de cheque.")

    def definir_gestao(self, *, painel_obrigacao: ft.Control, painel_pagamento: ft.Control,
                       pagamento_aberto: Callable[[], bool], ao_gerir_obrigacao: Callable, ao_gerir_pagamento: Callable) -> None:
        """FIN-03: liga os painéis de gestão e as ações das linhas (antes de ``construir_conteudo``)."""
        self.painel_gestao_obrigacao, self.painel_gestao_pagamento = painel_obrigacao, painel_pagamento
        self.gestao_pagamento_aberto = pagamento_aberto
        self.ao_gerir_obrigacao, self.ao_gerir_pagamento = ao_gerir_obrigacao, ao_gerir_pagamento
        # FIN-05C: anulação e retificação (inclusive de data) passaram a existir; o aviso lista só o que continua fora.
        self.aviso_escopo.value = ("Ainda não existem: eventos de cheque, exclusão física de registros e retificação de "
                                   "pagamento de funcionário para data anterior.")

    def definir_transferencias(self, painel: ft.Control, ao_abrir: Callable[[], None] | None = None) -> None:
        """FIN-04: liga o painel de transferências como sub-aba de Movimentações (antes de ``construir_conteudo``)."""
        self.painel_transferencias, self.ao_abrir_transferencias = painel, ao_abrir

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
        self.status.visible = bool(msg)
        self.status.color = tema.ALERTA if msg else tema.SECUNDARIO

    def _definir_erro_secao(self, indice: int, mensagem: str | None) -> None:
        self.erros_secao[indice] = mensagem
        self._sincronizar_status_ativo()

    def _montar_grades(self) -> None:
        self.resumo_pendencias.controls = _grade_resumo_pendencias(self.cartoes_resumo_pendencias, self._largura)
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
        """Linha da obrigação: identificação e estado no alto, quadro de valores abaixo e a ação permitida. Tudo vem do serviço;
        encerradas (quitada, cancelada) ficam com fundo recuado e título discreto, mas continuam legíveis."""
        vencida_aberta = item.vencida and item.em_aberto
        linhas = [
            ft.ResponsiveRow([
                ft.Column([
                    ft.Text(f"{item.descricao} · {item.fornecedor}", weight=ft.FontWeight.BOLD, size=tokens.TAM_TITULO_COMPONENTE,
                            color=tema.TEXTO if item.em_aberto else tema.SECUNDARIO),
                    ft.Text(f"Categoria: {item.categoria} · Condição: {item.condicao}",
                            size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO),
                ], spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 7}),
                ft.Column([
                    _selo_estado(item),
                    ft.Text(f"Vencimento: {item.vencimento} · Janela: {item.janela_rotulo}", size=tokens.TAM_AUXILIAR,
                            color=tema.ALERTA if item.vencida else tema.SECUNDARIO),
                ], spacing=tokens.ESPACO_S, col={"xs": 12, "md": 5}),
            ], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
            ft.ResponsiveRow([
                rotulo_valor("Valor original", item.valor_original, col=COL_VALOR),
                rotulo_valor("Pago líquido", item.total_pago_liquido, col=COL_VALOR),
                rotulo_valor("Cheques pendentes", item.cheques_pendentes, col=COL_VALOR),
                rotulo_valor("Saldo em aberto", item.saldo_aberto, destaque=True, col=COL_VALOR,
                             cor=tema.ALERTA if vencida_aberta else tema.TEXTO),
            ], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
        ]
        if item.detalhe_cancelamento:
            linhas.append(ft.Text(item.detalhe_cancelamento, size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        rodape = []
        if (self.ao_pagar is not None and item.em_aberto and item.saldo_aberto_centavos > 0
                and item.estado_codigo != "CANCELADA"):
            rodape.append(ft.Button("Pagar", icon=ft.Icons.PAYMENTS, on_click=self._acao_pagar(item), style=estilo_primario()))
        # D5: o identificador técnico completo fica no rodapé, em texto auxiliar, e não mais no cabeçalho. Texto simples (não
        # ``selectable``): o Flet 1.1.2 não expõe texto selecionável como texto na UIA, e o ID precisa continuar legível por ela.
        if self.ao_gerir_obrigacao is not None:
            rodape.append(ft.OutlinedButton("Detalhes", icon=ft.Icons.LIST_ALT, style=estilo_secundario(),
                                            on_click=self._acao_obrigacao(item, "detalhes")))
            if item.estado_codigo != "CANCELADA":
                rodape.append(ft.OutlinedButton("Editar", icon=ft.Icons.EDIT, style=estilo_secundario(),
                                                on_click=self._acao_obrigacao(item, "editar_obrigacao")))
                if item.obrigacao_id not in self._com_cheque:       # cheque ainda não tem fluxo: nada de cancelamento em cadeia
                    rodape.append(ft.OutlinedButton("Cancelar obrigação", icon=ft.Icons.BLOCK, style=estilo_secundario(),
                                                    on_click=self._acao_obrigacao(item, "cancelar_obrigacao")))
        rodape.append(ft.Text(f"ID: {item.obrigacao_id}", size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        linhas.append(ft.Row(rodape, wrap=True, spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S,
                             vertical_alignment=ft.CrossAxisAlignment.CENTER))
        return cartao_interno(ft.Column(linhas, spacing=tokens.ESPACO_M), fundo=tema.SUPERFICIE if item.em_aberto else tema.HOVER,
                              borda=ft.Border.all(2 if vencida_aberta else 1, tema.ALERTA if vencida_aberta else tema.BORDA))

    def _acao_obrigacao(self, item: LinhaPendenciaVisao, modo: str):
        async def gerir(e):
            self.gestao_obrigacao_id = item.obrigacao_id
            await self.ao_gerir_obrigacao(item, modo)
        return gerir

    def _acao_pagamento(self, item: LinhaHistoricoPagamentoVisao, modo: str):
        async def gerir(e):
            await self.ao_gerir_pagamento(item, modo)
        return gerir

    def _acao_pagar(self, item: LinhaPendenciaVisao):
        async def pagar(e):
            self.pagamento_obrigacao_id = item.obrigacao_id
            await self.ao_pagar(item)
        return pagar

    def _lista_com_painel(self, linhas: list[tuple[str, ft.Control]]) -> list[ft.Control]:
        """Pendências com o painel de pagamento logo abaixo da obrigação escolhida (ou no topo, se ela saiu da lista)."""
        paineis = []                                        # (obrigacao escolhida, painel) de pagamento e de gestão
        if self.painel_pagamento is not None and self.pagamento_obrigacao_id is not None:
            paineis.append((self.pagamento_obrigacao_id, self.painel_pagamento))
        if self.painel_gestao_obrigacao is not None and self.gestao_obrigacao_id is not None:
            paineis.append((self.gestao_obrigacao_id, self.painel_gestao_obrigacao))
        if not paineis:
            return [c for _, c in linhas]
        saida: list[ft.Control] = []
        achados: set[int] = set()
        for obrigacao_id, controle in linhas:
            saida.append(controle)
            for i, (alvo, painel) in enumerate(paineis):
                if obrigacao_id == alvo:
                    saida.append(painel)
                    achados.add(i)
        perdidos = [painel for i, (_, painel) in enumerate(paineis) if i not in achados]
        return [*perdidos, *saida]

    # ---------------------------------------------------------------- resumo dos filtros aplicados (D3)
    def _partes_pendencias(self) -> tuple[tuple[str, str], ...]:
        partes = []
        if (self.filtro_janela.value or JANELA_TODAS) != JANELA_TODAS:
            partes.append(("Janela", _rotulo_dropdown(self.filtro_janela)))
        if (self.filtro_situacao.value or SITUACAO_TODAS) != SITUACAO_TODAS:
            partes.append(("Situação", _rotulo_dropdown(self.filtro_situacao)))
        if (self.filtro_fornecedor.value or CHAVE_TODOS) != CHAVE_TODOS:
            partes.append(("Fornecedor", _rotulo_dropdown(self.filtro_fornecedor)))
        periodo = _periodo(self.filtro_venc_inicio.value, self.filtro_venc_fim.value, "Vencimento")
        return tuple(partes + ([periodo] if periodo else []))

    def _sincronizar_resumo_pendencias(self, *, aplicou: bool = False) -> None:
        atual = self._partes_pendencias()
        if aplicou or self._aplicados_pendencias is None:
            self._aplicados_pendencias = atual
        self.filtros_pendencias.definir_resumo(
            resumo_de_filtros(self._aplicados_pendencias, "Nenhum filtro aplicado: todas as obrigações de fornecedores."),
            nao_aplicado=atual != self._aplicados_pendencias)

    def _partes_historico(self) -> tuple[tuple[str, str], ...]:
        partes = []
        if (self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS) != TIPO_BENEFICIARIO_TODOS:
            partes.append(("Tipo", _rotulo_dropdown(self.filtro_tipo_beneficiario)))
        if (self.filtro_conta_historico.value or CHAVE_TODOS) != CHAVE_TODOS:
            partes.append(("Conta", _rotulo_dropdown(self.filtro_conta_historico)))
        if (self.filtro_beneficiario.value or CHAVE_TODOS) != CHAVE_TODOS:
            partes.append(("Beneficiário", _rotulo_dropdown(self.filtro_beneficiario)))
        periodo = _periodo(self.filtro_hist_inicio.value, self.filtro_hist_fim.value, "Período")
        return tuple(partes + ([periodo] if periodo else []))

    def _sincronizar_resumo_historico(self, *, aplicou: bool = False) -> None:
        atual = self._partes_historico()
        if aplicou or self._aplicados_historico is None:
            self._aplicados_historico = atual
        self.filtros_historico.definir_resumo(
            resumo_de_filtros(self._aplicados_historico, "Nenhum filtro aplicado: todo o histórico."),
            nao_aplicado=atual != self._aplicados_historico)

    async def _editou_pendencias(self, e) -> None:
        self._sincronizar_resumo_pendencias()          # só o aviso de "não aplicado": nenhuma consulta
        self.page.update()

    async def _editou_historico(self, e) -> None:
        self._sincronizar_resumo_historico()
        self.page.update()

    async def _abrir_nova_obrigacao(self, e) -> None:
        if self.ao_nova_obrigacao is not None:
            await self.ao_nova_obrigacao()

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
            self._sincronizar_resumo_pendencias()      # a consulta falhou: o que estava aplicado continua sendo o anterior
            return False
        self._definir_erro_secao(0, None)
        self._sincronizar_resumo_pendencias(aplicou=True)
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
                destaque=True,
                ajustar_valor=True,
            ),
        ]
        self._montar_grades()
        self._com_cheque = ler_seguro(lambda: ids_obrigacoes_com_cheque(self.repo))[0] or frozenset()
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
        """Pagamento: tipo (selo com ícone e texto), data, beneficiário, conta e meio à esquerda; valor e situação à direita."""
        if item.inativo_financeiro:
            situacao = selo(item.situacao_rotulo, ft.Icons.CANCEL, cor=tema.ALERTA, fundo=tema.SUPERFICIE_ALERTA)
        elif item.pendente_compensacao:
            situacao = selo(item.situacao_rotulo, ft.Icons.HOURGLASS_EMPTY, cor=tema.ATENCAO, fundo=tema.SUPERFICIE_ATENCAO)
        else:
            situacao = selo(item.situacao_rotulo, ft.Icons.CHECK_CIRCLE, cor=tema.SUCESSO, fundo=tema.SUPERFICIE_SUCESSO)
        esquerda = [
            ft.Row([selo("Pagamento", ft.Icons.ARROW_UPWARD), ft.Text(item.data, color=tema.SECUNDARIO)], wrap=True,
                   spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS),
            ft.Text(f"{item.tipo_beneficiario_rotulo}: {item.beneficiario}", weight=PESO_SEMIBOLD,
                    size=tokens.TAM_TITULO_COMPONENTE, color=tema.TEXTO),
            ft.Text(f"Conta: {item.conta} · Meio de pagamento: {item.meio}", size=13, color=tema.SECUNDARIO),
            ft.Text(f"Categoria: {item.categoria} · {item.obrigacao_resumo}", size=13, color=tema.SECUNDARIO),
        ]
        if item.observacao:
            esquerda.append(ft.Text(f"Observação: {item.observacao}", size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        if item.detalhe_eventos:
            esquerda.append(ft.Text(item.detalhe_eventos, size=tokens.TAM_AUXILIAR, color=_cor_situacao_pagamento(item)))
        if item.vinculo:                                   # FIN-05C: substituto de uma retificação ou correção
            esquerda.append(ft.Text(item.vinculo, size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        direita = [ft.Text(item.valor, size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.TEXTO,
                           text_align=ft.TextAlign.RIGHT), situacao]
        # FIN-03/FIN-05C: só pagamento efetivo, sem cheque, aceita estorno, correção, anulação e retificação (o estado vem do
        # serviço de consulta); neutralizado não oferece nova neutralização, mas continua visível com o detalhe.
        if (self.ao_gerir_pagamento is not None and not item.inativo_financeiro and not item.eh_cheque
                and not item.pendente_compensacao):
            esquerda.append(ft.Row([
                ft.OutlinedButton("Estornar", icon=ft.Icons.UNDO, style=estilo_secundario(),
                                  tooltip="O dinheiro voltou: devolve o valor ao saldo na data informada",
                                  on_click=self._acao_pagamento(item, "estornar_fornecedor")),
                ft.OutlinedButton("Corrigir", icon=ft.Icons.EDIT, style=estilo_secundario(),
                                  tooltip="Estorna e registra outro pagamento, os dois na mesma data",
                                  on_click=self._acao_pagamento(item, "corrigir_fornecedor")),
                ft.OutlinedButton("Anular", icon=ft.Icons.BLOCK, style=estilo_secundario(),
                                  tooltip="Lançado por engano: deixa de valer desde a data original",
                                  on_click=self._acao_pagamento(item, "anular_fornecedor")),
                ft.OutlinedButton("Retificar", icon=ft.Icons.EDIT_CALENDAR, style=estilo_secundario(),
                                  tooltip="Dado errado (data, valor, conta ou meio): substitui desde a data original",
                                  on_click=self._acao_pagamento(item, "retificar_fornecedor")),
            ], wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS))
        return cartao_interno(ft.ResponsiveRow([
            ft.Column(esquerda, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
            ft.Column(direita, spacing=tokens.ESPACO_S, col={"xs": 12, "md": 4}, horizontal_alignment=ft.CrossAxisAlignment.END),
        ], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S), borda=ft.Border.all(1, tema.BORDA))

    def atualizar_historico(self) -> bool:
        self._historico_chave = None
        estado, erro_estado = ler_seguro(self.repo.carregar)
        if erro_estado:
            self._zerar_paginas()
            self.resumo_historico.value = ""
            self.resumo_historico.visible = False
            self.lista_historico.controls = [_cartao_erro(f"Não foi possível exibir o histórico: {erro_estado.mensagem}")]
            self.resumo_entradas.value = ""
            self.lista_entradas.controls = [ft.Text("Não foi possível exibir as entradas.", color=tema.SECUNDARIO)]
            self._definir_erro_secao(2, erro_estado.mensagem)
            return False
        visao, erro = ler_seguro(lambda: self.consultas.consultar_historico(
            data_inicio=self.filtro_hist_inicio.value or "",
            data_fim=self.filtro_hist_fim.value or "",
            tipo_beneficiario=self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS,
            conta_id=self.filtro_conta_historico.value,
            beneficiario_id=self.filtro_beneficiario.value,
        ))
        if erro:
            self._zerar_paginas()
            self.resumo_historico.value = ""
            self.resumo_historico.visible = False
            self.lista_historico.controls = [
                _cartao_erro(f"Não foi possível exibir o histórico: {erro.mensagem}")
            ]
            self._definir_erro_secao(2, erro.mensagem)
            self._sincronizar_resumo_historico()
            self.resumo_entradas.value = ""
            self.lista_entradas.controls = [ft.Text("Corrija o filtro para ver as entradas.", color=tema.SECUNDARIO)]
            return False
        self._definir_erro_secao(2, None)
        self._sincronizar_resumo_historico(aplicou=True)
        self.resumo_historico.visible = True
        self.resumo_historico.value = f"{visao.quantidade} pagamento(s) encontrado(s) no histórico."
        filtros = self._filtros_atuais()
        if filtros != self._filtros_vistos:            # filtro novo: volta para a primeira página
            self.pag_historico.reiniciar()
            self.pag_entradas.reiniciar()
            self._filtros_vistos = filtros
        self._itens_historico = tuple(visao.itens)
        if not self.atualizar_entradas():
            self._renderizar_pagamentos()          # os pagamentos continuam à vista; o cartão de erro das entradas fica
            return False
        self._renderizar_paginas()
        estado_final, erro_estado = ler_seguro(self.repo.carregar)
        if not erro_estado and (estado.revisao, estado.cabeca) == (estado_final.revisao, estado_final.cabeca):
            self._historico_chave = self._chave_historico(estado_final)
        return True

    def _filtros_atuais(self) -> tuple:
        return (self.filtro_hist_inicio.value or '', self.filtro_hist_fim.value or '',
                self.filtro_tipo_beneficiario.value, self.filtro_beneficiario.value, self.filtro_conta_historico.value)

    def _zerar_paginas(self) -> None:
        self._itens_historico = ()
        self._itens_entradas = ()
        self._aviso_entradas = None
        self._paginas_renderizadas = None
        self.pag_historico.esvaziar()               # falha transitória não faz o operador perder a página
        self.pag_entradas.esvaziar()

    def _renderizar_pagamentos(self) -> None:
        self.pag_historico.definir_total(len(self._itens_historico))
        itens = self.pag_historico.fatia(self._itens_historico)
        self.lista_historico.controls = [self._renderizar_item_historico(i) for i in itens] or [
            ft.Text("Nenhum pagamento encontrado para os filtros informados.", color=tema.SECUNDARIO)]
        if self.painel_gestao_pagamento is not None and self.gestao_pagamento_aberto():
            self.lista_historico.controls.insert(0, self.painel_gestao_pagamento)    # o painel aberto fica no topo da lista

    def _renderizar_paginas(self) -> None:
        """Materializa só os cartões da página atual de cada lista; totais e resumos já vêm do conjunto completo."""
        self._renderizar_pagamentos()
        if self._aviso_entradas is not None:
            self.pag_entradas.definir_total(0)
            self.lista_entradas.controls = [ft.Text(self._aviso_entradas, color=tema.SECUNDARIO)]
        else:
            self.pag_entradas.definir_total(len(self._itens_entradas))
            itens_e = self.pag_entradas.fatia(self._itens_entradas)
            self.lista_entradas.controls = [self._renderizar_entrada(i) for i in itens_e] or [
                ft.Text("Nenhuma entrada encontrada para os filtros informados.", color=tema.SECUNDARIO)]
            for painel_aberto in (self._correcao_painel, self._cancelamento_painel):
                if painel_aberto is not None:
                    self.lista_entradas.controls.insert(0, painel_aberto)
                    break
            else:
                if self._mensagem_entradas:           # junto da lista, onde o usuário está olhando
                    self.lista_entradas.controls.insert(0, ft.Text(self._mensagem_entradas, color=tema.SUCESSO,
                                                                   weight=PESO_SEMIBOLD))
        self._paginas_renderizadas = (self.pag_historico.pagina, self.pag_entradas.pagina)

    async def _ao_mudar_pagina(self) -> None:
        self.garantir_historico()
        self.page.update()

    def _chave_historico(self, estado):
        return (estado.revisao, estado.cabeca, self.filtro_hist_inicio.value or '', self.filtro_hist_fim.value or '',
                self.filtro_tipo_beneficiario.value, self.filtro_beneficiario.value, self.filtro_conta_historico.value)

    def garantir_historico(self) -> bool:
        estado, erro = ler_seguro(self.repo.carregar)
        if not erro and self._historico_chave == self._chave_historico(estado):
            if self._paginas_renderizadas != (self.pag_historico.pagina, self.pag_entradas.pagina):
                self._renderizar_paginas()          # só mudou a página: refatia os dados já consultados
            return True
        return self.atualizar_historico()

    def _renderizar_entrada(self, item) -> ft.Container:
        """Entrada: mesmo desenho do pagamento, com o selo de entrada e o valor à direita (sem sinal calculado pela interface)."""
        esquerda = [
            ft.Row([selo("Estorno de entrada" if item.valor_centavos < 0 else "Entrada", ft.Icons.ARROW_DOWNWARD, cor=tema.SUCESSO, fundo=tema.SUPERFICIE_SUCESSO),
                    ft.Text(item.data, color=tema.SECUNDARIO)], wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS),
            ft.Text(item.descricao, weight=PESO_SEMIBOLD, size=tokens.TAM_TITULO_COMPONENTE, color=tema.TEXTO),
            ft.Text(f"Conta: {item.conta} · Meio de recebimento: {item.meio}", size=13, color=tema.SECUNDARIO),
        ]
        if item.observacao:
            esquerda.append(ft.Text(f"Observação: {item.observacao}", size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO))
        if item.situacao == "ESTORNADA":
            esquerda.append(ft.Text("Entrada estornada", color=tema.SECUNDARIO))
        if item.corrige_id:
            esquerda.append(ft.Text("Corrige uma entrada anterior (estornada).", color=tema.SECUNDARIO))
        if item.situacao == "EFETIVA":
            esquerda.append(ft.Row([
                ft.OutlinedButton("Corrigir entrada", on_click=lambda _e: self._abrir_correcao(item)),
                ft.OutlinedButton("Cancelar entrada", on_click=lambda _e: self._abrir_cancelamento(item))],
                wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS))
        return cartao_interno(ft.ResponsiveRow([
            ft.Column(esquerda, spacing=tokens.ESPACO_XS, col={"xs": 12, "md": 8}),
            ft.Column([ft.Text(item.valor, size=tokens.TAM_TITULO_SECAO, weight=PESO_SEMIBOLD, color=tema.SECUNDARIO if item.valor_centavos < 0 else tema.SUCESSO,
                               text_align=ft.TextAlign.RIGHT)], col={"xs": 12, "md": 4},
                      horizontal_alignment=ft.CrossAxisAlignment.END),
        ], spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S), borda=ft.Border.all(1, tema.BORDA))

    def _abrir_cancelamento(self, item):
        self._correcao_painel = self._correcao_item = self._correcao_previa = None
        self._mensagem_entradas = ""
        self._cancelamento_item = item
        self._cancelamento_previa = None
        self._cancelamento_reconhecido = False
        self._cancelamento_operacao = str(uuid4())
        self._cancelamento_motivo.value = ""
        self._cancelamento_motivo.disabled = False
        self._mostrar_cancelamento()
        self._renderizar_paginas()
        self.page.update()

    def _mostrar_cancelamento(self, erro=""):
        item = self._cancelamento_item
        conteudo = [ft.Text("Cancelar entrada", weight=PESO_SEMIBOLD),
                    ft.Text(f"{item.descricao} · {item.valor} · {item.data} · {item.conta}"),
                    self._cancelamento_motivo]
        previa = self._cancelamento_previa
        acoes = []
        if previa is None:
            acoes.append(ft.OutlinedButton("Ver prévia", on_click=self._gerar_previa_cancelamento))
        else:
            conta = previa.contas[0]
            conteudo.extend([ft.Text(f"Data do estorno: {previa.data:%d/%m/%Y} · valor: {item.valor}"),
                             ft.Text(f"Saldo hoje: {formatar_reais(conta.hoje_antes)} → {formatar_reais(conta.hoje_depois)}"),
                             ft.Text("A operação cria ou agrava saldo negativo." if previa.exige_confirmacao else "Confira os dados antes de confirmar.")])
            if previa.exige_confirmacao:
                conteudo.append(ft.Checkbox(label="Reconheço o risco de saldo negativo", value=self._cancelamento_reconhecido,
                                            on_change=self._reconhecer_cancelamento))
            if conta.pior_data:
                conteudo.append(ft.Text(f"Pior saldo em {conta.pior_data:%d/%m/%Y}: {formatar_reais(conta.pior_antes)} → {formatar_reais(conta.pior_depois)}"))
            acoes.append(ft.Button("Confirmar cancelamento", on_click=self._confirmar_cancelamento,
                                   disabled=previa.exige_confirmacao and not self._cancelamento_reconhecido))
        if erro:
            conteudo.append(ft.Text(erro, color=tema.SECUNDARIO))
        acoes.append(ft.TextButton("Fechar", on_click=self._fechar_cancelamento))
        conteudo.append(ft.Row(acoes, wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS))
        self._cancelamento_painel = cartao_interno(ft.Column(conteudo))

    def _gerar_previa_cancelamento(self, _e):
        self._cancelamento_reconhecido = False
        previa, erro = ler_seguro(lambda: self._cancelar_entrada_servico.previa_cancelamento_entrada(
            entrada_id=self._cancelamento_item.entrada_id, data=self._hoje(), motivo=self._cancelamento_motivo.value or ""))
        self._cancelamento_previa = previa if not erro else None
        self._cancelamento_motivo.disabled = not bool(erro)
        self._mostrar_cancelamento(erro.mensagem if erro else "")
        self._renderizar_paginas()
        self.page.update()

    def _confirmar_cancelamento(self, _e):
        previa = self._cancelamento_previa
        if previa is None or (previa.exige_confirmacao and not self._cancelamento_reconhecido):
            return
        resultado, erro = ler_seguro(lambda: self._cancelar_entrada_servico.cancelar_entrada(
            operation_id=self._cancelamento_operacao, previa=previa, confirmacao=previa.token))
        if erro:
            if erro.previa_obsoleta:
                self._cancelamento_previa = None
                self._cancelamento_motivo.disabled = False
            self._mostrar_cancelamento(erro.mensagem)
            self._renderizar_paginas()
        else:
            self._cancelamento_painel = self._cancelamento_item = self._cancelamento_previa = None
            self._historico_chave = None
            self.atualizar_historico()
            self.atualizar_posicao()
            self._mensagem_entradas = "Entrada cancelada com sucesso."
            self.status.value = self._mensagem_entradas
            self.status.visible = True
            self._renderizar_paginas()
        self.page.update()

    def _reconhecer_cancelamento(self, e):
        self._cancelamento_reconhecido = e.control.value is True
        self._mostrar_cancelamento()
        self._renderizar_paginas()
        self.page.update()

    def _fechar_cancelamento(self, _e):
        self._cancelamento_painel = self._cancelamento_item = self._cancelamento_previa = None
        self._renderizar_paginas()
        self.page.update()

    # ------------------------------------------------------------------ FIN-06B.1: correção e retificação de entrada
    def _abrir_correcao(self, item):
        self._cancelamento_painel = self._cancelamento_item = self._cancelamento_previa = None
        self._mensagem_entradas = ""
        self._correcao_item, self._correcao_previa, self._correcao_reconhecido = item, None, False
        self._correcao_operacao = str(uuid4())
        cad, erro = ler_seguro(lambda: cadastros_de_movimentacao(self.repo))
        c = self._correcao_campos
        contas, meios = (cad.contas, cad.meios_entrada) if cad is not None else ((), ())
        c["conta"].options = [ft.dropdown.Option(key=o.id, text=o.nome) for o in contas]
        c["meio"].options = [ft.dropdown.Option(key=o.id, text=o.nome) for o in meios]
        c["conta"].value = item.conta_id if item.conta_id in {o.id for o in contas} else None
        c["meio"].value = item.meio_id if item.meio_id in {o.id for o in meios} else None
        c["descricao"].value, c["observacao"].value, c["motivo"].value = item.descricao, item.observacao, ""
        c["valor"].value = f"{item.valor_centavos // 100},{item.valor_centavos % 100:02d}"
        self._correcao_modalidade.value = MODALIDADE_CORRECAO
        c["data"].value = formatar_data(self._hoje())
        self._mostrar_correcao(erro.mensagem if erro else "")
        self._renderizar_paginas()
        self.page.update()

    def abrir_correcao_de_entrada(self, entrada_id: str) -> bool:
        """RC-05: abre a correção de uma entrada vinda do extrato. Os filtros do Histórico não podem escondê-la: voltam ao padrão."""
        self.filtro_tipo_beneficiario.value = TIPO_BENEFICIARIO_TODOS
        self._atualizar_opcoes_beneficiario()
        self.filtro_beneficiario.value = CHAVE_TODOS
        self.filtro_conta_historico.value = CHAVE_TODOS
        self.filtro_hist_inicio.value = self.filtro_hist_fim.value = ""
        self.garantir_historico()
        item = next((i for i in self._itens_entradas if i.entrada_id == entrada_id), None)
        if item is None:
            self._mensagem_entradas = "Esta entrada não está no histórico. Atualize a tela e tente de novo."
            self._renderizar_paginas()
            self.page.update()
            return False
        self._abrir_correcao(item)
        return True

    def _mudar_modalidade_correcao(self, _e):
        """A data sugerida acompanha a modalidade: a correção usa hoje; a retificação, a data da entrada original."""
        item = self._correcao_item
        if item is None:
            return
        self._correcao_previa, self._correcao_reconhecido = None, False
        if self._correcao_modalidade.value == MODALIDADE_RETIFICACAO:
            self._correcao_campos["data"].value = item.data
        else:
            self._correcao_campos["data"].value = formatar_data(self._hoje())
        self._mostrar_correcao()
        self._renderizar_paginas()
        self.page.update()

    def _mostrar_correcao(self, erro=""):
        item, previa, c = self._correcao_item, self._correcao_previa, self._correcao_campos
        travado = previa is not None                    # com prévia aberta, os campos não mudam (a prévia é selada)
        for campo in (self._correcao_modalidade, *c.values()):
            campo.disabled = travado
        conteudo = [ft.Text("Corrigir entrada", weight=PESO_SEMIBOLD),
                    ft.Text(f"Original: {item.descricao} · {item.valor} · {item.data} · {item.conta} · {item.meio}"),
                    ft.Text("A entrada original é preservada e estornada por inteiro; uma nova entrada a substitui. "
                            "Nada é apagado.", size=tokens.TAM_AUXILIAR, color=tema.SECUNDARIO),
                    self._correcao_modalidade, c["descricao"], c["valor"], c["data"], c["conta"], c["meio"],
                    c["observacao"], c["motivo"]]
        acoes = []
        if previa is None:
            acoes.append(ft.OutlinedButton("Ver prévia", on_click=self._gerar_previa_correcao))
        else:
            conteudo.append(ft.Text(f"Estorno da original em {previa.data_estorno:%d/%m/%Y}; "
                                    f"nova entrada de {formatar_reais(previa.valor_centavos)} em {previa.data:%d/%m/%Y}."))
            for conta in previa.contas:
                conteudo.append(ft.Text(f"{conta.nome}: saldo hoje {formatar_reais(conta.hoje_antes)} → "
                                        f"{formatar_reais(conta.hoje_depois)}"))
                if conta.pior_data:
                    conteudo.append(ft.Text(f"Pior saldo em {conta.nome} em {conta.pior_data:%d/%m/%Y}: "
                                            f"{formatar_reais(conta.pior_antes)} → {formatar_reais(conta.pior_depois)}"))
            conteudo.append(ft.Text("A operação cria ou agrava saldo negativo." if previa.exige_confirmacao
                                    else "Confira os dados antes de confirmar."))
            if previa.exige_confirmacao:
                conteudo.append(ft.Checkbox(label="Reconheço o risco de saldo negativo", value=self._correcao_reconhecido,
                                            on_change=self._reconhecer_correcao))
            acoes.append(ft.Button("Confirmar correção", on_click=self._confirmar_correcao,
                                   disabled=previa.exige_confirmacao and not self._correcao_reconhecido))
            acoes.append(ft.OutlinedButton("Editar dados", on_click=self._editar_correcao))
        if erro:
            conteudo.append(ft.Text(erro, color=tema.ALERTA))
        acoes.append(ft.TextButton("Fechar", on_click=self._fechar_correcao))
        conteudo.append(ft.Row(acoes, wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_XS))
        self._correcao_painel = cartao_interno(ft.Column(conteudo))

    def _gerar_previa_correcao(self, _e):
        c = self._correcao_campos
        self._correcao_reconhecido = False

        def consultar():
            return self._cancelar_entrada_servico.previa_correcao_entrada(
                modalidade=self._correcao_modalidade.value or "", entrada_id=self._correcao_item.entrada_id,
                data=converter_data(c["data"].value or ""), conta_id=c["conta"].value or "", meio_id=c["meio"].value or "",
                valor_centavos=converter_reais(c["valor"].value or ""), descricao=c["descricao"].value or "",
                observacao=c["observacao"].value or "", motivo=c["motivo"].value or "")

        previa, erro = ler_seguro(consultar)
        self._correcao_previa = previa if not erro else None
        self._mostrar_correcao(erro.mensagem if erro else "")
        self._renderizar_paginas()
        self.page.update()

    def _editar_correcao(self, _e):
        self._correcao_previa, self._correcao_reconhecido = None, False
        self._mostrar_correcao()
        self._renderizar_paginas()
        self.page.update()

    def _reconhecer_correcao(self, e):
        self._correcao_reconhecido = e.control.value is True
        self._mostrar_correcao()
        self._renderizar_paginas()
        self.page.update()

    def _confirmar_correcao(self, _e):
        previa = self._correcao_previa
        if previa is None or (previa.exige_confirmacao and not self._correcao_reconhecido):
            return
        _, erro = ler_seguro(lambda: self._cancelar_entrada_servico.corrigir_entrada(
            operation_id=self._correcao_operacao, previa=previa, confirmacao=previa.token))
        if erro:
            if erro.previa_obsoleta:
                self._correcao_previa = None
            self._mostrar_correcao(erro.mensagem)
            self._renderizar_paginas()
        else:
            self._correcao_painel = self._correcao_item = self._correcao_previa = None
            self._historico_chave = None
            self.atualizar_historico()
            self.atualizar_posicao()
            self._mensagem_entradas = ("Retificação registrada com sucesso." if previa.modalidade == MODALIDADE_RETIFICACAO
                                       else "Correção registrada com sucesso.")
            self.status.value = self._mensagem_entradas
            self.status.visible = True
            self._renderizar_paginas()
        self.page.update()

    def _fechar_correcao(self, _e):
        self._correcao_painel = self._correcao_item = self._correcao_previa = None
        self._renderizar_paginas()
        self.page.update()

    def atualizar_entradas(self) -> bool:
        """Entradas no mesmo período e conta do histórico. Não têm beneficiário: com filtro de beneficiário, não se aplicam."""
        if ((self.filtro_tipo_beneficiario.value or TIPO_BENEFICIARIO_TODOS) != TIPO_BENEFICIARIO_TODOS
                or (self.filtro_beneficiario.value or CHAVE_TODOS) != CHAVE_TODOS):
            self.resumo_entradas.value = ""
            self._itens_entradas = ()
            self._aviso_entradas = "As entradas não têm beneficiário. Para vê-las, escolha todos os beneficiários."
            return True
        visao, erro = ler_seguro(lambda: self.consultas.consultar_entradas(
            data_inicio=self.filtro_hist_inicio.value or "",
            data_fim=self.filtro_hist_fim.value or "",
            conta_id=self.filtro_conta_historico.value,
        ))
        if erro:
            self.resumo_entradas.value = ""
            self._itens_entradas = ()
            self.pag_entradas.esvaziar()
            self.lista_entradas.controls = [_cartao_erro(f"Não foi possível exibir as entradas: {erro.mensagem}")]
            return False
        self.resumo_entradas.value = f"{visao.quantidade} entrada(s) · total {visao.total}."
        self._itens_entradas = tuple(visao.itens)
        self._aviso_entradas = None
        return True

    def carregar(self, *, incluir_historico: bool = True, incluir_pendencias: bool = True,
                 incluir_posicao: bool = True) -> None:
        if not (self.referencia.value or "").strip():
            hoje_fmt, erro = ler_seguro(self.consultas.data_hoje_formatada)
            if erro:
                self.informar_erro(erro)
                return
            self.referencia.value = hoje_fmt
        if self.carregar_opcoes_filtros():
            self.limpar_status()
        if incluir_pendencias:
            self.atualizar_pendencias()
        if incluir_posicao:
            self.atualizar_posicao()
        if incluir_historico:
            self.garantir_historico()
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
        self.garantir_historico()
        self.page.update()

    async def aplicar_filtros_historico(self, e) -> None:
        self.garantir_historico()
        self.page.update()

    async def limpar_filtros_historico(self, e) -> None:
        self.filtro_tipo_beneficiario.value = TIPO_BENEFICIARIO_TODOS
        self._atualizar_opcoes_beneficiario()
        self.filtro_beneficiario.value = CHAVE_TODOS
        self.filtro_conta_historico.value = CHAVE_TODOS
        self.filtro_hist_inicio.value = ""
        self.filtro_hist_fim.value = ""
        self.garantir_historico()
        self.page.update()

    def mostrar_secao(self, indice: int, titulo: str | None = None, descricao: str | None = None) -> None:
        """Mostra a seção ``indice`` sem consultar nem atualizar a página (usada também pelo shell das áreas financeiras: Início, Movimentações e Pendências)."""
        self.indice_secao = indice
        for n, secao in enumerate(self.secoes):
            secao.visible = n == indice
        padrao_titulo, padrao_descricao = METADATA_SECOES[indice]
        self.titulo_secao.value = titulo or padrao_titulo
        self.descricao_secao.value = descricao or padrao_descricao
        self.descricao_secao.visible = indice == 2        # só o Histórico precisa da explicação da data (cabeçalho compacto nas demais)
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
                self.garantir_historico()
            self._sincronizar_status_ativo()
            self.page.update()
        return escolher

    def navegar_movimentacoes(self, indice: int):
        """Sub-abas da área Movimentações: o título da área não muda, só o que ela mostra."""
        async def escolher(e):
            self.mostrar_secao(indice, "Movimentações")
            if indice == 2:
                self.garantir_historico()
            elif indice == SECAO_TRANSFERENCIA and self.ao_abrir_transferencias is not None:
                self.ao_abrir_transferencias()
            self._sincronizar_status_ativo()
            self.page.update()
        return escolher

    def construir_conteudo(self, *, incluir_historico: bool = True) -> ft.Column:
        self.carregar(incluir_historico=incluir_historico)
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

        self.filtros_pendencias.corpo.controls = [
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
        ]
        self._sincronizar_resumo_pendencias()
        secao_pendencias = ft.Column([
            self.resumo_pendencias,
            self.filtros_pendencias.painel,
            painel("Obrigações de fornecedores", [self.lista_pendencias], acao=self.btn_nova_obrigacao),
        ], spacing=tokens.ESPACO_L, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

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

        self.filtros_historico.corpo.controls = [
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
        ]
        self._sincronizar_resumo_historico()
        secao_historico = ft.Column([
            self.filtros_historico.painel,
            painel("Pagamentos registrados", [self.resumo_historico, self.pag_historico.barras[0], self.lista_historico,
                                             self.pag_historico.barras[1]]),
            painel("Entradas registradas", [self.resumo_entradas, self.pag_entradas.barras[0], self.lista_entradas,
                                           self.pag_entradas.barras[1]]),
        ], spacing=16, visible=False, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

        self.secoes = [secao_pendencias, secao_posicao, secao_historico]
        if self.formulario_entrada is not None and self.formulario_obrigacao is not None:
            for formulario in (self.formulario_entrada, self.formulario_obrigacao):
                self.secoes.append(ft.Column([formulario], spacing=16, visible=False,
                                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH))
            abas = [(2, "Histórico", ft.Icons.HISTORY),
                    (SECAO_ENTRADA, "Registrar entrada", ft.Icons.ADD_CIRCLE_OUTLINE),
                    (SECAO_OBRIGACAO, "Registrar obrigação", ft.Icons.NOTE_ADD_OUTLINED)]
            if self.painel_transferencias is not None:
                self.secoes.append(ft.Column([self.painel_transferencias], spacing=16, visible=False,
                                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH))
                abas.append((SECAO_TRANSFERENCIA, "Transferências", ft.Icons.SWAP_HORIZ))
            self.sub_botoes = {indice: aba(texto, self.navegar_movimentacoes(indice), icone=icone)
                               for indice, texto, icone in abas}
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
                self.status,
                *([self.bloco_inicio] if self.bloco_inicio is not None else []),
                self.barra_referencia,
                *self.secoes,
                *([self.atalhos_inicio] if getattr(self, 'atalhos_inicio', None) is not None else []),
                self.aviso_escopo,
            ],
            spacing=tokens.ESPACO_M,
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
