"""Resolução dos caminhos de dados e inicialização segura do banco (M3.5-A). Sem Flet.

Instalação individual no Windows: ``%LOCALAPPDATA%\\Casa do Leite\\`` com ``dados\\financeiro.sqlite3``, ``backups\\`` e ``logs\\``.
O caminho é resolvido por função pura (nenhum acesso ao disco): um diretório base pode ser injetado (``--dados`` ou a variável
``CASA_DO_LEITE_DADOS``) e os testes sempre fornecem um temporário. Este módulo não persiste nada por conta própria: abrir e criar
passam por ``RepositorioSqlite`` (integridade, testemunha, cadeia de auditoria); backup e restauração continuam em
``persistencia/backup.py``.

Regras de segurança (falha fechada):
- banco existente: só é aberto; se estiver inválido, inacessível ou suspeito, a inicialização falha com mensagem e o arquivo
  é preservado. Nunca é recriado, sobrescrito, movido nem apagado;
- banco inexistente: só é criado com confirmação explícita (``confirmado=True``), sem data de corte (``data_corte=None``) e
  vazio (nenhum dado sintético). Um registro de testemunha sem banco, uma pasta no lugar do arquivo ou um caminho inacessível
  NÃO contam como "inexistente": viram erro, nunca criação.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from .persistencia import repositorio as rp
from .persistencia import testemunha
from .persistencia.repositorio import RepositorioSqlite

NOME_PASTA = "Casa do Leite"
NOME_BANCO = "financeiro.sqlite3"
VARIAVEL_DADOS = "CASA_DO_LEITE_DADOS"

EXISTE, AUSENTE, ERRO = "existe", "ausente", "erro"


class FalhaInicializacao(Exception):
    """A inicialização não pode continuar. A mensagem é voltada ao usuário e nunca traz traceback."""


class CriacaoNaoConfirmada(FalhaInicializacao):
    """Criar um banco novo exige confirmação explícita."""


@dataclass(frozen=True)
class CaminhosDados:
    base: Path
    dados: Path
    banco: Path
    backups: Path
    logs: Path


def caminhos_em(base: Path) -> CaminhosDados:
    base = Path(base)
    dados = base / "dados"
    return CaminhosDados(base, dados, dados / NOME_BANCO, base / "backups", base / "logs")


def resolver_caminhos(*, base: str | Path | None = None, ambiente: Mapping[str, str] | None = None) -> CaminhosDados:
    """Função pura: nada é criado nem consultado no disco. Precedência: ``base`` (argumento), a variável
    ``CASA_DO_LEITE_DADOS`` e, por fim, ``%LOCALAPPDATA%\\Casa do Leite``."""
    env = os.environ if ambiente is None else ambiente
    if base is not None and str(base).strip():
        return caminhos_em(Path(str(base)).expanduser().absolute())
    injetado = env.get(VARIAVEL_DADOS)
    if injetado and injetado.strip():
        return caminhos_em(Path(injetado).expanduser().absolute())
    local = env.get("LOCALAPPDATA")
    if not local or not local.strip():
        raise FalhaInicializacao("Não foi possível localizar a pasta de dados do Windows (LOCALAPPDATA). "
                                 "Informe a pasta dos dados com --dados.")
    return caminhos_em(Path(local) / NOME_PASTA)


@dataclass(frozen=True)
class SituacaoBanco:
    estado: str                 # EXISTE, AUSENTE ou ERRO
    mensagem: str = ""


_ACESSO = ("Não foi possível acessar a pasta ou o arquivo do banco (sem permissão, bloqueado ou em uso por outro programa). "
           "Nada foi alterado.")


def avaliar_banco(caminhos: CaminhosDados) -> SituacaoBanco:
    """Só consulta o disco; não abre o banco nem cria nada."""
    try:
        if caminhos.banco.exists():
            if caminhos.banco.is_file():
                return SituacaoBanco(EXISTE)
            return SituacaoBanco(ERRO, f"Existe algo no lugar do banco que não é um arquivo: {caminhos.banco}. Nada foi alterado.")
        if testemunha.caminho_de(caminhos.banco).exists():
            return SituacaoBanco(ERRO, "O arquivo do banco não está na pasta, mas existe o registro de testemunha dele. "
                                       "Por segurança nenhum banco novo será criado. Procure o responsável ou restaure um backup. "
                                       f"Pasta: {caminhos.dados}")
        if caminhos.base.exists() and not caminhos.base.is_dir():
            return SituacaoBanco(ERRO, f"O caminho dos dados não é uma pasta: {caminhos.base}. Nada foi alterado.")
        if caminhos.dados.exists() and not caminhos.dados.is_dir():
            return SituacaoBanco(ERRO, f"O caminho dos dados não é uma pasta: {caminhos.dados}. Nada foi alterado.")
    except OSError:
        return SituacaoBanco(ERRO, _ACESSO)
    return SituacaoBanco(AUSENTE)


def _mensagem_de_falha(exc: BaseException, caminhos: CaminhosDados) -> str:
    preservado = f" O arquivo foi preservado, sem alteração, em: {caminhos.banco}"
    if isinstance(exc, rp.RollbackSuspeito):
        return ("O banco parece ter sido trocado por uma cópia mais antiga (a testemunha não confere). Nenhuma alteração foi feita. "
                "Procure o responsável antes de continuar." + preservado)
    if isinstance(exc, (rp.CadeiaInvalida, rp.EsquemaInvalido)):
        return ("O banco está inconsistente ou não é um banco do Casa do Leite. Nenhuma alteração foi feita. "
                "Procure o responsável ou restaure um backup." + preservado)
    if isinstance(exc, (sqlite3.OperationalError, PermissionError, OSError)):
        return _ACESSO + preservado
    if isinstance(exc, (sqlite3.DatabaseError, rp.RepositorioError)):
        return ("O arquivo não pôde ser lido como um banco do Casa do Leite. Nenhuma alteração foi feita. "
                "Procure o responsável ou restaure um backup." + preservado)
    return "Ocorreu um erro inesperado ao abrir o banco. Nenhuma alteração foi feita." + preservado


def abrir_banco(caminhos: CaminhosDados) -> RepositorioSqlite:
    """Abre um banco EXISTENTE (com ou sem data de corte). Qualquer falha vira ``FalhaInicializacao`` e o arquivo fica intacto."""
    try:
        return RepositorioSqlite.abrir(caminhos.banco)
    except Exception as exc:
        raise FalhaInicializacao(_mensagem_de_falha(exc, caminhos)) from exc


def criar_banco_novo(caminhos: CaminhosDados, *, confirmado: bool) -> RepositorioSqlite:
    """Cria o banco novo, vazio e SEM data de corte, só com confirmação explícita e só se nada existir no lugar."""
    if confirmado is not True:
        raise CriacaoNaoConfirmada("A criação de um banco novo precisa ser confirmada.")
    situacao = avaliar_banco(caminhos)
    if situacao.estado == EXISTE:
        raise FalhaInicializacao(f"Já existe um banco em {caminhos.banco}. Ele não será substituído.")
    if situacao.estado == ERRO:
        raise FalhaInicializacao(situacao.mensagem)
    try:
        for pasta in (caminhos.dados, caminhos.backups, caminhos.logs):
            pasta.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FalhaInicializacao(_ACESSO) from exc
    try:
        return RepositorioSqlite.criar(caminhos.banco, data_corte=None)
    except Exception as exc:
        raise FalhaInicializacao("Não foi possível criar o banco novo. Nada existente foi alterado ou apagado. "
                                 + ("Verifique a permissão da pasta e o espaço em disco." if isinstance(exc, (OSError, sqlite3.Error))
                                    else "Procure o responsável.")) from exc
