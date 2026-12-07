"""Adaptadores puros para as consultas financeiras centralizadas (DEV-01C2). Sem Flet, sem SQL, sem ``float``.

Convertem parâmetros textuais da interface (datas ``dd/mm/aaaa``, opções de filtro) para o serviço de aplicação
``ServicoConsultasFinanceiras`` e devolvem visões imutáveis já formatadas em português, com centavos inteiros e textos
explícitos de situação (nunca dependendo apenas de cor). Nenhum cálculo financeiro é feito aqui.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao.consultas_financeiras import (
    JANELA_TODAS,
    SITUACAO_CHEQUE_CANCELADO,
    SITUACAO_CHEQUE_COMPENSADO,
    SITUACAO_CHEQUE_DEVOLVIDO,
    SITUACAO_CHEQUE_EMITIDO,
    SITUACAO_PAGAMENTO_ATIVO,
    SITUACAO_PAGAMENTO_ESTORNADO,
    SITUACAO_TODAS,
    TIPO_BENEFICIARIO_TODOS,
    TIPO_FORNECEDOR,
    TIPO_FUNCIONARIO,
    EventoChequeHistorico,
    ItemPendencia,
    ServicoConsultasFinanceiras,
)
from ..aplicacao import consultas_financeiras as cf
from ..aplicacao import vinculos_financeiros as vf
from ..aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .formatacao import converter_data, formatar_data, formatar_reais

CHAVE_TODOS = "__todos__"

ROTULOS_ESTADO_OBRIGACAO = {
    "PENDENTE": "Pendente",
    "PARCIAL": "Pagamento parcial",
    "EM_COMPENSACAO": "Em compensação (cheque emitido)",
    "QUITADA": "Quitada",
    "CANCELADA": "Cancelada",
}

ROTULOS_SITUACAO_PAGAMENTO = {
    SITUACAO_PAGAMENTO_ATIVO: "Ativo (efetivado)",
    SITUACAO_PAGAMENTO_ESTORNADO: "Estornado",
    SITUACAO_CHEQUE_EMITIDO: "Cheque emitido (a compensar)",
    SITUACAO_CHEQUE_COMPENSADO: "Cheque compensado",
    SITUACAO_CHEQUE_DEVOLVIDO: "Cheque devolvido",
    SITUACAO_CHEQUE_CANCELADO: "Cheque cancelado",
}

ROTULOS_TIPO_EVENTO_CHEQUE = {
    "COMPENSACAO": "Compensação",
    "DEVOLUCAO": "Devolução",
    "CANCELAMENTO": "Cancelamento",
}

OPCOES_JANELA = (
    (JANELA_TODAS, "Todas as janelas"),
    ("vencida", "Vencidas"),
    ("hoje", "Vencem hoje"),
    ("proximos_7", "Próximos 7 dias"),
    ("proximos_30", "Próximos 30 dias"),
)

OPCOES_SITUACAO_PENDENCIA = (
    (SITUACAO_TODAS, "Todas as situações"),
    ("PENDENTE", "Pendente"),
    ("PARCIAL", "Pagamento parcial"),
    ("EM_COMPENSACAO", "Em compensação"),
    ("QUITADA", "Quitada"),
    ("CANCELADA", "Cancelada"),
)

OPCOES_TIPO_BENEFICIARIO = (
    (TIPO_BENEFICIARIO_TODOS, "Todos os beneficiários"),
    (TIPO_FORNECEDOR, "Fornecedores"),
    (TIPO_FUNCIONARIO, "Funcionários"),
)


@dataclass(frozen=True)
class OpcaoFiltro:
    id: str
    rotulo: str
    ativo: bool = True
    tipo_beneficiario: str | None = None


@dataclass(frozen=True)
class FiltrosConsultaVisao:
    fornecedores: tuple[OpcaoFiltro, ...]
    contas: tuple[OpcaoFiltro, ...]
    beneficiarios: tuple[OpcaoFiltro, ...]


@dataclass(frozen=True)
class PosicaoContaVisao:
    conta_id: str
    nome: str
    natureza_conta: str
    situacao_cadastro: str
    ativo: bool
    saldo_real: str
    saldo_real_centavos: int
    cheques_a_compensar: str
    cheques_a_compensar_centavos: int
    saldo_apos_cheques: str
    saldo_apos_cheques_centavos: int
    observacao_saldo: str
    alerta: bool


@dataclass(frozen=True)
class PosicaoFinanceiraVisao:
    referencia: str
    contas: tuple[PosicaoContaVisao, ...]
    saldo_real_consolidado: str
    saldo_real_consolidado_centavos: int
    cheques_a_compensar_total: str
    cheques_a_compensar_total_centavos: int
    total_pendencias_fornecedores: str
    total_pendencias_fornecedores_centavos: int
    disponivel_operacional: str
    disponivel_operacional_centavos: int
    situacao_disponivel: str
    disponivel_negativo: bool


@dataclass(frozen=True)
class LinhaPendenciaVisao:
    obrigacao_id: str
    obrigacao_codigo: str
    fornecedor_id: str
    fornecedor: str
    categoria: str
    descricao: str
    condicao: str
    data_origem: str
    vencimento: str
    valor_original: str
    valor_original_centavos: int
    total_pago_liquido: str
    total_pago_liquido_centavos: int
    cheques_pendentes: str
    cheques_pendentes_centavos: int
    saldo_aberto: str
    saldo_aberto_centavos: int
    estado_codigo: str
    estado_rotulo: str
    janela_rotulo: str
    vencida: bool
    em_aberto: bool
    detalhe_cancelamento: str | None


@dataclass(frozen=True)
class PendenciasVisao:
    referencia: str
    itens: tuple[LinhaPendenciaVisao, ...]
    quantidade: int
    saldo_aberto_filtrado: str
    saldo_aberto_filtrado_centavos: int
    total_pendencias_fornecedores: str
    total_pendencias_fornecedores_centavos: int


@dataclass(frozen=True)
class LinhaHistoricoPagamentoVisao:
    pagamento_id: str
    data: str
    valor: str
    valor_centavos: int
    conta_id: str
    conta: str
    meio: str
    eh_cheque: bool
    tipo_beneficiario_codigo: str
    tipo_beneficiario_rotulo: str
    beneficiario_id: str
    beneficiario: str
    categoria: str
    obrigacao_id: str | None
    obrigacao_resumo: str
    observacao: str
    situacao_codigo: str
    situacao_rotulo: str
    inativo_financeiro: bool                 # estornado, cheque devolvido ou cheque cancelado
    pendente_compensacao: bool               # cheque emitido ainda não compensado
    detalhe_eventos: str | None
    # FIN-05C: natureza da neutralização (ServicoVinculosFinanceiros), nunca inferida pelas datas; None se o pagamento é efetivo
    natureza: str | None = None
    vinculo: str | None = None               # "Substitui o pagamento de ..." / "Substituído pelo pagamento de ..."


@dataclass(frozen=True)
class HistoricoPagamentosVisao:
    itens: tuple[LinhaHistoricoPagamentoVisao, ...]
    quantidade: int


@dataclass(frozen=True)
class LinhaEntradaVisao:
    entrada_id: str
    data: str
    valor: str
    valor_centavos: int
    conta: str
    meio: str
    descricao: str
    observacao: str
    situacao: str = "EFETIVA"
    conta_id: str = ""
    meio_id: str = ""
    corrige_id: str | None = None


@dataclass(frozen=True)
class HistoricoEntradasVisao:
    itens: tuple[LinhaEntradaVisao, ...]
    quantidade: int
    total: str
    total_centavos: int


# ------------------------------------------------------------------ extrato individual da conta (FIN-01B)
# RC-05: que fluxo de correção cada tipo de linha do extrato abre (cheque, estornos e informativas não abrem nenhum).
ACAO_ENTRADA, ACAO_PAGAMENTO, ACAO_TRANSFERENCIA = "entrada", "pagamento", "transferencia"
ACAO_DO_EXTRATO = {
    cf.EXTRATO_ENTRADA: ACAO_ENTRADA,
    cf.EXTRATO_PAGAMENTO_FORNECEDOR: ACAO_PAGAMENTO,
    cf.EXTRATO_PAGAMENTO_FUNCIONARIO: ACAO_PAGAMENTO,
    cf.EXTRATO_TRANSFERENCIA_RECEBIDA: ACAO_TRANSFERENCIA,
    cf.EXTRATO_TRANSFERENCIA_ENVIADA: ACAO_TRANSFERENCIA,
}

ROTULOS_EXTRATO = {
    cf.EXTRATO_ENTRADA: "Entrada",
    cf.EXTRATO_PAGAMENTO_FORNECEDOR: "Pagamento a fornecedor",
    cf.EXTRATO_PAGAMENTO_FUNCIONARIO: "Pagamento a funcionário",
    cf.EXTRATO_ESTORNO_PAGAMENTO: "Estorno de pagamento",
    cf.EXTRATO_ESTORNO_ENTRADA: "Estorno de entrada",
    cf.EXTRATO_TRANSFERENCIA_RECEBIDA: "Transferência recebida",
    cf.EXTRATO_TRANSFERENCIA_ENVIADA: "Transferência enviada",
    cf.EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA: "Estorno de transferência recebida",
    cf.EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA: "Estorno de transferência enviada",
    cf.EXTRATO_CHEQUE_EMITIDO: "Cheque emitido",
    cf.EXTRATO_CHEQUE_COMPENSADO: "Cheque compensado",
    cf.EXTRATO_CHEQUE_DEVOLVIDO_APOS_COMPENSACAO: "Cheque devolvido após compensação",
    cf.EXTRATO_CHEQUE_CANCELADO: "Cheque cancelado",
    cf.EXTRATO_CHEQUE_DEVOLVIDO: "Cheque devolvido",
}


@dataclass(frozen=True)
class LinhaExtratoVisao:
    data: str
    tipo: str                     # rótulo em português
    descricao: str
    entrada: str                  # "" quando não há entrada nesta linha
    saida: str                    # "" quando não há saída nesta linha
    saldo: str
    informativa: bool
    nota: str                     # só nas informativas: o valor do cheque e a frase de que o saldo não muda
    origem_id: str = ""           # RC-05: id do lançamento de origem (entrada, pagamento ou transferência)
    acao: str = ""                # RC-05: "entrada", "pagamento" ou "transferencia" quando a linha admite correção; senão vazio


@dataclass(frozen=True)
class ExtratoVisao:
    conta_id: str
    nome: str
    tipo_conta: str
    situacao: str
    data_abertura: str
    saldo_abertura: str
    referencia: str
    periodo: str                  # "dd/mm/aaaa a dd/mm/aaaa"
    com_filtro: bool
    rotulo_saldo_anterior: str    # "Saldo de abertura" se o período começa na abertura; senão "Saldo anterior ao período"
    saldo_anterior: str
    total_entradas: str
    total_saidas: str
    saldo_final: str
    saldo_final_centavos: int
    saldo_atual: str
    saldo_atual_centavos: int
    cheques_a_compensar: str      # "" quando não há
    linhas: tuple[LinhaExtratoVisao, ...]
    revisao: int
    cabeca: str


def _rotular_opcoes(itens, prefixo_tipo: str | None = None) -> tuple[OpcaoFiltro, ...]:
    base = []
    for item in itens:
        sufixo = "" if item.ativo else " · Inativo"
        prefixo = f"{prefixo_tipo}: " if prefixo_tipo else ""
        base.append(f"{prefixo}{item.nome}{sufixo}")
    totais = {r: base.count(r) for r in set(base)}
    vistos: dict[str, int] = {}
    saida = []
    for item, rotulo in zip(itens, base):
        vistos[rotulo] = vistos.get(rotulo, 0) + 1
        final = f"{rotulo} ({vistos[rotulo]})" if totais[rotulo] > 1 else rotulo
        saida.append(OpcaoFiltro(item.id, final, item.ativo, None))
    return tuple(saida)


def _data_opcional(texto: str | None) -> date | None:
    if texto is None or not texto.strip():
        return None
    return converter_data(texto)


def _id_opcional(chave: str | None) -> str | None:
    if chave is None or not chave.strip() or chave == CHAVE_TODOS:
        return None
    return chave.strip()


def _rotulo_janela(item: ItemPendencia) -> str:
    if not item.em_aberto:
        return "Sem saldo pendente"
    if "vencida" in item.janelas_vencimento:
        return "Vencida"
    if "hoje" in item.janelas_vencimento:
        return "Vence hoje"
    if "proximos_7" in item.janelas_vencimento:
        return "Próximos 7 dias"
    if "proximos_30" in item.janelas_vencimento:
        return "Próximos 30 dias"
    return "Acima de 30 dias"


def _formatar_eventos_cheque(
    numero: str | None,
    bom_para: date | None,
    eventos: tuple[EventoChequeHistorico, ...],
) -> str | None:
    partes = []
    if numero:
        partes.append(f"Cheque nº {numero}")
    if bom_para:
        partes.append(f"Bom para {formatar_data(bom_para)}")
    for ev in eventos:
        rotulo = ROTULOS_TIPO_EVENTO_CHEQUE.get(ev.tipo_evento, ev.tipo_evento)
        trecho = f"{rotulo} em {formatar_data(ev.data)}"
        if ev.motivo:
            trecho += f" ({ev.motivo})"
        partes.append(trecho)
    return " · ".join(partes) if partes else None


ROTULOS_NATUREZA = {
    vf.ESTORNO: "Estorno", vf.ANULACAO: "Anulação", vf.RETIFICACAO: "Retificação", vf.CORRECAO: "Correção",
    vf.CANCELAMENTO_OBRIGACAO: "Cancelamento da obrigação", vf.INDETERMINADA: "Estorno sem classificação histórica",
}
ROTULOS_NATUREZA_SITUACAO = {
    vf.ESTORNO: "Estornado", vf.ANULACAO: "Anulado", vf.RETIFICACAO: "Retificado", vf.CORRECAO: "Corrigido",
    vf.CANCELAMENTO_OBRIGACAO: "Estornado (obrigação cancelada)", vf.INDETERMINADA: "Estornado",
}


def _texto_neutralizacao(neut, motivo: str) -> str:
    """Texto do registro neutralizado conforme a natureza devolvida pelo serviço de vínculos (nunca pela coincidência de datas).
    ``indeterminada`` é ausência legítima de classificação histórica: nada é inventado."""
    if neut is None or neut.natureza == vf.INDETERMINADA:          # o texto de sempre, sem natureza
        return f"Estornado em {formatar_data(neut.data_neutralizacao)}: {motivo}" if neut else f"Estornado: {motivo}"
    data_n = formatar_data(neut.data_neutralizacao)
    if neut.natureza == vf.ANULACAO:
        return f"Anulado desde a data original ({data_n}): {motivo}"
    if neut.natureza in (vf.RETIFICACAO, vf.CORRECAO):
        acao = "Retificado" if neut.natureza == vf.RETIFICACAO else f"Corrigido em {data_n}"
        sub = f"substituído pelo pagamento de {formatar_data(neut.data_substituto)}" if neut.data_substituto else "substituído"
        return f"{acao}: {sub}. Motivo: {motivo}"
    if neut.natureza == vf.CANCELAMENTO_OBRIGACAO:
        return f"Estornado pelo cancelamento da obrigação em {data_n}: {motivo}"
    return f"Estornado em {data_n}: {motivo}"


def _coerente_com_vinculos(itens, vinculos: dict) -> bool:
    """Os pagamentos não-cheque estornados da consulta são exatamente os neutralizados nos vínculos, com a mesma data."""
    for i in itens:
        if i.eh_cheque:
            continue
        n = vinculos.get(i.pagamento_id)
        if (i.estorno_data is None) != (n is None) or (n is not None and n.data_neutralizacao != i.estorno_data):
            return False
    return True


class AdaptadorConsultasFinanceiras:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self._hoje = hoje
        self._svc = ServicoConsultasFinanceiras(repo, hoje=hoje)
        self._vinculos = ServicoVinculosFinanceiros(repo)

    def data_hoje_formatada(self) -> str:
        return formatar_data(self._hoje())

    def carregar_filtros(self) -> FiltrosConsultaVisao:
        cad = self._svc.listar_cadastros(incluir_inativos=True)
        fornecedores = _rotular_opcoes(cad.fornecedores)
        contas = _rotular_opcoes(cad.contas)
        ben_forn = tuple(
            OpcaoFiltro(o.id, o.rotulo, o.ativo, TIPO_FORNECEDOR)
            for o in _rotular_opcoes(cad.fornecedores, "Fornecedor")
        )
        ben_func = tuple(
            OpcaoFiltro(o.id, o.rotulo, o.ativo, TIPO_FUNCIONARIO)
            for o in _rotular_opcoes(cad.funcionarios, "Funcionário")
        )
        return FiltrosConsultaVisao(fornecedores, contas, ben_forn + ben_func)

    def consultar_posicao(self, *, referencia: str = "") -> PosicaoFinanceiraVisao:
        pos = self._svc.posicao_financeira(referencia=_data_opcional(referencia))
        contas = []
        for c in pos.contas:
            if c.saldo_real_centavos < 0:
                obs_saldo, alerta = "Saldo bancário real negativo", True
            elif c.saldo_apos_cheques_centavos < 0:
                obs_saldo, alerta = "Saldo insuficiente após cheques emitidos", True
            elif c.cheques_a_compensar_centavos > 0:
                obs_saldo, alerta = "Possui cheques emitidos pendentes de compensação", False
            else:
                obs_saldo, alerta = "Sem cheques pendentes; saldo não negativo", False
            contas.append(PosicaoContaVisao(
                c.conta_id,
                c.nome,
                c.natureza_conta,
                "Ativa" if c.ativo else "Inativa",
                c.ativo,
                formatar_reais(c.saldo_real_centavos),
                c.saldo_real_centavos,
                formatar_reais(c.cheques_a_compensar_centavos),
                c.cheques_a_compensar_centavos,
                formatar_reais(c.saldo_apos_cheques_centavos),
                c.saldo_apos_cheques_centavos,
                obs_saldo,
                alerta,
            ))
        disp_neg = pos.disponivel_operacional_centavos < 0
        sit_disp = (
            "Atenção: disponível operacional consolidado negativo após cheques e pendências"
            if disp_neg
            else "Disponível operacional consolidado suficiente para cheques e pendências atuais"
        )
        return PosicaoFinanceiraVisao(
            formatar_data(pos.referencia),
            tuple(contas),
            formatar_reais(pos.saldo_real_consolidado_centavos),
            pos.saldo_real_consolidado_centavos,
            formatar_reais(pos.cheques_a_compensar_total_centavos),
            pos.cheques_a_compensar_total_centavos,
            formatar_reais(pos.total_pendencias_fornecedores_centavos),
            pos.total_pendencias_fornecedores_centavos,
            formatar_reais(pos.disponivel_operacional_centavos),
            pos.disponivel_operacional_centavos,
            sit_disp,
            disp_neg,
        )

    def consultar_pendencias(
        self,
        *,
        referencia: str = "",
        fornecedor_id: str | None = None,
        vencimento_inicio: str = "",
        vencimento_fim: str = "",
        janela: str = JANELA_TODAS,
        situacao: str = SITUACAO_TODAS,
    ) -> PendenciasVisao:
        res = self._svc.consultar_pendencias(
            referencia=_data_opcional(referencia),
            fornecedor_id=_id_opcional(fornecedor_id),
            vencimento_inicio=_data_opcional(vencimento_inicio),
            vencimento_fim=_data_opcional(vencimento_fim),
            janela=janela or JANELA_TODAS,
            situacao=situacao or SITUACAO_TODAS,
        )
        itens = []
        for i in res.itens:
            cancelamento = None
            if i.data_cancelamento is not None:
                cancelamento = f"Cancelada em {formatar_data(i.data_cancelamento)}: {i.motivo_cancelamento}"
            itens.append(LinhaPendenciaVisao(
                i.obrigacao_id,
                i.obrigacao_id[:8],
                i.fornecedor_id,
                i.fornecedor_nome,
                i.categoria_nome or "Não informada",
                i.descricao,
                i.condicao,
                formatar_data(i.data_origem),
                formatar_data(i.vencimento),
                formatar_reais(i.valor_original_centavos),
                i.valor_original_centavos,
                formatar_reais(i.total_pago_liquido_centavos),
                i.total_pago_liquido_centavos,
                formatar_reais(i.cheques_pendentes_centavos),
                i.cheques_pendentes_centavos,
                formatar_reais(i.saldo_aberto_centavos),
                i.saldo_aberto_centavos,
                i.estado,
                ROTULOS_ESTADO_OBRIGACAO.get(i.estado, i.estado),
                _rotulo_janela(i),
                "vencida" in i.janelas_vencimento,
                i.em_aberto,
                cancelamento,
            ))
        return PendenciasVisao(
            formatar_data(res.referencia),
            tuple(itens),
            len(itens),
            formatar_reais(res.saldo_aberto_filtrado_centavos),
            res.saldo_aberto_filtrado_centavos,
            formatar_reais(res.total_pendencias_fornecedores_centavos),
            res.total_pendencias_fornecedores_centavos,
        )

    def consultar_historico(
        self,
        *,
        data_inicio: str = "",
        data_fim: str = "",
        tipo_beneficiario: str = TIPO_BENEFICIARIO_TODOS,
        conta_id: str | None = None,
        beneficiario_id: str | None = None,
    ) -> HistoricoPagamentosVisao:
        filtros = dict(data_inicio=_data_opcional(data_inicio), data_fim=_data_opcional(data_fim),
                       tipo_beneficiario=tipo_beneficiario or TIPO_BENEFICIARIO_TODOS, conta_id=_id_opcional(conta_id),
                       beneficiario_id=_id_opcional(beneficiario_id))
        # FIN-05C: UMA leitura dos vínculos (cadeia de auditoria recalculada uma vez) para o carregamento inteiro. As duas leituras
        # não são do mesmo instantâneo: se discordarem sobre quais pagamentos estão neutralizados, houve gravação no meio; lê de
        # novo uma vez e, persistindo, recusa (nada de mostrar vínculo de um estado com lista de outro).
        for _tentativa in range(2):
            vinculos = self._vinculos.por_registro()
            res = self._svc.historico_pagamentos(**filtros)
            if _coerente_com_vinculos(res.itens, vinculos):
                break
        else:
            raise domain.ValidationError("historico: leitura concorrente")
        substitutos = {n.substituto_id: n for n in vinculos.values() if n.substituto_id}
        itens = []
        for i in res.itens:
            if i.obrigacao_id is not None and i.obrigacao_vencimento is not None:
                obrigacao_resumo = (
                    f"Obrigação {i.obrigacao_id[:8]} · {i.obrigacao_descricao} "
                    f"(venc. {formatar_data(i.obrigacao_vencimento)})"
                )
            else:
                obrigacao_resumo = "Pagamento avulso de funcionário (sem dívida de fornecedor)"

            neut = vinculos.get(i.pagamento_id)
            if i.eh_cheque:
                detalhe = _formatar_eventos_cheque(i.cheque_numero, i.cheque_bom_para, i.eventos_cheque)
            elif i.estorno_data is not None:
                detalhe = _texto_neutralizacao(neut, i.estorno_motivo)
            else:
                detalhe = None
            sub = substitutos.get(i.pagamento_id)
            vinculo = (f"Substitui o pagamento de {formatar_data(sub.data_registro)} "
                       f"({ROTULOS_NATUREZA.get(sub.natureza, sub.natureza).lower()})" if sub else None)

            inativo_fin = i.situacao in {
                SITUACAO_PAGAMENTO_ESTORNADO,
                SITUACAO_CHEQUE_DEVOLVIDO,
                SITUACAO_CHEQUE_CANCELADO,
            }
            itens.append(LinhaHistoricoPagamentoVisao(
                i.pagamento_id,
                formatar_data(i.data),
                formatar_reais(i.valor_centavos),
                i.valor_centavos,
                i.conta_id,
                i.conta_nome,
                i.meio_nome,
                i.eh_cheque,
                i.tipo_beneficiario,
                "Fornecedor" if i.tipo_beneficiario == TIPO_FORNECEDOR else "Funcionário",
                i.beneficiario_id,
                i.beneficiario_nome,
                i.categoria_nome or "Não informada",
                i.obrigacao_id,
                obrigacao_resumo,
                i.observacao,
                i.situacao,
                (ROTULOS_NATUREZA_SITUACAO.get(neut.natureza, "Estornado") if neut is not None and i.estorno_data is not None
                 else ROTULOS_SITUACAO_PAGAMENTO.get(i.situacao, i.situacao)),
                inativo_fin,
                i.situacao == SITUACAO_CHEQUE_EMITIDO,
                detalhe,
                neut.natureza if neut is not None else None,
                vinculo,
            ))
        return HistoricoPagamentosVisao(tuple(itens), len(itens))

    def consultar_entradas(
        self,
        *,
        data_inicio: str = "",
        data_fim: str = "",
        conta_id: str | None = None,
    ) -> HistoricoEntradasVisao:
        res = self._svc.historico_entradas(
            data_inicio=_data_opcional(data_inicio),
            data_fim=_data_opcional(data_fim),
            conta_id=_id_opcional(conta_id),
        )
        itens = tuple(
            LinhaEntradaVisao(
                i.entrada_id, formatar_data(i.data), formatar_reais(i.valor_centavos), i.valor_centavos,
                i.conta_nome, i.meio_nome, i.descricao, i.observacao, i.situacao, i.conta_id, i.meio_id, i.corrige_id,
            )
            for i in res.itens
        )
        return HistoricoEntradasVisao(itens, len(itens), formatar_reais(res.total_centavos), res.total_centavos)

    def consultar_extrato(self, conta_id: str | None, *, data_inicio: str = "", data_fim: str = "") -> ExtratoVisao:
        """Extrato da conta no período digitado (``dd/mm/aaaa``, vazio = sem limite). Uma só leitura do Ledger."""
        cid = _id_opcional(conta_id)
        if cid is None:
            raise domain.ValidationError("extrato: conta inexistente")
        inicio, fim = _data_opcional(data_inicio), _data_opcional(data_fim)
        e = self._svc.extrato_conta(cid, data_inicio=inicio, data_fim=fim)
        linhas = tuple(
            LinhaExtratoVisao(
                formatar_data(l.data), ROTULOS_EXTRATO[l.tipo], l.descricao,
                formatar_reais(l.entrada_centavos) if l.entrada_centavos else "",
                formatar_reais(l.saida_centavos) if l.saida_centavos else "",
                formatar_reais(l.saldo_centavos), l.informativa,
                f"Valor do cheque {formatar_reais(l.valor_informativo_centavos)}; não altera o saldo."
                if l.informativa else "",
                l.origem_id, ACAO_DO_EXTRATO.get(l.tipo, "") if l.corrigivel and not l.informativa else "")
            for l in e.linhas)
        return ExtratoVisao(
            e.conta_id, e.nome, e.tipo_conta.capitalize(), "Ativa" if e.ativo else "Inativa", formatar_data(e.data_abertura),
            formatar_reais(e.saldo_abertura_centavos), formatar_data(e.referencia),
            f"{formatar_data(e.periodo_inicio)} a {formatar_data(e.periodo_fim)}", inicio is not None or fim is not None,
            "Saldo de abertura" if e.periodo_inicio == e.data_abertura else "Saldo anterior ao período",
            formatar_reais(e.saldo_anterior_centavos), formatar_reais(e.total_entradas_centavos),
            formatar_reais(e.total_saidas_centavos), formatar_reais(e.saldo_final_centavos), e.saldo_final_centavos,
            formatar_reais(e.saldo_atual_centavos), e.saldo_atual_centavos,
            formatar_reais(e.cheques_a_compensar_centavos) if e.cheques_a_compensar_centavos else "", linhas,
            e.revisao, e.cabeca)
