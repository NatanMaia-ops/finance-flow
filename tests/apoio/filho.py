"""Processo filho para os testes de interrupção: aplica N operações e morre (os._exit) na K-ésima chamada de gancho.

Uso: filho.py <banco> <k> <n_ops>.  k = 0 não mata. Código de saída 77 = morreu de propósito.
"""
import os
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

from casa_v2.aplicacao.servicos import ServicoFinanceiro  # noqa: E402
from casa_v2.persistencia.repositorio import RepositorioSqlite  # noqa: E402
from tests.apoio import gerador as g  # noqa: E402


def operacoes(svc, n):
    for i in range(1, n + 1):
        ob = svc.criar_obrigacao(operation_id=g.uid(f"filho-ob{i}"), data_origem=date(2026, 3, 1),
                                 fornecedor_id=g.uid("forn0"), categoria_id=g.uid("cat0"), descricao=f"C{i}",
                                 valor_original=Decimal("100.00") * i, vencimento=date(2026, 4, 1), condicao="30")
        svc.registrar_pagamento(operation_id=g.uid(f"filho-pg{i}"), obrigacao_id=ob.dados["obrigacao_id"],
                                data=date(2026, 3, 5), conta_id=g.uid("conta0"), meio_id=g.uid("pix"),
                                valor=Decimal("40.00"))


if __name__ == "__main__":
    banco, k, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    contador = [0]

    def gancho(nome):
        contador[0] += 1
        if k and contador[0] == k:
            os._exit(77)

    with RepositorioSqlite.abrir(banco, ganchos=gancho) as repo:
        operacoes(ServicoFinanceiro(repo), n)
    sys.exit(0)
