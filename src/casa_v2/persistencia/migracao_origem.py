"""Conferência somente leitura de origem V1 estável e backup F1.

Não obtém as travas B4, não cria candidata e não autoriza promoção. O chamador deve obter exclusividade e repetir a
conferência no protocolo de migração; hashes não substituem coordenação contra processos concorrentes.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import testemunha
from .identificacao import ESQUEMA_1, identificar, auxiliares_presentes
from .legado_v1 import verificacao as v1
from .repositorio import Estado, RepositorioError, verificar_testemunha


class OrigemInvalida(ValueError):
    """Origem ou backup não satisfazem os pré-requisitos de leitura."""


@dataclass(frozen=True)
class OrigemVerificada:
    """Retrato de uma verificação de leitura, não uma autorização de migração."""
    versao: int
    installation_id: str
    geracao: int
    revisao: int
    cabeca: str
    digest_v1: str
    hash_por_tabela: tuple[tuple[str, str], ...]
    sha256_origem: str
    tamanho_origem: int
    sha256_backup: str
    sha256_manifesto: str
    assinatura_v1: str
    data_corte: date | None
    testemunha: testemunha.Marco | None


@dataclass(frozen=True)
class CopiaV1Parcial:
    """Cópia V1 para trabalho posterior: não é uma candidata V2 nem pode ser promovida."""
    caminho: Path
    origem: OrigemVerificada
    estado: str = "copia_v1_nao_promovivel"

    @property
    def promovivel(self) -> bool:
        return False


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def verificar_origem(origem, manifesto) -> OrigemVerificada:
    """Verifica arquivo estável em rollback e par F1, sem escrever em nenhum deles."""
    origem, manifesto = Path(origem), Path(manifesto)
    try:
        if identificar(origem).classe != ESQUEMA_1:
            raise OrigemInvalida("origem nao identificada como esquema 1 estavel")
        origem_sha = _sha256(origem)
        tamanho_origem = origem.stat().st_size
        manifesto_sha = _sha256(manifesto)
        insp = v1.inspecionar_v1(origem)
        lido = v1.verificar_backup_v1(manifesto)
        backup = manifesto.with_name(lido.manifesto.arquivo)
        if origem.resolve() == backup.resolve():
            raise OrigemInvalida("origem e backup devem ser arquivos distintos")
        copia = v1.inspecionar_v1(backup)
        dados = insp.dados
        d = copia.dados
        if (dados.installation_id, dados.geracao, dados.revisao, dados.cabeca, insp.digest, insp.hash_por_tabela) != (
                d.installation_id, d.geracao, d.revisao, d.cabeca, copia.digest, copia.hash_por_tabela):
            raise OrigemInvalida("backup diverge da origem")
        con = sqlite3.connect(f"{origem.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=0.2)
        try:
            estado = Estado(v1.ledger_do_dominio(dados), dados.revisao, dados.geracao, dados.cabeca,
                            dados.installation_id)
            verificar_testemunha(con, origem, estado)
            marco = testemunha.ler(origem)
        finally:
            con.close()
        if auxiliares_presentes(origem) or _sha256(origem) != origem_sha or origem.stat().st_size != tamanho_origem:
            raise OrigemInvalida("origem mudou durante verificacao")
        if _sha256(backup) != lido.manifesto.sha256 or _sha256(manifesto) != manifesto_sha:
            raise OrigemInvalida("backup mudou durante verificacao")
        return OrigemVerificada(1, dados.installation_id, dados.geracao, dados.revisao, dados.cabeca, insp.digest,
                                tuple(sorted(insp.hash_por_tabela.items())), origem_sha, tamanho_origem,
                                lido.manifesto.sha256, manifesto_sha, v1.SHA_ASSINATURA_V1, dados.data_corte, marco)
    except OrigemInvalida:
        raise
    except (OSError, sqlite3.Error, RepositorioError, ValueError, TypeError) as exc:
        raise OrigemInvalida("origem, testemunha ou backup invalido") from exc


def copiar_backup_v1(origem, manifesto, pasta) -> CopiaV1Parcial:
    """Copia o par F1 verificado para um arquivo parcial exclusivo, sem transformação ou promoção.

    Falhas deixam qualquer arquivo parcial com esse sufixo; não apagam nem substituem arquivos. O chamador ainda precisa
    das travas, diário e conferências B4 antes de usar a cópia no protocolo de migração.
    """
    origem, manifesto, pasta = Path(origem), Path(manifesto), Path(pasta)
    f0 = verificar_origem(origem, manifesto)
    try:
        lido = v1.verificar_backup_v1(manifesto)
        backup = manifesto.with_name(lido.manifesto.arquivo)
        if not pasta.is_dir() or pasta.is_symlink() or pasta.resolve() in (origem.parent.resolve(), backup.parent.resolve()):
            raise OrigemInvalida("diretorio da copia deve ser distinto e existente")
        destino = pasta / "candidata.sqlite.parcial"
        with backup.open("rb") as fonte, destino.open("xb") as saida:
            for bloco in iter(lambda: fonte.read(1024 * 1024), b""):
                saida.write(bloco)
            saida.flush()
            os.fsync(saida.fileno())
        if _sha256(destino) != f0.sha256_backup:
            raise OrigemInvalida("copia diverge do backup")
        if verificar_origem(origem, manifesto) != f0:
            raise OrigemInvalida("origem ou backup mudou durante a copia")
        return CopiaV1Parcial(destino, f0)
    except OrigemInvalida:
        raise
    except (OSError, RepositorioError, ValueError, TypeError) as exc:
        raise OrigemInvalida("falha ao copiar backup para arquivo parcial") from exc
