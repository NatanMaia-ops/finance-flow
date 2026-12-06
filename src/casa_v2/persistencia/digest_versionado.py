"""Despacho explícito de digests sem converter estados entre versões."""
from __future__ import annotations

from ..dominio.domain import Ledger
from . import canonico
from .legado_v1.digest import digest_v1
from .legado_v1.leitor import DadosV1


def digest_por_versao(valor, versao: int) -> str:
    if type(versao) is not int or versao not in (1, 2):
        raise ValueError("versao de digest nao suportada")
    if versao == 1:
        if type(valor) is not DadosV1:
            raise TypeError("digest V1 exige DadosV1")
        return digest_v1(valor)
    if type(valor) is not Ledger:
        raise TypeError("digest V2 exige Ledger")
    if canonico.VERSAO_DIGEST != 2:
        raise ValueError("versao do digest vivo divergente")
    return canonico.digest_ledger(valor)
