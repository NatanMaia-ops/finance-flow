from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from casa_v2.dominio import calculations as calc, domain as d
from tests.apoio import gerador as g
from casa_v2.aplicacao._saldos_temporais import avaliar_contas


def test_entrada_estorno_e_correcao_temporais():
    base = g.base()
    conta, meio = base.contas[0], base.meios[0]
    dia = max(g.CORTE, conta.data_abertura)
    original = d.Entrada(g.uid('fin06b-e'), dia, conta.id, meio.id, Decimal('100.00'), 'entrada')
    estorno = d.EstornoEntrada(g.uid('fin06b-x'), original.id, dia.replace(day=15), Decimal('100.00'), 'erro')
    novo = d.Entrada(g.uid('fin06b-n'), dia.replace(day=15), conta.id, meio.id, Decimal('70.00'), 'corrigida', corrige_id=original.id)
    ledger = replace(base, entradas=(original, novo), estornos_entrada=(estorno,))
    assert calc.saldo_real(ledger, conta.id, dia) == conta.saldo_abertura + Decimal('100.00')
    assert calc.saldo_real(ledger, conta.id, dia.replace(day=15)) == conta.saldo_abertura + Decimal('70.00')
    assert calc.entrou_no_periodo(ledger, dia, dia.replace(day=15)) == Decimal('70.00')
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, estornos_entrada=(estorno, replace(estorno, id=g.uid('fin06b-x2')))))
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, entradas=(original, replace(novo, corrige_id=g.uid('nao-existe')))))
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, estornos_entrada=(replace(estorno, data=dia - timedelta(days=1)),), entradas=(original, novo)))


def test_modalidades_e_recusas():
    base = g.base()
    conta, meio = base.contas[0], base.meios[0]
    dia = max(g.CORTE, conta.data_abertura)
    anterior = d.Entrada(g.uid('modal-e'), dia + timedelta(days=10), conta.id, meio.id, Decimal('100.00'), 'original')
    reversao = d.EstornoEntrada(g.uid('modal-x'), anterior.id, anterior.data, anterior.valor, 'anulacao')
    substituta = d.Entrada(g.uid('modal-n'), dia + timedelta(days=5), conta.id, meio.id, Decimal('80.00'), 'retificacao', corrige_id=anterior.id)
    ledger = replace(base, entradas=(anterior, substituta), estornos_entrada=(reversao,))
    assert calc.saldo_real(ledger, conta.id, dia + timedelta(days=4)) == conta.saldo_abertura
    assert calc.saldo_real(ledger, conta.id, dia + timedelta(days=5)) == conta.saldo_abertura + Decimal('80.00')
    assert calc.saldo_real(ledger, conta.id, anterior.data) == conta.saldo_abertura + Decimal('80.00')
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, estornos_entrada=(replace(reversao, valor=Decimal('1.00')),)))
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, entradas=(anterior, substituta, replace(substituta, id=g.uid('modal-n2')))))
    ciclo = replace(anterior, corrige_id=substituta.id)
    outro = d.EstornoEntrada(g.uid('modal-x2'), substituta.id, substituta.data, substituta.valor, 'erro')
    with pytest.raises(d.ValidationError):
        d.validate_ledger(replace(ledger, entradas=(ciclo, substituta), estornos_entrada=(reversao, outro)))


def test_sucessor_exige_estorno_do_original():
    base = g.base()
    conta, meio = base.contas[0], base.meios[0]
    anterior = d.Entrada(g.uid('m7-original'), g.CORTE, conta.id, meio.id, Decimal('10.00'), 'original')
    seguinte = d.Entrada(g.uid('m7-sucessor'), g.CORTE, conta.id, meio.id, Decimal('11.00'), 'nova', corrige_id=anterior.id)
    with pytest.raises(d.ValidationError, match='vinculo de correcao invalido'):
        d.validate_ledger(replace(base, entradas=(anterior, seguinte)))


def test_estorno_intermediario_revela_pior_saldo_temporal():
    base = g.base()
    conta = replace(base.contas[0], saldo_abertura=Decimal('-20.00'))
    meio = base.meios[0]
    d1, d10, d15 = (g.CORTE + timedelta(days=n) for n in (0, 9, 14))
    e1 = d.Entrada(g.uid('m8-e1'), d1, conta.id, meio.id, Decimal('40.00'), 'um')
    e2 = d.Entrada(g.uid('m8-e2'), d1, conta.id, meio.id, Decimal('40.00'), 'dois')
    e3 = d.Entrada(g.uid('m8-e3'), d15, conta.id, meio.id, Decimal('30.00'), 'tres')
    x2 = d.EstornoEntrada(g.uid('m8-x2'), e2.id, d10, e2.valor, 'erro')
    x1 = d.EstornoEntrada(g.uid('m8-x1'), e1.id, d1, e1.valor, 'erro')
    antes = replace(base, contas=(conta, *base.contas[1:]), entradas=(e1,e2,e3), estornos_entrada=(x2,))
    depois = replace(antes, estornos_entrada=(x2,x1))
    contas, pior = avaliar_contas(antes, depois, d15, d1, (conta.id,))
    assert contas[0].hoje_depois == 1000
    assert contas[0].pior_data == d10 and pior == -2000
