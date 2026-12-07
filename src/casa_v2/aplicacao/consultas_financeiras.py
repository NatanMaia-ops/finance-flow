"""Consultas financeiras centralizadas (DEV-01C2): posição financeira, pendências, histórico unificado e cadastros.

Somente leitura: nenhuma função aqui escreve no banco, gera ``operation_id`` ou altera revisão, auditoria ou testemunha.
Todos os cálculos financeiros vêm exclusivamente de ``dominio.calculations`` e ``dominio.domain`` (``validate_ledger``,
``construir_indice``, ``saldo_real``, ``cheques_a_compensar``, ``saldo_real_consolidado``, ``cheques_a_compensar_total``,
``total_pendencias_fornecedores``, ``disponivel_operacional``, ``obrigacao_de_fornecedor``, ``obrigacoes_pendentes``,
``saldo_aberto``, ``total_pago_liquido``, ``cheques_pendentes_obrigacao``, ``estado_obrigacao``, ``janela_vencimento`` e
``estado_cheque_em_eventos``). O extrato individual da conta (``extrato_conta``) reúne os efeitos por data efetiva e confere
cada saldo acumulado contra ``calc.saldo_real``. Valores saem em centavos inteiros (``int``); nunca ``float``.

Regras críticas preservadas:
- Obrigações técnicas de pagamentos avulsos de funcionários nunca entram nas pendências de fornecedores nem aparecem como
  dívida vinculada no histórico unificado.
- O disponível operacional é exclusivamente consolidado e nunca é apresentado como saldo individual de conta.
- Consultas permanecem disponíveis durante pendência de história indeterminada (``HistoriaPendente``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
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
    situacao: str                            # "EFETIVA", "ESTORNADA" ou "ESTORNO"
    corrige_id: str | None = None            # FIN-06B.1: entrada anterior que esta sucede (correção/retificação)


@dataclass(frozen=True)
class HistoricoEntradas:
    revisao: int
    cabeca: str
    itens: tuple[ItemHistoricoEntrada, ...]
    total_centavos: int                      # soma dos itens listados (já filtrados)


# ------------------------------------------------------------------ extrato individual da conta (FIN-01B)
EXTRATO_ENTRADA = "ENTRADA"
EXTRATO_PAGAMENTO_FORNECEDOR = "PAGAMENTO_FORNECEDOR"
EXTRATO_PAGAMENTO_FUNCIONARIO = "PAGAMENTO_FUNCIONARIO"
EXTRATO_ESTORNO_PAGAMENTO = "ESTORNO_PAGAMENTO"
EXTRATO_ESTORNO_ENTRADA = "ESTORNO_ENTRADA"                                    # correção/retificação de entrada: sai da conta
EXTRATO_TRANSFERENCIA_RECEBIDA = "TRANSFERENCIA_RECEBIDA"
EXTRATO_TRANSFERENCIA_ENVIADA = "TRANSFERENCIA_ENVIADA"
EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA = "ESTORNO_TRANSFERENCIA_RECEBIDA"    # sai da conta de destino
EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA = "ESTORNO_TRANSFERENCIA_ENVIADA"      # volta para a conta de origem
EXTRATO_CHEQUE_EMITIDO = "CHEQUE_EMITIDO"                                    # informativo: não mexe no saldo
EXTRATO_CHEQUE_COMPENSADO = "CHEQUE_COMPENSADO"
EXTRATO_CHEQUE_DEVOLVIDO_APOS_COMPENSACAO = "CHEQUE_DEVOLVIDO_APOS_COMPENSACAO"
EXTRATO_CHEQUE_CANCELADO = "CHEQUE_CANCELADO"                                # informativo
EXTRATO_CHEQUE_DEVOLVIDO = "CHEQUE_DEVOLVIDO"                                # informativo (sem compensação anterior)


@dataclass(frozen=True)
class LinhaExtrato:
    data: date                                # data EFETIVA do efeito no saldo (a mesma que ``calc.saldo_real`` usa)
    tipo: str
    descricao: str
    entrada_centavos: int
    saida_centavos: int
    saldo_centavos: int                       # saldo acumulado depois desta linha
    informativa: bool                         # sem efeito no saldo (emissão, cancelamento ou devolução sem compensação)
    valor_informativo_centavos: int | None    # valor nominal do cheque nas linhas informativas
    origem_id: str
    corrigivel: bool = False                  # RC-05: lançamento vivo (entrada, pagamento comum ou transferência sem estorno)


@dataclass(frozen=True)
class ExtratoConta:
    conta_id: str
    nome: str
    tipo_conta: str
    ativo: bool
    data_abertura: date
    saldo_abertura_centavos: int
    referencia: date                          # "hoje" do relógio: eventos posteriores a ela ficam de fora
    periodo_inicio: date                      # efetivo: nunca anterior à abertura
    periodo_fim: date                         # efetivo: nunca posterior à referência
    saldo_anterior_centavos: int              # saldo no fim do dia anterior ao início (a abertura, se o período a inclui)
    linhas: tuple[LinhaExtrato, ...]
    total_entradas_centavos: int              # só do período, sem linhas informativas
    total_saidas_centavos: int
    saldo_final_centavos: int                 # no fim do período
    saldo_atual_centavos: int                 # na referência
    cheques_a_compensar_centavos: int         # emitidos e não compensados na referência; fora do saldo
    revisao: int
    cabeca: str


@dataclass(frozen=True)
class _Evento:
    data: date
    grupo: int            # 0 crédito, 1 débito, 2 informativo: dentro do dia, créditos antes de débitos
    ordem_tipo: int
    posicao: int          # posição do registro de origem no Ledger
    origem_id: str
    tipo: str
    descricao: str
    credito: int
    debito: int
    valor_informativo: int | None
    corrigivel: bool = False

    @property
    def chave(self):
        return (self.data, self.grupo, self.ordem_tipo, self.posicao, self.origem_id)


def _juntar(*partes: str) -> str:
    return " · ".join(p.strip() for p in partes if p and p.strip())


def _eventos_do_extrato(ledger: domain.Ledger, conta: domain.ContaFinanceira, ref: date) -> list[_Evento]:
    """Todos os efeitos da conta até ``ref``, com a MESMA semântica de datas de ``calc.saldo_real`` (conferida a cada consulta).

    Pagamento comum sai em ``p.data`` e o estorno devolve em ``e.data``. Transferência vale em ``t.data`` e, se estornada, o
    estorno desfaz em ``e.data``. Cheque só sai no evento que o leva a COMPENSADO (e volta no que o tira de COMPENSADO); a
    transição vem de ``domain.estado_cheque_em_eventos``, sem máquina de estados própria. Emissão, cancelamento e devolução
    sem compensação aparecem como linhas informativas, sem efeito no saldo."""
    contas = {c.id: c.nome for c in ledger.contas}
    meios = {m.id: m for m in ledger.meios}
    fornecedores = {f.id: f.nome for f in ledger.fornecedores}
    funcionarios = {f.id: f.nome for f in ledger.funcionarios}
    obrigacoes = {o.id: o for o in ledger.obrigacoes}
    eventos: list[_Evento] = []
    # RC-05: só o lançamento ainda vivo admite correção pelo extrato (o estornado já foi neutralizado; cheque e estornos não).
    entradas_estornadas = {x.entrada_id for x in ledger.estornos_entrada}
    pagamentos_estornados = {x.pagamento_id for x in ledger.estornos}

    def novo(data, ordem, pos, origem, tipo, desc, *, credito=0, debito=0, valor_inf=None, corrigivel=False):
        grupo = 2 if valor_inf is not None else (0 if credito else 1)
        eventos.append(_Evento(data, grupo, ordem, pos, origem, tipo, desc, credito, debito, valor_inf, corrigivel))

    def beneficiario(p):
        ob = obrigacoes[p.obrigacao_id]
        if calc.obrigacao_de_fornecedor(ob):
            return EXTRATO_PAGAMENTO_FORNECEDOR, fornecedores[ob.fornecedor_id], ob.descricao
        return EXTRATO_PAGAMENTO_FUNCIONARIO, funcionarios[ob.funcionario_id], ""

    for pos, e in enumerate(ledger.entradas):
        if e.conta_id == conta.id and e.data <= ref:
            novo(e.data, 0, pos, e.id, EXTRATO_ENTRADA, _juntar(e.descricao, meios[e.meio_id].nome),
                 credito=_centavos(e.valor), corrigivel=e.id not in entradas_estornadas)

    entradas_conta = {e.id: e for e in ledger.entradas if e.conta_id == conta.id}
    for pos, estorno in enumerate(ledger.estornos_entrada):
        original = entradas_conta.get(estorno.entrada_id)
        if original is not None and estorno.data <= ref:
            novo(estorno.data, 0, pos, estorno.id, EXTRATO_ESTORNO_ENTRADA,
                 _juntar(original.descricao, estorno.motivo), debito=_centavos(estorno.valor))

    pagamentos_comuns: dict[str, domain.Pagamento] = {}
    for pos, p in enumerate(ledger.pagamentos):
        if p.conta_id != conta.id or p.data > ref:
            continue
        tipo, quem, ob_desc = beneficiario(p)
        meio = meios[p.meio_id]
        if domain.meio_e_cheque(meio):
            numero = f"cheque nº {p.cheque_numero}" if p.cheque_numero else "cheque"
            novo(p.data, 1, pos, p.id, EXTRATO_CHEQUE_EMITIDO, _juntar(quem, ob_desc, numero),
                 valor_inf=_centavos(p.valor))
            evs = sorted((x for x in ledger.cheque_eventos if x.pagamento_id == p.id and x.data <= ref),
                         key=lambda x: (x.data, x.criado_em or "", x.id))
            for k, ev in enumerate(evs):
                antes = domain.estado_cheque_em_eventos(evs[:k])
                depois = domain.estado_cheque_em_eventos(evs[:k + 1])
                desc = _juntar(quem, ev.motivo)
                posev = ledger.cheque_eventos.index(ev)
                if antes != domain.EstadoCheque.COMPENSADO and depois == domain.EstadoCheque.COMPENSADO:
                    novo(ev.data, 2, posev, ev.id, EXTRATO_CHEQUE_COMPENSADO, desc, debito=_centavos(p.valor))
                elif antes == domain.EstadoCheque.COMPENSADO and depois != domain.EstadoCheque.COMPENSADO:
                    novo(ev.data, 2, posev, ev.id, EXTRATO_CHEQUE_DEVOLVIDO_APOS_COMPENSACAO, desc,
                         credito=_centavos(p.valor))
                elif depois != antes:
                    tipo_inf = (EXTRATO_CHEQUE_CANCELADO if depois == domain.EstadoCheque.CANCELADO
                                else EXTRATO_CHEQUE_DEVOLVIDO)
                    novo(ev.data, 2, posev, ev.id, tipo_inf, desc, valor_inf=_centavos(p.valor))
        else:
            pagamentos_comuns[p.id] = p
            novo(p.data, 3, pos, p.id, tipo, _juntar(quem, ob_desc, meio.nome), debito=_centavos(p.valor),
                 corrigivel=p.id not in pagamentos_estornados)

    for pos, es in enumerate(ledger.estornos):
        p = pagamentos_comuns.get(es.pagamento_id)
        if p is not None and es.data <= ref:
            _, quem, _ = beneficiario(p)
            novo(es.data, 4, pos, es.id, EXTRATO_ESTORNO_PAGAMENTO, _juntar(quem, es.motivo), credito=_centavos(p.valor))

    estornos_trf = {e.transferencia_id: (i, e) for i, e in enumerate(ledger.estornos_transferencia)}
    for pos, t in enumerate(ledger.transferencias):
        recebida = t.conta_destino_id == conta.id
        if not (recebida or t.conta_origem_id == conta.id) or t.data > ref:
            continue
        valor = _centavos(t.valor)
        if recebida:
            novo(t.data, 5, pos, t.id, EXTRATO_TRANSFERENCIA_RECEBIDA,
                 _juntar("De " + contas[t.conta_origem_id], t.observacao), credito=valor, corrigivel=t.id not in estornos_trf)
        else:
            novo(t.data, 6, pos, t.id, EXTRATO_TRANSFERENCIA_ENVIADA,
                 _juntar("Para " + contas[t.conta_destino_id], t.observacao), debito=valor, corrigivel=t.id not in estornos_trf)
        achado = estornos_trf.get(t.id)
        if achado is not None and achado[1].data <= ref:
            i, et = achado
            if recebida:
                novo(et.data, 7, i, et.id, EXTRATO_ESTORNO_TRANSFERENCIA_RECEBIDA,
                     _juntar("De " + contas[t.conta_origem_id], et.motivo), debito=valor)
            else:
                novo(et.data, 8, i, et.id, EXTRATO_ESTORNO_TRANSFERENCIA_ENVIADA,
                     _juntar("Para " + contas[t.conta_destino_id], et.motivo), credito=valor)
    eventos.sort(key=lambda x: x.chave)
    return eventos


def _conferir_saldo_do_extrato(calculado: int, esperado: Decimal, qual: str) -> None:
    if calculado != _centavos(esperado):
        raise domain.ValidationError(f"extrato: divergencia com o saldo da conta ({qual})")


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
        entradas_estornadas = {e.entrada_id for e in ledger.estornos_entrada}
        for e in ledger.entradas:
            if data_inicio is not None and e.data < data_inicio:
                continue
            if data_fim is not None and e.data > data_fim:
                continue
            if cnt_id is not None and e.conta_id != cnt_id:
                continue
            itens.append(ItemHistoricoEntrada(
                e.id, e.data, _centavos(e.valor), e.conta_id, contas[e.conta_id], e.meio_id, meios[e.meio_id],
                e.descricao, e.observacao, "ESTORNADA" if e.id in entradas_estornadas else "EFETIVA", e.corrige_id))
        entradas_por_id = {e.id: e for e in ledger.entradas}
        for estorno in ledger.estornos_entrada:
            e = entradas_por_id[estorno.entrada_id]
            if data_inicio is not None and estorno.data < data_inicio:
                continue
            if data_fim is not None and estorno.data > data_fim:
                continue
            if cnt_id is not None and e.conta_id != cnt_id:
                continue
            itens.append(ItemHistoricoEntrada(
                estorno.id, estorno.data, -_centavos(estorno.valor), e.conta_id, contas[e.conta_id],
                e.meio_id, meios[e.meio_id], "Estorno: " + e.descricao, estorno.motivo, "ESTORNO"))
        ordenados = tuple(sorted(itens, key=lambda i: i.data))                # estável: mesma data, ordem do Ledger
        return HistoricoEntradas(estado.revisao, estado.cabeca, ordenados, sum(i.valor_centavos for i in ordenados))

    def extrato_conta(
        self,
        conta_id: str,
        *,
        data_inicio: date | None = None,
        data_fim: date | None = None,
        referencia: date | None = None,
    ) -> ExtratoConta:
        """Extrato individual da conta (FIN-01B), somente leitura, sobre UM snapshot do Ledger.

        Quatro saldos distintos: ``saldo_abertura`` (fixo), ``saldo_anterior`` (fim do dia anterior ao início do período; é a
        abertura quando o período a inclui), ``saldo_final`` (fim do período) e ``saldo_atual`` (na referência, que é "hoje").
        Eventos posteriores à referência ficam de fora; um período que passa dela é cortado nela. Cada saldo acumulado é
        conferido contra ``calc.saldo_real`` na MESMA data e no MESMO snapshot; qualquer diferença levanta ``ValidationError``
        sem devolver valores."""
        if _validar_uuid_opcional(conta_id, "conta_id") is None:
            raise domain.ValidationError("conta_id: UUID canonico obrigatorio")
        _validar_periodo(data_inicio, data_fim)
        ref = self._referencia_ou_hoje(referencia)
        estado = self.repo.carregar()
        ledger = estado.ledger
        domain.validate_ledger(ledger)
        conta = next((c for c in ledger.contas if c.id == conta_id), None)
        if conta is None:
            raise domain.ValidationError("extrato: conta inexistente")
        if conta.data_abertura > ref:
            raise domain.ValidationError("extrato: conta aberta depois da referencia")
        if data_inicio is not None and data_inicio > ref:
            raise domain.ValidationError("extrato: inicio posterior a referencia")
        if data_fim is not None and data_fim < conta.data_abertura:
            raise domain.ValidationError("extrato: periodo anterior a abertura da conta")
        inicio = max(data_inicio, conta.data_abertura) if data_inicio is not None else conta.data_abertura
        fim = min(data_fim, ref) if data_fim is not None else ref

        ix = calc.construir_indice(ledger)
        kw = {"validar": False, "indice": ix}
        eventos = _eventos_do_extrato(ledger, conta, ref)
        abertura = _centavos(conta.saldo_abertura)

        def saldo_ate(dia: date) -> int:
            return abertura + sum(e.credito - e.debito for e in eventos if e.data <= dia)

        saldo_atual = saldo_ate(ref)
        _conferir_saldo_do_extrato(saldo_atual, calc.saldo_real(ledger, conta.id, ref, **kw), "atual")
        if inicio > conta.data_abertura:
            anterior = saldo_ate(inicio - timedelta(days=1))
            _conferir_saldo_do_extrato(
                anterior, calc.saldo_real(ledger, conta.id, inicio - timedelta(days=1), **kw), "anterior")
        else:
            anterior = abertura

        linhas, saldo, entradas, saidas = [], anterior, 0, 0
        for e in eventos:
            if not inicio <= e.data <= fim:
                continue
            saldo += e.credito - e.debito
            entradas += e.credito
            saidas += e.debito
            linhas.append(LinhaExtrato(e.data, e.tipo, e.descricao, e.credito, e.debito, saldo, e.valor_informativo is not None,
                                       e.valor_informativo, e.origem_id, e.corrigivel))
        _conferir_saldo_do_extrato(saldo, calc.saldo_real(ledger, conta.id, fim, **kw), "final")
        return ExtratoConta(
            conta.id, conta.nome, conta.tipo, conta.ativo, conta.data_abertura, abertura, ref, inicio, fim, anterior,
            tuple(linhas), entradas, saidas, saldo, saldo_atual,
            _centavos(calc.cheques_a_compensar(ledger, conta.id, ref, **kw)), estado.revisao, estado.cabeca)
