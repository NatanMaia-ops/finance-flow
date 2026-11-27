"""Ledger <-> JSON com tipos marcados, para trocar livros entre o motor antigo e a V2 sem importar um no outro.

Recebe o módulo ``domain`` de cada lado, então serve às duas classes de domínio (que têm os mesmos nomes e campos).
"""
from __future__ import annotations

import dataclasses
import json
from datetime import date
from decimal import Decimal
from enum import Enum


def _enc(v):
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, Decimal):
        return {"$d": str(v)}
    if isinstance(v, date):
        return {"$t": v.isoformat()}
    return v


def _dec(v):
    if isinstance(v, dict):
        if "$d" in v:
            return Decimal(v["$d"])
        if "$t" in v:
            return date.fromisoformat(v["$t"])
    return v


def ledger_para_json(ledger) -> dict:
    saida = {}
    for f in dataclasses.fields(ledger):
        v = getattr(ledger, f.name)
        if isinstance(v, tuple):
            saida[f.name] = [{g.name: _enc(getattr(r, g.name)) for g in dataclasses.fields(r)} for r in v]
        else:
            saida[f.name] = _enc(v)
    return saida


def ledger_de_json(obj: dict, dominio):
    classe_por_grupo = {"fornecedores": "Fornecedor", "categorias": "Categoria", "contas": "ContaFinanceira",
                        "meios": "MeioPagamento", "obrigacoes": "Obrigacao", "pagamentos": "Pagamento",
                        "entradas": "Entrada", "estornos": "Estorno", "transferencias": "Transferencia",
                        "estornos_transferencia": "EstornoTransferencia", "cheque_eventos": "ChequeEvento",
                        "funcionarios": "Funcionario", "operacoes": "Operacao"}
    campos = {}
    for grupo, nome in classe_por_grupo.items():
        classe = getattr(dominio, nome)
        campos[grupo] = tuple(classe(**{k: _dec(v) for k, v in r.items()}) for r in obj[grupo])
    return dominio.Ledger(data_corte=_dec(obj["data_corte"]), **campos)


def gravar(caminho, ledger) -> None:
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(ledger_para_json(ledger), f, sort_keys=True)


def ler(caminho, dominio):
    with open(caminho, encoding="utf-8") as f:
        return ledger_de_json(json.load(f), dominio)
