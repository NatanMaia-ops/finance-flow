"""Contratos puros da projeção histórica; somente dados sintéticos."""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.dominio import domain
from casa_v2.persistencia.legado_v1.digest import digest_v1
from casa_v2.persistencia.migracao_projecao import ProjecaoImpossivel, projetar_para_v1


def test_projecao_preserva_digest_v1_de_ledger_vazio():
    dados = projetar_para_v1(domain.Ledger(data_corte=date(2026, 1, 1)), installation_id="1" * 36,
                             revisao=0, geracao=1, cabeca="0" * 64)
    assert digest_v1(dados) == "4b69333a3a9c783b7148b092e68f51d23c03f81a1a4a3602637acf3fa5eee87e"


def test_projecao_preserva_valores_de_entrada_v1():
    entrada = domain.Entrada(id="1" * 36, data=date(2026, 1, 1), conta_id="2" * 36,
                             meio_id="3" * 36, valor=Decimal("1.20"), descricao="sintetico")
    dados = projetar_para_v1(domain.Ledger(entradas=(entrada,)), installation_id="4" * 36,
                             revisao=2, geracao=1, cabeca="5" * 64)
    assert dados.grupos["entradas"][0]["valor"] == Decimal("1.20")
    assert "corrige_id" not in dados.grupos["entradas"][0]
    assert (dados.revisao, dados.geracao, dados.cabeca) == (2, 1, "5" * 64)
    with pytest.raises(ProjecaoImpossivel):
        projetar_para_v1(domain.Ledger(entradas=(replace(entrada, corrige_id="6" * 36),)),
                         installation_id="4" * 36, revisao=2, geracao=1, cabeca="5" * 64)


@pytest.mark.parametrize("campo,valor", [
    ("estornos_entrada", domain.EstornoEntrada(id="1" * 36, entrada_id="2" * 36,
                                                 data=date(2026, 1, 1), valor=Decimal("1.00"))),
    ("remocoes", domain.RemocaoCadastral(id="3" * 36, tabela="conta", registro_id="4" * 36,
                                          data=date(2026, 1, 1))),
])
def test_projecao_recusa_grupos_v2_preenchidos(campo, valor):
    ledger = replace(domain.Ledger(), **{campo: (valor,)})
    with pytest.raises(ProjecaoImpossivel):
        projetar_para_v1(ledger, installation_id="4" * 36, revisao=2, geracao=1, cabeca="5" * 64)
