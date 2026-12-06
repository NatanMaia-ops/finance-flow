"""Leitura do layout do esquema 1 e hash por tabela, pelo contrato congelado (FIN-06A, contrato B1).

Um SELECT literal por tabela, em ordem de ``seq``, numa única transação de leitura. As conversões repetem
``mapeamento.de_celula`` do 1.0.x (dinheiro ``Decimal(c).scaleb(-2)``, data ``date.fromisoformat``, bool ``bool(c)``,
demais intactos), mas o resultado são dicionários, não dataclasses do domínio vivo. Tipo de célula fora do contrato é
erro (falha fechada), nunca valor assumido.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .contrato import TABELAS_V1


class LeituraV1Invalida(ValueError):
    """O conteúdo não corresponde ao layout do esquema 1. A mensagem não ecoa valores."""


@dataclass(frozen=True)
class DadosV1:
    """Conteúdo do esquema 1: ``grupos`` mapeia cada grupo do Ledger para a tupla de registros (dicionário campo->valor)."""
    installation_id: str
    data_corte: date | None
    revisao: int
    geracao: int
    cabeca: str
    grupos: dict[str, tuple[dict, ...]]


def _converter(tabela: str, coluna: str, tipo: str, celula):
    if celula is None:
        return None
    if tipo == "dinheiro":
        if type(celula) is not int:
            raise LeituraV1Invalida(f"{tabela}.{coluna}: dinheiro fora do contrato")
        return Decimal(celula).scaleb(-2)
    if tipo == "data":
        if type(celula) is not str:
            raise LeituraV1Invalida(f"{tabela}.{coluna}: data fora do contrato")
        try:
            return date.fromisoformat(celula)
        except ValueError as exc:
            raise LeituraV1Invalida(f"{tabela}.{coluna}: data fora do contrato") from exc
    if tipo == "bool":
        if type(celula) is not int or celula not in (0, 1):
            raise LeituraV1Invalida(f"{tabela}.{coluna}: bool fora do contrato")
        return bool(celula)
    if tipo == "int":
        if type(celula) is not int:
            raise LeituraV1Invalida(f"{tabela}.{coluna}: inteiro fora do contrato")
        return celula
    if tipo in ("id", "texto", "enum"):
        if type(celula) is not str:
            raise LeituraV1Invalida(f"{tabela}.{coluna}: texto fora do contrato")
        return celula
    raise LeituraV1Invalida(f"{tabela}.{coluna}: tipo desconhecido no contrato")  # pragma: no cover


def _em_transacao(con: sqlite3.Connection, ler):
    if con.in_transaction:
        return ler()
    con.execute("BEGIN")
    try:
        return ler()
    finally:
        con.execute("COMMIT")


def ler_v1(con: sqlite3.Connection) -> DadosV1:
    """Lê meta e as 13 tabelas de entidade do esquema 1 no mesmo instantâneo. Somente leitura."""
    def ler():
        linha = con.execute(
            "SELECT installation_id, data_corte, revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
        if linha is None:
            raise LeituraV1Invalida("meta ausente")
        inst, corte, rev, ger, cab = linha
        if type(inst) is not str or type(rev) is not int or type(ger) is not int or type(cab) is not str:
            raise LeituraV1Invalida("meta fora do contrato")
        corte = _converter("meta", "data_corte", "data", corte)
        grupos = {}
        for tabela, grupo, _classe, colunas in TABELAS_V1:
            nomes = ", ".join(n for n, _ in colunas)
            regs = []
            for celulas in con.execute(f"SELECT {nomes} FROM {tabela} ORDER BY seq"):
                regs.append({n: _converter(tabela, n, t, c) for (n, t), c in zip(colunas, celulas)})
            grupos[grupo] = tuple(regs)
        return DadosV1(inst, corte, rev, ger, cab, grupos)
    return _em_transacao(con, ler)


def _celula_crua(tabela: str, celula):
    if celula is None or type(celula) in (int, str):
        return celula
    raise LeituraV1Invalida(f"{tabela}: celula de tipo fora do contrato")


def hash_de_linhas_v1(con: sqlite3.Connection) -> dict[str, str]:
    """SHA-256 por tabela de entidade de ``[seq, *colunas]`` de cada linha, em ordem de ``seq``, no nível SQL.

    Não depende de nenhuma classe de domínio: é a prova de que nenhuma linha mudou. Cada linha é serializada em JSON
    canônico (ASCII, sem espaços) e as linhas são separadas por quebra de linha."""
    def ler():
        saida = {}
        for tabela, _grupo, _classe, colunas in TABELAS_V1:
            nomes = ", ".join(["seq", *(n for n, _ in colunas)])
            h = hashlib.sha256()
            for celulas in con.execute(f"SELECT {nomes} FROM {tabela} ORDER BY seq"):
                linha = [_celula_crua(tabela, c) for c in celulas]
                h.update(json.dumps(linha, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
            saida[tabela] = h.hexdigest()
        return saida
    return _em_transacao(con, ler)
