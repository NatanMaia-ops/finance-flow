"""Cadastros base (M1): fornecedores, categorias e inicialização explícita de meios de pagamento.

Fornecedores e categorias seguem o padrão cadastral de ``funcionarios.py`` (permitidos durante ``HistoriaPendente``).
Meios de pagamento têm inicialização única/idempotente com classificação explícita (``comum`` ou ``cheque``) e ficam
bloqueados durante ``HistoriaPendente``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from uuid import UUID, uuid5

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado

MAX_NOME = 200
_CABECA = re.compile(r"[0-9a-f]{64}", re.ASCII)

# (chave_idempotente, nome, natureza, tipo_instrumento)
MEIOS_PADRAO: tuple[tuple[str, str, str, str], ...] = (
    ("pix", "PIX", "ambos", domain.TipoInstrumento.COMUM.value),
    ("dinheiro", "Dinheiro", "ambos", domain.TipoInstrumento.COMUM.value),
    ("cartao_debito", "Cartão de débito", "ambos", domain.TipoInstrumento.COMUM.value),
    ("cartao_credito", "Cartão de crédito", "ambos", domain.TipoInstrumento.COMUM.value),
    ("boleto", "Boleto", "saida", domain.TipoInstrumento.COMUM.value),
    ("transferencia", "Transferência", "saida", domain.TipoInstrumento.COMUM.value),
    ("outro", "Outro", "saida", domain.TipoInstrumento.COMUM.value),
    ("cheque", "Cheque", "saida", domain.TipoInstrumento.CHEQUE.value),
)


@dataclass(frozen=True)
class CatalogoItemVisao:
    id: str
    nome: str
    ativo: bool
    rotulo: str


@dataclass(frozen=True)
class ListaCatalogo:
    revisao: int
    cabeca: str
    itens: tuple[CatalogoItemVisao, ...]


@dataclass(frozen=True)
class MeioPagamentoVisao:
    id: str
    nome: str
    natureza: str
    ativo: bool
    tipo_instrumento: str
    eh_cheque: bool
    elegivel_pagamento_comum: bool


@dataclass(frozen=True)
class ListaMeios:
    revisao: int
    cabeca: str
    itens: tuple[MeioPagamentoVisao, ...]


def conferir_nome(nome, entidade: str) -> str:
    if not isinstance(nome, str):
        raise domain.ValidationError(f"{entidade}.nome: texto obrigatorio")
    if len(nome) > MAX_NOME:
        raise domain.ValidationError(f"{entidade}.nome: acima de {MAX_NOME} caracteres")
    aparado = nome.strip()
    if not aparado:
        raise domain.ValidationError(f"{entidade}.nome: obrigatorio")
    return aparado


def conferir_revisao(valor) -> int:
    if type(valor) is not int or valor < 0:
        raise domain.ValidationError("esperado_revisao: inteiro nao negativo obrigatorio")
    return valor


def conferir_cabeca(valor) -> str:
    if not isinstance(valor, str) or not _CABECA.fullmatch(valor):
        raise domain.ValidationError("esperado_cabeca: 64 hexadecimais minusculos obrigatorios")
    return valor


def rotular_itens(selecionados) -> tuple[CatalogoItemVisao, ...]:
    rotulos = [f"{item.nome} · {'Ativo' if item.ativo else 'Inativo'}" for item in selecionados]
    total = {r: rotulos.count(r) for r in set(rotulos)}
    vistos: dict[str, int] = {}
    saida = []
    for item, r in zip(selecionados, rotulos):
        vistos[r] = vistos.get(r, 0) + 1
        saida.append(CatalogoItemVisao(
            item.id, item.nome, item.ativo, r + (f" ({vistos[r]})" if total[r] > 1 else ""),
        ))
    return tuple(saida)


def _conferir_incluir_inativos(incluir_inativos) -> None:
    if type(incluir_inativos) is not bool:
        raise domain.ValidationError("incluir_inativos: booleano obrigatorio")


def _conferir_ativo(ativo, entidade: str) -> None:
    if type(ativo) is not bool:
        raise domain.ValidationError(f"{entidade}.ativo: exige booleano")


class _ServicoCatalogoSimples:
    """Base interna para cadastros cadastrais simples (Fornecedor e Categoria)."""

    _entidade: str
    _grupo: str
    _classe: type

    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def _listar(self, *, incluir_inativos: bool = True) -> ListaCatalogo:
        _conferir_incluir_inativos(incluir_inativos)
        estado = self.repo.carregar()
        itens = getattr(estado.ledger, self._grupo)
        selecionados = [i for i in itens if incluir_inativos or i.ativo]
        return ListaCatalogo(estado.revisao, estado.cabeca, rotular_itens(selecionados))

    def _cadastrar(self, *, operation_id: str, nome: str) -> Resultado:
        domain.validate_id(operation_id)
        aparado = conferir_nome(nome, self._entidade)
        item_id = str(uuid5(UUID(operation_id), self._entidade))
        novo = self._classe(item_id, aparado, True)
        tipo = f"cadastrar_{self._entidade}"
        pedido = {"nome": aparado}

        def transformar(ledger):
            atuais = getattr(ledger, self._grupo)
            return replace(ledger, **{self._grupo: atuais + (novo,)}), {f"{self._entidade}_id": item_id}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo,
            request_hash=hash_pedido(tipo, pedido),
            transformar=transformar,
        )

    def _renomear(self, *, operation_id: str, item_id: str, nome: str,
                  esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        domain.validate_id(operation_id)
        domain.validate_id(item_id)
        aparado = conferir_nome(nome, self._entidade)
        esperado = conferir_revisao(esperado_revisao)
        cabeca = conferir_cabeca(esperado_cabeca)
        tipo = f"renomear_{self._entidade}"
        pedido = {f"{self._entidade}_id": item_id, "nome": aparado}

        def transformar(ledger):
            antigo = self._achar(ledger, item_id)
            novo = replace(antigo, nome=aparado)
            return self._trocar(ledger, novo), {f"{self._entidade}_id": item_id, "nome": aparado}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo,
            request_hash=hash_pedido(tipo, pedido),
            transformar=transformar,
            esperado_revisao=esperado,
            esperado_cabeca=cabeca,
        )

    def _alterar_situacao(self, *, operation_id: str, item_id: str, ativo: bool,
                          esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        domain.validate_id(operation_id)
        domain.validate_id(item_id)
        _conferir_ativo(ativo, self._entidade)
        esperado = conferir_revisao(esperado_revisao)
        cabeca = conferir_cabeca(esperado_cabeca)
        tipo = f"alterar_situacao_{self._entidade}"
        pedido = {f"{self._entidade}_id": item_id, "ativo": ativo}

        def transformar(ledger):
            antigo = self._achar(ledger, item_id)
            if antigo.ativo is ativo:
                raise domain.ValidationError(f"{self._entidade}: situacao ja e a solicitada")
            novo = replace(antigo, ativo=ativo)
            return self._trocar(ledger, novo), {f"{self._entidade}_id": item_id, "ativo": ativo}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo,
            request_hash=hash_pedido(tipo, pedido),
            transformar=transformar,
            esperado_revisao=esperado,
            esperado_cabeca=cabeca,
        )

    def _achar(self, ledger, item_id: str):
        item = next((i for i in getattr(ledger, self._grupo) if i.id == item_id), None)
        if item is None:
            raise domain.ValidationError(f"{self._entidade}: inexistente")
        return item

    def _trocar(self, ledger, novo):
        atuais = getattr(ledger, self._grupo)
        return replace(ledger, **{self._grupo: tuple(novo if i.id == novo.id else i for i in atuais)})


class ServicoFornecedores(_ServicoCatalogoSimples):
    _entidade = "fornecedor"
    _grupo = "fornecedores"
    _classe = domain.Fornecedor

    def listar_fornecedores(self, *, incluir_inativos: bool = True) -> ListaCatalogo:
        return self._listar(incluir_inativos=incluir_inativos)

    def cadastrar_fornecedor(self, *, operation_id: str, nome: str) -> Resultado:
        return self._cadastrar(operation_id=operation_id, nome=nome)

    def renomear_fornecedor(self, *, operation_id: str, fornecedor_id: str, nome: str,
                            esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        return self._renomear(
            operation_id=operation_id, item_id=fornecedor_id, nome=nome,
            esperado_revisao=esperado_revisao, esperado_cabeca=esperado_cabeca,
        )

    def alterar_situacao_fornecedor(self, *, operation_id: str, fornecedor_id: str, ativo: bool,
                                    esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        return self._alterar_situacao(
            operation_id=operation_id, item_id=fornecedor_id, ativo=ativo,
            esperado_revisao=esperado_revisao, esperado_cabeca=esperado_cabeca,
        )


class ServicoCategorias(_ServicoCatalogoSimples):
    _entidade = "categoria"
    _grupo = "categorias"
    _classe = domain.Categoria

    def listar_categorias(self, *, incluir_inativos: bool = True) -> ListaCatalogo:
        return self._listar(incluir_inativos=incluir_inativos)

    def cadastrar_categoria(self, *, operation_id: str, nome: str) -> Resultado:
        return self._cadastrar(operation_id=operation_id, nome=nome)

    def renomear_categoria(self, *, operation_id: str, categoria_id: str, nome: str,
                           esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        return self._renomear(
            operation_id=operation_id, item_id=categoria_id, nome=nome,
            esperado_revisao=esperado_revisao, esperado_cabeca=esperado_cabeca,
        )

    def alterar_situacao_categoria(self, *, operation_id: str, categoria_id: str, ativo: bool,
                                   esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        return self._alterar_situacao(
            operation_id=operation_id, item_id=categoria_id, ativo=ativo,
            esperado_revisao=esperado_revisao, esperado_cabeca=esperado_cabeca,
        )


class ServicoMeiosPagamento:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def listar_meios(self, *, incluir_inativos: bool = True) -> ListaMeios:
        _conferir_incluir_inativos(incluir_inativos)
        estado = self.repo.carregar()
        saida = []
        for m in estado.ledger.meios:
            if not incluir_inativos and not m.ativo:
                continue
            eh_cheque = domain.meio_e_cheque(m)
            elegivel = bool(m.ativo and m.natureza != "entrada" and not eh_cheque)
            saida.append(MeioPagamentoVisao(m.id, m.nome, m.natureza, m.ativo, m.tipo_instrumento, eh_cheque, elegivel))
        return ListaMeios(estado.revisao, estado.cabeca, tuple(saida))

    def inicializar_meios_padrao(self, *, operation_id: str) -> Resultado:
        domain.validate_id(operation_id)
        tipo = "inicializar_meios_padrao"
        pedido = {"catalogo": "padrao_v1"}

        def transformar(ledger):
            existentes = {m.nome.strip().casefold() for m in ledger.meios}
            novos = []
            ja_existentes = []
            for chave, nome, natureza, tipo_inst in MEIOS_PADRAO:
                if nome.strip().casefold() in existentes:
                    ja_existentes.append(nome)
                    continue
                mid = str(uuid5(UUID(operation_id), f"meio:{chave}"))
                novos.append(domain.MeioPagamento(mid, nome, natureza, True, tipo_inst))
            return (
                replace(ledger, meios=ledger.meios + tuple(novos)),
                {"inseridos": [m.nome for m in novos], "ja_existentes": ja_existentes},
            )

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo,
            request_hash=hash_pedido(tipo, pedido),
            transformar=transformar,
        )


from .servicos import hash_pedido  # noqa: E402
