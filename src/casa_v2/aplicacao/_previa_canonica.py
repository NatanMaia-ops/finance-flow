"""Forma canônica do conteúdo de uma prévia (FIN-05B-R2). Sem criptografia nova: só serialização estrita e comparação.

A confirmação reconstrói a prévia a partir do efeito recalculado dentro da transação e compara a forma canônica dela com a da
prévia recebida, campo a campo (pedido, identidade, valores, contas, datas, ocorrências, avisos, necessidade de confirmação,
token e selo). Assim o que foi apresentado tem de ser exatamente o que será executado, mesmo que alguém troque campos com
``dataclasses.replace`` ou entregue um objeto com igualdade falsificada.

Tipos aceitos são exatos (sem subclasses): None, bool, int, str, date, tuple, list, dict, MappingProxyType com chaves str e
``ContaAfetada``. Qualquer outra coisa é recusada (falha fechado), porque não há como garantir que ela mostre e execute o mesmo.
"""
from __future__ import annotations

import json
from dataclasses import fields
from datetime import date
from types import MappingProxyType

from ..dominio import domain
from ._saldos_temporais import ContaAfetada

DIVERGENCIA = "previa: conteudo diferente do apresentado"


def _invalido() -> domain.ValidationError:
    return domain.ValidationError("previa: conteudo invalido")


def _canon(v):
    t = type(v)
    if v is None or t is bool or t is int or t is str:
        return v
    if t is date:
        return {"d": v.isoformat()}
    if t is tuple or t is list:
        return {"t" if t is tuple else "l": [_canon(x) for x in v]}
    if t is dict or t is MappingProxyType:
        copia = dict(v)
        if any(type(k) is not str for k in copia):
            raise _invalido()
        return {"m": [[k, _canon(copia[k])] for k in sorted(copia)]}
    if t is ContaAfetada:
        return {"c": [_canon(getattr(v, f.name)) for f in fields(ContaAfetada)]}
    raise _invalido()


def forma_canonica(previa) -> str:
    """Texto canônico de TODOS os campos da prévia (dataclass), na ordem de declaração."""
    return json.dumps([[f.name, _canon(getattr(previa, f.name))] for f in fields(previa)],
                      ensure_ascii=True, separators=(",", ":"))


def conferir_conteudo(recebida, esperada) -> None:
    """Levanta ``ValidationError`` se o conteúdo da prévia recebida diverge do que a confirmação executaria."""
    if forma_canonica(recebida) != forma_canonica(esperada):
        raise domain.ValidationError(DIVERGENCIA)


def congelar_mapa(mapa) -> MappingProxyType:
    """Cópia própria e somente leitura de um mapa de escalares (rótulo -> centavos, rótulo -> data)."""
    return MappingProxyType(dict(mapa))
