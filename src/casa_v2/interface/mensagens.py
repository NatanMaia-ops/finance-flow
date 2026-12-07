"""Tradução das exceções dos serviços em mensagens para o usuário (DEV-01C1). Sem Flet.

Nada do que o serviço levanta é repetido na tela: nem traceback, nem a mensagem técnica, nem identificadores, hashes ou
dados da auditoria. Cada exceção vira um texto fixo. ``definitivo`` diz se a operação certamente NÃO foi gravada (o
``operation_id`` pode ser trocado) ou se o resultado é incerto (o mesmo ``operation_id`` deve ser repetido: se a operação
chegou a ser gravada, a repetição devolve o resultado em vez de duplicar).
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Callable

from ..aplicacao.pagamentos_funcionarios import ConfirmacaoDeSaldoNegativoInvalida
from ..dominio import domain
from ..persistencia import repositorio as rp
from .formatacao import EntradaInvalida


@dataclass(frozen=True)
class Traducao:
    mensagem: str
    definitivo: bool = True          # False: resultado incerto; repetir com o MESMO operation_id
    previa_obsoleta: bool = False    # a tela deve descartar a prévia e pedir outra
    recarregar: bool = False         # a tela deve recarregar a lista ou o histórico


# Mensagens de ValidationError dos serviços, reconhecidas por um trecho. A ordem importa: o primeiro trecho que casar vale.
_REGRAS_NEGOCIO = (
    # Entradas (FIN-06B): cancelamento, correção e retificação. Vêm antes das regras gerais ("sem alteracao", "anterior").
    ("entrada: retificacao sem alteracao", "Nada foi alterado em relação à entrada original. Mude algum dado ou feche."),
    ("entrada: correcao sem alteracao", "Nada foi alterado em relação à entrada original. Para mudar só a data, use Retificar."),
    ("entrada: ja estornada", "Esta entrada já foi estornada."),
    ("correcao de entrada: anterior a data da entrada original", "A data não pode ser anterior à data da entrada original."),
    ("previa: divergente da operacao", "O pedido mudou depois da prévia. Gere uma nova prévia."),
    # Anulação e retificação retroativas (FIN-05C): vêm antes de tudo, porque "anterior", "data" e "sem alteracao" das regras
    # gerais mascarariam estas. A recusa de data anterior para funcionário é a limitação temporária da FIN-05B (FIN-06B).
    ("retificacao funcionario: data anterior ao pagamento original", "Para pagamento de funcionário, a data corrigida não "
     "pode ser anterior à data original nesta versão. Use a data original ou uma posterior."),
    ("transferencia: retificacao sem alteracao", "Nada foi alterado em relação à transferência original. Mude algum dado "
     "ou feche."),
    ("retificacao: sem alteracao", "Nada foi alterado em relação ao pagamento original. Mude algum dado ou feche."),
    ("previa: conteudo diferente do apresentado", "A prévia apresentada não corresponde mais à operação. Gere uma nova "
     "prévia."),
    ("previa: conteudo invalido", "A prévia apresentada não é válida. Gere uma nova prévia."),
    ("vinculos: operacao registrada incoerente", "O histórico de anulações e retificações não pôde ser conferido, então "
     "nada foi exibido. Procure o responsável."),
    ("historico: leitura concorrente", "Os dados mudaram durante a consulta. Atualize a tela."),
    # Transferências entre contas (FIN-04): vêm antes de tudo, porque as regras gerais (data futura, inativo, inexistente,
    # motivo, anterior à abertura) mascarariam estas.
    ("transferencia: origem e destino iguais", "A conta de origem e a de destino precisam ser diferentes."),
    ("conta de origem: inativo", "A conta de origem está inativa. Escolha outra."),
    ("conta de destino: inativo", "A conta de destino está inativa. Escolha outra."),
    ("conta de origem: inexistente", "Conta de origem não encontrada. Atualize a tela."),
    ("conta de destino: inexistente", "Conta de destino não encontrada. Atualize a tela."),
    ("transferencia: data futura", "A data da transferência não pode ser futura."),
    ("transferencia: anterior a abertura da conta", "A data da transferência é anterior à abertura de uma das contas."),
    ("transferencia: correcao sem alteracao", "Nada foi alterado em relação à transferência original. Mude algum dado ou feche."),
    ("estorno_transferencia: transferencia ja estornada", "Esta transferência já foi estornada."),
    ("estorno_transferencia: data futura", "A data do estorno não pode ser futura."),
    ("estorno_transferencia: anterior a data da transferencia", "A data do estorno não pode ser anterior à data da transferência."),
    ("transferencia: inexistente", "Transferência não encontrada. Atualize a tela."),
    # Gestão de pagamentos e obrigações (FIN-03): vêm antes de tudo, porque as regras gerais (data futura, motivo,
    # inexistente) mascarariam estas.
    ("estorno: pagamento ja estornado", "Este pagamento já foi estornado."),
    ("estorno: data futura", "A data do estorno não pode ser futura."),
    ("estorno: anterior a data do pagamento", "A data não pode ser anterior à data do pagamento."),
    ("estorno: pagamento em cheque", "Pagamento em cheque ainda não pode ser estornado nesta versão."),
    ("correcao: sem alteracao", "Nada foi alterado em relação ao pagamento original. Mude algum dado ou feche."),
    ("obrigacao: sem alteracao", "Nada foi alterado em relação ao cadastro atual da obrigação."),
    ("valor e fornecedor so mudam sem pagamentos", "Esta obrigação já teve pagamentos, então o valor e o fornecedor não "
     "podem mudar. Para isso, estorne os pagamentos ou cancele a obrigação."),
    ("obrigacao: ja cancelada", "Esta obrigação já foi cancelada."),
    ("cancelamento: data futura", "A data do cancelamento não pode ser futura."),
    ("cancelamento: anterior a data de origem", "A data do cancelamento não pode ser anterior à origem da obrigação."),
    ("cancelamento: anterior a data de um estorno existente", "A data do cancelamento precisa respeitar os estornos "
     "já registrados: não pode ser anterior à data de nenhum deles."),
    ("cancelamento: anterior a data de um pagamento", "A data do cancelamento não pode ser anterior à data de um "
     "pagamento da obrigação."),
    ("cancelamento: pagamento em cheque", "Há pagamento em cheque nesta obrigação: o cancelamento ainda não é "
     "tratado nesta versão."),
    ("cancelamento: obrigacao com base paga", "Esta obrigação veio de migração com parte já paga e não pode ser "
     "cancelada por aqui."),
    ("cancelamento: motivo", "Informe o motivo do cancelamento (até 500 caracteres)."),
    ("pagamento: inexistente", "Pagamento não encontrado. Atualize a tela."),
    ("previa: pedido invalido", "Os dados da prévia não são válidos. Gere uma nova prévia."),
    # Extrato da conta (FIN-01B): vêm antes das regras gerais (que falam de abertura da conta e de períodos).
    ("extrato: divergencia", "O extrato não pôde ser conferido com o saldo da conta, então nenhum valor foi exibido. "
     "Procure o responsável."),
    ("extrato: conta inexistente", "Conta não encontrada. Atualize a tela."),
    ("extrato: inicio posterior a referencia", "A data inicial não pode ser depois de hoje."),
    ("extrato: periodo anterior a abertura", "O período termina antes da abertura da conta."),
    ("extrato: conta aberta depois", "Esta conta ainda não estava aberta na data de referência."),
    # Meios de pagamento (FIN-02): vêm antes das regras gerais (que falam de meio, cheque e situação).
    ("meio.nome: reservado", "Este nome é de um meio padrão do sistema e não pode ser usado."),
    ("meio: meio padrao nao pode", "Meio padrão do sistema: só pode ser inativado ou reativado."),
    ("meio: nome reservado com natureza", "Este meio tem nome de meio padrão, mas natureza ou tipo diferentes do padrão. "
     "Ele não pode ser editado aqui; procure o suporte."),
    ("meio.nome: ja existe", "Já existe um meio de pagamento com este nome."),
    ("meio.nome: cheque nao tem fluxo", "Cheque ainda não é tratado nesta versão. Escolha outro nome."),
    ("meio: so meio comum sem indicio", "Este meio não pode ser editado: é cheque ou ainda não foi classificado."),
    ("meio: natureza nao pode mudar", "Este meio já foi usado em movimentações, então só o nome pode mudar."),
    ("meio: natureza ja e a solicitada", "O meio já tem esta natureza."),
    ("meio.natureza: deve ser", "Escolha o que o meio faz: recebe, paga ou ambos."),
    ("meio: situacao ja e a solicitada", "O meio já está nesta situação. Atualize a lista."),
    ("meio: inexistente", "Meio de pagamento não encontrado. Atualize a lista."),
    # Movimentações (M2): entrada, obrigação e pagamento de fornecedor. Vêm antes das regras gerais abaixo.
    ("entrada: data futura", "A data da entrada não pode ser futura."),
    ("meio exclusivo de saída", "Este meio só serve para pagamentos. Escolha um meio de recebimento."),
    ("obrigacao: data de origem futura", "A data de origem da obrigação não pode ser futura."),
    ("vencimento: anterior a data de origem", "O vencimento não pode ser anterior à data de origem."),
    ("anterior a origem da obrigacao", "A data do pagamento é anterior à origem da obrigação."),
    ("acima do saldo em aberto", "O valor é maior que o saldo em aberto da obrigação."),
    ("excede", "O valor é maior que o saldo em aberto da obrigação."),
    ("obrigacao: quitada", "Esta obrigação já está quitada. Atualize a tela."),
    ("obrigacao: cancelada", "Esta obrigação foi cancelada e não pode ser paga."),
    ("nao e de fornecedor", "Esta obrigação não é de fornecedor."),
    ("cheque ou indicio de cheque", "Este meio é de cheque ou parece ser. Cheque ainda não é tratado nesta versão."),
    ("fornecedor: inativo", "O fornecedor está inativo. Escolha outro."),
    ("categoria: inativo", "A categoria está inativa. Escolha outra."),
    ("conta: inativo", "A conta está inativa. Escolha outra."),
    ("meio: inativo", "O meio está inativo. Escolha outro."),
    ("descricao", "Informe a descrição (até 200 caracteres)."),
    ("condicao", "Informe a condição de pagamento (até 80 caracteres)."),
    # Cadastros (M1): contas financeiras e meios. Vêm antes das regras gerais (que falam de pagamento e de funcionário).
    ("inicio_operacao: nao configurada", "A data de início da operação ainda não foi definida. Defina-a na tela Início "
     "para poder abrir contas."),
    ("inicio_operacao: ja configurada", "O início da operação já foi definido e não pode ser alterado."),
    ("inicio_operacao: data futura", "A data de início não pode ser futura."),
    ("inicio_operacao: posterior ao corte", "O início da operação não pode ser depois da data de corte do banco: "
     "nenhuma conta poderia ser aberta."),
    ("conta.data_abertura: data futura", "A data de abertura da conta não pode ser futura."),
    ("anterior ao inicio da operacao", "A data de abertura é anterior ao início da operação."),
    ("diferente do corte", "A conta precisa abrir na data de corte do banco, que já vem preenchida."),
    ("conta.saldo_abertura: sem alteracao", "O saldo informado é igual ao saldo inicial atual. Informe outro valor."),
    ("conta.saldo_abertura", "Saldo inicial inválido: informe zero ou um valor positivo dentro do limite."),
    ("conta.tipo", "Escolha o tipo da conta: caixa ou banco."),
    ("funcionario: situacao ja e a solicitada", "O funcionário já está nessa situação."),
    ("anterior ao corte", "A data informada é anterior à data de corte do banco."),
    ("inicio posterior ao fim", "A data inicial não pode ser posterior à data final."),
    ("data futura (E1)", "A data do estorno não pode ser futura."),
    ("anterior a data do pagamento (E4)", "A data do estorno não pode ser anterior à data do pagamento."),
    ("pagamento ja estornado", "Este pagamento já foi estornado."),
    ("nao pertence a este funcionario", "Este pagamento não pertence ao funcionário selecionado."),
    ("pagamento inexistente", "Pagamento não encontrado. Atualize o histórico."),
    ("motivo", "Informe o motivo do estorno (até 500 caracteres)."),
    ("data futura", "A data do pagamento não pode ser futura."),
    ("anterior a abertura da conta", "A data é anterior à abertura da conta."),
    ("anterior à abertura da conta", "A data é anterior à abertura da conta."),
    ("cadastro inativo", "Funcionário, conta, meio ou categoria inativo."),
    ("inativo", "Funcionário, conta, meio ou categoria inativo."),
    ("cheque proibido", "Pagamento em cheque não é permitido nesta tela."),
    ("meio exclusivo de entrada", "Este meio de pagamento só vale para entradas."),
    ("inexistente", "Cadastro não encontrado. Atualize a tela."),
    ("valor_centavos", "Valor inválido: informe um valor maior que zero e dentro do limite."),
    ("observacao", "Observação inválida: use até 500 caracteres."),
    ("situacao ja e a solicitada", "Este cadastro já está nessa situação."),
    ("funcionario.nome", "Nome inválido: informe de 1 a 200 caracteres."),
    ("nome", "Nome inválido: informe de 1 a 200 caracteres."),
)
_RECARREGAR = frozenset({"entrada: ja estornada", "previa: divergente da operacao", "previa: conteudo diferente do apresentado", "previa: conteudo invalido",
                         "historico: leitura concorrente", "estorno_transferencia: transferencia ja estornada", "transferencia: inexistente", "pagamento ja estornado", "estorno: pagamento ja estornado", "obrigacao: ja cancelada", "nao pertence a este funcionario", "pagamento inexistente",
                         "obrigacao: quitada", "obrigacao: cancelada", "acima do saldo em aberto", "excede"})
_GENERICA = "Os dados informados não puderam ser aceitos. Confira o preenchimento."
_ESTADO_ANTIGO = "Os dados mudaram desde que a tela foi carregada. Atualize e tente de novo."


def traduzir(exc: BaseException) -> Traducao:
    if isinstance(exc, EntradaInvalida):
        return Traducao(str(exc))
    if isinstance(exc, ConfirmacaoDeSaldoNegativoInvalida):
        return Traducao("A confirmação não vale mais. Gere uma nova prévia.", previa_obsoleta=True)
    if isinstance(exc, rp.RevisaoDesatualizada):
        return Traducao(_ESTADO_ANTIGO + " Gere uma nova prévia.", previa_obsoleta=True, recarregar=True)
    if isinstance(exc, rp.IdempotenciaConflito):
        return Traducao("Esta operação já foi registrada com dados diferentes. Abra o formulário de novo e refaça.",
                        previa_obsoleta=True, recarregar=True)
    if isinstance(exc, rp.OperacaoDescartada):
        return Traducao("Esta operação pertence a um banco que foi restaurado e não pode ser repetida. "
                        "Abra o formulário de novo e refaça.", previa_obsoleta=True, recarregar=True)
    if isinstance(exc, rp.HistoriaPendente):
        return Traducao("Operações financeiras estão bloqueadas: a história do banco ficou indeterminada depois de "
                        "uma restauração. A liberação é feita fora desta tela. Consultas continuam disponíveis.")
    if isinstance(exc, (rp.CadeiaInvalida, rp.RollbackSuspeito, rp.EsquemaInvalido)):
        return Traducao("O banco de dados não está em um estado confiável. Nenhuma alteração foi feita. "
                        "Procure o responsável.")
    if isinstance(exc, domain.ValidationError):
        texto = str(exc)
        for trecho, mensagem in _REGRAS_NEGOCIO:
            if trecho in texto:
                # o historico mostrado esta desatualizado: a tela deve recarregar
                return Traducao(mensagem, previa_obsoleta=trecho in _RECARREGAR, recarregar=trecho in _RECARREGAR)
        return Traducao(_GENERICA)
    if isinstance(exc, (sqlite3.Error, OSError, rp.RepositorioError)):
        return Traducao("Não foi possível confirmar se a operação foi gravada. Atualize a tela e confira; repetir é "
                        "seguro e não duplica.", definitivo=False, recarregar=True)
    return Traducao("Ocorreu um erro inesperado. Atualize a tela e confira antes de repetir.", definitivo=False,
                    recarregar=True)


@dataclass(frozen=True)
class Desfecho:
    """O que a tela mostra depois de uma ação: sucesso, erro ou aviso, e o que ela deve fazer a seguir."""
    ok: bool
    nivel: str                       # "sucesso", "erro" ou "aviso"
    mensagem: str
    previa_obsoleta: bool = False    # descartar a prévia e pedir outra
    recarregar: bool = False         # recarregar lista ou histórico
    dados: dict = field(default_factory=dict)
    replay: bool = False             # FIN-05C: a operação já estava concluída; nada foi gravado agora (dados guardados)


def desfecho_de_erro(exc: BaseException) -> Desfecho:
    t = traduzir(exc)
    return Desfecho(False, "erro", t.mensagem, t.previa_obsoleta, t.recarregar)


def ler_seguro(consulta: Callable[[], object]):
    """Roda uma consulta (somente leitura). Devolve ``(valor, None)`` ou ``(None, Desfecho de erro)``."""
    try:
        return consulta(), None
    except Exception as exc:                       # a tela nunca recebe traceback
        return None, desfecho_de_erro(exc)
