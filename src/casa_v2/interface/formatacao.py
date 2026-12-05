"""Formatação e conversão de entradas da interface (DEV-01C1). Sem Flet, sem banco, sem ``float``.

Dinheiro é sempre ``int`` em centavos; a conversão do texto digitado só aceita o formato brasileiro e recusa o ambíguo
(``1.23``, ``1,234``, ``-5``, ``1e3``) em vez de adivinhar. Datas são ``dd/mm/aaaa``. Os dígitos usam ``re.ASCII``.
As mensagens de ``EntradaInvalida`` são feitas para o usuário e não repetem o que foi digitado.
"""
from __future__ import annotations

import re
from datetime import date

from ..aplicacao.pagamentos_funcionarios import MAX_CENTAVOS

_VALOR = re.compile(r"(?:R\$\s*)?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?", re.ASCII)
_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})", re.ASCII)


class EntradaInvalida(ValueError):
    """O texto digitado não é um valor ou uma data válidos. A mensagem é voltada ao usuário."""


def formatar_reais(centavos: int) -> str:
    """``123456`` -> ``R$ 1.234,56``; negativo -> ``-R$ 10,00``."""
    if type(centavos) is not int:
        raise TypeError("formatar_reais: centavos inteiros")
    sinal = "-" if centavos < 0 else ""
    reais, resto = divmod(abs(centavos), 100)
    return f"{sinal}R$ {reais:,}".replace(",", ".") + f",{resto:02d}"


def converter_reais(texto: str) -> int:
    """``'1.234,56'`` ou ``'R$ 10'`` -> centavos. Recusa vazio, negativo, mais de 2 decimais e agrupamento ambíguo."""
    if not isinstance(texto, str) or not texto.strip():
        raise EntradaInvalida("Informe o valor.")
    m = _VALOR.fullmatch(texto.strip())
    if m is None:
        raise EntradaInvalida("Valor inválido. Use o formato 1.234,56 (sem sinal e com até duas casas decimais).")
    inteiro, frac = m.group(1).replace(".", ""), (m.group(2) or "").ljust(2, "0")
    centavos = int(inteiro) * 100 + int(frac)
    if centavos > MAX_CENTAVOS:
        raise EntradaInvalida("Valor acima do limite permitido.")
    return centavos


def formatar_data(valor: date) -> str:
    if type(valor) is not date:
        raise TypeError("formatar_data: date")
    return f"{valor.day:02d}/{valor.month:02d}/{valor.year:04d}"


def converter_data(texto: str) -> date:
    """``'01/06/2026'`` -> ``date``. Recusa dia ou mês inexistente e qualquer outro formato."""
    if not isinstance(texto, str) or not texto.strip():
        raise EntradaInvalida("Informe a data.")
    m = _DATA.fullmatch(texto.strip())
    if m is None:
        raise EntradaInvalida("Data inválida. Use o formato dd/mm/aaaa.")
    dia, mes, ano = (int(g) for g in m.groups())
    try:
        return date(ano, mes, dia)
    except ValueError:
        raise EntradaInvalida("Data inexistente no calendário.") from None


def texto_pior_saldo(contas) -> str:
    """Contas com saldo negativo criado ou agravado em data relevante (FIN-04B), no texto do aviso: "Caixa (-R$ 20,00 em
    27/11/2026)". Só apresenta o que o serviço já calculou (``pior_data`` e ``pior_depois``); vazio se não houver."""
    return "; ".join(f"{c.nome} ({formatar_reais(c.pior_depois)} em {formatar_data(c.pior_data)})"
                     for c in contas if getattr(c, "pior_data", None) is not None)
