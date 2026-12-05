"""Adaptadores da interface para as movimentações da M2 (entrada, obrigação e pagamento de fornecedor). Sem Flet.

Só convertem o que foi digitado (reais e datas brasileiras, sem ``float``) e chamam ``ServicoMovimentacoes``: quem valida e
grava é o serviço, que recusa de novo o que a tela deixou passar. Toda escrita passa por ``Intencao`` (um ``operation_id`` por
intenção, nenhum envio em paralelo). O pagamento de fornecedor segue o padrão de ``FluxoPagamento``: a prévia é a do serviço,
vale só para o pedido exato que a gerou e é descartada quando o serviço a considera obsoleta; a confirmação de saldo
negativo é pedida de novo a cada tentativa.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from ..aplicacao.movimentacoes import PreviaPagamentoFornecedor, ServicoMovimentacoes
from ..dominio import domain
from ..persistencia.repositorio import RepositorioSqlite
from .adaptadores import Opcao
from .fluxos import _preparar_intencao
from .formatacao import converter_data, converter_reais, formatar_data, formatar_reais, texto_pior_saldo
from .mensagens import Desfecho, desfecho_de_erro
from .submissao import Intencao, SubmissaoEmAndamento, rodar


# ------------------------------------------------------------------ opções elegíveis dos formulários
@dataclass(frozen=True)
class CadastrosMovimentacao:
    contas: tuple[Opcao, ...]
    meios_entrada: tuple[Opcao, ...]       # meios que podem receber: não exclusivos de saída
    meios_pagamento: tuple[Opcao, ...]     # meios que podem pagar: não exclusivos de entrada
    fornecedores: tuple[Opcao, ...]
    categorias: tuple[Opcao, ...]


def cadastros_de_movimentacao(repo: RepositorioSqlite) -> CadastrosMovimentacao:
    """Só ativos, e sem meio de cheque ou com indício de cheque (A01). É um filtro de conveniência: o serviço decide."""
    ledger = repo.carregar().ledger
    cheques = domain.meios_com_indicio_de_cheque(ledger)
    meios = [m for m in ledger.meios if m.ativo and m.id not in cheques]
    return CadastrosMovimentacao(
        tuple(Opcao(c.id, c.nome) for c in ledger.contas if c.ativo),
        tuple(Opcao(m.id, m.nome) for m in meios if m.natureza != "saida"),
        tuple(Opcao(m.id, m.nome) for m in meios if m.natureza != "entrada"),
        tuple(Opcao(f.id, f.nome) for f in ledger.fornecedores if f.ativo),
        tuple(Opcao(c.id, c.nome) for c in ledger.categorias if c.ativo))


def _escolha_pendente(**campos: str | None) -> Desfecho | None:
    faltam = [nome for nome, valor in campos.items() if not valor]
    if faltam:
        return Desfecho(False, "aviso", f"Escolha {faltam[0]}.")
    return None


# ------------------------------------------------------------------ entrada e obrigação
class AdaptadorMovimentacoes:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today):
        self._svc = ServicoMovimentacoes(repo, hoje=hoje)

    def registrar_entrada(self, intencao: Intencao, *, conta_id: str | None, meio_id: str | None, data: str,
                          valor: str, descricao: str, observacao: str = "") -> Desfecho:
        if (pendente := _escolha_pendente(**{"a conta": conta_id, "o meio de recebimento": meio_id})) is not None:
            return pendente
        try:
            dia, centavos = converter_data(data), converter_reais(valor)
        except Exception as exc:
            return desfecho_de_erro(exc)
        d, _ = rodar(
            intencao,
            lambda op: self._svc.registrar_entrada(
                operation_id=op, conta_id=conta_id, meio_id=meio_id, data=dia, valor_centavos=centavos,
                descricao=descricao, observacao=observacao),
            lambda r: f"Entrada de {formatar_reais(centavos)} registrada em {formatar_data(dia)}.")
        return d

    def criar_obrigacao(self, intencao: Intencao, *, fornecedor_id: str | None, categoria_id: str | None,
                        descricao: str, valor: str, data_origem: str, vencimento: str, condicao: str) -> Desfecho:
        if (pendente := _escolha_pendente(**{"o fornecedor": fornecedor_id, "a categoria": categoria_id})) is not None:
            return pendente
        try:
            origem, venc, centavos = converter_data(data_origem), converter_data(vencimento), converter_reais(valor)
        except Exception as exc:
            return desfecho_de_erro(exc)
        d, _ = rodar(
            intencao,
            lambda op: self._svc.criar_obrigacao_fornecedor(
                operation_id=op, fornecedor_id=fornecedor_id, categoria_id=categoria_id, descricao=descricao,
                valor_centavos=centavos, data_origem=origem, vencimento=venc, condicao=condicao),
            lambda r: f"Obrigação de {formatar_reais(centavos)} registrada, com vencimento em {formatar_data(venc)}. "
                      "Nenhum pagamento foi feito.")
        return d


# ------------------------------------------------------------------ pagamento de fornecedor (parcial ou total)
@dataclass(frozen=True)
class ResumoPreviaFornecedor:
    valor: str
    data: str
    valor_original: str
    ja_pago: str
    saldo_aberto: str                     # antes deste pagamento
    quita: bool                           # o valor é exatamente o saldo em aberto
    saldo_real_hoje: str                  # da conta, antes do pagamento
    saldo_projetado_hoje: str             # referência da confirmação
    saldo_projetado_na_data: str
    exige_confirmacao: bool
    aviso: str | None


class FluxoPagamentoFornecedor:
    def __init__(self, repo: RepositorioSqlite, *, hoje: Callable[[], date] = date.today,
                 intencao: Intencao | None = None):
        self._svc = ServicoMovimentacoes(repo, hoje=hoje)
        self.intencao = intencao or Intencao()
        self._previa: PreviaPagamentoFornecedor | None = None
        self.resumo: ResumoPreviaFornecedor | None = None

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

    def solicitar_previa(self, *, obrigacao_id: str, conta_id: str | None, meio_id: str | None, data: str, valor: str,
                         observacao: str = "") -> Desfecho:
        self.invalidar()
        if (pendente := _escolha_pendente(**{"a conta": conta_id, "o meio de pagamento": meio_id})) is not None:
            return pendente
        if (aviso := _preparar_intencao(self.intencao)) is not None:
            return aviso
        try:
            previa = self._svc.previa_pagamento_fornecedor(
                obrigacao_id=obrigacao_id, conta_id=conta_id, meio_id=meio_id, data=converter_data(data),
                valor_centavos=converter_reais(valor), observacao=observacao)
        except Exception as exc:
            return desfecho_de_erro(exc)
        aviso_texto = None
        if previa.exige_confirmacao:
            aviso_texto = (f"Atenção: o saldo da conta ficará negativo hoje "
                           f"({formatar_reais(previa.saldo_projetado_hoje_centavos)}). "
                           "Para registrar, confirme o saldo negativo.")
            if (ocorrencias := texto_pior_saldo(previa.contas)):          # FIN-04B: negativo em data relevante, ainda que recomposto
                aviso_texto = (f"Atenção: o saldo da conta ficará negativo: {ocorrencias}. "
                               "Para registrar, confirme o saldo negativo.")
        self._previa = previa
        self.resumo = ResumoPreviaFornecedor(
            formatar_reais(previa.valor_centavos), formatar_data(previa.data),
            formatar_reais(previa.valor_original_centavos), formatar_reais(previa.valor_pago_centavos),
            formatar_reais(previa.saldo_aberto_centavos), previa.valor_centavos == previa.saldo_aberto_centavos,
            formatar_reais(previa.saldo_real_hoje_centavos), formatar_reais(previa.saldo_projetado_hoje_centavos),
            formatar_reais(previa.saldo_projetado_na_data_centavos), previa.exige_confirmacao, aviso_texto)
        return Desfecho(True, "aviso" if previa.exige_confirmacao else "sucesso",
                        aviso_texto or "Prévia pronta. Confira e confirme.")

    def confirmar(self, *, confirmou_saldo_negativo: bool = False) -> Desfecho:
        previa, resumo = self._previa, self.resumo
        if previa is None or resumo is None:
            return Desfecho(False, "aviso", "Gere a prévia antes de confirmar.")
        if previa.exige_confirmacao and confirmou_saldo_negativo is not True:
            return Desfecho(False, "aviso", "Confirme o saldo negativo para registrar este pagamento.")
        token = previa.token_confirmacao if previa.exige_confirmacao else None
        final = ("A obrigação foi quitada." if resumo.quita
                 else "Pagamento parcial: o restante continua em aberto.")
        d, _ = rodar(self.intencao,
                     lambda op: self._svc.pagar_obrigacao(operation_id=op, previa=previa, confirmacao=token),
                     lambda r: f"Pagamento de {formatar_reais(previa.valor_centavos)} registrado em "
                               f"{formatar_data(previa.data)}. {final}")
        if d.ok or d.previa_obsoleta:
            self.invalidar()
        return d
