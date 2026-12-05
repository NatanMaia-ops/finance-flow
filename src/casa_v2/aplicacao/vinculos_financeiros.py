"""Vínculos históricos entre registros financeiros neutralizados e seus substitutos (FIN-05B). Somente leitura.

Contrato para a futura apresentação (FIN-05C): para cada estorno de pagamento e de transferência, qual operação o gravou
(estorno, anulação, retificação, correção ou cancelamento de obrigação), as datas do registro original, da neutralização e do
substituto, e o vínculo ``corrige_id``. Nada aqui calcula dinheiro: saldos e totais continuam em ``calculations``.

A natureza NÃO é inferida das datas: um estorno real pode cair no mesmo dia do registro. Ela vem do tipo da operação
registrada (``operacao_registrada``), conferida contra a cadeia de auditoria no mesmo instantâneo do Ledger
(``RepositorioSqlite.carregar_com_procedencia``), com correspondência bidirecional exata entre as duas (FIN-05B-R2) e com a
procedência de cada estorno (a operação que o inseriu, pelo ``detalhe`` do elo). Só um estorno inserido por operação que não
é de neutralização (por exemplo, semeado) e que nenhuma neutralização reivindica fica com natureza ``indeterminada``; nenhum
marcador implícito é inventado. Divergência entre auditoria e operações, ou operação que aponta para um registro ausente,
alheio ou incoerente com o Ledger, é erro (falha fechado).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid5

from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from . import gestao_financeira as gf
from ._valores import centavos_de_decimal as _centavos
from . import transferencias as tf
from .estornos_funcionarios import TIPO_ESTORNO as ESTORNO_FUNCIONARIO

ESTORNO = "estorno"
ANULACAO = "anulacao"
RETIFICACAO = "retificacao"
CORRECAO = "correcao"
CANCELAMENTO_OBRIGACAO = "cancelamento_obrigacao"
INDETERMINADA = "indeterminada"

PAGAMENTO = "pagamento"
TRANSFERENCIA = "transferencia"

NATUREZA_POR_TIPO = {
    gf.ESTORNO_FORNECEDOR: ESTORNO, ESTORNO_FUNCIONARIO: ESTORNO, tf.ESTORNO: ESTORNO,
    gf.ANULACAO_FORNECEDOR: ANULACAO, gf.ANULACAO_FUNCIONARIO: ANULACAO, tf.ANULACAO: ANULACAO,
    gf.RETIFICACAO_FORNECEDOR: RETIFICACAO, gf.RETIFICACAO_FUNCIONARIO: RETIFICACAO, tf.RETIFICACAO: RETIFICACAO,
    gf.CORRECAO_FORNECEDOR: CORRECAO, gf.CORRECAO_FUNCIONARIO: CORRECAO, tf.CORRECAO: CORRECAO,
    gf.CANCELAMENTO_OBRIGACAO: CANCELAMENTO_OBRIGACAO,
}
_TIPOS_DE_TRANSFERENCIA = frozenset({tf.ESTORNO, tf.ANULACAO, tf.RETIFICACAO, tf.CORRECAO})
_CHAVE_SUBSTITUTO = {PAGAMENTO: "pagamento_id", TRANSFERENCIA: "transferencia_id"}
_TABELAS_DE_ESTORNO = ("estorno", "estorno_transferencia")         # nomes das tabelas (esquema), na ordem dos grupos


@dataclass(frozen=True)
class Neutralizacao:
    """Um estorno (de pagamento ou de transferência) e o que ele neutralizou."""
    estorno_id: str
    especie: str                       # "pagamento" ou "transferencia"
    registro_id: str                   # pagamento ou transferência neutralizado (o original)
    natureza: str                      # estorno, anulacao, retificacao, correcao, cancelamento_obrigacao, indeterminada
    tipo_operacao: str | None          # tipo da operação registrada; None se indeterminada
    operation_id: str | None
    data_registro: date                # data financeira do original
    data_neutralizacao: date           # data financeira do estorno
    valor_centavos: int
    motivo: str
    substituto_id: str | None          # registro com ``corrige_id`` = original, gravado pela mesma operação
    data_substituto: date | None


def _incoerente() -> domain.ValidationError:
    return domain.ValidationError("vinculos: operacao registrada incoerente com o Ledger")


class ServicoVinculosFinanceiros:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def consultar_neutralizacoes(self) -> tuple[Neutralizacao, ...]:
        """Todas as neutralizações, na ordem de gravação dos estornos (pagamentos e depois transferências)."""
        estado, ops, procedencia = self.repo.carregar_com_procedencia(NATUREZA_POR_TIPO, _TABELAS_DE_ESTORNO)
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        pagamentos = {p.id: p for p in ledger.pagamentos}
        transferencias = {t.id: t for t in ledger.transferencias}
        estornos = {e.id: (PAGAMENTO, e) for e in ledger.estornos}
        estornos.update({e.id: (TRANSFERENCIA, e) for e in ledger.estornos_transferencia})
        origem: dict[str, tuple[str, str, dict]] = {}          # estorno_id -> (tipo, operation_id, resultado)

        def marcar(estorno_id: str, especie: str, tipo: str, op_id: str, dados: dict) -> None:
            par = estornos.get(estorno_id)
            if par is None or par[0] != especie or estorno_id in origem:
                raise _incoerente()
            origem[estorno_id] = (tipo, op_id, dados)

        for op_id, tipo, _rev, dados in ops:
            especie = TRANSFERENCIA if tipo in _TIPOS_DE_TRANSFERENCIA else PAGAMENTO
            if tipo == gf.CANCELAMENTO_OBRIGACAO:
                # O cancelamento não lista os estornos no resultado; os ids são derivados do operation_id (gestao_financeira).
                ob = dados.get("obrigacao_id")
                achados = [e.id for e in ledger.estornos if pagamentos[e.pagamento_id].obrigacao_id == ob
                           and e.id == str(uuid5(UUID(op_id), f"estorno:{e.pagamento_id}"))]
                if len(achados) != dados.get("estornos"):
                    raise _incoerente()
                for eid in achados:
                    marcar(eid, PAGAMENTO, tipo, op_id, dados)
                continue
            if not isinstance(dados.get("estorno_id"), str):
                raise _incoerente()
            marcar(dados["estorno_id"], especie, tipo, op_id, dados)

        # FIN-05B-R2: a operação que INSERIU cada estorno (procedência na auditoria) tem de confirmar a que o reivindica. Se a
        # inseridora é de um tipo de neutralização, o resultado dela tem de apontar para este estorno; se não é (semente,
        # migração), nenhuma operação de neutralização pode reivindicá-lo, e só então a natureza fica ``indeterminada``.
        quem_inseriu = dict(zip((e.id for e in ledger.estornos), procedencia[_TABELAS_DE_ESTORNO[0]]))
        quem_inseriu.update(zip((e.id for e in ledger.estornos_transferencia), procedencia[_TABELAS_DE_ESTORNO[1]]))
        if len(quem_inseriu) != len(estornos):
            raise _incoerente()
        for estorno_id, (op_ins, tipo_ins) in quem_inseriu.items():
            reivindicado = origem.get(estorno_id)
            if tipo_ins in NATUREZA_POR_TIPO:
                if reivindicado is None or reivindicado[1] != op_ins:
                    raise _incoerente()
            elif reivindicado is not None:
                raise _incoerente()

        saida = []
        for estorno_id, (especie, est) in estornos.items():
            registros = pagamentos if especie == PAGAMENTO else transferencias
            alvo_id = est.pagamento_id if especie == PAGAMENTO else est.transferencia_id
            original = registros[alvo_id]
            tipo, op_id, dados = origem.get(estorno_id, (None, None, {}))
            natureza = NATUREZA_POR_TIPO[tipo] if tipo else INDETERMINADA
            alvo_resultado = dados.get("transferencia_corrigida_id" if especie == TRANSFERENCIA else "pagamento_corrigido_id")
            if natureza in (RETIFICACAO, CORRECAO):
                substituto = registros.get(dados.get(_CHAVE_SUBSTITUTO[especie]))
                if substituto is None or substituto.corrige_id != original.id or alvo_resultado != original.id:
                    raise _incoerente()
            else:
                if natureza != INDETERMINADA and natureza != CANCELAMENTO_OBRIGACAO and dados.get(
                        _CHAVE_SUBSTITUTO[especie]) != original.id:
                    raise _incoerente()
                substituto = None
            if natureza == ANULACAO and est.data != original.data:
                raise _incoerente()
            saida.append(Neutralizacao(
                estorno_id, especie, original.id, natureza, tipo, op_id, original.data, est.data, _centavos(est.valor),
                est.motivo, substituto.id if substituto else None, substituto.data if substituto else None))
        return tuple(saida)

    def por_registro(self) -> dict[str, Neutralizacao]:
        """Neutralização indexada pelo id do registro original (no máximo uma: o domínio proíbe estorno duplicado)."""
        return {n.registro_id: n for n in self.consultar_neutralizacoes()}
