"""FIN-06C (ensaio integrado, corte do release 1.1): banco v1 gerado pela PRÓPRIA 1.0.2, atualização para o esquema 2,
recusa da 1.0.2 diante do banco v2 e retorno manual pelo par preservado em ``anteriores/`` (D15, docs/RETORNO_MANUAL_1_0_2.md).

Só dados sintéticos em pasta temporária. O código da 1.0.2 vem do pacote em ``entrega/`` (ignorada pelo Git) e roda em
subprocesso, depois de o oráculo conferir o pacote inteiro (SHA-256). Sem o pacote (CI limpo) o ensaio é pulado com motivo;
pacote adulterado reprova.
"""
import json
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from casa_v2 import atualizacao as at
from casa_v2.inicializacao import abrir_banco, caminhos_em
from casa_v2.persistencia.identificacao import identificar
from tests.apoio import gerador as g
from tests.apoio import oraculo_102 as o

_ABRIR = r'''
import json, sys
from pathlib import Path
src, banco = sys.argv[1], sys.argv[2]
sys.path.insert(0, src)
import casa_v2
assert Path(casa_v2.__file__).resolve().is_relative_to(Path(src).resolve()), "pacote errado"
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import RepositorioSqlite
try:
    repo = RepositorioSqlite.abrir(banco)
    try:
        print(json.dumps({"abriu": True, "digest": digest_ledger(repo.carregar().ledger),
                          "integridade": repo.verificar_integridade()["integrity_check"]}))
    finally:
        repo.fechar()
except Exception as exc:
    print(json.dumps({"abriu": False, "erro": type(exc).__name__}))
'''


@pytest.fixture(scope="module")
def pacote_102():
    s = o.situacao()
    if s.estado == o.INDISPONIVEL:
        pytest.skip(s.motivo)
    assert s.estado == o.INTEGRO, s.motivo
    return o.PACOTE


def _na_102(pacote, banco, tmp):
    exe = getattr(sys, "_base_executable", None) or sys.executable
    p = subprocess.run([exe, "-I", "-B", "-X", f"pycache_prefix={tmp / 'pyc102'}", "-c", _ABRIR, str(pacote / "src"), str(banco)],
                       capture_output=True, text=True, timeout=120, cwd=str(tmp))
    assert p.returncode == 0, p.stderr[-800:]
    return json.loads(p.stdout.strip().splitlines()[-1])


def _arvore(raiz):
    return {str(p.relative_to(raiz)): p.read_bytes() for p in sorted(raiz.rglob("*")) if p.is_file()}


def test_ensaio_atualizacao_recusa_da_102_e_retorno_manual(pacote_102, tmp_path):
    # 1. banco e backup F1 reais, gerados pela 1.0.2, instalados como o cliente os tem
    gerado = tmp_path / "gerado"
    gerado.mkdir()
    dados = o.gerar_banco_e_backup(gerado)
    base = tmp_path / "inst"
    (base / "dados").mkdir(parents=True)
    shutil.copytree(gerado / "backups", base / "backups")
    banco = base / "dados" / "financeiro.sqlite3"
    shutil.copyfile(gerado / "oraculo.sqlite", banco)
    shutil.copyfile(gerado / "oraculo.sqlite.testemunha.json", banco.with_name(banco.name + ".testemunha.json"))
    original = {"banco": banco.read_bytes(), "testemunha": banco.with_name(banco.name + ".testemunha.json").read_bytes()}
    antes = _na_102(pacote_102, banco, tmp_path)
    assert antes["abriu"] and antes["integridade"] == ["ok"] and antes["digest"] == dados["digest"]
    shutil.copyfile(gerado / "oraculo.sqlite", banco)                               # estado de antes de abrir (o banco real é WAL)
    for sufixo in ("-wal", "-shm", "-journal"):
        banco.with_name(banco.name + sufixo).unlink(missing_ok=True)
    original["banco"] = banco.read_bytes()
    assert identificar(banco).modo_wal                                              # a 1.0.2 grava o modo WAL no cabeçalho

    # 2. atualização pelo mesmo serviço que a tela usa
    c = caminhos_em(base)
    assert at.avaliar_atualizacao(c).estado == at.PRONTA
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.CONCLUIDA, r.mensagem
    anteriores = sorted((base / "dados" / "anteriores").iterdir())
    par = {nome: next(p for p in anteriores if p.name.endswith("-" + nome))
           for nome in ("financeiro.sqlite3", "financeiro.sqlite3.testemunha.json")}
    assert par["financeiro.sqlite3"].read_bytes() == original["banco"]              # o original está preservado, byte a byte
    assert par["financeiro.sqlite3.testemunha.json"].read_bytes() == original["testemunha"]

    # 3. a 1.0.2 recusa o banco v2 e não o altera
    v2_antes = _arvore(base / "dados")
    recusa = _na_102(pacote_102, banco, tmp_path)
    assert recusa["abriu"] is False
    assert _arvore(base / "dados") == v2_antes

    # 4. o operador lança algo na V2 depois da atualização: isso NÃO estará no retorno
    repo = abrir_banco(c)
    try:
        from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
        ServicoMovimentacoes(repo, hoje=lambda: date(2026, 10, 14)).registrar_entrada(
            operation_id=g.uid("op-pos-atualizacao"), conta_id=g.uid("conta0"), meio_id=g.uid("pix"), data=date(2026, 10, 14),
            valor_centavos=999, descricao="Depois da atualizacao")
        entradas_v2 = len(repo.carregar().ledger.entradas)
    finally:
        repo.fechar()

    # 5. procedimento manual (docs/RETORNO_MANUAL_1_0_2.md): preservar o banco v2 e devolver o par de anteriores/
    preservado = tmp_path / "retorno_preservado_v2"
    preservado.mkdir()
    for nome in ("financeiro.sqlite3", "financeiro.sqlite3.testemunha.json"):
        shutil.copy2(base / "dados" / nome, preservado / nome)
    for sufixo in ("-wal", "-shm"):
        assert not (base / "dados" / ("financeiro.sqlite3" + sufixo)).exists()      # banco fechado: nada pendente
    for nome in ("financeiro.sqlite3", "financeiro.sqlite3.testemunha.json"):
        (base / "dados" / nome).unlink()
        shutil.copy2(par[nome], base / "dados" / nome)

    # 6. a 1.0.2 abre o banco devolvido, no estado exato de antes da atualização
    volta = _na_102(pacote_102, banco, tmp_path)
    assert volta["abriu"] and volta["integridade"] == ["ok"] and volta["digest"] == dados["digest"]
    # o banco v2 preservado continua abrindo na V2 e guarda o lançamento que o retorno deixa para trás
    preservado_base = tmp_path / "preservado_base"
    (preservado_base / "dados").mkdir(parents=True)
    shutil.copy2(preservado / "financeiro.sqlite3", preservado_base / "dados" / "financeiro.sqlite3")
    shutil.copy2(preservado / "financeiro.sqlite3.testemunha.json", preservado_base / "dados" / "financeiro.sqlite3.testemunha.json")
    repo2 = abrir_banco(caminhos_em(preservado_base))
    try:
        assert len(repo2.carregar().ledger.entradas) == entradas_v2
    finally:
        repo2.fechar()
