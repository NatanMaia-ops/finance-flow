import json
import shutil
import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import (
    CadeiaInvalida, RepositorioError, RepositorioSqlite, RollbackSuspeito, verificar_cadeia,
)
from tests.apoio import gerador as g
from tests.conftest import op, semear


def _obrigacao(repo, n):
    return ServicoFinanceiro(repo).criar_obrigacao(
        operation_id=op(n), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"), categoria_id=g.uid("cat0"),
        descricao=f"C{n}", valor_original=Decimal("100.00"), vencimento=date(2026, 4, 1), condicao="30")


@pytest.fixture
def repo2(repo):
    semear(repo, g.com_obrigacoes(40))
    return repo


def test_backup_e_verificavel_e_identico_ao_original(repo2, tmp_path):
    m = bk.criar_backup(repo2, tmp_path / "bk")
    info = bk.verificar_backup(m)
    assert info.digest_ledger == digest_ledger(repo2.carregar().ledger)
    assert info.revisao == repo2.carregar().revisao
    arquivos = sorted(p.name for p in (tmp_path / "bk").iterdir())
    assert set(arquivos) == {info.arquivo, info.arquivo.replace(".sqlite", ".json")}    # sem -wal/-shm/tmp


def test_backup_com_o_banco_em_uso_continua_consistente(repo2, tmp_path):
    m1 = bk.criar_backup(repo2, tmp_path / "bk")
    _obrigacao(repo2, 1)
    m2 = bk.criar_backup(repo2, tmp_path / "bk")
    assert bk.verificar_backup(m1).revisao + 1 == bk.verificar_backup(m2).revisao


def test_backup_nao_sobrescreve(repo2, tmp_path):
    bk.criar_backup(repo2, tmp_path / "bk")
    with pytest.raises(RepositorioError):
        bk.criar_backup(repo2, tmp_path / "bk")


def test_backup_adulterado_e_recusado(repo2, tmp_path):
    m = bk.criar_backup(repo2, tmp_path / "bk")
    arquivo = m.with_suffix(".sqlite")
    # 1) um byte trocado
    original = arquivo.read_bytes()
    corrompido = bytearray(original)
    corrompido[len(corrompido) // 2] ^= 0xFF
    arquivo.write_bytes(bytes(corrompido))
    with pytest.raises(bk.BackupInvalido):
        bk.verificar_backup(m)
    # 2) truncado
    arquivo.write_bytes(original[: len(original) // 2])
    with pytest.raises(bk.BackupInvalido):
        bk.verificar_backup(m)
    arquivo.write_bytes(original)
    bk.verificar_backup(m)
    # 3) manifesto alterado
    corpo = json.loads(m.read_text())
    corpo["revisao"] += 1
    m.write_text(json.dumps(corpo))
    with pytest.raises(bk.BackupInvalido):
        bk.verificar_backup(m)
    # 4) sem manifesto
    m.unlink()
    with pytest.raises(bk.BackupInvalido):
        bk.verificar_backup(m)


def test_inspecao_pega_adulteracao_que_o_sha_nao_ve(repo2, tmp_path):
    """Quem refaz o manifesto ainda cai na verificação da cadeia de auditoria e do Ledger."""
    m = bk.criar_backup(repo2, tmp_path / "bk")
    arquivo = m.with_suffix(".sqlite")
    con = sqlite3.connect(arquivo)
    con.execute("DROP TRIGGER auditoria_sem_update")
    con.execute("UPDATE auditoria SET detalhe = '{}' WHERE seq = 1")
    con.commit()
    con.close()
    with pytest.raises(bk.BackupInvalido):
        bk._inspecionar(arquivo)
    con = sqlite3.connect(arquivo)
    with pytest.raises(CadeiaInvalida):
        verificar_cadeia(con)
    con.close()


def test_restaurar_ultimo_backup_no_mesmo_lugar_sem_autorizacao(repo2, banco, tmp_path):
    m = bk.criar_backup(repo2, tmp_path / "bk")
    original = repo2.carregar()
    repo2.fechar()
    estado = bk.restaurar_backup(m, banco)                   # estado igual ao conhecido: não precisa autorizar
    assert digest_ledger(estado.ledger) == digest_ledger(original.ledger)
    assert estado.geracao == original.geracao + 1 and estado.revisao == original.revisao + 1
    with RepositorioSqlite.abrir(banco) as r:
        assert r.verificar_integridade()["integrity_check"] == ["ok"]


def test_restaurar_backup_antigo_exige_autorizacao_e_registra_o_descartado(repo2, banco, tmp_path):
    m_antigo = bk.criar_backup(repo2, tmp_path / "bk")
    antigo = repo2.carregar()
    _obrigacao(repo2, 1)
    _obrigacao(repo2, 2)
    atual = repo2.carregar()
    repo2.fechar()
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m_antigo, banco)
    with RepositorioSqlite.abrir(banco) as r:                # nada mudou
        assert r.carregar().revisao == atual.revisao
    estado = bk.restaurar_backup(m_antigo, banco, autorizado=True)
    assert digest_ledger(estado.ledger) == digest_ledger(antigo.ledger)
    anteriores = list((banco.parent / "anteriores").iterdir())
    assert anteriores, "o banco substituído deve ser preservado, nunca apagado"
    with RepositorioSqlite.abrir(banco) as r:                # a testemunha reconhece a restauração registrada
        con = r._con
        det = json.loads(con.execute("SELECT detalhe FROM auditoria WHERE tipo='restauracao'").fetchone()[0])
        assert det["descartado"]["revisao"] == atual.revisao and det["autorizado"] is True
        assert verificar_cadeia(con) >= 2
    # o banco descartado, guardado em anteriores/, continua abrindo como SQLite íntegro
    guardado = next(p for p in anteriores if p.name.endswith("v2.sqlite"))
    con = sqlite3.connect(guardado)
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()


def test_recuperacao_de_desastre_banco_perdido_com_testemunha(repo2, banco, tmp_path):
    m = bk.criar_backup(repo2, tmp_path / "bk")
    _obrigacao(repo2, 1)                                      # fato posterior ao backup
    repo2.fechar()
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)       # simula perda do banco
    with pytest.raises(bk.RestauracaoNaoAutorizada):          # a testemunha sabe que o backup é mais antigo
        bk.restaurar_backup(m, banco)
    estado = bk.restaurar_backup(m, banco, autorizado=True, aceita_historia_indeterminada=True)
    assert len(estado.ledger.obrigacoes) == 40


# ---------------------------------------------------------------- rollback e testemunha

def _copiar_banco_fechado(banco, destino):
    shutil.copyfile(banco, destino)


def test_troca_do_banco_por_copia_antiga_e_detectada(repo2, banco, tmp_path):
    repo2.fechar()
    antiga = tmp_path / "antiga.sqlite"
    _copiar_banco_fechado(banco, antiga)
    with RepositorioSqlite.abrir(banco) as r:
        _obrigacao(r, 1)
    shutil.copyfile(antiga, banco)                            # alguém devolve a cópia antiga por cima
    with pytest.raises(RollbackSuspeito):
        RepositorioSqlite.abrir(banco)


def test_LIMITE_rollback_coordenado_do_banco_e_da_testemunha_nao_e_detectado(repo2, banco, tmp_path):
    """Documenta o que o SQLite e a testemunha local NÃO garantem (ver docs/GARANTIAS.md)."""
    repo2.fechar()
    antiga = tmp_path / "antiga.sqlite"
    _copiar_banco_fechado(banco, antiga)
    shutil.copyfile(testemunha.caminho_de(banco), tmp_path / "antiga.sqlite.testemunha.json")
    with RepositorioSqlite.abrir(banco) as r:
        _obrigacao(r, 1)
    shutil.copyfile(antiga, banco)
    shutil.copyfile(tmp_path / "antiga.sqlite.testemunha.json", testemunha.caminho_de(banco))
    with RepositorioSqlite.abrir(banco) as r:                 # abre normalmente: a perda passa em silêncio
        assert len(r.carregar().ledger.obrigacoes) == 40


def test_testemunha_ausente_em_banco_com_historico_e_recusada(repo2, banco):
    repo2.fechar()
    testemunha.caminho_de(banco).unlink()
    with pytest.raises(RollbackSuspeito):
        RepositorioSqlite.abrir(banco)
    with RepositorioSqlite.abrir(banco, autorizar_testemunha_ausente=True) as r:
        assert r.carregar().revisao == 1
    with RepositorioSqlite.abrir(banco):                      # recriada
        pass


def test_testemunha_de_outra_instalacao_e_recusada(repo2, banco, tmp_path):
    repo2.fechar()
    outro = tmp_path / "outro.sqlite"
    with RepositorioSqlite.criar(outro, data_corte=g.CORTE) as o:
        semear(o, g.base())
    shutil.copyfile(testemunha.caminho_de(outro), testemunha.caminho_de(banco))
    with pytest.raises(RollbackSuspeito):
        RepositorioSqlite.abrir(banco)


def test_testemunha_corrompida_e_recusada(repo2, banco):
    repo2.fechar()
    testemunha.caminho_de(banco).write_text("{lixo")
    with pytest.raises(testemunha.TestemunhaInvalida):
        RepositorioSqlite.abrir(banco)
