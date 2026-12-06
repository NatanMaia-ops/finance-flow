"""Integração de B3.1 às leituras do repositório, em dados sintéticos."""
import json

import pytest

from casa_v2.persistencia.repositorio import (CadeiaInvalida, RepositorioError, RepositorioSqlite,
                                               _inseridos)
from tests.test_fin06a_s44c_b31 import migrada
from tests.test_fin06a_s44c_transacao import amostra


def test_v2_nativo_sem_evento_migracao_e_valido(tmp_path):
    repo = RepositorioSqlite.criar(tmp_path / "nativo.sqlite", installation_id="00000000-0000-4000-8000-000000000001")
    try:
        estado, ops = repo.carregar_com_operacoes(("registrar_entrada",))
        assert estado.revisao == 0 and ops == ()
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]
    finally:
        repo.fechar()


def test_tipo_sistema_recusado_antes_da_escrita(repo):
    estado = repo.carregar()
    with pytest.raises(RepositorioError, match="reservado ao sistema"):
        repo.executar(operation_id="00000000-0000-4000-8000-000000000099", tipo="migracao_esquema",
                      request_hash="a" * 64, transformar=lambda ledger: (ledger, {}))
    assert repo.carregar().revisao == estado.revisao


def test_replay_de_tipo_sistema_nao_devolve_resultado(repo):
    opid = "00000000-0000-4000-8000-000000000098"
    con = repo._con
    con.execute("INSERT INTO operacao_registrada(operation_id,tipo,request_hash,revisao,resultado) VALUES(?,?,?,?,?)",
                (opid, "migracao_esquema", "a" * 64, 0, "{}"))
    with pytest.raises(RepositorioError, match="replay de operacao reservada"):
        repo.executar(operation_id=opid, tipo="registrar_entrada", request_hash="a" * 64,
                      transformar=lambda ledger: (ledger, {}))
    assert con.execute("SELECT count(*) FROM operacao_registrada WHERE operation_id=?", (opid,)).fetchone()[0] == 1


def test_inseridos_aninhado_falha_fechado():
    detalhe = json.dumps({"inseridos": {"entrada": 0}})
    with pytest.raises(CadeiaInvalida, match="detalhe ilegivel"):
        _inseridos("[" * 50000 + "0" + "]" * 50000)


def test_leitura_e_integridade_nao_alteram_banco(repo):
    antes = tuple(repo._con.iterdump())
    repo.carregar_com_procedencia(("registrar_entrada",), ())
    repo.verificar_integridade()
    assert tuple(repo._con.iterdump()) == antes


def test_nativo_com_elo_migracao_sem_operacao_e_recusado(repo):
    from casa_v2.persistencia.repositorio import _acrescentar_auditoria
    con = repo._con
    inst, rev, ger, cab = con.execute("SELECT installation_id,revisao,geracao,cabeca_cadeia FROM meta").fetchone()
    nova = _acrescentar_auditoria(con, revisao=rev + 1, geracao=ger, tipo="migracao_esquema",
        operation_id="00000000-0000-4000-8000-000000000098", request_hash="a" * 64,
        detalhe='{"atualizados": {}, "inseridos": {}}', criado_em="2026-01-01", anterior=cab)
    con.execute("UPDATE meta SET revisao=?,cabeca_cadeia=?", (rev + 1, nova))
    antes = tuple(con.iterdump())
    from casa_v2.persistencia.repositorio import _verificar_migracoes_esquema
    con.execute("BEGIN")
    try:
        with pytest.raises(CadeiaInvalida, match="eventos de migracao divergem das operacoes"):
            _verificar_migracoes_esquema(con)
    finally:
        con.execute("ROLLBACK")
    with pytest.raises(CadeiaInvalida):
        repo.carregar_com_procedencia(("registrar_entrada",), ())
    with pytest.raises(CadeiaInvalida):
        repo.verificar_integridade()
    assert tuple(con.iterdump()) == antes


def test_leitura_compartilhada_invoca_b31_em_evento_migrado(migrada):
    from casa_v2.persistencia.repositorio import _verificar_migracoes_esquema
    con, _f0 = migrada
    con.execute("BEGIN")
    try:
        resultado = _verificar_migracoes_esquema(con)
        assert resultado is None
    finally:
        con.execute("ROLLBACK")


def test_leitura_compartilhada_rejeita_evento_migrado_invalido(migrada):
    from tests.test_fin06a_s44c_b31 import forjar
    from casa_v2.persistencia.repositorio import _verificar_migracoes_esquema
    con, f0 = migrada
    forjar(con, resultado="{}")
    con.execute("BEGIN")
    try:
        with pytest.raises(CadeiaInvalida):
            _verificar_migracoes_esquema(con)
    finally:
        con.execute("ROLLBACK")


def test_candidata_sintetica_em_arquivo_e_uso_posterior(migrada, tmp_path, monkeypatch):
    from datetime import date
    import sqlite3
    from casa_v2.persistencia import testemunha, verificacao_migracao
    from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
    from tests.apoio import gerador
    from tests.conftest import op, semear
    con, f0 = migrada
    arquivo = tmp_path / "candidata-sintetica.sqlite"
    destino = sqlite3.connect(arquivo)
    try:
        con.backup(destino)
    finally:
        destino.close()
    inst, ger, rev, cab = con.execute("SELECT installation_id,geracao,revisao,cabeca_cadeia FROM meta").fetchone()
    testemunha.gravar(arquivo, testemunha.Marco(inst, ger, rev, cab))
    repo = RepositorioSqlite.abrir(arquivo)
    try:
        repo.carregar_com_procedencia(("registrar_entrada",), ())
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]
        if not repo._con.execute("SELECT count(*) FROM conta").fetchone()[0]:
            semear(repo, gerador.com_obrigacoes(3))
        svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 10, 13))
        svc.registrar_entrada(operation_id=op(987), conta_id=gerador.uid("conta0"), meio_id=gerador.uid("pix"),
                               data=date(2026, 8, 1), valor_centavos=123, descricao="sintetico")
        repo.carregar_com_procedencia(("registrar_entrada",), ())
        repo._con.execute("BEGIN")
        try:
            resultado = verificacao_migracao.conferir_evento_migracao(repo._con, f0=f0)
            assert resultado.verificacoes == tuple(f"V{i}" for i in range(11))
            assert not resultado.digest_atual_verificado and not resultado.f0_conferido
        finally:
            repo._con.execute("ROLLBACK")
    finally:
        repo.fechar()


@pytest.mark.parametrize("modo", ["sem_evento", "v2_com_evento", "dois_eventos", "sem_operacao", "adulterado"])
def test_invariantes_sao_recusadas_nas_duas_leituras(migrada, modo, tmp_path):
    import sqlite3
    from tests.test_fin06a_s44c_b31 import forjar
    con, _f0 = migrada
    arquivo = tmp_path / "caso.sqlite"
    destino = sqlite3.connect(arquivo)
    con.backup(destino)
    destino.close()
    c = sqlite3.connect(arquivo, isolation_level=None)
    gatilhos = c.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name IN ('auditoria','operacao_registrada')").fetchall()
    for nome, _ in gatilhos:
        c.execute(f"DROP TRIGGER {nome}")
    try:
        if modo == "sem_evento":
            c.execute("DELETE FROM auditoria WHERE tipo='migracao_esquema'")
            c.execute("DELETE FROM operacao_registrada WHERE tipo='migracao_esquema'")
        elif modo == "sem_operacao":
            c.execute("DELETE FROM operacao_registrada WHERE tipo='migracao_esquema'")
        elif modo == "dois_eventos":
            c.execute("INSERT INTO auditoria(revisao,geracao,tipo,operation_id,request_hash,detalhe,criado_em,anterior,hash) "
                      "SELECT revisao+1,geracao,tipo,operation_id,request_hash,detalhe,criado_em,hash,? FROM auditoria WHERE tipo='migracao_esquema'", ("f" * 64,))
        elif modo == "v2_com_evento":
            c.execute("UPDATE auditoria SET detalhe=? WHERE tipo='criacao'", ('{"esquema": 2}',))
        else:
            c.execute("UPDATE operacao_registrada SET resultado='{}' WHERE tipo='migracao_esquema'")
    finally:
        for _, sql in gatilhos:
            c.execute(sql)
    repo = RepositorioSqlite(arquivo, c)
    antes = tuple(c.iterdump())
    try:
        for leitura in (lambda: repo.carregar_com_procedencia(("registrar_entrada",), ()), repo.verificar_integridade):
            with pytest.raises(CadeiaInvalida):
                leitura()
            assert tuple(c.iterdump()) == antes
    finally:
        repo.fechar()
