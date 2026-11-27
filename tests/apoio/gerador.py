"""Gerador sintético determinístico de Ledger para os testes da POC (nenhum dado real; ids por UUID v5)."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from casa_v2.dominio import domain as d

CORTE = date(2026, 1, 1)
REF = date(2026, 10, 13)


def uid(nome: str) -> str:
    return str(uuid5(NAMESPACE_URL, "casa-v2-poc/" + nome))


def cents(n: int) -> Decimal:
    return Decimal(n).scaleb(-2)


def base() -> d.Ledger:
    """Catálogos mínimos válidos, sem compromissos."""
    return d.Ledger(
        data_corte=CORTE,
        fornecedores=tuple(d.Fornecedor(uid(f"forn{i}"), f"Fornecedor {i}") for i in range(5)),
        categorias=tuple(d.Categoria(uid(f"cat{i}"), f"Categoria {i}") for i in range(3)),
        contas=(d.ContaFinanceira(uid("conta0"), "Caixa", "caixa", cents(1_000_000_00), CORTE),
                d.ContaFinanceira(uid("conta1"), "Banco", "banco", cents(500_000_00), CORTE)),
        meios=(d.MeioPagamento(uid("pix"), "PIX", "ambos", True, "comum"),
               d.MeioPagamento(uid("boleto"), "Boleto", "saida", True, "comum"),
               d.MeioPagamento(uid("cheque"), "Cheque", "saida", True, "cheque")),
    )


def com_obrigacoes(n: int, *, com_pagamentos: bool = True) -> d.Ledger:
    """``n`` compromissos determinísticos; um terço pago por inteiro, um terço parcial, o resto em aberto."""
    led = base()
    obs, pags = [], []
    for i in range(n):
        origem = CORTE + timedelta(days=(i * 7) % 250)
        valor = cents(10_000 + (i * 1237) % 900_000)
        o = d.Obrigacao(uid(f"ob{i}"), origem, uid(f"forn{i % 5}"), uid(f"cat{i % 3}"), f"Compra {i:05d}", valor,
                        origem + timedelta(days=10 + i % 30), "30 dias")
        obs.append(o)
        if com_pagamentos and i % 3 != 2:
            parte = valor if i % 3 == 0 else cents(int(valor.scaleb(2)) // 3)
            pags.append(d.Pagamento(uid(f"pg{i}"), o.id, origem + timedelta(days=3), uid(f"conta{i % 2}"),
                                    uid("pix"), parte, f"pagamento {i}"))
    return d.Ledger(**{**led.__dict__, "obrigacoes": tuple(obs), "pagamentos": tuple(pags)})
