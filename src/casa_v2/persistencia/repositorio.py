"""Repositório SQLite do Ledger: transação única por operação, idempotência por operation_id, auditoria encadeada.

Regras de dinheiro ficam no domínio (``validate_ledger``); o banco acrescenta restrições como defesa em profundidade.
Nada aqui conhece Excel, interface ou rede.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..dominio import domain
from . import testemunha
from .esquema import APPLICATION_ID, MIGRACOES, TABELAS, VERSAO_ESQUEMA
from .mapeamento import carregar_ledger, diferencas, linha_de, nomes_colunas

ZERO = "0" * 64
_CABECA = re.compile(r"[0-9a-f]{64}", re.ASCII)


class RepositorioError(Exception):
    pass


class EsquemaInvalido(RepositorioError):
    pass


class IdempotenciaConflito(RepositorioError):
    """Mesmo operation_id com pedido diferente."""


class RevisaoDesatualizada(RepositorioError):
    pass


class RollbackSuspeito(RepositorioError):
    pass


class CadeiaInvalida(RepositorioError):
    pass


@dataclass(frozen=True)
class Estado:
    ledger: domain.Ledger
    revisao: int
    geracao: int
    cabeca: str
    installation_id: str


@dataclass(frozen=True)
class Resultado:
    operation_id: str
    replay: bool
    revisao: int
    dados: dict


def agora_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def selo_auditoria(anterior, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em) -> str:
    texto = "|".join([anterior, str(revisao), str(geracao), tipo, operation_id or "", request_hash or "",
                      detalhe, criado_em])
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _conectar(caminho: Path, *, somente_leitura=False) -> sqlite3.Connection:
    if somente_leitura:
        con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=5.0)
    else:
        con = sqlite3.connect(str(caminho), isolation_level=None, timeout=5.0)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA trusted_schema = OFF")
    return con


def _conferir_cabecalho(con: sqlite3.Connection) -> None:
    app = con.execute("PRAGMA application_id").fetchone()[0]
    ver = con.execute("PRAGMA user_version").fetchone()[0]
    if app != APPLICATION_ID:
        raise EsquemaInvalido("application_id inesperado: nao e um banco da V2")
    if ver != VERSAO_ESQUEMA:
        raise EsquemaInvalido(f"versao de esquema {ver} nao suportada (esperada {VERSAO_ESQUEMA}): migracao explicita")


def ler_estado(con: sqlite3.Connection) -> Estado:
    con.execute("BEGIN")
    try:
        inst, corte, rev, ger, cab = con.execute(
            "SELECT installation_id, data_corte, revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
        ledger = carregar_ledger(con, corte)
    finally:
        con.execute("COMMIT")
    return Estado(ledger, rev, ger, cab, inst)


def verificar_cadeia(con: sqlite3.Connection) -> int:
    """Recalcula a cadeia de auditoria inteira. Devolve o número de elos; levanta CadeiaInvalida se algo não fecha."""
    anterior, n, rev_ant = ZERO, 0, -1
    for seq, rev, ger, tipo, op, rh, det, cri, ant, h in con.execute(
            "SELECT seq, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, hash "
            "FROM auditoria ORDER BY seq"):
        if ant != anterior or rev != rev_ant + 1:
            raise CadeiaInvalida(f"elo {seq}: encadeamento quebrado")
        if selo_auditoria(ant, rev, ger, tipo, op, rh, det, cri) != h:
            raise CadeiaInvalida(f"elo {seq}: hash nao confere")
        anterior, n, rev_ant = h, n + 1, rev
    cabeca = con.execute("SELECT cabeca_cadeia FROM meta WHERE id = 1").fetchone()[0]
    if cabeca != anterior:
        raise CadeiaInvalida("cabeca da cadeia diverge da meta")
    return n


def _acrescentar_auditoria(con, *, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior):
    h = selo_auditoria(anterior, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em)
    con.execute(
        "INSERT INTO auditoria (revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, hash)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, h))
    return h


def verificar_testemunha(con: sqlite3.Connection, banco: Path, estado: Estado) -> testemunha.Marco | None:
    """Compara o banco com a testemunha. Levanta RollbackSuspeito se não houver explicação verificável."""
    marco = testemunha.ler(banco)
    atual = testemunha.Marco(estado.installation_id, estado.geracao, estado.revisao, estado.cabeca)
    if marco is None:
        if estado.revisao == 0 and estado.geracao == 1:
            return None
        raise RollbackSuspeito("testemunha ausente num banco com historico")
    if marco.installation_id != estado.installation_id:
        raise RollbackSuspeito("testemunha pertence a outra instalacao")
    if marco.triplo == atual.triplo:
        return None
    if marco.geracao == estado.geracao and marco.revisao < estado.revisao:
        linha = con.execute("SELECT hash FROM auditoria WHERE revisao = ?", (marco.revisao,)).fetchone()
        if linha is not None and linha[0] == marco.cabeca:
            return atual                                   # banco à frente da testemunha: commit sem marco; ok
    if estado.geracao > marco.geracao:
        for (det,) in con.execute("SELECT detalhe FROM auditoria WHERE tipo = 'restauracao' AND geracao > ?",
                                  (marco.geracao,)):
            d = json.loads(det).get("descartado")
            if d and (d.get("geracao"), d.get("revisao"), d.get("cabeca")) == marco.triplo:
                return atual                               # restauração autorizada que registrou o que descartou
    raise RollbackSuspeito("banco mais antigo ou ramificado em relacao a testemunha")


class RepositorioSqlite:
    def __init__(self, caminho: Path, con: sqlite3.Connection, *, relogio: Callable[[], str] = agora_utc,
                 ganchos: Callable[[str], None] | None = None):
        self.caminho = Path(caminho)
        self._con = con
        self._relogio = relogio
        self._gancho = ganchos or (lambda nome: None)

    # ------------------------------------------------------------------ ciclo de vida
    @classmethod
    def criar(cls, caminho, *, data_corte=None, installation_id=None, relogio=agora_utc, ganchos=None):
        caminho = Path(caminho)
        if caminho.exists() or testemunha.caminho_de(caminho).exists():
            raise RepositorioError("destino ja existe: nunca sobrescrever")
        if data_corte is not None and data_corte.day != 1:
            raise RepositorioError("data_corte deve ser dia 1")
        con = _conectar(caminho)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = FULL")
        inst = installation_id or str(uuid.uuid4())
        agora = relogio()
        con.execute("BEGIN IMMEDIATE")
        try:
            for instrucao in MIGRACOES[1]:
                con.execute(instrucao)
            con.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            con.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")
            detalhe = json.dumps({"esquema": VERSAO_ESQUEMA}, sort_keys=True)
            h = _acrescentar_auditoria(con, revisao=0, geracao=1, tipo="criacao", operation_id=None,
                                       request_hash=None, detalhe=detalhe, criado_em=agora, anterior=ZERO)
            con.execute("INSERT INTO meta (id, installation_id, data_corte, revisao, geracao, cabeca_cadeia) "
                        "VALUES (1,?,?,0,1,?)", (inst, data_corte.isoformat() if data_corte else None, h))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            con.close()
            raise
        repo = cls(caminho, con, relogio=relogio, ganchos=ganchos)
        testemunha.gravar(caminho, testemunha.Marco(inst, 1, 0, h))
        return repo

    @classmethod
    def abrir(cls, caminho, *, relogio=agora_utc, ganchos=None, autorizar_testemunha_ausente=False):
        caminho = Path(caminho)
        if not caminho.is_file():
            raise RepositorioError("banco inexistente")
        con = _conectar(caminho)
        try:
            _conferir_cabecalho(con)
            con.execute("PRAGMA journal_mode = WAL")
            con.execute("PRAGMA synchronous = FULL")
            estado = ler_estado(con)
            try:
                novo_marco = verificar_testemunha(con, caminho, estado)
            except RollbackSuspeito:
                if not (autorizar_testemunha_ausente and testemunha.ler(caminho) is None):
                    raise
                novo_marco = testemunha.Marco(estado.installation_id, estado.geracao, estado.revisao, estado.cabeca)
            if novo_marco is not None:
                testemunha.gravar(caminho, novo_marco)
        except BaseException:
            con.close()
            raise
        return cls(caminho, con, relogio=relogio, ganchos=ganchos)

    def fechar(self) -> None:
        if self._con is not None:
            try:
                self._con.close()
            finally:
                self._con = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.fechar()

    # ------------------------------------------------------------------ leitura
    def carregar(self) -> Estado:
        return ler_estado(self._con)

    def verificar_integridade(self) -> dict:
        con = self._con
        integ = [r[0] for r in con.execute("PRAGMA integrity_check")]
        fk = con.execute("PRAGMA foreign_key_check").fetchall()
        elos = verificar_cadeia(con)
        est = self.carregar()
        domain.validate_ledger(est.ledger)
        return {"integrity_check": integ, "foreign_key_violacoes": len(fk), "elos": elos, "revisao": est.revisao}

    # ------------------------------------------------------------------ escrita
    def executar(self, *, operation_id: str, tipo: str, request_hash: str,
                 transformar: Callable[[domain.Ledger], tuple[domain.Ledger, dict]],
                 esperado_revisao: int | None = None, esperado_cabeca: str | None = None) -> Resultado:
        """Aplica ``transformar`` numa única transação. Repetir o mesmo operation_id devolve o resultado guardado.

        Precondição opcional: ``esperado_revisao`` e ``esperado_cabeca`` (cabeça da cadeia de auditoria) vêm sempre
        juntos e são conferidos dentro da transação. A revisão sozinha não identifica um estado: depois de uma
        restauração o mesmo número volta com outro conteúdo; a cabeça (hash do histórico inteiro) identifica.
        """
        domain.validate_id(operation_id)
        if len(request_hash) != 64:
            raise RepositorioError("request_hash invalido")
        if (esperado_revisao is None) != (esperado_cabeca is None):
            raise RepositorioError("esperado_revisao e esperado_cabeca devem vir juntos")
        if esperado_revisao is not None and (type(esperado_revisao) is not int or esperado_revisao < 0
                                             or not isinstance(esperado_cabeca, str)
                                             or not _CABECA.fullmatch(esperado_cabeca)):
            raise RepositorioError("precondicao invalida: revisao inteira nao negativa e cabeca de 64 hex minusculos")
        con = self._con
        con.execute("BEGIN IMMEDIATE")
        try:
            self._gancho("apos_begin")
            ja = con.execute("SELECT request_hash, revisao, resultado FROM operacao_registrada WHERE operation_id = ?",
                             (operation_id,)).fetchone()
            if ja is not None:
                if ja[0] != request_hash:
                    raise IdempotenciaConflito("operation_id ja usado com outro pedido")
                con.execute("ROLLBACK")
                return Resultado(operation_id, True, ja[1], json.loads(ja[2]))
            inst, corte, rev, ger, cab = con.execute(
                "SELECT installation_id, data_corte, revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
            if esperado_revisao is not None and (esperado_revisao != rev or esperado_cabeca != cab):
                raise RevisaoDesatualizada("revisao ou cabeca mudou desde a leitura")
            antigo = carregar_ledger(con, corte)
            novo, dados = transformar(antigo)
            domain.validate_ledger(novo)
            inserir, atualizar = diferencas(antigo, novo)
            self._gancho("antes_gravar")
            for t in TABELAS:
                cols = nomes_colunas(t)
                marcas = ",".join("?" * (len(t.colunas) + 1))
                for seq, reg in inserir.get(t.nome, ()):
                    con.execute(f"INSERT INTO {t.nome} (seq, {cols}) VALUES ({marcas})", (seq, *linha_de(t, reg)))
                self._gancho(f"apos_inserir_{t.nome}")
                for seq, reg in atualizar.get(t.nome, ()):
                    sets = ", ".join(f"{c.nome} = ?" for c in t.colunas if c.nome != "id")
                    valores = [v for c, v in zip(t.colunas, linha_de(t, reg)) if c.nome != "id"]
                    cur = con.execute(f"UPDATE {t.nome} SET {sets} WHERE seq = ? AND id = ?", (*valores, seq, reg.id))
                    if cur.rowcount != 1:
                        raise RepositorioError("atualizacao nao encontrou o registro")
            nova = rev + 1
            texto = json.dumps(dados, sort_keys=True, ensure_ascii=True)
            con.execute("INSERT INTO operacao_registrada (operation_id, tipo, request_hash, revisao, resultado) "
                        "VALUES (?,?,?,?,?)", (operation_id, tipo, request_hash, nova, texto))
            detalhe = json.dumps({"inseridos": {k: len(v) for k, v in inserir.items()},
                                  "atualizados": {k: len(v) for k, v in atualizar.items()}}, sort_keys=True)
            h = _acrescentar_auditoria(con, revisao=nova, geracao=ger, tipo=tipo, operation_id=operation_id,
                                       request_hash=request_hash, detalhe=detalhe, criado_em=self._relogio(),
                                       anterior=cab)
            cur = con.execute("UPDATE meta SET revisao = ?, cabeca_cadeia = ? WHERE id = 1 AND revisao = ?",
                              (nova, h, rev))
            if cur.rowcount != 1:
                raise RevisaoDesatualizada("revisao mudou durante a gravacao")
            self._gancho("antes_commit")
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                con.execute("ROLLBACK")
            raise
        self._gancho("apos_commit")
        testemunha.gravar(self.caminho, testemunha.Marco(inst, ger, nova, h))
        self._gancho("apos_testemunha")
        return Resultado(operation_id, False, nova, dados)
