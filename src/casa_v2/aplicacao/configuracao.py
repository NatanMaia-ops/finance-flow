"""Configuração única e imutável da data de início da operação (M1).

Persistida como operação auditada em ``operacao_registrada`` + ``auditoria`` via ``RepositorioSqlite.executar``,
sem alterar ``Ledger``, sem tabela extra e sem alterar ``meta.data_corte``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..dominio import domain
from ..persistencia.repositorio import CadeiaInvalida, RepositorioSqlite, Resultado, TIPO_INICIO_OPERACAO
from .servicos import hash_pedido


class InicioOperacaoAusente(domain.ValidationError):
    """A data de início da operação ainda não foi configurada no banco."""


@dataclass(frozen=True)
class InicioOperacao:
    data: date
    operation_id: str
    revisao: int


class ServicoConfiguracaoOperacao:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje

    def obter_inicio_operacao(self) -> InicioOperacao | None:
        registro = self.repo.consultar_inicio_operacao()
        if registro is None:
            return None
        op_id, req_hash, rev, resultado_json = registro
        try:
            dados = json.loads(resultado_json)
            if not isinstance(dados, dict) or set(dados) != {"data_inicio_operacao"}:
                raise ValueError("estrutura invalida")
            bruto = dados["data_inicio_operacao"]
            if not isinstance(bruto, str):
                raise ValueError("data invalida")
            data = date.fromisoformat(bruto)
            if data.isoformat() != bruto:
                raise ValueError("formato nao canonico")
            esperado = hash_pedido(TIPO_INICIO_OPERACAO, {"data_inicio_operacao": data.isoformat()})
        except (ValueError, TypeError) as exc:
            raise CadeiaInvalida("inicio_operacao: resultado invalido") from exc
        if esperado != req_hash:
            raise CadeiaInvalida("inicio_operacao: request_hash diverge do resultado persistido")
        return InicioOperacao(data=data, operation_id=op_id, revisao=rev)

    def exigir_inicio_operacao(self) -> InicioOperacao:
        atual = self.obter_inicio_operacao()
        if atual is None:
            raise InicioOperacaoAusente("inicio_operacao: nao configurada")
        return atual

    def configurar_inicio_operacao(self, *, operation_id: str, data_inicio: date) -> Resultado:
        domain.validate_id(operation_id)
        if type(data_inicio) is not date:
            raise domain.ValidationError("inicio_operacao: date obrigatorio")
        hoje_atual = self._hoje()
        if type(hoje_atual) is not date:
            raise domain.ValidationError("relogio: deve devolver date")
        if data_inicio > hoje_atual:
            raise domain.ValidationError("inicio_operacao: data futura")
        pedido = {"data_inicio_operacao": data_inicio.isoformat()}

        def transformar(ledger):
            # Com data de corte, a abertura de conta só é possível nela (e exige início <= abertura): um início posterior ao
            # corte impediria para sempre abrir qualquer conta. Decidido dentro da transação, antes de gravar qualquer coisa.
            if ledger.data_corte is not None and data_inicio > ledger.data_corte:
                raise domain.ValidationError("inicio_operacao: posterior ao corte")
            return ledger, dict(pedido)

        return self.repo.executar(
            operation_id=operation_id,
            tipo=TIPO_INICIO_OPERACAO,
            request_hash=hash_pedido(TIPO_INICIO_OPERACAO, pedido),
            transformar=transformar,
        )
