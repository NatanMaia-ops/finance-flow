"""FIN-06A, passo 2: promoção da candidata V2 sobre o banco do esquema 1, sob exclusividade B4.

Entra uma ``CandidataV2`` (``migrar_candidata``) já conferida. Sob L1 e L2 (``CoordenacaoB4``) o módulo revalida F0 (a origem e o
backup continuam exatamente como foram verificados), prepara uma cópia verificada da candidata AO LADO do banco (mesmo volume,
para uma única troca de arquivo), preserva uma cópia verificada do banco antigo e da testemunha dele em ``anteriores/``, troca,
grava a testemunha da candidata e abre o resultado para conferir. Nada é apagado: o banco antigo continua em ``anteriores/`` e o
backup anterior à migração continua onde está (é o insumo da restauração excepcional, D15.3).

Falha ANTES da troca: o banco não mudou (``PromocaoRecusada``). Falha DEPOIS da troca (testemunha, abertura, conferência): a
promoção é revertida a partir da cópia preservada e verificada, o que sobra do banco novo vai para ``anteriores/`` e a falha é
sinalizada como ``PromocaoRevertida``; se nem a reversão se confirma, ``PromocaoIncerta`` lista o que está preservado. Os limites do
SQLite e do NTFS (troca não atômica em queda de energia) continuam em ``docs/GARANTIAS.md``.

Este módulo não decide QUANDO atualizar: a confirmação explícita do operador (D15.1) é do passo 3.
"""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from . import testemunha
from .backup import (DestinoEmUso, _copiar_verificado, _fsync, _limpar_candidato, _preservar_auxiliares, _sha256,
                     _substituir)
from .identificacao import auxiliares_presentes
from .migracao_candidata import NOME_CANDIDATA, CandidataV2, MigracaoRecusada, _verificar_leitura
from .migracao_coordenacao import CoordenacaoB4, CoordenacaoRecusada
from .repositorio import RepositorioError, RepositorioSqlite

ESTADO_CANDIDATA = "candidata_v2_verificada_nao_promovida"
SUFIXO_PREPARO = ".candidata-v2"
SUFIXO_REVERSAO = ".reversao"


class PromocaoRecusada(ValueError):
    """Pré-condição ou conferência falhou ANTES da troca: o banco não foi alterado."""


class PromocaoRevertida(RuntimeError):
    """A troca ocorreu e falhou depois; o banco antigo foi restaurado e conferido. O banco novo ficou em ``anteriores/``."""


class PromocaoIncerta(RuntimeError):
    """A troca ocorreu, falhou depois e a reversão não se confirmou: nada foi apagado; ver ``preservados``."""

    def __init__(self, mensagem: str, preservados: tuple[str, ...]):
        super().__init__(mensagem)
        self.preservados = preservados


@dataclass(frozen=True)
class Promocao:
    caminho: Path
    marco: testemunha.Marco
    anterior: Path                         # cópia verificada do banco do esquema 1 em ``anteriores/``
    sha256_anterior: str
    testemunha_anterior: Path | None


def _copiar_sobre(origem: Path, destino: Path) -> None:
    """Copia ``origem`` sobre ``destino`` (que pode existir) por um parcial sincronizado e uma única troca."""
    parcial = destino.with_name(destino.name + ".parcial")
    if parcial.exists():
        raise RepositorioError("parcial de copia ja existe: nunca sobrescrever")
    try:
        shutil.copyfile(origem, parcial)
        _fsync(parcial)
        if _sha256(parcial) != _sha256(origem):
            raise RepositorioError("a copia nao confere com o original")
        os.replace(parcial, destino)
    except BaseException:
        parcial.unlink(missing_ok=True)
        raise


def _reverter(destino: Path, pasta: Path, marca: str, anterior: Path, sha_anterior: str,
              testemunha_anterior: Path | None, falha: BaseException) -> None:
    """Restaura o banco antigo e a testemunha dele a partir de ``anteriores/``. Sempre levanta: revertida ou incerta."""
    preparo = destino.with_name(destino.name + SUFIXO_REVERSAO)
    try:
        if preparo.exists():
            raise RepositorioError("preparo de reversao ja existe")
        _copiar_verificado(anterior, preparo)
        _preservar_auxiliares(destino, pasta, f"{marca}-reversao")       # -wal/-journal do banco novo, nunca apagados
        _copiar_verificado(destino, pasta / f"{marca}-reversao-{destino.name}")      # o banco novo também fica guardado
        if _sha256(preparo) != sha_anterior:
            raise RepositorioError("copia anterior diverge do sha256 registrado")
        _substituir(preparo, destino)
        marco_arquivo = testemunha.caminho_de(destino)
        if testemunha_anterior is not None:
            _copiar_sobre(testemunha_anterior, marco_arquivo)
        elif marco_arquivo.exists():                                     # antes não havia testemunha: preserva a nova
            os.replace(marco_arquivo, pasta / f"{marca}-reversao-{marco_arquivo.name}")
        if _sha256(destino) != sha_anterior or auxiliares_presentes(destino):
            raise RepositorioError("a reversao nao confere com o banco antigo")
    except BaseException as exc:
        candidatos = [anterior, testemunha_anterior, preparo, pasta / f"{marca}-reversao-{destino.name}"]
        preservados = tuple(str(p) for p in candidatos if p is not None and p.exists())
        raise PromocaoIncerta("a promocao falhou e a reversao nao se confirmou; o banco antigo esta preservado em "
                              "anteriores/", preservados or (str(anterior),)) from exc
    raise PromocaoRevertida("a promocao falhou depois da troca e foi revertida; o banco antigo foi restaurado") from falha


def promover_candidata(candidata: CandidataV2, *, base, manifesto, gancho=lambda _fase: None,
                       l1_do_processo: bool = False) -> Promocao:
    """Troca ``<base>/dados/financeiro.sqlite3`` (esquema 1) pela candidata V2 conferida. O aplicativo precisa estar encerrado."""
    if not isinstance(candidata, CandidataV2) or candidata.estado != ESTADO_CANDIDATA:
        raise PromocaoRecusada("candidata V2 verificada obrigatoria")
    cand = Path(candidata.caminho)
    if cand.name != NOME_CANDIDATA or not cand.is_file() or cand.is_symlink():
        raise PromocaoRecusada("arquivo da candidata invalido")
    if auxiliares_presentes(cand) or _sha256(cand) != candidata.sha256:
        raise PromocaoRecusada("a candidata mudou depois de conferida")
    f0 = candidata.origem
    base, manifesto = Path(base).resolve(), Path(manifesto)
    destino = base / "dados" / "financeiro.sqlite3"
    if destino.is_symlink():
        raise PromocaoRecusada("o banco de destino nao pode ser um link simbolico")
    try:
        with CoordenacaoB4(base, papel="manutencao", l1_do_processo=l1_do_processo) as coord:
            coord.revalidar_f0(destino, manifesto, f0)                   # origem e backup iguais ao F0 verificado
            gancho("f0_revalidado")
            return _promover(candidata, cand, destino, f0, gancho)
    except CoordenacaoRecusada as exc:
        raise PromocaoRecusada("exclusividade ou origem nao confirmadas") from exc


def _promover(candidata: CandidataV2, cand: Path, destino: Path, f0, gancho) -> Promocao:
    pasta = destino.parent / "anteriores"
    marca = f"{time.time_ns()}-migracao-v1-g{f0.geracao}-r{f0.revisao}"
    preparo = destino.with_name(destino.name + SUFIXO_PREPARO)
    anterior = pasta / f"{marca}-{destino.name}"
    marco_arquivo = testemunha.caminho_de(destino)
    testemunha_anterior = pasta / f"{marca}-{marco_arquivo.name}" if marco_arquivo.exists() else None
    if preparo.exists():
        raise PromocaoRecusada("ha um preparo de promocao anterior pendente; resolva-o antes")
    trocou = False
    try:
        sha_preparo = _copiar_verificado(cand, preparo)                 # ao lado do destino: uma só troca de arquivo
        if sha_preparo != candidata.sha256 or _verificar_leitura(preparo, f0) != candidata.marco:
            raise PromocaoRecusada("a candidata preparada nao confere")
        gancho("candidata_preparada")
        pasta.mkdir(exist_ok=True)
        sha_anterior = _copiar_verificado(destino, anterior)
        if sha_anterior != f0.sha256_origem:
            raise PromocaoRecusada("o banco mudou depois da revalidacao: nada foi substituido")
        if testemunha_anterior is not None:
            _copiar_verificado(marco_arquivo, testemunha_anterior)
        gancho("anterior_preservado")
        if auxiliares_presentes(destino):
            raise PromocaoRecusada("o banco de destino tem arquivos auxiliares: nada foi substituido")
        gancho("antes_substituir")
        _substituir(preparo, destino)                                   # a única troca de arquivo
        trocou = True
    except PromocaoRecusada:
        _limpar_candidato(preparo)
        raise
    except (RepositorioError, OSError, MigracaoRecusada) as exc:
        _limpar_candidato(preparo)
        if isinstance(exc, DestinoEmUso):
            raise PromocaoRecusada("o banco esta em uso por outro processo: nada foi substituido") from exc
        raise PromocaoRecusada("a preparacao da promocao falhou: nada foi substituido") from exc
    except BaseException as interrupcao:
        # a troca pode ter ocorrido sem ``trocou`` (interrupção dentro de ``_substituir``, depois do replace): o preparo
        # some e o destino passa a ter exatamente os bytes da candidata
        trocou = trocou or (not preparo.exists() and destino.is_file() and _sha256(destino) == candidata.sha256)
        _limpar_candidato(preparo)
        if trocou:                                                      # interrupção entre a troca e o bloco de conferência
            _reverter(destino, pasta, marca, anterior, sha_anterior, testemunha_anterior, interrupcao)
        raise
    try:
        gancho("apos_substituir")
        testemunha.gravar(destino, candidata.marco)
        gancho("apos_testemunha")
        with RepositorioSqlite.abrir(destino) as repo:
            estado = repo.carregar()
            if (estado.installation_id, estado.geracao, estado.revisao, estado.cabeca) != (
                    candidata.marco.installation_id, candidata.marco.geracao, candidata.marco.revisao,
                    candidata.marco.cabeca) or repo.verificar_integridade()["integrity_check"] != ["ok"]:
                raise PromocaoRecusada("o banco promovido nao confere com a candidata")
        gancho("apos_abertura")
    except BaseException as falha:
        _reverter(destino, pasta, marca, anterior, sha_anterior, testemunha_anterior, falha)
    return Promocao(destino, candidata.marco, anterior, sha_anterior, testemunha_anterior)
