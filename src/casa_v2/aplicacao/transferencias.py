"""Transferências entre contas financeiras (FIN-04): registro, estorno e correção.

Nada aqui muda o domínio nem o esquema. Tudo vira acréscimos (``Transferencia``, ``EstornoTransferencia``), sempre dentro de UMA
chamada de ``RepositorioSqlite.executar``: a correção (estorno + nova transferência) é atômica, com ``validate_ledger`` antes do
COMMIT, replay por ``operation_id`` + ``request_hash``, precondição de revisão e cabeça, auditoria encadeada e testemunha.

Uma transferência é movimento interno: tira da conta de origem e põe na de destino o mesmo valor, a partir da sua data. Não é
receita, despesa, obrigação nem pagamento; o saldo consolidado não muda. O estorno é um registro novo com data própria (o
dinheiro volta ao saldo a partir dessa data; a história entre as duas datas continua mostrando a transferência). Estornar um
lançamento aqui não executa transferência bancária real.

Semântica temporal (a mesma da FIN-03, ver ``docs/FIN04_TRANSFERENCIAS.md``):

* **Registro**: data entre a abertura das duas contas e hoje; as duas contas precisam estar ativas.
* **Estorno**: data entre a da transferência e hoje. Contas inativadas depois não impedem a reversão.
* **Correção**: estorno + nova transferência **na mesma data**.
* **Anulação** (FIN-05B): estorno integral na data da própria transferência, escolhida pelo serviço.
* **Retificação** (FIN-05B): anulação na data original + transferência substituta na data corrigida (anterior, igual ou
  posterior), numa única operação; a avaliação de saldo negativo começa na menor das duas datas.

Confirmação explícita (token amarrado ao pedido, ao dia, ao menor saldo negativo, à revisão e à cabeça) quando QUALQUER conta
afetada tem saldo negativo CRIADO ou AGRAVADO pela operação em alguma data relevante: a data efetiva, hoje e cada data de evento
financeiro (entradas, pagamentos e estornos, transferências e estornos, eventos de cheque) entre as duas, avaliadas nos livros
original e projetado com ``calculations.saldo_real``. Negativo preexistente inalterado, melhorado ou recomposto não exige.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Callable, Mapping
from uuid import UUID, uuid5

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada, agora_utc  # noqa: F401
from ._valores import centavos_de_decimal as _centavos, decimal_de_centavos as _decimal
from ._previa_canonica import congelar_mapa, conferir_conteudo
from ._saldos_temporais import ContaAfetada, avaliar_contas, id_provisorio
from .gestao_financeira import MOTIVO_SALDO_NEGATIVO, _congelar, _ids, _motivo, _selo, _token
from .movimentacoes import MAX_OBSERVACAO, _achar, _data, _exigir_ativo, _hoje_de, _id, _texto, _valor
from .pagamentos_funcionarios import _HEX64, ConfirmacaoDeSaldoNegativoInvalida
from .servicos import hash_pedido

REGISTRO = "registrar_transferencia"
ESTORNO = "estornar_transferencia"
CORRECAO = "corrigir_transferencia"
# FIN-05B: anulação (estorno integral na data da própria transferência, escolhida pelo serviço) e retificação (anulação +
# transferência substituta na data corrigida, numa única operação).
ANULACAO = "anular_transferencia"
RETIFICACAO = "retificar_transferencia"
TIPOS = frozenset({REGISTRO, ESTORNO, CORRECAO, ANULACAO, RETIFICACAO})

_ID_PREVIA = "00000000-0000-4000-8000-000000000002"


@dataclass(frozen=True)
class PreviaTransferencia:
    tipo: str
    pedido: Mapping                                    # somente leitura, cópia própria da prévia
    referencia: date                                   # "hoje" do relógio injetado, na hora da prévia
    revisao: int
    cabeca: str
    data_efetiva: date
    valores: Mapping = field(default_factory=dict)     # rótulo técnico -> centavos (MappingProxyType, cópia própria; R2)
    contas: tuple[ContaAfetada, ...] = ()
    exige_confirmacao: bool = False
    motivo_confirmacao: str | None = None
    token_confirmacao: str | None = None
    selo: str = ""
    datas: Mapping = field(default_factory=dict)       # FIN-05B: "original", "anulacao", "substituto" -> date (anular/retificar)


@dataclass(frozen=True)
class LinhaTransferencia:
    transferencia_id: str
    data: date
    origem_id: str
    origem: str
    destino_id: str
    destino: str
    valor_centavos: int
    observacao: str
    estornada: bool
    data_estorno: date | None
    motivo_estorno: str | None
    corrige_id: str | None
    corrigida_por_id: str | None
    estorno_de_correcao: bool                          # estornada por uma correção (há transferência substituta)


@dataclass(frozen=True)
class _Efeito:
    novo: domain.Ledger
    dados: dict
    valores: dict
    contas: tuple[ContaAfetada, ...]
    negativo: int | None                               # menor saldo negativo causado pela operação, se houver
    data_efetiva: date | None = None                   # quando não vem no pedido (anulação): a data do original
    datas: dict = field(default_factory=dict)          # FIN-05B: datas do original, da anulação e do substituto


def _nova(ledger: domain.Ledger, nid: str, dia: date, origem_id: str, destino_id: str, valor: int, obs: str,
          hoje: date, corrige_id: str | None) -> domain.Transferencia:
    """Regras do registro: contas existentes, ativas e distintas; data nunca futura nem anterior à abertura das duas."""
    if origem_id == destino_id:
        raise domain.ValidationError("transferencia: origem e destino iguais")
    origem = _exigir_ativo(_achar(ledger.contas, origem_id, "conta de origem"), "conta de origem")
    destino = _exigir_ativo(_achar(ledger.contas, destino_id, "conta de destino"), "conta de destino")
    if dia > hoje:
        raise domain.ValidationError("transferencia: data futura")
    if dia < origem.data_abertura or dia < destino.data_abertura:
        raise domain.ValidationError("transferencia: anterior a abertura da conta")
    return domain.Transferencia(nid, dia, origem_id, destino_id, _decimal(valor), obs, corrige_id=corrige_id)


def _estorno(ledger: domain.Ledger, trf: domain.Transferencia, dia: date, motivo: str, eid: str,
             hoje: date) -> domain.EstornoTransferencia:
    if any(e.transferencia_id == trf.id for e in ledger.estornos_transferencia):
        raise domain.ValidationError("estorno_transferencia: transferencia ja estornada")
    if dia > hoje:
        raise domain.ValidationError("estorno_transferencia: data futura")
    if dia < trf.data:
        raise domain.ValidationError("estorno_transferencia: anterior a data da transferencia")
    return domain.EstornoTransferencia(eid, trf.id, dia, trf.valor, motivo)


def _transferencia(ledger: domain.Ledger, transferencia_id: str) -> domain.Transferencia:
    return _achar(ledger.transferencias, transferencia_id, "transferencia")


def _fx_registro(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    (tid,) = _ids(op, "transferencia")
    nova = _nova(ledger, tid, dia, pedido["conta_origem_id"], pedido["conta_destino_id"], pedido["valor_centavos"],
                 pedido["observacao"], hoje, None)
    novo = replace(ledger, transferencias=ledger.transferencias + (nova,))
    domain.validate_ledger(novo)
    contas, negativo = avaliar_contas(ledger, novo, hoje, dia, (nova.conta_origem_id, nova.conta_destino_id))
    return _Efeito(novo, {"transferencia_id": tid, "valor_centavos": pedido["valor_centavos"], "data": pedido["data"]},
                   {"valor": pedido["valor_centavos"]}, contas, negativo)


def _fx_estorno(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    trf = _transferencia(ledger, pedido["transferencia_id"])
    (eid,) = _ids(op, "estorno")
    est = _estorno(ledger, trf, dia, pedido["motivo"], eid, hoje)
    novo = replace(ledger, estornos_transferencia=ledger.estornos_transferencia + (est,))
    domain.validate_ledger(novo)
    contas, negativo = avaliar_contas(ledger, novo, hoje, dia, (trf.conta_origem_id, trf.conta_destino_id))
    return _Efeito(novo, {"estorno_id": eid, "transferencia_id": trf.id, "valor_centavos": _centavos(trf.valor),
                          "data": pedido["data"]}, {"valor": _centavos(trf.valor)}, contas, negativo)


def _fx_anulacao(ledger, pedido, hoje, op) -> _Efeito:
    """Anulação: estorno integral na data da PRÓPRIA transferência (o chamador não escolhe a data). O crédito da conta de
    destino some desde a data original: a avaliação temporal começa nela e vai até hoje, nas duas contas."""
    domain.validate_ledger(ledger)
    trf = _transferencia(ledger, pedido["transferencia_id"])
    (eid,) = (id_provisorio(ledger, i) for i in _ids(op, "anulacao"))
    est = _estorno(ledger, trf, trf.data, pedido["motivo"], eid, hoje)
    novo = replace(ledger, estornos_transferencia=ledger.estornos_transferencia + (est,))
    domain.validate_ledger(novo)
    contas, negativo = avaliar_contas(ledger, novo, hoje, trf.data, (trf.conta_origem_id, trf.conta_destino_id))
    return _Efeito(novo, {"estorno_id": eid, "transferencia_id": trf.id, "valor_centavos": _centavos(trf.valor),
                          "data": trf.data.isoformat()}, {"valor": _centavos(trf.valor)}, contas, negativo,
                   trf.data, {"original": trf.data, "anulacao": trf.data})


def _fx_correcao(ledger, pedido, hoje, op) -> _Efeito:
    return _substituir(ledger, pedido, hoje, op, retroativa=False)


def _fx_retificacao(ledger, pedido, hoje, op) -> _Efeito:
    return _substituir(ledger, pedido, hoje, op, retroativa=True)


def _substituir(ledger, pedido, hoje, op, *, retroativa: bool) -> _Efeito:
    """Correção (FIN-04: estorno e substituta na mesma data, a do pedido) ou retificação (FIN-05B: a original é neutralizada
    na SUA data e a substituta entra na data do pedido). Na retificação a avaliação começa na menor das duas datas: se a nova
    data é posterior, o crédito original some desde a data original e um negativo intermediário não pode ficar escondido."""
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    trf = _transferencia(ledger, pedido["transferencia_id"])
    atual = (pedido["conta_origem_id"], pedido["conta_destino_id"], pedido["valor_centavos"], pedido["observacao"])
    if atual == (trf.conta_origem_id, trf.conta_destino_id, _centavos(trf.valor), trf.observacao) and (
            not retroativa or dia == trf.data):
        raise domain.ValidationError("transferencia: retificacao sem alteracao" if retroativa
                                     else "transferencia: correcao sem alteracao")
    if retroativa:
        eid, nid = (id_provisorio(ledger, i) for i in _ids(op, "anulacao", "substituta"))
    else:
        eid, nid = _ids(op, "estorno", "transferencia")
    est = _estorno(ledger, trf, trf.data if retroativa else dia, pedido["motivo"], eid, hoje)
    parcial = replace(ledger, estornos_transferencia=ledger.estornos_transferencia + (est,))
    nova = _nova(parcial, nid, dia, pedido["conta_origem_id"], pedido["conta_destino_id"], pedido["valor_centavos"],
                 pedido["observacao"], hoje, trf.id)
    novo = replace(parcial, transferencias=parcial.transferencias + (nova,))
    domain.validate_ledger(novo)
    contas, negativo = avaliar_contas(ledger, novo, hoje, dia, (trf.conta_origem_id, trf.conta_destino_id,
                                                                 nova.conta_origem_id, nova.conta_destino_id),
                                      datas_afetadas=(trf.data,) if retroativa else ())
    dados = {"estorno_id": eid, "transferencia_id": nid, "transferencia_corrigida_id": trf.id,
             "valor_centavos": pedido["valor_centavos"], "data": pedido["data"]}
    if retroativa:
        dados["data_original"] = trf.data.isoformat()
    return _Efeito(novo, dados, {"valor_antigo": _centavos(trf.valor), "valor_novo": pedido["valor_centavos"]}, contas,
                   negativo, dia, {"original": trf.data, "anulacao": trf.data, "substituto": dia} if retroativa else {})


class ServicoTransferencias:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje

    # --- pedidos canônicos (validam sem consultar o banco)
    @staticmethod
    def _pedido_registro(conta_origem_id, conta_destino_id, data, valor_centavos, observacao) -> dict:
        return {"conta_origem_id": _id(conta_origem_id, "conta_origem_id"),
                "conta_destino_id": _id(conta_destino_id, "conta_destino_id"),
                "data": _data(data, "data").isoformat(), "valor_centavos": _valor(valor_centavos),
                "observacao": _texto(observacao, "observacao", MAX_OBSERVACAO, obrigatorio=False)}

    @staticmethod
    def _pedido_estorno(transferencia_id, data, motivo) -> dict:
        return {"transferencia_id": _id(transferencia_id, "transferencia_id"), "data": _data(data, "data").isoformat(),
                "motivo": _motivo(motivo)}

    @classmethod
    def _pedido_correcao(cls, transferencia_id, data, motivo, conta_origem_id, conta_destino_id, valor_centavos,
                         observacao) -> dict:
        p = cls._pedido_estorno(transferencia_id, data, motivo)
        p.update({k: v for k, v in cls._pedido_registro(conta_origem_id, conta_destino_id, data, valor_centavos,
                                                        observacao).items() if k != "data"})
        return p

    def _efeito(self, tipo: str, ledger, pedido: dict, hoje: date, operation_id: str) -> _Efeito:
        if tipo == REGISTRO:
            return _fx_registro(ledger, pedido, hoje, operation_id)
        if tipo == ESTORNO:
            return _fx_estorno(ledger, pedido, hoje, operation_id)
        if tipo == CORRECAO:
            return _fx_correcao(ledger, pedido, hoje, operation_id)
        if tipo == ANULACAO:
            return _fx_anulacao(ledger, pedido, hoje, operation_id)
        if tipo == RETIFICACAO:
            return _fx_retificacao(ledger, pedido, hoje, operation_id)
        raise domain.ValidationError("transferencia: tipo desconhecido")

    # --- prévias
    def _previa(self, tipo: str, pedido: dict) -> PreviaTransferencia:
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        fx = self._efeito(tipo, estado.ledger, pedido, hoje, _ID_PREVIA)
        return self._montar_previa(tipo, pedido, hoje, estado.revisao, estado.cabeca, fx)

    @staticmethod
    def _montar_previa(tipo: str, pedido: dict, hoje: date, revisao: int, cabeca: str, fx: _Efeito) -> PreviaTransferencia:
        """Única construção da prévia: usada na prévia e, na confirmação, para reconstruir o que deveria ter sido mostrado.
        Estruturas próprias e somente leitura (FIN-05B-R2)."""
        motivo = MOTIVO_SALDO_NEGATIVO if fx.negativo is not None else None
        token = _token(tipo, pedido, hoje, motivo, fx.negativo, revisao, cabeca) if motivo else None
        efetiva = fx.data_efetiva or date.fromisoformat(pedido["data"])
        return PreviaTransferencia(tipo, _congelar(pedido), hoje, revisao, cabeca, efetiva, congelar_mapa(fx.valores),
                                   tuple(fx.contas), motivo is not None, motivo, token, _selo(tipo, pedido),
                                   congelar_mapa(fx.datas))

    def previa_registro(self, *, conta_origem_id: str, conta_destino_id: str, data: date, valor_centavos: int,
                        observacao: str = "") -> PreviaTransferencia:
        return self._previa(REGISTRO, self._pedido_registro(conta_origem_id, conta_destino_id, data, valor_centavos,
                                                            observacao))

    def previa_estorno(self, *, transferencia_id: str, data: date, motivo: str) -> PreviaTransferencia:
        return self._previa(ESTORNO, self._pedido_estorno(transferencia_id, data, motivo))

    def previa_correcao(self, *, transferencia_id: str, data: date, motivo: str, conta_origem_id: str,
                        conta_destino_id: str, valor_centavos: int, observacao: str = "") -> PreviaTransferencia:
        return self._previa(CORRECAO, self._pedido_correcao(transferencia_id, data, motivo, conta_origem_id,
                                                            conta_destino_id, valor_centavos, observacao))

    # --- FIN-05B: anulação e retificação retroativas
    @staticmethod
    def _pedido_anulacao(transferencia_id, motivo) -> dict:
        """Sem data: a anulação acontece na data da própria transferência, determinada pelo serviço a partir do Ledger."""
        return {"transferencia_id": _id(transferencia_id, "transferencia_id"), "motivo": _motivo(motivo)}

    def previa_anulacao(self, *, transferencia_id: str, motivo: str) -> PreviaTransferencia:
        """Anulação: estorno integral na data da própria transferência (retroativa: muda saldos desde a data original)."""
        return self._previa(ANULACAO, self._pedido_anulacao(transferencia_id, motivo))

    def previa_retificacao(self, *, transferencia_id: str, data: date, motivo: str, conta_origem_id: str,
                           conta_destino_id: str, valor_centavos: int, observacao: str = "") -> PreviaTransferencia:
        """Retificação: anulação na data original + transferência substituta (``corrige_id``) na ``data`` corrigida."""
        return self._previa(RETIFICACAO, self._pedido_correcao(transferencia_id, data, motivo, conta_origem_id,
                                                               conta_destino_id, valor_centavos, observacao))

    # --- confirmação (uma única transação)
    def confirmar(self, *, operation_id: str, previa: PreviaTransferencia, confirmacao: str | None = None) -> Resultado:
        domain.validate_id(operation_id)
        if not isinstance(previa, PreviaTransferencia) or previa.tipo not in TIPOS:
            raise domain.ValidationError("previa: PreviaTransferencia obrigatoria")
        tipo = previa.tipo
        if (type(previa.referencia) is not date or type(previa.revisao) is not int or previa.revisao < 0
                or not isinstance(previa.cabeca, str) or not _HEX64.fullmatch(previa.cabeca)):
            raise domain.ValidationError("previa: identidade (referencia, revisao, cabeca) invalida")
        if confirmacao is not None and (not isinstance(confirmacao, str) or not _HEX64.fullmatch(confirmacao)):
            raise domain.ValidationError("confirmacao: token da previa (64 hexadecimais) ou None")
        if (not isinstance(previa.pedido, Mapping) or not isinstance(previa.selo, str)
                or not _HEX64.fullmatch(previa.selo)):
            raise domain.ValidationError("previa: pedido invalido")
        pedido = self._revalidar_pedido(tipo, dict(previa.pedido))   # copia local: o que segue usa só ela
        if not hmac.compare_digest(_selo(tipo, pedido), previa.selo):
            raise domain.ValidationError("previa: pedido diferente do apresentado")

        def transformar(ledger):
            hoje = _hoje_de(self._hoje)
            if hoje != previa.referencia:
                raise RevisaoDesatualizada("o dia mudou desde a previa")
            fx = self._efeito(tipo, ledger, pedido, hoje, operation_id)
            # FIN-05B-R2: o conteúdo apresentado tem de ser exatamente o desta execução (ver gestao_financeira.confirmar).
            conferir_conteudo(previa, self._montar_previa(tipo, pedido, previa.referencia, previa.revisao, previa.cabeca, fx))
            if fx.negativo is not None:
                esperado = _token(tipo, pedido, previa.referencia, MOTIVO_SALDO_NEGATIVO, fx.negativo, previa.revisao,
                                  previa.cabeca)
                if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):
                    raise ConfirmacaoDeSaldoNegativoInvalida("exige a confirmacao desta previa")
            return fx.novo, fx.dados

        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),
                                  transformar=transformar, esperado_revisao=previa.revisao,
                                  esperado_cabeca=previa.cabeca)

    def _revalidar_pedido(self, tipo: str, p: dict) -> dict:
        """O pedido da prévia é revalidado como se tivesse chegado agora: uma prévia adulterada não escapa do contrato."""
        try:
            if tipo == ANULACAO:
                if set(p) != {"transferencia_id", "motivo"}:     # a data da anulação nunca vem do chamador
                    raise domain.ValidationError("previa: pedido invalido")
                return self._pedido_anulacao(p["transferencia_id"], p["motivo"])
            d = date.fromisoformat(p["data"])
            if tipo == REGISTRO:
                return self._pedido_registro(p["conta_origem_id"], p["conta_destino_id"], d, p["valor_centavos"],
                                             p["observacao"])
            if tipo == ESTORNO:
                return self._pedido_estorno(p["transferencia_id"], d, p["motivo"])
            return self._pedido_correcao(p["transferencia_id"], d, p["motivo"], p["conta_origem_id"],
                                         p["conta_destino_id"], p["valor_centavos"], p["observacao"])
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, domain.ValidationError):
                raise
            raise domain.ValidationError("previa: pedido invalido") from exc

    # --- consulta (somente leitura; nenhum cálculo financeiro novo)
    def consultar_transferencias(self) -> tuple[LinhaTransferencia, ...]:
        """Transferências do Ledger, da mais recente para a mais antiga (empate: ordem de registro, a mais nova primeiro)."""
        ledger = self.repo.carregar().ledger
        nomes = {c.id: c.nome for c in ledger.contas}
        estornos = {e.transferencia_id: e for e in ledger.estornos_transferencia}
        corrigida_por = {t.corrige_id: t.id for t in ledger.transferencias if t.corrige_id}
        linhas = []
        for pos, t in enumerate(ledger.transferencias):
            e = estornos.get(t.id)
            linhas.append((t.data, pos, LinhaTransferencia(
                t.id, t.data, t.conta_origem_id, nomes[t.conta_origem_id], t.conta_destino_id, nomes[t.conta_destino_id],
                _centavos(t.valor), t.observacao, e is not None, e.data if e else None, e.motivo if e else None,
                t.corrige_id, corrigida_por.get(t.id), t.id in corrigida_por)))
        return tuple(l for _, _, l in sorted(linhas, key=lambda x: (x[0], x[1]), reverse=True))
