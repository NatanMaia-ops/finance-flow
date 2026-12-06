"""Escritor do esquema 1 para os testes de compatibilidade (FIN-06A S4.3).

O código vivo passou a gravar o esquema 2. As fixtures do esquema 1 (S4.1 e S4.2) precisavam de um banco gravado como os
pacotes 1.0.x gravam; aqui o código vivo é configurado, só dentro do ``with``, para se comportar como o esquema 1: versão
1, as 13 tabelas e as colunas do contrato congelado (``legado_v1.contrato``) e a serialização canônica sem os grupos e
campos novos. É só apoio de teste: o código de produção não muda de comportamento fora do ``with``.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from contextlib import contextmanager

import pytest

from casa_v2.persistencia import canonico, esquema, mapeamento, repositorio
from casa_v2.persistencia.legado_v1 import contrato


def _tabelas_v1():
    v1 = {nome: tuple(c[0] for c in colunas) for nome, _g, _cl, colunas in contrato.TABELAS_V1}
    saida = []
    for t in esquema.TABELAS:
        if t.nome not in v1:
            continue
        saida.append(dataclasses.replace(t, colunas=tuple(c for c in t.colunas if c.nome in v1[t.nome])))
    assert [t.nome for t in saida] == list(v1)
    return tuple(saida)


def _canonico_v1(ledger) -> str:
    campos = set(contrato.CAMPOS_LEDGER_V1)
    colunas = {t.grupo: tuple(c.nome for c in t.colunas) for t in _tabelas_v1()}
    saida = {}
    for f in dataclasses.fields(ledger):
        if f.name not in campos:
            continue
        v = getattr(ledger, f.name)
        if isinstance(v, tuple):
            saida[f.name] = [{n: canonico._valor(getattr(r, n)) for n in colunas[f.name]} for r in v]
        else:
            saida[f.name] = canonico._valor(v)
    return json.dumps(saida, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


@contextmanager
def escritor_v1():
    tabelas = _tabelas_v1()
    por_nome = {t.nome: t for t in tabelas}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(esquema, "VERSAO_ESQUEMA", 1)
        mp.setattr(repositorio, "VERSAO_ESQUEMA", 1)
        for modulo in (esquema, mapeamento, repositorio):
            mp.setattr(modulo, "TABELAS", tabelas)
            mp.setattr(modulo, "POR_NOME", por_nome)
        mp.setattr(canonico, "canonico", _canonico_v1)
        yield


def sha_ddl(instrucoes) -> str:
    return hashlib.sha256("\n".join(instrucoes).encode()).hexdigest()


def com_escritor_v1(funcao):
    """Decorador: executa a função inteira sob ``escritor_v1``."""
    import functools

    @functools.wraps(funcao)
    def interna(*a, **k):
        with escritor_v1():
            return funcao(*a, **k)
    return interna


def tabelas_v1():
    """As 13 tabelas do esquema 1 (colunas do contrato congelado), como ``Tabela`` do esquema vivo."""
    return _tabelas_v1()
