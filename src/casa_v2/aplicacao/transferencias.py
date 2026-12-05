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
* **Correção**: estorno + nova transferência **na mesma data**. Corrigir a data para trás não é suportado (pendência da FIN-05).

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

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite, Resultado, RevisaoDesatualizada, agora_utc  # noqa: F401
from ._valores import centavos_de_decimal as _centavos, decimal_de_centavos as _decimal
from .gestao_financeira import MOTIVO_SALDO_NEGATIVO, _congelar, _ids, _motivo, _selo, _token
from .movimentacoes import MAX_OBSERVACAO, _achar, _data, _exigir_ativo, _hoje_de, _id, _texto, _valor
from .pagamentos_funcionarios import _HEX64, ConfirmacaoDeSaldoNegativoInvalida
from .servicos import hash_pedido

REGISTRO = "registrar_transferencia"
ESTORNO = "estornar_transferencia"
CORRECAO = "corrigir_transferencia"
TIPOS = frozenset({REGISTRO, ESTORNO, CORRECAO})

_ID_PREVIA = "00000000-0000-4000-8000-000000000002"


@dataclass(frozen=True)
class ContaAfetada:
    """Saldos reais de uma conta, em centavos, antes e depois da operação, hoje e na data efetiva.

    ``pior_*`` descreve a pior ocorrência de saldo negativo CRIADA ou AGRAVADA pela operação em qualquer data de evento entre a
    data efetiva e hoje (inclusive intermediária, ainda que recomposta depois); ``ocorrencias`` conta essas datas."""
    nome: str
    hoje_antes: int
    hoje_depois: int
    data_antes: int
    data_depois: int
    pior_data: date | None = None
    pior_antes: int | None = None
    pior_depois: int | None = None
    ocorrencias: int = 0


@dataclass(frozen=True)
class PreviaTransferencia:
    tipo: str
    pedido: Mapping                                    # somente leitura, cópia própria da prévia
    referencia: date                                   # "hoje" do relógio injetado, na hora da prévia
    revisao: int
    cabeca: str
    data_efetiva: date
    valores: dict = field(default_factory=dict)        # rótulo técnico -> centavos
    contas: tuple[ContaAfetada, ...] = ()
    exige_confirmacao: bool = False
    motivo_confirmacao: str | None = None
    token_confirmacao: str | None = None
    selo: str = ""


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


def _datas_de_eventos(ledger: domain.Ledger, conta_id: str, de: date, ate: date) -> set[date]:
    """Datas em que algum evento do livro pode mudar o saldo da conta (as mesmas fontes de ``calculations.saldo_real``)."""
    datas = {e.data for e in ledger.entradas if e.conta_id == conta_id}
    trf = {t.id for t in ledger.transferencias if conta_id in (t.conta_origem_id, t.conta_destino_id)}
    datas |= {t.data for t in ledger.transferencias if t.id in trf}
    datas |= {e.data for e in ledger.estornos_transferencia if e.transferencia_id in trf}
    pag = {p.id for p in ledger.pagamentos if p.conta_id == conta_id}
    datas |= {p.data for p in ledger.pagamentos if p.id in pag}
    datas |= {e.data for e in ledger.estornos if e.pagamento_id in pag}
    datas |= {e.data for e in ledger.cheque_eventos if e.pagamento_id in pag}      # compensação de cheque já existente
    return {d for d in datas if de <= d <= ate}


def _contas_afetadas(antes: domain.Ledger, depois: domain.Ledger, hoje: date, dia: date, conta_ids) -> tuple[tuple, int | None]:
    """Saldos de TODAS as contas afetadas (até quatro) em toda data relevante entre a data efetiva e hoje.

    O saldo só muda em datas de evento; por isso basta avaliar a data efetiva, hoje e cada data de evento das contas nos dois
    livros (original e projetado), sempre com ``saldo_real`` do domínio. Criado ou agravado conta; preexistente e inalterado,
    melhorado ou recomposto depois de uma data negativa não apaga a ocorrência da própria data."""
    ia, id_ = calc.construir_indice(antes), calc.construir_indice(depois)
    real = lambda led, ind, cid, d: _centavos(calc.saldo_real(led, cid, d, validar=False, indice=ind))
    saida, negativos, vistos = [], [], set()
    for cid in conta_ids:
        if cid in vistos:
            continue
        vistos.add(cid)
        nome = next(c.nome for c in antes.contas if c.id == cid)
        datas = {dia, hoje} | _datas_de_eventos(antes, cid, dia, hoje) | _datas_de_eventos(depois, cid, dia, hoje)
        pior, n = None, 0
        for d in sorted(datas):
            x1 = real(depois, id_, cid, d)
            if x1 >= 0:
                continue
            x0 = real(antes, ia, cid, d)
            if x1 < x0:
                n += 1
                if pior is None or x1 < pior[2]:
                    pior = (d, x0, x1)
        h0, h1 = real(antes, ia, cid, hoje), real(depois, id_, cid, hoje)
        d0, d1 = real(antes, ia, cid, dia), real(depois, id_, cid, dia)
        saida.append(ContaAfetada(nome, h0, h1, d0, d1, *(pior or (None, None, None)), ocorrencias=n))
        if pior is not None:
            negativos.append(pior[2])
    return tuple(saida), (min(negativos) if negativos else None)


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
    contas, negativo = _contas_afetadas(ledger, novo, hoje, dia, (nova.conta_origem_id, nova.conta_destino_id))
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
    contas, negativo = _contas_afetadas(ledger, novo, hoje, dia, (trf.conta_origem_id, trf.conta_destino_id))
    return _Efeito(novo, {"estorno_id": eid, "transferencia_id": trf.id, "valor_centavos": _centavos(trf.valor),
                          "data": pedido["data"]}, {"valor": _centavos(trf.valor)}, contas, negativo)


def _fx_correcao(ledger, pedido, hoje, op) -> _Efeito:
    domain.validate_ledger(ledger)
    dia = date.fromisoformat(pedido["data"])
    trf = _transferencia(ledger, pedido["transferencia_id"])
    if (pedido["conta_origem_id"], pedido["conta_destino_id"], pedido["valor_centavos"], pedido["observacao"]) == (
            trf.conta_origem_id, trf.conta_destino_id, _centavos(trf.valor), trf.observacao):
        raise domain.ValidationError("transferencia: correcao sem alteracao")
    eid, nid = _ids(op, "estorno", "transferencia")
    est = _estorno(ledger, trf, dia, pedido["motivo"], eid, hoje)
    parcial = replace(ledger, estornos_transferencia=ledger.estornos_transferencia + (est,))
    nova = _nova(parcial, nid, dia, pedido["conta_origem_id"], pedido["conta_destino_id"], pedido["valor_centavos"],
                 pedido["observacao"], hoje, trf.id)
    novo = replace(parcial, transferencias=parcial.transferencias + (nova,))
    domain.validate_ledger(novo)
    contas, negativo = _contas_afetadas(ledger, novo, hoje, dia, (trf.conta_origem_id, trf.conta_destino_id,
                                                                 nova.conta_origem_id, nova.conta_destino_id))
    return _Efeito(novo, {"estorno_id": eid, "transferencia_id": nid, "transferencia_corrigida_id": trf.id,
                          "valor_centavos": pedido["valor_centavos"], "data": pedido["data"]},
                   {"valor_antigo": _centavos(trf.valor), "valor_novo": pedido["valor_centavos"]}, contas, negativo)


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
        raise domain.ValidationError("transferencia: tipo desconhecido")

    # --- prévias
    def _previa(self, tipo: str, pedido: dict) -> PreviaTransferencia:
        hoje = _hoje_de(self._hoje)
        estado = self.repo.carregar()                                # Ledger, revisão e cabeça do MESMO instantâneo
        fx = self._efeito(tipo, estado.ledger, pedido, hoje, _ID_PREVIA)
        motivo = MOTIVO_SALDO_NEGATIVO if fx.negativo is not None else None
        token = _token(tipo, pedido, hoje, motivo, fx.negativo, estado.revisao, estado.cabeca) if motivo else None
        return PreviaTransferencia(tipo, _congelar(pedido), hoje, estado.revisao, estado.cabeca,
                                   date.fromisoformat(pedido["data"]), fx.valores, fx.contas, motivo is not None, motivo,
                                   token, _selo(tipo, pedido))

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
