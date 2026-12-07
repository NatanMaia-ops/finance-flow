"""Adaptador do backup operacional (M4.1). Sem Flet, sem SQL e sem regra financeira.

Reaproveita integralmente ``persistencia/backup.py``: criar (cópia consistente por conexão própria de leitura, manifesto selado por último),
verificar (SHA-256, tamanho, ``integrity_check``, ``foreign_key_check``, cadeia, ``validate_ledger`` e digest do Ledger) e a
pasta de backups da sessão. Nada aqui copia o arquivo vivo, restaura, apaga ou renomeia backups. Uma cópia só conta como válida
depois de ``verificar_backup`` aprovar o par arquivo + manifesto; o nome ou a data de um arquivo nunca bastam.

As funções são bloqueantes e podem rodar fora da thread da tela: ``criar_backup`` usa só ``repo.caminho`` (abre a sua própria
conexão de leitura) e a listagem só lê arquivos; nenhuma conexão SQLite da sessão é compartilhada.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from ..persistencia import backup as bk
from ..persistencia.repositorio import RepositorioError, RepositorioSqlite, _conectar, agora_utc, ler_estado

PREFIXO = "backup-"
ORIENTACAO_COPIA_EXTERNA = (
    "Guarde também uma cópia fora deste computador (outro disco ou pendrive). Leve sempre os DOIS arquivos de mesmo nome da "
    "cópia: o .sqlite e o .json. Sem o par a cópia não pode ser verificada nem usada. A restauração é feita por um técnico, "
    "fora desta tela."
)


@dataclass(frozen=True)
class ItemBackup:
    arquivo: str            # nome do .sqlite
    manifesto: str          # nome do .json (o par do arquivo)
    criado_em: str          # como está no manifesto
    quando: str             # dd/mm/aaaa HH:MM (hora local) ou o texto do manifesto, se não for uma data ISO
    geracao: int
    revisao: int
    tamanho: int
    cabeca: str = ""        # identidade do estado copiado (junto com instalação, geração e revisão), como no manifesto
    instalacao: str = ""


@dataclass(frozen=True)
class ResumoBackups:
    pasta: str
    ultima_valida: ItemBackup | None
    validas: int
    invalidas: tuple[str, ...]           # nomes de arquivos que NÃO passaram na verificação (ou sem manifesto)
    erro: str | None = None              # a pasta não pôde ser lida
    versao_anterior: tuple[str, ...] = ()  # manifestos de cópias ÍNTEGRAS da versão anterior (esquema 1): não valem, nem são inválidas


@dataclass(frozen=True)
class ResultadoBackup:
    ok: bool
    nivel: str                           # "sucesso", "aviso" ou "erro"
    mensagem: str
    item: ItemBackup | None = None


def _quando(criado_em: str) -> str:
    try:
        return datetime.fromisoformat(criado_em).astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return criado_em


def _item(manifesto: Path, m: bk.Manifesto) -> ItemBackup:
    return ItemBackup(m.arquivo, manifesto.name, m.criado_em, _quando(m.criado_em), m.geracao, m.revisao, m.tamanho,
                      m.cabeca, m.installation_id)


def listar_backups(pasta) -> ResumoBackups:
    """Lê a pasta e verifica CADA par (só leitura). A última cópia válida é a de ``criado_em`` mais recente entre as aprovadas
    pela verificação (desempate por geração e revisão do estado). Pasta inexistente = ainda não há cópias."""
    pasta = Path(pasta)
    try:
        if not pasta.exists():
            return ResumoBackups(str(pasta), None, 0, ())
        if not pasta.is_dir():
            return ResumoBackups(str(pasta), None, 0, (), "O caminho da pasta de backups não é uma pasta.")
        arquivos = sorted(p for p in pasta.iterdir() if p.is_file() and p.name.startswith(PREFIXO))
    except OSError:
        return ResumoBackups(str(pasta), None, 0, (), "Não foi possível ler a pasta de backups (permissão ou disco).")
    manifestos = [p for p in arquivos if p.suffix == ".json"]
    pares = {p.with_suffix(".json").name for p in arquivos if p.suffix == ".sqlite"}
    validas: list[ItemBackup] = []
    invalidas: list[str] = []
    anteriores: list[str] = []
    for m in manifestos:
        try:
            validas.append(_item(m, bk.verificar_backup(m)))
        except bk.BackupVersaoAnterior:
            anteriores.append(m.name)
        except Exception:                      # qualquer falha na verificação = cópia inválida (falha fechada)
            invalidas.append(m.name)
    existentes = {m.name for m in manifestos}
    invalidas += sorted(n[:-5] + ".sqlite" for n in pares - existentes)          # arquivo sem manifesto: não verificável
    ultima = max(validas, key=lambda i: (i.criado_em, i.geracao, i.revisao), default=None)
    return ResumoBackups(str(pasta), ultima, len(validas), tuple(invalidas), versao_anterior=tuple(anteriores))


def _identidade_do_estado_vivo(repo: RepositorioSqlite) -> tuple[str, int, int, str] | None:
    """(instalação, geração, revisão, cabeça) do banco vivo, por conexão própria SOMENTE de leitura (nunca a da sessão).
    ``None`` se não for possível ler: quem chama trata isso como 'não sei', nunca como 'existe cópia válida'."""
    try:
        con = _conectar(Path(repo.caminho), somente_leitura=True)
        try:
            e = ler_estado(con)
        finally:
            con.close()
        return e.installation_id, e.geracao, e.revisao, e.cabeca
    except Exception:
        return None


def _resultado_de_duplicidade(repo: RepositorioSqlite, pasta: Path) -> ResultadoBackup:
    """O mecanismo recusou criar (já existe arquivo para este estado). Só há 'cópia já existente' se ELA passar na verificação e
    tiver a identidade do estado atual; arquivo sem manifesto ou reprovado é cópia incompleta/inválida, jamais promovida."""
    vivo = _identidade_do_estado_vivo(repo)
    valida_igual = False
    if vivo is not None:
        valida_igual = any((i.instalacao, i.geracao, i.revisao, i.cabeca) == vivo for i in _validas(pasta))
    if valida_igual:
        return ResultadoBackup(False, "aviso", "Já existe uma cópia deste mesmo estado dos dados; nada foi criado. "
                               "Faça uma nova cópia depois de novos lançamentos.")
    return ResultadoBackup(False, "erro", "Já existe um arquivo de cópia para este estado dos dados, mas ele está incompleto "
                           "ou inválido (sem manifesto verificável) e NÃO vale como cópia. Nenhuma cópia foi sobrescrita, "
                           "apagada ou reparada e seus dados não foram alterados. Procure o suporte técnico.")


def _validas(pasta: Path) -> list[ItemBackup]:
    """Itens que passam em ``verificar_backup`` (a mesma de ``listar_backups``), com a identidade completa do estado."""
    itens = []
    try:
        manifestos = sorted(p for p in pasta.iterdir() if p.is_file() and p.name.startswith(PREFIXO) and p.suffix == ".json")
    except OSError:
        return itens
    for m in manifestos:
        try:
            itens.append(_item(m, bk.verificar_backup(m)))
        except Exception:
            pass
    return itens


def criar_backup_verificado(repo: RepositorioSqlite, pasta, *, relogio: Callable[[], str] = agora_utc) -> ResultadoBackup:
    """Cria a cópia pelo mecanismo existente e só diz que deu certo depois de ``verificar_backup`` aprovar. Não sobrescreve
    nada, não apaga nada e não altera o livro financeiro (só lê o banco)."""
    pasta = Path(pasta)
    try:
        manifesto = bk.criar_backup(repo, pasta, relogio=relogio)
    except bk.BackupInvalido:
        return ResultadoBackup(False, "erro", "A cópia não passou na conferência interna e não foi gravada. Seus dados não "
                               "foram alterados. Tente de novo e, se repetir, procure o responsável.")
    except RepositorioError as exc:
        if "backup com esse estado ja existe" in str(exc):
            return _resultado_de_duplicidade(repo, pasta)
        return ResultadoBackup(False, "erro", "Não foi possível criar a cópia. Seus dados não foram alterados.")
    except OSError:
        return ResultadoBackup(False, "erro", "Não foi possível gravar na pasta de backups (permissão, disco cheio ou "
                               "pasta indisponível). Seus dados não foram alterados.")
    except Exception:                          # erros do banco e imprevistos: nada é escondido nem dado como sucesso
        return ResultadoBackup(False, "erro", "Não foi possível criar a cópia (banco ocupado ou indisponível). Seus dados "
                               "não foram alterados. Tente de novo.")
    try:
        m = bk.verificar_backup(manifesto)
    except Exception:
        return ResultadoBackup(False, "erro", "A cópia foi criada, mas NÃO passou na verificação. NÃO a use: ela continua na "
                               "pasta, sem ser apagada, marcada como inválida. Seus dados não foram alterados.")
    item = _item(manifesto, m)
    return ResultadoBackup(True, "sucesso", f"Cópia criada e verificada ({item.quando}, revisão {item.revisao}).", item)
