"""Adaptadores da interface para os cadastros da M1: fornecedores, categorias, contas financeiras e meios de pagamento. Sem Flet.

Só convertem entradas e saídas: quem valida e grava é o serviço (``aplicacao/cadastros.py`` e
``aplicacao/contas_financeiras.py``), que recusa de novo o que a tela deixar passar. Os itens são identificados pelo ``id``
real; o nome é só rótulo (nomes repetidos são permitidos e o serviço os desambigua com ``(n)``). Renomear e mudar a situação
exigem a revisão e a cabeça da última lista vista, guardadas aqui; sem lista vista a operação é recusada e a tela recarrega.
Toda escrita passa por ``Intencao`` (um ``operation_id`` por intenção, nenhum envio em paralelo). Não há exclusão. A abertura
de conta é em duas etapas, como no serviço: prévia com as consequências e confirmação explícita.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Callable

from ..aplicacao.cadastros import MEIOS_PADRAO, ServicoCategorias, ServicoFornecedores, ServicoMeiosPagamento
from ..aplicacao.contas_financeiras import PreviaAberturaConta, ServicoContasFinanceiras
from ..persistencia.repositorio import RepositorioSqlite
from .fluxos import _preparar_intencao
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar

def _titulo(nome: str, rotulo: str) -> str:
    """O nome mais a numeração ``(n)`` do serviço quando há nomes repetidos; a situação aparece à parte na tela."""
    m = re.search(r" \((\d+)\)$", rotulo)
    return nome + (m.group(0) if m else "")


_SEM_LISTA = Desfecho(False, "aviso", "Atualize a lista antes de continuar.", recarregar=True)
_ESCOLHA = Desfecho(False, "aviso", "Escolha um item da lista.")


def _sem_previa(d: Desfecho) -> Desfecho:
    """Cadastros não têm prévia: a revisão obsoleta vira um pedido para reler a lista e tentar de novo."""
    if d.previa_obsoleta:
        return replace(d, mensagem="Os dados mudaram desde que a lista foi carregada. A lista foi atualizada; confira e "
                                   "tente de novo.", recarregar=True)
    return d


# ------------------------------------------------------------------ fornecedores e categorias (mesmo contrato)
@dataclass(frozen=True)
class ItemCatalogo:
    id: str
    nome: str
    ativo: bool
    rotulo: str                       # já desambiguado pelo serviço quando há nomes repetidos
    situacao: str                     # "Ativo" ou "Inativo"
    titulo: str                       # nome, com a numeração (n) se houver nomes repetidos


@dataclass(frozen=True)
class ListaCatalogoVisao:
    itens: tuple[ItemCatalogo, ...]
    revisao: int
    cabeca: str


class AdaptadorCatalogo:
    """``entidade`` é ``"fornecedor"`` ou ``"categoria"``: os dois serviços têm a mesma API, só muda o nome dos métodos."""

    def __init__(self, repo: RepositorioSqlite, entidade: str):
        if entidade not in ("fornecedor", "categoria"):
            raise ValueError("entidade: fornecedor ou categoria")
        self.entidade = entidade
        self._svc = ServicoFornecedores(repo) if entidade == "fornecedor" else ServicoCategorias(repo)
        self._plural = "fornecedores" if entidade == "fornecedor" else "categorias"
        self._visao: tuple[int, str] | None = None        # revisão e cabeça da última lista vista

    def listar(self) -> ListaCatalogoVisao:
        lista = getattr(self._svc, f"listar_{self._plural}")(incluir_inativos=True)
        self._visao = (lista.revisao, lista.cabeca)
        itens = tuple(ItemCatalogo(i.id, i.nome, i.ativo, i.rotulo, "Ativo" if i.ativo else "Inativo",
                                   _titulo(i.nome, i.rotulo)) for i in lista.itens)
        return ListaCatalogoVisao(itens, lista.revisao, lista.cabeca)

    def cadastrar(self, intencao: Intencao, nome: str) -> Desfecho:
        d, _ = rodar(intencao, lambda op: getattr(self._svc, f"cadastrar_{self.entidade}")(operation_id=op, nome=nome),
                     lambda r: "Fornecedor cadastrado." if self.entidade == "fornecedor" else "Categoria cadastrada.")
        return d

    def renomear(self, intencao: Intencao, item_id: str | None, nome: str) -> Desfecho:
        if not item_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: getattr(self._svc, f"renomear_{self.entidade}")(
            operation_id=op, nome=nome, esperado_revisao=revisao, esperado_cabeca=cabeca,
            **{f"{self.entidade}_id": item_id}), lambda r: "Nome alterado.")
        return _sem_previa(d)

    def alterar_situacao(self, intencao: Intencao, item_id: str | None, ativo: bool) -> Desfecho:
        if not item_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: getattr(self._svc, f"alterar_situacao_{self.entidade}")(
            operation_id=op, ativo=ativo, esperado_revisao=revisao, esperado_cabeca=cabeca,
            **{f"{self.entidade}_id": item_id}), lambda r: "Cadastro ativado." if ativo else "Cadastro inativado.")
        return _sem_previa(d)


# ------------------------------------------------------------------ contas financeiras
@dataclass(frozen=True)
class ItemConta:
    id: str
    nome: str
    tipo: str                         # "Caixa" ou "Banco"
    ativo: bool
    rotulo: str
    situacao: str                     # "Ativa" ou "Inativa"
    saldo_inicial: str                # o saldo de ABERTURA, não o saldo atual
    data_abertura: str
    titulo: str                       # nome, com a numeração (n) se houver nomes repetidos


@dataclass(frozen=True)
class ListaContasVisao:
    itens: tuple[ItemConta, ...]
    revisao: int
    cabeca: str


@dataclass(frozen=True)
class ResumoAbertura:
    nome: str
    tipo: str
    saldo_inicial: str
    data_abertura: str
    aviso: str


def data_de_abertura_sugerida(repo: RepositorioSqlite, hoje: Callable[[], date] = date.today) -> str:
    """Com data de corte, a conta só pode abrir nela (o serviço recusa outra); sem corte, hoje."""
    corte = repo.carregar().ledger.data_corte
    return formatar_data(corte if corte is not None else hoje())


class AdaptadorContas:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self._svc = ServicoContasFinanceiras(repo, hoje=hoje)
        self._visao: tuple[int, str] | None = None

    def listar(self) -> ListaContasVisao:
        lista = self._svc.listar_contas(incluir_inativos=True)
        self._visao = (lista.revisao, lista.cabeca)
        itens = tuple(ItemConta(c.id, c.nome, c.tipo.capitalize(), c.ativo, c.rotulo, "Ativa" if c.ativo else "Inativa",
                                formatar_reais(c.saldo_abertura_centavos), formatar_data(c.data_abertura),
                                _titulo(c.nome, c.rotulo))
                      for c in lista.itens)
        return ListaContasVisao(itens, lista.revisao, lista.cabeca)

    def renomear(self, intencao: Intencao, conta_id: str | None, nome: str) -> Desfecho:
        if not conta_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.renomear_conta(
            operation_id=op, conta_id=conta_id, nome=nome, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "Nome da conta alterado.")
        return _sem_previa(d)

    def alterar_situacao(self, intencao: Intencao, conta_id: str | None, ativo: bool) -> Desfecho:
        if not conta_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.alterar_situacao_conta(
            operation_id=op, conta_id=conta_id, ativo=ativo, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "Conta ativada." if ativo else "Conta inativada.")
        return _sem_previa(d)


class FluxoAberturaConta:
    """Abrir conta: prévia do serviço (com as consequências) e confirmação explícita, como nos pagamentos."""

    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 intencao: Intencao | None = None):
        self._svc = ServicoContasFinanceiras(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._previa: PreviaAberturaConta | None = None
        self.resumo: ResumoAbertura | None = None

    @property
    def tem_previa(self) -> bool:
        return self._previa is not None

    def invalidar(self) -> None:
        self._previa, self.resumo = None, None

    def reiniciar(self) -> Desfecho | None:
        self.invalidar()
        try:
            self.intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
        return None

    def solicitar_previa(self, *, nome: str, tipo: str | None, saldo: str, data: str) -> Desfecho:
        self.invalidar()
        if not tipo:
            return Desfecho(False, "aviso", "Escolha o tipo da conta.")
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa = self._svc.previa_abertura_conta(
                nome=nome, tipo=tipo, saldo_abertura_centavos=converter_reais(saldo), data_abertura=converter_data(data))
        except Exception as exc:
            return desfecho_de_erro(exc)
        self._previa = previa
        aviso_texto = (f"A conta '{previa.nome}' ({previa.tipo.capitalize()}) abrirá em {formatar_data(previa.data_abertura)} "
                       f"com saldo inicial de {formatar_reais(previa.saldo_abertura_centavos)}. Esse saldo passa a fazer "
                       "parte do saldo da conta. O saldo inicial e a data de abertura não poderão ser alterados depois.")
        self.resumo = ResumoAbertura(previa.nome, previa.tipo.capitalize(), formatar_reais(previa.saldo_abertura_centavos),
                                     formatar_data(previa.data_abertura), aviso_texto)
        return Desfecho(True, "aviso", "Confira as consequências e confirme a abertura.")

    def confirmar(self) -> Desfecho:
        previa, resumo = self._previa, self.resumo
        if previa is None or resumo is None:
            return Desfecho(False, "aviso", "Veja a prévia antes de confirmar a abertura.")
        d, _ = rodar(self.intencao, lambda op: self._svc.abrir_conta(operation_id=op, previa=previa),
                     lambda r: f"Conta '{resumo.nome}' aberta com saldo inicial de {resumo.saldo_inicial}.")
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d


# ------------------------------------------------------------------ meios de pagamento
_NATUREZA = {"ambos": "Recebe e paga", "saida": "Só paga", "entrada": "Só recebe"}
_TIPO = {"comum": "Comum", "cheque": "Cheque", "indeterminado": "A classificar"}


@dataclass(frozen=True)
class ItemMeio:
    id: str
    nome: str
    natureza: str
    tipo: str
    situacao: str
    ativo: bool
    observacao: str


@dataclass(frozen=True)
class ListaMeiosVisao:
    itens: tuple[ItemMeio, ...]
    faltantes: tuple[str, ...]        # nomes do catálogo padrão que ainda não existem (sem distinguir maiúsculas)


class AdaptadorMeios:
    def __init__(self, repo: RepositorioSqlite):
        self._svc = ServicoMeiosPagamento(repo)

    def listar(self) -> ListaMeiosVisao:
        lista = self._svc.listar_meios(incluir_inativos=True)
        itens = []
        for m in lista.itens:
            obs = ("Ainda não tem fluxo nesta versão." if m.eh_cheque
                   else "" if m.elegivel_pagamento_comum or not m.ativo
                   else "Só recebimento." if m.natureza == "entrada" else "")
            itens.append(ItemMeio(m.id, m.nome, _NATUREZA.get(m.natureza, m.natureza), _TIPO.get(m.tipo_instrumento, m.tipo_instrumento),
                                  "Ativo" if m.ativo else "Inativo", m.ativo, obs))
        existentes = {m.nome.strip().casefold() for m in lista.itens}
        faltantes = tuple(nome for _, nome, _, _ in MEIOS_PADRAO if nome.strip().casefold() not in existentes)
        return ListaMeiosVisao(tuple(itens), faltantes)

    def inicializar_padrao(self, intencao: Intencao) -> Desfecho:
        def texto(r) -> str:
            novos, antes = list(r.dados.get("inseridos", [])), list(r.dados.get("ja_existentes", []))
            if not novos:
                return "Nada a incluir: todos os meios padrão já existiam."
            return f"{len(novos)} meio(s) incluído(s): {', '.join(novos)}." + (
                f" Já existiam e não foram alterados: {', '.join(antes)}." if antes else "")
        d, _ = rodar(intencao, lambda op: self._svc.inicializar_meios_padrao(operation_id=op), texto)
        return d
