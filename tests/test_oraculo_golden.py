"""Equivalência com os cenários golden do motor antigo, atravessando o SQLite.

Fluxo: livro do gerador antigo -> JSON -> V2 (grava no SQLite, fecha, reabre, relê) -> JSON -> motor antigo calcula
``impressao`` (posicao.montar + pagar.listar + saldos por compromisso) -> compara com ``golden_equivalencia.json``
(SHA-256 gerado pelo código antigo, lido do repositório antigo sem alterá-lo).

Exige CDL_ENGINE_ROOT (raiz do repositório antigo). Sem ela, é pulado e a suíte diz isso.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from casa_v2.dominio import domain
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import json_ledger as jl
from tests.conftest import op

RAIZ_ANTIGA = os.environ.get("CDL_ENGINE_ROOT")
pytestmark = [pytest.mark.oraculo,
              pytest.mark.skipif(not RAIZ_ANTIGA, reason="CDL_ENGINE_ROOT nao definido: oraculo nao executado")]

ORACULO = Path(__file__).parent / "oraculo" / "oraculo_antigo.py"


def _oraculo(*args):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-I", "-B", str(ORACULO), *map(str, args)], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, env=env, timeout=1500)
    assert p.returncode == 0, p.stderr[-1500:]
    return p.stdout


def _atravessar_sqlite(origem: Path, destino: Path, tmp: Path, relogio):
    destino.mkdir(exist_ok=True)
    for arq in sorted(origem.glob("*.json")):
        ledger = jl.ler(arq, domain)
        banco = tmp / f"{arq.stem}.sqlite"
        with RepositorioSqlite.criar(banco, data_corte=ledger.data_corte, relogio=relogio) as r:
            r.executar(operation_id=op(0), tipo="carga_sintetica", request_hash="0" * 64,
                       transformar=lambda antigo, L=ledger: (L, {}))
        with RepositorioSqlite.abrir(banco) as r:              # fechou e reabriu: tudo vem do disco
            relido = r.carregar().ledger
        assert digest_ledger(relido) == digest_ledger(ledger), arq.stem
        assert relido == ledger, arq.stem
        jl.gravar(destino / arq.name, relido)


def _golden():
    return json.loads((Path(RAIZ_ANTIGA) / "tests" / "golden_equivalencia.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def mundo(tmp_path_factory, relogio_modulo):
    base = tmp_path_factory.mktemp("oraculo")
    _oraculo("gerar", RAIZ_ANTIGA, base / "origem", 1, 200, 1)
    _atravessar_sqlite(base / "origem", base / "relido", base, relogio_modulo)
    return base


@pytest.fixture(scope="module")
def relogio_modulo():
    return lambda: "2026-10-13T12:00:00+00:00"


def test_200_livros_pequenos_e_4_grandes_batem_com_o_golden_depois_do_sqlite(mundo):
    golden = _golden()
    saida = json.loads(_oraculo("impressao", RAIZ_ANTIGA, mundo / "relido"))
    esperado = {f"s{k}": v for k, v in golden["sementes"].items()}
    esperado.update({f"g{k}": v for k, v in golden["grandes"].items()})
    assert set(saida) == set(esperado) and len(saida) == 204
    diferentes = sorted(k for k in esperado if saida[k] != esperado[k])
    assert not diferentes, f"saida diferente do golden em {diferentes}"


def test_o_oraculo_antigo_sobre_o_livro_original_tambem_bate_com_o_golden(mundo):
    """Controle: o caminho sem SQLite dá o mesmo golden, então a comparação acima mede a persistência, não o oráculo."""
    golden = _golden()
    saida = json.loads(_oraculo("impressao", RAIZ_ANTIGA, mundo / "origem"))
    assert saida["s1"] == golden["sementes"]["1"] and saida["g1000c"] == golden["grandes"]["1000c"]
