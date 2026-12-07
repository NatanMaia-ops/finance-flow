"""FIN-06A, defeito achado no ensaio da FIN-06C: o banco gravado pela 1.0.2 fica com o cabeçalho em modo WAL mesmo depois
do fechamento normal (``journal_mode = WAL`` é persistente) e sem ``-wal``/``-shm``. Esse banco tem de ser aceito como origem
da atualização, sem ser aberto de forma que crie auxiliares nem alterado.

Só dados sintéticos em pasta temporária.
"""
import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from casa_v2 import atualizacao as at
from casa_v2.inicializacao import caminhos_em
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.identificacao import identificar
from casa_v2.persistencia.legado_v1 import verificacao as vf
from tests.apoio import fixtures_v1 as fx


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _com_cabecalho_wal(arquivo: Path) -> None:
    """Como a 1.0.2 deixa o banco: modo WAL gravado no cabeçalho, WAL já consolidado, sem auxiliares."""
    con = sqlite3.connect(str(arquivo), isolation_level=None)
    try:
        assert con.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
    finally:
        con.close()
    assert identificar(arquivo).modo_wal
    assert not [p for p in arquivo.parent.glob(arquivo.name + "-*")]


@pytest.fixture(params=[fx.fx_vazio, fx.fx_historico], ids=["vazio", "historico"])
def inst_wal(tmp_path, request):
    base = tmp_path / "inst"
    (base / "dados").mkdir(parents=True)
    gerado = request.param(tmp_path / "gerado.sqlite")
    ref = fx.criar_backup_f1(gerado, tmp_path / "referencia")                  # o backup é do estado do banco do operador
    shutil.copytree(ref.parent, base / "backups")
    banco = base / "dados" / "financeiro.sqlite3"
    shutil.copyfile(gerado, banco)                                             # o BANCO VIVO (não a cópia do backup)
    _com_cabecalho_wal(banco)
    d = vf.inspecionar_v1(ref.with_name(vf.verificar_backup_v1(ref).manifesto.arquivo)).dados
    if d.revisao:
        testemunha.gravar(banco, testemunha.Marco(d.installation_id, d.geracao, d.revisao, d.cabeca))
    return caminhos_em(base), banco


def _arvore(raiz):
    return {str(p.relative_to(raiz)): _sha(p) for p in sorted(raiz.rglob("*")) if p.is_file()}


def test_avaliar_aceita_origem_em_modo_wal_sem_alterar_nada(inst_wal):
    c, banco = inst_wal
    antes = _arvore(c.base)
    s = at.avaliar_atualizacao(c)
    assert s.estado == at.PRONTA, s.mensagem
    assert _arvore(c.base) == antes                                            # nem bytes alterados, nem -wal/-shm criados


def test_atualiza_origem_em_modo_wal_e_preserva_o_original_byte_a_byte(inst_wal):
    c, banco = inst_wal
    original = banco.read_bytes()
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.CONCLUIDA, r.mensagem
    anteriores = [p for p in (c.base / "dados" / "anteriores").iterdir() if p.name.endswith("-financeiro.sqlite3")]
    assert len(anteriores) == 1 and anteriores[0].read_bytes() == original       # o cabeçalho WAL original também é preservado
    assert identificar(c.banco).versao == 2
