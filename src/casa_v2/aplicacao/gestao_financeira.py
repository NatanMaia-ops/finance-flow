"""Gerenciamento de pagamentos e obrigações (FIN-03): estorno e correção de pagamento, edição e cancelamento de obrigação.

Nada aqui muda o domínio nem o esquema. Tudo vira acréscimos (``Estorno``, ``Pagamento``, ``Operacao``) ou alterações por id
de ``Obrigacao`` (tabela não imutável), sempre dentro de UMA chamada de ``RepositorioSqlite.executar``: a operação composta é
atômica (ou tudo, ou nada), com ``validate_ledger`` antes do COMMIT, replay por ``operation_id`` + ``request_hash``,
precondição de revisão e cabeça, auditoria encadeada e testemunha. Nenhum fato financeiro é apagado nem editado: o estorno é um
registro novo, e o pagamento original permanece.

Semântica temporal (decisão desta etapa, ver ``docs/FIN03_PAGAMENTOS_OBRIGACOES.md``):

* **Estorno**: desfaz um pagamento que de fato ocorreu. O dinheiro volta ao saldo da conta na **data do estorno** (hoje ou
  anterior, nunca antes do pagamento, nunca futura). O saldo entre a data do pagamento e a do estorno continua mostrando a
  saída: a história não é reescrita.
* **Correção** (FIN-03): estorno + novo pagamento **na mesma data**, a "data da correção". Um pagamento novo com data
  anterior à do estorno duplicaria a saída nos saldos históricos da conta; por isso a correção não muda a data do lançamento.
  Mudar a data é a retificação, que estorna o original na data DELE.
* **Anulação** (FIN-05B): estorno integral na **data do próprio pagamento**, escolhida pelo serviço (o pedido não tem data).
  O efeito some em todas as datas; relatórios de períodos passados mudam.
* **Retificação** (FIN-05B): anulação do original na sua data + pagamento substituto (``corrige_id``) na data corrigida, numa
  única operação. Fornecedor: data anterior, igual ou posterior. Funcionário: igual ou posterior (o domínio exige estorno não
  posterior ao substituto; data anterior fica para a FIN-06B). Ver ``docs/FIN05_GERENCIAMENTO_RETROATIVO.md``.
* **Cancelamento** de obrigação com pagamentos: estorna todos os pagamentos efetivos e cancela, tudo na mesma data.

Cada operação tem prévia (sem escrita) e confirmação. A prévia só vale para o estado em que foi gerada; dentro da transação tudo é
recalculado do Ledger. Há confirmação explícita (token amarrado ao pedido, ao dia e ao estado) quando o saldo projetado da conta
fica negativo hoje, quando o resultado líquido da correção cria ou agrava saldo negativo em qualquer data entre a efetiva e
hoje (FIN-04B, ``_saldos_temporais``), ou quando o cancelamento estorna pagamentos.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from typing import Callable, Mapping
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada, agora_utc
from ._valores import centavos_de_decimal as _centavos, decimal_de_centavos as _decimal
from ._previa_canonica import congelar_mapa, conferir_conteudo
from ._saldos_temporais import ContaAfetada, avaliar_contas, chave_do_saldo, id_provisorio
from .estornos_funcionarios import _analisar as _analisar_estorno_funcionario
from .movimentacoes import (MAX_DESCRICAO, _achar, _analisar_pagamento, _data, _exigir_ativo, _hoje_de, _id, _texto,
                            _valor)
from .pagamentos_funcionarios import (CONDICAO_TECNICA, DESCRICAO_TECNICA, _HEX64, ConfirmacaoDeSaldoNegativoInvalida,
                                      _analisar as _analisar_funcionario, _pedido_canonico as _pedido_func)
from .servicos import hash_pedido

MAX_MOTIVO = 500
NATUREZA_FUNCIONARIO = "pagamento_avulso_funcionario"

ESTORNO_FORNECEDOR = "estornar_pagamento_fornecedor"
CORRECAO_FORNECEDOR = "corrigir_pagamento_fornecedor"
EDICAO_OBRIGACAO = "editar_obrigacao_fornecedor"
CANCELAMENTO_OBRIGACAO = "cancelar_obrigacao_fornecedor"
CORRECAO_FUNCIONARIO = "corrigir_pagamento_funcionario"
# FIN-05B: anulação (estorno integral na data do próprio registro, escolhida pelo serviço) e retificação (anulação + substituto
# na data corrigida, numa única operação). Tipos próprios: a distinção fica na auditoria e em ``operacao_registrada``.
ANULACAO_FORNECEDOR = "anular_pagamento_fornecedor"
RETIFICACAO_FORNECEDOR = "retificar_pagamento_fornecedor"
ANULACAO_FUNCIONARIO = "anular_pagamento_funcionario"
RETIFICACAO_FUNCIONARIO = "retificar_pagamento_funcionario"
TIPOS = frozenset({ESTORNO_FORNECEDOR, CORRECAO_FORNECEDOR, EDICAO_OBRIGACAO, CANCELAMENTO_OBRIGACAO, CORRECAO_FUNCIONARIO,
                   ANULACAO_FORNECEDOR, RETIFICACAO_FORNECEDOR, ANULACAO_FUNCIONARIO, RETIFICACAO_FUNCIONARIO})

AVISO_CATEGORIA = ("A categoria vale para toda a obrigacao: os pagamentos ja feitos passam a aparecer na categoria nova, "
                   "inclusive em extratos e relatorios de datas passadas. Valores e saldos das contas nao mudam.")
AVISO_VENCIMENTO = ("O vencimento vale para toda a obrigacao: indicadores de atraso de datas passadas podem mudar. "
                    "Valores e saldos das contas nao mudam.")

MOTIVO_SALDO_NEGATIVO = "saldo_negativo"
MOTIVO_ESTORNOS = "estornos"


@dataclass(frozen=True)
class PreviaGestao:
    """Prévia de qualquer operação de gestão. ``valores`` está em centavos; ``mudancas`` só na edição de obrigação."""
    tipo: str
    pedido: Mapping                                    # somente leitura (MappingProxyType), copia propria da previa
    referencia: date                                   # "hoje" do relógio injetado, na hora da prévia
    revisao: int
    cabeca: str
    valores: Mapping = field(default_factory=dict)     # rótulo técnico -> centavos (MappingProxyType, cópia própria; R2)
    contas: tuple = ()                                 # (nome da conta, saldo hoje antes, saldo hoje depois), em centavos
    mudancas: tuple = ()                               # (campo, antes, depois), textos
    n_estornos: int = 0
    exige_confirmacao: bool = False
    motivo_confirmacao: str | None = None
    token_confirmacao: str | None = None
    avisos: tuple = ()                                 # consequencias historicas da edicao de obrigacao (textos)
    selo: str = ""                                     # integridade do pedido apresentado; ver _selo
    ocorrencias: tuple[ContaAfetada, ...] = ()         # FIN-04B: contas com saldo negativo criado/agravado em data relevante
    datas: Mapping = field(default_factory=dict)       # FIN-05B: "original", "anulacao", "substituto" -> date (anular/retificar)


@dataclass(frozen=True)
class _Efeito:
    novo: domain.Ledger
    dados: dict
    valores: dict
    contas: tuple = ()
    mudancas: tuple = ()
    n_estornos: int = 0
    avisos: tuple = ()
    projetado_hoje: int | None = None                  # saldo projetado de hoje da conta que paga, se houver novo pagamento
    ocorrencias: tuple = ()                            # FIN-04B: ContaAfetada de todas as contas da operação composta
    pior: int | None = None                            # FIN-04B: menor saldo negativo criado/agravado em qualquer data relevante
    datas: dict = field(default_factory=dict)          # FIN-05B: datas do registro original, da anulação e do substituto

    @property
    def motivo_confirmacao(self) -> str | None:
        # Regra anterior (saldo projetado de hoje do novo pagamento < 0) preservada; a temporal (FIN-04B) só acrescenta.
        if (self.projetado_hoje is not None and self.projetado_hoje < 0) or self.pior is not None:
            return MOTIVO_SALDO_NEGATIVO
        return MOTIVO_ESTORNOS if self.n_estornos else None

    @property
    def chave_saldo(self) -> int | None:
        """Valor que amarra o token do saldo negativo: o menor saldo negativo, de hoje ou de qualquer data relevante."""
        return chave_do_saldo(self.projetado_hoje, self.pior)


def _token(tipo: str, pedido: dict, referencia: date, motivo: str, chave: int, revisao: int, cabeca: str) -> str:
    """Amarra a confirmação ao pedido, ao dia, ao motivo, ao valor que a exige e ao estado consultado. Amarra; não autentica."""
    return hash_pedido("confirmacao_gestao", {"operacao": tipo, "pedido": pedido, "referencia": referencia.isoformat(),
                                              "motivo": motivo, "chave": chave, "revisao": revisao, "cabeca": cabeca})


def _selo(tipo: str, pedido) -> str:
    """Integridade do pedido apresentado na previa: a confirmacao so executa exatamente o que foi mostrado.
    Vale para toda operacao, tenha ou nao token de confirmacao. Amarra; nao autentica."""
    return hash_pedido("selo_previa_gestao", {"operacao": tipo, "pedido": dict(pedido)})


def _congelar(pedido: dict) -> Mapping:
    """Copia propria e somente leitura do pedido. Os valores do pedido sao todos escalares imutaveis (str, int);
    qualquer outra coisa (lista, dict, objeto) e recusada, para que nenhuma estrutura mutavel fique compartilhada."""
    if any(type(v) not in (str, int) for v in pedido.values()):
        raise domain.ValidationError("previa: pedido invalido")
    return MappingProxyType(dict(pedido))


def _motivo(valor, nome: str = "motivo") -> str:
    """Motivo obrigatório, aparado, até 500 caracteres. ``nome`` só muda o prefixo da mensagem (a tela traduz)."""
    if not isinstance(valor, str):
        raise domain.ValidationError(f"{nome}: texto obrigatorio")
    if len(valor) > MAX_MOTIVO:
        raise domain.ValidationError(f"{nome}: acima de {MAX_MOTIVO} caracteres")
    aparado = valor.strip()
    if not aparado:
        raise domain.ValidationError(f"{nome}: obrigatorio")
    return aparado


def _saldo(ledger: domain.Ledger, conta_id: str, dia: date) -> Decimal:
    return calc.saldo_real(ledger, conta_id, dia, validar=False, indice=calc.construir_indice(ledger))


def _aberto(ledger: domain.Ledger, obrigacao_id: str, dia: date) -> Decimal:
    return calc.saldo_aberto(ledger, obrigacao_id, dia, validar=False, indice=calc.construir_indice(ledger))


def _pagamento(ledger: domain.Ledger, pagamento_id: str) -> domain.Pagamento:
    p = next((x for x in ledger.pagamentos if x.id == pagamento_id), None)
    if p is None:
        raise domain.ValidationError("pagamento: inexistente")
    return p


def _estorno(ledger: domain.Ledger, pagamento: domain.Pagamento, dia: date, motivo: str, estorno_id: str,
             hoje: date) -> domain.Estorno:
    """Regras do estorno integral: um por pagamento, nunca futuro, nunca antes do pagamento, nunca em cheque."""
    if any(e.pagamento_id == pagamento.id for e in ledger.estornos):
        raise domain.ValidationError("estorno: pagamento ja estornado")
    if dia > hoje:
        raise domain.ValidationError("estorno: data futura")
    if dia < pagamento.data:
        raise domain.ValidationError("estorno: anterior a data do pagamento")
    meio = next(m for m in ledger.meios if m.id == pagamento.meio_id)
    if domain.meio_e_cheque(meio) or meio.id in domain.meios_com_indicio_de_cheque(ledger):
        raise domain.ValidationError("estorno: pagamento em cheque nao e tratado nesta etapa")
    return domain.Estorno(estorno_id, pagamento.id, dia, pagamento.valor, motivo)


def _obrigacao_fornecedor(ledger: domain.Ledger, obrigacao_id: str) -> domain.Obrigacao:
    ob = _achar(ledger.obrigacoes, obrigacao_id, "obrigacao")
    if not calc.obrigacao_de_fornecedor(ob):
        raise domain.ValidationError("obrigacao: nao e de fornecedor")
    return ob


def _ids(operation_id: str, *nomes: str) -> tuple[str, ...]:
    uid = UUID(operation_id)
    return tuple(str(uuid5(uid, n)) for n in nomes)


# ------------------------------------------------------------------ construtores de efeito (um por tipo)
def _fx_estorno_fornecedor(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    pag = _pagamento(ledger, pedido["pagamento_id"])
    ob = _obrigacao_fornecedor(ledger, pag.obrigacao_id)
    (estorno_id,) = _ids(op, "estorno")
    est = _estorno(ledger, pag, dia, pedido["motivo"], estorno_id, hoje)
    novo = replace(ledger, estornos=ledger.estornos + (est,))
    domain.validate_ledger(novo)
    conta = next(c for c in ledger.contas if c.id == pag.conta_id)
    antes, depois = _saldo(ledger, conta.id, hoje), _saldo(novo, conta.id, hoje)
    return _Efeito(
        novo, {"estorno_id": estorno_id, "pagamento_id": pag.id, "obrigacao_id": ob.id,
               "valor_centavos": _centavos(pag.valor), "data": pedido["data"]},
        {"valor": _centavos(pag.valor), "saldo_aberto_antes": _centavos(_aberto(ledger, ob.id, hoje)),
         "saldo_aberto_depois": _centavos(_aberto(novo, ob.id, hoje))},
        ((conta.nome, _centavos(antes), _centavos(depois)),))


def _ids_livres(ledger: domain.Ledger, operation_id: str, *nomes: str) -> tuple[str, ...]:
    """Ids derivados do ``operation_id`` (como ``_ids``), cada um comprovadamente ausente do Ledger (FIN-04B-R2): na prévia o
    ``operation_id`` é fixo, e um registro existente com o mesmo id seria descartado por ``construir_indice``."""
    return tuple(id_provisorio(ledger, i) for i in _ids(operation_id, *nomes))


def _fx_anulacao_fornecedor(ledger, pedido, hoje, op) -> _Efeito:
    """Anulação: estorno integral na data do PRÓPRIO pagamento (o chamador não escolhe a data). Só devolve dinheiro."""
    domain.validate_ledger(ledger)
    pag = _pagamento(ledger, pedido["pagamento_id"])
    ob = _obrigacao_fornecedor(ledger, pag.obrigacao_id)
    (estorno_id,) = _ids_livres(ledger, op, "anulacao")
    est = _estorno(ledger, pag, pag.data, pedido["motivo"], estorno_id, hoje)
    novo = replace(ledger, estornos=ledger.estornos + (est,))
    domain.validate_ledger(novo)
    return _Efeito(
        novo, {"estorno_id": estorno_id, "pagamento_id": pag.id, "obrigacao_id": ob.id,
               "valor_centavos": _centavos(pag.valor), "data": pag.data.isoformat()},
        {"valor": _centavos(pag.valor), "saldo_aberto_antes": _centavos(_aberto(ledger, ob.id, hoje)),
         "saldo_aberto_depois": _centavos(_aberto(novo, ob.id, hoje))},
        _contas_afetadas(ledger, novo, hoje, (pag.conta_id,)), datas={"original": pag.data, "anulacao": pag.data})


def _fx_correcao_fornecedor(ledger, pedido, hoje, op) -> _Efeito:
    return _substituir_fornecedor(ledger, pedido, hoje, op, retroativa=False)


def _fx_retificacao_fornecedor(ledger, pedido, hoje, op) -> _Efeito:
    return _substituir_fornecedor(ledger, pedido, hoje, op, retroativa=True)


def _substituir_fornecedor(ledger, pedido, hoje, op, *, retroativa: bool) -> _Efeito:
    """Correção (FIN-03: estorno e substituto na mesma data, a do pedido) ou retificação (FIN-05B: o original é neutralizado
    na SUA data e o substituto entra na data do pedido, anterior, igual ou posterior à original)."""
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    pag = _pagamento(ledger, pedido["pagamento_id"])
    ob = _obrigacao_fornecedor(ledger, pag.obrigacao_id)
    atual = (pedido["conta_id"], pedido["meio_id"], pedido["valor_centavos"], pedido["observacao"])
    if atual == (pag.conta_id, pag.meio_id, _centavos(pag.valor), pag.observacao) and (not retroativa or dia == pag.data):
        raise domain.ValidationError("retificacao: sem alteracao" if retroativa else "correcao: sem alteracao")
    if retroativa:
        estorno_id, novo_id = _ids_livres(ledger, op, "anulacao", "substituto")
    else:
        estorno_id, novo_id = _ids(op, "estorno", "pagamento")
    est = _estorno(ledger, pag, pag.data if retroativa else dia, pedido["motivo"], estorno_id, hoje)
    parcial = replace(ledger, estornos=ledger.estornos + (est,))
    # O pagamento novo é analisado SOBRE o Ledger já estornado, com as mesmas regras do pagamento comum.
    a = _analisar_pagamento(parcial, {"obrigacao_id": ob.id, "conta_id": pedido["conta_id"], "meio_id": pedido["meio_id"],
                                      "data": pedido["data"], "valor_centavos": pedido["valor_centavos"]}, hoje)
    novo_pag = domain.Pagamento(id=novo_id, obrigacao_id=ob.id, data=dia, conta_id=pedido["conta_id"],
                                meio_id=pedido["meio_id"], valor=_decimal(pedido["valor_centavos"]),
                                observacao=pedido["observacao"], corrige_id=pag.id)
    novo = replace(parcial, pagamentos=parcial.pagamentos + (novo_pag,))
    domain.validate_ledger(novo)                    # inclui excedente da obrigação em QUALQUER data histórica (outros pagamentos)
    contas = _contas_afetadas(ledger, novo, hoje, (pag.conta_id, pedido["conta_id"]))
    # FIN-04B: o resultado LÍQUIDO (estorno + pagamento substituto) é avaliado em toda data relevante; na retificação
    # (FIN-05B) a janela começa na menor data afetada: a do original (onde ele deixa de existir) ou a do substituto.
    afetadas = (pag.data,) if retroativa else ()
    ocorrencias, pior = avaliar_contas(ledger, novo, hoje, dia, (pag.conta_id, pedido["conta_id"]), datas_afetadas=afetadas)
    dados = {"estorno_id": estorno_id, "pagamento_id": novo_id, "pagamento_corrigido_id": pag.id,
             "obrigacao_id": ob.id, "valor_centavos": pedido["valor_centavos"], "data": pedido["data"]}
    if retroativa:
        dados["data_original"] = pag.data.isoformat()
    return _Efeito(
        novo, dados,
        {"valor_antigo": _centavos(pag.valor), "valor_novo": pedido["valor_centavos"],
         "saldo_aberto_antes": _centavos(_aberto(ledger, ob.id, hoje)),
         "saldo_aberto_depois": _centavos(_aberto(novo, ob.id, hoje))},
        contas, projetado_hoje=_centavos(a.projetado_hoje), ocorrencias=ocorrencias, pior=pior,
        datas={"original": pag.data, "anulacao": pag.data, "substituto": dia} if retroativa else {})


def _contas_afetadas(antes: domain.Ledger, depois: domain.Ledger, hoje: date, conta_ids) -> tuple:
    saida, vistos = [], set()
    for cid in conta_ids:
        if cid in vistos:
            continue
        vistos.add(cid)
        nome = next(c.nome for c in antes.contas if c.id == cid)
        saida.append((nome, _centavos(_saldo(antes, cid, hoje)), _centavos(_saldo(depois, cid, hoje))))
    return tuple(saida)


def _fx_edicao_obrigacao(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    ob = _obrigacao_fornecedor(ledger, pedido["obrigacao_id"])
    if ob.estado_operacional != "ativa":
        raise domain.ValidationError("obrigacao: cancelada")
    venc = date.fromisoformat(pedido["vencimento"])
    if venc < ob.data_origem:
        raise domain.ValidationError("vencimento: anterior a data de origem")
    valor = _decimal(pedido["valor_centavos"])
    mudancas = []
    if pedido["descricao"] != ob.descricao:
        mudancas.append(("descricao", ob.descricao, pedido["descricao"]))
    if venc != ob.vencimento:
        mudancas.append(("vencimento", ob.vencimento.isoformat(), pedido["vencimento"]))
    if pedido["categoria_id"] != ob.categoria_id:
        cat = _exigir_ativo(_achar(ledger.categorias, pedido["categoria_id"], "categoria"), "categoria")
        antiga = next(c.nome for c in ledger.categorias if c.id == ob.categoria_id)
        mudancas.append(("categoria", antiga, cat.nome))
    if pedido["fornecedor_id"] != ob.fornecedor_id:
        forn = _exigir_ativo(_achar(ledger.fornecedores, pedido["fornecedor_id"], "fornecedor"), "fornecedor")
        antigo = next(f.nome for f in ledger.fornecedores if f.id == ob.fornecedor_id)
        mudancas.append(("fornecedor", antigo, forn.nome))
    if valor != ob.valor_original:
        mudancas.append(("valor", str(_centavos(ob.valor_original)), str(pedido["valor_centavos"])))
    if not mudancas:
        raise domain.ValidationError("obrigacao: sem alteracao")
    campos = {m[0] for m in mudancas}
    if campos & {"valor", "fornecedor"}:
        # Com pagamentos (inclusive estornados) ou base pré-corte, mudar o valor ou o fornecedor reinterpretaria o histórico.
        if ob.pago_antes_corte != 0 or any(p.obrigacao_id == ob.id for p in ledger.pagamentos):
            raise domain.ValidationError("obrigacao: valor e fornecedor so mudam sem pagamentos")
    novo_ob = replace(ob, descricao=pedido["descricao"], vencimento=venc, categoria_id=pedido["categoria_id"],
                      fornecedor_id=pedido["fornecedor_id"], valor_original=valor)
    novo = replace(ledger, obrigacoes=tuple(novo_ob if o.id == ob.id else o for o in ledger.obrigacoes))
    domain.validate_ledger(novo)
    avisos = []
    if "categoria" in campos:
        avisos.append(AVISO_CATEGORIA)
    if "vencimento" in campos:
        avisos.append(AVISO_VENCIMENTO)
    return _Efeito(
        novo, {"obrigacao_id": ob.id, "campos": sorted(campos)},
        {"saldo_aberto_antes": _centavos(_aberto(ledger, ob.id, hoje)),
         "saldo_aberto_depois": _centavos(_aberto(novo, ob.id, hoje))},
        mudancas=tuple(mudancas), avisos=tuple(avisos))


def _fx_cancelamento_obrigacao(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    ob = _obrigacao_fornecedor(ledger, pedido["obrigacao_id"])
    if ob.estado_operacional != "ativa":
        raise domain.ValidationError("obrigacao: ja cancelada")
    dia = date.fromisoformat(pedido["data"])
    if dia > hoje:
        raise domain.ValidationError("cancelamento: data futura")
    if dia < ob.data_origem:
        raise domain.ValidationError("cancelamento: anterior a data de origem")
    if ob.pago_antes_corte != 0:
        raise domain.ValidationError("cancelamento: obrigacao com base paga antes do corte")
    estornados = {e.pagamento_id for e in ledger.estornos}
    todos = [p for p in ledger.pagamentos if p.obrigacao_id == ob.id]
    if any(p.data > dia for p in todos):
        raise domain.ValidationError("cancelamento: anterior a data de um pagamento")
    ids_ob = {p.id for p in todos}
    if any(e.pagamento_id in ids_ob and e.data > dia for e in ledger.estornos):
        raise domain.ValidationError("cancelamento: anterior a data de um estorno existente")
    ativos = [p for p in todos if p.id not in estornados]
    novo = ledger
    for p in ativos:
        (eid,) = _ids(op, f"estorno:{p.id}")
        novo = replace(novo, estornos=novo.estornos + (
            _estorno(novo, p, dia, f"Cancelamento da obrigacao: {pedido['motivo']}", eid, hoje),))
    novo_ob = replace(ob, estado_operacional="cancelada", data_cancelamento=dia, motivo_cancelamento=pedido["motivo"])
    novo = replace(novo, obrigacoes=tuple(novo_ob if o.id == ob.id else o for o in novo.obrigacoes))
    domain.validate_ledger(novo)
    contas = _contas_afetadas(ledger, novo, hoje, tuple(dict.fromkeys(p.conta_id for p in ativos)))
    return _Efeito(
        novo, {"obrigacao_id": ob.id, "data": pedido["data"], "estornos": len(ativos),
               "valor_estornado_centavos": sum(_centavos(p.valor) for p in ativos)},
        {"valor_estornado": sum(_centavos(p.valor) for p in ativos), "valor_original": _centavos(ob.valor_original),
         "saldo_aberto_antes": _centavos(_aberto(ledger, ob.id, hoje))},
        contas, n_estornos=len(ativos))


def _fx_anulacao_funcionario(ledger, pedido, hoje, op) -> _Efeito:
    """Anulação de pagamento avulso de funcionário: o estorno da B3 (regras E1 a E5, funcionário inativo aceito) com a data do
    PRÓPRIO pagamento, escolhida pelo serviço. O pagamento, a obrigação técnica e a ``Operacao`` originais não mudam."""
    domain.validate_ledger(ledger)
    pag = _pagamento(ledger, pedido["pagamento_id"])
    (estorno_id,) = _ids_livres(ledger, op, "anulacao")
    a = _analisar_estorno_funcionario(ledger, {"funcionario_id": pedido["funcionario_id"], "pagamento_id": pag.id,
                                               "data": pag.data.isoformat(), "motivo": pedido["motivo"]}, hoje, estorno_id)
    return _Efeito(
        a.novo, {"estorno_id": estorno_id, "pagamento_id": pag.id, "obrigacao_id": pag.obrigacao_id,
                 "operacao_original_id": pag.operacao_id, "valor_centavos": _centavos(pag.valor),
                 "data": pag.data.isoformat()},
        {"valor": _centavos(pag.valor)}, _contas_afetadas(ledger, a.novo, hoje, (pag.conta_id,)),
        datas={"original": pag.data, "anulacao": pag.data})


def _fx_correcao_funcionario(ledger, pedido, hoje, op, agora) -> _Efeito:
    return _substituir_funcionario(ledger, pedido, hoje, op, agora, retroativa=False)


def _fx_retificacao_funcionario(ledger, pedido, hoje, op, agora) -> _Efeito:
    return _substituir_funcionario(ledger, pedido, hoje, op, agora, retroativa=True)


def _substituir_funcionario(ledger, pedido, hoje, op, agora, *, retroativa: bool) -> _Efeito:
    """Correção (FIN-03, mesma data) ou retificação (FIN-05B) de pagamento avulso de funcionário.

    Na retificação o original é neutralizado na SUA data e o substituto entra na data do pedido. O domínio protegido exige que o
    estorno do pagamento corrigido seja de data não posterior à do substituto (``_validar_operacoes_funcionarios``); por isso o
    substituto em data ANTERIOR à original é recusado aqui, com mensagem própria, até a FIN-06B. Nada contorna a invariante."""
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    pag = _pagamento(ledger, pedido["pagamento_id"])
    ob_ant = next(o for o in ledger.obrigacoes if o.id == pag.obrigacao_id)
    op_ant = next((x for x in ledger.operacoes if x.id == pag.operacao_id), None)
    if (ob_ant.natureza != NATUREZA_FUNCIONARIO or ob_ant.funcionario_id != pedido["funcionario_id"]
            or op_ant is None or op_ant.pagamento_id != pag.id or op_ant.obrigacao_id != ob_ant.id):
        raise domain.ValidationError("estorno funcionario: pagamento nao pertence a este funcionario")
    atual = (pedido["conta_id"], pedido["meio_id"], pedido["categoria_id"], pedido["valor_centavos"], pedido["observacao"])
    if atual == (pag.conta_id, pag.meio_id, ob_ant.categoria_id, _centavos(pag.valor), pag.observacao) and (
            not retroativa or dia == pag.data):
        raise domain.ValidationError("retificacao: sem alteracao" if retroativa else "correcao: sem alteracao")
    if retroativa and dia < pag.data:
        raise domain.ValidationError("retificacao funcionario: data anterior ao pagamento original ainda nao e suportada")
    if retroativa:
        estorno_id, ob_id, pag_id, operacao_id = _ids_livres(ledger, op, "anulacao", "obrigacao", "substituto", "operacao")
    else:
        estorno_id, ob_id, pag_id, operacao_id = _ids(op, "estorno", "obrigacao", "pagamento", "operacao")
    est = _estorno(ledger, pag, pag.data if retroativa else dia, pedido["motivo"], estorno_id, hoje)
    parcial = replace(ledger, estornos=ledger.estornos + (est,))
    a = _analisar_funcionario(parcial, _pedido_func(pedido["funcionario_id"], pedido["conta_id"], pedido["meio_id"],
                                                    pedido["categoria_id"], dia, pedido["valor_centavos"],
                                                    pedido["observacao"]), hoje)
    valor = _decimal(pedido["valor_centavos"])
    nova_ob = domain.Obrigacao(ob_id, dia, None, pedido["categoria_id"], DESCRICAO_TECNICA, valor, dia, CONDICAO_TECNICA,
                               natureza=NATUREZA_FUNCIONARIO, funcionario_id=pedido["funcionario_id"])
    novo_pag = domain.Pagamento(id=pag_id, obrigacao_id=ob_id, data=dia, conta_id=pedido["conta_id"],
                                meio_id=pedido["meio_id"], valor=valor, observacao=pedido["observacao"],
                                operacao_id=operacao_id, corrige_id=pag.id)
    # O tipo da Operacao é o único que o domínio aceita para um pagamento com ``corrige_id``; a distinção entre correção e
    # retificação fica no tipo da operação registrada (auditoria) e no hash do pedido.
    operacao = domain.Operacao(operacao_id, "correcao_pagamento_funcionario", 1,
                               hash_pedido(RETIFICACAO_FUNCIONARIO if retroativa else CORRECAO_FUNCIONARIO, pedido),
                               ob_id, pag_id, agora)
    novo = replace(parcial, obrigacoes=parcial.obrigacoes + (nova_ob,), pagamentos=parcial.pagamentos + (novo_pag,),
                   operacoes=parcial.operacoes + (operacao,))
    domain.validate_ledger(novo)
    # FIN-04B: resultado LÍQUIDO do estorno + pagamento substituto, em toda data relevante (FIN-05B: desde a menor data afetada)
    ocorrencias, pior = avaliar_contas(ledger, novo, hoje, dia, (pag.conta_id, pedido["conta_id"]),
                                       datas_afetadas=(pag.data,) if retroativa else ())
    dados = {"estorno_id": estorno_id, "pagamento_id": pag_id, "pagamento_corrigido_id": pag.id,
             "obrigacao_id": ob_id, "operacao_id": operacao_id, "valor_centavos": pedido["valor_centavos"],
             "data": pedido["data"]}
    if retroativa:
        dados["data_original"] = pag.data.isoformat()
    return _Efeito(
        novo, dados,
        {"valor_antigo": _centavos(pag.valor), "valor_novo": pedido["valor_centavos"]},
        _contas_afetadas(ledger, novo, hoje, (pag.conta_id, pedido["conta_id"])),
        projetado_hoje=_centavos(a.projetado_hoje), ocorrencias=ocorrencias, pior=pior,
        datas={"original": pag.data, "anulacao": pag.data, "substituto": dia} if retroativa else {})


# ------------------------------------------------------------------ serviço
class ServicoGestaoFinanceira:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 agora: Callable[[], str] = agora_utc):
        self.repo = repo
        self._hoje = hoje
        self._agora = agora

    # --- pedidos canônicos (validam sem consultar o banco)
    @staticmethod
    def _pedido_estorno(pagamento_id, data, motivo) -> dict:
        return {"pagamento_id": _id(pagamento_id, "pagamento_id"), "data": _data(data, "data").isoformat(),
                "motivo": _motivo(motivo)}

    @classmethod
    def _pedido_correcao(cls, pagamento_id, data, motivo, conta_id, meio_id, valor_centavos, observacao) -> dict:
        p = cls._pedido_estorno(pagamento_id, data, motivo)
        p.update({"conta_id": _id(conta_id, "conta_id"), "meio_id": _id(meio_id, "meio_id"),
                  "valor_centavos": _valor(valor_centavos),
                  "observacao": _texto(observacao, "observacao", 500, obrigatorio=False)})
        return p

    @staticmethod
    def _pedido_edicao(obrigacao_id, descricao, vencimento, categoria_id, fornecedor_id, valor_centavos) -> dict:
        return {"obrigacao_id": _id(obrigacao_id, "obrigacao_id"),
                "descricao": _texto(descricao, "descricao", MAX_DESCRICAO, obrigatorio=True),
                "vencimento": _data(vencimento, "vencimento").isoformat(),
                "categoria_id": _id(categoria_id, "categoria_id"), "fornecedor_id": _id(fornecedor_id, "fornecedor_id"),
                "valor_centavos": _valor(valor_centavos)}

    @staticmethod
    def _pedido_cancelamento(obrigacao_id, data, motivo) -> dict:
        return {"obrigacao_id": _id(obrigacao_id, "obrigacao_id"), "data": _data(data, "data").isoformat(),
                "motivo": _motivo(motivo, "cancelamento: motivo")}

    @staticmethod
    def _pedido_correcao_func(funcionario_id, pagamento_id, data, motivo, conta_id, meio_id, categoria_id, valor_centavos,
                              observacao) -> dict:
        _pedido_func(funcionario_id, conta_id, meio_id, categoria_id, _data(data, "data"), _valor(valor_centavos),
                     observacao)                                          # valida ids, valor e observação como o pagamento
        return {"funcionario_id": funcionario_id, "pagamento_id": _id(pagamento_id, "pagamento_id"),
                "data": data.isoformat(), "motivo": _motivo(motivo), "conta_id": conta_id, "meio_id": meio_id,
                "categoria_id": categoria_id, "valor_centavos": valor_centavos, "observacao": observacao}

    @staticmethod
    def _pedido_anulacao(pagamento_id, motivo) -> dict:
        """Sem data: a anulação acontece na data do próprio pagamento, determinada pelo serviço a partir do Ledger."""
        return {"pagamento_id": _id(pagamento_id, "pagamento_id"), "motivo": _motivo(motivo)}

    @staticmethod
    def _pedido_anulacao_func(funcionario_id, pagamento_id, motivo) -> dict:
        return {"funcionario_id": _id(funcionario_id, "funcionario_id"), "pagamento_id": _id(pagamento_id, "pagamento_id"),
                "motivo": _motivo(motivo)}

    def _efeito(self, tipo: str, ledger, pedido: dict, hoje: date, operation_id: str) -> _Efeito:
        if tipo == ESTORNO_FORNECEDOR:
            return _fx_estorno_fornecedor(ledger, pedido, hoje, operation_id)
        if tipo == CORRECAO_FORNECEDOR:
            return _fx_correcao_fornecedor(ledger, pedido, hoje, operation_id)
        if tipo == EDICAO_OBRIGACAO:
            return _fx_edicao_obrigacao(ledger, pedido, hoje, operation_id)
        if tipo == CANCELAMENTO_OBRIGACAO:
            return _fx_cancelamento_obrigacao(ledger, pedido, hoje, operation_id)
        if tipo == CORRECAO_FUNCIONARIO:
            return _fx_correcao_funcionario(ledger, pedido, hoje, operation_id, self._agora())
        if tipo == ANULACAO_FORNECEDOR:
            return _fx_anulacao_fornecedor(ledger, pedido, hoje, operation_id)
        if tipo == RETIFICACAO_FORNECEDOR:
            return _fx_retificacao_fornecedor(ledger, pedido, hoje, operation_id)
        if tipo == ANULACAO_FUNCIONARIO:
            return _fx_anulacao_funcionario(ledger, pedido, hoje, operation_id)
        if tipo == RETIFICACAO_FUNCIONARIO:
            return _fx_retificacao_funcionario(ledger, pedido, hoje, operation_id, self._agora())
        raise domain.ValidationError("gestao: tipo desconhecido")

    # --- prévias
    @staticmethod
    def _montar_previa(tipo: str, pedido: dict, hoje: date, revisao: int, cabeca: str, fx: _Efeito) -> PreviaGestao:
        """Única construção da prévia: usada na prévia e, na confirmação, para reconstruir o que deveria ter sido mostrado.
        Estruturas próprias e somente leitura (FIN-05B-R2): nada é compartilhado com o efeito nem entre prévias."""
        motivo = fx.motivo_confirmacao
        chave = fx.chave_saldo if motivo == MOTIVO_SALDO_NEGATIVO else fx.n_estornos
        token = _token(tipo, pedido, hoje, motivo, chave, revisao, cabeca) if motivo else None
        return PreviaGestao(tipo, _congelar(pedido), hoje, revisao, cabeca, congelar_mapa(fx.valores), tuple(fx.contas),
                            tuple(fx.mudancas), fx.n_estornos, motivo is not None, motivo, token, tuple(fx.avisos),
                            _selo(tipo, pedido), tuple(fx.ocorrencias), congelar_mapa(fx.datas))

    def _previa(self, tipo: str, pedido: dict) -> PreviaGestao:
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        fx = self._efeito(tipo, estado.ledger, pedido, hoje, _ID_PREVIA)    # ids provisórios: nunca gravados
        return self._montar_previa(tipo, pedido, hoje, estado.revisao, estado.cabeca, fx)

    def previa_estorno_pagamento_fornecedor(self, *, pagamento_id: str, data: date, motivo: str) -> PreviaGestao:
        return self._previa(ESTORNO_FORNECEDOR, self._pedido_estorno(pagamento_id, data, motivo))

    def previa_correcao_pagamento_fornecedor(self, *, pagamento_id: str, data: date, motivo: str, conta_id: str,
                                             meio_id: str, valor_centavos: int, observacao: str = "") -> PreviaGestao:
        return self._previa(CORRECAO_FORNECEDOR, self._pedido_correcao(
            pagamento_id, data, motivo, conta_id, meio_id, valor_centavos, observacao))

    def previa_edicao_obrigacao(self, *, obrigacao_id: str, descricao: str, vencimento: date, categoria_id: str,
                                fornecedor_id: str, valor_centavos: int) -> PreviaGestao:
        return self._previa(EDICAO_OBRIGACAO, self._pedido_edicao(
            obrigacao_id, descricao, vencimento, categoria_id, fornecedor_id, valor_centavos))

    def previa_cancelamento_obrigacao(self, *, obrigacao_id: str, data: date, motivo: str) -> PreviaGestao:
        return self._previa(CANCELAMENTO_OBRIGACAO, self._pedido_cancelamento(obrigacao_id, data, motivo))

    def previa_correcao_pagamento_funcionario(self, *, funcionario_id: str, pagamento_id: str, data: date, motivo: str,
                                              conta_id: str, meio_id: str, categoria_id: str, valor_centavos: int,
                                              observacao: str = "") -> PreviaGestao:
        return self._previa(CORRECAO_FUNCIONARIO, self._pedido_correcao_func(
            funcionario_id, pagamento_id, data, motivo, conta_id, meio_id, categoria_id, valor_centavos, observacao))

    # --- FIN-05B: anulação e retificação retroativas
    def previa_anulacao_pagamento_fornecedor(self, *, pagamento_id: str, motivo: str) -> PreviaGestao:
        """Anulação: estorno integral na data do próprio pagamento (retroativa: muda relatórios de períodos passados)."""
        return self._previa(ANULACAO_FORNECEDOR, self._pedido_anulacao(pagamento_id, motivo))

    def previa_retificacao_pagamento_fornecedor(self, *, pagamento_id: str, data: date, motivo: str, conta_id: str,
                                                meio_id: str, valor_centavos: int, observacao: str = "") -> PreviaGestao:
        """Retificação: anulação na data original + pagamento substituto (``corrige_id``) na ``data`` corrigida."""
        return self._previa(RETIFICACAO_FORNECEDOR, self._pedido_correcao(
            pagamento_id, data, motivo, conta_id, meio_id, valor_centavos, observacao))

    def previa_anulacao_pagamento_funcionario(self, *, funcionario_id: str, pagamento_id: str, motivo: str) -> PreviaGestao:
        return self._previa(ANULACAO_FUNCIONARIO, self._pedido_anulacao_func(funcionario_id, pagamento_id, motivo))

    def previa_retificacao_pagamento_funcionario(self, *, funcionario_id: str, pagamento_id: str, data: date, motivo: str,
                                                 conta_id: str, meio_id: str, categoria_id: str, valor_centavos: int,
                                                 observacao: str = "") -> PreviaGestao:
        """Substituto na data original ou posterior; anterior é recusado nesta etapa (pendência da FIN-06B)."""
        return self._previa(RETIFICACAO_FUNCIONARIO, self._pedido_correcao_func(
            funcionario_id, pagamento_id, data, motivo, conta_id, meio_id, categoria_id, valor_centavos, observacao))

    # --- confirmação (uma única transação)
    def confirmar(self, *, operation_id: str, previa: PreviaGestao, confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaGestao) or previa.tipo not in TIPOS:
            raise domain.ValidationError("previa: PreviaGestao obrigatoria")
        tipo, pedido = previa.tipo, previa.pedido
        if (type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca)):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        if confirmacao is not None and (not isinstance(confirmacao, str) or not _HEX64.fullmatch(confirmacao)):
            raise domain.ValidationError("confirmacao: token da previa (64 hexadecimais) ou None")
        if not isinstance(pedido, Mapping) or not isinstance(previa.selo, str) or not _HEX64.fullmatch(previa.selo):
            raise domain.ValidationError("previa: pedido invalido")
        pedido = self._revalidar_pedido(tipo, dict(pedido))           # copia local: o que segue usa so ela
        if not hmac.compare_digest(_selo(tipo, pedido), previa.selo):
            raise domain.ValidationError("previa: pedido diferente do apresentado")

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            fx = self._efeito(tipo, ledger, pedido, hoje, operation_id)
            # FIN-05B-R2: o conteúdo apresentado (valores, contas, datas, ocorrências, avisos, confirmação exigida) tem de ser
            # exatamente o desta execução; a revisão e a cabeça já foram conferidas pelo repositório, então o Ledger é o da prévia.
            conferir_conteudo(previa, self._montar_previa(tipo, pedido, previa.referencia, previa.revisao, previa.cabeca, fx))
            motivo = fx.motivo_confirmacao
            if motivo is not None:
                chave = fx.chave_saldo if motivo == MOTIVO_SALDO_NEGATIVO else fx.n_estornos
                esperado = _token(tipo, pedido, previa.referencia, motivo, chave, previa.revisao, previa.cabeca)
                if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):
                    raise ConfirmacaoDeSaldoNegativoInvalida("exige a confirmacao desta previa")
            return fx.novo, fx.dados

        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),
                                  transformar=transformar, esperado_revisao=previa.revisao,
                                  esperado_cabeca=previa.cabeca)

    @staticmethod
    def _sem_extras(p: dict, chaves: tuple, canonico: dict) -> dict:
        """Anulação: o pedido tem exatamente estas chaves. Uma ``data`` (ou qualquer outra) acrescentada à prévia é recusada:
        a data da anulação é sempre a do registro original, nunca do chamador."""
        if set(p) != set(chaves):
            raise domain.ValidationError("previa: pedido invalido")
        return canonico

    def _revalidar_pedido(self, tipo: str, p: dict) -> dict:
        """O pedido da prévia é revalidado como se tivesse chegado agora: uma prévia adulterada não escapa do contrato."""
        try:
            d = date.fromisoformat(p["data"]) if "data" in p else None
            if tipo == ESTORNO_FORNECEDOR:
                return self._pedido_estorno(p["pagamento_id"], d, p["motivo"])
            if tipo == CORRECAO_FORNECEDOR:
                return self._pedido_correcao(p["pagamento_id"], d, p["motivo"], p["conta_id"], p["meio_id"],
                                             p["valor_centavos"], p["observacao"])
            if tipo == EDICAO_OBRIGACAO:
                return self._pedido_edicao(p["obrigacao_id"], p["descricao"], date.fromisoformat(p["vencimento"]),
                                           p["categoria_id"], p["fornecedor_id"], p["valor_centavos"])
            if tipo == CANCELAMENTO_OBRIGACAO:
                return self._pedido_cancelamento(p["obrigacao_id"], d, p["motivo"])
            if tipo == ANULACAO_FORNECEDOR:
                return self._sem_extras(p, ("pagamento_id", "motivo"), self._pedido_anulacao(p["pagamento_id"], p["motivo"]))
            if tipo == RETIFICACAO_FORNECEDOR:
                return self._pedido_correcao(p["pagamento_id"], d, p["motivo"], p["conta_id"], p["meio_id"],
                                             p["valor_centavos"], p["observacao"])
            if tipo == ANULACAO_FUNCIONARIO:
                return self._sem_extras(p, ("funcionario_id", "pagamento_id", "motivo"), self._pedido_anulacao_func(
                    p["funcionario_id"], p["pagamento_id"], p["motivo"]))
            return self._pedido_correcao_func(p["funcionario_id"], p["pagamento_id"], d, p["motivo"], p["conta_id"],
                                              p["meio_id"], p["categoria_id"], p["valor_centavos"], p["observacao"])
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, domain.ValidationError):
                raise
            raise domain.ValidationError("previa: pedido invalido") from exc


_ID_PREVIA = "00000000-0000-4000-8000-000000000001"
