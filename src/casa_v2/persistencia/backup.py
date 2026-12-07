"""Backup consistente, verificação e restauração do banco da V2.

Backup: ``VACUUM INTO`` (cópia transacionalmente consistente, mesmo com o banco em uso), convertida para um único
arquivo (journal_mode=DELETE), verificada por completo e só então publicada junto com um manifesto. O manifesto é a
última coisa gravada: backup sem manifesto não vale.

Restauração: nunca apaga. O banco substituído é copiado e verificado (tamanho e SHA-256) para ``anteriores/`` antes da
troca; os auxiliares dele (-wal, -shm, -journal) são movidos para lá. O candidato é montado ao lado do destino e
validado por completo antes de um único ``os.replace``. Restaurar algo diferente do estado conhecido exige
``autorizado=True`` e fica registrado na auditoria (com o estado descartado), o que permite à testemunha reconhecer a
troca como legítima. Não há garantia de atomicidade do ``os.replace`` no NTFS nem de durabilidade em queda de energia
(docs/GARANTIAS.md).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from ..dominio import domain
from . import testemunha
from .identificacao import ESQUEMA_1, identificar
from .canonico import digest_ledger
from .repositorio import (
    CadeiaInvalida, EsquemaInvalido, RepositorioError, RepositorioSqlite, _acrescentar_auditoria, _conectar, _conferir_cabecalho,
    agora_utc, ler_estado, resumo_recuperacao, verificar_cadeia,
)


class BackupInvalido(RepositorioError):
    pass


#: Texto fixo (não ecoa nome nem caminho) mostrado ao operador e levado em exceções. FIN-06A, passo 4 (D14/D15).
MENSAGEM_BACKUP_VERSAO_ANTERIOR = (
    "Esta cópia foi feita pela versão anterior do sistema (formato antigo) e não pode ser restaurada nesta versão. "
    "Não apague nem mova a cópia: ela é o ponto de retorno de antes da atualização. Para voltar a ela, procure o suporte "
    "técnico e siga o procedimento manual de retorno; os lançamentos feitos depois da atualização não estariam nela.")


class BackupVersaoAnterior(BackupInvalido):
    """Par de backup íntegro (tamanho e SHA-256 conferem) do esquema 1: reconhecido, mas incompatível com a restauração."""


class RestauracaoNaoAutorizada(RepositorioError):
    pass


class HistoriaIndeterminadaNaoAceita(RestauracaoNaoAutorizada):
    """A história do destino é indeterminada e a restauração não trouxe ``aceita_historia_indeterminada=True``. Nada foi
    copiado nem substituído. ``motivos`` lista por que a história é indeterminada."""

    def __init__(self, motivos):
        super().__init__("historia do destino indeterminada: exige aceita_historia_indeterminada=True alem de "
                         "autorizado=True (motivos: " + ", ".join(motivos) + ")")
        self.motivos = list(motivos)


@dataclass(frozen=True)
class Manifesto:
    arquivo: str
    sha256: str
    tamanho: int
    installation_id: str
    geracao: int
    revisao: int
    cabeca: str
    digest_ledger: str
    criado_em: str


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def _fsync(path: Path) -> None:
    with open(path, "rb+") as f:
        os.fsync(f.fileno())


def _inspecionar(path: Path):
    """Verificação completa de um arquivo de banco. Levanta BackupInvalido; devolve (estado, digest)."""
    try:
        con = _conectar(path, somente_leitura=True)
    except sqlite3.Error as exc:
        raise BackupInvalido("nao abre como SQLite") from exc
    try:
        try:
            _conferir_cabecalho(con)
            integ = [r[0] for r in con.execute("PRAGMA integrity_check")]
            if integ != ["ok"]:
                raise BackupInvalido("integrity_check falhou")
            if con.execute("PRAGMA foreign_key_check").fetchall():
                raise BackupInvalido("foreign_key_check falhou")
            estado = ler_estado(con)
            verificar_cadeia(con)
            domain.validate_ledger(estado.ledger)
        except BackupInvalido:
            raise
        except (RepositorioError, sqlite3.Error, domain.ValidationError, ValueError) as exc:
            raise BackupInvalido(f"verificacao falhou: {type(exc).__name__}") from exc
        return estado, digest_ledger(estado.ledger)
    finally:
        con.close()


def _gravar_manifesto(caminho: Path, m: Manifesto) -> None:
    tmp = caminho.with_name(caminho.name + ".tmp")
    corpo = dict(m.__dict__)
    corpo["selo"] = hashlib.sha256(json.dumps(m.__dict__, sort_keys=True).encode()).hexdigest()
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(corpo, sort_keys=True, indent=1))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, caminho)


def _ler_manifesto(caminho: Path) -> Manifesto:
    try:
        corpo = json.loads(Path(caminho).read_text(encoding="utf-8"))
        selo = corpo.pop("selo")
        m = Manifesto(**corpo)
        if hashlib.sha256(json.dumps(m.__dict__, sort_keys=True).encode()).hexdigest() != selo:
            raise ValueError
        return m
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BackupInvalido("manifesto ausente ou corrompido") from exc


def criar_backup(repo: RepositorioSqlite, pasta, *, relogio=agora_utc) -> Path:
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    tmp = pasta / f".backup-{os.getpid()}-{time.monotonic_ns()}.sqlite.tmp"
    leitor = _conectar(repo.caminho)
    try:
        leitor.execute("VACUUM INTO ?", (str(tmp),))
    finally:
        leitor.close()
    try:
        c = sqlite3.connect(str(tmp), isolation_level=None)
        try:
            c.execute("PRAGMA journal_mode = DELETE")
        finally:
            c.close()
        estado, digest = _inspecionar(tmp)
        _fsync(tmp)
        # A cabeça distingue estados divergentes que repetem (geração, revisão). Backups no formato anterior (sem a
        # cabeça no nome) continuam válidos: quem manda é o ``arquivo`` do manifesto.
        nome = f"backup-g{estado.geracao:03d}-r{estado.revisao:08d}-{estado.cabeca[:12]}.sqlite"
        final = pasta / nome
        if final.exists() or final.with_suffix(".json").exists():
            raise RepositorioError("backup com esse estado ja existe: nunca sobrescrever")
        m = Manifesto(nome, _sha256(tmp), tmp.stat().st_size, estado.installation_id, estado.geracao,
                      estado.revisao, estado.cabeca, digest, relogio())
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    manifesto = final.with_suffix(".json")
    _gravar_manifesto(manifesto, m)
    return manifesto


def verificar_backup(manifesto) -> Manifesto:
    manifesto = Path(manifesto)
    m = _ler_manifesto(manifesto)
    arquivo = manifesto.with_name(m.arquivo)
    if not arquivo.is_file():
        raise BackupInvalido("arquivo do backup ausente")
    if arquivo.stat().st_size != m.tamanho or _sha256(arquivo) != m.sha256:
        raise BackupInvalido("sha256 ou tamanho nao confere")
    try:
        estado, digest = _inspecionar(arquivo)
    except BackupInvalido as exc:
        # Só um par íntegro (tamanho e SHA-256 conferem) cuja verificação falhou POR ESQUEMA incompatível e cujo cabeçalho
        # declara o esquema 1 é "versão anterior"; qualquer outra falha segue como backup inválido comum.
        if isinstance(exc.__cause__, EsquemaInvalido) and identificar(arquivo).classe == ESQUEMA_1:
            raise BackupVersaoAnterior(MENSAGEM_BACKUP_VERSAO_ANTERIOR) from exc
        raise
    if (estado.installation_id, estado.geracao, estado.revisao, estado.cabeca, digest) != (
            m.installation_id, m.geracao, m.revisao, m.cabeca, m.digest_ledger):
        raise BackupInvalido("conteudo diverge do manifesto")
    return m


class DestinoEmUso(RepositorioError):
    """Outro processo ou conexão usa o destino, ou o arquivo está preso: nada foi substituído."""


class WalPendente(RepositorioError):
    """O destino tem WAL com dados que não puderam ser consolidados com segurança: nada foi substituído."""


class DestinoNaoVerificavel(RepositorioError):
    """Não foi possível verificar o destino por um erro que NÃO indica corrupção (I/O, permissão, abertura, erro sem
    código confiável): a restauração é recusada, nunca presumida como 'banco ilegível'. ``__cause__`` guarda o erro."""


class AuxiliaresNaoRestaurados(RepositorioError):
    """A restauração falhou depois de mover auxiliares do destino e não conseguiu devolver todos ao lugar. Nada foi
    apagado: eles estão em ``anteriores/`` (nomes em ``preservados``). ``__cause__`` guarda a falha original."""

    def __init__(self, preservados):
        super().__init__("restauracao interrompida: auxiliares do destino nao voltaram ao lugar; estao em anteriores/")
        self.preservados = list(preservados)


_TENTATIVAS_SUBSTITUICAO = 3
_ESPERA_SUBSTITUICAO_S = 0.1
_SUFIXOS_AUXILIARES = ("-wal", "-shm", "-journal")
_SQLITE_ERROR, _SQLITE_BUSY, _SQLITE_LOCKED, _SQLITE_CORRUPT, _SQLITE_NOTADB = 1, 5, 6, 11, 26
_ASSINATURA_SQLITE = b"SQLite format 3\x00"


def _codigo_primario(exc: BaseException):
    """Código primário do SQLite (os 8 bits baixos do código estendido), ou None se não houver código confiável."""
    codigo = getattr(exc, "sqlite_errorcode", None)
    return codigo & 0xFF if type(codigo) is int else None


def _e_corrupcao(exc: sqlite3.Error) -> bool:
    """True só para SQLITE_NOTADB e SQLITE_CORRUPT (o arquivo é ilegível). BUSY e LOCKED levantam DestinoEmUso; qualquer
    outro erro, inclusive sem código, levanta DestinoNaoVerificavel. A causa é preservada; a mensagem leva só o tipo e o
    código, nunca o texto do SQLite."""
    codigo = _codigo_primario(exc)
    if codigo in (_SQLITE_NOTADB, _SQLITE_CORRUPT):
        return True
    if codigo in (_SQLITE_BUSY, _SQLITE_LOCKED):
        raise DestinoEmUso("banco de destino em uso") from exc
    raise DestinoNaoVerificavel(
        f"nao foi possivel verificar o banco de destino ({type(exc).__name__}, codigo SQLite {codigo})") from exc


def _auxiliares(arquivo: Path) -> list[Path]:
    return [arquivo.with_name(arquivo.name + s) for s in _SUFIXOS_AUXILIARES]


def _limpar_candidato(candidato: Path) -> None:
    """Remove o candidato e os auxiliares dele. São arquivos temporários da própria restauração, nunca o banco."""
    for arq in (candidato, *_auxiliares(candidato)):
        arq.unlink(missing_ok=True)


def _consolidar_destino(destino: Path) -> bool:
    """Confere o uso do destino e consolida o WAL. True: abriu como SQLite, passou no ``integrity_check`` e ficou sem WAL
    pendente. False: é ilegível (sem a assinatura do formato, reprovado no ``integrity_check`` somente leitura, ou
    SQLITE_NOTADB/SQLITE_CORRUPT). Levanta DestinoEmUso, WalPendente ou DestinoNaoVerificavel.

    O banco reprovado na pré-verificação (ou sem a assinatura) NUNCA chega ao checkpoint: este reescreveria o arquivo
    principal com as páginas do WAL e o SQLite removeria o -wal e o -shm ao fechar, destruindo o par bruto que serve ao
    diagnóstico (medido). Um erro de corrupção que só apareça depois da pré-verificação ainda devolve False. A verificação de
    integridade é somente leitura: não altera o arquivo principal nem o -wal; só pode regravar o -shm, que é um índice
    volátil do WAL. Só um banco íntegro recebe o checkpoint, que consolida o WAL no arquivo principal (e este muda)."""
    # Abrir com o SQLite um arquivo que não é banco faria o próprio SQLite apagar o -wal e o -shm ao fechar. Só abre
    # quem tem a assinatura do formato.
    try:
        with open(destino, "rb") as f:
            assinatura = f.read(len(_ASSINATURA_SQLITE))
    except PermissionError as exc:
        raise DestinoEmUso("banco de destino nao pode ser lido: preso por outro processo?") from exc
    except OSError as exc:
        raise DestinoNaoVerificavel("nao foi possivel ler o banco de destino") from exc
    if assinatura != _ASSINATURA_SQLITE:
        return False

    # Pré-verificação somente leitura: decide, sem tocar no arquivo principal nem no WAL, se o banco é íntegro.
    try:
        leitura = sqlite3.connect(f"{destino.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=0.2)
    except sqlite3.Error as exc:
        if _e_corrupcao(exc):
            return False
    else:
        try:
            try:
                resultado = [linha[0] for linha in leitura.execute("PRAGMA integrity_check")]
            except sqlite3.Error as exc:
                if _e_corrupcao(exc):
                    return False
                resultado = []
        finally:
            leitura.close()
        if resultado != ["ok"]:
            return False

    try:
        con = sqlite3.connect(str(destino), isolation_level=None, timeout=0.2)
    except sqlite3.Error as exc:
        if _e_corrupcao(exc):
            return False
    else:
        try:
            try:
                if con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                    raise DestinoEmUso("banco de destino em uso: o checkpoint do WAL nao concluiu")
                con.execute("BEGIN EXCLUSIVE")            # falha se outro processo estiver usando
                con.execute("ROLLBACK")
            except sqlite3.Error as exc:
                if _e_corrupcao(exc):
                    return False
        finally:
            con.close()
    _conferir_sem_wal(destino, "banco de destino com WAL pendente que nao foi consolidado")
    return True


def _conferir_sem_wal(destino: Path, mensagem: str) -> None:
    wal = destino.with_name(destino.name + "-wal")
    if wal.exists() and wal.stat().st_size > 0:
        raise WalPendente(mensagem)


def _ler_destino(destino: Path):
    """Estado do destino como banco da V2, ou None se o CONTEÚDO não for de um banco da V2 legível (esquema ausente ou
    inesperado, dado inválido, corrupção). Erro de ambiente, travamento ou erro desconhecido não viram 'não é V2':
    levantam DestinoEmUso, DestinoNaoVerificavel ou propagam."""
    try:
        con = _conectar(destino, somente_leitura=True)
        try:
            return ler_estado(con)
        finally:
            con.close()
    except sqlite3.Error as exc:
        if _codigo_primario(exc) in (_SQLITE_ERROR, _SQLITE_CORRUPT, _SQLITE_NOTADB):   # sem tabela, ou ilegivel
            return None
        _e_corrupcao(exc)                              # BUSY/LOCKED -> DestinoEmUso; demais -> DestinoNaoVerificavel
        return None
    except (RepositorioError, ValueError, KeyError, TypeError, ArithmeticError):
        return None                                    # conteudo que nao e de um banco da V2 (ValidationError e ValueError)


def _copiar_verificado(origem: Path, final: Path) -> str:
    """Copia ``origem`` para ``final`` sem sobrescrever: grava num arquivo parcial, sincroniza, confere tamanho e SHA-256
    contra a origem e só então publica com o nome final. Devolve o SHA-256."""
    parcial = final.with_name(final.name + ".parcial")
    parcial.unlink(missing_ok=True)
    try:
        shutil.copyfile(origem, parcial)
        _fsync(parcial)
        sha = _sha256(origem)
        if parcial.stat().st_size != origem.stat().st_size or _sha256(parcial) != sha:
            raise RepositorioError("a copia do banco anterior nao confere com o original")
        if final.exists():
            raise RepositorioError("copia anterior ja existe: nunca sobrescrever")
        os.replace(parcial, final)
    except BaseException:
        parcial.unlink(missing_ok=True)
        raise
    return sha


def _preservar_auxiliares(destino: Path, pasta: Path, marca: str) -> list[tuple[Path, Path]]:
    """Move (nunca apaga) os auxiliares do destino para ``anteriores/``: um -wal ou -journal antigo ao lado de um banco
    novo seria aplicado a ele. Devolve (origem, destino) para poder desfazer se a troca falhar. Se um movimento falha,
    desfaz os anteriores; se a reversão também falha, levanta AuxiliaresNaoRestaurados (nunca a esconde)."""
    movidos: list[tuple[Path, Path]] = []
    try:
        for aux in _auxiliares(destino):
            if aux.exists():
                alvo = pasta / f"{marca}-{destino.name}{aux.name[len(destino.name):]}"
                os.replace(aux, alvo)
                movidos.append((alvo, aux))
    except OSError as exc:
        falhas = _desfazer_movimentos(movidos)
        if falhas:
            raise AuxiliaresNaoRestaurados(falhas) from exc
        raise DestinoEmUso("auxiliar do banco de destino preso por outro processo") from exc
    return movidos


def _desfazer_movimentos(movidos: list[tuple[Path, Path]]) -> list[str]:
    """Devolve cada auxiliar ao lugar. Devolve os nomes (em ``anteriores/``) dos que NÃO voltaram: a lista vazia é a
    única que significa 'revertido'."""
    nao_voltaram: list[str] = []
    for alvo, original in reversed(movidos):
        try:
            os.replace(alvo, original)
        except OSError:                                # fica preservado em anteriores/
            nao_voltaram.append(alvo.name)
    return nao_voltaram


def _substituir(candidato: Path, destino: Path) -> None:
    """Uma única troca de arquivo. Arquivo preso (PermissionError) é tentado poucas vezes: falhar não muda nada."""
    for tentativa in range(_TENTATIVAS_SUBSTITUICAO):
        try:
            os.replace(candidato, destino)
            return
        except PermissionError as exc:
            if tentativa == _TENTATIVAS_SUBSTITUICAO - 1:
                raise DestinoEmUso("banco de destino preso por outro processo: a troca nao foi feita") from exc
            time.sleep(_ESPERA_SUBSTITUICAO_S)


@dataclass(frozen=True)
class Conhecimento:
    ops: frozenset              # operation_ids registrados no banco
    descartados: frozenset      # ids descartados por restaurações anteriores (união dos eventos)
    incertezas: frozenset       # (geracao, motivo) de restaurações anteriores
    pendente: bool
    parcial: bool               # algo não pôde ser lido: o conhecimento pode estar incompleto


def _so_erro_de_conteudo(exc: sqlite3.Error) -> None:
    """Erro de conteúdo (esquema ausente, corrupção) deixa o conhecimento parcial; erro de ambiente propaga."""
    if _codigo_primario(exc) not in (_SQLITE_ERROR, _SQLITE_CORRUPT, _SQLITE_NOTADB):
        _e_corrupcao(exc)                              # BUSY/LOCKED -> DestinoEmUso; demais -> DestinoNaoVerificavel


def _conhecimento_historico(con: sqlite3.Connection) -> Conhecimento:
    """O que o banco sabe da sua própria história: ids registrados, ids descartados, incertezas e pendência. Leitura
    tolerante: o que não puder ser lido por conteúdo inválido marca o resultado como parcial."""
    ops, pendente, incertezas, descartados, parcial = frozenset(), False, frozenset(), frozenset(), False
    try:
        ops = frozenset(linha[0] for linha in con.execute("SELECT operation_id FROM operacao_registrada"))
    except sqlite3.Error as exc:
        _so_erro_de_conteudo(exc)
        parcial = True
    try:
        pendente, incertezas, descartados = resumo_recuperacao(con)
    except sqlite3.Error as exc:
        _so_erro_de_conteudo(exc)
        parcial = True
    except CadeiaInvalida:
        parcial = True
    return Conhecimento(ops, descartados, incertezas, pendente, parcial)


def _analisar_historia_do_destino(destino: Path, *, existe: bool, abre: bool, lido, marco, testemunha_corrompida: bool):
    """(motivos, conhecimento do destino). ``motivos`` vazio: a história do que será descartado é conhecida. Qualquer
    motivo a torna INDETERMINADA: destino ilegível ou que não é da V2, cadeia ou Ledger inválidos, destino ausente com
    testemunha (válida ou corrompida: testemunha corrompida não é instalação nova), destino atrás da testemunha ou
    testemunha de outra instalação. Só 'sem destino e sem arquivo de testemunha' é instalação nova."""
    motivos: list[str] = []
    conhecimento = None
    if existe:
        if not abre:
            motivos.append("destino_ilegivel")
        elif lido is None:
            motivos.append("destino_nao_v2")
        else:
            try:
                _inspecionar(destino)                  # integrity_check, chave estrangeira, cadeia e Ledger
            except BackupInvalido:
                motivos.append("destino_invalido")
            con = _conectar(destino, somente_leitura=True)
            try:
                conhecimento = _conhecimento_historico(con)
            finally:
                con.close()
            if conhecimento.parcial and "destino_invalido" not in motivos:
                motivos.append("destino_invalido")
            if marco is not None:
                if marco.installation_id != lido.installation_id:
                    motivos.append("testemunha_de_outra_instalacao")
                elif (marco.geracao, marco.revisao) > (lido.geracao, lido.revisao):
                    motivos.append("destino_atras_da_testemunha")
    elif marco is not None:
        motivos.append("destino_ausente_com_testemunha")
    elif testemunha_corrompida:
        motivos.append("testemunha_corrompida_sem_banco")
    return motivos, conhecimento


_GERACAO_MAX = 2 ** 31 - 1


def _proxima_geracao(*conhecidas) -> int:
    """Maior geração conhecida e confiável, mais um. Valor ausente, não inteiro, booleano ou fora de [1, 2**31-1] é
    ignorado: não vira ponto de partida da numeração."""
    validas = [g for g in conhecidas if type(g) is int and 1 <= g <= _GERACAO_MAX]
    if not validas:
        raise RepositorioError("nenhuma geracao confiavel para numerar a restauracao")
    return max(validas) + 1


def restaurar_backup(manifesto, destino, *, autorizado: bool = False, aceita_historia_indeterminada: bool = False,
                     relogio=agora_utc, ganchos=None):
    """Restaura ``manifesto`` em ``destino`` (que não pode estar aberto por outro processo). Devolve o novo estado.

    História (B0.3): o evento de restauração grava, cumulativamente, os ``operation_id`` confirmados no destino e ausentes
    do backup (nunca mais reutilizáveis), as incertezas e a pendência. Se a história do destino é INDETERMINADA (destino
    ilegível, cadeia inválida, destino ausente com testemunha, testemunha corrompida sem banco...), a restauração exige
    ``autorizado=True`` E ``aceita_historia_indeterminada=True`` (senão ``HistoriaIndeterminadaNaoAceita``, antes de
    copiar ou substituir qualquer coisa) e deixa o banco com pendência: operações financeiras bloqueadas até a liberação.

    Ordem: verifica o backup; confere uso e WAL do destino; exige autorização; preserva uma cópia verificada do banco
    anterior em ``anteriores/``; monta e VALIDA o candidato ao lado do destino; confere que o destino não mudou; faz a
    troca (um único ``os.replace``); grava a testemunha. Qualquer falha antes da troca mantém o destino com o mesmo
    estado lógico: para um banco legível o checkpoint pode ter consolidado o WAL no arquivo principal, então os bytes
    dele podem diferir dos de antes; um banco ilegível não passa por checkpoint e é preservado como estava (principal e
    WAL; o -shm é índice volátil e pode ser regravado pela leitura). ``ganchos`` (``nome -> None``) existe só para os
    testes injetarem falhas.
    """
    gancho = ganchos or (lambda nome: None)
    destino = Path(destino)
    m = verificar_backup(manifesto)
    origem = Path(manifesto).with_name(m.arquivo)

    descartado = None
    geracao_destino = None                             # só de um destino que abriu e foi lido como banco da V2
    lido = None
    existe = destino.exists()
    abre = bool(existe and _consolidar_destino(destino))
    # O estado do destino que será analisado (história, ids, testemunha) é o deste SHA-256. A cópia anterior tem de ter
    # o mesmo: se o destino mudar entre a análise e a cópia, a restauração aborta em vez de descartar ids que a análise
    # não viu.
    sha_inicial = _sha256(destino) if existe else None
    if abre:
        lido = _ler_destino(destino)
        if lido is not None:
            descartado = {"installation_id": lido.installation_id, "geracao": lido.geracao, "revisao": lido.revisao,
                          "cabeca": lido.cabeca}
            geracao_destino = lido.geracao
    testemunha_corrompida = False
    try:
        marco = testemunha.ler(destino)
    except testemunha.TestemunhaInvalida:
        marco = None
        testemunha_corrompida = True
    if descartado is None and marco is not None:
        descartado = {"installation_id": marco.installation_id, "geracao": marco.geracao, "revisao": marco.revisao,
                      "cabeca": marco.cabeca}

    mesmo = descartado is not None and (descartado["installation_id"], descartado["geracao"],
                                        descartado["revisao"], descartado["cabeca"]) == (
        m.installation_id, m.geracao, m.revisao, m.cabeca)
    if (existe or marco is not None) and not mesmo and not autorizado:
        raise RestauracaoNaoAutorizada("restaurar estado diferente do atual exige autorizacao explicita")
    motivos, conhecimento_destino = _analisar_historia_do_destino(
        destino, existe=existe, abre=abre, lido=lido, marco=marco, testemunha_corrompida=testemunha_corrompida)
    if motivos and not autorizado:
        raise RestauracaoNaoAutorizada("historia do destino indeterminada: exige autorizacao explicita")
    if motivos and not aceita_historia_indeterminada:
        raise HistoriaIndeterminadaNaoAceita(motivos)
    gancho("destino_verificado")

    # Cópia verificada do banco anterior: o destino só é substituído depois que ela existe e confere.
    pasta = destino.parent / "anteriores"
    estado_txt = f"g{lido.geracao}-r{lido.revisao}" if lido is not None else "ilegivel"
    marca = f"{time.time_ns()}-{estado_txt}"
    sha_copia = None
    if existe or any(a.exists() for a in _auxiliares(destino)):
        pasta.mkdir(exist_ok=True)
    if existe:
        copia = pasta / f"{marca}-{destino.name}"
        sha_copia = _copiar_verificado(destino, copia)      # tamanho e SHA-256 iguais aos do original
        if sha_copia != sha_inicial:
            raise RepositorioError("o destino mudou entre a analise da historia e a copia: nada foi substituido")
        if abre:                                           # escrita que ficou so no WAL nao muda o SHA do principal
            _conferir_sem_wal(destino, "o destino recebeu escrita depois da analise da historia (WAL com dados): "
                                       "nada foi substituido")
    gancho("copia_anterior_feita")

    candidato = destino.with_name(destino.name + ".restauracao.tmp")
    try:
        _limpar_candidato(candidato)                   # sobras de uma tentativa interrompida
        shutil.copyfile(origem, candidato)
        con = sqlite3.connect(str(candidato), isolation_level=None)
        try:
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("BEGIN IMMEDIATE")
            try:
                rev, ger, cab = con.execute(
                    "SELECT revisao, geracao, cabeca_cadeia FROM meta WHERE id = 1").fetchone()
                nova_rev = rev + 1
                # A geração nunca repete nem regride: parte do maior valor confiável entre o backup, o destino lido e
                # a testemunha válida. Destino ilegível ou testemunha inválida não entram como valor confiável.
                nova_ger = _proxima_geracao(ger, geracao_destino, marco.geracao if marco is not None else None)
                # Histórico cumulativo: o que o destino registrou e o backup não tem fica descartado para sempre.
                do_backup = _conhecimento_historico(con)
                if do_backup.parcial:
                    raise BackupInvalido("historia do backup ilegivel")
                do_destino = conhecimento_destino
                descartados = sorted(((do_destino.ops | do_destino.descartados) if do_destino else frozenset())
                                     - do_backup.ops - do_backup.descartados)
                incertezas = set(do_destino.incertezas) if do_destino else set()
                incertezas |= {(nova_ger, motivo) for motivo in motivos}
                pendente = bool(motivos) or bool(do_destino and do_destino.pendente) or do_backup.pendente
                detalhe = json.dumps({"backup": {"geracao": m.geracao, "revisao": m.revisao, "cabeca": m.cabeca},
                                      "descartado": descartado, "autorizado": bool(autorizado),
                                      "descartados": descartados, "historia_completa": not motivos,
                                      "aceita_historia_indeterminada": bool(aceita_historia_indeterminada),
                                      "pendente": pendente,
                                      "incertezas": [{"geracao": g, "motivo": mt} for g, mt in sorted(incertezas)]},
                                     sort_keys=True)
                h = _acrescentar_auditoria(con, revisao=nova_rev, geracao=nova_ger, tipo="restauracao",
                                           operation_id=None, request_hash=None, detalhe=detalhe,
                                           criado_em=relogio(), anterior=cab)
                con.execute("UPDATE meta SET revisao = ?, geracao = ?, cabeca_cadeia = ? WHERE id = 1",
                            (nova_rev, nova_ger, h))
                gancho("candidato_antes_commit")
                con.execute("COMMIT")
            except BaseException:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                raise
            con.execute("PRAGMA journal_mode = DELETE")
        finally:
            con.close()
        _fsync(candidato)
        gancho("candidato_gravado")

        # O candidato só substitui o destino se for um banco íntegro, com exatamente o estado que montamos.
        estado_c, _ = _inspecionar(candidato)
        if (estado_c.geracao, estado_c.revisao, estado_c.cabeca) != (nova_ger, nova_rev, h):
            raise BackupInvalido("candidato nao confere com o estado montado")
        if any(a.exists() for a in _auxiliares(candidato)):
            raise BackupInvalido("candidato deixou arquivos auxiliares")
        gancho("candidato_validado")

        if sha_copia is not None and _sha256(destino) != sha_copia:
            raise RepositorioError("o destino mudou depois da copia do banco anterior: nada foi substituido")
        if abre:
            _conferir_sem_wal(destino, "o destino recebeu escrita antes da troca (WAL com dados): nada foi substituido")
        gancho("antes_substituir")
        movidos = _preservar_auxiliares(destino, pasta, marca)
        try:
            _substituir(candidato, destino)
        except BaseException as falha:
            nao_voltaram = _desfazer_movimentos(movidos)
            if nao_voltaram:                           # a reversao tambem falhou: informa, preservados em anteriores/
                raise AuxiliaresNaoRestaurados(nao_voltaram) from falha
            raise
    except BaseException:
        _limpar_candidato(candidato)
        raise
    gancho("apos_substituir")
    testemunha.gravar(destino, testemunha.Marco(m.installation_id, nova_ger, nova_rev, h))
    gancho("apos_testemunha")
    with RepositorioSqlite.abrir(destino, relogio=relogio) as repo:
        return repo.carregar()
