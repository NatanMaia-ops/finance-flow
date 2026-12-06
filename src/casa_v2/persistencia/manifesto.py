"""Leitura estrita de manifestos de backup: formatos, selo e rejeições (FIN-06A, contrato B2).

O formato é identificado pelo conjunto de chaves do JSON bruto, antes de qualquer normalização, e o selo é conferido
sobre os valores brutos daquele formato, com a mesma serialização do escritor do 1.0.x
(``json.dumps(campos, sort_keys=True)``, separadores e ``ensure_ascii`` padrão). Nenhuma função daqui escreve, converte
ou regrava manifesto.

Formatos:

* F1 (legado, 1.0.0 a 1.0.2): exatamente os 9 campos mais ``selo``; banco do esquema 1.
* F2: os 9 campos mais ``esquema`` e ``selo``. Reconhecido para dar mensagem explícita: o esquema 2 ainda não existe
  nesta versão (``ManifestoNaoSuportado``), e esquema maior que 2 é ``ManifestoDeVersaoMaisNova``.

Qualquer outro conjunto de chaves é ``ManifestoInvalido``, sem tentativa de conserto.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .backup import BackupInvalido, Manifesto

LIMITE_BYTES = 64 * 1024
CHAVES_F1 = frozenset({"arquivo", "sha256", "tamanho", "installation_id", "geracao", "revisao", "cabeca",
                       "digest_ledger", "criado_em"})
_CHAVES_F1_ARQUIVO = CHAVES_F1 | {"selo"}
_CHAVES_F2_ARQUIVO = CHAVES_F1 | {"esquema", "selo"}
#: Esquemas cujo manifesto esta versão sabe verificar.
ESQUEMAS_SUPORTADOS = frozenset({1})
AVISO_NOME_DIVERGENTE = "nome_divergente"

_HEX64 = re.compile(r"[0-9a-f]{64}", re.ASCII)
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.ASCII)
_IMPRIMIVEL = re.compile(r"[\x20-\x7e]+", re.ASCII)
_PROIBIDOS_NO_NOME = set('/\\:<>"|?*')
_NOMES_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class ManifestoInvalido(BackupInvalido):
    """Manifesto corrompido, adulterado ou fora dos formatos reconhecidos. ``motivo`` é um código curto."""

    def __init__(self, motivo: str):
        super().__init__(f"manifesto invalido: {motivo}")
        self.motivo = motivo


class ManifestoDeVersaoMaisNova(BackupInvalido):
    """Manifesto íntegro de um esquema mais novo que o desta versão: não é corrupção."""

    def __init__(self, esquema: int):
        super().__init__("backup de uma versao mais nova do sistema")
        self.esquema = esquema


class ManifestoNaoSuportado(BackupInvalido):
    """Manifesto íntegro de um esquema que esta versão reconhece, mas ainda não sabe verificar."""

    def __init__(self, esquema: int):
        super().__init__(f"backup do esquema {esquema}: ainda nao suportado por esta versao do sistema")
        self.esquema = esquema


@dataclass(frozen=True)
class ManifestoLido:
    formato: str                    # "F1"
    esquema: int                    # esquema do banco do arquivo
    manifesto: Manifesto            # os 9 campos, já validados
    avisos: tuple[str, ...] = ()


def selo_dos_campos(campos: dict) -> str:
    """Selo como o escritor do 1.0.x calcula: sobre os valores, não sobre os bytes do arquivo."""
    return hashlib.sha256(json.dumps(campos, sort_keys=True).encode()).hexdigest()


def _sem_duplicadas(pares):
    saida = {}
    for chave, valor in pares:
        if chave in saida:
            raise ManifestoInvalido("chave duplicada")
        saida[chave] = valor
    return saida


def _recusar_constante(_nome):
    raise ManifestoInvalido("json")


def _inteiro(v) -> bool:
    return type(v) is int


def _texto_imprimivel(v, maximo: int) -> bool:
    return type(v) is str and 1 <= len(v) <= maximo and _IMPRIMIVEL.fullmatch(v) is not None


def nome_de_arquivo_seguro(nome) -> bool:
    """Verificação de segurança de caminho (não é padrão de nome): um nome simples, terminado em ``.sqlite``."""
    if not _texto_imprimivel(nome, 255) or not nome.endswith(".sqlite") or len(nome) == len(".sqlite"):
        return False
    if any(c in _PROIBIDOS_NO_NOME for c in nome) or nome in (".", "..") or nome != nome.strip(" ."):
        return False
    return nome.split(".")[0].lower() not in _NOMES_RESERVADOS


def _validar_campos(c: dict) -> None:
    if not nome_de_arquivo_seguro(c["arquivo"]):
        raise ManifestoInvalido("arquivo")
    for campo in ("sha256", "cabeca", "digest_ledger"):
        if type(c[campo]) is not str or _HEX64.fullmatch(c[campo]) is None:
            raise ManifestoInvalido(campo)
    if not _inteiro(c["tamanho"]) or c["tamanho"] <= 0:
        raise ManifestoInvalido("tamanho")
    if type(c["installation_id"]) is not str or _UUID.fullmatch(c["installation_id"]) is None:
        raise ManifestoInvalido("installation_id")
    if not _inteiro(c["geracao"]) or c["geracao"] < 1:
        raise ManifestoInvalido("geracao")
    if not _inteiro(c["revisao"]) or c["revisao"] < 0:
        raise ManifestoInvalido("revisao")
    if not _texto_imprimivel(c["criado_em"], 64):
        raise ManifestoInvalido("criado_em")


def _ler_bruto(caminho: Path) -> dict:
    try:
        with open(caminho, "rb") as f:
            dados = f.read(LIMITE_BYTES + 1)
    except OSError as exc:
        raise BackupInvalido("manifesto ausente ou corrompido") from exc
    if len(dados) > LIMITE_BYTES:
        raise ManifestoInvalido("tamanho do arquivo")
    if dados.startswith(b"\xef\xbb\xbf"):
        raise ManifestoInvalido("bom")
    try:
        texto = dados.decode("utf-8", errors="strict")
        corpo = json.loads(texto, object_pairs_hook=_sem_duplicadas, parse_constant=_recusar_constante)
    except ManifestoInvalido:
        raise
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ManifestoInvalido("json") from exc
    if not isinstance(corpo, dict):
        raise ManifestoInvalido("formato nao reconhecido")
    return corpo


def ler(caminho) -> ManifestoLido:
    """Lê e confere um manifesto. Levanta ``ManifestoInvalido``, ``ManifestoNaoSuportado``,
    ``ManifestoDeVersaoMaisNova`` ou ``BackupInvalido`` (falha de leitura do arquivo)."""
    caminho = Path(caminho)
    corpo = _ler_bruto(caminho)
    chaves = set(corpo)
    if chaves == _CHAVES_F1_ARQUIVO:
        formato = "F1"
    elif chaves == _CHAVES_F2_ARQUIVO:
        formato = "F2"
    else:
        raise ManifestoInvalido("formato nao reconhecido")
    selo = corpo["selo"]
    campos = {k: v for k, v in corpo.items() if k != "selo"}
    if type(selo) is not str or selo != selo_dos_campos(campos):
        raise ManifestoInvalido("selo")
    if formato == "F2":
        esquema = corpo["esquema"]
        if not _inteiro(esquema) or esquema < 2:
            raise ManifestoInvalido("esquema")
        if esquema > 2:
            raise ManifestoDeVersaoMaisNova(esquema)
        raise ManifestoNaoSuportado(esquema)
    _validar_campos(campos)
    avisos = () if campos["arquivo"] == caminho.stem + ".sqlite" else (AVISO_NOME_DIVERGENTE,)
    return ManifestoLido("F1", 1, Manifesto(**campos), avisos)
