"""Identidade e hash do pedido do evento de migração B3.

Este módulo não migra bancos nem concede autorização de promoção.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from .assinatura_v2 import SHA_ASSINATURA_V2
from .legado_v1.verificacao import SHA_ASSINATURA_V1

TIPO_MIGRACAO = "migracao_esquema"
_NS = uuid.uuid5(uuid.NAMESPACE_DNS, "migracao.casa-do-leite.v2.invalid")
_HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)


def _validar_identidade(instalacao: str, cabeca: str) -> None:
    try:
        if type(instalacao) is not str or str(uuid.UUID(instalacao)) != instalacao:
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise ValueError("identidade da instalacao invalida") from exc
    if type(cabeca) is not str or not _HEX.fullmatch(cabeca):
        raise ValueError("cabeca invalida")


def identidade_migracao(instalacao: str, cabeca: str) -> str:
    _validar_identidade(instalacao, cabeca)
    return str(uuid.uuid5(_NS, "cdl:migracao_esquema:1:2:" + instalacao + ":" + cabeca))


def hash_pedido_migracao(instalacao: str, geracao: int, revisao: int, cabeca: str, digest: str) -> str:
    _validar_identidade(instalacao, cabeca)
    if (type(geracao) is not int or geracao < 1 or type(revisao) is not int or revisao < 0
            or type(digest) is not str or not _HEX.fullmatch(digest)):
        raise ValueError("pedido de migracao invalido")
    pedido = {"tipo": TIPO_MIGRACAO, "de": 1, "para": 2, "installation_id": instalacao,
              "geracao": geracao, "revisao_fonte": revisao, "cabeca_fonte": cabeca, "digest_v1": digest,
              "assinatura_v1": SHA_ASSINATURA_V1, "assinatura_v2": SHA_ASSINATURA_V2}
    texto = json.dumps(pedido, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(texto.encode("ascii")).hexdigest()
