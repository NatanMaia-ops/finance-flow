"""Inspeção de um arquivo do esquema 1 e verificação de backup F1 (FIN-06A, contratos B1 e B2).

``inspecionar_v1`` é somente leitura e falha fechado: cabeçalho, assinatura estrutural canônica contra a referência
do DDL congelado (``assinatura.py``, doc 08), ``integrity_check``,
``foreign_key_check``, cadeia de auditoria pela fórmula congelada, correspondência bidirecional entre auditoria e
``operacao_registrada``, procedência (``detalhe["inseridos"]``), ``validate_ledger`` do domínio vivo (só para validar),
digest do esquema 1 e hash por tabela.

Limite deste incremento: só arquivos em modo de journal de rollback e sem auxiliares, que é como o 1.0.x grava os
backups (``journal_mode = DELETE``). Abrir um banco em modo WAL, mesmo só para leitura, deixa ``-wal`` e ``-shm``
(sondagem FIN-06A-S4-F0, H2-08); a leitura do banco ativo fica para o incremento que implementar a regra de ordem das
conexões (P1).
"""
from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ...dominio import domain
from ..assinatura import (
    ESTRUTURA_ADULTERADA, ESTRUTURA_INESPERADA, VERSAO_NAO_SUPORTADA, Assinatura, AssinaturaIndeterminada, Comparacao,
    comparar as comparar_assinaturas, extrair as extrair_assinatura, normalizar_sql,
)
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


# ------------------------------------------------------------------ estrutura (assinatura canônica, doc 08)
#: SHA-256 dourado da assinatura estrutural (versão de assinatura 2) do DDL congelado com ``application_id`` e
#: ``user_version = 1``. A versão 1 (``c362a9f7...``) fundia identificador delimitado com palavra-chave em expressões e
#: foi substituída na FIN-06A-S4.2-R1; o DDL congelado não mudou, só a normalização. Gerado uma vez pelo extrator sobre ``contrato.DDL``; ``assinatura_referencia_v1`` recalcula e
#: confere este valor a cada uso, de modo que um extrator degradado (outro SQLite, mudança de código) falha fechado em
#: vez de comparar contra uma referência errada. Nunca ajustar este valor para fazer um banco passar.
SHA_ASSINATURA_V1 = "cb9f1244fb75e78c6c949c97353f0a37d7e86ab8af2127eeab03e6ca00062e56"

_MOTIVOS_ESTRUTURA = {
    ESTRUTURA_ADULTERADA: "estrutura adulterada em relacao ao esquema 1",
    ESTRUTURA_INESPERADA: "estrutura inesperada para o esquema 1",
    VERSAO_NAO_SUPORTADA: "versao de esquema nao suportada pela estrutura",
}


class EstruturaV1Reprovada(InspecaoV1Reprovada):
    """A assinatura estrutural diverge da referência do esquema 1. ``comparacao`` traz a categoria e as camadas."""

    def __init__(self, comparacao: Comparacao):
        super().__init__(_MOTIVOS_ESTRUTURA[comparacao.categoria])
        self.comparacao = comparacao


@functools.lru_cache(maxsize=1)
def assinatura_referencia_v1() -> Assinatura:
    """Assinatura do DDL congelado, executado num banco em memória, conferida contra ``SHA_ASSINATURA_V1``."""
    mem = sqlite3.connect(":memory:")
    try:
        for instrucao in DDL:
            mem.execute(instrucao)
        mem.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        mem.execute(f"PRAGMA user_version = {VERSAO}")
        ref = extrair_assinatura(mem)
    finally:
        mem.close()
    if ref.sha256 != SHA_ASSINATURA_V1:
        raise AssinaturaIndeterminada("referencia do esquema 1 nao reproduz o valor dourado")
    return ref


def _comparar_com_v1(con: sqlite3.Connection, *, com_cabecalho: bool) -> Comparacao:
    try:
        return comparar_assinaturas(extrair_assinatura(con), assinatura_referencia_v1(), com_cabecalho=com_cabecalho)
    except AssinaturaIndeterminada as exc:
        raise InspecaoV1Reprovada(exc.motivo) from exc


def conferir_assinatura_v1(con: sqlite3.Connection) -> Comparacao:
    """Assinatura completa (cabeçalho e estrutura) contra a referência do esquema 1. Levanta ``EstruturaV1Reprovada``."""
    comp = _comparar_com_v1(con, com_cabecalho=True)
    if not comp.valida:
        raise EstruturaV1Reprovada(comp)
    return comp


def conferir_estrutura_v1(con: sqlite3.Connection) -> Comparacao:
    """Só as camadas estruturais contra a referência do esquema 1 (o cabeçalho é conferido à parte, em
    ``inspecionar_v1``). Equivalência canônica (doc 08, N2): texto equivalente e ordem de colunas não contam; qualquer
    objeto, item, coluna, chave, índice ou gatilho diferente reprova."""
    if con.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
        raise InspecaoV1Reprovada("codificacao inesperada")
    comp = _comparar_com_v1(con, com_cabecalho=False)
    if not comp.valida:
        raise EstruturaV1Reprovada(comp)
    return comp


# ------------------------------------------------------------------ cadeia e procedência (regras do 1.0.x)
def _cadeia(con: sqlite3.Connection, dados: DadosV1) -> list[tuple]:
    """Recalcula a cadeia pela fórmula congelada e a confronta com a ``meta``.

    Regras do 1.0.x (``repositorio.criar``, ``executar`` e ``backup.restaurar_backup``): a criação grava o elo
    ``criacao`` (revisão 0, geração 1) na mesma transação da ``meta``; cada operação e cada restauração gravam o novo elo e
    atualizam a ``meta`` para a revisão, a geração e o hash dele. Portanto, num esquema 1 íntegro:

    * a cadeia nunca é vazia e começa pelo elo ``criacao`` com revisão 0 e geração 1, e nenhum elo posterior é
      ``criacao`` (só ``repositorio.criar`` grava esse tipo, uma única vez);
    * as revisões são contíguas e cada elo aponta para o hash do anterior, com selo conferido;
    * a geração nunca regride: cada operação mantém a geração do elo anterior, e só uma restauração (elo
      ``restauracao`` sem operação) a aumenta, sempre estritamente (``_proxima_geracao`` parte do maior valor conhecido
      e soma 1);
    * o último elo tem hash, revisão e geração iguais a ``meta.cabeca_cadeia``, ``meta.revisao`` e ``meta.geracao``.

    O estado inicial legítimo é a cadeia só com o elo ``criacao`` e a ``meta`` em revisão 0 e geração 1. Uma cadeia sem
    nenhum elo não é produzível pelo 1.0.x e é reprovada, mesmo com a cabeça zerada. Tipos fora do formato (revisão ou
    geração que não sejam inteiros) também reprovam; nada é normalizado nem corrigido."""
    elos, anterior, rev_ant, ger_ant, falha_sequencia = [], ZERO, -1, None, None
    for seq, rev, ger, tipo, op, rh, det, cri, ant, h in con.execute(
            "SELECT seq, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, anterior, hash "
            "FROM auditoria ORDER BY seq"):
        if type(rev) is not int or type(ger) is not int:
            raise InspecaoV1Reprovada("cadeia de auditoria com revisao ou geracao fora do formato")
        if ant != anterior or rev != rev_ant + 1:
            raise InspecaoV1Reprovada("cadeia de auditoria com encadeamento quebrado")
        if selo_auditoria_v1(ant, rev, ger, tipo, op, rh, det, cri) != h:
            raise InspecaoV1Reprovada("cadeia de auditoria com selo que nao confere")
        if ger_ant is not None and falha_sequencia is None:
            falha_sequencia = _transicao_entre_elos(ger_ant, ger, tipo, op)
        elos.append((op, tipo, rh, rev, det, ger))
        anterior, rev_ant, ger_ant = h, rev, ger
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
    if falha_sequencia is not None:                    # depois das conferências acima, que têm motivo mais específico
        raise InspecaoV1Reprovada(falha_sequencia)
    return [e[:5] for e in elos]


def _transicao_entre_elos(anterior: int, atual: int, tipo, op) -> str | None:
    """Motivo de reprovação de um elo posterior ao primeiro (tipo e passagem de geração), ou ``None`` se é legítimo."""
    if tipo == "criacao":
        return "cadeia de auditoria com criacao fora do primeiro elo"
    restauracao = tipo == "restauracao" and op is None
    if atual < anterior:
        return "cadeia de auditoria com geracao regressiva"
    if atual > anterior and not restauracao:
        return "cadeia de auditoria com geracao alterada fora de restauracao"
    if atual == anterior and restauracao:
        return "cadeia de auditoria com restauracao sem nova geracao"
    return None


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
    """Inspeção completa e somente leitura de um arquivo do esquema 1. Levanta ``InspecaoV1Reprovada``.

    O cabeçalho pode declarar o modo WAL: a 1.0.x grava ``journal_mode = WAL`` de forma persistente, então o banco do
    cliente fica assim mesmo depois do fechamento normal. Sem ``-wal``/``-shm`` ao lado (verificado acima) todo o conteúdo
    confirmado está no arquivo principal; a abertura é ``immutable=1``, que não consulta nem cria ``-wal``/``-shm`` e não
    escreve nada. O arquivo nunca é alterado."""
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
    try:
        con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro&immutable=1", uri=True, isolation_level=None,
                              timeout=0.2)
    except sqlite3.Error as exc:
        raise InspecaoV1Reprovada("nao abre como sqlite") from exc
    try:
        con.execute("PRAGMA trusted_schema = OFF")
        app = con.execute("PRAGMA application_id").fetchone()[0]
        ver = con.execute("PRAGMA user_version").fetchone()[0]
        if app != APPLICATION_ID or ver != VERSAO:
            raise InspecaoV1Reprovada("cabecalho diverge do esquema 1")
        conferir_assinatura_v1(con)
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
