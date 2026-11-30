"""Isolamento do harness de mutação: a working tree original nunca recebe mutação (dados sintéticos, projeto de mentira)."""
import subprocess
import sys

import pytest

from tests.medidas import mutacao

ALVO = "src/casa_v2/x.py"


@pytest.fixture
def projeto(tmp_path):
    raiz = tmp_path / "origem"
    arquivos = {
        ALVO: "def f(v):\n    if len(v) > 3:\n        raise ValueError\n",
        "src/casa_v2/nova.py": "NOVA = 1\n",            # simula arquivo nao rastreado da etapa
        "tests/test_x.py": "def test_x():\n    assert True\n",
        "docs/ESQUEMA.md": "# esquema\n",
        "pytest.ini": "[pytest]\npythonpath = src .\n",
        ".venv/Lib/pacote.py": "X = 1\n",
        "src/casa_v2/__pycache__/x.cpython-314.pyc": "lixo",
        "src/casa_v2/banco.sqlite": "dados",
        "src/casa_v2/banco.sqlite-wal": "dados",
        "tmp/rascunho.txt": "x",
        "tests/.env": "SEGREDO=x",
        "tests/credenciais.json": "{}",
        ".git/config": "x",
    }
    for rel, texto in arquivos.items():
        caminho = raiz / rel
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(texto.encode("utf-8"))
    return raiz


def _filho(codigo):
    """Comando que roda `codigo` (Python) com a copia em sys.argv[1]; o filho NUNCA recebe o caminho da origem."""
    return lambda copia: [sys.executable, "-B", "-c", codigo, str(copia)]


def _temporarios(base):
    return sorted(p.name for p in base.iterdir())


def test_snapshot_leva_o_trabalho_nao_commitado_e_exclui_o_resto(projeto):
    assert mutacao.listar_snapshot(projeto) == sorted([
        ALVO, "src/casa_v2/nova.py", "tests/test_x.py", "docs/ESQUEMA.md", "pytest.ini",
    ])


def test_snapshot_copia_bytes_exatos(projeto, tmp_path):
    (projeto / "tests" / "crlf.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    destino = tmp_path / "copia"
    hashes = mutacao.criar_snapshot(projeto, destino)
    assert (destino / "tests" / "crlf.py").read_bytes() == b"a = 1\r\nb = 2\r\n"
    assert mutacao.hashes_de(destino, hashes) == hashes
    assert not (destino / ".venv").exists() and not (destino / "src/casa_v2/banco.sqlite").exists()


def test_mutacao_na_copia_nao_altera_o_original(projeto, tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    antes = mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto))
    codigo, intacto = mutacao.executar_isolado(projeto, [], base_tmp=base, comando=_filho(
        "import sys, pathlib\n"
        f"p = pathlib.Path(sys.argv[1]) / '{ALVO}'\n"
        "p.write_text(p.read_text().replace('len(v) > 3', 'False'))\n"
        "assert 'False' in p.read_text()\n"))
    assert (codigo, intacto) == (0, True)
    assert mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto)) == antes
    assert "len(v) > 3" in (projeto / ALVO).read_text()
    assert _temporarios(base) == []                       # a copia temporaria foi removida


def test_interrupcao_forcada_do_filho_nao_deixa_mutante_no_original(projeto, tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    antes = mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto))
    codigo, intacto = mutacao.executar_isolado(projeto, [], base_tmp=base, comando=_filho(
        # morte sem `finally`: e o cenario que deixou o resíduo L6 na working tree antes do isolamento
        "import os, sys, pathlib\n"
        f"p = pathlib.Path(sys.argv[1]) / '{ALVO}'\n"
        "p.write_text('if False:\\n')\n"
        "os._exit(9)\n"))
    assert (codigo, intacto) == (9, True)
    assert mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto)) == antes
    assert _temporarios(base) == []


def test_interrupcao_do_pai_limpa_a_copia_e_preserva_o_original(projeto, tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    antes = mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto))

    def interrompe(_copia):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        mutacao.executar_isolado(projeto, [], base_tmp=base, comando=interrompe)
    assert mutacao.hashes_de(projeto, mutacao.listar_snapshot(projeto)) == antes
    assert _temporarios(base) == []


def test_alteracao_do_original_durante_a_execucao_e_detectada(projeto, tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    alvo = projeto / ALVO
    codigo, intacto = mutacao.executar_isolado(projeto, [], base_tmp=base, comando=_filho(
        f"import pathlib\npathlib.Path({str(alvo)!r}).write_text('if False:\\n')\n"))
    assert codigo == 0 and intacto is False


def test_limpeza_recusa_pastas_que_nao_sao_a_copia_temporaria(projeto, tmp_path):
    with pytest.raises(RuntimeError):
        mutacao._remover_temporario(projeto, projeto)
    with pytest.raises(RuntimeError):
        mutacao._remover_temporario(projeto / "src", projeto)
    with pytest.raises(RuntimeError):
        mutacao._remover_temporario(tmp_path, projeto)       # pai da origem, sem o prefixo
    assert (projeto / ALVO).is_file()


def test_validar_trechos_exige_exatamente_uma_ocorrencia(projeto):
    alvo = projeto / ALVO
    ok = ("ok", alvo, "if len(v) > 3:", "if False:", [])
    zero = ("zero", alvo, "if False:", "x", [])                # o substituto ja presente nao conta como contaminacao
    dobro = ("dobro", alvo, "v", "w", [])
    problemas = mutacao.validar_trechos([ok, zero, dobro])
    assert len(problemas) == 2 and problemas[0].startswith("zero:") and problemas[1].startswith("dobro:")


def test_argumentos_resolvem_so_o_arquivo_de_saida():
    resolvidos = mutacao._argumentos_absolutos(["--b03", "--filtro", "L6", "saida.txt"])
    assert resolvidos[:3] == ["--b03", "--filtro", "L6"] and resolvidos[3].endswith("saida.txt")
    assert resolvidos[3] != "saida.txt"


def test_script_recusa_rodar_mutacao_fora_da_copia_isolada():
    """O guarda de main(): com a variavel de isolamento ligada mas RAIZ fora de uma pasta cdl-mutacao-*, nada e mutado."""
    import os
    env = {**os.environ, mutacao.ISOLADO: "1"}
    p = subprocess.run([sys.executable, "-B", str(mutacao.RAIZ / "tests" / "medidas" / "mutacao.py"), "--b03"],
                       env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert p.returncode != 0 and "copia temporaria isolada" in (p.stderr + p.stdout)


def test_casa_v2_vem_da_raiz_atual():
    """Rodando num snapshot, o pytest.ini da copia (pythonpath = src .) faz o import apontar para a copia."""
    from pathlib import Path

    import casa_v2
    raiz = Path(__file__).resolve().parents[1]
    assert raiz in Path(casa_v2.__file__).resolve().parents
    assert (raiz / "src") in Path(casa_v2.__file__).resolve().parents


def test_pasta_com_prefixo_mas_sem_marca_nao_e_snapshot(projeto, tmp_path):
    falsa = tmp_path / (mutacao.PREFIXO_TMP + "falsa")
    mutacao.criar_snapshot(projeto, falsa)
    assert mutacao.conferir_snapshot(falsa, "qualquer") == "sem marca de snapshot"


def test_marca_valida_exige_token_origem_distinta_e_manifesto_integro(projeto, tmp_path):
    import json
    copia = tmp_path / "copia"
    hashes = mutacao.criar_snapshot(projeto, copia)
    marca = {"token": "abc", "origem": str(projeto), "arquivos": hashes}
    (copia / mutacao.MARCA).write_text(json.dumps(marca), encoding="utf-8")
    assert mutacao.conferir_snapshot(copia, "abc") is None
    assert mutacao.conferir_snapshot(copia, "outro") == "token do snapshot nao confere"
    assert mutacao.conferir_snapshot(copia, None) == "token do snapshot nao confere"
    (copia / ALVO).write_text("adulterado\n")
    assert mutacao.conferir_snapshot(copia, "abc") == "o snapshot nao confere com o manifesto"
    # a propria origem com uma marca copiada nao vale
    (projeto / mutacao.MARCA).write_text(json.dumps(marca), encoding="utf-8")
    assert mutacao.conferir_snapshot(projeto, "abc") == "a raiz e a propria origem"


def test_executar_isolado_grava_a_marca_somente_na_copia(projeto, tmp_path):
    base = tmp_path / "tmp"
    base.mkdir()
    codigo, intacto = mutacao.executar_isolado(projeto, [], base_tmp=base, comando=_filho(
        "import sys, pathlib, os\n"
        "raiz = pathlib.Path(sys.argv[1])\n"
        "assert (raiz / '.cdl-mutacao-snapshot.json').is_file() and os.environ['CDL_MUTACAO_TOKEN']\n"))
    assert (codigo, intacto) == (0, True) and not (projeto / mutacao.MARCA).exists()
