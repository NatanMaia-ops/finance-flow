"""Adaptador da interface para o gerenciamento de pagamentos e obrigações (FIN-03). Sem Flet.

Reaproveita o padrão dos fluxos anteriores: a prévia é a do serviço (não escreve), vale só para o pedido exato que a gerou
e é descartada quando o serviço a considera obsoleta; a confirmação explícita (saldo negativo ou estorno em cadeia) é um
argumento de CADA chamada, nunca guardado; toda escrita passa por ``Intencao`` (um ``operation_id`` por intenção).

O estorno de pagamento de funcionário continua sendo o serviço da B3 (``ServicoEstornosFuncionarios``); as demais operações
são do ``ServicoGestaoFinanceira``. Quem decide e grava é o serviço: nada aqui calcula dinheiro.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao.estornos_funcionarios import PreviaEstorno, ServicoEstornosFuncionarios
from ..aplicacao.gestao_financeira import (AVISO_CATEGORIA, AVISO_VENCIMENTO, MOTIVO_ESTORNOS, PreviaGestao,
                                           ServicoGestaoFinanceira)
from ..persistencia.repositorio import RepositorioSqlite
from .fluxos import _preparar_intencao
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais, texto_pior_saldo
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar

ESTORNAR_FORNECEDOR = "estornar_fornecedor"
ESTORNAR_FUNCIONARIO = "estornar_funcionario"
CORRIGIR_FORNECEDOR = "corrigir_fornecedor"
CORRIGIR_FUNCIONARIO = "corrigir_funcionario"
EDITAR_OBRIGACAO = "editar_obrigacao"
CANCELAR_OBRIGACAO = "cancelar_obrigacao"
# FIN-05C: anulação e retificação retroativas (serviços da FIN-05B).
ANULAR_FORNECEDOR = "anular_fornecedor"
ANULAR_FUNCIONARIO = "anular_funcionario"
RETIFICAR_FORNECEDOR = "retificar_fornecedor"
RETIFICAR_FUNCIONARIO = "retificar_funcionario"
ANULACOES = (ANULAR_FORNECEDOR, ANULAR_FUNCIONARIO)
RETIFICACOES = (RETIFICAR_FORNECEDOR, RETIFICAR_FUNCIONARIO)
MODOS = (ESTORNAR_FORNECEDOR, ESTORNAR_FUNCIONARIO, CORRIGIR_FORNECEDOR, CORRIGIR_FUNCIONARIO, EDITAR_OBRIGACAO,
         CANCELAR_OBRIGACAO, *ANULACOES, *RETIFICACOES)
# Versão de fornecedor -> versão de funcionário de cada ação sobre pagamento (a tela pede pela de fornecedor).
DO_FUNCIONARIO = {ESTORNAR_FORNECEDOR: ESTORNAR_FUNCIONARIO, CORRIGIR_FORNECEDOR: CORRIGIR_FUNCIONARIO,
                  ANULAR_FORNECEDOR: ANULAR_FUNCIONARIO, RETIFICAR_FORNECEDOR: RETIFICAR_FUNCIONARIO}

_CAMPOS = {"descricao": "Descrição", "vencimento": "Vencimento", "categoria": "Categoria", "fornecedor": "Fornecedor",
           "valor": "Valor"}
EXPLICACAO_ESTORNO = ("Excluir um pagamento é estorná-lo: o valor volta ao saldo da conta na data informada. O registro "
                      "original e o histórico permanecem, e o saldo dos dias anteriores à data do estorno não muda.")
EXPLICACAO_CORRECAO = ("Corrigir é estornar o pagamento e registrar outro, os dois na mesma data. Para mudar a data de "
                       "um lançamento, use Retificar.")
EXPLICACAO_ANULACAO = ("Anular é para um pagamento lançado por engano: ele deixa de valer desde a data original, como se "
                       "não tivesse acontecido. A data da anulação é sempre a do pagamento e é definida pelo sistema. "
                       "O registro original continua no histórico; nada é apagado. Não é devolução de dinheiro pelo banco. "
                       "Saldos e resultados de períodos passados mudam.")
EXPLICACAO_RETIFICACAO = ("Retificar é para um pagamento lançado com dado errado (data, valor, conta ou meio): o original "
                          "deixa de valer desde a data dele e um pagamento substituto entra na data corrigida, que pode ser "
                          "anterior, igual ou posterior. Os dois ficam no histórico, ligados. Saldos e resultados de períodos "
                          "passados mudam.")
LIMITE_FUNCIONARIO = ("Pagamento de funcionário: nesta versão a data corrigida não pode ser anterior à data original.")


@dataclass(frozen=True)
class ResumoGestao:
    frase: str
    linhas: tuple[tuple[str, str], ...]          # (rótulo, texto): tudo vem do serviço
    aviso: str | None
    exige_confirmacao: bool
    rotulo_confirmacao: str | None


def _seta(antes: str, depois: str) -> str:
    return f"de {antes} para {depois}"      # sem seta: a fonte do navegador pode não ter o glifo


def _contas(previa: PreviaGestao) -> list[tuple[str, str]]:
    return [(f"Saldo hoje, {nome}", _seta(formatar_reais(a), formatar_reais(d))) for nome, a, d in previa.contas]


def linhas_pior_saldo(contas) -> list[tuple[str, str]]:
    """Negativo criado ou agravado pela operação em qualquer data relevante (FIN-04B), conta a conta, como o serviço calculou."""
    saida = []
    for c in contas:
        if getattr(c, "pior_data", None) is None:
            continue
        mais = f" ({c.ocorrencias} datas com saldo negativo)" if c.ocorrencias > 1 else ""
        saida.append((f"Pior saldo negativo, {c.nome}", _seta(formatar_reais(c.pior_antes), formatar_reais(c.pior_depois))
                      + f" em {formatar_data(c.pior_data)}" + mais))
    return saida


def _mudanca(campo: str, antes: str, depois: str) -> tuple[str, str]:
    if campo == "vencimento":
        antes, depois = formatar_data(date.fromisoformat(antes)), formatar_data(date.fromisoformat(depois))
    elif campo == "valor":
        antes, depois = formatar_reais(int(antes)), formatar_reais(int(depois))
    return _CAMPOS[campo], _seta(antes, depois)


_AVISOS_TELA = {
    AVISO_CATEGORIA: "Atenção: a categoria nova vale também para os pagamentos já feitos e pode reclassificar extratos "
                     "e relatórios de datas passadas. Valores e saldos não mudam.",
    AVISO_VENCIMENTO: "Atenção: o vencimento novo vale para toda a obrigação e pode alterar indicadores de atraso de "
                      "datas passadas. Valores e saldos não mudam.",
}


class FluxoGestao:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 intencao: Intencao | None = None):
        self._svc = ServicoGestaoFinanceira(repo, hoje=hoje)
        self._estorno_funcionario = ServicoEstornosFuncionarios(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._modo: str | None = None
        self._previa: PreviaGestao | PreviaEstorno | None = None
        self.resumo: ResumoGestao | None = None

    @property
    def tem_previa(self) -> bool:
        return self._previa is not None

    def invalidar(self) -> None:
        """A tela mudou um campo: a prévia (e qualquer confirmação) deixa de valer."""
        self._modo, self._previa, self.resumo = None, None, None

    def reiniciar(self) -> Desfecho | None:
        self.invalidar()
        try:
            self.intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
        return None

    # ------------------------------------------------------------------ prévia
    def solicitar_previa(self, modo: str, **c) -> Desfecho:
        self.invalidar()
        if modo not in MODOS:
            return Desfecho(False, "erro", "Operação desconhecida.")
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa, resumo = self._montar(modo, c)
        except Exception as exc:
            return desfecho_de_erro(exc)
        self._modo, self._previa, self.resumo = modo, previa, resumo
        return Desfecho(True, "aviso" if resumo.exige_confirmacao else "sucesso",
                        resumo.aviso or "Prévia pronta. Confira e confirme.")

    def _montar(self, modo: str, c: dict):
        if modo == ESTORNAR_FUNCIONARIO:
            p = self._estorno_funcionario.previa_estorno(
                funcionario_id=c["funcionario_id"], pagamento_id=c["pagamento_id"], data=converter_data(c["data"]),
                motivo=c.get("motivo", ""))
            linhas = (("Valor estornado", formatar_reais(p.valor_centavos)),
                      ("Saldo da conta hoje", _seta(formatar_reais(p.saldo_real_hoje_centavos),
                                                    formatar_reais(p.saldo_real_hoje_apos_centavos))))
            return p, ResumoGestao(f"Estornar {formatar_reais(p.valor_centavos)} em {formatar_data(p.data)}. "
                                   + EXPLICACAO_ESTORNO, linhas, None, False, None)
        svc = self._svc
        if modo in ANULACOES or modo in RETIFICACOES:
            return self._montar_retroativa(modo, c)
        if modo == ESTORNAR_FORNECEDOR:
            p = svc.previa_estorno_pagamento_fornecedor(pagamento_id=c["pagamento_id"], data=converter_data(c["data"]),
                                                        motivo=c.get("motivo", ""))
            v = p.valores
            linhas = [("Valor estornado", formatar_reais(v["valor"])), *_contas(p),
                      ("Em aberto da obrigação", _seta(formatar_reais(v["saldo_aberto_antes"]),
                                                       formatar_reais(v["saldo_aberto_depois"])))]
            frase = f"Estornar {formatar_reais(v['valor'])} em {formatar_data(date.fromisoformat(p.pedido['data']))}. " \
                    + EXPLICACAO_ESTORNO
        elif modo in (CORRIGIR_FORNECEDOR, CORRIGIR_FUNCIONARIO):
            comum = dict(pagamento_id=c["pagamento_id"], data=converter_data(c["data"]), motivo=c.get("motivo", ""),
                         conta_id=c["conta_id"], meio_id=c["meio_id"], valor_centavos=converter_reais(c["valor"]),
                         observacao=c.get("observacao", ""))
            if modo == CORRIGIR_FORNECEDOR:
                p = svc.previa_correcao_pagamento_fornecedor(**comum)
            else:
                p = svc.previa_correcao_pagamento_funcionario(
                    funcionario_id=c["funcionario_id"], categoria_id=c["categoria_id"], **comum)
            v = p.valores
            linhas = [("Pagamento original", formatar_reais(v["valor_antigo"])),
                      ("Pagamento corrigido", formatar_reais(v["valor_novo"])), *_contas(p)]
            if "saldo_aberto_antes" in v:
                linhas.append(("Em aberto da obrigação", _seta(formatar_reais(v["saldo_aberto_antes"]),
                                                               formatar_reais(v["saldo_aberto_depois"]))))
            frase = (f"Corrigir o pagamento em {formatar_data(date.fromisoformat(p.pedido['data']))}: estorna "
                     f"{formatar_reais(v['valor_antigo'])} e registra {formatar_reais(v['valor_novo'])}. " + EXPLICACAO_CORRECAO)
        elif modo == EDITAR_OBRIGACAO:
            p = svc.previa_edicao_obrigacao(
                obrigacao_id=c["obrigacao_id"], descricao=c.get("descricao", ""), vencimento=converter_data(c["vencimento"]),
                categoria_id=c["categoria_id"], fornecedor_id=c["fornecedor_id"], valor_centavos=converter_reais(c["valor"]))
            linhas = [_mudanca(*m) for m in p.mudancas]
            v = p.valores
            linhas.append(("Em aberto hoje", _seta(formatar_reais(v["saldo_aberto_antes"]),
                                                   formatar_reais(v["saldo_aberto_depois"]))))
            frase = "Alterar o cadastro da obrigação. Nenhum pagamento é alterado."
            aviso_edicao = chr(10).join(_AVISOS_TELA[x] for x in p.avisos) or None
        else:                                                                # CANCELAR_OBRIGACAO
            p = svc.previa_cancelamento_obrigacao(obrigacao_id=c["obrigacao_id"], data=converter_data(c["data"]),
                                                  motivo=c.get("motivo", ""))
            v = p.valores
            linhas = [("Valor da obrigação", formatar_reais(v["valor_original"])),
                      ("Em aberto hoje", formatar_reais(v["saldo_aberto_antes"]))]
            if p.n_estornos:
                linhas += [("Pagamentos que serão estornados", f"{p.n_estornos} ({formatar_reais(v['valor_estornado'])})"),
                           *_contas(p)]
                frase = (f"Cancelar a obrigação estorna {p.n_estornos} pagamento(s) no sistema, na mesma data, e recompõe "
                         "os saldos dos livros. Não é devolução de dinheiro: o registro original e o histórico permanecem. "
                         "Confirme apenas se o dinheiro realmente voltou ou se os pagamentos foram lançados por engano.")
            else:
                frase = "Cancelar a obrigação. Ela nunca teve pagamento efetivo; nenhum saldo muda."
        aviso, rotulo = (aviso_edicao if modo == EDITAR_OBRIGACAO else None), None
        if p.exige_confirmacao and p.motivo_confirmacao == MOTIVO_ESTORNOS:
            rotulo = (f"Confirmo estornar {p.n_estornos} pagamento(s) no sistema e cancelar a obrigação; "
                      "isso corresponde à realidade ou corrige um lançamento indevido")
            aviso = ("Atenção: este cancelamento estorna pagamentos nos livros e recompõe os saldos. "
                     "Não devolve dinheiro. Confirme para registrar.")
        elif p.exige_confirmacao:
            rotulo = "Confirmo o saldo negativo"
            aviso = "Atenção: o saldo da conta ficará negativo hoje. Para registrar, confirme o saldo negativo."
            if (ocorrencias := texto_pior_saldo(p.ocorrencias)):          # FIN-04B: negativo em data relevante, ainda que recomposto
                aviso = f"Atenção: o saldo da conta ficará negativo: {ocorrencias}. Para registrar, confirme o saldo negativo."
        return p, ResumoGestao(frase, tuple(linhas), aviso, p.exige_confirmacao, rotulo)

    def _montar_retroativa(self, modo: str, c: dict):
        """Anulação ou retificação (FIN-05B). Datas, valores, contas e negativos vêm da prévia do serviço, sem recálculo; a
        confirmação explícita é sempre exigida aqui (muda o passado), e o token só vai ao serviço quando ele o exige."""
        svc = self._svc
        if modo in ANULACOES:
            if modo == ANULAR_FORNECEDOR:
                p = svc.previa_anulacao_pagamento_fornecedor(pagamento_id=c["pagamento_id"], motivo=c.get("motivo", ""))
            else:
                p = svc.previa_anulacao_pagamento_funcionario(funcionario_id=c["funcionario_id"],
                                                             pagamento_id=c["pagamento_id"], motivo=c.get("motivo", ""))
            v, d = p.valores, p.datas
            linhas = [("Data do pagamento original", formatar_data(d["original"])),
                      ("Data da anulação (definida pelo sistema)", formatar_data(d["anulacao"])),
                      ("Valor anulado", formatar_reais(v["valor"])), *_contas(p)]
            if "saldo_aberto_antes" in v:
                linhas.append(("Em aberto da obrigação", _seta(formatar_reais(v["saldo_aberto_antes"]),
                                                               formatar_reais(v["saldo_aberto_depois"]))))
            frase = (f"Anular o pagamento de {formatar_reais(v['valor'])} de {formatar_data(d['original'])}. "
                     + EXPLICACAO_ANULACAO)
            # rótulo curto (a homologação viu o longo cortado a 1280 px); a consequência completa está no aviso e na prévia
            rotulo = f"Confirmo anular este pagamento desde {formatar_data(d['original'])} (muda períodos passados)"
        else:
            comum = dict(pagamento_id=c["pagamento_id"], data=converter_data(c["data"]), motivo=c.get("motivo", ""),
                         conta_id=c["conta_id"], meio_id=c["meio_id"], valor_centavos=converter_reais(c["valor"]),
                         observacao=c.get("observacao", ""))
            if modo == RETIFICAR_FORNECEDOR:
                p = svc.previa_retificacao_pagamento_fornecedor(**comum)
            else:
                p = svc.previa_retificacao_pagamento_funcionario(
                    funcionario_id=c["funcionario_id"], categoria_id=c["categoria_id"], **comum)
            v, d = p.valores, p.datas
            linhas = [("Data original", formatar_data(d["original"])),
                      ("Data corrigida", formatar_data(d["substituto"])),
                      ("Valor original", formatar_reais(v["valor_antigo"])),
                      ("Valor corrigido", formatar_reais(v["valor_novo"])), *_contas(p)]
            if "saldo_aberto_antes" in v:
                linhas.append(("Em aberto da obrigação", _seta(formatar_reais(v["saldo_aberto_antes"]),
                                                               formatar_reais(v["saldo_aberto_depois"]))))
            linhas += linhas_pior_saldo(p.ocorrencias)
            frase = (f"Retificar o pagamento de {formatar_data(d['original'])}: o original deixa de valer desde essa data e "
                     f"um substituto de {formatar_reais(v['valor_novo'])} entra em {formatar_data(d['substituto'])}. "
                     + EXPLICACAO_RETIFICACAO)
            rotulo = f"Confirmo retificar este pagamento desde {formatar_data(d['original'])} (muda períodos passados)"
        aviso = ("Atenção: esta operação altera saldos e resultados de períodos passados. O registro original continua no "
                 "histórico.")
        if p.exige_confirmacao:                                   # FIN-04B/05B: negativo em data relevante (ou hoje)
            ocorrencias = texto_pior_saldo(p.ocorrencias)
            aviso = (f"Atenção: o saldo ficará negativo: {ocorrencias}. " if ocorrencias
                     else "Atenção: o saldo da conta ficará negativo hoje. ") + aviso
            rotulo += " e o saldo negativo"
        return p, ResumoGestao(frase, tuple(linhas), aviso, True, rotulo)

    # ------------------------------------------------------------------ confirmação
    def confirmar(self, *, confirmou: bool = False) -> Desfecho:
        previa, resumo, modo = self._previa, self.resumo, self._modo
        if previa is None or resumo is None or modo is None:
            return Desfecho(False, "aviso", "Gere a prévia antes de confirmar.")
        if resumo.exige_confirmacao and confirmou is not True:
            return Desfecho(False, "aviso", "Marque a confirmação para registrar.")
        if modo == ESTORNAR_FUNCIONARIO:
            d, _ = rodar(self.intencao, lambda op: self._estorno_funcionario.registrar_estorno(operation_id=op, previa=previa),
                         lambda r: f"Pagamento estornado em {formatar_data(previa.data)}. O registro original foi mantido.")
        else:
            token = previa.token_confirmacao if resumo.exige_confirmacao else None
            d, _ = rodar(self.intencao,
                         lambda op: self._svc.confirmar(operation_id=op, previa=previa, confirmacao=token),
                         lambda r: _texto_sucesso(modo, previa, r))
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d


def _data_dos_dados(dados: dict, chave: str) -> str:
    return formatar_data(date.fromisoformat(dados[chave]))


def _texto_sucesso(modo: str, previa: PreviaGestao, resultado=None) -> str:
    # FIN-05C: anulação e retificação descrevem o que o SERVIÇO devolveu (``Resultado.dados``), nunca a prévia; no replay os
    # dados são os da operação já concluída, e ``rodar`` antepõe que nada foi duplicado.
    if modo in ANULACOES or modo in RETIFICACOES:
        dados = dict(getattr(resultado, "dados", {}) or {})
        replay = getattr(resultado, "replay", False) is True
        try:
            valor = formatar_reais(int(dados["valor_centavos"]))
            if modo in ANULACOES:
                feito = (f"Pagamento de {valor} de {_data_dos_dados(dados, 'data')} anulado desde a data original. "
                         "O registro original foi mantido.")
            else:
                feito = (f"Pagamento de {_data_dos_dados(dados, 'data_original')} retificado: o substituto de {valor} "
                         f"está em {_data_dos_dados(dados, 'data')}. O registro original foi mantido.")
        except (KeyError, TypeError, ValueError):
            feito = "Operação concluída. Confira o histórico."
        return ("Situação registrada anteriormente: " + feito) if replay else feito
    if modo == ESTORNAR_FORNECEDOR:
        return "Pagamento estornado. O registro original foi mantido e a obrigação voltou a refletir o saldo."
    if modo in (CORRIGIR_FORNECEDOR, CORRIGIR_FUNCIONARIO):
        return "Pagamento corrigido: o anterior foi estornado e o novo registrado, na mesma operação."
    if modo == EDITAR_OBRIGACAO:
        return "Obrigação atualizada."
    return ("Obrigação cancelada e pagamentos estornados." if previa.n_estornos else "Obrigação cancelada.")


# ------------------------------------------------------------------ contexto de leitura para preencher o painel (sem escrita)
@dataclass(frozen=True)
class ContextoPagamento:
    pagamento_id: str
    obrigacao_id: str
    funcionario: bool
    funcionario_id: str | None
    conta_id: str
    meio_id: str
    categoria_id: str
    valor_centavos: int
    observacao: str
    data: date
    estornado: bool
    cheque: bool


@dataclass(frozen=True)
class LinhaDetalhePagamento:
    data: str
    valor: str
    conta: str
    meio: str
    situacao: str


@dataclass(frozen=True)
class ContextoObrigacao:
    obrigacao_id: str
    descricao: str
    vencimento: date
    valor_centavos: int
    fornecedor_id: str
    categoria_id: str
    cancelada: bool
    tem_pagamentos: bool
    pagamentos: tuple[LinhaDetalhePagamento, ...]
    opcoes_fornecedor: tuple[tuple[str, str], ...]      # (id, nome), com o atual mesmo se inativo
    opcoes_categoria: tuple[tuple[str, str], ...]


def contexto_de_pagamento(repo: RepositorioSqlite, pagamento_id: str) -> ContextoPagamento:
    from ..dominio import domain
    ledger = repo.carregar().ledger
    p = next((x for x in ledger.pagamentos if x.id == pagamento_id), None)
    if p is None:
        raise domain.ValidationError("pagamento: inexistente")
    ob = next(o for o in ledger.obrigacoes if o.id == p.obrigacao_id)
    meio = next(m for m in ledger.meios if m.id == p.meio_id)
    return ContextoPagamento(
        p.id, ob.id, ob.natureza == "pagamento_avulso_funcionario", ob.funcionario_id, p.conta_id, p.meio_id,
        ob.categoria_id, int(p.valor * 100), p.observacao, p.data, any(e.pagamento_id == p.id for e in ledger.estornos),
        domain.meio_e_cheque(meio) or meio.id in domain.meios_com_indicio_de_cheque(ledger))


def contexto_de_obrigacao(repo: RepositorioSqlite, obrigacao_id: str) -> ContextoObrigacao:
    from ..dominio import domain
    ledger = repo.carregar().ledger
    ob = next((o for o in ledger.obrigacoes if o.id == obrigacao_id), None)
    if ob is None:
        raise domain.ValidationError("obrigacao: inexistente")
    estornos = {e.pagamento_id: e for e in ledger.estornos}
    contas, meios = {c.id: c.nome for c in ledger.contas}, {m.id: m.nome for m in ledger.meios}
    linhas = []
    for p in sorted((x for x in ledger.pagamentos if x.obrigacao_id == ob.id), key=lambda x: x.data):
        e = estornos.get(p.id)
        situacao = f"Estornado em {formatar_data(e.data)}" if e else "Efetivo"
        linhas.append(LinhaDetalhePagamento(formatar_data(p.data), formatar_reais(int(p.valor * 100)), contas[p.conta_id],
                                            meios[p.meio_id], situacao))
    forn = tuple((f.id, f.nome + ("" if f.ativo else " (inativo)")) for f in ledger.fornecedores if f.ativo or f.id == ob.fornecedor_id)
    cat = tuple((c.id, c.nome + ("" if c.ativo else " (inativa)")) for c in ledger.categorias if c.ativo or c.id == ob.categoria_id)
    return ContextoObrigacao(ob.id, ob.descricao, ob.vencimento, int(ob.valor_original * 100), ob.fornecedor_id or "",
                             ob.categoria_id, ob.estado_operacional == "cancelada", bool(linhas) or ob.pago_antes_corte != 0,
                             tuple(linhas), forn, cat)


def ids_obrigacoes_com_cheque(repo: RepositorioSqlite) -> frozenset[str]:
    """Obrigações com pagamento em cheque: o cancelamento (que estorna) não é oferecido para elas nesta versão."""
    from ..dominio import domain
    ledger = repo.carregar().ledger
    cheques = domain.meios_com_indicio_de_cheque(ledger) | {m.id for m in ledger.meios if domain.meio_e_cheque(m)}
    return frozenset(p.obrigacao_id for p in ledger.pagamentos if p.meio_id in cheques)
