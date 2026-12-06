"""Projeção restrita do Ledger V2 para o contrato histórico V1."""
from __future__ import annotations

from dataclasses import fields

from ..dominio import domain
from .legado_v1.contrato import TABELAS_V1
from .legado_v1.leitor import DadosV1


class ProjecaoImpossivel(ValueError):
    """O Ledger contém informação que o esquema histórico não representa."""


def projetar_para_v1(ledger, *, installation_id: str, revisao: int, geracao: int, cabeca: str) -> DadosV1:
    """Projeta somente estados sem conteúdo exclusivo do esquema 2."""
    grupos_v1 = {grupo for _tabela, grupo, _classe, _colunas in TABELAS_V1}
    campos_ledger = grupos_v1 | {"data_corte", "estornos_entrada", "remocoes"}
    if type(ledger) is not domain.Ledger or {f.name for f in fields(ledger)} != campos_ledger:
        raise ProjecaoImpossivel("formato de ledger nao reconhecido")
    if ledger.estornos_entrada or ledger.remocoes or any(e.corrige_id is not None for e in ledger.entradas):
        raise ProjecaoImpossivel("ledger contem dados que nao existem no esquema 1")
    grupos = {}
    for _tabela, grupo, classe, colunas in TABELAS_V1:
        registros = getattr(ledger, grupo)
        esperados = {nome for nome, _tipo in colunas}
        if grupo == "entradas":
            esperados.add("corrige_id")
        tipo = getattr(domain, classe)
        if type(registros) is not tuple or {f.name for f in fields(tipo)} != esperados:
            raise ProjecaoImpossivel("formato de grupo nao reconhecido")
        if any(type(registro) is not tipo for registro in registros):
            raise ProjecaoImpossivel("formato de registro nao reconhecido")
        grupos[grupo] = tuple({nome: getattr(registro, nome) for nome, _tipo in colunas}
                              for registro in registros)
    return DadosV1(installation_id, ledger.data_corte, revisao, geracao, cabeca, grupos)
