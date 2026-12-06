"""Referência estrutural V2, sem abrir nem alterar bancos de arquivo."""
from __future__ import annotations

import functools
import sqlite3

from . import assinatura, esquema

SHA_ASSINATURA_V2 = "971e9d0cb1cf0d3b59273528cd0867ba30f53c2ce605e607e8ff8f47d1b900f0"


@functools.lru_cache(maxsize=1)
def assinatura_referencia_v2() -> assinatura.Assinatura:
    con = sqlite3.connect(":memory:")
    try:
        for v in (1, 2):
            for sql in esquema.MIGRACOES[v]:
                con.execute(sql)
        con.execute(f"PRAGMA application_id = {esquema.APPLICATION_ID}")
        con.execute("PRAGMA user_version = 2")
        ref = assinatura.extrair(con)
    finally:
        con.close()
    if ref.sha256 != SHA_ASSINATURA_V2:
        raise assinatura.AssinaturaIndeterminada("referencia do esquema 2 nao reproduz o valor dourado")
    return ref


def conferir_assinatura_v2(con: sqlite3.Connection) -> assinatura.Comparacao:
    """A comparação informa se a estrutura coincide; não altera a conexão."""
    return assinatura.comparar(assinatura.extrair(con), assinatura_referencia_v2())
