"""FIN-06A, passo 3: atualização do banco do esquema 1 para o 2 na abertura do aplicativo. Sem Flet.

Este módulo decide QUANDO a migração pode ser oferecida e a executa; as transformações em si estão em
``persistencia/migracao_candidata.py`` (candidata) e ``persistencia/migracao_promocao.py`` (promoção atômica sob B4).

Regras (D15, falha fechada):
- a atualização NUNCA é automática: ``executar_atualizacao`` exige ``confirmado=True`` e só trabalha com o aplicativo sem o banco
  aberto (o chamador não pode ter conexão com ele; L1 e L2 do B4 recusam outro processo);
- só é oferecida quando existe, na pasta de backups, um backup do esquema 1 VERIFICADO e IGUAL ao estado atual do banco
  (mesma instalação, geração, revisão, cabeça, digest e hash por tabela, testemunha conferida);
- a decisão não vem do chamador: ``executar_atualizacao`` reavalia tudo e localiza o backup sozinho;
- qualquer dúvida (auxiliares ao lado do banco, backup ausente ou divergente, exclusividade ocupada) recusa sem alterar nada.

Quem olha o banco aqui só lê: ``avaliar_atualizacao`` nunca cria, move, apaga nem grava arquivo.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .inicializacao import CaminhosDados
from .persistencia.backup import BackupInvalido
from .persistencia.identificacao import (APPLICATION_ID_CDL, AUXILIARES_PRESENTES, ESQUEMA_1, CabecalhoInvalido, identificar,
                                         interpretar_cabecalho)
from .persistencia.legado_v1 import verificacao as v1
from .persistencia.migracao_candidata import EstadoIncerto, MigracaoRecusada, migrar_candidata
from .persistencia.migracao_origem import OrigemInvalida, copiar_backup_v1, verificar_origem
from .persistencia.migracao_promocao import PromocaoIncerta, PromocaoRecusada, PromocaoRevertida, promover_candidata
from .persistencia.repositorio import RepositorioError, agora_utc

NAO_NECESSARIA = "nao_necessaria"
PRONTA = "pronta"
SEM_BACKUP = "sem_backup"
BLOQUEADA = "bloqueada"

CONCLUIDA = "concluida"
RECUSADA = "recusada"
REVERTIDA = "revertida"
INCERTA = "incerta"

PREFIXO_BACKUP = "backup-"
LIMITE_MANIFESTOS = 30                    # tentativas de pareamento: os mais novos pelo nome (geração e revisão no nome)

ORIENTACAO_SEM_BACKUP = (
    "Não há um backup verificado do estado atual dos dados. Abra a versão anterior do sistema, crie um backup na tela Backup, "
    "feche-a por completo e abra esta versão de novo. O backup precisa ser do estado atual: se os dados mudaram depois dele, "
    "crie outro."
)
MENSAGEM_AUXILIARES = (
    "O banco tem arquivos auxiliares de uma sessão anterior que não foi encerrada por completo (-wal, -shm ou -journal). Por "
    "segurança nada foi alterado. Abra a versão anterior do sistema, feche-a normalmente e abra esta versão de novo. Se o "
    "problema continuar, procure o responsável."
)


class AtualizacaoNaoConfirmada(ValueError):
    """A atualização exige confirmação explícita do operador."""


@dataclass(frozen=True)
class SituacaoAtualizacao:
    estado: str
    mensagem: str = ""
    manifesto: Path | None = None
    revisao: int | None = None
    quando: str = ""                       # data do backup pareado, como o operador lê


@dataclass(frozen=True)
class ResultadoAtualizacao:
    estado: str                            # CONCLUIDA, RECUSADA, REVERTIDA ou INCERTA
    mensagem: str
    anterior: str = ""                     # cópia verificada do banco do esquema 1 (só na conclusão)
    preservados: tuple[str, ...] = ()      # só quando INCERTA


def _quando(criado_em: str) -> str:
    try:
        return datetime.fromisoformat(criado_em).astimezone().strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return ""


def _versao_do_cabecalho(banco: Path) -> int | None:
    """``user_version`` do cabeçalho se for um banco do Casa do Leite; qualquer dúvida devolve ``None``. Só lê 100 bytes."""
    try:
        with open(banco, "rb") as f:
            cab = interpretar_cabecalho(f.read(100))
    except (OSError, CabecalhoInvalido):
        return None
    return cab.user_version if cab.application_id == APPLICATION_ID_CDL else None


def _procurar_backup(banco: Path, pasta: Path) -> SituacaoAtualizacao:
    try:
        if not pasta.is_dir():
            return SituacaoAtualizacao(SEM_BACKUP, ORIENTACAO_SEM_BACKUP)
        manifestos = sorted((p for p in pasta.iterdir()
                             if p.is_file() and p.name.startswith(PREFIXO_BACKUP) and p.suffix == ".json"),
                            key=lambda p: p.name, reverse=True)[:LIMITE_MANIFESTOS]
    except OSError:
        return SituacaoAtualizacao(SEM_BACKUP, ORIENTACAO_SEM_BACKUP)
    achados = []
    for manifesto in manifestos:
        try:
            f0 = verificar_origem(banco, manifesto)                     # só leitura; confere par, estado e testemunha
            achados.append((v1.ler_manifesto(manifesto).manifesto.criado_em, manifesto, f0.revisao))
        except (OrigemInvalida, BackupInvalido, RepositorioError, OSError, ValueError):
            continue
    if not achados:
        return SituacaoAtualizacao(SEM_BACKUP, ORIENTACAO_SEM_BACKUP)
    criado_em, manifesto, revisao = max(achados, key=lambda a: a[0])
    return SituacaoAtualizacao(PRONTA, "Backup verificado do estado atual.", manifesto, revisao, _quando(criado_em))


def avaliar_atualizacao(caminhos: CaminhosDados) -> SituacaoAtualizacao:
    """Diz se o banco precisa de atualização e se ela pode ser oferecida. Só lê; nada é criado, movido nem gravado."""
    banco = Path(caminhos.banco)
    try:
        if not banco.is_file() or banco.is_symlink():
            return SituacaoAtualizacao(NAO_NECESSARIA)
        ident = identificar(banco)
    except OSError:
        return SituacaoAtualizacao(NAO_NECESSARIA)
    if ident.classe == AUXILIARES_PRESENTES:
        # o cabeçalho pode estar defasado em relação ao -wal; só a versão 1 é assunto deste módulo
        return (SituacaoAtualizacao(BLOQUEADA, MENSAGEM_AUXILIARES) if _versao_do_cabecalho(banco) == 1
                else SituacaoAtualizacao(NAO_NECESSARIA))
    if ident.classe != ESQUEMA_1:
        return SituacaoAtualizacao(NAO_NECESSARIA)              # esquema 2 abre normal; o resto cai no erro de abertura
    return _procurar_backup(banco, Path(caminhos.backups))


def _recusada(texto: str = "") -> ResultadoAtualizacao:
    base = "Nada foi alterado: o banco continua como estava."
    return ResultadoAtualizacao(RECUSADA, f"{texto} {base}".strip())


def executar_atualizacao(caminhos: CaminhosDados, *, confirmado: bool, relogio=agora_utc,
                         l1_do_processo: bool = False) -> ResultadoAtualizacao:
    """Migra o banco do esquema 1 para o 2. Exige confirmação explícita e o banco FECHADO neste processo.

    Reavalia a situação e localiza o backup por conta própria. Devolve sempre um resultado com mensagem fixa para o operador;
    só ``confirmado is not True`` levanta, porque isso é erro de quem chama.
    """
    if confirmado is not True:
        raise AtualizacaoNaoConfirmada("a atualizacao exige confirmacao explicita")
    situacao = avaliar_atualizacao(caminhos)
    if situacao.estado == NAO_NECESSARIA:
        return _recusada("O banco não precisa de atualização.")
    if situacao.estado != PRONTA or situacao.manifesto is None:
        return _recusada(situacao.mensagem)
    banco, base = Path(caminhos.banco), Path(caminhos.base)
    try:
        pasta = base / "atualizacao" / f"{time.time_ns()}"
        pasta.mkdir(parents=True)
        copia = copiar_backup_v1(banco, situacao.manifesto, pasta)
        candidata = migrar_candidata(copia, relogio=relogio)
        promocao = promover_candidata(candidata, base=base, manifesto=situacao.manifesto, l1_do_processo=l1_do_processo)
    except PromocaoRevertida:
        return ResultadoAtualizacao(REVERTIDA, "A atualização falhou depois da troca e foi desfeita: o banco anterior foi restaurado "
                                    "e conferido. Os dados continuam como estavam. Procure o responsável antes de tentar de novo.")
    except PromocaoIncerta as exc:
        return ResultadoAtualizacao(
            INCERTA, "A atualização falhou e não foi possível confirmar a restauração. Não use o sistema nem apague nada. O banco "
            "anterior está preservado (veja os arquivos abaixo). Procure o responsável.", preservados=tuple(exc.preservados))
    except PromocaoRecusada:
        return _recusada("A atualização não pôde ser feita (outro Casa do Leite aberto, o banco mudou ou a conferência falhou).")
    except (OrigemInvalida, MigracaoRecusada, EstadoIncerto):
        return _recusada("A conferência do banco e do backup não passou.")
    except OSError:
        return _recusada("Não foi possível preparar a atualização (pasta sem permissão ou sem espaço).")
    except Exception:
        return ResultadoAtualizacao(
            INCERTA, "Ocorreu um erro inesperado durante a atualização. Não use o sistema nem apague nada: se houve troca, o banco "
            "anterior está preservado na pasta anteriores. Procure o responsável.")
    return ResultadoAtualizacao(
        CONCLUIDA, "Atualização concluída. O banco anterior foi preservado e o backup continua intacto.",
        anterior=str(promocao.anterior))
