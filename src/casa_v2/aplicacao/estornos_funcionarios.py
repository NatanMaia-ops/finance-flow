"""Estorno integral de pagamento avulso de funcionário (DEV-01B3). Regras E1 a E5 de docs/REGRAS_FUNCIONARIOS.md.

Reaproveita o que o domínio já tem: ``domain.Estorno`` (integral, data não anterior ao pagamento, motivo obrigatório, um por
pagamento), a tabela ``estorno`` e o saldo de ``calculations.saldo_real``, que já devolve o valor na data do estorno. Nada de
esquema ou domínio novo. O pagamento e a ``Operacao`` originais NÃO mudam (o estorno é um registro novo, imutável).

Fluxo em duas etapas, como o B2:

1. ``previa_estorno`` valida o pedido, calcula o efeito no saldo e devolve a revisão e a cabeça do mesmo instantâneo.
   Não escreve.
2. ``registrar_estorno`` escreve de forma atômica, uma vez por ``operation_id``. Dentro da transação de ``executar`` a
   precondição (revisão e cabeça) é conferida e TUDO é revalidado a partir do Ledger; a prévia recebida não é confiada.

O id do estorno é o próprio ``operation_id``: identifica a reversão (e liga o estorno à linha de auditoria e à
``operacao_registrada``) sem campo novo. O replay vem antes de tudo, em ``executar``.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Callable
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada
from .pagamentos_funcionarios import _HEX64, _centavos
from .servicos import hash_pedido

TIPO_ESTORNO = "estornar_pagamento_funcionario"      # tipo financeiro em repositorio.TIPOS_FINANCEIROS
NATUREZA = "pagamento_avulso_funcionario"
MAX_MOTIVO = 500                                      # limite técnico, provisório, como o da observação do B2


@dataclass(frozen=True)
class PreviaEstorno:
    funcionario_id: str
    pagamento_id: str
    data: date                               # data do estorno
    motivo: str                              # já aparado
    referencia: date                         # "hoje" do relógio injetado, na hora da prévia
    valor_centavos: int                      # do pagamento: o estorno é integral
    data_pagamento: date
    conta_id: str
    saldo_real_hoje_centavos: int            # da conta do pagamento, antes do estorno
    saldo_real_hoje_apos_centavos: int       # o mesmo saldo com o estorno aplicado
    revisao: int
    cabeca: str


def _pedido_canonico(funcionario_id, pagamento_id, data, motivo) -> dict:
    """Valida o pedido sem consultar o banco e o devolve na forma que entra no request_hash."""
    for nome, valor in (("funcionario_id", funcionario_id), ("pagamento_id", pagamento_id)):
        try:
            domain.validate_id(valor)
        except domain.ValidationError as exc:
            raise domain.ValidationError(f"{nome}: UUID canonico obrigatorio") from exc
    if type(data) is not date:
        raise domain.ValidationError("data: date obrigatorio")
    if not isinstance(motivo, str):
        raise domain.ValidationError("motivo: texto obrigatorio")
    aparado = motivo.strip()
    if not aparado:
        raise domain.ValidationError("motivo: obrigatorio (E3)")
    if len(motivo) > MAX_MOTIVO:
        raise domain.ValidationError(f"motivo: acima de {MAX_MOTIVO} caracteres")
    return {"funcionario_id": funcionario_id, "pagamento_id": pagamento_id, "data": data.isoformat(), "motivo": aparado}


@dataclass(frozen=True)
class _Analise:
    pagamento: domain.Pagamento
    estorno: domain.Estorno
    novo: domain.Ledger
    saldo_antes: Decimal
    saldo_depois: Decimal


def _analisar(ledger: domain.Ledger, pedido: dict, hoje: date, estorno_id: str) -> _Analise:
    """Regras de negócio, recalculadas a cada chamada a partir do Ledger. Recusa com ValidationError."""
    domain.validate_ledger(ledger)                                   # falha fechado se o Ledger não é válido
    data = date.fromisoformat(pedido["data"])
    if not any(f.id == pedido["funcionario_id"] for f in ledger.funcionarios):      # E5: inativo é aceito
        raise domain.ValidationError("estorno funcionario: funcionario inexistente")
    pagamento = next((p for p in ledger.pagamentos if p.id == pedido["pagamento_id"]), None)
    if pagamento is None:
        raise domain.ValidationError("estorno funcionario: pagamento inexistente")
    obrigacao = next(o for o in ledger.obrigacoes if o.id == pagamento.obrigacao_id)
    operacao = next((x for x in ledger.operacoes if x.id == pagamento.operacao_id), None)
    if (obrigacao.natureza != NATUREZA or obrigacao.funcionario_id != pedido["funcionario_id"]
            or operacao is None or operacao.pagamento_id != pagamento.id or operacao.obrigacao_id != obrigacao.id):
        raise domain.ValidationError("estorno funcionario: pagamento nao pertence a este funcionario")
    if any(e.pagamento_id == pagamento.id for e in ledger.estornos):
        raise domain.ValidationError("estorno funcionario: pagamento ja estornado (E2)")
    if data > hoje:
        raise domain.ValidationError("estorno funcionario: data futura (E1)")
    if data < pagamento.data:
        raise domain.ValidationError("estorno funcionario: anterior a data do pagamento (E4)")
    estorno = domain.Estorno(estorno_id, pagamento.id, data, pagamento.valor, pedido["motivo"])
    novo = replace(ledger, estornos=ledger.estornos + (estorno,))
    domain.validate_ledger(novo)
    antes = calc.saldo_real(ledger, pagamento.conta_id, hoje, validar=False, indice=calc.construir_indice(ledger))
    depois = calc.saldo_real(novo, pagamento.conta_id, hoje, validar=False, indice=calc.construir_indice(novo))
    return _Analise(pagamento, estorno, novo, antes, depois)


class ServicoEstornosFuncionarios:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje          # relógio local injetável: o "hoje" das regras de data

    def _hoje_valido(self) -> date:
        hoje = self._hoje()
        if type(hoje) is not date:
            raise domain.ValidationError("relogio: deve devolver date")
        return hoje

    # ------------------------------------------------------------------ prévia (sem escrita)
    def previa_estorno(self, *, funcionario_id: str, pagamento_id: str, data: date, motivo: str) -> PreviaEstorno:
        pedido = _pedido_canonico(funcionario_id, pagamento_id, data, motivo)
        hoje = self._hoje_valido()
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        a = _analisar(estado.ledger, pedido, hoje, str(uuid5(UUID(pagamento_id), "previa")))   # provisório: nunca gravado
        return PreviaEstorno(
            funcionario_id, pagamento_id, data, pedido["motivo"], hoje, _centavos(a.pagamento.valor),
            a.pagamento.data, a.pagamento.conta_id, _centavos(a.saldo_antes), _centavos(a.saldo_depois),
            estado.revisao, estado.cabeca)

    # ------------------------------------------------------------------ confirmação (escrita atômica)
    def registrar_estorno(self, *, operation_id: str, previa: PreviaEstorno) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaEstorno):
            raise domain.ValidationError("previa: PreviaEstorno obrigatoria")
        pedido = _pedido_canonico(previa.funcionario_id, previa.pagamento_id, previa.data, previa.motivo)
        if (type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca)):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        request_hash = hash_pedido(TIPO_ESTORNO, pedido)

        def transformar(ledger):
            # Aqui o estado É o da prévia: executar já conferiu revisão e cabeça. Tudo é recalculado do Ledger.
            hoje = self._hoje_valido()
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            a = _analisar(ledger, pedido, hoje, operation_id)
            return a.novo, {"estorno_id": operation_id, "pagamento_id": a.pagamento.id,
                            "operacao_original_id": a.pagamento.operacao_id,
                            "valor_centavos": _centavos(a.pagamento.valor), "data": pedido["data"]}

        return self.repo.executar(operation_id=operation_id, tipo=TIPO_ESTORNO, request_hash=request_hash,
                                  transformar=transformar, esperado_revisao=previa.revisao,
                                  esperado_cabeca=previa.cabeca)
