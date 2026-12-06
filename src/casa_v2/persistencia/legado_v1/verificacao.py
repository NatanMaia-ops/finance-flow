"""Inspeção de um arquivo do esquema 1 e verificação de backup F1 (FIN-06A, contratos B1 e B2).

``inspecionar_v1`` é somente leitura e falha fechado: cabeçalho, estrutura contra o DDL congelado, ``integrity_check``,
``foreign_key_check``, cadeia de auditoria pela fórmula congelada, correspondência bidirecional entre auditoria e
``operacao_registrada``, procedência (``detalhe["inseridos"]``), ``validate_ledger`` do domínio vivo (só para validar),
digest do esquema 1 e hash por tabela.

Limite deste incremento: só arquivos em modo de journal de rollback e sem auxiliares, que é como o 1.0.x grava os
backups (``journal_mode = DELETE``). Abrir um banco em modo WAL, mesmo só para leitura, deixa ``-wal`` e ``-shm``
(sondagem FIN-06A-S4-F0, H2-08); a leitura do banco ativo fica para o incremento que implementar a regra de ordem das
conexões (P1).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ...dominio import domain
from ..backup import BackupInvalido
from ..identificacao import APPLICATION_ID_CDL, CabecalhoInvalido, auxiliares_presentes, interpretar_cabecalho
from ..manifesto import ManifestoLido, ler as ler_manifesto
from ..repositorio import RepositorioError
from .contrato import APPLICATION_ID, DDL, TABELAS_V1, VERSAO, selo_auditoria_v1
from .digest import digest_v1
from .leitor import DadosV1, LeituraV1Invalida, hash_de_linhas_v1, ler_v1

ZERO = "0" * 64
_TIPOS_SEM_OPERACAO = frozenset({"criacao", "restauracao"})
_TABELAS = frozenset(t for t, _g, _c, _cols in TABELAS_V1)
_VERSAO_MINIMA_SQLITE = (3, 37, 0)


class InspecaoV1Reprovada(RepositorioError):
    """O arquivo não é um esquema 1 íntegro. ``motivo`` é um código curto, sem valores nem caminhos."""

    def __init__(self, motivo: str):
        super().__init__(f"inspecao do esquema 1 reprovada: {motivo}")
        self.motivo = motivo


@dataclass(frozen=True)
class InspecaoV1:
    """Arquivo do esquema 1 COMPLETAMENTE verificado (ao contrário da identificação preliminar pelo cabeçalho)."""
    dados: DadosV1
    digest: str
    hash_por_tabela: dict[str, str]
    elos: int


# ------------------------------------------------------------------ estrutura (normalização N1, doc 08)
_TOKEN = re.compile(r"""
    (?P<literal>'(?:[^']|'')*')
  | (?P<ident>"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])
  | (?P<comentario>--[^\n]*|/\*.*?\*/)
  | (?P<espaco>\s+)
  | (?P<palavra>[A-Za-z_][A-Za-z0-9_$]*)
  | (?P<numero>[0-9]+(?:\.[0-9]+)?)
  | (?P<simbolo>.)
""", re.VERBOSE | re.DOTALL | re.ASCII)


def normalizar_sql(sql: str) -> str:
    """Normalização N1: sem espaço nem comentário, palavras em minúsculas, identificadores sem aspas, literais intactos."""
    toks = []
    for m in _TOKEN.finditer(sql):
        tipo, texto = m.lastgroup, m.group()
        if tipo in ("espaco", "comentario"):
            continue
        if tipo == "palavra":
            toks.append(texto.lower())
        elif tipo == "ident":
            toks.append(texto[1:-1].lower())
        else:
            toks.append(texto)
    return " ".join(toks)


def _objetos(con: sqlite3.Connection) -> set[tuple[str, str, str, str]]:
    linhas = con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    saida = set()
    for tipo, nome, tabela, sql in linhas:
        if tipo == "index" and nome.startswith("sqlite_autoindex_") and sql is None:
            continue
        saida.add((tipo, nome.lower(), tabela.lower(), normalizar_sql(sql or "")))
    return saida


def objetos_esperados_v1() -> set[tuple[str, str, str, str]]:
    """Objetos do esquema 1 derivados do DDL congelado, executado num banco em memória."""
    mem = sqlite3.connect(":memory:")
    try:
        for instrucao in DDL:
            mem.execute(instrucao)
        return _objetos(mem)
    finally:
        mem.close()


def conferir_estrutura_v1(con: sqlite3.Connection) -> None:
    """Exige exatamente os objetos do DDL congelado (comparação N1 estrita, sem tolerar reordenação de colunas)."""
    if sqlite3.sqlite_version_info < _VERSAO_MINIMA_SQLITE:
        raise InspecaoV1Reprovada("versao do sqlite insuficiente")
    if con.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
        raise InspecaoV1Reprovada("codificacao inesperada")
    if _objetos(con) != objetos_esperados_v1():
        raise InspecaoV1Reprovada("estrutura diverge do esquema 1")
    for nome, tipo, strict, wr in con.execute(
            "SELECT name, type, strict, wr FROM pragma_table_list WHERE schema = 'main' AND name NOT LIKE 'sqlite_%'"):
        if tipo != "table" or strict != 1 or wr != 0:
            raise InspecaoV1Reprovada("estrutura diverge do esquema 1")


# ------------------------------------------------------------------ cadeia e procedência (regras do 1.0.x)
def _cadeia(con: sqlite3.Connection, dados: DadosV1) -> list[tuple]:
    """Recalcula a cadeia pela fórmula congelada e a confronta com a ``meta``.

    Regras do 1.0.x (``repositorio.criar``, ``executar`` e ``backup.restaurar_backup``): a criação grava o elo
    ``criacao`` (revisão 0, geração 1) na mesma transação da ``meta``; cada operação e cada restauração gravam o novo elo e
    atualizam a ``meta`` para a revisão, a geração e o hash dele. Portanto, num esquema 1 íntegro:

    * a cadeia nunca é vazia e começa pelo elo ``criacao`` com revisão 0 e geração 1;
    * as revisões são contíguas e cada elo aponta para o hash do anterior, com selo conferido;
    * o último elo tem hash, revisão e geração iguais a ``meta.cabeca_cadeia``, ``meta.revisao`` e ``meta.geracao``.

    O estado inicial legítimo é a cadeia só com o elo ``criacao`` e a ``meta`` em revisão 0 e geração 1. Uma cadeia sem
    nenhum elo não é produzível pelo 1.0.x e é reprovada, mesmo com a cabeça zerada. Tipos fora do formato (revisão ou
    geração que não sejam inteiros) também reprovam; nada é normalizado nem corrigido."""
    elos, anterior, rev_ant = [], ZERO, -1
    for seq, rev, ger, tipo, op, rh, det, cri, ant, h in con.execute(
            "SELECT seq, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, hash "
            "FROM auditoria ORDER BY seq"):
        if type(rev) is not int or type(ger) is not int:
            raise InspecaoV1Reprovada("cadeia de auditoria com revisao ou geracao fora do formato")
        if ant != anterior or rev != rev_ant + 1:
            raise InspecaoV1Reprovada("cadeia de auditoria com encadeamento quebrado")
        if selo_auditoria_v1(ant, rev, ger, tipo, op, rh, det, cri) != h:
            raise InspecaoV1Reprovada("cadeia de auditoria com selo que nao confere")
        elos.append((op, tipo, rh, rev, det, ger))
        anterior, rev_ant = h, rev
    if not elos:
        raise InspecaoV1Reprovada("cadeia de auditoria vazia")
    _op, tipo0, _rh, _rev, _det, ger0 = elos[0]
    if tipo0 != "criacao" or ger0 != 1:
        raise InspecaoV1Reprovada("cadeia de auditoria sem o elo de criacao")
    if anterior != dados.cabeca:
        raise InspecaoV1Reprovada("cabeca da cadeia diverge da meta")
    divergentes = [campo for campo, elo, meta in (("revisao", elos[-1][3], dados.revisao),
                                                   ("geracao", elos[-1][5], dados.geracao)) if elo != meta]
    if divergentes:
        raise InspecaoV1Reprovada("meta diverge do ultimo elo da cadeia: " + ", ".join(divergentes))
    return [e[:5] for e in elos]


def _inseridos(detalhe) -> dict[str, int]:
    try:
        d = json.loads(detalhe)
    except (TypeError, ValueError) as exc:
        raise InspecaoV1Reprovada("elo de auditoria com detalhe ilegivel") from exc
    ins = d.get("inseridos") if isinstance(d, dict) else None
    if not isinstance(ins, dict) or any(k not in _TABELAS or type(v) is not int or v < 0 for k, v in ins.items()):
        raise InspecaoV1Reprovada("elo de auditoria com detalhe ilegivel")
    return ins


def _conferir_operacoes(elos: list[tuple], ops: list[tuple], dados: DadosV1) -> None:
    por_op = {}
    for op_id, tipo, rh, rev, det in elos:
        if op_id is None:
            if tipo not in _TIPOS_SEM_OPERACAO or rh is not None:
                raise InspecaoV1Reprovada("elo de auditoria sem operacao registrada")
            continue
        if op_id in por_op:
            raise InspecaoV1Reprovada("elo de auditoria duplicado para a mesma operacao")
        por_op[op_id] = (tipo, rh, rev)
    if len(por_op) != len(ops):
        raise InspecaoV1Reprovada("auditoria e operacoes registradas nao correspondem")
    vistos = set()
    for op_id, tipo, rh, rev, resultado in ops:
        if por_op.get(op_id) != (tipo, rh, rev) or op_id in vistos:
            raise InspecaoV1Reprovada("operacao registrada sem elo correspondente na auditoria")
        vistos.add(op_id)
        try:
            r = json.loads(resultado)
        except (TypeError, ValueError) as exc:
            raise InspecaoV1Reprovada("operacao registrada com resultado ilegivel") from exc
        if not isinstance(r, dict):
            raise InspecaoV1Reprovada("operacao registrada com resultado ilegivel")
    contagem = dict.fromkeys(_TABELAS, 0)
    for op_id, _tipo, _rh, _rev, det in elos:
        if op_id is None:
            continue
        for tabela, n in _inseridos(det).items():
            contagem[tabela] += n
    for tabela, grupo, _c, _cols in TABELAS_V1:
        if contagem[tabela] != len(dados.grupos[grupo]):
            raise InspecaoV1Reprovada("linhas do Ledger sem procedencia correspondente na auditoria")


def ledger_do_dominio(dados: DadosV1) -> domain.Ledger:
    """Monta o Ledger com as classes do domínio vivo, só para ``validate_ledger``."""
    grupos = {grupo: tuple(getattr(domain, classe)(**r) for r in dados.grupos[grupo])
              for _t, grupo, classe, _cols in TABELAS_V1}
    return domain.Ledger(data_corte=dados.data_corte, **grupos)


# ------------------------------------------------------------------ inspeção
def _cabecalho_do_arquivo(caminho: Path):
    try:
        with open(caminho, "rb") as f:
            bruto = f.read(100)
    except OSError as exc:
        raise InspecaoV1Reprovada("arquivo ilegivel") from exc
    try:
        return interpretar_cabecalho(bruto)
    except CabecalhoInvalido as exc:
        raise InspecaoV1Reprovada("nao e um arquivo sqlite") from exc


def inspecionar_v1(caminho) -> InspecaoV1:
    """Inspeção completa e somente leitura de um arquivo do esquema 1 em modo de rollback. Levanta
    ``InspecaoV1Reprovada``."""
    caminho = Path(caminho)
    if not caminho.is_file():
        raise InspecaoV1Reprovada("arquivo ausente")
    if auxiliares_presentes(caminho):
        raise InspecaoV1Reprovada("auxiliares presentes ao lado do arquivo")
    cab = _cabecalho_do_arquivo(caminho)
    if cab.application_id != APPLICATION_ID_CDL:
        raise InspecaoV1Reprovada("application_id inesperado")
    if cab.user_version != VERSAO:
        raise InspecaoV1Reprovada("versao de esquema diferente de 1")
    if cab.modo_wal:
        raise InspecaoV1Reprovada("arquivo em modo wal")
    try:
        con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=0.2)
    except sqlite3.Error as exc:
        raise InspecaoV1Reprovada("nao abre como sqlite") from exc
    try:
        con.execute("PRAGMA trusted_schema = OFF")
        app = con.execute("PRAGMA application_id").fetchone()[0]
        ver = con.execute("PRAGMA user_version").fetchone()[0]
        if app != APPLICATION_ID or ver != VERSAO:
            raise InspecaoV1Reprovada("cabecalho diverge do esquema 1")
        conferir_estrutura_v1(con)
        if [r[0] for r in con.execute("PRAGMA integrity_check")] != ["ok"]:
            raise InspecaoV1Reprovada("integrity_check falhou")
        if con.execute("PRAGMA foreign_key_check").fetchall():
            raise InspecaoV1Reprovada("foreign_key_check falhou")
        con.execute("BEGIN")
        try:
            dados = ler_v1(con)
            elos = _cadeia(con, dados)
            ops = con.execute("SELECT operation_id, tipo, request_hash, revisao, resultado FROM operacao_registrada "
                              "ORDER BY seq").fetchall()
            hashes = hash_de_linhas_v1(con)
        finally:
            con.execute("COMMIT")
    except InspecaoV1Reprovada:
        raise
    except LeituraV1Invalida as exc:
        raise InspecaoV1Reprovada("conteudo fora do layout do esquema 1") from exc
    except sqlite3.Error as exc:
        raise InspecaoV1Reprovada(f"erro do sqlite na leitura ({type(exc).__name__})") from exc
    except UnicodeDecodeError as exc:                  # arquivo corrompido devolve texto que não é UTF-8
        raise InspecaoV1Reprovada("texto ilegivel no arquivo") from exc
    finally:
        con.close()
    _conferir_operacoes(elos, ops, dados)
    try:
        domain.validate_ledger(ledger_do_dominio(dados))
    except (domain.ValidationError, ValueError, TypeError, ArithmeticError) as exc:
        raise InspecaoV1Reprovada(f"ledger invalido ({type(exc).__name__})") from exc
    return InspecaoV1(dados, digest_v1(dados), hashes, len(elos))


# ------------------------------------------------------------------ backup F1
def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def verificar_backup_v1(manifesto) -> ManifestoLido:
    """Verifica um par F1 (manifesto e ``.sqlite``) sem alterar nenhum dos dois. Levanta ``BackupInvalido`` (ou uma
    subclasse do leitor de manifestos)."""
    manifesto = Path(manifesto)
    lido = ler_manifesto(manifesto)
    if lido.formato != "F1" or lido.esquema != 1:
        raise BackupInvalido("formato de manifesto nao suportado")  # pragma: no cover - ler() só devolve F1
    m = lido.manifesto
    arquivo = manifesto.with_name(m.arquivo)
    try:
        if not arquivo.is_file():
            raise BackupInvalido("arquivo do backup ausente")
        if arquivo.stat().st_size != m.tamanho or _sha256(arquivo) != m.sha256:
            raise BackupInvalido("sha256 ou tamanho nao confere")
    except OSError as exc:
        raise BackupInvalido("arquivo do backup ilegivel") from exc
    try:
        cab = _cabecalho_do_arquivo(arquivo)
    except InspecaoV1Reprovada as exc:
        raise BackupInvalido(exc.motivo) from exc
    if cab.application_id != APPLICATION_ID_CDL or cab.user_version != lido.esquema:
        raise BackupInvalido("esquema do arquivo diverge do manifesto")
    try:
        insp = inspecionar_v1(arquivo)
    except InspecaoV1Reprovada as exc:
        raise BackupInvalido(exc.motivo) from exc
    d = insp.dados
    if (d.installation_id, d.geracao, d.revisao, d.cabeca, insp.digest) != (
            m.installation_id, m.geracao, m.revisao, m.cabeca, m.digest_ledger):
        raise BackupInvalido("conteudo diverge do manifesto")
    return lido
