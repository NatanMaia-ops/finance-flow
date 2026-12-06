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
from .esquema import APPLICATION_ID, MIGRACOES, POR_NOME, TABELAS, VERSAO_ESQUEMA
from .mapeamento import carregar_ledger, diferencas, linha_de, nomes_colunas

ZERO = "0" * 64
_CABECA = re.compile(r"[0-9a-f]{64}", re.ASCII)
# Únicos elos de auditoria gravados sem operation_id: a criação do banco e a restauração de backup (FIN-05B-R2).
_TIPOS_SEM_OPERACAO = frozenset({"criacao", "restauracao"})


def _inseridos(detalhe) -> dict[str, int]:
    """Contagem de linhas inseridas por tabela, lida do detalhe de um elo de operação. Ilegível é ``CadeiaInvalida``."""
    try:
        d = json.loads(detalhe)
    except (TypeError, ValueError, RecursionError) as exc:
        raise CadeiaInvalida("elo de auditoria com detalhe ilegivel") from exc
    ins = d.get("inseridos") if isinstance(d, dict) else None
    if not isinstance(ins, dict) or any(k not in POR_NOME or type(v) is not int or v < 0 for k, v in ins.items()):
        raise CadeiaInvalida("elo de auditoria com detalhe ilegivel")
    return ins

# Classificação dos tipos de operação para o bloqueio por pendência de história (DEV-01B0.3). Só os tipos CADASTRAIS
# seguem permitidos enquanto há pendência; todo tipo fora dessa lista (inclusive os novos) é bloqueado por padrão. A
# liberação é cadastral porque é ela que encerra a pendência, e só pode ser usada sem alterar o Ledger.
TIPO_LIBERACAO = "liberar_historia_indeterminada"
TIPO_INICIO_OPERACAO = "configurar_inicio_operacao"
TIPOS_CADASTRAIS = frozenset({
    "cadastrar_funcionario",
    "renomear_funcionario",
    "alterar_situacao_funcionario",
    "cadastrar_fornecedor",
    "renomear_fornecedor",
    "alterar_situacao_fornecedor",
    "cadastrar_categoria",
    "renomear_categoria",
    "alterar_situacao_categoria",
    TIPO_LIBERACAO,
})
TIPOS_FINANCEIROS = frozenset({
    "criar_obrigacao",
    "registrar_pagamento",
    "registrar_pagamento_funcionario",
    "estornar_pagamento_funcionario",
    "corrigir_pagamento_funcionario",
    "estornar_pagamento_fornecedor",
    "corrigir_pagamento_fornecedor",
    "editar_obrigacao_fornecedor",
    "cancelar_obrigacao_fornecedor",
    "registrar_transferencia",
    "estornar_transferencia",
    "corrigir_transferencia",
    "anular_pagamento_fornecedor",
    "retificar_pagamento_fornecedor",
    "anular_pagamento_funcionario",
    "retificar_pagamento_funcionario",
    "anular_transferencia",
    "retificar_transferencia",
    "registrar_entrada",
    "cancelar_entrada",
    "corrigir_entrada",
    "retificar_entrada",
    "criar_obrigacao_fornecedor",
    "registrar_pagamento_fornecedor",
    TIPO_INICIO_OPERACAO,
    "inicializar_meios_padrao",
    "abrir_conta_financeira",
    "renomear_conta_financeira",
    "alterar_situacao_conta_financeira",
    "cadastrar_meio_pagamento",
    "renomear_meio_pagamento",
    "alterar_situacao_meio_pagamento",
    "alterar_natureza_meio_pagamento",
})
# Durante a pendência, um tipo cadastral só pode alterar estas tabelas. A classificação por tipo é um NOME informado por
# quem chama: sem esta conferência, um serviço financeiro poderia gravar obrigações e pagamentos sob um tipo cadastral.
TABELAS_CADASTRAIS = frozenset({"funcionario", "fornecedor", "categoria"})
TIPO_RESTAURACAO = "restauracao"
TIPOS_SISTEMA = frozenset({"migracao_esquema"})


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


class OperacaoDescartada(RepositorioError):
    """O operation_id foi confirmado num banco que uma restauração descartou: não pode ser reutilizado."""


class HistoriaPendente(RepositorioError):
    """Há pendência de história indeterminada: operações financeiras ficam bloqueadas até a liberação."""


class SemPendencia(RepositorioError):
    """Não há pendência de história a liberar."""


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


def _verificar_migracoes_esquema(con: sqlite3.Connection) -> None:
    """Valida versão/criação/eventos no snapshot atual; não faz escrita nem migração."""
    versao = con.execute("PRAGMA user_version").fetchone()[0]
    if versao != VERSAO_ESQUEMA:
        raise EsquemaInvalido("versao de esquema nao suportada")
    criacao = con.execute("SELECT detalhe FROM auditoria WHERE revisao=0 AND tipo='criacao'").fetchone()
    if criacao is None:
        raise CadeiaInvalida("evento de criacao ausente")
    try:
        d = json.loads(criacao[0])
        esquema_criacao = d.get("esquema") if type(d) is dict else None
    except (TypeError, ValueError, RecursionError) as exc:
        raise CadeiaInvalida("detalhe de criacao ilegivel") from exc
    eventos = con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0]
    operacoes = con.execute("SELECT count(*) FROM operacao_registrada WHERE tipo='migracao_esquema'").fetchone()[0]
    if eventos != operacoes:
        raise CadeiaInvalida("eventos de migracao divergem das operacoes")
    if type(esquema_criacao) is not int or esquema_criacao + eventos != versao:
        raise CadeiaInvalida("versao diverge da criacao e dos eventos de migracao")
    if esquema_criacao == versao:
        if eventos:
            raise CadeiaInvalida("evento de migracao inesperado")
        return
    if esquema_criacao != 1 or versao != 2 or eventos != 1:
        raise CadeiaInvalida("sequencia de migracao nao suportada")
    from .verificacao_migracao import conferir_evento_migracao
    conferir_evento_migracao(con)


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


@dataclass(frozen=True)
class EventoRestauracao:
    descartados: frozenset       # operation_ids confirmados e descartados (cumulativo, como o evento os guardou)
    incertezas: frozenset        # (geracao, motivo)
    pendente: bool
    legado: bool                 # escrito antes do B0.3: não registrou os ids nem a pendência


_CAMPOS_B03 = ("descartados", "pendente", "incertezas")
_CAMPOS_OPCIONAIS_B03 = ("historia_completa", "aceita_historia_indeterminada")
MAX_MOTIVO = 80


def _evento_invalido(causa: str) -> CadeiaInvalida:
    return CadeiaInvalida(f"evento de restauracao com conteudo invalido ({causa})")


def analisar_evento_restauracao(detalhe: str, geracao: int) -> EventoRestauracao:
    """Lê o ``detalhe`` de um evento ``restauracao``. É a ÚNICA interpretação semântica dos eventos: a escrita
    (``executar``), a situação de recuperação e a restauração usam esta função e, portanto, a mesma regra, para TODOS os
    eventos da cadeia. A cadeia de hashes só prova que o texto não mudou; aqui se valida o que ele diz.

    - Evento LEGADO (nenhum campo do B0.3): os ids que ele descartou são desconhecidos; conta como incerteza e como
      pendência (falha fechado, nunca valor assumido).
    - Campos do B0.3 presentes, mas incompletos, ou de tipo inesperado, lista de ids com item que não é ``operation_id``
      canônico ou repetido, incerteza fora do formato: CadeiaInvalida. A mensagem diz a causa, nunca o conteúdo.
    """
    try:
        d = json.loads(detalhe)
    except (ValueError, TypeError) as exc:
        raise _evento_invalido("json") from exc
    if not isinstance(d, dict):
        raise _evento_invalido("detalhe nao e objeto")
    if not any(k in d for k in (*_CAMPOS_B03, *_CAMPOS_OPCIONAIS_B03)):
        return EventoRestauracao(frozenset(), frozenset({(geracao, "evento_legado")}), True, True)
    if not all(k in d for k in _CAMPOS_B03):
        raise _evento_invalido("campos parciais")
    ids, itens, pendente = d["descartados"], d["incertezas"], d["pendente"]
    if not isinstance(ids, list):
        raise _evento_invalido("descartados nao e lista")
    for i in ids:
        try:
            if not isinstance(i, str):
                raise domain.ValidationError("tipo")
            domain.validate_id(i)
        except domain.ValidationError as exc:
            raise _evento_invalido("descartados com item que nao e operation_id") from exc
    if len(set(ids)) != len(ids):
        raise _evento_invalido("descartados com item repetido")
    if type(pendente) is not bool:
        raise _evento_invalido("pendente nao e booleano")
    if not isinstance(itens, list):
        raise _evento_invalido("incertezas nao e lista")
    incertezas = set()
    for it in itens:
        if not (isinstance(it, dict) and set(it) == {"geracao", "motivo"} and type(it["geracao"]) is int
                and it["geracao"] >= 1 and isinstance(it["motivo"], str) and 0 < len(it["motivo"]) <= MAX_MOTIVO):
            raise _evento_invalido("incerteza fora do formato")
        incertezas.add((it["geracao"], it["motivo"]))
    for k in _CAMPOS_OPCIONAIS_B03:
        if k in d and type(d[k]) is not bool:
            raise _evento_invalido(f"{k} nao e booleano")
    return EventoRestauracao(frozenset(ids), frozenset(incertezas), pendente, False)


def resumo_recuperacao(con: sqlite3.Connection) -> tuple[bool, frozenset, frozenset]:
    """(pendente, incertezas, descartados) da cadeia inteira. Lê e valida TODOS os eventos de restauração e de liberação,
    em ordem: os conjuntos são a união; a pendência é a do último evento (a restauração grava o valor acumulado: destino,
    backup e a incerteza dela; a liberação a encerra). É o que ``executar`` usa a cada escrita, na própria transação."""
    pendente, incertezas, descartados = False, set(), set()
    for tipo, geracao, detalhe in con.execute("SELECT tipo, geracao, detalhe FROM auditoria WHERE tipo IN (?, ?) "
                                              "ORDER BY seq", (TIPO_RESTAURACAO, TIPO_LIBERACAO)):
        if tipo == TIPO_LIBERACAO:
            pendente = False
            continue
        ev = analisar_evento_restauracao(detalhe, geracao)
        pendente = ev.pendente
        incertezas |= ev.incertezas
        descartados |= ev.descartados
    return pendente, frozenset(incertezas), frozenset(descartados)


@dataclass(frozen=True)
class SituacaoRecuperacao:
    pendente: bool
    incertezas: tuple            # ((geracao, motivo), ...): todas as conhecidas, mesmo depois de liberada a pendência
    descartados: int             # quantos operation_ids descartados são conhecidos
    geracao: int
    revisao: int
    cabeca: str                  # com a revisão, é a prévia a passar à liberação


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
            for versao in range(1, VERSAO_ESQUEMA + 1):  # banco novo: replay das migracoes ate a versao vigente
                for instrucao in MIGRACOES[versao]:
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

    def situacao_recuperacao(self) -> SituacaoRecuperacao:
        """Pendência, incertezas e descartados conhecidos, com a revisão e a cabeça do mesmo instantâneo. Sempre lido do
        banco, sem cache: consultas e operações cadastrais continuam disponíveis durante a pendência."""
        con = self._con
        con.execute("BEGIN")
        try:
            rev, ger, cab = con.execute("SELECT revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
            pendente, incertezas, descartados = resumo_recuperacao(con)
        finally:
            con.execute("COMMIT")
        return SituacaoRecuperacao(pendente, tuple(sorted(incertezas)), len(descartados), ger, rev, cab)

    def _consultar_inicio_operacao_con(self, con: sqlite3.Connection) -> tuple[str, str, int, str] | None:
        verificar_cadeia(con)
        ops = con.execute(
            "SELECT operation_id, request_hash, revisao, resultado FROM operacao_registrada "
            "WHERE tipo = ? ORDER BY seq",
            (TIPO_INICIO_OPERACAO,),
        ).fetchall()
        auds = con.execute(
            "SELECT operation_id, request_hash, revisao FROM auditoria WHERE tipo = ? ORDER BY seq",
            (TIPO_INICIO_OPERACAO,),
        ).fetchall()
        if len(ops) > 1 or len(auds) > 1 or len(ops) != len(auds):
            raise CadeiaInvalida("inicio_operacao: configuracao inconsistente")
        if not ops:
            return None
        op_id, req_hash, rev, resultado = ops[0]
        aud_op_id, aud_req_hash, aud_rev = auds[0]
        if (op_id, req_hash, rev) != (aud_op_id, aud_req_hash, aud_rev):
            raise CadeiaInvalida("inicio_operacao: divergencia entre operacao e auditoria")
        return op_id, req_hash, rev, resultado

    def consultar_inicio_operacao(self) -> tuple[str, str, int, str] | None:
        """Lê a operação única de início da operação conferindo cadeia de auditoria e correspondência de hash."""
        con = self._con
        if con.in_transaction:
            return self._consultar_inicio_operacao_con(con)
        con.execute("BEGIN")
        try:
            return self._consultar_inicio_operacao_con(con)
        finally:
            con.execute("COMMIT")

    def carregar_com_operacoes(self, tipos) -> tuple[Estado, tuple[tuple[str, str, int, dict], ...]]:
        """Estado e operações registradas dos ``tipos`` dados, no MESMO instantâneo de leitura (FIN-05B, R2).

        Cada operação devolvida é ``(operation_id, tipo, revisao, resultado)``, na ordem de gravação. A correspondência entre
        auditoria e ``operacao_registrada`` é conferida em TODAS as linhas, nos dois sentidos (ver
        ``carregar_com_procedencia``); o filtro por tipo só vale para o que é devolvido. Somente leitura."""
        estado, ops, _ = self.carregar_com_procedencia(tipos, ())
        return estado, ops

    def carregar_com_procedencia(self, tipos, tabelas) -> tuple[Estado, tuple[tuple[str, str, int, dict], ...],
                                                                 dict[str, tuple[tuple[str, str], ...]]]:
        """Como ``carregar_com_operacoes`` e, para cada tabela de ``tabelas``, a operação que inseriu cada linha (FIN-05B-R2).

        Tudo no MESMO instantâneo: meta, Ledger, cadeia recalculada, todas as linhas de auditoria e de ``operacao_registrada``.
        Correspondência bidirecional exata, sem filtro que esconda divergência (falha fechado com ``CadeiaInvalida``):

        * cada ``operacao_registrada`` tem exatamente um elo com os mesmos operation_id, tipo, request_hash e revisão;
        * cada elo com operation_id tem exatamente uma ``operacao_registrada``; elo sem operation_id só é ``criacao`` ou
          ``restauracao`` (os únicos gravados assim);
        * procedência: o elo de cada operação traz ``detalhe["inseridos"]`` (contagem por tabela, formato desde o início da
          V2); acumulado na ordem da cadeia, ele diz qual operação inseriu cada linha (as tabelas só aceitam acréscimo ao fim).
          A soma tem de bater com o número de linhas do Ledger.

        A procedência é ``{tabela: ((operation_id, tipo), ...)}`` na ordem das linhas. Somente leitura."""
        tipos = tuple(sorted(set(tipos)))
        if not tipos or any(not isinstance(t, str) for t in tipos):
            raise RepositorioError("carregar_com_operacoes: tipos obrigatorios")
        tabelas = tuple(tabelas)
        if any(t not in POR_NOME for t in tabelas):
            raise RepositorioError("carregar_com_procedencia: tabela desconhecida")
        con = self._con
        con.execute("BEGIN")
        try:
            inst, corte, rev, ger, cab = con.execute(
                "SELECT installation_id, data_corte, revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
            ledger = carregar_ledger(con, corte)
            verificar_cadeia(con)
            ops = con.execute("SELECT operation_id, tipo, request_hash, revisao, resultado FROM operacao_registrada "
                              "ORDER BY seq").fetchall()
            elos = con.execute("SELECT operation_id, tipo, request_hash, revisao, detalhe FROM auditoria "
                               "ORDER BY seq").fetchall()
            _verificar_migracoes_esquema(con)
        finally:
            con.execute("COMMIT")
        por_op: dict[str, tuple] = {}
        for op_id, tipo, rh, revisao, detalhe in elos:
            if op_id is None:
                if tipo not in _TIPOS_SEM_OPERACAO or rh is not None:
                    raise CadeiaInvalida("elo de auditoria sem operacao registrada")
                continue
            if op_id in por_op:
                raise CadeiaInvalida("elo de auditoria duplicado para a mesma operacao")
            por_op[op_id] = (tipo, rh, revisao, detalhe)
        if len(por_op) != len(ops):
            raise CadeiaInvalida("auditoria e operacoes registradas nao correspondem")
        saida, contagem = [], {t: [] for t in tabelas}
        vistos = set()
        for op_id, tipo, rh, revisao, resultado in ops:
            elo = por_op.get(op_id)
            if elo is None or elo[:3] != (tipo, rh, revisao) or op_id in vistos:
                raise CadeiaInvalida("operacao registrada sem elo correspondente na auditoria")
            vistos.add(op_id)
            try:
                dados = json.loads(resultado)
            except (TypeError, ValueError) as exc:
                raise CadeiaInvalida("operacao registrada com resultado ilegivel") from exc
            if not isinstance(dados, dict):
                raise CadeiaInvalida("operacao registrada com resultado ilegivel")
            if tipo in tipos:
                saida.append((op_id, tipo, revisao, dados))
        # procedência na ordem da cadeia (a ordem de ``auditoria.seq`` é a das revisões, conferida por verificar_cadeia)
        for op_id, tipo, _rh, _rev, detalhe in elos:
            if op_id is None:
                continue
            inseridos = _inseridos(detalhe)
            for t in tabelas:
                contagem[t].extend([(op_id, tipo)] * inseridos.get(t, 0))
        for t in tabelas:
            if len(contagem[t]) != len(getattr(ledger, POR_NOME[t].grupo)):
                raise CadeiaInvalida("linhas do Ledger sem procedencia correspondente na auditoria")
        return (Estado(ledger, rev, ger, cab, inst), tuple(saida),
                {t: tuple(v) for t, v in contagem.items()})

    def verificar_integridade(self) -> dict:
        con = self._con
        con.execute("BEGIN")
        try:
            integ = [r[0] for r in con.execute("PRAGMA integrity_check")]
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            elos = verificar_cadeia(con)
            inst, corte, rev, ger, cab = con.execute(
                "SELECT installation_id,data_corte,revisao,geracao,cabeca_cadeia FROM meta WHERE id=1").fetchone()
            est = Estado(carregar_ledger(con, corte), rev, ger, cab, inst)
            _verificar_migracoes_esquema(con)
            domain.validate_ledger(est.ledger)
        finally:
            con.execute("ROLLBACK")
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
        if tipo in TIPOS_SISTEMA:
            raise RepositorioError("tipo de operacao reservado ao sistema")
        if len(request_hash) != 64:
            raise RepositorioError("request_hash invalido")
        if (esperado_revisao is None) != (esperado_cabeca is None):
            raise RepositorioError("esperado_revisao e esperado_cabeca devem vir juntos")
        if esperado_revisao is not None and (type(esperado_revisao) is not int or esperado_revisao < 0
                                             or not isinstance(esperado_cabeca, str)
                                             or not _CABECA.fullmatch(esperado_cabeca)):
            raise RepositorioError("precondicao invalida: revisao inteira nao negativa e cabeca de 64 hex minusculos")
        if tipo == TIPO_LIBERACAO and esperado_revisao is None:
            raise RepositorioError("liberacao exige esperado_revisao e esperado_cabeca")
        con = self._con
        con.execute("BEGIN IMMEDIATE")
        try:
            self._gancho("apos_begin")
            ja = con.execute("SELECT tipo, request_hash, revisao, resultado FROM operacao_registrada WHERE operation_id = ?",
                             (operation_id,)).fetchone()
            if ja is not None:
                if ja[0] in TIPOS_SISTEMA:
                    raise RepositorioError("replay de operacao reservada ao sistema")
                if ja[1] != request_hash:
                    raise IdempotenciaConflito("operation_id ja usado com outro pedido")
                con.execute("ROLLBACK")
                return Resultado(operation_id, True, ja[2], json.loads(ja[3]))
            # Ordem: replay (acima), id descartado, pendência. UMA leitura de todos os eventos, pela regra semântica única
            # (analisar_evento_restauracao), nesta transação: sem cache, sem janela, sem erro bruto do SQLite.
            pendente, _, descartados = resumo_recuperacao(con)
            if operation_id in descartados:
                raise OperacaoDescartada("operation_id descartado por uma restauracao: nao pode ser reutilizado")
            if pendente and tipo not in TIPOS_CADASTRAIS:
                raise HistoriaPendente("historia indeterminada pendente: operacao financeira bloqueada ate a liberacao")
            if tipo == TIPO_LIBERACAO and not pendente:
                raise SemPendencia("nao ha pendencia de historia a liberar")
            inst, corte, rev, ger, cab = con.execute(
                "SELECT installation_id, data_corte, revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
            if esperado_revisao is not None and (esperado_revisao != rev or esperado_cabeca != cab):
                raise RevisaoDesatualizada("revisao ou cabeca mudou desde a leitura")
            if tipo == TIPO_INICIO_OPERACAO:
                ja_inicio = con.execute(
                    "SELECT COUNT(*) FROM operacao_registrada WHERE tipo = ?",
                    (TIPO_INICIO_OPERACAO,),
                ).fetchone()[0]
                if ja_inicio > 0:
                    raise domain.ValidationError("inicio_operacao: ja configurada")
            antigo = carregar_ledger(con, corte)
            novo, dados = transformar(antigo)
            if tipo == TIPO_LIBERACAO and novo != antigo:
                raise RepositorioError("a liberacao nao pode alterar o Ledger")
            if tipo == TIPO_INICIO_OPERACAO and novo != antigo:
                raise RepositorioError("configurar_inicio_operacao nao pode alterar o Ledger")
            domain.validate_ledger(novo)
            inserir, atualizar = diferencas(antigo, novo)
            if pendente and tipo in TIPOS_CADASTRAIS and (set(inserir) | set(atualizar)) - TABELAS_CADASTRAIS:
                # Antes de qualquer gravação: nada de Ledger, auditoria, revisão ou operation_id consumido.
                raise HistoriaPendente("historia indeterminada pendente: operacao cadastral nao pode alterar dados "
                                       "financeiros")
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
