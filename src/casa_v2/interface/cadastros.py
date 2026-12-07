"""Adaptadores da interface para os cadastros da M1: fornecedores, categorias, contas financeiras e meios de pagamento. Sem Flet.

Só convertem entradas e saídas: quem valida e grava é o serviço (``aplicacao/cadastros.py`` e
``aplicacao/contas_financeiras.py``), que recusa de novo o que a tela deixar passar. Os itens são identificados pelo ``id``
real; o nome é só rótulo (nomes repetidos são permitidos e o serviço os desambigua com ``(n)``). Renomear e mudar a situação
exigem a revisão e a cabeça da última lista vista, guardadas aqui; sem lista vista a operação é recusada e a tela recarrega.
Toda escrita passa por ``Intencao`` (um ``operation_id`` por intenção, nenhum envio em paralelo). Não há exclusão (FIN-02: ver
``docs/FIN02_CADASTROS.md``). A abertura
de conta é em duas etapas, como no serviço: prévia com as consequências e confirmação explícita.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Callable

from ..aplicacao.cadastros import MEIOS_PADRAO, chave_nome_meio, ServicoCategorias, ServicoFornecedores, ServicoMeiosPagamento
from ..aplicacao.contas_financeiras import PreviaAberturaConta, PreviaCorrecaoSaldoInicial, ServicoContasFinanceiras
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .fluxos import _preparar_intencao
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais, texto_pior_saldo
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
                       "parte do saldo da conta. O saldo inicial poderá ser corrigido depois, com motivo e registro; a data de abertura não muda.")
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


@dataclass(frozen=True)
class ResumoCorrecaoSaldo:
    nome: str
    saldo_anterior: str
    saldo_novo: str
    saldo_hoje_antes: str
    saldo_hoje_depois: str
    exige_confirmacao: bool
    aviso: str


class FluxoCorrecaoSaldoInicial:
    """RC-04: corrigir o saldo inicial de uma conta. Prévia do serviço (impacto no saldo, em toda data desde a abertura) e
    confirmação explícita; se o saldo ficar negativo, exige também a confirmação do risco."""

    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 intencao: Intencao | None = None):
        self._svc = ServicoContasFinanceiras(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._previa: PreviaCorrecaoSaldoInicial | None = None
        self.resumo: ResumoCorrecaoSaldo | None = None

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

    def solicitar_previa(self, *, conta_id: str | None, saldo: str, motivo: str) -> Desfecho:
        self.invalidar()
        if not conta_id:
            return Desfecho(False, "aviso", "Escolha uma conta da lista.")
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa = self._svc.previa_correcao_saldo_inicial(
                conta_id=conta_id, saldo_novo_centavos=converter_reais(saldo), motivo=motivo)
        except Exception as exc:
            return desfecho_de_erro(exc)
        conta = previa.contas[0]
        texto = (f"O saldo inicial da conta '{previa.nome}' passa de {formatar_reais(previa.saldo_anterior_centavos)} para "
                 f"{formatar_reais(previa.saldo_novo_centavos)}, e o saldo de hoje, de {formatar_reais(conta.hoje_antes)} para "
                 f"{formatar_reais(conta.hoje_depois)}. A data de abertura não muda e a correção fica registrada com o motivo.")
        if previa.exige_confirmacao:
            onde = texto_pior_saldo(previa.contas)
            texto += (f" Atenção: o saldo da conta ficará negativo{': ' + onde if onde else ''}. "
                      "Para corrigir, confirme o saldo negativo.")
        self._previa = previa
        self.resumo = ResumoCorrecaoSaldo(
            previa.nome, formatar_reais(previa.saldo_anterior_centavos), formatar_reais(previa.saldo_novo_centavos),
            formatar_reais(conta.hoje_antes), formatar_reais(conta.hoje_depois), previa.exige_confirmacao, texto)
        return Desfecho(True, "aviso" if previa.exige_confirmacao else "sucesso", "Confira o impacto e confirme a correção.")

    def confirmar(self, *, confirmou_saldo_negativo: bool = False) -> Desfecho:
        previa, resumo = self._previa, self.resumo
        if previa is None or resumo is None:
            return Desfecho(False, "aviso", "Veja a prévia antes de confirmar a correção.")
        if previa.exige_confirmacao and confirmou_saldo_negativo is not True:
            return Desfecho(False, "aviso", "Confirme o saldo negativo para corrigir o saldo inicial.")
        token = previa.token if previa.exige_confirmacao else None
        d, _ = rodar(self.intencao,
                     lambda op: self._svc.corrigir_saldo_inicial(operation_id=op, previa=previa, confirmacao=token),
                     lambda r: f"Saldo inicial da conta '{resumo.nome}' corrigido para {resumo.saldo_novo}.")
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
    natureza_chave: str = "ambos"     # entrada, saida ou ambos (o texto de ``natureza`` é só rótulo)
    editavel: bool = False            # comum e sem marca de cheque: pode ser renomeado
    natureza_editavel: bool = False   # editável e ainda sem pagamento nem entrada
    padrao: bool = False              # meio padrão do sistema (nome reservado com a natureza e o tipo do padrão)
    incompativel: bool = False        # nome reservado com natureza ou tipo diferentes do padrão


@dataclass(frozen=True)
class ListaMeiosVisao:
    itens: tuple[ItemMeio, ...]
    faltantes: tuple[str, ...]        # nomes do catálogo padrão que ainda não existem (sem distinguir maiúsculas)
    revisao: int = 0
    cabeca: str = ""


class AdaptadorMeios:
    def __init__(self, repo: RepositorioSqlite):
        self._svc = ServicoMeiosPagamento(repo)
        self._visao: tuple[int, str] | None = None

    def listar(self) -> ListaMeiosVisao:
        lista = self._svc.listar_meios(incluir_inativos=True)
        self._visao = (lista.revisao, lista.cabeca)
        em_uso = self._svc.meios_em_uso()
        bloqueados = domain.meios_com_indicio_de_cheque(self._svc.repo.carregar().ledger)
        itens = []
        for m in lista.itens:
            editavel = (m.tipo_instrumento == domain.TipoInstrumento.COMUM.value and m.id not in bloqueados
                        and not m.padrao and not m.incompativel_padrao)
            obs = (("Meio padrão do sistema. " if m.padrao else "") + "Ainda não tem fluxo nesta versão." if m.eh_cheque
                   else "Nome reservado, mas diferente do padrão: não pode ser editado." if m.incompativel_padrao
                   else "Meio padrão do sistema." if m.padrao
                   else "" if m.elegivel_pagamento_comum or not m.ativo
                   else "Só recebimento." if m.natureza == "entrada" else "")
            itens.append(ItemMeio(m.id, m.nome, _NATUREZA.get(m.natureza, m.natureza), _TIPO.get(m.tipo_instrumento, m.tipo_instrumento),
                                  "Ativo" if m.ativo else "Inativo", m.ativo, obs, m.natureza, editavel,
                                  editavel and m.id not in em_uso, m.padrao, m.incompativel_padrao))
        existentes = {chave_nome_meio(m.nome) for m in lista.itens}
        faltantes = tuple(nome for _, nome, _, _ in MEIOS_PADRAO if chave_nome_meio(nome) not in existentes)
        return ListaMeiosVisao(tuple(itens), faltantes, lista.revisao, lista.cabeca)

    def _precondicao(self):
        return self._visao

    def cadastrar(self, intencao: Intencao, nome: str, natureza: str | None) -> Desfecho:
        if not natureza:
            return Desfecho(False, "aviso", "Escolha o que o meio faz: recebe, paga ou ambos.")
        d, _ = rodar(intencao, lambda op: self._svc.cadastrar_meio(operation_id=op, nome=nome, natureza=natureza),
                     lambda r: "Meio de pagamento cadastrado.")
        return d

    def renomear(self, intencao: Intencao, meio_id: str | None, nome: str) -> Desfecho:
        if not meio_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.renomear_meio(
            operation_id=op, meio_id=meio_id, nome=nome, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "Nome do meio alterado.")
        return _sem_previa(d)

    def alterar_natureza(self, intencao: Intencao, meio_id: str | None, natureza: str | None) -> Desfecho:
        if not meio_id or not natureza:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.alterar_natureza_meio(
            operation_id=op, meio_id=meio_id, natureza=natureza, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "O que o meio faz foi alterado.")
        return _sem_previa(d)

    def alterar_situacao(self, intencao: Intencao, meio_id: str | None, ativo: bool) -> Desfecho:
        if not meio_id:
            return _ESCOLHA
        if self._visao is None:
            return _SEM_LISTA
        revisao, cabeca = self._visao
        d, _ = rodar(intencao, lambda op: self._svc.alterar_situacao_meio(
            operation_id=op, meio_id=meio_id, ativo=ativo, esperado_revisao=revisao, esperado_cabeca=cabeca),
            lambda r: "Meio ativado." if ativo else "Meio inativado.")
        return _sem_previa(d)

    def inicializar_padrao(self, intencao: Intencao) -> Desfecho:
        def texto(r) -> str:
            novos, antes = list(r.dados.get("inseridos", [])), list(r.dados.get("ja_existentes", []))
            ruins = list(r.dados.get("incompativeis", []))
            aviso = (f" Atenção: {', '.join(ruins)} já existe com natureza ou tipo diferentes do padrão e não foi alterado; "
                     "procure o suporte." if ruins else "")
            if not novos:
                return "Nada a incluir: todos os meios padrão já existiam." + aviso
            return f"{len(novos)} meio(s) incluído(s): {', '.join(novos)}." + (
                f" Já existiam e não foram alterados: {', '.join(antes)}." if antes else "") + aviso
        d, _ = rodar(intencao, lambda op: self._svc.inicializar_meios_padrao(operation_id=op), texto)
        return d
