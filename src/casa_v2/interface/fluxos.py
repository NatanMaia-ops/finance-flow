"""Fluxos de duas etapas da interface (DEV-01C1): pagamento (B2) e estorno (B3). Sem Flet.

Cada fluxo guarda a ÚLTIMA prévia pedida e a intenção (``operation_id``) da tela. Regras:

- A prévia é a do serviço e não escreve. Ela só vale para o pedido exato que a gerou: se a tela alterar um campo,
  chama ``invalidar()`` e a confirmação passa a exigir outra prévia.
- A confirmação de saldo negativo é um argumento de CADA chamada (``confirmou_saldo_negativo``), nunca guardado: a tela
  tem de pedir de novo a cada confirmação. O token repassado ao serviço é o da prévia atual; o serviço o recomputa e
  recusa o que estiver obsoleto, e então a prévia é descartada.
- Prévia obsoleta, conflito, id descartado ou confirmação inválida descartam a prévia e pedem outra.
- Toda escrita passa por ``Intencao`` (um clique por vez, um ``operation_id`` por intenção) e pelos serviços aprovados.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao.estornos_funcionarios import PreviaEstorno, ServicoEstornosFuncionarios
from ..aplicacao.pagamentos_funcionarios import PreviaPagamento, ServicoPagamentosFuncionarios
from ..persistencia.repositorio import RepositorioSqlite, agora_utc
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais, texto_pior_saldo
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar


def _preparar_intencao(intencao: Intencao) -> Desfecho | None:
    """Depois de um sucesso, um novo pedido é outra intenção (outro ``operation_id``)."""
    if intencao.concluida:
        try:
            intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
    return None


# ------------------------------------------------------------------ pagamento
@dataclass(frozen=True)
class ResumoPrevia:
    valor: str
    data: str
    saldo_real_hoje: str                  # antes do pagamento
    saldo_projetado_hoje: str             # referência principal (P2)
    saldo_projetado_na_data: str          # informação adicional (P3)
    cheques_a_compensar: str              # separado: não entra no saldo real (P6)
    exige_confirmacao: bool
    aviso: str | None                     # texto do aviso de saldo negativo, se houver


class FluxoPagamento:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 agora: Callable[[], str] = agora_utc, intencao: Intencao | None = None):
        self._svc = ServicoPagamentosFuncionarios(repo, hoje=hoje, agora=agora)
        self.intencao = intencao or Intencao()
        self._previa: PreviaPagamento | None = None
        self.resumo: ResumoPrevia | None = None

    @property
    def tem_previa(self) -> bool:
        return self._previa is not None

    def invalidar(self) -> None:
        """A tela mudou um campo: a prévia (e qualquer confirmação) deixa de valer."""
        self._previa, self.resumo = None, None

    def reiniciar(self) -> Desfecho | None:
        self.invalidar()
        try:
            self.intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
        return None

    def solicitar_previa(self, *, funcionario_id: str, conta_id: str, meio_id: str, categoria_id: str, data: str,
                         valor: str, observacao: str = "") -> Desfecho:
        self.invalidar()
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa = self._svc.previa_pagamento(
                funcionario_id=funcionario_id, conta_id=conta_id, meio_id=meio_id, categoria_id=categoria_id,
                data=converter_data(data), valor_centavos=converter_reais(valor), observacao=observacao)
        except Exception as exc:
            return desfecho_de_erro(exc)
        aviso_texto = None
        if previa.exige_confirmacao:
            aviso_texto = (f"Atenção: o saldo da conta ficará negativo hoje ({formatar_reais(previa.saldo_projetado_hoje_centavos)}). "
                           "Para registrar, confirme o saldo negativo.")
            if (ocorrencias := texto_pior_saldo(previa.contas)):          # FIN-04B: negativo em data relevante, ainda que recomposto
                aviso_texto = (f"Atenção: o saldo da conta ficará negativo: {ocorrencias}. "
                               "Para registrar, confirme o saldo negativo.")
        self._previa = previa
        self.resumo = ResumoPrevia(
            formatar_reais(previa.valor_centavos), formatar_data(previa.data),
            formatar_reais(previa.saldo_real_hoje_centavos), formatar_reais(previa.saldo_projetado_hoje_centavos),
            formatar_reais(previa.saldo_projetado_na_data_centavos),
            formatar_reais(previa.cheques_a_compensar_hoje_centavos), previa.exige_confirmacao, aviso_texto)
        return Desfecho(True, "aviso" if previa.exige_confirmacao else "sucesso",
                        aviso_texto or "Prévia pronta. Confira e confirme.")

    def confirmar(self, *, confirmou_saldo_negativo: bool = False) -> Desfecho:
        previa = self._previa
        if previa is None:
            return Desfecho(False, "aviso", "Gere a prévia antes de confirmar.")
        if previa.exige_confirmacao and confirmou_saldo_negativo is not True:
            return Desfecho(False, "aviso", "Confirme o saldo negativo para registrar este pagamento.")
        token = previa.token_confirmacao if previa.exige_confirmacao else None
        d, _ = rodar(self.intencao,
                     lambda op: self._svc.registrar_pagamento(operation_id=op, previa=previa, confirmacao=token),
                     lambda r: f"Pagamento de {formatar_reais(previa.valor_centavos)} registrado em "
                               f"{formatar_data(previa.data)}.")
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d


# ------------------------------------------------------------------ estorno
@dataclass(frozen=True)
class ResumoEstorno:
    valor: str
    data_pagamento: str
    data_estorno: str
    motivo: str
    saldo_real_hoje: str                  # da conta do pagamento, antes do estorno
    saldo_apos_estorno: str
    aviso: str


class FluxoEstorno:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 intencao: Intencao | None = None):
        self._svc = ServicoEstornosFuncionarios(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._previa: PreviaEstorno | None = None
        self.resumo: ResumoEstorno | None = None

    @property
    def tem_previa(self) -> bool:
        return self._previa is not None

    def invalidar(self) -> None:
        self._previa, self.resumo = None, None

    def reiniciar(self) -> Desfecho | None:
        self.invalidar()
        try:
            self.intencao.nova()
        except SubmissaoEmAndamento:
            return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde.")
        return None

    def solicitar_previa(self, *, funcionario_id: str, pagamento_id: str, data: str, motivo: str) -> Desfecho:
        self.invalidar()
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa = self._svc.previa_estorno(funcionario_id=funcionario_id, pagamento_id=pagamento_id,
                                              data=converter_data(data), motivo=motivo)
        except Exception as exc:
            return desfecho_de_erro(exc)
        self._previa = previa
        aviso = "O estorno é integral e único: o valor volta ao saldo e o pagamento não pode ser estornado de novo."
        self.resumo = ResumoEstorno(
            formatar_reais(previa.valor_centavos), formatar_data(previa.data_pagamento), formatar_data(previa.data),
            previa.motivo, formatar_reais(previa.saldo_real_hoje_centavos),
            formatar_reais(previa.saldo_real_hoje_apos_centavos), aviso)
        return Desfecho(True, "aviso", aviso)

    def confirmar(self, *, confirmou: bool = False) -> Desfecho:
        previa = self._previa
        if previa is None:
            return Desfecho(False, "aviso", "Gere a prévia do estorno antes de confirmar.")
        if confirmou is not True:
            return Desfecho(False, "aviso", "Confirme explicitamente a reversão para registrar o estorno.")
        d, _ = rodar(self.intencao, lambda op: self._svc.registrar_estorno(operation_id=op, previa=previa),
                     lambda r: f"Estorno de {formatar_reais(previa.valor_centavos)} registrado.")
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d
