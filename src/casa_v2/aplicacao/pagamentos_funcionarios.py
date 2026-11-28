"""Pagamentos de funcionários (DEV-01B2): prévia financeira e confirmação. Só pagamento; estorno e histórico são do B3.

Fluxo em duas etapas, sem infraestrutura nova:

1. ``previa_pagamento`` valida o pedido, calcula os saldos projetados e devolve a revisão e a cabeça da auditoria do
   mesmo instantâneo. Não escreve nada. Se o saldo projetado de HOJE ficar negativo, ``exige_confirmacao`` é verdadeiro e
   a prévia traz um ``token_confirmacao``: um SHA-256 que amarra o pedido, a conta, a data de referência, a projeção e o
   estado financeiro (revisão e cabeça) consultado. O token amarra; não autentica quem confirma (não há chave).
2. ``registrar_pagamento`` recebe a prévia (e, se exigida, o token). Dentro da transação de ``executar`` o estado é
   conferido pela precondição (revisão e cabeça) e TUDO é recalculado a partir do Ledger: datas, entidades, saldos e a
   necessidade de confirmação. O que a prévia diz sobre isso não é confiado. Replay vem antes de tudo (``executar``).

Valores são centavos inteiros na interface e ``Decimal`` no domínio; nunca ``float``. A estrutura gravada é a que o domínio
já exige para o pagamento avulso de funcionário: uma obrigação técnica quitada, o pagamento e a ``Operacao``.
"""
from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Callable
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada, agora_utc
from .servicos import hash_pedido

TIPO_OPERACAO = "pagamento_avulso_funcionario"          # tipo da Operacao no domínio
MAX_CENTAVOS = 99_999_999_999_999                         # 999999999999.99, o limite do domínio
MAX_OBSERVACAO = 500
DESCRICAO_TECNICA = "Pagamento avulso de funcionario"
CONDICAO_TECNICA = "A vista"
_HEX64 = re.compile(r"[0-9a-f]{64}", re.ASCII)


class ConfirmacaoDeSaldoNegativoInvalida(domain.ValidationError):
    """Saldo projetado de hoje negativo e a confirmação é ausente, incompatível com a prévia ou com o estado atual."""


@dataclass(frozen=True)
class PreviaPagamento:
    funcionario_id: str
    conta_id: str
    meio_id: str
    categoria_id: str
    data: date
    valor_centavos: int
    observacao: str
    referencia: date                         # "hoje" do relógio injetado, na hora da prévia
    saldo_real_hoje_centavos: int
    saldo_projetado_hoje_centavos: int       # referência principal da confirmação (P2)
    saldo_projetado_na_data_centavos: int    # informação adicional (P3)
    cheques_a_compensar_hoje_centavos: int   # separados: não entram no saldo real nem disparam aviso (P6)
    exige_confirmacao: bool                  # saldo projetado de hoje < 0 (P1)
    token_confirmacao: str | None
    revisao: int
    cabeca: str


def _centavos(valor: Decimal) -> int:
    if valor != valor.quantize(Decimal("0.01")):
        raise domain.ValidationError("valor monetario sem exatidao de centavos")
    return int(valor.scaleb(2))


def _decimal(centavos: int) -> Decimal:
    return Decimal(centavos).scaleb(-2)


def _pedido_canonico(funcionario_id, conta_id, meio_id, categoria_id, data: date, valor_centavos: int,
                     observacao: str) -> dict:
    """Valida o pedido (sem consultar o banco) e o devolve na forma que entra no request_hash e no token."""
    for nome, valor in (("funcionario_id", funcionario_id), ("conta_id", conta_id), ("meio_id", meio_id),
                        ("categoria_id", categoria_id)):
        try:
            domain.validate_id(valor)
        except domain.ValidationError as exc:
            raise domain.ValidationError(f"{nome}: UUID canonico obrigatorio") from exc
    if type(data) is not date:
        raise domain.ValidationError("data: date obrigatorio")
    if type(valor_centavos) is not int or not 0 < valor_centavos <= MAX_CENTAVOS:
        raise domain.ValidationError("valor_centavos: inteiro positivo, em centavos, dentro do limite")
    if not isinstance(observacao, str) or len(observacao) > MAX_OBSERVACAO:
        raise domain.ValidationError(f"observacao: texto de ate {MAX_OBSERVACAO} caracteres")
    return {"funcionario_id": funcionario_id, "conta_id": conta_id, "meio_id": meio_id, "categoria_id": categoria_id,
            "data": data.isoformat(), "valor_centavos": valor_centavos, "observacao": observacao}


def _token(pedido: dict, referencia: date, projetado_hoje: int, revisao: int, cabeca: str) -> str:
    """Amarra a confirmação ao pedido, à conta, à data de referência, à projeção e ao estado consultado."""
    return hash_pedido("confirmacao_saldo_negativo_funcionario",
                       {"pedido": pedido, "referencia": referencia.isoformat(), "saldo_projetado_hoje": projetado_hoje,
                        "revisao": revisao, "cabeca": cabeca})


@dataclass(frozen=True)
class _Analise:
    saldo_hoje: Decimal
    saldo_na_data: Decimal
    cheques_hoje: Decimal
    projetado_hoje: Decimal
    projetado_na_data: Decimal

    @property
    def exige_confirmacao(self) -> bool:
        return self.projetado_hoje < 0


def _analisar(ledger: domain.Ledger, pedido: dict, hoje: date) -> _Analise:
    """Regras de negócio, recalculadas a cada chamada a partir do Ledger. Recusa com ValidationError."""
    domain.validate_ledger(ledger)                                   # falha fechado se o Ledger não é válido
    data, valor = date.fromisoformat(pedido["data"]), _decimal(pedido["valor_centavos"])
    func = next((f for f in ledger.funcionarios if f.id == pedido["funcionario_id"]), None)
    conta = next((c for c in ledger.contas if c.id == pedido["conta_id"]), None)
    meio = next((m for m in ledger.meios if m.id == pedido["meio_id"]), None)
    categoria = next((c for c in ledger.categorias if c.id == pedido["categoria_id"]), None)
    if func is None or conta is None or meio is None or categoria is None:
        raise domain.ValidationError("pagamento funcionario: funcionario, conta, meio ou categoria inexistente")
    if not (func.ativo and conta.ativo and meio.ativo and categoria.ativo):
        # Decisão conservadora (falha fechado): as regras aprovadas não tratam de cadastros inativos.
        raise domain.ValidationError("pagamento funcionario: funcionario, conta, meio ou categoria inativo")
    if meio.natureza == "entrada":
        raise domain.ValidationError("pagamento funcionario: meio exclusivo de entrada")
    if meio.id in domain.meios_com_indicio_de_cheque(ledger):
        raise domain.ValidationError("pagamento funcionario: cheque proibido")
    if data > hoje:
        raise domain.ValidationError("pagamento funcionario: data futura")
    if data < conta.data_abertura:
        raise domain.ValidationError("pagamento funcionario: anterior a abertura da conta")
    ix = calc.construir_indice(ledger)
    kw = {"validar": False, "indice": ix}
    saldo_hoje = calc.saldo_real(ledger, conta.id, hoje, **kw)
    saldo_data = calc.saldo_real(ledger, conta.id, data, **kw)
    cheques = calc.cheques_a_compensar(ledger, conta.id, hoje, **kw)
    return _Analise(saldo_hoje, saldo_data, cheques, saldo_hoje - valor, saldo_data - valor)


class ServicoPagamentosFuncionarios:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 agora: Callable[[], str] = agora_utc):
        self.repo = repo
        self._hoje = hoje          # relógio local injetável: o "hoje" das regras de data e de saldo
        self._agora = agora        # carimbo ISO 8601 com fuso, gravado na Operacao

    def _hoje_valido(self) -> date:
        hoje = self._hoje()
        if type(hoje) is not date:
            raise domain.ValidationError("relogio: deve devolver date")
        return hoje

    # ------------------------------------------------------------------ prévia (sem escrita)
    def previa_pagamento(self, *, funcionario_id: str, conta_id: str, meio_id: str, categoria_id: str, data: date,
                         valor_centavos: int, observacao: str = "") -> PreviaPagamento:
        pedido = _pedido_canonico(funcionario_id, conta_id, meio_id, categoria_id, data, valor_centavos, observacao)
        hoje = self._hoje_valido()
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        a = _analisar(estado.ledger, pedido, hoje)
        projetado = _centavos(a.projetado_hoje)
        token = _token(pedido, hoje, projetado, estado.revisao, estado.cabeca) if a.exige_confirmacao else None
        return PreviaPagamento(
            funcionario_id, conta_id, meio_id, categoria_id, data, valor_centavos, observacao, hoje,
            _centavos(a.saldo_hoje), projetado, _centavos(a.projetado_na_data), _centavos(a.cheques_hoje),
            a.exige_confirmacao, token, estado.revisao, estado.cabeca)

    # ------------------------------------------------------------------ confirmação (escrita atômica)
    def registrar_pagamento(self, *, operation_id: str, previa: PreviaPagamento,
                            confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaPagamento):
            raise domain.ValidationError("previa: PreviaPagamento obrigatoria")
        pedido = _pedido_canonico(previa.funcionario_id, previa.conta_id, previa.meio_id, previa.categoria_id,
                                  previa.data, previa.valor_centavos, previa.observacao)
        if (type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca)):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        if confirmacao is not None and (not isinstance(confirmacao, str) or not _HEX64.fullmatch(confirmacao)):
            raise domain.ValidationError("confirmacao: token da previa (64 hexadecimais) ou None")
        uid = UUID(operation_id)
        obrigacao_id, pagamento_id, operacao_id = (str(uuid5(uid, nome)) for nome in ("obrigacao", "pagamento", "operacao"))
        request_hash = hash_pedido("registrar_pagamento_funcionario", pedido)
        data, valor = previa.data, _decimal(previa.valor_centavos)

        def transformar(ledger):
            # Aqui o estado É o da prévia: executar já conferiu revisão e cabeça. Tudo é recalculado do Ledger.
            hoje = self._hoje_valido()
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            a = _analisar(ledger, pedido, hoje)
            if a.exige_confirmacao:
                esperado = _token(pedido, previa.referencia, _centavos(a.projetado_hoje), previa.revisao, previa.cabeca)
                if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):
                    raise ConfirmacaoDeSaldoNegativoInvalida(
                        "saldo projetado de hoje negativo: exige a confirmacao desta previa")
            obrigacao = domain.Obrigacao(
                obrigacao_id, data, None, previa.categoria_id, DESCRICAO_TECNICA, valor, data, CONDICAO_TECNICA,
                natureza="pagamento_avulso_funcionario", funcionario_id=previa.funcionario_id)
            pagamento = domain.Pagamento(
                id=pagamento_id, obrigacao_id=obrigacao_id, data=data, conta_id=previa.conta_id,
                meio_id=previa.meio_id, valor=valor, observacao=previa.observacao, operacao_id=operacao_id)
            operacao = domain.Operacao(operacao_id, TIPO_OPERACAO, 1, request_hash, obrigacao_id, pagamento_id,
                                       self._agora())
            novo = replace(ledger, obrigacoes=ledger.obrigacoes + (obrigacao,),
                           pagamentos=ledger.pagamentos + (pagamento,), operacoes=ledger.operacoes + (operacao,))
            return novo, {"obrigacao_id": obrigacao_id, "pagamento_id": pagamento_id, "operacao_id": operacao_id,
                          "valor_centavos": previa.valor_centavos, "data": data.isoformat()}

        return self.repo.executar(operation_id=operation_id, tipo="registrar_pagamento_funcionario",
                                  request_hash=request_hash, transformar=transformar,
                                  esperado_revisao=previa.revisao, esperado_cabeca=previa.cabeca)
