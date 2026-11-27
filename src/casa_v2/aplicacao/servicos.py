"""Casos de uso da POC: criar obrigação, registrar pagamento simples e consultar posição.

Só orquestra: as regras de dinheiro vêm do domínio copiado (``validate_ledger`` e ``calculations``).
Identidades derivam do ``operation_id`` (UUID v5), então repetir o mesmo pedido gera os mesmos ids.
Fora de escopo (regras da ponte antiga não portadas): DATA_FUTURA, cheque, estorno, pagamento em lote.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado


def _dinheiro_texto(v: Decimal) -> str:
    if not isinstance(v, Decimal) or not v.is_finite():
        raise domain.ValidationError("valor: Decimal finito obrigatorio")
    return format(v, "f")


def hash_pedido(tipo: str, pedido: dict) -> str:
    return hashlib.sha256(json.dumps({"tipo": tipo, **pedido}, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode("ascii")).hexdigest()


class ServicoFinanceiro:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def criar_obrigacao(self, *, operation_id: str, data_origem: date, fornecedor_id: str, categoria_id: str,
                        descricao: str, valor_original: Decimal, vencimento: date, condicao: str) -> Resultado:
        pedido = {"data_origem": data_origem.isoformat(), "fornecedor_id": fornecedor_id,
                  "categoria_id": categoria_id, "descricao": descricao, "valor": _dinheiro_texto(valor_original),
                  "vencimento": vencimento.isoformat(), "condicao": condicao}
        oid = str(uuid5(UUID(domain.validate_id(operation_id)), "obrigacao"))

        def transformar(ledger):
            item = domain.Obrigacao(oid, data_origem, fornecedor_id, categoria_id, descricao, valor_original,
                                    vencimento, condicao)
            return replace(ledger, obrigacoes=ledger.obrigacoes + (item,)), {"obrigacao_id": oid}

        return self.repo.executar(operation_id=operation_id, tipo="criar_obrigacao",
                                  request_hash=hash_pedido("criar_obrigacao", pedido), transformar=transformar)

    def registrar_pagamento(self, *, operation_id: str, obrigacao_id: str, data: date, conta_id: str, meio_id: str,
                            valor: Decimal, observacao: str = "") -> Resultado:
        pedido = {"obrigacao_id": obrigacao_id, "data": data.isoformat(), "conta_id": conta_id, "meio_id": meio_id,
                  "valor": _dinheiro_texto(valor), "observacao": observacao}
        pid = str(uuid5(UUID(domain.validate_id(operation_id)), "pagamento"))

        def transformar(ledger):
            meio = next((m for m in ledger.meios if m.id == meio_id), None)
            if meio is not None and domain.meio_e_cheque(meio):
                raise domain.ValidationError("pagamento: cheque fora do escopo da POC")
            ob = next((o for o in ledger.obrigacoes if o.id == obrigacao_id), None)
            if ob is None:
                raise domain.ValidationError("pagamento: obrigacao inexistente")
            if ob.estado_operacional != "ativa":
                raise domain.ValidationError("pagamento: obrigacao cancelada")
            item = domain.Pagamento(id=pid, obrigacao_id=obrigacao_id, data=data, conta_id=conta_id,
                                    meio_id=meio_id, valor=valor, observacao=observacao)
            return replace(ledger, pagamentos=ledger.pagamentos + (item,)), {"pagamento_id": pid}

        return self.repo.executar(operation_id=operation_id, tipo="registrar_pagamento",
                                  request_hash=hash_pedido("registrar_pagamento", pedido), transformar=transformar)

    def posicao(self, referencia: date) -> dict:
        """Saldos por conta e pendências de fornecedores na data. Tudo vem de ``calculations``."""
        ledger = self.repo.carregar().ledger
        domain.validate_ledger(ledger)
        ix = calc.construir_indice(ledger)
        kw = {"validar": False, "indice": ix}
        contas = [{"conta_id": c.id, "saldo_real": format(calc.saldo_real(ledger, c.id, referencia, **kw), "f")}
                  for c in ledger.contas]
        pend = [{"obrigacao_id": o.id, "vencimento": o.vencimento.isoformat(),
                 "saldo_aberto": format(calc.saldo_aberto(ledger, o.id, referencia, **kw), "f"),
                 "estado": calc.estado_obrigacao(ledger, o.id, referencia, **kw).value}
                for o in calc.obrigacoes_pendentes(ledger, referencia, **kw)]
        return {"referencia": referencia.isoformat(), "contas": contas, "pendencias": pend,
                "total_pendencias": format(calc.total_pendencias_fornecedores(ledger, referencia, **kw), "f")}
