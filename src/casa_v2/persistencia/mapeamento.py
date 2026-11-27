"""Conversão Ledger <-> linhas SQLite. Falha fechado: tipo inesperado é erro, nunca valor assumido."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from ..dominio import domain
from .esquema import POR_NOME, TABELAS, Coluna, Tabela


class MapeamentoError(ValueError):
    pass


def para_celula(coluna: Coluna, valor):
    if valor is None:
        if coluna.anulavel:
            return None
        raise MapeamentoError(f"{coluna.nome}: nulo nao permitido")
    if isinstance(valor, Enum):
        valor = valor.value
    t = coluna.tipo
    if t in ("id", "texto", "enum"):
        if type(valor) is not str and not isinstance(valor, str):
            raise MapeamentoError(f"{coluna.nome}: texto esperado")
        return str(valor)
    if t == "dinheiro":
        if not isinstance(valor, Decimal) or not valor.is_finite():
            raise MapeamentoError(f"{coluna.nome}: Decimal finito esperado")
        if valor != valor.quantize(Decimal("0.01")):
            raise MapeamentoError(f"{coluna.nome}: exige duas casas decimais")
        return int(valor.scaleb(2))
    if t == "data":
        if type(valor) is not date:
            raise MapeamentoError(f"{coluna.nome}: date esperado")
        return valor.isoformat()
    if t == "bool":
        if type(valor) is not bool:
            raise MapeamentoError(f"{coluna.nome}: bool esperado")
        return int(valor)
    if t == "int":
        if type(valor) is not int:
            raise MapeamentoError(f"{coluna.nome}: int esperado")
        return valor
    raise MapeamentoError(t)  # pragma: no cover


def de_celula(coluna: Coluna, celula):
    if celula is None:
        return None
    t = coluna.tipo
    if t == "dinheiro":
        return Decimal(celula).scaleb(-2)
    if t == "data":
        return date.fromisoformat(celula)
    if t == "bool":
        return bool(celula)
    return celula


def linha_de(tabela: Tabela, registro) -> tuple:
    return tuple(para_celula(c, getattr(registro, c.nome)) for c in tabela.colunas)


def registro_de(tabela: Tabela, linha) -> object:
    classe = getattr(domain, tabela.classe)
    return classe(**{c.nome: de_celula(c, v) for c, v in zip(tabela.colunas, linha)})


def nomes_colunas(tabela: Tabela) -> str:
    return ", ".join(c.nome for c in tabela.colunas)


def carregar_ledger(con, data_corte_iso: str | None) -> domain.Ledger:
    grupos = {}
    for t in TABELAS:
        linhas = con.execute(f"SELECT {nomes_colunas(t)} FROM {t.nome} ORDER BY seq").fetchall()
        grupos[t.grupo] = tuple(registro_de(t, ln) for ln in linhas)
    corte = date.fromisoformat(data_corte_iso) if data_corte_iso else None
    return domain.Ledger(data_corte=corte, **grupos)


def diferencas(antigo: domain.Ledger, novo: domain.Ledger):
    """(inserir, atualizar) por tabela. Só aceita acréscimo ao fim e alteração por id; remoção ou reordenação é erro."""
    if antigo.data_corte != novo.data_corte:
        raise MapeamentoError("data_corte: alteracao nao suportada")
    inserir: dict[str, list] = {}
    atualizar: dict[str, list] = {}
    for t in TABELAS:
        a, n = getattr(antigo, t.grupo), getattr(novo, t.grupo)
        if len(n) < len(a):
            raise MapeamentoError(f"{t.nome}: remocao nao suportada")
        for i, (x, y) in enumerate(zip(a, n)):
            if x is y or x == y:
                continue
            if x.id != y.id:
                raise MapeamentoError(f"{t.nome}: reordenacao nao suportada")
            if t.imutavel:
                raise MapeamentoError(f"{t.nome}: registro imutavel")
            atualizar.setdefault(t.nome, []).append((i + 1, y))
        if len(n) > len(a):
            inserir[t.nome] = [(len(a) + k + 1, r) for k, r in enumerate(n[len(a):])]
    return inserir, atualizar


__all__ = ["MapeamentoError", "carregar_ledger", "diferencas", "linha_de", "POR_NOME"]
