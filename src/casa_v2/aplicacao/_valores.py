"""Conversão segura entre Decimal (domínio) e centavos inteiros (aplicação/interface)."""
from __future__ import annotations

from decimal import Decimal

from ..dominio import domain

MAX_CENTAVOS = 99_999_999_999_999  # 999999999999.99, limite do domínio


def centavos_de_decimal(valor: Decimal) -> int:
    if not isinstance(valor, Decimal) or not valor.is_finite() or valor != valor.quantize(Decimal("0.01")):
        raise domain.ValidationError("valor monetario sem exatidao de centavos")
    return int(valor.scaleb(2))


def decimal_de_centavos(centavos: int) -> Decimal:
    if type(centavos) is not int:
        raise TypeError("centavos: inteiro obrigatorio")
    return Decimal(centavos).scaleb(-2)
