"""Histórico financeiro por funcionário (DEV-01B3). Somente leitura: nada é gravado e nada é guardado.

A situação (ativo ou estornado) é DERIVADA do Ledger a cada consulta: um pagamento está estornado se existe um
``domain.Estorno`` para ele. Não há campo de estado a manter. O id do estorno é o ``operation_id`` da reversão
(ver ``estornos_funcionarios``); o da operação original é o ``operacao_id`` do pagamento.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .estornos_funcionarios import NATUREZA
from .pagamentos_funcionarios import _centavos

ATIVO, ESTORNADO = "ativo", "estornado"


@dataclass(frozen=True)
class ItemHistorico:
    funcionario_id: str
    funcionario_nome: str
    pagamento_id: str
    operacao_id: str                     # operação original do pagamento
    data: date
    valor_centavos: int
    conta_id: str
    conta_nome: str
    meio_id: str
    meio_nome: str
    categoria_id: str
    observacao: str
    corrige_id: str | None               # pagamento que este corrige, se houver
    situacao: str                        # "ativo" ou "estornado"
    estorno_data: date | None
    estorno_motivo: str | None
    estorno_operacao_id: str | None      # operation_id da reversão (é o id do estorno)


@dataclass(frozen=True)
class HistoricoFuncionario:
    funcionario_id: str
    nome: str
    ativo: bool
    revisao: int
    cabeca: str
    itens: tuple[ItemHistorico, ...]     # por data do pagamento e, na mesma data, pela ordem do Ledger


class ServicoHistoricoFuncionarios:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def historico(self, funcionario_id: str) -> HistoricoFuncionario:
        try:
            domain.validate_id(funcionario_id)
        except domain.ValidationError as exc:
            raise domain.ValidationError("funcionario_id: UUID canonico obrigatorio") from exc
        estado = self.repo.carregar()                       # Ledger, revisão e cabeça do MESMO instantâneo
        ledger = estado.ledger
        func = next((f for f in ledger.funcionarios if f.id == funcionario_id), None)
        if func is None:
            raise domain.ValidationError("historico funcionario: funcionario inexistente")
        obrigacoes = {o.id: o for o in ledger.obrigacoes if o.natureza == NATUREZA and o.funcionario_id == func.id}
        contas = {c.id: c.nome for c in ledger.contas}
        meios = {m.id: m.nome for m in ledger.meios}
        estornos = {e.pagamento_id: e for e in ledger.estornos}
        itens = []
        for p in ledger.pagamentos:
            ob = obrigacoes.get(p.obrigacao_id)
            if ob is None:
                continue
            e = estornos.get(p.id)
            itens.append(ItemHistorico(
                func.id, func.nome, p.id, p.operacao_id, p.data, _centavos(p.valor), p.conta_id, contas[p.conta_id],
                p.meio_id, meios[p.meio_id], ob.categoria_id, p.observacao, p.corrige_id,
                ESTORNADO if e else ATIVO, e.data if e else None, e.motivo if e else None, e.id if e else None))
        itens.sort(key=lambda i: i.data)                    # estável: preserva a ordem do Ledger na mesma data
        return HistoricoFuncionario(func.id, func.nome, func.ativo, estado.revisao, estado.cabeca, tuple(itens))
