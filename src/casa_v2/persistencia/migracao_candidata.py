"""FIN-06A, passo 1: migração do esquema 1 para o 2 sobre o ARQUIVO candidato (cópia do backup verificado).

Entra uma ``CopiaV1Parcial`` (``copiar_backup_v1``): cópia exata do backup F1, ainda no esquema 1. A migração roda numa única
transação (``BEGIN IMMEDIATE``): as instruções literais da migração 2 de ``esquema.py``, o evento ``migracao_esquema`` em
``operacao_registrada`` e o elo de auditoria. Antes do COMMIT o estado é conferido contra F0 (histórico, digest e hash por
tabela intactos, dados V2 ausentes, cadeia, assinatura V2 e verificador B3.1); depois do COMMIT é conferido de novo, em
leitura, e o arquivo é renomeado de ``candidata.sqlite.parcial`` para ``candidata.sqlite``.

O que este módulo NÃO faz: não toca na origem nem no backup, não obtém as travas B4, não grava testemunha, não troca nenhum
banco e não autoriza promoção (``promovivel`` é sempre falso). A promoção é o passo 2 e revalida F0 sob L1 e L2.

Falha antes do COMMIT: ROLLBACK e o arquivo parcial permanece (nada é apagado). Falha depois do COMMIT: ``EstadoIncerto``;
como a candidata é uma cópia descartável, o caminho seguro é refazer a partir de uma cópia nova, nunca reexecutar sobre ela.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..dominio import domain
from . import esquema, testemunha, verificacao_migracao
from .assinatura_v2 import SHA_ASSINATURA_V2, conferir_assinatura_v2
from .digest_versionado import digest_por_versao
from .identificacao import auxiliares_presentes
from .legado_v1 import verificacao as v1
from .legado_v1.contrato import TABELAS_V1
from .legado_v1.leitor import hash_de_linhas_v1, ler_v1
from .mapeamento import carregar_ledger
from .migracao_evento import hash_pedido_migracao, identidade_migracao
from .migracao_origem import CopiaV1Parcial, OrigemVerificada, _sha256
from .migracao_projecao import projetar_para_v1
from .repositorio import _acrescentar_auditoria, agora_utc, verificar_cadeia

NOME_PARCIAL = "candidata.sqlite.parcial"
NOME_CANDIDATA = "candidata.sqlite"


class MigracaoRecusada(ValueError):
    """Pré-condição ou conferência falhou antes do COMMIT: nada foi confirmado na candidata."""


class EstadoIncerto(RuntimeError):
    """COMMIT tentado ou concluído sem a confirmação completa: descartar a candidata e refazer de uma cópia nova."""


@dataclass(frozen=True)
class CandidataV2:
    """Candidata V2 conferida, NÃO promovida. ``marco`` é o que a testemunha deverá registrar se o passo 2 a promover."""
    caminho: Path
    origem: OrigemVerificada
    marco: testemunha.Marco
    sha256: str
    estado: str = "candidata_v2_verificada_nao_promovida"

    @property
    def promovivel(self) -> bool:
        return False


def _canonico(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _sql_ok(con) -> None:
    if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise MigracaoRecusada("integridade sqlite divergente")
    if con.execute("PRAGMA foreign_key_check").fetchall():
        raise MigracaoRecusada("foreign keys divergentes")


def _verificar_conexao(con, caminho: Path) -> None:
    if not isinstance(con, sqlite3.Connection) or con.in_transaction:
        raise MigracaoRecusada("conexao sem transacao obrigatoria")
    bancos = con.execute("PRAGMA database_list").fetchall()
    if len(bancos) != 1 or bancos[0][1] != "main" or Path(bancos[0][2]).resolve() != caminho.resolve():
        raise MigracaoRecusada("a conexao deve ser somente da candidata")
    if con.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise MigracaoRecusada("foreign keys devem estar ativas")
    if con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "delete":
        raise MigracaoRecusada("a candidata deve estar em journal_mode delete")


def _estado_v1(con, f0: OrigemVerificada):
    if con.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise MigracaoRecusada("versao inicial divergente")
    v1.conferir_estrutura_v1(con)
    _sql_ok(con)
    dados = ler_v1(con)
    elos = v1._cadeia(con, dados)
    ops = con.execute("SELECT operation_id,tipo,request_hash,revisao,resultado FROM operacao_registrada ORDER BY seq").fetchall()
    v1._conferir_operacoes(elos, ops, dados)
    domain.validate_ledger(v1.ledger_do_dominio(dados))
    if any(tipo == "migracao_esquema" for _, tipo, *_ in elos) or any(op[1] == "migracao_esquema" for op in ops):
        raise MigracaoRecusada("evento de migracao preexistente")
    esperado = (f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1, dict(f0.hash_por_tabela), f0.data_corte)
    atual = (dados.installation_id, dados.geracao, dados.revisao, dados.cabeca,
             digest_por_versao(dados, 1), hash_de_linhas_v1(con), dados.data_corte)
    if f0.versao != 1 or f0.assinatura_v1 != v1.SHA_ASSINATURA_V1 or atual != esperado:
        raise MigracaoRecusada("estado V1 diverge de F0")


def _resultado_e_ledger(con, f0: OrigemVerificada) -> dict:
    ledger = carregar_ledger(con, f0.data_corte.isoformat() if f0.data_corte else None)
    domain.validate_ledger(ledger)
    projetado = projetar_para_v1(ledger, installation_id=f0.installation_id, revisao=f0.revisao,
                                  geracao=f0.geracao, cabeca=f0.cabeca)
    if digest_por_versao(projetado, 1) != f0.digest_v1 or hash_de_linhas_v1(con) != dict(f0.hash_por_tabela):
        raise MigracaoRecusada("historico alterado")
    if (con.execute("SELECT count(*) FROM estorno_entrada").fetchone()[0]
            or con.execute("SELECT count(*) FROM remocao_cadastral").fetchone()[0]
            or con.execute("SELECT count(*) FROM entrada WHERE corrige_id IS NOT NULL").fetchone()[0]):
        raise MigracaoRecusada("dados V2 inesperados")
    contagens = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t, *_ in TABELAS_V1}
    return {"formato": 1, "de": 1, "para": 2, "revisao_fonte": f0.revisao, "cabeca_fonte": f0.cabeca,
            "digest_v1": f0.digest_v1, "digest_v2": digest_por_versao(ledger, 2),
            "assinatura_v2": SHA_ASSINATURA_V2, "tabelas_criadas": ["estorno_entrada", "remocao_cadastral"],
            "colunas_acrescentadas": ["entrada.corrige_id"], "linhas_por_tabela": contagens}


def _conferir(con, f0: OrigemVerificada, auditoria_anterior, operacoes_anteriores) -> None:
    """Autoconferência do estado migrado, com F0 disponível: antes e depois do COMMIT."""
    if con.execute("PRAGMA user_version").fetchone()[0] != 2 or not conferir_assinatura_v2(con).valida:
        raise MigracaoRecusada("estrutura V2 divergente")
    _sql_ok(con)
    verificar_cadeia(con)
    elos = con.execute("SELECT * FROM auditoria ORDER BY seq").fetchall()
    ops = con.execute("SELECT * FROM operacao_registrada ORDER BY seq").fetchall()
    if elos[:-1] != auditoria_anterior or ops[:-1] != operacoes_anteriores:
        raise MigracaoRecusada("historico de auditoria ou operacoes alterado")
    if len(elos) != len(auditoria_anterior) + 1 or len(ops) != len(operacoes_anteriores) + 1:
        raise MigracaoRecusada("evento duplicado ou ausente")
    resultado = _resultado_e_ledger(con, f0)
    texto = _canonico(resultado)
    opid = identidade_migracao(f0.installation_id, f0.cabeca)
    rh = hash_pedido_migracao(f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1)
    if con.execute("SELECT tipo,request_hash,revisao,resultado FROM operacao_registrada WHERE operation_id=?",
                   (opid,)).fetchall() != [("migracao_esquema", rh, f0.revisao + 1, texto)]:
        raise MigracaoRecusada("operacao de migracao invalida")
    detalhe = {"atualizados": {}, "inseridos": {}, "migracao": {
        "de": 1, "para": 2, "digest_v1": f0.digest_v1, "digest_v2": resultado["digest_v2"],
        "assinatura_v2": SHA_ASSINATURA_V2, "resultado_sha256": hashlib.sha256(texto.encode("ascii")).hexdigest()}}
    linha = con.execute("SELECT revisao,geracao,tipo,operation_id,request_hash,detalhe,anterior,hash FROM auditoria "
                        "ORDER BY seq DESC LIMIT 1").fetchone()
    meta = con.execute("SELECT installation_id,revisao,geracao,cabeca_cadeia FROM meta WHERE id=1").fetchone()
    if linha[:7] != (f0.revisao + 1, f0.geracao, "migracao_esquema", opid, rh, json.dumps(detalhe, sort_keys=True),
                     f0.cabeca) or meta != (f0.installation_id, f0.revisao + 1, f0.geracao, linha[7]):
        raise MigracaoRecusada("elo de migracao invalido")
    contagens = dict.fromkeys((t for t, *_ in TABELAS_V1), 0)
    for op, _tipo, _rh, _revisao, det in v1._cadeia(con, ler_v1(con))[:-1]:
        if op is not None:
            for tabela, n in v1._inseridos(det).items():
                contagens[tabela] += n
    if contagens != resultado["linhas_por_tabela"]:
        raise MigracaoRecusada("procedencia divergente")


def _transformar(con, f0: OrigemVerificada, relogio, gancho) -> None:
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
        detalhe = json.dumps({"atualizados": {}, "inseridos": {}, "migracao": {
            "de": 1, "para": 2, "digest_v1": f0.digest_v1, "digest_v2": resultado["digest_v2"],
            "assinatura_v2": SHA_ASSINATURA_V2, "resultado_sha256": hashlib.sha256(texto.encode("ascii")).hexdigest()}},
            sort_keys=True)
        nova_cabeca = _acrescentar_auditoria(con, revisao=f0.revisao + 1, geracao=f0.geracao, tipo="migracao_esquema",
                                             operation_id=opid, request_hash=rh, detalhe=detalhe, criado_em=relogio(),
                                             anterior=f0.cabeca)
        if con.execute("UPDATE meta SET revisao=?,cabeca_cadeia=? WHERE id=1 AND revisao=? AND geracao=? AND cabeca_cadeia=?",
                       (f0.revisao + 1, nova_cabeca, f0.revisao, f0.geracao, f0.cabeca)).rowcount != 1:
            raise MigracaoRecusada("meta alterada")
        gancho("antes_validacao")
        _conferir(con, f0, auditoria_anterior, operacoes_anteriores)
        verificacao_migracao.conferir_evento_migracao(con, f0=f0)       # B3.1 dentro da transação de escrita
        gancho("antes_commit")
        commit_tentado = True
        con.execute("COMMIT")
        gancho("apos_commit")
        _conferir(con, f0, auditoria_anterior, operacoes_anteriores)
    except BaseException as exc:
        if con.in_transaction:
            con.execute("ROLLBACK")
        if commit_tentado:
            raise EstadoIncerto("commit tentado: descartar a candidata e refazer de uma copia nova") from exc
        raise


def _verificar_leitura(caminho: Path, f0: OrigemVerificada) -> testemunha.Marco:
    """Verificação independente do arquivo final, em conexão própria somente leitura."""
    con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        con.execute("BEGIN")
        try:
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
            if con.execute("PRAGMA user_version").fetchone()[0] != 2 or not conferir_assinatura_v2(con).valida:
                raise MigracaoRecusada("estrutura V2 divergente")
            _sql_ok(con)
            verificar_cadeia(con)
            inst, rev, ger, cab = con.execute(
                "SELECT installation_id,revisao,geracao,cabeca_cadeia FROM meta WHERE id=1").fetchone()
        finally:
            con.execute("ROLLBACK")
    finally:
        con.close()
    if (inst, ger, rev) != (f0.installation_id, f0.geracao, f0.revisao + 1):
        raise MigracaoRecusada("identidade da candidata diverge de F0")
    return testemunha.Marco(inst, ger, rev, cab)


def migrar_candidata(copia: CopiaV1Parcial, *, relogio=agora_utc, gancho=lambda _fase: None) -> CandidataV2:
    """Migra a cópia parcial do backup V1 para o esquema 2 e devolve a candidata conferida, não promovida."""
    if not isinstance(copia, CopiaV1Parcial) or not isinstance(copia.origem, OrigemVerificada):
        raise MigracaoRecusada("copia parcial verificada obrigatoria")
    parcial = Path(copia.caminho)
    if parcial.name != NOME_PARCIAL or not parcial.is_file() or parcial.is_symlink():
        raise MigracaoRecusada("arquivo parcial invalido")
    destino = parcial.with_name(NOME_CANDIDATA)
    if destino.exists() or auxiliares_presentes(parcial):
        raise MigracaoRecusada("candidata ja existe ou ha arquivos auxiliares")
    f0 = copia.origem
    if _sha256(parcial) != f0.sha256_backup:
        raise MigracaoRecusada("a copia nao e mais igual ao backup verificado")
    con = sqlite3.connect(parcial, isolation_level=None, timeout=0)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        _verificar_conexao(con, parcial)
        _transformar(con, f0, relogio, gancho)
    finally:
        con.close()
    try:
        if auxiliares_presentes(parcial):
            raise MigracaoRecusada("a candidata deixou arquivos auxiliares")
        with parcial.open("r+b") as arq:
            os.fsync(arq.fileno())
        # Tudo é conferido ANTES do rename: o nome definitivo só existe para uma candidata já verificada. O que sobra depois
        # do rename é o próprio rename (no Windows ele recusa destino existente), e nada que possa falhar.
        marco = _verificar_leitura(parcial, f0)
        sha = _sha256(parcial)
        gancho("apos_verificacao")
        os.rename(parcial, destino)
        return CandidataV2(destino, f0, marco, sha)
    except BaseException as exc:
        raise EstadoIncerto("candidata confirmada mas nao conferida: refazer de uma copia nova") from exc
