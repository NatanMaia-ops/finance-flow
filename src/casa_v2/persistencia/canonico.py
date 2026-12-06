"""Serialização canônica e digest de um Ledger. Preserva a ordem das tuplas (a ordem faz parte da identidade)."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import date
from decimal import Decimal
from enum import Enum

from ..dominio.domain import Ledger

VERSAO_DIGEST = 2


def _valor(v):
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, Decimal):
        return "D:" + str(v)          # preserva o expoente: 1.50 e 1.5 são diferentes aqui
    if isinstance(v, date):
        return "T:" + v.isoformat()
    return v


def canonico(ledger: Ledger) -> str:
    saida = {}
    for f in dataclasses.fields(ledger):
        v = getattr(ledger, f.name)
        if isinstance(v, tuple):
            saida[f.name] = [{g.name: _valor(getattr(r, g.name)) for g in dataclasses.fields(r)} for r in v]
        else:
            saida[f.name] = _valor(v)
    return json.dumps(saida, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def digest_ledger(ledger: Ledger) -> str:
    return hashlib.sha256(canonico(ledger).encode("ascii")).hexdigest()
