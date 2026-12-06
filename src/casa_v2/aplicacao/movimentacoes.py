"""Movimentações financeiras essenciais (M2): entradas, obrigações de fornecedor e pagamentos de fornecedor.

API monetária em centavos inteiros (``MAX_CENTAVOS``); nunca ``Decimal`` livre nem ``float``. A interface definitiva deve
usar este serviço, e não o ``ServicoFinanceiro`` experimental de ``servicos.py``, que continua como está.

As regras de dinheiro continuam no domínio: ``validate_ledger`` roda antes de qualquer gravação (data da entrada ou do
pagamento anterior à abertura da conta, meio exclusivo de saída ou de entrada, soma dos pagamentos acima do valor da
obrigação) e ``calculations`` calcula saldos e valor em aberto. Este módulo só acrescenta o que o domínio não sabe:
cadastro ativo, data futura, meio com indício de cheque, prévia e confirmação de saldo negativo.

Tudo é decidido de novo dentro da transação de ``executar`` (depois do replay e da precondição de revisão e cabeça); a
prévia não é confiada. Criar uma obrigação não mexe em nenhum saldo: só o pagamento é saída de dinheiro.

Dívida preexistente: a obrigação pode ter origem anterior ao início da operação e ao corte. Como o domínio só registra
pagamento a partir da abertura da conta (que respeita o corte), ``valor_centavos`` deve ser o saldo ainda devido, e nunca o
valor original quando parte dele já foi paga antes; o saldo inicial da conta já reflete o que saiu antes. Isso evita contar
a mesma dívida duas vezes.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, replace
from datetime import date
from typing import Callable
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada
from ._valores import MAX_CENTAVOS, centavos_de_decimal as _centavos, decimal_de_centavos as _decimal
from ._saldos_temporais import ContaAfetada, avaliar_contas, chave_do_saldo, id_provisorio
from .pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida, _HEX64
from .servicos import hash_pedido

MAX_DESCRICAO = 200
MAX_CONDICAO = 80
MAX_OBSERVACAO = 500


@dataclass(frozen=True)
class PreviaPagamentoFornecedor:
    obrigacao_id: str
    conta_id: str
    meio_id: str
    data: date
    valor_centavos: int
    observacao: str
    referencia: date                         # "hoje" do relógio injetado, na hora da prévia
    valor_original_centavos: int
    valor_pago_centavos: int
    saldo_aberto_centavos: int
    saldo_real_hoje_centavos: int
    saldo_projetado_hoje_centavos: int       # referência da confirmação
    saldo_projetado_na_data_centavos: int    # informação adicional
    exige_confirmacao: bool                  # saldo projetado de hoje < 0 OU saldo negativo criado/agravado em data relevante
    token_confirmacao: str | None
    revisao: int
    cabeca: str
    contas: tuple[ContaAfetada, ...] = ()    # FIN-04B: a conta que paga, com a pior ocorrência temporal (se houver)


@dataclass(frozen=True)
class PreviaCancelamentoEntrada:
    entrada_id: str
    data: date
    motivo: str
    referencia: date
    revisao: int
    cabeca: str
    contas: tuple[ContaAfetada, ...]
    exige_confirmacao: bool
    token: str | None


MODALIDADE_CORRECAO = "correcao"            # estorno e nova entrada na MESMA data (a do pedido)
MODALIDADE_RETIFICACAO = "retificacao"      # estorno na data da entrada original; nova entrada na data do pedido
MODALIDADES_ENTRADA = (MODALIDADE_CORRECAO, MODALIDADE_RETIFICACAO)
_TIPO_MODALIDADE = {MODALIDADE_CORRECAO: "corrigir_entrada", MODALIDADE_RETIFICACAO: "retificar_entrada"}


@dataclass(frozen=True)
class PreviaCorrecaoEntrada:
    modalidade: str
    entrada_id: str
    data: date                               # data da nova entrada (e do estorno, na correção)
    data_estorno: date                       # correção: igual a ``data``; retificação: data da entrada original
    conta_id: str
    meio_id: str
    valor_centavos: int
    descricao: str
    observacao: str
    motivo: str
    referencia: date
    revisao: int
    cabeca: str
    contas: tuple[ContaAfetada, ...]
    exige_confirmacao: bool
    token: str | None


# ------------------------------------------------------------------ validação do pedido (sem consultar o banco)
def _id(valor, nome: str) -> str:
    try:
        return domain.validate_id(valor)
    except domain.ValidationError as exc:
        raise domain.ValidationError(f"{nome}: UUID canonico obrigatorio") from exc


def _data(valor, nome: str) -> date:
    if type(valor) is not date:
        raise domain.ValidationError(f"{nome}: date obrigatorio")
    return valor


def _valor(valor, nome: str = "valor_centavos") -> int:
    if type(valor) is not int or not 0 < valor <= MAX_CENTAVOS:
        raise domain.ValidationError(f"{nome}: inteiro positivo, em centavos, dentro do limite")
    return valor


def _texto(valor, nome: str, limite: int, *, obrigatorio: bool) -> str:
    if not isinstance(valor, str):
        raise domain.ValidationError(f"{nome}: texto obrigatorio")
    if len(valor) > limite:
        raise domain.ValidationError(f"{nome}: acima de {limite} caracteres")
    aparado = valor.strip()
    if obrigatorio and not aparado:
        raise domain.ValidationError(f"{nome}: obrigatorio")
    return aparado if obrigatorio else valor


def _hoje_de(relogio: Callable[[], date]) -> date:
    hoje = relogio()
    if type(hoje) is not date:
        raise domain.ValidationError("relogio: deve devolver date")
    return hoje


def _achar(itens, item_id: str, nome: str):
    item = next((i for i in itens if i.id == item_id), None)
    if item is None:
        raise domain.ValidationError(f"{nome}: inexistente")
    return item


def _exigir_ativo(item, nome: str):
    if not item.ativo:
        raise domain.ValidationError(f"{nome}: inativo")
    return item


def _conferir_meio_de_movimentacao(ledger: domain.Ledger, meio_id: str) -> domain.MeioPagamento:
    """Meio ativo e sem indício de cheque (A01): nenhum fluxo da M2 trata cheque; nada é reclassificado."""
    meio = _exigir_ativo(_achar(ledger.meios, meio_id, "meio"), "meio")
    if meio.id in domain.meios_com_indicio_de_cheque(ledger):
        raise domain.ValidationError("meio: cheque ou indicio de cheque nao e tratado nesta etapa")
    return meio


_ID_PREVIA = "00000000-0000-4000-8000-000000000004"        # base do id provisório (``id_provisorio``): nunca gravado
_ID_PREVIA_NOVA = "00000000-0000-4000-8000-000000000005"   # segundo id provisório (entrada sucessora da prévia)


# ------------------------------------------------------------------ análise do pagamento (sempre do Ledger)
@dataclass(frozen=True)
class _Analise:
    valor_original: object
    valor_pago: object
    saldo_aberto: object
    saldo_hoje: object
    saldo_na_data: object
    projetado_hoje: object
    projetado_na_data: object
    contas: tuple = ()
    pior: int | None = None                  # menor saldo negativo CRIADO/AGRAVADO em qualquer data relevante (centavos)

    @property
    def exige_confirmacao(self) -> bool:
        # Regra anterior (saldo projetado de hoje < 0) preservada; a temporal (FIN-04B) só acrescenta.
        return self.projetado_hoje < 0 or self.pior is not None

    @property
    def chave(self) -> int | None:
        """Valor que amarra o token: o menor saldo negativo, de hoje ou de qualquer data relevante."""
        return chave_do_saldo(_centavos(self.projetado_hoje), self.pior)


def _analisar_pagamento(ledger: domain.Ledger, pedido: dict, hoje: date) -> _Analise:
    domain.validate_ledger(ledger)                                   # falha fechado se o Ledger não é válido
    data, valor = date.fromisoformat(pedido["data"]), _decimal(pedido["valor_centavos"])
    ob = _achar(ledger.obrigacoes, pedido["obrigacao_id"], "obrigacao")
    if not calc.obrigacao_de_fornecedor(ob):
        raise domain.ValidationError("obrigacao: nao e de fornecedor")
    if ob.estado_operacional != "ativa":
        raise domain.ValidationError("obrigacao: cancelada")
    conta = _exigir_ativo(_achar(ledger.contas, pedido["conta_id"], "conta"), "conta")
    _conferir_meio_de_movimentacao(ledger, pedido["meio_id"])
    if data > hoje:
        raise domain.ValidationError("pagamento: data futura")
    if data < conta.data_abertura:
        raise domain.ValidationError("pagamento: anterior a abertura da conta")
    if data < ob.data_origem:
        raise domain.ValidationError("pagamento: anterior a origem da obrigacao")
    ix = calc.construir_indice(ledger)
    kw = {"validar": False, "indice": ix}
    aberto = calc.saldo_aberto(ledger, ob.id, hoje, **kw)
    if aberto <= 0:
        raise domain.ValidationError("obrigacao: quitada")
    if valor > aberto:
        raise domain.ValidationError("pagamento: acima do saldo em aberto da obrigacao")
    saldo_hoje = calc.saldo_real(ledger, conta.id, hoje, **kw)
    saldo_data = calc.saldo_real(ledger, conta.id, data, **kw)
    # FIN-04B: saldo negativo em QUALQUER data entre a do pagamento e hoje (o pagamento só tira dinheiro a partir da sua data).
    projetado = replace(ledger, pagamentos=ledger.pagamentos + (domain.Pagamento(
        id=id_provisorio(ledger, _ID_PREVIA), obrigacao_id=ob.id, data=data, conta_id=conta.id, meio_id=pedido["meio_id"], valor=valor,
        observacao=pedido.get("observacao", "")),))
    contas, pior = avaliar_contas(ledger, projetado, hoje, data, (conta.id,))
    return _Analise(ob.valor_original, calc.total_pago_liquido(ledger, ob.id, hoje, **kw), aberto,
                    saldo_hoje, saldo_data, saldo_hoje - valor, saldo_data - valor, contas, pior)


def _token(pedido: dict, referencia: date, projetado_hoje: int, revisao: int, cabeca: str) -> str:
    """Amarra a confirmação ao pedido, ao dia, à projeção e ao estado consultado. Amarra; não autentica."""
    return hash_pedido("confirmacao_saldo_negativo_fornecedor",
                       {"pedido": pedido, "referencia": referencia.isoformat(), "saldo_projetado_hoje": projetado_hoje,
                        "revisao": revisao, "cabeca": cabeca})


class ServicoMovimentacoes:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje

    # ------------------------------------------------------------------ M2.1: entrada
    def _analisar_cancelamento_entrada(self, ledger, entrada_id, data, motivo, hoje):
        entrada = _achar(ledger.entradas, entrada_id, "entrada")
        if any(e.entrada_id == entrada_id for e in ledger.estornos_entrada):
            raise domain.ValidationError("entrada: ja estornada")
        if data < entrada.data or data > hoje:
            raise domain.ValidationError("estorno de entrada: data invalida")
        provisoria = id_provisorio(ledger, _ID_PREVIA)
        estorno = domain.EstornoEntrada(provisoria, entrada_id, data, entrada.valor, motivo)
        projetado = replace(ledger, estornos_entrada=ledger.estornos_entrada + (estorno,))
        domain.validate_ledger(projetado)
        contas, pior = avaliar_contas(ledger, projetado, hoje, data, (entrada.conta_id,))
        exige = contas[0].hoje_depois < 0 or pior is not None
        return entrada, contas, exige, pior

    def previa_cancelamento_entrada(self, *, entrada_id: str, data: date, motivo: str) -> PreviaCancelamentoEntrada:
        entrada_id = _id(entrada_id, "entrada_id")
        data = _data(data, "data")
        motivo = _texto(motivo, "motivo", MAX_OBSERVACAO, obrigatorio=True)
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()
        _, contas, exige, pior = self._analisar_cancelamento_entrada(estado.ledger, entrada_id, data, motivo, hoje)
        pedido = {"entrada_id": entrada_id, "data": data.isoformat(), "motivo": motivo}
        chave = chave_do_saldo(contas[0].hoje_depois, pior)
        token = _token(pedido, hoje, chave, estado.revisao, estado.cabeca) if exige else None
        return PreviaCancelamentoEntrada(entrada_id, data, motivo, hoje, estado.revisao, estado.cabeca, contas, exige, token)

    def cancelar_entrada(self, *, operation_id: str, previa: PreviaCancelamentoEntrada,
                         confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaCancelamentoEntrada):
            raise domain.ValidationError("previa: invalida")
        pedido = {"entrada_id": _id(previa.entrada_id, "entrada_id"), "data": _data(previa.data, "data").isoformat(),
                  "motivo": _texto(previa.motivo, "motivo", MAX_OBSERVACAO, obrigatorio=True)}
        estorno_id = str(uuid5(UUID(operation_id), "estorno_entrada"))

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            entrada, contas, exige, pior = self._analisar_cancelamento_entrada(
                ledger, pedido["entrada_id"], previa.data, pedido["motivo"], hoje)
            token_atual = (_token(pedido, hoje, chave_do_saldo(contas[0].hoje_depois, pior), previa.revisao, previa.cabeca)
                           if exige else None)
            if previa.contas != contas or previa.exige_confirmacao != exige or previa.token != token_atual:
                raise domain.ValidationError("previa: divergente da operacao")
            if exige:
                esperado = token_atual
                if not isinstance(confirmacao, str) or not hmac.compare_digest(confirmacao, esperado):
                    raise ConfirmacaoDeSaldoNegativoInvalida("cancelamento exige confirmacao de saldo negativo")
            estorno = domain.EstornoEntrada(estorno_id, entrada.id, previa.data, entrada.valor, pedido["motivo"])
            return replace(ledger, estornos_entrada=ledger.estornos_entrada + (estorno,)), {"estorno_id": estorno_id, "entrada_id": entrada.id}

        return self.repo.executar(operation_id=operation_id, tipo="cancelar_entrada",
                                  request_hash=hash_pedido("cancelar_entrada", pedido), transformar=transformar,
                                  esperado_revisao=previa.revisao, esperado_cabeca=previa.cabeca)

    # ------------------------------------------------------------------ FIN-06B.1: correção e retificação de entrada
    @staticmethod
    def _pedido_correcao_entrada(modalidade, entrada_id, data, conta_id, meio_id, valor_centavos, descricao, observacao,
                                 motivo) -> dict:
        if modalidade not in MODALIDADES_ENTRADA:
            raise domain.ValidationError("modalidade: correcao ou retificacao")
        return {"modalidade": modalidade, "entrada_id": _id(entrada_id, "entrada_id"),
                "data": _data(data, "data").isoformat(), "conta_id": _id(conta_id, "conta_id"),
                "meio_id": _id(meio_id, "meio_id"), "valor_centavos": _valor(valor_centavos),
                "descricao": _texto(descricao, "descricao", MAX_DESCRICAO, obrigatorio=True),
                "observacao": _texto(observacao, "observacao", MAX_OBSERVACAO, obrigatorio=False),
                "motivo": _texto(motivo, "motivo", MAX_OBSERVACAO, obrigatorio=True)}

    def _analisar_correcao_entrada(self, ledger, pedido, hoje, estorno_id, nova_id):
        """Estorno integral da original + entrada sucessora (``corrige_id``), sempre decididos do Ledger."""
        domain.validate_ledger(ledger)
        original = _achar(ledger.entradas, pedido["entrada_id"], "entrada")
        if any(e.entrada_id == original.id for e in ledger.estornos_entrada):
            raise domain.ValidationError("entrada: ja estornada")
        retro = pedido["modalidade"] == MODALIDADE_RETIFICACAO
        dia = date.fromisoformat(pedido["data"])
        dia_estorno = original.data if retro else dia
        if dia > hoje:
            raise domain.ValidationError("entrada: data futura")
        if dia_estorno < original.data:
            raise domain.ValidationError("correcao de entrada: anterior a data da entrada original")
        conta = _exigir_ativo(_achar(ledger.contas, pedido["conta_id"], "conta"), "conta")
        _conferir_meio_de_movimentacao(ledger, pedido["meio_id"])
        if dia < conta.data_abertura:
            raise domain.ValidationError("entrada: anterior a abertura da conta")
        igual = (conta.id, pedido["meio_id"], _centavos(original.valor), pedido["descricao"],
                 pedido["observacao"]) == (original.conta_id, original.meio_id, _centavos(original.valor),
                                          original.descricao, original.observacao)
        igual = igual and pedido["valor_centavos"] == _centavos(original.valor)
        if igual and (not retro or dia == original.data):
            raise domain.ValidationError("entrada: retificacao sem alteracao" if retro else "entrada: correcao sem alteracao")
        estorno = domain.EstornoEntrada(estorno_id, original.id, dia_estorno, original.valor, pedido["motivo"])
        nova = domain.Entrada(nova_id, dia, conta.id, pedido["meio_id"], _decimal(pedido["valor_centavos"]),
                              pedido["descricao"], pedido["observacao"], corrige_id=original.id)
        projetado = replace(ledger, estornos_entrada=ledger.estornos_entrada + (estorno,),
                            entradas=ledger.entradas + (nova,))
        domain.validate_ledger(projetado)
        contas, pior = avaliar_contas(ledger, projetado, hoje, dia, (original.conta_id, conta.id),
                                      datas_afetadas=(original.data,) if retro else ())
        exige = pior is not None or any(c.hoje_depois < 0 for c in contas)
        chave = chave_do_saldo(*(c.hoje_depois for c in contas), pior)
        return projetado, dia_estorno, contas, exige, chave

    def _montar_previa_correcao(self, pedido, hoje, estado_revisao, estado_cabeca, dia_estorno, contas, exige, chave):
        token = _token(pedido, hoje, chave, estado_revisao, estado_cabeca) if exige else None
        return PreviaCorrecaoEntrada(
            pedido["modalidade"], pedido["entrada_id"], date.fromisoformat(pedido["data"]), dia_estorno,
            pedido["conta_id"], pedido["meio_id"], pedido["valor_centavos"], pedido["descricao"],
            pedido["observacao"], pedido["motivo"], hoje, estado_revisao, estado_cabeca, contas, exige, token)

    def previa_correcao_entrada(self, *, modalidade: str, entrada_id: str, data: date, conta_id: str, meio_id: str,
                                valor_centavos: int, descricao: str, observacao: str = "",
                                motivo: str) -> PreviaCorrecaoEntrada:
        pedido = self._pedido_correcao_entrada(modalidade, entrada_id, data, conta_id, meio_id, valor_centavos,
                                               descricao, observacao, motivo)
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()
        _, dia_estorno, contas, exige, chave = self._analisar_correcao_entrada(
            estado.ledger, pedido, hoje, id_provisorio(estado.ledger, _ID_PREVIA),
            id_provisorio(estado.ledger, _ID_PREVIA_NOVA))
        return self._montar_previa_correcao(pedido, hoje, estado.revisao, estado.cabeca, dia_estorno, contas, exige, chave)

    def corrigir_entrada(self, *, operation_id: str, previa: PreviaCorrecaoEntrada,
                         confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaCorrecaoEntrada):
            raise domain.ValidationError("previa: invalida")
        pedido = self._pedido_correcao_entrada(
            previa.modalidade, previa.entrada_id, previa.data, previa.conta_id, previa.meio_id, previa.valor_centavos,
            previa.descricao, previa.observacao, previa.motivo)
        if type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0 \
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        if confirmacao is not None and not isinstance(confirmacao, str):
            raise domain.ValidationError("confirmacao: token da previa ou None")
        estorno_id = str(uuid5(UUID(operation_id), "estorno_entrada"))
        nova_id = str(uuid5(UUID(operation_id), "entrada"))

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            projetado, dia_estorno, contas, exige, chave = self._analisar_correcao_entrada(
                ledger, pedido, hoje, estorno_id, nova_id)
            esperada = self._montar_previa_correcao(pedido, hoje, previa.revisao, previa.cabeca, dia_estorno, contas,
                                                    exige, chave)
            if previa != esperada:
                raise domain.ValidationError("previa: divergente da operacao")
            if exige and (not isinstance(confirmacao, str) or not hmac.compare_digest(confirmacao, esperada.token)):
                raise ConfirmacaoDeSaldoNegativoInvalida("correcao exige confirmacao de saldo negativo")
            return projetado, {"estorno_id": estorno_id, "entrada_id": nova_id,
                               "entrada_corrigida_id": pedido["entrada_id"]}

        tipo = _TIPO_MODALIDADE[pedido["modalidade"]]
        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),
                                  transformar=transformar, esperado_revisao=previa.revisao,
                                  esperado_cabeca=previa.cabeca)

    def registrar_entrada(self, *, operation_id: str, conta_id: str, meio_id: str, data: date, valor_centavos: int,
                          descricao: str, observacao: str = "") -> Resultado:
        domain.validate_id(operation_id)
        pedido = {"conta_id": _id(conta_id, "conta_id"), "meio_id": _id(meio_id, "meio_id"),
                  "data": _data(data, "data").isoformat(), "valor_centavos": _valor(valor_centavos),
                  "descricao": _texto(descricao, "descricao", MAX_DESCRICAO, obrigatorio=True),
                  "observacao": _texto(observacao, "observacao", MAX_OBSERVACAO, obrigatorio=False)}
        entrada_id = str(uuid5(UUID(operation_id), "entrada"))

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            _exigir_ativo(_achar(ledger.contas, conta_id, "conta"), "conta")
            _conferir_meio_de_movimentacao(ledger, meio_id)
            if data > hoje:
                raise domain.ValidationError("entrada: data futura")
            nova = domain.Entrada(entrada_id, data, conta_id, meio_id, _decimal(valor_centavos),
                                  pedido["descricao"], pedido["observacao"])
            return replace(ledger, entradas=ledger.entradas + (nova,)), {"entrada_id": entrada_id}

        return self.repo.executar(operation_id=operation_id, tipo="registrar_entrada",
                                  request_hash=hash_pedido("registrar_entrada", pedido), transformar=transformar)

    # ------------------------------------------------------------------ M2.1: obrigação de fornecedor
    def criar_obrigacao_fornecedor(self, *, operation_id: str, fornecedor_id: str, categoria_id: str, descricao: str,
                                   valor_centavos: int, data_origem: date, vencimento: date,
                                   condicao: str) -> Resultado:
        domain.validate_id(operation_id)
        origem, venc = _data(data_origem, "data_origem"), _data(vencimento, "vencimento")
        if venc < origem:
            raise domain.ValidationError("vencimento: anterior a data de origem")
        pedido = {"fornecedor_id": _id(fornecedor_id, "fornecedor_id"), "categoria_id": _id(categoria_id, "categoria_id"),
                  "descricao": _texto(descricao, "descricao", MAX_DESCRICAO, obrigatorio=True),
                  "valor_centavos": _valor(valor_centavos), "data_origem": origem.isoformat(),
                  "vencimento": venc.isoformat(), "condicao": _texto(condicao, "condicao", MAX_CONDICAO, obrigatorio=True)}
        obrigacao_id = str(uuid5(UUID(operation_id), "obrigacao"))

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            _exigir_ativo(_achar(ledger.fornecedores, fornecedor_id, "fornecedor"), "fornecedor")
            _exigir_ativo(_achar(ledger.categorias, categoria_id, "categoria"), "categoria")
            if origem > hoje:
                raise domain.ValidationError("obrigacao: data de origem futura")
            nova = domain.Obrigacao(obrigacao_id, origem, fornecedor_id, categoria_id, pedido["descricao"],
                                    _decimal(valor_centavos), venc, pedido["condicao"])
            return replace(ledger, obrigacoes=ledger.obrigacoes + (nova,)), {"obrigacao_id": obrigacao_id}

        return self.repo.executar(operation_id=operation_id, tipo="criar_obrigacao_fornecedor",
                                  request_hash=hash_pedido("criar_obrigacao_fornecedor", pedido),
                                  transformar=transformar)

    # ------------------------------------------------------------------ M2.2: pagamento de fornecedor
    @staticmethod
    def _pedido_pagamento(obrigacao_id, conta_id, meio_id, data, valor_centavos, observacao) -> dict:
        return {"obrigacao_id": _id(obrigacao_id, "obrigacao_id"), "conta_id": _id(conta_id, "conta_id"),
                "meio_id": _id(meio_id, "meio_id"), "data": _data(data, "data").isoformat(),
                "valor_centavos": _valor(valor_centavos),
                "observacao": _texto(observacao, "observacao", MAX_OBSERVACAO, obrigatorio=False)}

    def previa_pagamento_fornecedor(self, *, obrigacao_id: str, conta_id: str, meio_id: str, data: date,
                                    valor_centavos: int, observacao: str = "") -> PreviaPagamentoFornecedor:
        pedido = self._pedido_pagamento(obrigacao_id, conta_id, meio_id, data, valor_centavos, observacao)
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        a = _analisar_pagamento(estado.ledger, pedido, hoje)
        projetado = _centavos(a.projetado_hoje)
        token = _token(pedido, hoje, a.chave, estado.revisao, estado.cabeca) if a.exige_confirmacao else None
        return PreviaPagamentoFornecedor(
            obrigacao_id, conta_id, meio_id, data, valor_centavos, observacao, hoje, _centavos(a.valor_original),
            _centavos(a.valor_pago), _centavos(a.saldo_aberto), _centavos(a.saldo_hoje), projetado,
            _centavos(a.projetado_na_data), a.exige_confirmacao, token, estado.revisao, estado.cabeca, a.contas)

    def pagar_obrigacao(self, *, operation_id: str, previa: PreviaPagamentoFornecedor,
                        confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaPagamentoFornecedor):
            raise domain.ValidationError("previa: PreviaPagamentoFornecedor obrigatoria")
        pedido = self._pedido_pagamento(previa.obrigacao_id, previa.conta_id, previa.meio_id, previa.data,
                                        previa.valor_centavos, previa.observacao)
        if (type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca)):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        if confirmacao is not None and (not isinstance(confirmacao, str) or not _HEX64.fullmatch(confirmacao)):
            raise domain.ValidationError("confirmacao: token da previa (64 hexadecimais) ou None")
        pagamento_id = str(uuid5(UUID(operation_id), "pagamento"))

        def transformar(ledger):
            # O estado É o da prévia (executar conferiu revisão e cabeça), mas tudo é recalculado do Ledger.
            hoje = _hoje_de(self._hoje)
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            a = _analisar_pagamento(ledger, pedido, hoje)
            if a.exige_confirmacao:
                esperado = _token(pedido, previa.referencia, a.chave, previa.revisao, previa.cabeca)
                if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):
                    raise ConfirmacaoDeSaldoNegativoInvalida(
                        "a operacao exige confirmacao explicita devido ao risco de saldo negativo identificado na previa")
            pagamento = domain.Pagamento(
                id=pagamento_id, obrigacao_id=pedido["obrigacao_id"], data=previa.data, conta_id=pedido["conta_id"],
                meio_id=pedido["meio_id"], valor=_decimal(previa.valor_centavos), observacao=pedido["observacao"])
            return (replace(ledger, pagamentos=ledger.pagamentos + (pagamento,)),
                    {"pagamento_id": pagamento_id, "obrigacao_id": pedido["obrigacao_id"],
                     "valor_centavos": previa.valor_centavos, "data": previa.data.isoformat()})

        return self.repo.executar(operation_id=operation_id, tipo="registrar_pagamento_fornecedor",
                                  request_hash=hash_pedido("registrar_pagamento_fornecedor", pedido),
                                  transformar=transformar, esperado_revisao=previa.revisao,
                                  esperado_cabeca=previa.cabeca)
