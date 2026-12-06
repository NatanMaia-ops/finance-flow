"""Verificação de leitura B3.1 no instantâneo SQLite fornecido pelo chamador.

Não autoriza migração, abertura, recuperação ou promoção. B4 e B3.2 não são implementados aqui.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
import uuid

from ..dominio import domain
from .assinatura_v2 import SHA_ASSINATURA_V2, conferir_assinatura_v2
from .digest_versionado import digest_por_versao
from .legado_v1.contrato import TABELAS_V1
from .legado_v1.leitor import hash_de_linhas_v1
from .legado_v1.verificacao import SHA_ASSINATURA_V1
from .mapeamento import carregar_ledger
from .migracao_projecao import projetar_para_v1
from .repositorio import CadeiaInvalida, verificar_cadeia

_HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)
_TIPO = "migracao_esquema"
_TABELAS = frozenset(t for t, *_ in TABELAS_V1)
_RESULTADO = frozenset({"formato", "de", "para", "revisao_fonte", "cabeca_fonte", "digest_v1", "digest_v2",
                        "assinatura_v2", "tabelas_criadas", "colunas_acrescentadas", "linhas_por_tabela"})
_MIGRACAO = frozenset({"de", "para", "digest_v1", "digest_v2", "assinatura_v2", "resultado_sha256"})


@dataclass(frozen=True)
class EventoVerificado:
    revisao: int
    verificacoes: tuple[str, ...]
    digest_atual_verificado: bool
    f0_conferido: bool


class PrecondicaoVerificacao(ValueError):
    """Pré-condição externa à lista de causas B3.1 não satisfeita."""


def _erro(causa: str):
    raise CadeiaInvalida(f"evento de migracao invalido ({causa})")


def _pares(pares):
    saida = {}
    for k, v in pares:
        if k in saida:
            raise ValueError("chave duplicada")
        saida[k] = v
    return saida


def _numero_invalido(_):
    raise ValueError("numero fora do contrato")


def _ler_json(texto):
    return json.loads(texto, object_pairs_hook=_pares, parse_float=_numero_invalido, parse_constant=_numero_invalido)


def _eh_hex(v):
    return type(v) is str and _HEX.fullmatch(v) is not None


def _pedido(inst, ger, obj):
    p = {"tipo": _TIPO, "de": obj["de"], "para": obj["para"], "installation_id": inst, "geracao": ger,
         "revisao_fonte": obj["revisao_fonte"], "cabeca_fonte": obj["cabeca_fonte"], "digest_v1": obj["digest_v1"],
         "assinatura_v1": SHA_ASSINATURA_V1, "assinatura_v2": obj["assinatura_v2"]}
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def conferir_evento_migracao(con: sqlite3.Connection, *, f0=None) -> EventoVerificado:
    """Confere V0–V10 e, na revisão original, V11. Exige transação existente e não grava."""
    if not isinstance(con, sqlite3.Connection) or not con.in_transaction:
        raise ValueError("transacao de leitura ou escrita obrigatoria")
    versao = con.execute("PRAGMA user_version").fetchone()[0]
    if versao != 2:
        raise PrecondicaoVerificacao("versao de esquema nao suportada")
    ops = con.execute("SELECT operation_id,request_hash,revisao,resultado FROM operacao_registrada WHERE tipo=?", (_TIPO,)).fetchall()
    elos = con.execute("SELECT revisao,geracao,operation_id,request_hash,detalhe,anterior FROM auditoria WHERE tipo=?", (_TIPO,)).fetchall()
    if len(ops) > 1 or len(elos) > 1:
        _erro("evento_duplicado")
    if len(ops) != 1 or len(elos) != 1:
        _erro("evento_sem_par")
    opid, rh, rev_op, texto = ops[0]
    rev, ger, elo_id, elo_hash, det, anterior = elos[0]
    if (opid, rh, rev_op) != (elo_id, elo_hash, rev):
        _erro("evento_sem_par")
    try:
        d = _ler_json(det)
        if (type(d) is not dict or set(d) != {"atualizados", "inseridos", "migracao"} or d["atualizados"] != {}
                or d["inseridos"] != {} or type(d["migracao"]) is not dict or set(d["migracao"]) != _MIGRACAO
                or json.dumps(d, sort_keys=True) != det):
            raise ValueError
        m = d["migracao"]
        if type(m["de"]) is not int or type(m["para"]) is not int or (m["de"], m["para"]) != (1, 2):
            raise ValueError
        if any(not _eh_hex(m[k]) for k in ("digest_v1", "digest_v2", "assinatura_v2", "resultado_sha256")):
            raise ValueError
    except (ValueError, TypeError, KeyError, RecursionError):
        _erro("detalhe_fora_do_contrato")
    if type(texto) is not str or not texto:
        _erro("resultado_ausente")
    if len(texto.encode("utf-8")) > 65536:
        _erro("resultado_tamanho")
    if hashlib.sha256(texto.encode("utf-8")).hexdigest() != m["resultado_sha256"]:
        _erro("resultado_adulterado")
    try:
        r = _ler_json(texto)
    except (ValueError, TypeError, RecursionError):
        _erro("resultado_ilegivel")
    if (type(r) is not dict or set(r) != _RESULTADO or type(r["formato"]) is not int or r["formato"] != 1
            or type(r["de"]) is not int or type(r["para"]) is not int or (r["de"], r["para"]) != (1, 2)
            or type(r["revisao_fonte"]) is not int or r["revisao_fonte"] < 0
            or any(not _eh_hex(r[k]) for k in ("cabeca_fonte", "digest_v1", "digest_v2", "assinatura_v2"))
            or any(type(r[k]) is not list or any(type(x) is not str or not x.isascii() for x in r[k])
                   or r[k] != sorted(set(r[k])) for k in ("tabelas_criadas", "colunas_acrescentadas"))
            or type(r["linhas_por_tabela"]) is not dict or set(r["linhas_por_tabela"]) != _TABELAS
            or any(type(v) is not int or v < 0 for v in r["linhas_por_tabela"].values())):
        _erro("resultado_fora_do_contrato")
    if json.dumps(r, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False) != texto:
        _erro("resultado_nao_canonico")
    if any(r[k] != m[k] for k in ("de", "para", "digest_v1", "digest_v2", "assinatura_v2")):
        _erro("resultado_diverge_do_detalhe")
    meta = con.execute("SELECT installation_id,data_corte,revisao,geracao,cabeca_cadeia FROM meta WHERE id=1").fetchone()
    if meta is None or type(meta[0]) is not str or type(meta[2]) is not int or type(ger) is not int:
        raise PrecondicaoVerificacao("metadados obrigatorios ausentes ou invalidos")
    inst, corte, rev_atual, ger_atual, cab_atual = meta
    if _pedido(inst, ger, r) != rh:
        _erro("resultado_diverge_do_pedido")
    ns = uuid.uuid5(uuid.NAMESPACE_DNS, "migracao.casa-do-leite.v2.invalid")
    esperado = str(uuid.uuid5(ns, "cdl:migracao_esquema:1:2:" + inst + ":" + r["cabeca_fonte"]))
    if opid != esperado:
        _erro("operation_id_inesperado")
    anterior_elo = con.execute("SELECT geracao,hash FROM auditoria WHERE revisao=?", (rev - 1,)).fetchone()
    if (rev != r["revisao_fonte"] + 1 or anterior != r["cabeca_fonte"] or anterior_elo != (ger, anterior)
            or rev_atual < rev):
        _erro("posicao_inesperada")
    if (r["assinatura_v2"] != SHA_ASSINATURA_V2 or r["tabelas_criadas"] != ["estorno_entrada", "remocao_cadastral"]
            or r["colunas_acrescentadas"] != ["entrada.corrige_id"]):
        _erro("resultado_diverge_da_versao")
    contagem = dict.fromkeys(_TABELAS, 0)
    for (det_ant,) in con.execute("SELECT detalhe FROM auditoria WHERE revisao < ? AND operation_id IS NOT NULL ORDER BY seq", (rev,)):
        try:
            ins = _ler_json(det_ant)["inseridos"]
            if type(ins) is not dict or any(k not in contagem or type(v) is not int or v < 0 for k, v in ins.items()):
                raise ValueError
            for k, v in ins.items():
                contagem[k] += v
        except (TypeError, ValueError, KeyError, RecursionError):
            _erro("contagem_divergente")
    if contagem != r["linhas_por_tabela"]:
        _erro("contagem_divergente")
    cabeca_elo = con.execute("SELECT hash FROM auditoria WHERE revisao=?", (rev_atual,)).fetchone()
    if cabeca_elo != (cab_atual,):
        _erro("posicao_inesperada")
    verificar_cadeia(con)
    atual = rev_atual == rev
    if f0 is not None and (f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1) != (
            inst, ger, r["revisao_fonte"], r["cabeca_fonte"], r["digest_v1"]):
        _erro("resultado_diverge_do_pedido")
    if atual:
        if not conferir_assinatura_v2(con).valida:
            raise PrecondicaoVerificacao("estrutura do esquema divergente")
        ledger = carregar_ledger(con, corte)
        domain.validate_ledger(ledger)
        if digest_por_versao(ledger, 2) != r["digest_v2"]:
            _erro("digest_divergente")
        if f0 is not None:
            projetado = projetar_para_v1(ledger, installation_id=inst, revisao=f0.revisao, geracao=ger, cabeca=f0.cabeca)
            if digest_por_versao(projetado, 1) != f0.digest_v1 or hash_de_linhas_v1(con) != dict(f0.hash_por_tabela):
                _erro("digest_divergente")
    return EventoVerificado(rev, tuple(f"V{i}" for i in range(12 if atual else 11)), atual, atual and f0 is not None)
