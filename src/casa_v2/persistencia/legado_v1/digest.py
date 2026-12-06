"""Digest do esquema 1 com a semântica histórica do 1.0.x (FIN-06A, contrato B1).

JSON canônico idêntico ao de ``canonico.py`` do 1.0.x: ``Enum`` pelo valor (no banco já é o texto), ``Decimal`` como
``"D:" + str`` (preserva o expoente), ``date`` como ``"T:" + isoformat``; ``sort_keys``, ``ensure_ascii`` e separadores
sem espaço; SHA-256 dos bytes ASCII. Os campos vêm de ``CAMPOS_LEDGER_V1`` e de ``TABELAS_V1``, nunca de
``dataclasses.fields`` do domínio vivo.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal

from .contrato import CAMPOS_LEDGER_V1, TABELAS_V1
from .leitor import DadosV1

_COLUNAS_POR_GRUPO = {grupo: tuple(n for n, _ in colunas) for _t, grupo, _c, colunas in TABELAS_V1}


def _valor(v):
    if isinstance(v, Decimal):
        return "D:" + str(v)
    if isinstance(v, date):
        return "T:" + v.isoformat()
    return v


def canonico_v1(dados: DadosV1) -> str:
    saida = {}
    for campo in CAMPOS_LEDGER_V1:
        if campo == "data_corte":
            saida[campo] = _valor(dados.data_corte)
            continue
        colunas = _COLUNAS_POR_GRUPO[campo]
        saida[campo] = [{n: _valor(r[n]) for n in colunas} for r in dados.grupos[campo]]
    return json.dumps(saida, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def digest_v1(dados: DadosV1) -> str:
    return hashlib.sha256(canonico_v1(dados).encode("ascii")).hexdigest()
