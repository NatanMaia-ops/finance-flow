"""Contas financeiras (M1): abertura auditável com saldo inicial e manutenção cadastral segura.

Abertura de conta é operação financeira em duas etapas (``previa_abertura_conta`` -> ``abrir_conta``), exigindo
configuração prévia da data de início da operação e respeitando ``HistoriaPendente``.
O saldo inicial e a data de abertura não podem ser alterados após a abertura.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Callable
from uuid import UUID, uuid5

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada
from ._valores import MAX_CENTAVOS, centavos_de_decimal, decimal_de_centavos
from .cadastros import conferir_cabeca, conferir_nome, conferir_revisao
from .configuracao import ServicoConfiguracaoOperacao
from .servicos import hash_pedido

TIPOS_CONTA = frozenset({"caixa", "banco"})


@dataclass(frozen=True)
class ContaFinanceiraVisao:
    id: str
    nome: str
    tipo: str
    saldo_abertura_centavos: int
    data_abertura: date
    ativo: bool
    rotulo: str


@dataclass(frozen=True)
class ListaContas:
    revisao: int
    cabeca: str
    itens: tuple[ContaFinanceiraVisao, ...]


@dataclass(frozen=True)
class PreviaAberturaConta:
    nome: str
    tipo: str
    saldo_abertura_centavos: int
    data_abertura: date
    referencia: date
    revisao: int
    cabeca: str


def _conferir_tipo_conta(tipo) -> str:
    if not isinstance(tipo, str):
        raise domain.ValidationError("conta.tipo: texto obrigatorio")
    norm = tipo.strip().lower()
    if norm not in TIPOS_CONTA:
        raise domain.ValidationError("conta.tipo: deve ser caixa ou banco")
    return norm


def _conferir_saldo_inicial(saldo_centavos) -> int:
    if type(saldo_centavos) is not int or saldo_centavos < 0 or saldo_centavos > MAX_CENTAVOS:
        raise domain.ValidationError("conta.saldo_abertura: inteiro nao negativo dentro do limite")
    return saldo_centavos


def _rotular_contas(selecionadas) -> tuple[ContaFinanceiraVisao, ...]:
    rotulos = [f"{c.nome} · {c.tipo.capitalize()} · {'Ativa' if c.ativo else 'Inativa'}" for c in selecionadas]
    total = {r: rotulos.count(r) for r in set(rotulos)}
    vistos: dict[str, int] = {}
    saida = []
    for c, r in zip(selecionadas, rotulos):
        vistos[r] = vistos.get(r, 0) + 1
        saida.append(ContaFinanceiraVisao(
            c.id,
            c.nome,
            c.tipo,
            centavos_de_decimal(c.saldo_abertura),
            c.data_abertura,
            c.ativo,
            r + (f" ({vistos[r]})" if total[r] > 1 else ""),
        ))
    return tuple(saida)


class ServicoContasFinanceiras:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje

    def _hoje_validado(self) -> date:
        hoje_atual = self._hoje()
        if type(hoje_atual) is not date:
            raise domain.ValidationError("relogio: deve devolver date")
        return hoje_atual

    def listar_contas(self, *, incluir_inativos: bool = True) -> ListaContas:
        if type(incluir_inativos) is not bool:
            raise domain.ValidationError("incluir_inativos: booleano obrigatorio")
        estado = self.repo.carregar()
        selecionadas = [c for c in estado.ledger.contas if incluir_inativos or c.ativo]
        return ListaContas(estado.revisao, estado.cabeca, _rotular_contas(selecionadas))

    def previa_abertura_conta(
        self,
        *,
        nome: str,
        tipo: str,
        saldo_abertura_centavos: int,
        data_abertura: date,
    ) -> PreviaAberturaConta:
        nome_aparado = conferir_nome(nome, "conta")
        tipo_norm = _conferir_tipo_conta(tipo)
        saldo = _conferir_saldo_inicial(saldo_abertura_centavos)
        if type(data_abertura) is not date:
            raise domain.ValidationError("conta.data_abertura: date obrigatorio")
        hoje_atual = self._hoje_validado()
        if data_abertura > hoje_atual:
            raise domain.ValidationError("conta.data_abertura: data futura")
        inicio = ServicoConfiguracaoOperacao(self.repo, hoje=self._hoje).exigir_inicio_operacao()
        if data_abertura < inicio.data:
            raise domain.ValidationError("conta.data_abertura: anterior ao inicio da operacao")

        estado = self.repo.carregar()
        domain.validate_ledger(estado.ledger)
        if estado.ledger.data_corte is not None and data_abertura != estado.ledger.data_corte:
            raise domain.ValidationError("conta.data_abertura: diferente do corte")
        return PreviaAberturaConta(
            nome=nome_aparado,
            tipo=tipo_norm,
            saldo_abertura_centavos=saldo,
            data_abertura=data_abertura,
            referencia=hoje_atual,
            revisao=estado.revisao,
            cabeca=estado.cabeca,
        )

    def abrir_conta(self, *, operation_id: str, previa: PreviaAberturaConta) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaAberturaConta):
            raise domain.ValidationError("previa: PreviaAberturaConta obrigatoria")
        nome_aparado = conferir_nome(previa.nome, "conta")
        tipo_norm = _conferir_tipo_conta(previa.tipo)
        saldo = _conferir_saldo_inicial(previa.saldo_abertura_centavos)
        if type(previa.data_abertura) is not date or type(previa.referencia) is not date:
            raise domain.ValidationError("previa: datas invalidas")
        esperado = conferir_revisao(previa.revisao)
        cabeca = conferir_cabeca(previa.cabeca)

        conta_id = str(uuid5(UUID(operation_id), "conta"))
        tipo_op = "abrir_conta_financeira"
        pedido = {
            "nome": nome_aparado,
            "tipo": tipo_norm,
            "saldo_abertura_centavos": saldo,
            "data_abertura": previa.data_abertura.isoformat(),
        }

        def transformar(ledger):
            hoje_atual = self._hoje_validado()
            if hoje_atual != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            if previa.data_abertura > hoje_atual:
                raise domain.ValidationError("conta.data_abertura: data futura")
            inicio = ServicoConfiguracaoOperacao(self.repo, hoje=self._hoje).exigir_inicio_operacao()
            if previa.data_abertura < inicio.data:
                raise domain.ValidationError("conta.data_abertura: anterior ao inicio da operacao")
            nova = domain.ContaFinanceira(
                id=conta_id,
                nome=nome_aparado,
                tipo=tipo_norm,
                saldo_abertura=decimal_de_centavos(saldo),
                data_abertura=previa.data_abertura,
                ativo=True,
            )
            return replace(ledger, contas=ledger.contas + (nova,)), {"conta_id": conta_id}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo_op,
            request_hash=hash_pedido(tipo_op, pedido),
            transformar=transformar,
            esperado_revisao=esperado,
            esperado_cabeca=cabeca,
        )

    def renomear_conta(
        self,
        *,
        operation_id: str,
        conta_id: str,
        nome: str,
        esperado_revisao: int,
        esperado_cabeca: str,
    ) -> Resultado:
        domain.validate_id(operation_id)
        domain.validate_id(conta_id)
        nome_aparado = conferir_nome(nome, "conta")
        esperado = conferir_revisao(esperado_revisao)
        cabeca = conferir_cabeca(esperado_cabeca)
        tipo_op = "renomear_conta_financeira"
        pedido = {"conta_id": conta_id, "nome": nome_aparado}

        def transformar(ledger):
            antiga = self._achar(ledger, conta_id)
            nova = replace(antiga, nome=nome_aparado)
            return self._trocar(ledger, nova), {"conta_id": conta_id, "nome": nome_aparado}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo_op,
            request_hash=hash_pedido(tipo_op, pedido),
            transformar=transformar,
            esperado_revisao=esperado,
            esperado_cabeca=cabeca,
        )

    def alterar_situacao_conta(
        self,
        *,
        operation_id: str,
        conta_id: str,
        ativo: bool,
        esperado_revisao: int,
        esperado_cabeca: str,
    ) -> Resultado:
        domain.validate_id(operation_id)
        domain.validate_id(conta_id)
        if type(ativo) is not bool:
            raise domain.ValidationError("conta.ativo: exige booleano")
        esperado = conferir_revisao(esperado_revisao)
        cabeca = conferir_cabeca(esperado_cabeca)
        tipo_op = "alterar_situacao_conta_financeira"
        pedido = {"conta_id": conta_id, "ativo": ativo}

        def transformar(ledger):
            antiga = self._achar(ledger, conta_id)
            if antiga.ativo is ativo:
                raise domain.ValidationError("conta: situacao ja e a solicitada")
            nova = replace(antiga, ativo=ativo)
            return self._trocar(ledger, nova), {"conta_id": conta_id, "ativo": ativo}

        return self.repo.executar(
            operation_id=operation_id,
            tipo=tipo_op,
            request_hash=hash_pedido(tipo_op, pedido),
            transformar=transformar,
            esperado_revisao=esperado,
            esperado_cabeca=cabeca,
        )

    @staticmethod
    def _achar(ledger: domain.Ledger, conta_id: str) -> domain.ContaFinanceira:
        item = next((c for c in ledger.contas if c.id == conta_id), None)
        if item is None:
            raise domain.ValidationError("conta: inexistente")
        return item

    @staticmethod
    def _trocar(ledger: domain.Ledger, nova: domain.ContaFinanceira) -> domain.Ledger:
        return replace(ledger, contas=tuple(nova if c.id == nova.id else c for c in ledger.contas))
