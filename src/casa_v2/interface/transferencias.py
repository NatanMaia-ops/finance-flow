"""Adaptador da interface para transferências entre contas (FIN-04). Sem Flet.

Mesmo padrão dos fluxos anteriores: a prévia é a do serviço (não escreve), vale só para o pedido exato que a gerou e é
descartada quando o serviço a considera obsoleta; a confirmação de saldo negativo é um argumento de CADA chamada, nunca
guardado; toda escrita passa por ``Intencao`` (um ``operation_id`` por intenção). Quem decide e grava é o serviço: nada aqui
calcula dinheiro.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao import vinculos_financeiros as vf
from ..aplicacao.transferencias import PreviaTransferencia, ServicoTransferencias
from ..aplicacao.vinculos_financeiros import ServicoVinculosFinanceiros
from ..persistencia.repositorio import RepositorioSqlite
from .fluxos import _preparar_intencao
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar

REGISTRAR = "registrar"
ESTORNAR = "estornar"
CORRIGIR = "corrigir"
ANULAR = "anular"                        # FIN-05C: anulação retroativa (FIN-05B)
RETIFICAR = "retificar"                  # FIN-05C: retificação retroativa (FIN-05B)
MODOS = (REGISTRAR, ESTORNAR, CORRIGIR, ANULAR, RETIFICAR)

EXPLICACAO_ESTORNO = ("Estornar desfaz o registro no sistema: o valor volta ao saldo das contas na data informada. Não executa "
                      "nenhuma transferência bancária real. O registro original e o histórico permanecem.")
EXPLICACAO_CORRECAO = ("Corrigir é estornar a transferência e registrar outra, as duas na data informada. Não executa "
                       "transferência bancária real. Para mudar a data de uma transferência, use Retificar.")
EXPLICACAO_ANULACAO = ("Anular é para uma transferência lançada por engano: ela deixa de valer desde a data original, nas "
                       "duas contas. A data da anulação é sempre a da transferência e é definida pelo sistema. O registro "
                       "original continua no histórico; nada é apagado. Não executa nenhuma operação bancária real. Saldos "
                       "de datas passadas mudam.")
EXPLICACAO_RETIFICACAO = ("Retificar é para uma transferência lançada com dado errado (data, contas ou valor): a original "
                          "deixa de valer desde a data dela e uma substituta entra na data corrigida, que pode ser anterior, "
                          "igual ou posterior. As duas ficam no histórico, ligadas. Não executa operação bancária real. "
                          "Saldos de datas passadas mudam.")
EXPLICACAO_REGISTRO = ("Registra, no sistema, que o dinheiro passou de uma conta para outra. Não executa transferência "
                       "bancária real. Não é receita nem despesa: o saldo consolidado não muda.")


@dataclass(frozen=True)
class ResumoTransferencia:
    frase: str
    linhas: tuple[tuple[str, str], ...]          # (rótulo, texto): tudo vem do serviço
    aviso: str | None
    exige_confirmacao: bool
    rotulo_confirmacao: str | None


@dataclass(frozen=True)
class LinhaTransferenciaVisao:
    transferencia_id: str
    data: str
    origem: str
    destino: str
    valor: str
    observacao: str
    situacao: str                      # "Efetiva", "Estornada em ...", "Anulada ...", "Retificada ...", "Corrigida ..."
    estornada: bool
    detalhe_vinculo: str               # "Corrige a transferência de ..." / "Corrigida por ..." ou ""
    natureza: str | None = None        # FIN-05C: natureza da neutralização (ServicoVinculosFinanceiros); None se efetiva
    motivo: str = ""


@dataclass(frozen=True)
class ContextoTransferencia:
    transferencia_id: str
    data: date
    origem_id: str
    destino_id: str
    valor_centavos: int
    observacao: str
    estornada: bool


def _seta(antes: str, depois: str) -> str:
    return f"de {antes} para {depois}"      # sem seta: a fonte do navegador pode não ter o glifo


def _linhas_contas(previa: PreviaTransferencia, hoje: date) -> list[tuple[str, str]]:
    saida = []
    for c in previa.contas:
        saida.append((f"Saldo hoje, {c.nome}", _seta(formatar_reais(c.hoje_antes), formatar_reais(c.hoje_depois))))
        if previa.data_efetiva != hoje:
            saida.append((f"Saldo em {formatar_data(previa.data_efetiva)}, {c.nome}",
                          _seta(formatar_reais(c.data_antes), formatar_reais(c.data_depois))))
        if c.pior_data is not None:                  # saldo negativo criado ou agravado em qualquer data até hoje
            mais = f" ({c.ocorrencias} datas com saldo negativo)" if c.ocorrencias > 1 else ""
            saida.append((f"Pior saldo negativo, {c.nome}",
                          _seta(formatar_reais(c.pior_antes), formatar_reais(c.pior_depois)) + f" em {formatar_data(c.pior_data)}" + mais))
    return saida


def _contas_negativas(previa: PreviaTransferencia) -> list:
    """Contas com saldo negativo criado ou agravado pela operação (a pior ocorrência vem do serviço)."""
    return [c for c in previa.contas if c.pior_data is not None]


class FluxoTransferencia:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today, intencao: Intencao | None = None):
        self._hoje = hoje
        self._svc = ServicoTransferencias(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._modo: str | None = None
        self._previa: PreviaTransferencia | None = None
        self.resumo: ResumoTransferencia | None = None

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
        svc = self._svc
        if modo == ANULAR:                       # sem data: a anulação é na data da própria transferência (serviço)
            p = svc.previa_anulacao(transferencia_id=c["transferencia_id"], motivo=c.get("motivo", ""))
            d = p.datas
            frase = (f"Anular a transferência de {formatar_reais(p.valores['valor'])} de {formatar_data(d['original'])}. "
                     + EXPLICACAO_ANULACAO)
            linhas = [("Data da transferência original", formatar_data(d["original"])),
                      ("Data da anulação (definida pelo sistema)", formatar_data(d["anulacao"])),
                      ("Valor anulado", formatar_reais(p.valores["valor"]))]
            # rótulo curto (a homologação viu o longo cortado a 1280 px); a consequência completa está no aviso e na prévia
            rotulo = f"Confirmo anular esta transferência desde {formatar_data(d['original'])} (muda saldos passados)"
            return p, self._resumo_retroativo(p, frase, linhas, rotulo)
        dia = converter_data(c["data"])
        if modo == RETIFICAR:
            p = svc.previa_retificacao(transferencia_id=c["transferencia_id"], data=dia, motivo=c.get("motivo", ""),
                                       conta_origem_id=c["conta_origem_id"], conta_destino_id=c["conta_destino_id"],
                                       valor_centavos=converter_reais(c["valor"]), observacao=c.get("observacao", ""))
            v, d = p.valores, p.datas
            frase = (f"Retificar a transferência de {formatar_data(d['original'])}: a original deixa de valer desde essa "
                     f"data e uma substituta de {formatar_reais(v['valor_novo'])} entra em {formatar_data(d['substituto'])}. "
                     + EXPLICACAO_RETIFICACAO)
            linhas = [("Data original", formatar_data(d["original"])), ("Data corrigida", formatar_data(d["substituto"])),
                      ("Valor original", formatar_reais(v["valor_antigo"])), ("Valor corrigido", formatar_reais(v["valor_novo"]))]
            rotulo = f"Confirmo retificar esta transferência desde {formatar_data(d['original'])} (muda saldos passados)"
            return p, self._resumo_retroativo(p, frase, linhas, rotulo)
        if modo == REGISTRAR:
            p = svc.previa_registro(conta_origem_id=c["conta_origem_id"], conta_destino_id=c["conta_destino_id"], data=dia,
                                    valor_centavos=converter_reais(c["valor"]), observacao=c.get("observacao", ""))
            frase = (f"Transferir {formatar_reais(p.valores['valor'])} em {formatar_data(dia)}. " + EXPLICACAO_REGISTRO)
            linhas = [("Valor", formatar_reais(p.valores["valor"]))]
        elif modo == ESTORNAR:
            p = svc.previa_estorno(transferencia_id=c["transferencia_id"], data=dia, motivo=c.get("motivo", ""))
            frase = (f"Estornar {formatar_reais(p.valores['valor'])} em {formatar_data(dia)}. " + EXPLICACAO_ESTORNO)
            linhas = [("Valor estornado", formatar_reais(p.valores["valor"]))]
        else:
            p = svc.previa_correcao(transferencia_id=c["transferencia_id"], data=dia, motivo=c.get("motivo", ""),
                                    conta_origem_id=c["conta_origem_id"], conta_destino_id=c["conta_destino_id"],
                                    valor_centavos=converter_reais(c["valor"]), observacao=c.get("observacao", ""))
            v = p.valores
            frase = (f"Corrigir a transferência em {formatar_data(dia)}: estorna {formatar_reais(v['valor_antigo'])} e "
                     f"registra {formatar_reais(v['valor_novo'])}. " + EXPLICACAO_CORRECAO)
            linhas = [("Transferência original", formatar_reais(v["valor_antigo"])),
                      ("Transferência corrigida", formatar_reais(v["valor_novo"]))]
        linhas += _linhas_contas(p, self._hoje())
        aviso = rotulo = None
        if p.exige_confirmacao:
            nomes = "; ".join(f"{c.nome} ({formatar_reais(c.pior_depois)} em {formatar_data(c.pior_data)})"
                              for c in _contas_negativas(p))
            aviso = f"Atenção: ficará com saldo negativo: {nomes}. Para registrar, confirme o saldo negativo."
            rotulo = "Confirmo o saldo negativo"
        return p, ResumoTransferencia(frase, tuple(linhas), aviso, p.exige_confirmacao, rotulo)

    def _resumo_retroativo(self, p: PreviaTransferencia, frase: str, linhas: list, rotulo: str) -> ResumoTransferencia:
        """Anulação e retificação: contas, datas e negativos (inclusive intermediários) vêm da prévia; o aceite explícito é
        sempre exigido aqui (muda o passado), e o token só vai ao serviço quando ele o exige."""
        linhas = [*linhas, *_linhas_contas(p, self._hoje())]
        aviso = "Atenção: esta operação altera saldos de datas passadas. O registro original continua no histórico."
        if p.exige_confirmacao:
            nomes = "; ".join(f"{c.nome} ({formatar_reais(c.pior_depois)} em {formatar_data(c.pior_data)})"
                              for c in _contas_negativas(p))
            aviso = f"Atenção: ficará com saldo negativo: {nomes}. " + aviso
            rotulo += " e o saldo negativo"
        return ResumoTransferencia(frase, tuple(linhas), aviso, True, rotulo)

    # ------------------------------------------------------------------ confirmação
    def confirmar(self, *, confirmou: bool = False) -> Desfecho:
        previa, resumo, modo = self._previa, self.resumo, self._modo
        if previa is None or resumo is None or modo is None:
            return Desfecho(False, "aviso", "Gere a prévia antes de confirmar.")
        if resumo.exige_confirmacao and confirmou is not True:
            return Desfecho(False, "aviso", "Marque a confirmação para registrar.")
        token = previa.token_confirmacao if resumo.exige_confirmacao else None
        d, _ = rodar(self.intencao, lambda op: self._svc.confirmar(operation_id=op, previa=previa, confirmacao=token),
                     lambda r: _texto_sucesso(modo, r))
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d


def _texto_sucesso(modo: str, resultado=None) -> str:
    # FIN-05C: anulação e retificação descrevem o que o SERVIÇO devolveu (``Resultado.dados``), nunca a prévia; no replay são os
    # dados da operação já concluída, e ``rodar`` antepõe que nada foi duplicado.
    if modo in (ANULAR, RETIFICAR):
        dados = dict(getattr(resultado, "dados", {}) or {})
        try:
            valor = formatar_reais(int(dados["valor_centavos"]))
            if modo == ANULAR:
                feito = (f"Transferência de {valor} de {formatar_data(date.fromisoformat(dados['data']))} anulada desde a "
                         "data original. O registro original foi mantido.")
            else:
                feito = (f"Transferência de {formatar_data(date.fromisoformat(dados['data_original']))} retificada: a "
                         f"substituta de {valor} está em {formatar_data(date.fromisoformat(dados['data']))}. O registro "
                         "original foi mantido.")
        except (KeyError, TypeError, ValueError):
            feito = "Operação concluída. Confira a lista de transferências."
        return ("Situação registrada anteriormente: " + feito) if getattr(resultado, "replay", False) is True else feito
    if modo == REGISTRAR:
        return "Transferência registrada."
    if modo == ESTORNAR:
        return "Transferência estornada. O registro original foi mantido."
    return "Transferência corrigida: a anterior foi estornada e a nova registrada, na mesma operação."


# ------------------------------------------------------------------ consultas de leitura para a tela (sem escrita)
def linhas_de_transferencias(repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today) -> tuple[LinhaTransferenciaVisao, ...]:
    """Lista formatada, da mais recente para a mais antiga. Nenhum cálculo financeiro: só apresentação do que o serviço leu."""
    # FIN-05C: a natureza vem de UMA leitura dos vínculos (cadeia de auditoria conferida uma vez por carregamento), nunca das
    # datas. As duas leituras não são do mesmo instantâneo: discordância sobre o que está neutralizado = gravação no meio; lê de
    # novo uma vez e, persistindo, recusa.
    for _tentativa in range(2):
        vinculos = ServicoVinculosFinanceiros(repo).por_registro()
        linhas = ServicoTransferencias(repo, hoje=hoje).consultar_transferencias()
        if all(l.estornada == (l.transferencia_id in vinculos)
               and (not l.estornada or vinculos[l.transferencia_id].data_neutralizacao == l.data_estorno) for l in linhas):
            break
    else:
        from ..dominio import domain
        raise domain.ValidationError("historico: leitura concorrente")
    por_id = {l.transferencia_id: l for l in linhas}
    saida = []
    for l in linhas:
        neut = vinculos.get(l.transferencia_id)
        situacao = _situacao_transferencia(l, neut) if l.estornada else "Efetiva"
        vinculo = ""
        if l.corrige_id and l.corrige_id in por_id:
            orig = vinculos.get(l.corrige_id)
            verbo = "Retifica" if orig is not None and orig.natureza == vf.RETIFICACAO else "Corrige"
            vinculo = f"{verbo} a transferência de {formatar_data(por_id[l.corrige_id].data)}"
        elif l.corrigida_por_id and l.corrigida_por_id in por_id:
            verbo = "Retificada" if neut is not None and neut.natureza == vf.RETIFICACAO else "Corrigida"
            vinculo = f"{verbo} pela transferência de {formatar_data(por_id[l.corrigida_por_id].data)}"
        saida.append(LinhaTransferenciaVisao(l.transferencia_id, formatar_data(l.data), l.origem, l.destino,
                                             formatar_reais(l.valor_centavos), l.observacao, situacao, l.estornada, vinculo,
                                             neut.natureza if neut is not None else None, l.motivo_estorno or ""))
    return tuple(saida)


def _situacao_transferencia(l, neut) -> str:
    data = formatar_data(l.data_estorno)
    natureza = neut.natureza if neut is not None else vf.INDETERMINADA
    if natureza == vf.ANULACAO:
        return f"Anulada desde a data original ({data})"
    if natureza == vf.RETIFICACAO:
        return f"Retificada (deixou de valer desde {data})"
    if natureza == vf.CORRECAO:
        return f"Estornada por correção em {data}"
    return f"Estornada em {data}"                     # estorno convencional ou indeterminada: o texto de sempre


def contexto_de_transferencia(repo: RepositorioSqlite, transferencia_id: str) -> ContextoTransferencia:
    from ..dominio import domain
    ledger = repo.carregar().ledger
    t = next((x for x in ledger.transferencias if x.id == transferencia_id), None)
    if t is None:
        raise domain.ValidationError("transferencia: inexistente")
    return ContextoTransferencia(t.id, t.data, t.conta_origem_id, t.conta_destino_id, int(t.valor * 100), t.observacao,
                                 any(e.transferencia_id == t.id for e in ledger.estornos_transferencia))
