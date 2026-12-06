"""Calculos financeiros puros da fundacao v1.1 e v1.2 (sem planilha ou UI)."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .domain import (
    EstadoCheque,
    EstadoObrigacao,
    Ledger,
    Obrigacao,
    Pagamento,
    TipoChequeEvento,
    ValidationError,
    estado_cheque_em_eventos,
    meio_e_cheque,
    validate_ledger,
)


ZERO = Decimal("0.00")

# Todas as funções públicas abaixo validam o Ledger na entrada (validar=True, o padrão e o comportamento
# de sempre). Quem já validou o MESMO objeto e vai chamar muitas vezes (a ponte, em `posicao`) passa
# validar=False; o resultado financeiro é idêntico, só se dispensa revalidar o que não mudou.


def _reference(ledger: Ledger, reference: date) -> None:
    if not isinstance(reference, date):
        raise ValidationError("referencia: data invalida")
    if ledger.data_corte and reference < ledger.data_corte:
        raise ValidationError("referencia: anterior ao corte")


def _period(ledger: Ledger, start: date, end: date) -> None:
    _reference(ledger, start)
    _reference(ledger, end)
    if start > end:
        raise ValidationError("periodo: inicio posterior ao fim")


@dataclass(frozen=True, eq=False)
class Indice:
    """Dicionários para achar em O(1) o que as funções abaixo procuravam varrendo o livro inteiro a cada compromisso.

    Montado UMA vez por ``construir_indice(ledger)`` (O(n)) e passado como ``indice=`` às funções. É só estrutura de
    busca: nenhuma regra de negócio mora aqui, e o resultado de cada função com índice é idêntico ao sem índice
    (``indice=None``, o comportamento de sempre, que continua sendo o oráculo dos testes de equivalência).
    Quando um id aparece mais de uma vez (livro inválido), vale a PRIMEIRA ocorrência, como o ``next(...)`` de antes.
    Os valores são tuplas na ordem do livro.
    """
    ledger: Ledger
    obrigacao_por_id: dict
    pagamento_por_id: dict
    pagamentos_por_obrigacao: dict
    estornos_por_pagamento: dict
    estornos_por_obrigacao: dict
    eventos_por_pagamento: dict
    eventos_por_obrigacao: dict
    meio_por_id: dict
    conta_por_id: dict
    transferencia_por_id: dict
    estornos_transferencia_por_transferencia: dict


def construir_indice(ledger: Ledger) -> Indice:
    obrigacao_por_id: dict = {}
    for o in ledger.obrigacoes:
        obrigacao_por_id.setdefault(o.id, o)
    pagamento_por_id: dict = {}
    pagamentos_por_obrigacao: dict = {}
    for p in ledger.pagamentos:
        pagamento_por_id.setdefault(p.id, p)
        pagamentos_por_obrigacao.setdefault(p.obrigacao_id, []).append(p)
    estornos_por_pagamento: dict = {}
    estornos_por_obrigacao: dict = {}
    for e in ledger.estornos:
        estornos_por_pagamento.setdefault(e.pagamento_id, []).append(e)
        alvo = pagamento_por_id.get(e.pagamento_id)
        if alvo is not None:
            estornos_por_obrigacao.setdefault(alvo.obrigacao_id, []).append(e)
    eventos_por_pagamento: dict = {}
    eventos_por_obrigacao: dict = {}
    for ev in ledger.cheque_eventos:
        eventos_por_pagamento.setdefault(ev.pagamento_id, []).append(ev)
        alvo = pagamento_por_id.get(ev.pagamento_id)
        if alvo is not None:
            eventos_por_obrigacao.setdefault(alvo.obrigacao_id, []).append(ev)
    meio_por_id: dict = {}
    for m in ledger.meios:
        meio_por_id.setdefault(m.id, m)
    conta_por_id: dict = {}
    for c in ledger.contas:
        conta_por_id.setdefault(c.id, c)
    transferencia_por_id: dict = {}
    for t in ledger.transferencias:
        transferencia_por_id.setdefault(t.id, t)
    estornos_transferencia: dict = {}
    for e in ledger.estornos_transferencia:
        estornos_transferencia.setdefault(e.transferencia_id, []).append(e)

    def tuplas(d: dict) -> dict:
        return {k: tuple(v) for k, v in d.items()}

    return Indice(
        ledger=ledger, obrigacao_por_id=obrigacao_por_id, pagamento_por_id=pagamento_por_id,
        pagamentos_por_obrigacao=tuplas(pagamentos_por_obrigacao), estornos_por_pagamento=tuplas(estornos_por_pagamento),
        estornos_por_obrigacao=tuplas(estornos_por_obrigacao), eventos_por_pagamento=tuplas(eventos_por_pagamento),
        eventos_por_obrigacao=tuplas(eventos_por_obrigacao), meio_por_id=meio_por_id, conta_por_id=conta_por_id,
        transferencia_por_id=transferencia_por_id, estornos_transferencia_por_transferencia=tuplas(estornos_transferencia))


def _checar_indice(ledger: Ledger, indice: "Indice | None") -> None:
    if indice is not None and indice.ledger is not ledger:
        raise ValueError("indice: foi construído para outro Ledger")


class _EstornadosAte:
    """``pagamento_id in estornados`` sem montar o conjunto: verdadeiro se há estorno do pagamento até a data."""

    def __init__(self, indice: Indice, reference: date):
        self._por_pagamento = indice.estornos_por_pagamento
        self._reference = reference

    def __contains__(self, pagamento_id: str) -> bool:
        return any(e.data <= self._reference for e in self._por_pagamento.get(pagamento_id, ()))


def _estornados_ate(ledger: Ledger, reference: date, indice: "Indice | None"):
    if indice is None:
        return {e.pagamento_id for e in ledger.estornos if e.data <= reference}
    return _EstornadosAte(indice, reference)


def _pagamentos_da_obrigacao_ate(ledger: Ledger, obligation_id: str, reference: date, indice: "Indice | None") -> list:
    if indice is None:
        return [p for p in ledger.pagamentos if p.obrigacao_id == obligation_id and p.data <= reference]
    return [p for p in indice.pagamentos_por_obrigacao.get(obligation_id, ()) if p.data <= reference]


def _obligation(ledger: Ledger, obligation_id: str, indice: "Indice | None" = None) -> Obrigacao:
    if indice is not None:
        achada = indice.obrigacao_por_id.get(obligation_id)
        if achada is not None:
            return achada
        raise ValidationError("obrigacao: ID inexistente")
    for obligation in ledger.obrigacoes:
        if obligation.id == obligation_id:
            return obligation
    raise ValidationError("obrigacao: ID inexistente")


def obrigacao_de_fornecedor(obligation: Obrigacao) -> bool:
    """Compromisso de fornecedor; a obrigacao tecnica de funcionario nao e pendencia nem tem fornecedor."""
    return obligation.natureza == "fornecedor"


def obrigacao_cancelada_em(obligation: Obrigacao, reference: date) -> bool:
    """A cancellation only affects positions on or after its effective date."""
    return (obligation.estado_operacional == "cancelada"
            and obligation.data_cancelamento is not None
            and obligation.data_cancelamento <= reference)


def _is_cheque(ledger: Ledger, payment: Pagamento, indice: "Indice | None" = None) -> bool:
    if indice is not None:
        return meio_e_cheque(indice.meio_por_id.get(payment.meio_id))
    return meio_e_cheque(next((m for m in ledger.meios if m.id == payment.meio_id), None))


def transferencia_ativa(ledger: Ledger, transferencia_id: str, reference: date, *, indice: "Indice | None" = None) -> bool:
    """True se a transferencia existe em reference e nao foi estornada ate reference."""
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    if indice is not None:
        trf = indice.transferencia_por_id.get(transferencia_id)
        if trf is None or trf.data > reference:
            return False
        has_reversal = any(
            e.transferencia_id == transferencia_id and e.data <= reference
            for e in indice.estornos_transferencia_por_transferencia.get(transferencia_id, ())
        )
        return not has_reversal
    trf = next((t for t in ledger.transferencias if t.id == transferencia_id), None)
    if trf is None or trf.data > reference:
        return False
    has_reversal = any(
        e.transferencia_id == transferencia_id and e.data <= reference
        for e in ledger.estornos_transferencia
    )
    return not has_reversal


def estado_cheque(ledger: Ledger, pagamento_id: str, reference: date, *, indice: "Indice | None" = None) -> EstadoCheque:
    """Estado do cheque em reference baseado em eventos append-only."""
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    if indice is not None:
        pay = indice.pagamento_por_id.get(pagamento_id)
        if pay is None or pay.data > reference:
            return EstadoCheque.EMITIDO
        events = [e for e in indice.eventos_por_pagamento.get(pagamento_id, ()) if e.data <= reference]
        return estado_cheque_em_eventos(events, reference)
    pay = next((p for p in ledger.pagamentos if p.id == pagamento_id), None)
    if pay is None or pay.data > reference:
        return EstadoCheque.EMITIDO
    events = [e for e in ledger.cheque_eventos if e.pagamento_id == pagamento_id and e.data <= reference]
    return estado_cheque_em_eventos(events, reference)


def saldo_real(ledger: Ledger, account_id: str, reference: date, *, validar: bool = True,
               indice: "Indice | None" = None) -> Decimal:
    """Saldo contabil real da conta bancaria em reference."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    if indice is not None:
        account = indice.conta_por_id.get(account_id)
    else:
        account = next((a for a in ledger.contas if a.id == account_id), None)
    if account is None or account.data_abertura > reference:
        raise ValidationError("conta: inexistente na data de referencia")

    receipts = sum((e.valor for e in ledger.entradas if e.conta_id == account_id and e.data <= reference), ZERO)
    entradas_conta = {e.id for e in ledger.entradas if e.conta_id == account_id}
    receipts -= sum((e.valor for e in ledger.estornos_entrada
                     if e.entrada_id in entradas_conta and e.data <= reference), ZERO)

    trf_in = sum(
        (t.valor for t in ledger.transferencias
         if t.conta_destino_id == account_id and transferencia_ativa(ledger, t.id, reference, indice=indice)),
        ZERO,
    )
    trf_out = sum(
        (t.valor for t in ledger.transferencias
         if t.conta_origem_id == account_id and transferencia_ativa(ledger, t.id, reference, indice=indice)),
        ZERO,
    )

    non_cheque_payments = {
        p.id: p for p in ledger.pagamentos
        if p.conta_id == account_id and p.data <= reference and not _is_cheque(ledger, p, indice)
    }
    non_cheque_outflows = sum((p.valor for p in non_cheque_payments.values()), ZERO)
    non_cheque_reversals = sum(
        (e.valor for e in ledger.estornos if e.pagamento_id in non_cheque_payments and e.data <= reference),
        ZERO,
    )

    cheque_payments = [
        p for p in ledger.pagamentos
        if p.conta_id == account_id and p.data <= reference and _is_cheque(ledger, p, indice)
    ]
    cheque_outflows = sum(
        (p.valor for p in cheque_payments
         if estado_cheque(ledger, p.id, reference, indice=indice) == EstadoCheque.COMPENSADO),
        ZERO,
    )

    return (
        account.saldo_abertura
        + receipts
        + trf_in
        - trf_out
        - (non_cheque_outflows - non_cheque_reversals)
        - cheque_outflows
    )


def saldo_atual_conta(ledger: Ledger, account_id: str, reference: date, *, validar: bool = True,
                      indice: "Indice | None" = None) -> Decimal:
    return saldo_real(ledger, account_id, reference, validar=validar, indice=indice)


def saldo_real_consolidado(ledger: Ledger, reference: date, *, validar: bool = True,
                           indice: "Indice | None" = None) -> Decimal:
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    return sum(
        (saldo_real(ledger, a.id, reference, validar=validar, indice=indice)
         for a in ledger.contas if a.data_abertura <= reference),
        ZERO,
    )


def saldo_atual_consolidado(ledger: Ledger, reference: date, *, validar: bool = True,
                            indice: "Indice | None" = None) -> Decimal:
    return saldo_real_consolidado(ledger, reference, validar=validar, indice=indice)


def cheques_a_compensar(ledger: Ledger, account_id: str, reference: date, *, validar: bool = True,
                        indice: "Indice | None" = None) -> Decimal:
    """Soma de cheques com estado EMITIDO em reference e data <= reference."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    return sum(
        (p.valor for p in ledger.pagamentos
         if p.conta_id == account_id and p.data <= reference and _is_cheque(ledger, p, indice)
         and estado_cheque(ledger, p.id, reference, indice=indice) == EstadoCheque.EMITIDO),
        ZERO,
    )


def cheques_a_compensar_total(ledger: Ledger, reference: date, *, validar: bool = True,
                              indice: "Indice | None" = None) -> Decimal:
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    return sum(
        (cheques_a_compensar(ledger, a.id, reference, validar=validar, indice=indice)
         for a in ledger.contas if a.data_abertura <= reference),
        ZERO,
    )


def saldo_aberto(ledger: Ledger, obligation_id: str, reference: date, *, validar: bool = True,
                 indice: "Indice | None" = None) -> Decimal:
    """Valor pendente de cobertura em reference (desconta partes ativas e cheques EMITIDO/COMPENSADO)."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    obligation = _obligation(ledger, obligation_id, indice)
    if obligation.data_origem > reference or obrigacao_cancelada_em(obligation, reference):
        return ZERO

    related = _pagamentos_da_obrigacao_ate(ledger, obligation_id, reference, indice)
    reversals_set = _estornados_ate(ledger, reference, indice)

    active_non_cheque = sum(
        (p.valor for p in related if not _is_cheque(ledger, p, indice) and p.id not in reversals_set),
        ZERO,
    )
    covered_cheque = sum(
        (p.valor for p in related
         if _is_cheque(ledger, p, indice)
         and estado_cheque(ledger, p.id, reference, indice=indice) in {EstadoCheque.EMITIDO, EstadoCheque.COMPENSADO}),
        ZERO,
    )

    remaining = obligation.valor_original - obligation.pago_antes_corte - active_non_cheque - covered_cheque
    return max(ZERO, remaining)


def saldo_restante(ledger: Ledger, obligation_id: str, reference: date, *, validar: bool = True,
                   indice: "Indice | None" = None) -> Decimal:
    return saldo_aberto(ledger, obligation_id, reference, validar=validar, indice=indice)


def total_pago_liquido(ledger: Ledger, obligation_id: str, reference: date, *, validar: bool = True,
                       indice: "Indice | None" = None) -> Decimal:
    """Total efetivamente amortizado/liquidado (nao inclui cheque pendente de compensacao)."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    obligation = _obligation(ledger, obligation_id, indice)
    if obligation.data_origem > reference:
        return ZERO

    related = _pagamentos_da_obrigacao_ate(ledger, obligation_id, reference, indice)
    reversals_set = _estornados_ate(ledger, reference, indice)

    active_non_cheque = sum(
        (p.valor for p in related if not _is_cheque(ledger, p, indice) and p.id not in reversals_set),
        ZERO,
    )
    compensado_cheque = sum(
        (p.valor for p in related
         if _is_cheque(ledger, p, indice)
         and estado_cheque(ledger, p.id, reference, indice=indice) == EstadoCheque.COMPENSADO),
        ZERO,
    )
    return obligation.pago_antes_corte + active_non_cheque + compensado_cheque


def estado_obrigacao(ledger: Ledger, obligation_id: str, reference: date, *, validar: bool = True,
                     indice: "Indice | None" = None) -> EstadoObrigacao:
    """Estado derivado: PENDENTE, PARCIAL, EM_COMPENSACAO, QUITADA, CANCELADA."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    obligation = _obligation(ledger, obligation_id, indice)
    if obligation.data_origem > reference:
        raise ValidationError("obrigacao: ainda não existente na data de referência")
    if obrigacao_cancelada_em(obligation, reference):
        return EstadoObrigacao.CANCELADA

    aberto = saldo_aberto(ledger, obligation_id, reference, validar=validar, indice=indice)
    related = _pagamentos_da_obrigacao_ate(ledger, obligation_id, reference, indice)
    reversals_set = _estornados_ate(ledger, reference, indice)

    if aberto > ZERO:
        has_active_payment = any(
            (not _is_cheque(ledger, p, indice) and p.id not in reversals_set)
            or (_is_cheque(ledger, p, indice)
                and estado_cheque(ledger, p.id, reference, indice=indice) in {EstadoCheque.EMITIDO, EstadoCheque.COMPENSADO})
            for p in related
        )
        if has_active_payment or obligation.pago_antes_corte > ZERO:
            return EstadoObrigacao.PARCIAL
        return EstadoObrigacao.PENDENTE
    else:
        has_pending_cheque = any(
            _is_cheque(ledger, p, indice) and estado_cheque(ledger, p.id, reference, indice=indice) == EstadoCheque.EMITIDO
            for p in related
        )
        if has_pending_cheque:
            return EstadoObrigacao.EM_COMPENSACAO
        return EstadoObrigacao.QUITADA


def obrigacoes_pendentes(ledger: Ledger, reference: date, *, validar: bool = True,
                         indice: "Indice | None" = None) -> tuple[Obrigacao, ...]:
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    return tuple(
        o for o in ledger.obrigacoes
        if obrigacao_de_fornecedor(o) and o.data_origem <= reference and not obrigacao_cancelada_em(o, reference)
        and saldo_aberto(ledger, o.id, reference, validar=validar, indice=indice) > ZERO
    )


def total_pendencias_fornecedores(ledger: Ledger, reference: date, *, validar: bool = True,
                                 indice: "Indice | None" = None) -> Decimal:
    """Total de compromissos de fornecedores, excluindo obrigações técnicas."""
    return sum((saldo_aberto(ledger, o.id, reference, validar=validar, indice=indice)
                for o in obrigacoes_pendentes(ledger, reference, validar=validar, indice=indice)), ZERO)


def cheques_pendentes_obrigacao(ledger: Ledger, obligation_id: str, reference: date, *, validar: bool = True,
                                indice: "Indice | None" = None) -> Decimal:
    """Soma de cheques com estado EMITIDO em reference vinculados à obrigação."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    if indice is not None:
        return sum(
            (p.valor for p in indice.pagamentos_por_obrigacao.get(obligation_id, ())
             if p.data <= reference and _is_cheque(ledger, p, indice)
             and estado_cheque(ledger, p.id, reference, indice=indice) == EstadoCheque.EMITIDO),
            ZERO,
        )
    return sum(
        (p.valor for p in ledger.pagamentos
         if p.obrigacao_id == obligation_id and p.data <= reference and _is_cheque(ledger, p)
         and estado_cheque(ledger, p.id, reference) == EstadoCheque.EMITIDO),
        ZERO,
    )


def disponivel_operacional(ledger: Ledger, reference: date, *, validar: bool = True,
                           indice: "Indice | None" = None) -> Decimal:
    """Saldo disponivel apos cheques pendentes e compromissos nao cobertos."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _reference(ledger, reference)
    pending_obligations_total = total_pendencias_fornecedores(ledger, reference, validar=validar, indice=indice)
    return (
        saldo_real_consolidado(ledger, reference, validar=validar, indice=indice)
        - cheques_a_compensar_total(ledger, reference, validar=validar, indice=indice)
        - pending_obligations_total
    )


def saldo_disponivel_apos_compromissos(ledger: Ledger, reference: date, *, validar: bool = True,
                                       indice: "Indice | None" = None) -> Decimal:
    return disponivel_operacional(ledger, reference, validar=validar, indice=indice)


def entrou_no_periodo(ledger: Ledger, start: date, end: date, *, validar: bool = True) -> Decimal:
    if validar:
        validate_ledger(ledger)
    _period(ledger, start, end)
    return (sum((e.valor for e in ledger.entradas if start <= e.data <= end), ZERO)
            - sum((e.valor for e in ledger.estornos_entrada if start <= e.data <= end), ZERO))


def pago_no_periodo(ledger: Ledger, start: date, end: date, *, validar: bool = True,
                   indice: "Indice | None" = None) -> Decimal:
    """Saidas de caixa: nao-cheque por data_pagamento, cheque por emissao, dev/canc estorna no evento."""
    if validar:
        validate_ledger(ledger)
    _checar_indice(ledger, indice)
    _period(ledger, start, end)

    payment_by_id = {p.id: p for p in ledger.pagamentos}

    # Partes nao-cheque
    paid_non_cheque = sum(
        (p.valor for p in ledger.pagamentos if start <= p.data <= end and not _is_cheque(ledger, p, indice)),
        ZERO,
    )
    reversed_amount = sum((e.valor for e in ledger.estornos if start <= e.data <= end), ZERO)

    # Cheques (saida na data de emissao)
    cheques_issued = sum(
        (p.valor for p in ledger.pagamentos if start <= p.data <= end and _is_cheque(ledger, p, indice)),
        ZERO,
    )

    # Cheque cancelado ou devolvido gera lancamento compensatorio (estorno de saida) na data do evento
    cheques_reversed = sum(
        (payment_by_id[ev.pagamento_id].valor for ev in ledger.cheque_eventos
         if ev.tipo in {TipoChequeEvento.CANCELAMENTO, TipoChequeEvento.DEVOLUCAO} and start <= ev.data <= end),
        ZERO,
    )

    return (paid_non_cheque - reversed_amount) + (cheques_issued - cheques_reversed)


def resultado_caixa_periodo(ledger: Ledger, start: date, end: date, *, validar: bool = True,
                            indice: "Indice | None" = None) -> Decimal:
    return (entrou_no_periodo(ledger, start, end, validar=validar)
            - pago_no_periodo(ledger, start, end, validar=validar, indice=indice))


def compras_originadas_periodo(ledger: Ledger, start: date, end: date, *, validar: bool = True) -> Decimal:
    if validar:
        validate_ledger(ledger)
    _period(ledger, start, end)
    return sum(
        (o.valor_original for o in ledger.obrigacoes
         if obrigacao_de_fornecedor(o) and start <= o.data_origem <= end and not obrigacao_cancelada_em(o, end)),
        ZERO,
    )


def janela_vencimento(due: date, reference: date) -> tuple[str, ...]:
    """Janelas aninhadas: D+1..D+7 pertence tambem a D+1..D+30."""
    if not isinstance(due, date) or not isinstance(reference, date):
        raise ValidationError("vencimento: data invalida")
    if due < reference:
        return ("vencida",)
    if due == reference:
        return ("hoje",)
    if due <= reference + timedelta(days=7):
        return ("proximos_7", "proximos_30")
    if due <= reference + timedelta(days=30):
        return ("proximos_30",)
    return ()
