import dataclasses
import sqlite3
from pathlib import Path

import pytest

from casa_v2.dominio import domain
from casa_v2.persistencia import esquema
from casa_v2.persistencia.repositorio import EsquemaInvalido, RepositorioError, RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import semear

DOC = Path(__file__).resolve().parent.parent / "docs" / "ESQUEMA.md"


def test_colunas_do_esquema_sao_exatamente_os_campos_do_dominio():
    for t in esquema.TABELAS:
        campos = {f.name for f in dataclasses.fields(getattr(domain, t.classe))}
        assert {c.nome for c in t.colunas} == campos, t.nome
    grupos = {f.name for f in dataclasses.fields(domain.Ledger)} - {"data_corte"}
    assert {t.grupo for t in esquema.TABELAS} == grupos


def test_documentacao_do_esquema_nao_diverge_do_codigo():
    assert DOC.read_text(encoding="utf-8") == esquema.gerar_documentacao()


def test_banco_novo_tem_cabecalho_e_wal(repo, banco):
    con = sqlite3.connect(banco)
    assert con.execute("PRAGMA application_id").fetchone()[0] == esquema.APPLICATION_ID
    assert con.execute("PRAGMA user_version").fetchone()[0] == esquema.VERSAO_ESQUEMA
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    con.close()


def _sql(banco, instrucao, args=()):
    con = sqlite3.connect(banco, isolation_level=None)
    con.execute("PRAGMA foreign_keys = ON")
    try:
        con.execute(instrucao, args)
    finally:
        con.close()


CASOS = [
    ("UPDATE pagamento SET observacao = 'x' WHERE seq = 1", sqlite3.DatabaseError),               # imutável
    ("INSERT INTO fornecedor (seq,id,nome,ativo) VALUES (99,'curto','x',1)", sqlite3.IntegrityError),
    ("INSERT INTO fornecedor (seq,id,nome,ativo) VALUES (99,'%s','x',2)" % ("a" * 36), sqlite3.IntegrityError),
    ("UPDATE obrigacao SET vencimento = '13/10/2026' WHERE seq = 1", sqlite3.IntegrityError),
    ("UPDATE obrigacao SET natureza = 'outra' WHERE seq = 1", sqlite3.IntegrityError),
    ("UPDATE obrigacao SET valor_original = 0 WHERE seq = 1", sqlite3.IntegrityError),
    ("UPDATE obrigacao SET valor_original = 12.5 WHERE seq = 1", sqlite3.IntegrityError),          # REAL em STRICT
    ("DELETE FROM pagamento", sqlite3.DatabaseError),
    ("DELETE FROM auditoria", sqlite3.DatabaseError),
    ("UPDATE auditoria SET detalhe = 'x'", sqlite3.DatabaseError),
    ("DELETE FROM operacao_registrada", sqlite3.DatabaseError),
    ("DELETE FROM meta", sqlite3.DatabaseError),
]


@pytest.mark.parametrize("instrucao,erro", CASOS)
def test_banco_recusa_dado_fora_do_contrato(repo, banco, instrucao, erro):
    semear(repo, g.com_obrigacoes(3))
    with pytest.raises(erro):
        _sql(banco, instrucao)


def test_chave_estrangeira_e_verificada_no_commit(repo, banco):
    semear(repo, g.com_obrigacoes(2))
    con = sqlite3.connect(banco, isolation_level=None)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("BEGIN")
    con.execute("INSERT INTO estorno (seq,id,pagamento_id,data,valor,motivo) VALUES (1,?,?, '2026-02-01', 100, 'x')",
                (g.uid("e1"), g.uid("inexistente")))
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("COMMIT")
    con.execute("ROLLBACK")
    con.close()


def test_versao_de_esquema_desconhecida_falha_fechado(repo, banco):
    repo.fechar()
    con = sqlite3.connect(banco)
    con.execute("PRAGMA user_version = 99")
    con.commit()
    con.close()
    with pytest.raises(EsquemaInvalido):
        RepositorioSqlite.abrir(banco)


def test_arquivo_que_nao_e_da_v2_e_recusado(tmp_path):
    outro = tmp_path / "outro.sqlite"
    con = sqlite3.connect(outro)
    con.execute("CREATE TABLE x (a)")
    con.commit()
    con.close()
    with pytest.raises(EsquemaInvalido):
        RepositorioSqlite.abrir(outro)


def test_criar_nunca_sobrescreve(repo, banco):
    with pytest.raises(RepositorioError):
        RepositorioSqlite.criar(banco)
