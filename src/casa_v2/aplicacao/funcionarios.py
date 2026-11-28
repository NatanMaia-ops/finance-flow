"""Cadastro e manutenção de funcionários (DEV-01B1). Só cadastro: pagamento, estorno e histórico financeiro ficam fora.

Cada escrita é uma operação do repositório (uma transação, idempotente por ``operation_id``). A validação do nome é
a do domínio (``domain.Funcionario``); aqui só entram o limite do contrato de entrada e a identidade derivada.
Renomear e mudar a situação exigem o estado que a pessoa viu: revisão e cabeça da cadeia (``esperado_revisao`` e
``esperado_cabeca``, sempre juntos). Se o banco avançou, ou foi restaurado e a revisão voltou a coincidir, a operação
é recusada sem escrever (prévia obsoleta). A precondição não faz parte do pedido, então não entra no ``request_hash``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from uuid import UUID, uuid5

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado
from .servicos import hash_pedido

MAX_NOME = 200  # contrato de entrada da V1, conferido sobre o texto recebido (antes de aparar)
_CABECA = re.compile(r"[0-9a-f]{64}", re.ASCII)


@dataclass(frozen=True)
class FuncionarioVisao:
    id: str
    nome: str
    ativo: bool
    rotulo: str  # "Nome · Ativo|Inativo", com " (n)" quando o rótulo se repete (como a V1)


@dataclass(frozen=True)
class ListaFuncionarios:
    revisao: int  # a revisão a passar como ``esperado_revisao`` ao renomear ou mudar a situação
    cabeca: str  # a cabeça da cadeia do mesmo instantâneo: ``esperado_cabeca`` (a revisão sozinha não basta)
    funcionarios: tuple[FuncionarioVisao, ...]


def _conferir_nome(nome) -> None:
    if not isinstance(nome, str):
        raise domain.ValidationError("funcionario.nome: texto obrigatorio")
    if len(nome) > MAX_NOME:
        raise domain.ValidationError("funcionario.nome: acima de 200 caracteres")


def _conferir_revisao(valor) -> int:
    if type(valor) is not int or valor < 0:
        raise domain.ValidationError("esperado_revisao: inteiro nao negativo obrigatorio")
    return valor


def _conferir_cabeca(valor) -> str:
    if not isinstance(valor, str) or not _CABECA.fullmatch(valor):
        raise domain.ValidationError("esperado_cabeca: 64 hexadecimais minusculos obrigatorios")
    return valor


def _rotular(selecionados) -> tuple[FuncionarioVisao, ...]:
    rotulos = [f"{f.nome} · {'Ativo' if f.ativo else 'Inativo'}" for f in selecionados]
    total = {r: rotulos.count(r) for r in set(rotulos)}
    vistos: dict[str, int] = {}
    saida = []
    for f, r in zip(selecionados, rotulos):
        vistos[r] = vistos.get(r, 0) + 1
        saida.append(FuncionarioVisao(f.id, f.nome, f.ativo, r + (f" ({vistos[r]})" if total[r] > 1 else "")))
    return tuple(saida)


class ServicoFuncionarios:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def listar_funcionarios(self, *, incluir_inativos: bool = True) -> ListaFuncionarios:
        """Na ordem do cadastro (a do Ledger). ``revisao`` é a do mesmo instantâneo."""
        estado = self.repo.carregar()
        selecionados = [f for f in estado.ledger.funcionarios if incluir_inativos or f.ativo]
        return ListaFuncionarios(estado.revisao, estado.cabeca, _rotular(selecionados))

    def cadastrar_funcionario(self, *, operation_id: str, nome: str) -> Resultado:
        domain.validate_id(operation_id)
        _conferir_nome(nome)
        funcionario_id = str(uuid5(UUID(operation_id), "funcionario"))
        novo = domain.Funcionario(funcionario_id, nome)  # o domínio apara e recusa nome vazio
        pedido = {"nome": novo.nome}

        def transformar(ledger):
            return replace(ledger, funcionarios=ledger.funcionarios + (novo,)), {"funcionario_id": funcionario_id}

        return self.repo.executar(operation_id=operation_id, tipo="cadastrar_funcionario",
                                  request_hash=hash_pedido("cadastrar_funcionario", pedido), transformar=transformar)

    def renomear_funcionario(self, *, operation_id: str, funcionario_id: str, nome: str,
                             esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        domain.validate_id(operation_id)
        _conferir_nome(nome)
        esperado = _conferir_revisao(esperado_revisao)
        cabeca = _conferir_cabeca(esperado_cabeca)
        validado = domain.Funcionario(funcionario_id, nome)  # id canônico e nome válido, como no domínio
        pedido = {"funcionario_id": funcionario_id, "nome": validado.nome}

        def transformar(ledger):
            antigo = self._achar(ledger, funcionario_id)
            novo = replace(antigo, nome=validado.nome)
            return self._trocar(ledger, novo), {"funcionario_id": funcionario_id, "nome": validado.nome}

        return self.repo.executar(operation_id=operation_id, tipo="renomear_funcionario",
                                  request_hash=hash_pedido("renomear_funcionario", pedido), transformar=transformar,
                                  esperado_revisao=esperado, esperado_cabeca=cabeca)

    def alterar_situacao_funcionario(self, *, operation_id: str, funcionario_id: str, ativo: bool,
                                     esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        domain.validate_id(operation_id)
        esperado = _conferir_revisao(esperado_revisao)
        cabeca = _conferir_cabeca(esperado_cabeca)
        domain.Funcionario(funcionario_id, "x", ativo)  # só para o domínio conferir o id e o tipo booleano
        pedido = {"funcionario_id": funcionario_id, "ativo": ativo}

        def transformar(ledger):
            antigo = self._achar(ledger, funcionario_id)
            if antigo.ativo is ativo:
                raise domain.ValidationError("funcionario: situacao ja e a solicitada")
            novo = replace(antigo, ativo=ativo)
            return self._trocar(ledger, novo), {"funcionario_id": funcionario_id, "ativo": ativo}

        return self.repo.executar(operation_id=operation_id, tipo="alterar_situacao_funcionario",
                                  request_hash=hash_pedido("alterar_situacao_funcionario", pedido),
                                  transformar=transformar, esperado_revisao=esperado, esperado_cabeca=cabeca)

    @staticmethod
    def _achar(ledger, funcionario_id):
        item = next((f for f in ledger.funcionarios if f.id == funcionario_id), None)
        if item is None:
            raise domain.ValidationError("funcionario: inexistente")
        return item

    @staticmethod
    def _trocar(ledger, novo):
        return replace(ledger, funcionarios=tuple(novo if f.id == novo.id else f for f in ledger.funcionarios))
