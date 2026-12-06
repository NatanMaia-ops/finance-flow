"""Protótipo de B3 exclusivamente em SQLite em memória; não integra o aplicativo.

Não autentica a cópia, não obtém travas B4 e não autoriza uso ou promoção.
O chamador do teste carrega a cópia verificada em memória antes de chamar.
"""
from dataclasses import dataclass
import hashlib
import json
import sqlite3

from casa_v2.dominio import domain
from casa_v2.persistencia import esquema, verificacao_migracao
from casa_v2.persistencia.assinatura_v2 import SHA_ASSINATURA_V2, conferir_assinatura_v2
from casa_v2.persistencia.digest_versionado import digest_por_versao
from casa_v2.persistencia.legado_v1 import verificacao as v1
from casa_v2.persistencia.legado_v1.contrato import TABELAS_V1
from casa_v2.persistencia.legado_v1.leitor import ler_v1, hash_de_linhas_v1
from casa_v2.persistencia.mapeamento import carregar_ledger
from casa_v2.persistencia.migracao_evento import identidade_migracao, hash_pedido_migracao
from casa_v2.persistencia.migracao_projecao import projetar_para_v1
from casa_v2.persistencia.repositorio import _acrescentar_auditoria, verificar_cadeia


@dataclass(frozen=True)
class ResultadoSintetico:
    estado: str = "confirmado_nao_promovivel"
    promovivel: bool = False
    b4_verificado: bool = False


class EstadoIncerto(RuntimeError):
    """COMMIT tentado ou concluído, sem confirmação completa; não reexecutar por suposição."""


def _verificar_memoria(con):
    if not isinstance(con, sqlite3.Connection) or con.in_transaction:
        raise ValueError("conexao em memoria sem transacao obrigatoria")
    bancos = con.execute("PRAGMA database_list").fetchall()
    if any(nome not in ("main", "temp") or caminho for _, nome, caminho in bancos):
        raise ValueError("somente conexao em memoria isolada")
    if con.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise ValueError("foreign keys devem estar ativas")


def _sql_ok(con):
    if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("integridade sqlite divergente")
    if con.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("foreign keys divergentes")


def _estado_v1(con, f0):
    if con.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise ValueError("versao inicial divergente")
    v1.conferir_estrutura_v1(con)
    _sql_ok(con)
    dados = ler_v1(con)
    elos = v1._cadeia(con, dados)
    ops = con.execute("SELECT operation_id,tipo,request_hash,revisao,resultado FROM operacao_registrada ORDER BY seq").fetchall()
    v1._conferir_operacoes(elos, ops, dados)
    domain.validate_ledger(v1.ledger_do_dominio(dados))
    if any(tipo == "migracao_esquema" for _, tipo, *_ in elos) or any(op[1] == "migracao_esquema" for op in ops):
        raise ValueError("evento de migracao preexistente")
    esperado = (f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1, dict(f0.hash_por_tabela), f0.data_corte)
    atual = (dados.installation_id, dados.geracao, dados.revisao, dados.cabeca,
             digest_por_versao(dados, 1), hash_de_linhas_v1(con), dados.data_corte)
    if f0.versao != 1 or f0.assinatura_v1 != v1.SHA_ASSINATURA_V1 or atual != esperado:
        raise ValueError("estado V1 diverge de F0")
    return dados


def _resultado_e_ledger(con, f0):
    ledger = carregar_ledger(con, f0.data_corte.isoformat() if f0.data_corte else None)
    domain.validate_ledger(ledger)
    projetado = projetar_para_v1(ledger, installation_id=f0.installation_id, revisao=f0.revisao,
                                  geracao=f0.geracao, cabeca=f0.cabeca)
    if digest_por_versao(projetado, 1) != f0.digest_v1 or hash_de_linhas_v1(con) != dict(f0.hash_por_tabela):
        raise ValueError("historico alterado")
    if con.execute("SELECT count(*) FROM estorno_entrada").fetchone()[0] or con.execute(
            "SELECT count(*) FROM remocao_cadastral").fetchone()[0] or con.execute(
            "SELECT count(*) FROM entrada WHERE corrige_id IS NOT NULL").fetchone()[0]:
        raise ValueError("dados V2 inesperados")
    contagens = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t, *_ in TABELAS_V1}
    return {"formato": 1, "de": 1, "para": 2, "revisao_fonte": f0.revisao, "cabeca_fonte": f0.cabeca,
            "digest_v1": f0.digest_v1, "digest_v2": digest_por_versao(ledger, 2),
            "assinatura_v2": SHA_ASSINATURA_V2, "tabelas_criadas": ["estorno_entrada", "remocao_cadastral"],
            "colunas_acrescentadas": ["entrada.corrige_id"], "linhas_por_tabela": contagens}


def _canonico(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _conferir(con, f0, auditoria_anterior, operacoes_anteriores):
    """Autoconferência do estado imediatamente após a migração, com F0 disponível."""
    if con.execute("PRAGMA user_version").fetchone()[0] != 2 or not conferir_assinatura_v2(con).valida:
        raise ValueError("estrutura V2 divergente")
    _sql_ok(con)
    verificar_cadeia(con)
    elos = con.execute("SELECT * FROM auditoria ORDER BY seq").fetchall()
    ops = con.execute("SELECT * FROM operacao_registrada ORDER BY seq").fetchall()
    if elos[:-1] != auditoria_anterior or ops[:-1] != operacoes_anteriores:
        raise ValueError("historico de auditoria ou operacoes alterado")
    if len(elos) != len(auditoria_anterior) + 1 or len(ops) != len(operacoes_anteriores) + 1:
        raise ValueError("evento duplicado ou ausente")
    resultado = _resultado_e_ledger(con, f0)
    texto = _canonico(resultado)
    opid = identidade_migracao(f0.installation_id, f0.cabeca)
    rh = hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
    if con.execute("SELECT tipo,request_hash,revisao,resultado FROM operacao_registrada WHERE operation_id=?", (opid,)).fetchall() != [
        ("migracao_esquema", rh, f0.revisao + 1, texto)]:
        raise ValueError("operacao de migracao invalida")
    detalhe = {"atualizados": {}, "inseridos": {}, "migracao": {"de": 1, "para": 2, "digest_v1": f0.digest_v1,
               "digest_v2": resultado["digest_v2"], "assinatura_v2": SHA_ASSINATURA_V2,
               "resultado_sha256": hashlib.sha256(texto.encode("ascii")).hexdigest()}}
    linha = con.execute("SELECT revisao,geracao,tipo,operation_id,request_hash,detalhe,anterior,hash FROM auditoria ORDER BY seq DESC LIMIT 1").fetchone()
    meta = con.execute("SELECT installation_id,revisao,geracao,cabeca_cadeia FROM meta WHERE id=1").fetchone()
    if linha[:7] != (f0.revisao + 1, f0.geracao, "migracao_esquema", opid, rh,
                      json.dumps(detalhe, sort_keys=True), f0.cabeca) or meta != (
                          f0.installation_id, f0.revisao + 1, f0.geracao, linha[7]):
        raise ValueError("elo de migracao invalido")
    contagens = dict.fromkeys((t for t, *_ in TABELAS_V1), 0)
    for op, tipo, rh0, revisao, det in v1._cadeia(con, ler_v1(con))[:-1]:
        if op is not None:
            for tabela, n in v1._inseridos(det).items():
                contagens[tabela] += n
    if contagens != resultado["linhas_por_tabela"]:
        raise ValueError("procedencia divergente")


def transformar(con, f0, *, relogio, gancho=lambda _fase: None):
    """Ensaia B3 numa conexão em memória; nunca produz artefato promovível."""
    _verificar_memoria(con)
    con.execute("BEGIN IMMEDIATE")
    commit_tentado = False
    try:
        _estado_v1(con, f0)
        auditoria_anterior = con.execute("SELECT * FROM auditoria ORDER BY seq").fetchall()
        operacoes_anteriores = con.execute("SELECT * FROM operacao_registrada ORDER BY seq").fetchall()
        gancho("antes_ddl")
        for sql in esquema.MIGRACOES[2]:
            con.execute(sql)
            gancho("durante_ddl")
        con.execute("PRAGMA user_version = 2")
        resultado = _resultado_e_ledger(con, f0)
        texto = _canonico(resultado)
        opid = identidade_migracao(f0.installation_id, f0.cabeca)
        rh = hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
        gancho("antes_evento")
        con.execute("INSERT INTO operacao_registrada (operation_id,tipo,request_hash,revisao,resultado) VALUES (?,?,?,?,?)",
                    (opid, "migracao_esquema", rh, f0.revisao + 1, texto))
        gancho("durante_auditoria")
        detalhe = json.dumps({"atualizados": {}, "inseridos": {}, "migracao": {"de": 1, "para": 2,
            "digest_v1": f0.digest_v1, "digest_v2": resultado["digest_v2"], "assinatura_v2": SHA_ASSINATURA_V2,
            "resultado_sha256": hashlib.sha256(texto.encode("ascii")).hexdigest()}}, sort_keys=True)
        nova_cabeca = _acrescentar_auditoria(con, revisao=f0.revisao + 1, geracao=f0.geracao,
            tipo="migracao_esquema", operation_id=opid, request_hash=rh, detalhe=detalhe,
            criado_em=relogio(), anterior=f0.cabeca)
        if con.execute("UPDATE meta SET revisao=?,cabeca_cadeia=? WHERE id=1 AND revisao=? AND geracao=? AND cabeca_cadeia=?",
                       (f0.revisao + 1, nova_cabeca, f0.revisao, f0.geracao, f0.cabeca)).rowcount != 1:
            raise ValueError("meta alterada")
        gancho("antes_validacao")
        _conferir(con, f0, auditoria_anterior, operacoes_anteriores)
        # B3.1 V0-V11 independente do escritor, dentro da transação de escrita (contrato doc 05, 2A.4).
        verificacao_migracao.conferir_evento_migracao(con, f0=f0)
        gancho("antes_commit")
        commit_tentado = True
        con.execute("COMMIT")
        gancho("apos_commit")
        _conferir(con, f0, auditoria_anterior, operacoes_anteriores)
        # Depois do COMMIT: leitura própria do estado confirmado, em transação de leitura descartada.
        con.execute("BEGIN")
        try:
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
        finally:
            con.execute("ROLLBACK")
    except BaseException as exc:
        if con.in_transaction:
            con.execute("ROLLBACK")
        if commit_tentado:
            raise EstadoIncerto("commit tentado: nao ha diario para classificacao persistente") from exc
        raise
    return ResultadoSintetico()
