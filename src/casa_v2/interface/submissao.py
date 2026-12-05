"""Controle de submissão de uma intenção do usuário (DEV-01C1): um ``operation_id`` por intenção e nenhum envio em paralelo.

Uma *intenção* é uma tentativa de fazer UMA coisa (cadastrar, pagar, estornar). Ela tem um ``operation_id`` gerado uma vez.

- Clique repetido enquanto a operação roda: ``SubmissaoEmAndamento`` (o segundo envio é ignorado, nunca enfileirado).
- Sucesso: o ``operation_id`` é MANTIDO. Um novo clique repete o mesmo pedido e o serviço devolve o replay, sem duplicar.
  Para fazer outra coisa, a tela chama ``nova()`` (o formulário é reaberto ou limpo).
- Recusa definitiva (a operação certamente não foi gravada): o ``operation_id`` é trocado.
- Resultado incerto (falha de banco ou de disco, erro inesperado): o ``operation_id`` é MANTIDO. Se a operação chegou a ser
  gravada, repetir devolve o resultado; se os dados foram alterados nesse meio-tempo, o serviço recusa por conflito.

Isto evita o envio visual duplicado. NÃO substitui a idempotência dos serviços, que é quem garante o "uma vez só".
"""
from __future__ import annotations

import threading
import uuid
from typing import Callable

from .mensagens import Desfecho, desfecho_de_erro, traduzir


class SubmissaoEmAndamento(Exception):
    """Já existe um envio desta intenção em andamento."""


class Intencao:
    def __init__(self, novo_id: Callable[[], str] = lambda: str(uuid.uuid4())):
        self._novo_id = novo_id
        self._id: str | None = None
        self._trava = threading.Lock()
        self.concluida = False

    @property
    def operation_id(self) -> str:
        if self._id is None:
            self._id = self._novo_id()
        return self._id

    def nova(self) -> None:
        """Começa uma nova intenção (outro ``operation_id``). Recusado enquanto há um envio em andamento."""
        if not self._trava.acquire(blocking=False):
            raise SubmissaoEmAndamento("envio em andamento")
        try:
            self._id, self.concluida = None, False
        finally:
            self._trava.release()

    def executar(self, operacao: Callable[[str], object]):
        """Roda ``operacao(operation_id)`` com a trava. Propaga a exceção da operação depois de decidir o destino do id."""
        if not self._trava.acquire(blocking=False):
            raise SubmissaoEmAndamento("envio em andamento")
        try:
            try:
                resultado = operacao(self.operation_id)
            except BaseException as exc:
                if traduzir(exc).definitivo:
                    self._id = None                  # certamente nao gravada: outro id na proxima tentativa
                raise
            self.concluida = True                    # id mantido: repetir e replay, nao duplicacao
            return resultado
        finally:
            self._trava.release()


def rodar(intencao: Intencao, operacao: Callable[[str], object], ao_sucesso: Callable[[object], str]):
    """Executa a intenção e devolve ``(Desfecho, resultado ou None)``. Nunca propaga exceção de serviço."""
    try:
        resultado = intencao.executar(operacao)
    except SubmissaoEmAndamento:
        return Desfecho(False, "aviso", "A operação anterior ainda está em andamento. Aguarde."), None
    except Exception as exc:
        return desfecho_de_erro(exc), None
    texto = ao_sucesso(resultado)
    replay = getattr(resultado, "replay", False) is True
    if replay:
        texto = "Esta operação já tinha sido registrada; nada foi duplicado. " + texto
    return Desfecho(True, "sucesso", texto, recarregar=True, dados=dict(getattr(resultado, "dados", {})),
                    replay=replay), resultado
