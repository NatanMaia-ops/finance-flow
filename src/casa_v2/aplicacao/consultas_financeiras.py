"""Consultas financeiras centralizadas (DEV-01C2): posição financeira, pendências, histórico unificado e cadastros.

Somente leitura: nenhuma função aqui escreve no banco, gera ``operation_id`` ou altera revisão, auditoria ou testemunha.
Todos os cálculos financeiros vêm exclusivamente de ``dominio.calculations`` e ``dominio.domain`` (``validate_ledger``,
``construir_indice``, ``saldo_real``, ``cheques_a_compensar``, ``saldo_real_consolidado``, ``cheques_a_compensar_total``,
``total_pendencias_fornecedores``, ``disponivel_operacional``, ``obrigacao_de_fornecedor``, ``obrigacoes_pendentes``,
``saldo_aberto``, ``total_pago_liquido``, ``cheques_pendentes_obrigacao``, ``estado_obrigacao``, ``janela_vencimento`` e
``estado_cheque_em_eventos``). Valores saem em centavos inteiros (``int``); nunca ``float``.

Regras críticas preservadas:
- Obrigações técnicas de pagamentos avulsos de funcionários nunca entram nas pendências de fornecedores nem aparecem como
  dívida vinculada no histórico unificado.
- O disponível operacional é exclusivamente consolidado e nunca é apresentado como saldo individual de conta.
- Consultas permanecem disponíveis durante pendência de história indeterminada (``HistoriaPendente``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..dominio import calculations as calc
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .pagamentos_funcionarios import _centavos

JANELA_TODAS = "todas"
JANELAS_VALIDAS = frozenset({JANELA_TODAS, "vencida", "hoje", "proximos_7", "proximos_30"})

SITUACAO_TODAS = "todas"
SITUACOES_PENDENCIA = frozenset({SITUACAO_TODAS, *(e.value for e in domain.EstadoObrigacao)})

TIPO_BENEFICIARIO_TODOS = "todos"
TIPO_FORNECEDOR = "fornecedor"
TIPO_FUNCIONARIO = "funcionario"
TIPOS_BENEFICIARIO = frozenset({TIPO_BENEFICIARIO_TODOS, TIPO_FORNECEDOR, TIPO_FUNCIONARIO})

SITUACAO_PAGAMENTO_ATIVO = "ATIVO"
SITUACAO_PAGAMENTO_ESTORNADO = "ESTORNADO"
SITUACAO_CHEQUE_EMITIDO = "CHEQUE_EMITIDO"
SITUACAO_CHEQUE_COMPENSADO = "CHEQUE_COMPENSADO"
SITUACAO_CHEQUE_DEVOLVIDO = "CHEQUE_DEVOLVIDO"
SITUACAO_CHEQUE_CANCELADO = "CHEQUE_CANCELADO"


# ------------------------------------------------------------------ cadastros auxiliares para filtros
@dataclass(frozen=True)
class ItemCadastroAuxiliar:
    id: str
    nome: str
    ativo: bool


@dataclass(frozen=True)
class ItemContaAuxiliar:
    id: str
    nome: str
    natureza_conta: str
    ativo: bool


@dataclass(frozen=True)
class ItemMeioAuxiliar:
    id: str
    nome: str
    natureza: str
    ativo: bool
    eh_cheque: bool


@dataclass(frozen=True)
class CadastrosAuxiliares:
    revisao: int
    cabeca: str
    fornecedores: tuple[ItemCadastroAuxiliar, ...]
    categorias: tuple[ItemCadastroAuxiliar, ...]
    contas: tuple[ItemContaAuxiliar, ...]
    meios: tuple[ItemMeioAuxiliar, ...]
    funcionarios: tuple[ItemCadastroAuxiliar, ...]


# ------------------------------------------------------------------ posição financeira (por conta e consolidada)
@dataclass(frozen=True)
class PosicaoConta:
    conta_id: str
    nome: str
    natureza_conta: str
    ativo: bool
    saldo_real_centavos: int
    cheques_a_compensar_centavos: int
    saldo_apos_cheques_centavos: int


@dataclass(frozen=True)
class PosicaoFinanceira:
    referencia: date
    revisao: int
    cabeca: str
    contas: tuple[PosicaoConta, ...]
    saldo_real_consolidado_centavos: int
    cheques_a_compensar_total_centavos: int
    total_pendencias_fornecedores_centavos: int
    disponivel_operacional_centavos: int


# ------------------------------------------------------------------ pendências de fornecedores
@dataclass(frozen=True)
class ItemPendencia:
    obrigacao_id: str
    fornecedor_id: str
    fornecedor_nome: str
    categoria_id: str
    categoria_nome: str | None
    descricao: str
    condicao: str
    data_origem: date
    vencimento: date
    valor_original_centavos: int
    total_pago_liquido_centavos: int
    cheques_pendentes_centavos: int
    saldo_aberto_centavos: int
    estado: str
    em_aberto: bool
    janelas_vencimento: tuple[str, ...]
    data_cancelamento: date | None
    motivo_cancelamento: str | None


@dataclass(frozen=True)
class ConsultaPendencias:
    referencia: date
    revisao: int
    cabeca: str
    itens: tuple[ItemPendencia, ...]
    total_pendencias_fornecedores_centavos: int
    saldo_aberto_filtrado_centavos: int


# ------------------------------------------------------------------ histórico unificado de pagamentos
@dataclass(frozen=True)
class EventoChequeHistorico:
    evento_id: str
    tipo_evento: str
    data: date
    motivo: str


@dataclass(frozen=True)
class ItemHistoricoPagamento:
    pagamento_id: str
    data: date
    valor_centavos: int
    conta_id: str
    conta_nome: str
    meio_id: str
    meio_nome: str
    eh_cheque: bool
    tipo_beneficiario: str                   # "fornecedor" ou "funcionario"
    beneficiario_id: str
    beneficiario_nome: str
    categoria_id: str
    categoria_nome: str | None
    obrigacao_id: str | None                 # somente quando é obrigação real de fornecedor
    obrigacao_descricao: str | None
    obrigacao_vencimento: date | None
    observacao: str
    situacao: str
    estorno_id: str | None
    estorno_data: date | None
    estorno_motivo: str | None
    cheque_numero: str | None
    cheque_bom_para: date | None
    estado_cheque: str | None
    eventos_cheque: tuple[EventoChequeHistorico, ...]


@dataclass(frozen=True)
class HistoricoPagamentos:
    revisao: int
    cabeca: str
    itens: tuple[ItemHistoricoPagamento, ...]


@dataclass(frozen=True)
class ItemHistoricoEntrada:
    entrada_id: str
    data: date
    valor_centavos: int
    conta_id: str
    conta_nome: str
    meio_id: str
    meio_nome: str
    descricao: str
    observacao: str
    situacao: str                            # "EFETIVA" (o domínio só admite o estado efetivo)


@dataclass(frozen=True)
class HistoricoEntradas:
    revisao: int
    cabeca: str
    itens: tuple[ItemHistoricoEntrada, ...]
    total_centavos: int                      # soma dos itens listados (já filtrados)


# ------------------------------------------------------------------ validações de entrada de consulta
def _validar_data(valor, nome: str) -> date:
    if type(valor) is not date:
        raise domain.ValidationError(f"{nome}: date obrigatorio")
    return valor


def _validar_periodo(inicio: date | None, fim: date | None) -> None:
    if inicio is not None:
        _validar_data(inicio, "data_inicio")
    if fim is not None:
        _validar_data(fim, "data_fim")
    if inicio is not None and fim is not None and inicio > fim:
        raise domain.ValidationError("periodo: inicio posterior ao fim")


def _validar_uuid_opcional(valor: str | None, nome: str) -> str | None:
    if valor is None:
        return None
    try:
        domain.validate_id(valor)
    except domain.ValidationError as exc:
        raise domain.ValidationError(f"{nome}: UUID canonico obrigatorio") from exc
    return valor


class ServicoConsultasFinanceiras:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self.repo = repo
        self._hoje = hoje

    def _referencia_ou_hoje(self, referencia: date | None) -> date:
        if referencia is not None:
            return _validar_data(referencia, "referencia")
        hoje = self._hoje()
        if type(hoje) is not date:
            raise domain.ValidationError("relogio: deve devolver date")
        return hoje

    def listar_cadastros(self, *, incluir_inativos: bool = True) -> CadastrosAuxiliares:
        """Lista os cadastros auxiliares do Ledger para uso nos filtros de consulta."""
        if type(incluir_inativos) is not bool:
            raise domain.ValidationError("incluir_inativos: booleano obrigatorio")
        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        return CadastrosAuxiliares(
            estado.revisao,
            estado.cabeca,
            tuple(ItemCadastroAuxiliar(f.id, f.nome, f.ativo)
                  for f in ledger.fornecedores if incluir_inativos or f.ativo),
            tuple(ItemCadastroAuxiliar(c.id, c.nome, c.ativo)
                  for c in ledger.categorias if incluir_inativos or c.ativo),
            tuple(ItemContaAuxiliar(c.id, c.nome, c.tipo, c.ativo)
                  for c in ledger.contas if incluir_inativos or c.ativo),
            tuple(ItemMeioAuxiliar(m.id, m.nome, m.natureza, m.ativo, domain.meio_e_cheque(m))
                  for m in ledger.meios if incluir_inativos or m.ativo),
            tuple(ItemCadastroAuxiliar(f.id, f.nome, f.ativo)
                  for f in ledger.funcionarios if incluir_inativos or f.ativo),
        )

    def posicao_financeira(self, *, referencia: date | None = None) -> PosicaoFinanceira:
        """Posição por conta e consolidada na data de referência, exclusivamente via ``calculations``."""
        ref = self._referencia_ou_hoje(referencia)
        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        ix = calc.construir_indice(ledger)
        kw = {"validar": False, "indice": ix}

        real_consolidado = calc.saldo_real_consolidado(ledger, ref, **kw)
        cheques_total = calc.cheques_a_compensar_total(ledger, ref, **kw)
        pendencias_total = calc.total_pendencias_fornecedores(ledger, ref, **kw)
        disponivel = calc.disponivel_operacional(ledger, ref, **kw)

        contas = []
        for c in ledger.contas:
            if c.data_abertura > ref:
                continue
            real_conta = calc.saldo_real(ledger, c.id, ref, **kw)
            cheques_conta = calc.cheques_a_compensar(ledger, c.id, ref, **kw)
            apos_cheques = real_conta - cheques_conta
            contas.append(PosicaoConta(
                c.id,
                c.nome,
                c.tipo,
                c.ativo,
                _centavos(real_conta),
                _centavos(cheques_conta),
                _centavos(apos_cheques),
            ))

        return PosicaoFinanceira(
            ref,
            estado.revisao,
            estado.cabeca,
            tuple(contas),
            _centavos(real_consolidado),
            _centavos(cheques_total),
            _centavos(pendencias_total),
            _centavos(disponivel),
        )

    def consultar_pendencias(
        self,
        *,
        referencia: date | None = None,
        fornecedor_id: str | None = None,
        vencimento_inicio: date | None = None,
        vencimento_fim: date | None = None,
        janela: str = JANELA_TODAS,
        situacao: str = SITUACAO_TODAS,
    ) -> ConsultaPendencias:
        """Consulta centralizada das obrigações de fornecedores, excluindo obrigações técnicas de funcionários."""
        ref = self._referencia_ou_hoje(referencia)
        forn_id = _validar_uuid_opcional(fornecedor_id, "fornecedor_id")
        _validar_periodo(vencimento_inicio, vencimento_fim)
        if not isinstance(janela, str) or janela not in JANELAS_VALIDAS:
            raise domain.ValidationError("pendencias: janela invalida")
        if not isinstance(situacao, str) or situacao not in SITUACOES_PENDENCIA:
            raise domain.ValidationError("pendencias: situacao invalida")

        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        fornecedores = {f.id: f.nome for f in ledger.fornecedores}
        if forn_id is not None and forn_id not in fornecedores:
            raise domain.ValidationError("pendencias: fornecedor inexistente")
        categorias = {c.id: c.nome for c in ledger.categorias}

        ix = calc.construir_indice(ledger)
        kw = {"validar": False, "indice": ix}
        pendentes_abertas = calc.obrigacoes_pendentes(ledger, ref, **kw)
        ids_em_aberto = {o.id for o in pendentes_abertas}
        total_pendencias_geral = calc.total_pendencias_fornecedores(ledger, ref, **kw)

        itens = []
        for o in ledger.obrigacoes:
            if not calc.obrigacao_de_fornecedor(o):
                continue
            if o.data_origem > ref:
                continue
            if forn_id is not None and o.fornecedor_id != forn_id:
                continue
            if vencimento_inicio is not None and o.vencimento < vencimento_inicio:
                continue
            if vencimento_fim is not None and o.vencimento > vencimento_fim:
                continue

            estado_atual = calc.estado_obrigacao(ledger, o.id, ref, **kw).value
            em_aberto = o.id in ids_em_aberto
            janelas = calc.janela_vencimento(o.vencimento, ref) if em_aberto else ()

            if situacao != SITUACAO_TODAS and estado_atual != situacao:
                continue
            if janela != JANELA_TODAS and janela not in janelas:
                continue

            pago_liquido = calc.total_pago_liquido(ledger, o.id, ref, **kw)
            cheques_vinculados = calc.cheques_pendentes_obrigacao(ledger, o.id, ref, **kw)
            aberto = calc.saldo_aberto(ledger, o.id, ref, **kw)

            itens.append(ItemPendencia(
                o.id,
                o.fornecedor_id,
                fornecedores[o.fornecedor_id],
                o.categoria_id,
                categorias.get(o.categoria_id),
                o.descricao,
                o.condicao,
                o.data_origem,
                o.vencimento,
                _centavos(o.valor_original),
                _centavos(pago_liquido),
                _centavos(cheques_vinculados),
                _centavos(aberto),
                estado_atual,
                em_aberto,
                janelas,
                o.data_cancelamento if calc.obrigacao_cancelada_em(o, ref) else None,
                o.motivo_cancelamento if calc.obrigacao_cancelada_em(o, ref) else None,
            ))

        itens.sort(key=lambda i: (i.vencimento, i.data_origem))
        aberto_filtrado = sum(i.saldo_aberto_centavos for i in itens)
        return ConsultaPendencias(
            ref,
            estado.revisao,
            estado.cabeca,
            tuple(itens),
            _centavos(total_pendencias_geral),
            aberto_filtrado,
        )

    def historico_pagamentos(
        self,
        *,
        data_inicio: date | None = None,
        data_fim: date | None = None,
        tipo_beneficiario: str = TIPO_BENEFICIARIO_TODOS,
        conta_id: str | None = None,
        beneficiario_id: str | None = None,
    ) -> HistoricoPagamentos:
        """Histórico unificado de pagamentos (fornecedores e avulsos de funcionários), somente leitura."""
        _validar_periodo(data_inicio, data_fim)
        if not isinstance(tipo_beneficiario, str) or tipo_beneficiario not in TIPOS_BENEFICIARIO:
            raise domain.ValidationError("historico: tipo_beneficiario invalido")
        cnt_id = _validar_uuid_opcional(conta_id, "conta_id")
        ben_id = _validar_uuid_opcional(beneficiario_id, "beneficiario_id")

        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)

        fornecedores = {f.id: f.nome for f in ledger.fornecedores}
        funcionarios = {f.id: f.nome for f in ledger.funcionarios}
        categorias = {c.id: c.nome for c in ledger.categorias}
        contas = {c.id: c.nome for c in ledger.contas}
        meios = {m.id: m for m in ledger.meios}
        obrigacoes = {o.id: o for o in ledger.obrigacoes}

        if cnt_id is not None and cnt_id not in contas:
            raise domain.ValidationError("historico: conta inexistente")
        if ben_id is not None:
            if tipo_beneficiario == TIPO_FORNECEDOR and ben_id not in fornecedores:
                raise domain.ValidationError("historico: beneficiario inexistente")
            if tipo_beneficiario == TIPO_FUNCIONARIO and ben_id not in funcionarios:
                raise domain.ValidationError("historico: beneficiario inexistente")
            if tipo_beneficiario == TIPO_BENEFICIARIO_TODOS and ben_id not in fornecedores and ben_id not in funcionarios:
                raise domain.ValidationError("historico: beneficiario inexistente")

        estornos = {e.pagamento_id: e for e in ledger.estornos}
        eventos_brutos: dict[str, list[domain.ChequeEvento]] = {}
        for ev in ledger.cheque_eventos:
            eventos_brutos.setdefault(ev.pagamento_id, []).append(ev)
        eventos_ordenados = {
            pid: tuple(sorted(evs, key=lambda e: (e.data, e.criado_em or "", e.id)))
            for pid, evs in eventos_brutos.items()
        }

        itens = []
        for p in ledger.pagamentos:
            ob = obrigacoes[p.obrigacao_id]
            if calc.obrigacao_de_fornecedor(ob):
                t_ben = TIPO_FORNECEDOR
                b_id = ob.fornecedor_id
                b_nome = fornecedores[b_id]
                ob_id, ob_desc, ob_venc = ob.id, ob.descricao, ob.vencimento
            else:
                t_ben = TIPO_FUNCIONARIO
                b_id = ob.funcionario_id
                b_nome = funcionarios[b_id]
                ob_id, ob_desc, ob_venc = None, None, None

            if data_inicio is not None and p.data < data_inicio:
                continue
            if data_fim is not None and p.data > data_fim:
                continue
            if tipo_beneficiario != TIPO_BENEFICIARIO_TODOS and t_ben != tipo_beneficiario:
                continue
            if cnt_id is not None and p.conta_id != cnt_id:
                continue
            if ben_id is not None and b_id != ben_id:
                continue

            meio = meios[p.meio_id]
            eh_cheque = domain.meio_e_cheque(meio)
            if eh_cheque:
                evs = eventos_ordenados.get(p.id, ())
                est_cheque = domain.estado_cheque_em_eventos(list(evs)).value
                situacao = f"CHEQUE_{est_cheque}"
                resumo_eventos = tuple(
                    EventoChequeHistorico(ev.id, str(ev.tipo), ev.data, ev.motivo)
                    for ev in evs
                )
                est_id = est_data = est_motivo = None
            else:
                est = estornos.get(p.id)
                situacao = SITUACAO_PAGAMENTO_ESTORNADO if est is not None else SITUACAO_PAGAMENTO_ATIVO
                est_id = est.id if est is not None else None
                est_data = est.data if est is not None else None
                est_motivo = est.motivo if est is not None else None
                est_cheque = None
                resumo_eventos = ()

            itens.append(ItemHistoricoPagamento(
                p.id,
                p.data,
                _centavos(p.valor),
                p.conta_id,
                contas[p.conta_id],
                p.meio_id,
                meio.nome,
                eh_cheque,
                t_ben,
                b_id,
                b_nome,
                ob.categoria_id,
                categorias.get(ob.categoria_id),
                ob_id,
                ob_desc,
                ob_venc,
                p.observacao,
                situacao,
                est_id,
                est_data,
                est_motivo,
                p.cheque_numero,
                p.cheque_bom_para,
                est_cheque,
                resumo_eventos,
            ))

        itens.sort(key=lambda i: i.data)
        return HistoricoPagamentos(estado.revisao, estado.cabeca, tuple(itens))

    def historico_entradas(
        self,
        *,
        data_inicio: date | None = None,
        data_fim: date | None = None,
        conta_id: str | None = None,
    ) -> HistoricoEntradas:
        """Entradas financeiras em ordem cronológica (M2), somente leitura. Não recalcula saldo: ele vem de ``calc``."""
        _validar_periodo(data_inicio, data_fim)
        cnt_id = _validar_uuid_opcional(conta_id, "conta_id")
        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        contas = {c.id: c.nome for c in ledger.contas}
        meios = {m.id: m.nome for m in ledger.meios}
        if cnt_id is not None and cnt_id not in contas:
            raise domain.ValidationError("historico: conta inexistente")
        itens = []
        for e in ledger.entradas:
            if data_inicio is not None and e.data < data_inicio:
                continue
            if data_fim is not None and e.data > data_fim:
                continue
            if cnt_id is not None and e.conta_id != cnt_id:
                continue
            itens.append(ItemHistoricoEntrada(
                e.id, e.data, _centavos(e.valor), e.conta_id, contas[e.conta_id], e.meio_id, meios[e.meio_id],
                e.descricao, e.observacao, "EFETIVA"))
        ordenados = tuple(sorted(itens, key=lambda i: i.data))                # estável: mesma data, ordem do Ledger
        return HistoricoEntradas(estado.revisao, estado.cabeca, ordenados, sum(i.valor_centavos for i in ordenados))
