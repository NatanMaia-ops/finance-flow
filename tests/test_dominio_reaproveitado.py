"""O domínio da V2 nasceu como cópia literal de dois arquivos do motor antigo e evolui de forma controlada (DA-9).

Dois conjuntos de pinos, que não se misturam: os **históricos** (``PINOS_MOTOR_V1``) são os SHA-256 dos arquivos do motor V1
e só o teste do oráculo os usa; os do **domínio evoluído** (``PINOS``) são os dos arquivos vivos. A FIN-06A S4.3 alterou só
``domain.py`` (estruturas do esquema 2); ``calculations.py`` continua igual ao motor V1 (decisão DA-2)."""
import hashlib
import os
from pathlib import Path

import pytest

import casa_v2.dominio.calculations as calculations
import casa_v2.dominio.domain as domain

PINOS_MOTOR_V1 = {  # SHA-256 dos arquivos copiados de Casa-do-Leite-Excel/src/v11 (HEAD 28677ca, sem modificações locais)
    "domain.py": "5c3d1c2c03f0e6b66be87843bea7c281559c75fdb4dbd86dff25e5fc566f1698",
    "calculations.py": "f3d21477888b3028ec46f9a14608e223f677f1ca2101f44515ed3fc1de84812f",
}
PINOS = {  # SHA-256 do domínio evoluído (vivo): domain.py da FIN-06A S4.3; calculations.py ainda igual ao motor V1
    "domain.py": "14293ab5b076b8d065201fbbd9aa52ac6c2713c3c2a70c66ab06e6799d0233ba",
    "calculations.py": PINOS_MOTOR_V1["calculations.py"],
}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.mark.parametrize("nome,modulo", [("domain.py", domain), ("calculations.py", calculations)])
def test_copia_confere_com_o_pino(nome, modulo):
    assert _sha(Path(modulo.__file__)) == PINOS[nome]


def test_dominio_so_importa_biblioteca_padrao_e_ele_mesmo():
    import ast
    import sys
    for modulo in (domain, calculations):
        arvore = ast.parse(Path(modulo.__file__).read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import):
                nomes = [n.name.split(".")[0] for n in no.names]
            elif isinstance(no, ast.ImportFrom):
                nomes = [] if no.level else [(no.module or "").split(".")[0]]
                if no.level:
                    assert no.module in (None, "domain"), no.module
            else:
                continue
            for n in nomes:
                assert n in sys.stdlib_module_names, f"{modulo.__name__} importa {n}"


@pytest.mark.oraculo
@pytest.mark.skipif(not os.environ.get("CDL_ENGINE_ROOT"), reason="CDL_ENGINE_ROOT nao definido")
@pytest.mark.parametrize("nome", ["domain.py", "calculations.py"])
def test_copia_identica_ao_motor_antigo(nome):
    antigo = Path(os.environ["CDL_ENGINE_ROOT"]) / "src" / "v11" / nome
    assert _sha(antigo) == PINOS_MOTOR_V1[nome]
