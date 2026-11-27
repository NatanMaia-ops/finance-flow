"""Testemunha externa: arquivo ao lado do banco com (instalação, geração, revisão, cabeça da cadeia).

O SQLite não detecta que o arquivo do banco foi trocado por uma cópia mais antiga. A testemunha é um segundo
registro, gravado depois de cada commit, que permite perceber isso na abertura.

LIMITE: ela fica no mesmo perfil e tem o mesmo nível de confiança do banco. Quem apaga ou reverte os dois juntos não
é detectado. Não autentica operador, não prova durabilidade e não substitui custódia externa dos backups.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path


class TestemunhaInvalida(ValueError):
    __test__ = False


@dataclass(frozen=True)
class Marco:
    installation_id: str
    geracao: int
    revisao: int
    cabeca: str

    @property
    def triplo(self):
        return (self.geracao, self.revisao, self.cabeca)


def caminho_de(banco: Path) -> Path:
    return banco.with_name(banco.name + ".testemunha.json")


def _selo(d: dict) -> str:
    return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def gravar(banco: Path, marco: Marco) -> None:
    corpo = {"v": 1, "installation_id": marco.installation_id, "geracao": marco.geracao,
             "revisao": marco.revisao, "cabeca": marco.cabeca}
    corpo["selo"] = _selo(corpo)
    destino = caminho_de(banco)
    tmp = destino.with_name(destino.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(corpo, sort_keys=True))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, destino)


def ler(banco: Path) -> Marco | None:
    destino = caminho_de(banco)
    if not destino.exists():
        return None
    try:
        corpo = json.loads(destino.read_text(encoding="utf-8"))
        selo = corpo.pop("selo")
        if _selo(corpo) != selo or corpo.get("v") != 1:
            raise ValueError
        return Marco(corpo["installation_id"], int(corpo["geracao"]), int(corpo["revisao"]), corpo["cabeca"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise TestemunhaInvalida("testemunha corrompida") from exc
