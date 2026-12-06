"""Vetores sintéticos para a identidade determinística do evento B3."""
import hashlib
import json
import uuid

import pytest

from casa_v2.persistencia import migracao_evento
from casa_v2.persistencia.assinatura_v2 import SHA_ASSINATURA_V2
from casa_v2.persistencia.legado_v1.verificacao import SHA_ASSINATURA_V1


def test_identidade_e_pedido_b3_reproduzem_contrato():
    instalacao = "00000000-0000-4000-8000-000000000001"
    cabeca = "a" * 64
    identidade = migracao_evento.identidade_migracao(instalacao, cabeca)
    espaco = uuid.uuid5(uuid.NAMESPACE_DNS, "migracao.casa-do-leite.v2.invalid")
    assert identidade == str(uuid.uuid5(espaco, "cdl:migracao_esquema:1:2:" + instalacao + ":" + cabeca))
    assert identidade == "dace163e-2ff7-5f51-a174-2f1fb3371ada"
    pedido = {"tipo": "migracao_esquema", "de": 1, "para": 2, "installation_id": instalacao,
              "geracao": 3, "revisao_fonte": 17, "cabeca_fonte": cabeca, "digest_v1": "b" * 64,
              "assinatura_v1": SHA_ASSINATURA_V1, "assinatura_v2": SHA_ASSINATURA_V2}
    esperado = hashlib.sha256(json.dumps(pedido, sort_keys=True, ensure_ascii=True,
                                         separators=(",", ":")).encode("ascii")).hexdigest()
    assert migracao_evento.hash_pedido_migracao(instalacao, 3, 17, cabeca, "b" * 64) == esperado


@pytest.mark.parametrize("geracao,revisao,cabeca,digest", [(True, 0, "a" * 64, "b" * 64),
    (1, -1, "a" * 64, "b" * 64), (1, 0, "A" * 64, "b" * 64), (1, 0, "a" * 64, "b" * 63)])
def test_pedido_rejeita_campos_invalidos(geracao, revisao, cabeca, digest):
    with pytest.raises(ValueError):
        migracao_evento.hash_pedido_migracao("00000000-0000-4000-8000-000000000001", geracao,
                                             revisao, cabeca, digest)
