"""Adaptadores entre a interface e os serviços de Funcionários (B1), de cadastros auxiliares e do histórico (B3). Sem Flet.

Só convertem entradas e saídas: quem valida e grava é o serviço. Nenhum SQL aqui; a leitura passa por
``repo.carregar()`` (o instantâneo do repositório) e as escritas, pelos serviços aprovados. Valores saem como texto
brasileiro e também em centavos inteiros. Nada é guardado além da última lista vista (revisão e cabeça), que o
serviço exige para renomear e mudar a situação.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..aplicacao.funcionarios import ServicoFuncionarios
from ..aplicacao.historico_funcionarios import ESTORNADO, ServicoHistoricoFuncionarios
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .formatacao import formatar_data, formatar_reais
from .mensagens import Desfecho
from .submissao import Intencao, rodar


# ------------------------------------------------------------------ funcionários
@dataclass(frozen=True)
class ItemFuncionario:
    id: str
    nome: str
    ativo: bool
    rotulo: str
    situacao: str            # "Ativo" ou "Inativo"


@dataclass(frozen=True)
class ListaVisao:
    itens: tuple[ItemFuncionario, ...]
    revisao: int
    cabeca: str


class AdaptadorFuncionarios:
    def __init__(self, repo: RepositorioSqlite):
        self._svc = ServicoFuncionarios(repo)
        self._visao: tuple[int, str] | None = None     # revisão e cabeça da última lista vista

    def listar(self, *, incluir_inativos: bool = True) -> ListaVisao:
        lista = self._svc.listar_funcionarios(incluir_inativos=incluir_inativos)
        self._visao = (lista.revisao, lista.cabeca)
        itens = tuple(ItemFuncionario(f.id, f.nome, f.ativo, f.rotulo, "Ativo" if f.ativo else "Inativo")
                      for f in lista.funcionarios)
        return ListaVisao(itens, lista.revisao, lista.cabeca)

    def cadastrar(self, intencao: Intencao, nome: str) -> Desfecho:
        d, _ = rodar(intencao, lambda op: self._svc.cadastrar_funcionario(operation_id=op, nome=nome),
                     lambda r: "Funcionário cadastrado.")
        return d

    def renomear(self, intencao: Intencao, funcionario_id: str, nome: str) -> Desfecho:
        if self._visao is None:
            return Desfecho(False, "aviso", "Atualize a lista de funcionários antes de continuar.", recarregar=True)
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.renomear_funcionario(
            operation_id=op, funcionario_id=funcionario_id, nome=nome, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "Funcionário renomeado.")
        return d

    def alterar_situacao(self, intencao: Intencao, funcionario_id: str, ativo: bool) -> Desfecho:
        if self._visao is None:
            return Desfecho(False, "aviso", "Atualize a lista de funcionários antes de continuar.", recarregar=True)
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.alterar_situacao_funcionario(
            operation_id=op, funcionario_id=funcionario_id, ativo=ativo, esperado_revisao=revisao,
            esperado_cabeca=cabeca), lambda r: "Funcionário ativado." if ativo else "Funcionário inativado.")
        return d


# ------------------------------------------------------------------ cadastros auxiliares do pagamento
@dataclass(frozen=True)
class Opcao:
    id: str
    nome: str


@dataclass(frozen=True)
class Cadastros:
    contas: tuple[Opcao, ...]
    meios: tuple[Opcao, ...]
    categorias: tuple[Opcao, ...]


def cadastros_de_pagamento(repo: RepositorioSqlite) -> Cadastros:
    """Opções ativas para o formulário de pagamento. Só filtra o que a tela oferece (sem meios de cheque nem exclusivos
    de entrada); a decisão continua sendo do serviço, que recusa de novo o que for inadequado."""
    ledger = repo.carregar().ledger
    cheques = domain.meios_com_indicio_de_cheque(ledger)
    return Cadastros(
        tuple(Opcao(c.id, c.nome) for c in ledger.contas if c.ativo),
        tuple(Opcao(m.id, m.nome) for m in ledger.meios if m.ativo and m.natureza != "entrada" and m.id not in cheques),
        tuple(Opcao(c.id, c.nome) for c in ledger.categorias if c.ativo))


# ------------------------------------------------------------------ histórico
@dataclass(frozen=True)
class LinhaHistorico:
    pagamento_id: str
    operacao_original_id: str
    data: str
    valor: str
    valor_centavos: int
    conta: str
    meio: str
    observacao: str
    situacao: str                    # "Ativo" ou "Estornado"
    estornado: bool
    estorno_data: str | None
    estorno_motivo: str | None
    estorno_operacao_id: str | None
    pode_estornar: bool              # só o que está ativo; a regra final é do serviço de estorno


@dataclass(frozen=True)
class HistoricoVisao:
    funcionario_id: str
    nome: str
    ativo: bool
    linhas: tuple[LinhaHistorico, ...]
    total_pago: str                  # soma dos pagamentos ativos
    total_estornado: str


class AdaptadorHistorico:
    def __init__(self, repo: RepositorioSqlite):
        self._svc = ServicoHistoricoFuncionarios(repo)

    def consultar(self, funcionario_id: str) -> HistoricoVisao:
        h = self._svc.historico(funcionario_id)
        linhas = tuple(LinhaHistorico(
            i.pagamento_id, i.operacao_id, formatar_data(i.data), formatar_reais(i.valor_centavos), i.valor_centavos,
            i.conta_nome, i.meio_nome, i.observacao, "Estornado" if i.situacao == ESTORNADO else "Ativo",
            i.situacao == ESTORNADO, formatar_data(i.estorno_data) if i.estorno_data else None, i.estorno_motivo,
            i.estorno_operacao_id, i.situacao != ESTORNADO) for i in h.itens)
        pago = sum(i.valor_centavos for i in h.itens if i.situacao != ESTORNADO)
        estornado = sum(i.valor_centavos for i in h.itens if i.situacao == ESTORNADO)
        return HistoricoVisao(h.funcionario_id, h.nome, h.ativo, linhas, formatar_reais(pago), formatar_reais(estornado))
