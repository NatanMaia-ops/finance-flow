"""Entidades e validação da fundação financeira v1.1 e extensões puras v1.2.

Nenhum cálculo daqui escreve em arquivo operacional ou no template v1.0.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4


class ValidationError(ValueError):
    """Dado inválido que deve bloquear contabilização ou migração."""


def new_id() -> str:
    """Gera identidade técnica; persistir o retorno, nunca recalcular por linha."""
    return str(uuid4())


def nova_obrigacao(*, data_origem: date, fornecedor_id: str, categoria_id: str,
                   descricao: str, valor_original: Decimal, vencimento: date,
                   condicao: str) -> "Obrigacao":
    """Normal creation: pre-cutover baseline is always zero."""
    return Obrigacao(new_id(), data_origem, fornecedor_id, categoria_id,
                     descricao, valor_original, vencimento, condicao)


def validate_id(value: str) -> str:
    """Return a canonical UUID string or raise ValidationError."""
    _id(value, "id")
    return value


def catalogo_inicial_meios() -> tuple["MeioPagamento", ...]:
    """Initial extensible catalog; callers persist generated IDs once."""
    both = ("PIX", "Dinheiro", "Cartão de débito", "Cartão de crédito")
    outflow = ("Boleto", "Transferência", "Cheque", "Outro")
    return tuple(MeioPagamento(new_id(), name, "ambos") for name in both) + tuple(
        MeioPagamento(new_id(), name, "saida") for name in outflow
    )


def _money(value: Decimal, field_name: str, *, positive: bool = False) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValidationError(f"{field_name}: valor monetário inválido")
    if value != value.quantize(Decimal("0.01")):
        raise ValidationError(f"{field_name}: exige centavos (duas casas)")
    if positive and value <= 0:
        raise ValidationError(f"{field_name}: deve ser positivo")


def _id(value: str, field_name: str) -> None:
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValidationError(f"{field_name}: UUID inválido") from exc
    if str(parsed) != value:
        raise ValidationError(f"{field_name}: UUID não canônico")


def _text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name}: obrigatório")


def is_cheque_name(name: str) -> bool:
    """The persisted method name is the current v1.2 cheque discriminator."""
    return isinstance(name, str) and name.lower() == "cheque"


class TipoInstrumento(str, Enum):
    """Classificacao explicita do meio de pagamento (schema 1.3.1)."""

    COMUM = "comum"
    CHEQUE = "cheque"
    INDETERMINADO = "indeterminado"


TIPOS_INSTRUMENTO = frozenset(t.value for t in TipoInstrumento)


def classificar_meio_legado(nome: str) -> TipoInstrumento:
    """Classificacao conservadora de um meio legado ainda nao classificado.

    Reproduz exatamente a interpretacao historica (nome == cheque). Nunca devolve
    COMUM: PIX, Dinheiro, Transferencia etc. ficam INDETERMINADO, pois o nome nao
    e autoridade para afirmar que o meio nao e cheque.
    """
    return TipoInstrumento.CHEQUE if is_cheque_name(nome) else TipoInstrumento.INDETERMINADO


def meio_e_cheque(meio: "MeioPagamento | None") -> bool:
    """Predicado unico da interpretacao financeira de cheque.

    O fallback por nome vale somente para meio INDETERMINADO (historico legado).
    Meio classificado ignora o nome.
    """
    if meio is None:
        return False
    tipo = meio.tipo_instrumento
    if tipo == TipoInstrumento.CHEQUE:
        return True
    if tipo == TipoInstrumento.COMUM:
        return False
    if tipo == TipoInstrumento.INDETERMINADO:
        return is_cheque_name(meio.nome)
    raise ValidationError("meio.tipo_instrumento: invalido")


def ids_meios_cheque(meios) -> frozenset[str]:
    """Ids dos meios que a interpretacao financeira trata como cheque (``meio_e_cheque``)."""
    return frozenset(m.id for m in meios if meio_e_cheque(m))


def meios_com_indicio_de_cheque(ledger: "Ledger") -> frozenset[str]:
    """Elegibilidade conservadora para operacao NOVA que proibe cheque (pagamento de funcionario).

    Mais restrita que a interpretacao financeira (``meio_e_cheque``): tambem recusa o meio cujo nome, sem espacos,
    e "cheque" (mesmo classificado como comum) e o meio que ja tem pagamento com marca de cheque (numero, bom para
    ou evento). Nao reclassifica nenhum meio; nome que nao e texto conta como indicio (falha fechada).
    """
    eventos = {ev.pagamento_id for ev in ledger.cheque_eventos}
    historico = {p.meio_id for p in ledger.pagamentos
                 if p.cheque_numero is not None or p.cheque_bom_para is not None or p.id in eventos}
    return frozenset(
        m.id for m in ledger.meios
        if meio_e_cheque(m) or not isinstance(m.nome, str) or is_cheque_name(m.nome.strip()) or m.id in historico
    )


def reclassificacao_altera_historico(ledger: "Ledger", meio_id: str, novo_tipo: str) -> bool:
    """True se trocar o tipo do meio mudaria a leitura de lancamentos ja existentes."""
    meio = next((m for m in ledger.meios if m.id == meio_id), None)
    if meio is None:
        raise ValidationError("meio: inexistente")
    if novo_tipo not in TIPOS_INSTRUMENTO:
        raise ValidationError("meio.tipo_instrumento: invalido")
    antes = meio_e_cheque(meio)
    depois = meio_e_cheque(replace(meio, tipo_instrumento=TipoInstrumento(novo_tipo)))
    if antes == depois:
        return False
    return any(p.meio_id == meio_id for p in ledger.pagamentos) or any(
        e.meio_id == meio_id for e in ledger.entradas)


def exigir_reclassificacao_segura(ledger: "Ledger", meio_id: str, novo_tipo: str) -> None:
    """Recusa reclassificar meio quando isso reinterpretaria o historico."""
    if reclassificacao_altera_historico(ledger, meio_id, novo_tipo):
        raise ValidationError("meio: reclassificacao alteraria a interpretacao de lancamentos historicos")


class TipoChequeEvento(str, Enum):
    COMPENSACAO = "COMPENSACAO"
    DEVOLUCAO = "DEVOLUCAO"
    CANCELAMENTO = "CANCELAMENTO"

    def __str__(self) -> str:
        return str(self.value)


class EstadoCheque(str, Enum):
    EMITIDO = "EMITIDO"
    COMPENSADO = "COMPENSADO"
    DEVOLVIDO = "DEVOLVIDO"
    CANCELADO = "CANCELADO"


class EstadoObrigacao(str, Enum):
    PENDENTE = "PENDENTE"
    PARCIAL = "PARCIAL"
    EM_COMPENSACAO = "EM_COMPENSACAO"
    QUITADA = "QUITADA"
    CANCELADA = "CANCELADA"


@dataclass(frozen=True)
class ChequeEvento:
    id: str
    pagamento_id: str
    tipo: str  # COMPENSACAO, DEVOLUCAO, CANCELAMENTO
    data: date
    motivo: str = ""
    criado_em: str | None = None


@dataclass(frozen=True)
class Transferencia:
    id: str
    data: date
    conta_origem_id: str
    conta_destino_id: str
    valor: Decimal
    observacao: str = ""
    corrige_id: str | None = None
    origem: str | None = None


@dataclass(frozen=True)
class EstornoTransferencia:
    id: str
    transferencia_id: str
    data: date
    valor: Decimal
    motivo: str = ""
    origem: str | None = None


def estado_cheque_em_eventos(
    eventos: list[ChequeEvento], reference: date | None = None
) -> EstadoCheque:
    filtered = [e for e in eventos if reference is None or e.data <= reference]
    sorted_events = sorted(filtered, key=lambda e: (e.data, e.criado_em or "", e.id))
    state = EstadoCheque.EMITIDO
    for e in sorted_events:
        tipo = e.tipo.value if hasattr(e.tipo, "value") else str(e.tipo)
        if state == EstadoCheque.EMITIDO:
            if tipo == "COMPENSACAO":
                state = EstadoCheque.COMPENSADO
            elif tipo == "CANCELAMENTO":
                state = EstadoCheque.CANCELADO
            elif tipo == "DEVOLUCAO":
                state = EstadoCheque.DEVOLVIDO
        elif state == EstadoCheque.COMPENSADO:
            if tipo == "DEVOLUCAO":
                state = EstadoCheque.DEVOLVIDO
    return state


@dataclass(frozen=True)
class Funcionario:
    id: str
    nome: str
    ativo: bool = True

    def __post_init__(self):
        _id(self.id, "funcionario.id")
        _text(self.nome, "funcionario.nome")
        if type(self.ativo) is not bool:
            raise ValidationError("funcionario.ativo: exige booleano")
        object.__setattr__(self, "nome", self.nome.strip())


@dataclass(frozen=True)
class Operacao:
    id: str
    tipo: str
    requisicao_versao: int
    requisicao_hash: str
    obrigacao_id: str
    pagamento_id: str
    criado_em: str

    def __post_init__(self):
        for name in ("id", "obrigacao_id", "pagamento_id"):
            _id(getattr(self, name), f"operacao.{name}")
        if self.tipo not in ("pagamento_avulso_funcionario", "correcao_pagamento_funcionario"):
            raise ValidationError("operacao.tipo: invalido")
        if type(self.requisicao_versao) is not int or self.requisicao_versao != 1:
            raise ValidationError("operacao.requisicao_versao: invalida")
        if (not isinstance(self.requisicao_hash, str) or len(self.requisicao_hash) != 64
                or any(c not in "0123456789abcdef" for c in self.requisicao_hash)):
            raise ValidationError("operacao.requisicao_hash: SHA-256 invalido")
        try:
            stamp = datetime.fromisoformat(self.criado_em)
        except (TypeError, ValueError) as exc:
            raise ValidationError("operacao.criado_em: ISO 8601 invalido") from exc
        if stamp.utcoffset() is None:
            raise ValidationError("operacao.criado_em: fuso obrigatorio")


@dataclass(frozen=True)
class Fornecedor:
    id: str
    nome: str
    ativo: bool = True
    legado_id: str | None = None


@dataclass(frozen=True)
class Categoria:
    id: str
    nome: str
    ativo: bool = True
    legado_id: str | None = None


@dataclass(frozen=True)
class ContaFinanceira:
    id: str
    nome: str
    tipo: str
    saldo_abertura: Decimal
    data_abertura: date
    ativo: bool = True
    legado_id: str | None = None
    origem: str | None = None


@dataclass(frozen=True)
class MeioPagamento:
    id: str
    nome: str
    natureza: str = "ambos"  # entrada, saida ou ambos
    ativo: bool = True
    tipo_instrumento: str = TipoInstrumento.INDETERMINADO.value


@dataclass(frozen=True)
class Obrigacao:
    id: str
    data_origem: date
    fornecedor_id: str | None
    categoria_id: str
    descricao: str
    valor_original: Decimal
    vencimento: date
    condicao: str
    pago_antes_corte: Decimal = Decimal("0.00")
    legado_id: str | None = None
    origem: str | None = None
    estado_operacional: str = "ativa"
    data_cancelamento: date | None = None
    motivo_cancelamento: str | None = None
    natureza: str = "fornecedor"
    funcionario_id: str | None = None


@dataclass(frozen=True)
class Pagamento:
    id: str
    obrigacao_id: str
    data: date
    conta_id: str
    meio_id: str
    valor: Decimal
    observacao: str = ""
    origem: str | None = None
    legado_id: str | None = None
    estado: str = "efetivo"
    operacao_id: str | None = None
    corrige_id: str | None = None
    cheque_numero: str | None = None
    cheque_bom_para: date | None = None


@dataclass(frozen=True)
class Entrada:
    id: str
    data: date
    conta_id: str
    meio_id: str
    valor: Decimal
    descricao: str
    observacao: str = ""
    origem: str | None = None
    estado: str = "efetivo"
    corrige_id: str | None = None  # esquema 2 (DA-3): só a coluna; uso e validação são da FIN-06B


@dataclass(frozen=True)
class Estorno:
    id: str
    pagamento_id: str
    data: date
    valor: Decimal
    motivo: str
    origem: str | None = None


@dataclass(frozen=True)
class EstornoEntrada:
    """Esquema 2: estrutura do estorno de entrada. Regras financeiras são da FIN-06B (hoje recusado por validate_ledger)."""
    id: str
    entrada_id: str
    data: date
    valor: Decimal
    motivo: str = ""
    origem: str | None = None


@dataclass(frozen=True)
class RemocaoCadastral:
    """Esquema 2: estrutura da remoção lógica de cadastro (DA-1). Regras são da FIN-06B (hoje recusado por validate_ledger)."""
    id: str
    tabela: str       # fornecedor, categoria, conta, meio ou funcionario
    registro_id: str  # referência polimórfica, sem FK
    data: date
    motivo: str = ""
    origem: str | None = None


@dataclass(frozen=True)
class Ledger:
    fornecedores: tuple[Fornecedor, ...] = ()
    categorias: tuple[Categoria, ...] = ()
    contas: tuple[ContaFinanceira, ...] = ()
    meios: tuple[MeioPagamento, ...] = ()
    obrigacoes: tuple[Obrigacao, ...] = ()
    pagamentos: tuple[Pagamento, ...] = ()
    entradas: tuple[Entrada, ...] = ()
    estornos: tuple[Estorno, ...] = ()
    data_corte: date | None = None
    transferencias: tuple[Transferencia, ...] = ()
    estornos_transferencia: tuple[EstornoTransferencia, ...] = ()
    cheque_eventos: tuple[ChequeEvento, ...] = ()
    funcionarios: tuple[Funcionario, ...] = ()
    operacoes: tuple[Operacao, ...] = ()
    estornos_entrada: tuple[EstornoEntrada, ...] = ()
    remocoes: tuple[RemocaoCadastral, ...] = ()


def validate_ledger(ledger: Ledger) -> None:
    """Falha fechado em identidade, referência, valores e excesso."""
    groups = {
        "fornecedor": ledger.fornecedores, "categoria": ledger.categorias,
        "conta": ledger.contas, "meio": ledger.meios, "obrigacao": ledger.obrigacoes,
        "pagamento": ledger.pagamentos, "entrada": ledger.entradas,
        "estorno": ledger.estornos,
        "transferencia": ledger.transferencias,
        "estorno_transferencia": ledger.estornos_transferencia,
        "cheque_evento": ledger.cheque_eventos,
        "funcionario": ledger.funcionarios, "operacao": ledger.operacoes,
        "estorno_entrada": ledger.estornos_entrada, "remocao_cadastral": ledger.remocoes,
    }
    ids: dict[str, set[str]] = {}
    all_ids: set[str] = set()
    for kind, records in groups.items():
        seen: set[str] = set()
        for record in records:
            _id(record.id, f"{kind}.id")
            if record.id in seen:
                raise ValidationError(f"{kind}: ID duplicado {record.id}")
            if record.id in all_ids:
                raise ValidationError("ID tecnico duplicado entre entidades")
            seen.add(record.id)
            all_ids.add(record.id)
        ids[kind] = seen

    # Remoção cadastral permanece indisponível até sua implementação própria.
    if ledger.remocoes:
        raise ValidationError("remocao cadastral ainda nao suportada")

    if ledger.data_corte is not None and (not isinstance(ledger.data_corte, date) or ledger.data_corte.day != 1):
        raise ValidationError("data_corte: deve ser dia 1 do mês")

    for item in (*ledger.fornecedores, *ledger.categorias, *ledger.contas, *ledger.meios):
        _text(item.nome, "nome")
    for conta in ledger.contas:
        if not isinstance(conta.data_abertura, date):
            raise ValidationError("conta.data_abertura: data invalida")
        _text(conta.tipo, "conta.tipo")
        _money(conta.saldo_abertura, "conta.saldo_abertura")
        if ledger.data_corte is not None and conta.data_abertura != ledger.data_corte:
            raise ValidationError("conta.data_abertura: diferente do corte")
    for meio in ledger.meios:
        if meio.natureza not in {"entrada", "saida", "ambos"}:
            raise ValidationError("meio.natureza: inválida")
        if (not isinstance(meio.tipo_instrumento, str)
                or meio.tipo_instrumento not in TIPOS_INSTRUMENTO):
            raise ValidationError("meio.tipo_instrumento: inválido")
    for ob in ledger.obrigacoes:
        if not isinstance(ob.data_origem, date) or not isinstance(ob.vencimento, date):
            raise ValidationError("obrigacao: data invalida")
        if ob.natureza not in ("fornecedor", "pagamento_avulso_funcionario"):
            raise ValidationError("obrigacao: natureza invalida")
        if ob.natureza == "fornecedor":
            if ob.funcionario_id is not None or ob.fornecedor_id not in ids["fornecedor"]:
                raise ValidationError("obrigacao: fornecedor invalido ou funcionario simultaneo")
        elif ob.fornecedor_id is not None or ob.funcionario_id not in ids["funcionario"]:
            raise ValidationError("obrigacao: funcionario invalido ou fornecedor simultaneo")
        if ob.categoria_id not in ids["categoria"]:
            raise ValidationError("obrigacao: fornecedor/categoria inexistente")
        _text(ob.condicao, "obrigacao.condicao")
        _money(ob.valor_original, "obrigacao.valor_original", positive=True)
        _money(ob.pago_antes_corte, "obrigacao.pago_antes_corte")
        if ob.pago_antes_corte < 0 or ob.pago_antes_corte > ob.valor_original:
            raise ValidationError("obrigacao: base paga pré-corte inválida")
        if ob.pago_antes_corte and (not ledger.data_corte or not ob.legado_id or not ob.origem or ob.data_origem >= ledger.data_corte):
            raise ValidationError("obrigacao: pago_antes_corte reservado a migracao")
        if ob.estado_operacional not in {"ativa", "cancelada"}:
            raise ValidationError("obrigacao: estado operacional invalido")
        if ob.estado_operacional == "cancelada":
            if (ob.pago_antes_corte or not isinstance(ob.data_cancelamento, date)
                    or ob.data_cancelamento < ob.data_origem or not ob.motivo_cancelamento):
                raise ValidationError("obrigacao: cancelamento invalido")
    obligations_by_id = {ob.id: ob for ob in ledger.obrigacoes}
    balances = {ob.id: ob.valor_original - ob.pago_antes_corte for ob in ledger.obrigacoes}
    account_opening = {conta.id: conta.data_abertura for conta in ledger.contas}
    method_nature = {meio.id: meio.natureza for meio in ledger.meios}
    meio_by_id = {meio.id: meio for meio in ledger.meios}
    payment_by_id = {payment.id: payment for payment in ledger.pagamentos}
    original_capacity = dict(balances)
    for payment in ledger.pagamentos:
        if not isinstance(payment.data, date):
            raise ValidationError("pagamento: data invalida")
        if payment.obrigacao_id not in balances:
            raise ValidationError("pagamento: obrigação inexistente")
        if payment.data < obligations_by_id[payment.obrigacao_id].data_origem:
            raise ValidationError("pagamento: anterior à origem da obrigação")
        if payment.conta_id not in account_opening or payment.meio_id not in method_nature:
            raise ValidationError("pagamento: conta/meio inexistente")
        if method_nature[payment.meio_id] == "entrada":
            raise ValidationError("pagamento: meio exclusivo de entrada")
        if payment.data < account_opening[payment.conta_id]:
            raise ValidationError("pagamento: anterior à abertura da conta")
        if payment.estado != "efetivo":
            raise ValidationError("pagamento: estado invalido")
        if payment.cheque_bom_para is not None and not isinstance(payment.cheque_bom_para, date):
            raise ValidationError("pagamento.cheque_bom_para: data invalida")
        if payment.corrige_id is not None and payment.corrige_id not in payment_by_id:
            raise ValidationError("pagamento: pagamento a corrigir inexistente")
        _money(payment.valor, "pagamento.valor", positive=True)
        if payment.valor > original_capacity[payment.obrigacao_id]:
            raise ValidationError("pagamento: valor excede saldo inicial da obrigacao")
    reversed_ids: set[str] = set()
    for reversal in ledger.estornos:
        if not isinstance(reversal.data, date):
            raise ValidationError("estorno: data invalida")
        payment = payment_by_id.get(reversal.pagamento_id)
        if payment is None or reversal.pagamento_id in reversed_ids:
            raise ValidationError("estorno: pagamento inexistente ou já estornado")
        pay_meio = meio_by_id.get(payment.meio_id)
        if pay_meio and meio_e_cheque(pay_meio):
            raise ValidationError("estorno: parte em cheque deve ser inativada por ChequeEvento, não por Estorno")
        _money(reversal.valor, "estorno.valor", positive=True)
        if reversal.valor != payment.valor or reversal.data < payment.data:
            raise ValidationError("estorno: exige valor integral e data não anterior")
        _text(reversal.motivo, "estorno.motivo")
        reversed_ids.add(payment.id)

    # Validação de Transferências
    trf_by_id = {t.id: t for t in ledger.transferencias}
    for trf in ledger.transferencias:
        if not isinstance(trf.data, date):
            raise ValidationError("transferencia: data invalida")
        if trf.conta_origem_id == trf.conta_destino_id:
            raise ValidationError("transferencia: conta origem e destino devem ser distintas")
        if trf.conta_origem_id not in account_opening or trf.conta_destino_id not in account_opening:
            raise ValidationError("transferencia: conta inexistente")
        if trf.data < account_opening[trf.conta_origem_id] or trf.data < account_opening[trf.conta_destino_id]:
            raise ValidationError("transferencia: anterior à abertura da conta")
        _money(trf.valor, "transferencia.valor", positive=True)
        if trf.corrige_id is not None and trf.corrige_id not in trf_by_id:
            raise ValidationError("transferencia: transferencia a corrigir inexistente")

    # Validação de Estornos de Transferência
    reversed_trf_ids: set[str] = set()
    for estorno_trf in ledger.estornos_transferencia:
        if not isinstance(estorno_trf.data, date):
            raise ValidationError("estorno_transferencia: data invalida")
        target_trf = trf_by_id.get(estorno_trf.transferencia_id)
        if target_trf is None or estorno_trf.transferencia_id in reversed_trf_ids:
            raise ValidationError("estorno_transferencia: transferencia inexistente ou já estornada")
        _money(estorno_trf.valor, "estorno_transferencia.valor", positive=True)
        if estorno_trf.valor != target_trf.valor or estorno_trf.data < target_trf.data:
            raise ValidationError("estorno_transferencia: exige valor integral e data não anterior")
        _text(estorno_trf.motivo, "estorno_transferencia.motivo")
        reversed_trf_ids.add(target_trf.id)

    # Validação de Eventos de Cheque e Máquina de Estados
    cheque_events_by_payment: dict[str, list[ChequeEvento]] = {}
    for ev in ledger.cheque_eventos:
        if not isinstance(ev.data, date):
            raise ValidationError("cheque_evento: data invalida")
        target_pay = payment_by_id.get(ev.pagamento_id)
        if target_pay is None:
            raise ValidationError("cheque_evento: pagamento inexistente")
        pay_meio = meio_by_id.get(target_pay.meio_id)
        if not pay_meio or not meio_e_cheque(pay_meio):
            raise ValidationError("cheque_evento: pagamento não é do meio cheque")
        tipo_str = ev.tipo.value if hasattr(ev.tipo, "value") else str(ev.tipo)
        if tipo_str not in {"COMPENSACAO", "DEVOLUCAO", "CANCELAMENTO"}:
            raise ValidationError(f"cheque_evento: tipo de evento invalido ({ev.tipo})")
        if ev.data < target_pay.data:
            raise ValidationError("cheque_evento: data anterior à emissão")
        cheque_events_by_payment.setdefault(target_pay.id, []).append(ev)

    inactive_cheque_ids: set[str] = set()
    for pay_id, events in cheque_events_by_payment.items():
        sorted_events = sorted(events, key=lambda e: (e.data, e.criado_em or "", e.id))
        current_state = EstadoCheque.EMITIDO
        for e in sorted_events:
            ev_tipo_val = e.tipo.value if hasattr(e.tipo, "value") else str(e.tipo)
            if current_state == EstadoCheque.EMITIDO:
                if ev_tipo_val == "COMPENSACAO":
                    current_state = EstadoCheque.COMPENSADO
                elif ev_tipo_val == "CANCELAMENTO":
                    current_state = EstadoCheque.CANCELADO
                elif ev_tipo_val == "DEVOLUCAO":
                    current_state = EstadoCheque.DEVOLVIDO
                else:
                    raise ValidationError(f"cheque_evento: transicao invalida de {current_state} para {ev_tipo_val}")
            elif current_state == EstadoCheque.COMPENSADO:
                if ev_tipo_val == "DEVOLUCAO":
                    current_state = EstadoCheque.DEVOLVIDO
                else:
                    raise ValidationError(f"cheque_evento: transicao invalida de {current_state} para {ev_tipo_val}")
            elif current_state in {EstadoCheque.CANCELADO, EstadoCheque.DEVOLVIDO}:
                raise ValidationError(f"cheque_evento: evento apos estado terminal {current_state}")
        if current_state in {EstadoCheque.CANCELADO, EstadoCheque.DEVOLVIDO}:
            inactive_cheque_ids.add(pay_id)

    # Bloqueio de correção direta de cheque COMPENSADO sem devolução
    for payment in ledger.pagamentos:
        if payment.corrige_id is not None:
            target_pay = payment_by_id.get(payment.corrige_id)
            if target_pay:
                target_meio = meio_by_id.get(target_pay.meio_id)
                if target_meio and meio_e_cheque(target_meio):
                    target_events = cheque_events_by_payment.get(target_pay.id, [])
                    target_state = estado_cheque_em_eventos(target_events, payment.data)
                    if target_state == EstadoCheque.COMPENSADO:
                        raise ValidationError("pagamento: correcao de cheque compensado exige previa devolucao")

    # Índices do laço final: pagamentos, estornos e eventos por obrigação, montados UMA vez (O(n)) em vez de varridos a cada
    # obrigação (n × (P + estornos + eventos)). Mesmas regras, mesma ordem, mesmas mensagens. Aqui todo estorno e todo
    # evento já foi validado acima: o pagamento alvo existe.
    payments_by_obligation: dict[str, list] = {}
    for payment in ledger.pagamentos:
        payments_by_obligation.setdefault(payment.obrigacao_id, []).append(payment)
    reversals_by_obligation: dict[str, list] = {}
    for reversal in ledger.estornos:
        reversals_by_obligation.setdefault(payment_by_id[reversal.pagamento_id].obrigacao_id, []).append(reversal)
    events_by_payment: dict[str, list] = {}
    events_by_obligation: dict[str, list] = {}
    for ev in ledger.cheque_eventos:
        events_by_payment.setdefault(ev.pagamento_id, []).append(ev)
        pay = payment_by_id.get(ev.pagamento_id)
        if pay:
            events_by_obligation.setdefault(pay.obrigacao_id, []).append(ev)

    for obligation in ledger.obrigacoes:
        related = payments_by_obligation.get(obligation.id, [])
        capacity = obligation.valor_original - obligation.pago_antes_corte
        active_parts_sum = sum(
            (p.valor for p in related if p.id not in reversed_ids and p.id not in inactive_cheque_ids),
            Decimal("0.00"),
        )
        if active_parts_sum > capacity:
            raise ValidationError("pagamento: soma das partes ativas excede o valor da obrigação")

        if obligation.estado_operacional == "cancelada":
            if active_parts_sum != 0:
                raise ValidationError("obrigacao: cancelada com pagamento liquido")
            paid_by_cancel = sum(
                (p.valor for p in related if p.data <= obligation.data_cancelamento),
                Decimal("0.00"),
            )
            reversed_by_cancel = sum(
                (e.valor for e in reversals_by_obligation.get(obligation.id, ())
                 if e.data <= obligation.data_cancelamento),
                Decimal("0.00"),
            )
            inactive_cheque_by_cancel = sum(
                (p.valor for p in related
                 if p.id in inactive_cheque_ids
                 and any(ev.tipo in {TipoChequeEvento.CANCELAMENTO, TipoChequeEvento.DEVOLUCAO} and ev.data <= obligation.data_cancelamento for ev in events_by_payment.get(p.id, ()))),
                Decimal("0.00"),
            )
            net_at_cancel = paid_by_cancel - reversed_by_cancel - inactive_cheque_by_cancel
            if net_at_cancel != 0:
                raise ValidationError("obrigacao: pagamento liquido na data de cancelamento")
            if any(p.data > obligation.data_cancelamento for p in related):
                raise ValidationError("obrigacao: pagamento apos cancelamento")

        by_day: dict[date, Decimal] = {}
        for payment in related:
            by_day[payment.data] = by_day.get(payment.data, Decimal("0.00")) + payment.valor
        for reversal in reversals_by_obligation.get(obligation.id, ()):
            by_day[reversal.data] = by_day.get(reversal.data, Decimal("0.00")) - reversal.valor
        for ev in events_by_obligation.get(obligation.id, ()):
            pay = payment_by_id.get(ev.pagamento_id)
            if pay:
                if ev.tipo in {TipoChequeEvento.CANCELAMENTO, TipoChequeEvento.DEVOLUCAO}:
                    by_day[ev.data] = by_day.get(ev.data, Decimal("0.00")) - pay.valor

        remaining = capacity
        for day in sorted(by_day):
            remaining -= by_day[day]
            if remaining < 0:
                raise ValidationError("pagamento: excedente em data historica")

    for entry in ledger.entradas:
        if not isinstance(entry.data, date):
            raise ValidationError("entrada: data invalida")
        if entry.conta_id not in account_opening or entry.meio_id not in method_nature:
            raise ValidationError("entrada: conta/meio inexistente")
        if method_nature[entry.meio_id] == "saida":
            raise ValidationError("entrada: meio exclusivo de saída")
        if entry.data < account_opening[entry.conta_id]:
            raise ValidationError("entrada: anterior à abertura da conta")
        if entry.estado != "efetivo":
            raise ValidationError("entrada: estado invalido")
        _money(entry.valor, "entrada.valor", positive=True)
        _text(entry.descricao, "entrada.descricao")
    entradas = {entrada.id: entrada for entrada in ledger.entradas}
    estornos_entrada = {}
    for estorno in ledger.estornos_entrada:
        original = entradas.get(estorno.entrada_id)
        if original is None or estorno.entrada_id in estornos_entrada:
            raise ValidationError("estorno de entrada: referencia invalida ou duplicada")
        if type(estorno.data) is not date or estorno.data < original.data:
            raise ValidationError("estorno de entrada: data invalida")
        _money(estorno.valor, "estorno de entrada.valor", positive=True)
        if estorno.valor != original.valor:
            raise ValidationError("estorno de entrada: exige valor integral")
        _text(estorno.motivo, "estorno de entrada.motivo")
        estornos_entrada[original.id] = estorno
    sucessores = set()
    for entrada in ledger.entradas:
        anterior = entrada.corrige_id
        if anterior is None:
            continue
        estorno = estornos_entrada.get(anterior)
        if anterior == entrada.id or anterior not in entradas or anterior in sucessores or estorno is None:
            raise ValidationError("entrada: vinculo de correcao invalido")
        sucessores.add(anterior)
    for entrada in ledger.entradas:
        visitados = set()
        atual = entrada
        while atual.corrige_id is not None:
            if atual.id in visitados:
                raise ValidationError("entrada: ciclo de correcao")
            visitados.add(atual.id)
            atual = entradas[atual.corrige_id]
    _validar_operacoes_funcionarios(ledger)


def _validar_operacoes_funcionarios(ledger: Ledger) -> None:
    obligations = {o.id: o for o in ledger.obrigacoes}
    payments = {p.id: p for p in ledger.pagamentos}
    operations = {op.id: op for op in ledger.operacoes}
    by_obligation: dict[str, list[Pagamento]] = {}
    for payment in ledger.pagamentos:
        by_obligation.setdefault(payment.obrigacao_id, []).append(payment)
    meios_proibidos = meios_com_indicio_de_cheque(ledger)
    reversed_ids = {e.pagamento_id for e in ledger.estornos}
    technical_ids = {p.id for p in ledger.pagamentos
                     if obligations[p.obrigacao_id].natureza == "pagamento_avulso_funcionario"}
    successors: dict[str, str] = {}
    for payment_id in technical_ids:
        previous_id = payments[payment_id].corrige_id
        if previous_id is not None:
            if previous_id in successors:
                raise ValidationError("operacao: pagamento corrigido possui mais de um sucessor")
            successors[previous_id] = payment_id
    checked: set[str] = set()
    for payment_id in technical_ids:
        path: set[str] = set()
        current = payment_id
        while current is not None and current not in checked:
            if current in path:
                raise ValidationError("operacao: ciclo ou autorreferencia na cadeia de correcao")
            if current not in technical_ids:
                raise ValidationError("operacao: raiz de correcao deve pertencer a funcionario")
            path.add(current)
            current = payments[current].corrige_id
        checked.update(path)
    for op in ledger.operacoes:
        payment = payments.get(op.pagamento_id)
        obligation = obligations.get(op.obrigacao_id)
        if (payment is None or obligation is None
                or obligation.natureza != "pagamento_avulso_funcionario"
                or payment.obrigacao_id != obligation.id or payment.operacao_id != op.id):
            raise ValidationError("operacao: vinculos inconsistentes")
        correcting = op.tipo == "correcao_pagamento_funcionario"
        if correcting != (payment.corrige_id is not None):
            raise ValidationError("operacao: tipo diverge da correcao")
        if correcting:
            previous = payments[payment.corrige_id]
            old_obligation = obligations[previous.obrigacao_id]
            if (previous.id == payment.id or previous.id not in reversed_ids
                    or old_obligation.natureza != obligation.natureza
                    or old_obligation.funcionario_id != obligation.funcionario_id
                    or not any(e.pagamento_id == previous.id and e.data <= payment.data for e in ledger.estornos)):
                raise ValidationError("operacao: correcao sem estorno anterior do mesmo funcionario")
    for obligation in ledger.obrigacoes:
        if obligation.natureza != "pagamento_avulso_funcionario":
            continue
        related = by_obligation.get(obligation.id, [])
        _text(obligation.descricao, "obrigacao tecnica.descricao")
        if (obligation.vencimento != obligation.data_origem or obligation.pago_antes_corte != 0
                or obligation.data_cancelamento is not None or obligation.motivo_cancelamento is not None
                or obligation.estado_operacional != "ativa" or len(related) != 1):
            raise ValidationError("obrigacao tecnica: exige uma quitacao avulsa e datas coincidentes")
        payment = related[0]
        op = operations.get(payment.operacao_id)
        if (payment.valor != obligation.valor_original or payment.data != obligation.data_origem
                or payment.valor > Decimal("999999999999.99")
                or op is None or op.pagamento_id != payment.id or op.obrigacao_id != obligation.id):
            raise ValidationError("obrigacao tecnica: valor, data ou operacao inconsistente")
        if (payment.meio_id in meios_proibidos
                or payment.cheque_numero is not None or payment.cheque_bom_para is not None):
            raise ValidationError("pagamento funcionario: cheque proibido")
