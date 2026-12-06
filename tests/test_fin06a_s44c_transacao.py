"""Ensaio da transação B3 exclusivamente em cópia SQLite em memória."""
import sqlite3
from pathlib import Path

import pytest

from casa_v2.persistencia import testemunha
from casa_v2.persistencia.legado_v1 import verificacao as v1
from casa_v2.persistencia.migracao_origem import copiar_backup_v1
from tests.apoio import fixtures_v1 as fx


@pytest.fixture(params=[fx.fx_vazio, fx.fx_historico], ids=["vazio", "historico"])
def amostra(tmp_path, request):
    import shutil
    banco = request.param(tmp_path / "original.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backups")
    backup = manifesto.with_name(v1.verificar_backup_v1(manifesto).manifesto.arquivo)
    origem = tmp_path / "origem.sqlite"
    shutil.copyfile(backup, origem)
    d = v1.inspecionar_v1(origem).dados
    if d.revisao:
        testemunha.gravar(origem, testemunha.Marco(d.installation_id, d.geracao, d.revisao, d.cabeca))
    pasta = tmp_path / "copia"
    pasta.mkdir()
    copia = copiar_backup_v1(origem, manifesto, pasta)
    con = sqlite3.connect(":memory:", isolation_level=None)
    arquivo = sqlite3.connect(f"{copia.caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        arquivo.backup(con)
    finally:
        arquivo.close()
    con.execute("PRAGMA foreign_keys = ON")
    arquivos = (origem, backup, manifesto, copia.caminho)
    antes = tuple(p.read_bytes() for p in arquivos)
    yield con, copia.origem, arquivos, antes
    con.close()


def test_transacao_unica_preserva_historico_e_nao_autoriza_promocao(amostra):
    import hashlib
    import json
    import re
    from casa_v2.persistencia.migracao_evento import identidade_migracao, hash_pedido_migracao
    from tests.apoio import migracao_sintetica
    con, f0, arquivos, antes = amostra
    comandos = []
    con.set_trace_callback(comandos.append)
    resultado = migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01T00:00:00+00:00",
                                                gancho=lambda fase: comandos.append("FIM_ESCRITA") if fase == "apos_commit" else None)
    con.set_trace_callback(None)
    assert resultado.estado == "confirmado_nao_promovivel" and resultado.promovivel is False
    assert resultado.b4_verificado is False
    assert con.execute("PRAGMA user_version").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 1
    assert con.execute("SELECT revisao,geracao FROM meta").fetchone() == (f0.revisao + 1, f0.geracao)
    escrita = comandos[:comandos.index("FIM_ESCRITA")]
    assert [c for c in escrita if c == "BEGIN IMMEDIATE"] == ["BEGIN IMMEDIATE"]
    controle = [c for c in escrita if re.match(r"^\s*(?:BEGIN|COMMIT|END|SAVEPOINT|RELEASE|ROLLBACK)\b", c, re.I)]
    assert controle == ["BEGIN IMMEDIATE", "COMMIT"]
    inicio = escrita.index("BEGIN IMMEDIATE")
    fim = escrita.index("COMMIT")
    def posicao(prefixo):
        return next(i for i, sql in enumerate(escrita) if sql.upper().startswith(prefixo))
    for prefixo in ("ALTER TABLE ENTRADA", "PRAGMA USER_VERSION = 2", "INSERT INTO OPERACAO_REGISTRADA",
                    "INSERT INTO AUDITORIA", "UPDATE META SET"):
        assert inicio < posicao(prefixo) < fim
    opid, rh, revisao, texto = con.execute("SELECT operation_id,request_hash,revisao,resultado FROM operacao_registrada WHERE tipo='migracao_esquema'").fetchone()
    assert opid == identidade_migracao(f0.installation_id, f0.cabeca)
    assert rh == hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
    assert revisao == f0.revisao + 1
    objeto = json.loads(texto)
    assert objeto["digest_v1"] == f0.digest_v1 and objeto["cabeca_fonte"] == f0.cabeca
    assert texto == json.dumps(objeto, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    detalhe, anterior = con.execute("SELECT detalhe,anterior FROM auditoria WHERE tipo='migracao_esquema'").fetchone()
    assert anterior == f0.cabeca
    assert json.loads(detalhe)["migracao"]["resultado_sha256"] == hashlib.sha256(texto.encode("ascii")).hexdigest()
    assert tuple(p.read_bytes() for p in arquivos) == antes


@pytest.mark.parametrize("fase", ["antes_ddl", "durante_ddl", "antes_evento", "durante_auditoria", "antes_validacao", "antes_commit"])
def test_falhas_revertem_ddl_e_evento(amostra, fase):
    from tests.apoio import migracao_sintetica
    con, f0, arquivos, antes = amostra
    def falhar(etapa):
        if etapa == fase:
            raise RuntimeError("falha sintetica")
    with pytest.raises(RuntimeError, match="falha sintetica"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01T00:00:00+00:00", gancho=falhar)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 0
    assert v1.conferir_estrutura_v1(con).valida
    assert tuple(p.read_bytes() for p in arquivos) == antes


def test_recusa_repeticao_e_f0_divergente(amostra):
    from dataclasses import replace
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    with pytest.raises(ValueError):
        migracao_sintetica.transformar(con, replace(f0, cabeca="a" * 64), relogio=lambda: "2026-01-01")
    migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    with pytest.raises(ValueError):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 1


def test_recusa_conexao_de_arquivo(tmp_path):
    from tests.apoio import migracao_sintetica
    con = sqlite3.connect(tmp_path / "sintetico.sqlite", isolation_level=None)
    try:
        with pytest.raises(ValueError, match="memoria"):
            migracao_sintetica.transformar(con, None, relogio=lambda: "2026-01-01")
    finally:
        con.close()


def test_falha_apos_commit_e_classificada_sem_nova_escrita(amostra):
    from tests.apoio import migracao_sintetica
    con, f0, arquivos, antes = amostra
    def falhar(fase):
        if fase == "apos_commit":
            raise RuntimeError("falha sintetica apos commit")
    with pytest.raises(migracao_sintetica.EstadoIncerto):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01", gancho=falhar)
    assert con.execute("PRAGMA user_version").fetchone()[0] == 2
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 1
    assert tuple(p.read_bytes() for p in arquivos) == antes


def test_assinatura_divergente_causa_rollback(amostra, monkeypatch):
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    class Divergente:
        valida = False
    monkeypatch.setattr(migracao_sintetica, "conferir_assinatura_v2", lambda con: Divergente())
    with pytest.raises(ValueError, match="estrutura V2"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 0


def test_digest_f0_divergente_recusado_antes_da_escrita(amostra):
    from dataclasses import replace
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    with pytest.raises(ValueError, match="diverge de F0"):
        migracao_sintetica.transformar(con, replace(f0, digest_v1="f" * 64), relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1


def test_recusa_banco_adicional_em_memoria(amostra):
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    con.execute("ATTACH DATABASE ':memory:' AS outro")
    with pytest.raises(ValueError, match="memoria"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1


@pytest.mark.parametrize("campo,valor", [("geracao", 99), ("digest_v1", "f" * 64),
                                         ("installation_id", "00000000-0000-4000-8000-000000000001")])
def test_r3_pedido_divergente_nao_altera_banco(amostra, campo, valor):
    from dataclasses import replace
    from casa_v2.persistencia.migracao_evento import identidade_migracao, hash_pedido_migracao
    from tests.apoio import migracao_sintetica
    con, f0, arquivos, antes = amostra
    outro = replace(f0, **{campo: valor})
    id_original = identidade_migracao(f0.installation_id, f0.cabeca)
    id_outro = identidade_migracao(outro.installation_id, outro.cabeca)
    hash_original = hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
    hash_outro = hash_pedido_migracao(outro.installation_id, outro.geracao, outro.revisao, outro.cabeca, outro.digest_v1)
    assert hash_original != hash_outro
    assert (id_original == id_outro) == (campo != "installation_id")
    antes_sql = tuple(con.iterdump())
    with pytest.raises(ValueError, match="diverge de F0"):
        migracao_sintetica.transformar(con, outro, relogio=lambda: "2026-01-01")
    assert tuple(con.iterdump()) == antes_sql
    assert tuple(p.read_bytes() for p in arquivos) == antes


def test_r3_repeticao_e_mesmo_id_com_hash_diferente_nao_criam_segundo_evento(amostra):
    from dataclasses import replace
    from casa_v2.persistencia.migracao_evento import identidade_migracao, hash_pedido_migracao
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    outro = replace(f0, digest_v1="f" * 64)
    assert identidade_migracao(f0.installation_id, f0.cabeca) == identidade_migracao(outro.installation_id, outro.cabeca)
    assert hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1) != hash_pedido_migracao(outro.installation_id, outro.geracao, outro.revisao, outro.cabeca, outro.digest_v1)
    migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    antes = tuple(con.iterdump())
    for pedido in (f0, outro):
        with pytest.raises(ValueError, match="versao inicial divergente"):
            migracao_sintetica.transformar(con, pedido, relogio=lambda: "2026-01-01")
        assert tuple(con.iterdump()) == antes
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM operacao_registrada WHERE tipo='migracao_esquema'").fetchone()[0] == 1


def test_r3_recusa_evento_de_migracao_preexistente_em_v1(amostra):
    import json
    from dataclasses import replace
    from casa_v2.persistencia.migracao_evento import identidade_migracao, hash_pedido_migracao
    from casa_v2.persistencia.repositorio import _acrescentar_auditoria
    from tests.apoio import migracao_sintetica
    con, f0, _arquivos, _antes = amostra
    op = identidade_migracao(f0.installation_id, f0.cabeca)
    rh = hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
    con.execute("BEGIN IMMEDIATE")
    con.execute("INSERT INTO operacao_registrada(operation_id,tipo,request_hash,revisao,resultado) VALUES (?,?,?,?,?)",
                (op, "migracao_esquema", rh, f0.revisao + 1, "{}"))
    cabeca = _acrescentar_auditoria(con, revisao=f0.revisao + 1, geracao=f0.geracao, tipo="migracao_esquema",
        operation_id=op, request_hash=rh, detalhe=json.dumps({"inseridos": {}, "atualizados": {}}, sort_keys=True),
        criado_em="2026-01-01", anterior=f0.cabeca)
    con.execute("UPDATE meta SET revisao=?,cabeca_cadeia=?", (f0.revisao + 1, cabeca))
    con.execute("COMMIT")
    adulterado = replace(f0, revisao=f0.revisao + 1, cabeca=cabeca)
    antes = tuple(con.iterdump())
    with pytest.raises(ValueError, match="evento de migracao preexistente"):
        migracao_sintetica.transformar(con, adulterado, relogio=lambda: "2026-01-01")
    assert tuple(con.iterdump()) == antes
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 1


@pytest.mark.parametrize("alvo", ["verificar_cadeia", "hash_de_linhas_v1"])
def test_r4_falha_de_validacao_reverte_todo_estado(amostra, monkeypatch, alvo):
    from casa_v2.persistencia.legado_v1.leitor import hash_de_linhas_v1
    from tests.apoio import migracao_sintetica
    con, f0, arquivos, antes = amostra
    historico = hash_de_linhas_v1(con)
    auditoria = con.execute("SELECT * FROM auditoria ORDER BY seq").fetchall()
    operacoes = con.execute("SELECT * FROM operacao_registrada ORDER BY seq").fetchall()
    def falhar(*args):
        raise ValueError("falha de validacao sintetica")
    def gancho(fase):
        if fase == "antes_validacao":
            monkeypatch.setattr(migracao_sintetica, alvo, falhar)
    with pytest.raises(ValueError, match="falha de validacao sintetica"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01", gancho=gancho)
    assert not con.in_transaction
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT * FROM auditoria ORDER BY seq").fetchall() == auditoria
    assert con.execute("SELECT * FROM operacao_registrada ORDER BY seq").fetchall() == operacoes
    assert hash_de_linhas_v1(con) == historico
    assert v1.conferir_estrutura_v1(con).valida
    assert tuple(p.read_bytes() for p in arquivos) == antes
