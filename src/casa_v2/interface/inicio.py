"""Adaptador da tela Início (M3.4): estado de preparo da operação e configuração do início da operação. Sem Flet.

O início da operação é configurado uma única vez, por ``ServicoConfiguracaoOperacao`` (imutável, não pode ser futuro). Ele é
um conceito distinto da data de corte do banco (``meta.data_corte``, definida na criação do banco e fora da interface): a
abertura de conta exige ``início <= data de abertura`` e, havendo corte, ``data de abertura == corte``. Logo, com corte, um
início posterior a ele impediria para sempre a abertura de qualquer conta; este adaptador recusa essa data antes de gravar
(proteção de interface; o serviço continua sendo quem grava e recusa o resto). Nenhuma data é presumida: o operador informa.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao.configuracao import ServicoConfiguracaoOperacao
from ..aplicacao.contas_financeiras import ServicoContasFinanceiras
from ..persistencia.repositorio import RepositorioSqlite
from .cadastros import AdaptadorMeios
from .fluxos import _preparar_intencao
from .formatacao import converter_data, formatar_data
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar

DESTINO_INICIO = "inicio"
DESTINO_MEIOS = "meios"
DESTINO_CONTAS = "contas"


@dataclass(frozen=True)
class PassoPreparo:
    chave: str          # DESTINO_*
    texto: str


@dataclass(frozen=True)
class EstadoOperacao:
    inicio: str | None                 # dd/mm/aaaa; None = ainda não definido
    corte: str | None                  # dd/mm/aaaa; None = banco sem data de corte
    contas_ativas: int
    contas_total: int
    meios_faltantes: tuple[str, ...]
    passos: tuple[PassoPreparo, ...]

    @property
    def preparada(self) -> bool:
        return not self.passos

    @property
    def inicio_definido(self) -> bool:
        return self.inicio is not None


def consultar_estado_operacao(repo: RepositorioSqlite, hoje: Callable[[], date] = date.today) -> EstadoOperacao:
    """Só leitura, pelos serviços: o que falta para a operação poder registrar movimentações."""
    inicio = ServicoConfiguracaoOperacao(repo, hoje=hoje).obter_inicio_operacao()
    corte = repo.carregar().ledger.data_corte
    contas = ServicoContasFinanceiras(repo, hoje=hoje).listar_contas(incluir_inativos=True).itens
    ativas = sum(1 for c in contas if c.ativo)
    faltantes = AdaptadorMeios(repo).listar().faltantes
    passos: list[PassoPreparo] = []
    if inicio is None:
        passos.append(PassoPreparo(DESTINO_INICIO, "Defina a data de início da operação."))
    if faltantes:
        passos.append(PassoPreparo(DESTINO_MEIOS, f"Inclua os meios de pagamento padrão ({len(faltantes)} faltam)."))
    if ativas == 0:
        depois = " Isso só é possível depois de definir o início da operação." if inicio is None else ""
        passos.append(PassoPreparo(DESTINO_CONTAS, ("Abra a primeira conta financeira." if not contas
                                                    else "Não há conta ativa: abra ou ative uma conta.") + depois))
    return EstadoOperacao(formatar_data(inicio.data) if inicio else None,
                          formatar_data(corte) if corte is not None else None,
                          ativas, len(contas), faltantes, tuple(passos))


@dataclass(frozen=True)
class ResumoInicio:
    data: str
    aviso: str


class FluxoInicioOperacao:
    """Definir o início: prévia com a consequência da data e confirmação explícita. Cancelar não grava nada."""

    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today, intencao: Intencao | None = None):
        self._repo, self._hoje = repo, hoje
        self._svc = ServicoConfiguracaoOperacao(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._data: date | None = None
        self.resumo: ResumoInicio | None = None

    @property
    def tem_previa(self) -> bool:
        return self._data is not None

    def cancelar(self) -> None:
        self._data, self.resumo = None, None

    def solicitar_previa(self, texto: str) -> Desfecho:
        self.cancelar()
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            if self._svc.obter_inicio_operacao() is not None:
                return Desfecho(False, "aviso", "O início da operação já foi definido e não pode ser alterado.", recarregar=True)
            dia = converter_data(texto)
            if dia > self._hoje():
                return Desfecho(False, "erro", "A data de início não pode ser futura.")
            corte = self._repo.carregar().ledger.data_corte
        except Exception as exc:
            return desfecho_de_erro(exc)
        if corte is not None and dia > corte:
            return Desfecho(False, "erro", f"Este banco tem data de corte em {formatar_data(corte)}. O início da operação "
                            "não pode ser depois dela: nenhuma conta poderia ser aberta.")
        abertura = (f"A primeira conta só poderá abrir em {formatar_data(corte)}, a data de corte do banco."
                    if corte is not None else f"Contas só poderão ser abertas a partir de {formatar_data(dia)}.")
        self._data = dia
        self.resumo = ResumoInicio(formatar_data(dia), f"O início da operação será {formatar_data(dia)}. {abertura} "
                                   "Depois de confirmada, essa data não pode ser alterada.")
        return Desfecho(True, "aviso", "Confira a data e confirme.")

    def confirmar(self) -> Desfecho:
        dia, resumo = self._data, self.resumo
        if dia is None or resumo is None:
            return Desfecho(False, "aviso", "Veja as consequências da data antes de confirmar.")
        d, _ = rodar(self.intencao, lambda op: self._svc.configurar_inicio_operacao(operation_id=op, data_inicio=dia),
                     lambda r: f"Início da operação definido em {resumo.data}.")
        if d.ok or d.recarregar:
            self.cancelar()
        return d

    def reiniciar(self) -> Desfecho | None:
        self.cancelar()
        try:
            self.intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
        return None
