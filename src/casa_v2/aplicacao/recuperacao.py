"""Recuperação: consulta e liberação da pendência de história indeterminada (DEV-01B0.3).

Depois de restaurar um banco cuja história é indeterminada (destino ilegível, cadeia inválida, destino ausente com
testemunha...), as operações financeiras ficam bloqueadas. Consultas e operações cadastrais continuam. A liberação é
uma operação idempotente (``operation_id``) que registra na cadeia quem liberou, por quê, e o estado (revisão e cabeça)
que a pessoa viu. Ela registra RESPONSABILIDADE operacional: não prova reconciliação, não autentica ninguém, e não
elimina os ids descartados nem as incertezas conhecidas. Uma restauração posterior reavalia a pendência.
"""
from __future__ import annotations

from ..dominio import domain
from ..persistencia.repositorio import TIPO_LIBERACAO, RepositorioSqlite, Resultado, SituacaoRecuperacao
from .servicos import hash_pedido

MAX_RESPONSAVEL = 80
MAX_JUSTIFICATIVA = 500


def _texto(valor, nome: str, limite: int) -> str:
    if not isinstance(valor, str):
        raise domain.ValidationError(f"{nome}: texto obrigatorio")
    aparado = valor.strip()
    if not aparado:
        raise domain.ValidationError(f"{nome}: nao pode ser vazio")
    if len(valor) > limite:
        raise domain.ValidationError(f"{nome}: acima de {limite} caracteres")
    return aparado


class ServicoRecuperacao:
    def __init__(self, repo: RepositorioSqlite):
        self.repo = repo

    def situacao(self) -> SituacaoRecuperacao:
        """Pendência, incertezas e quantos ids descartados são conhecidos, com a revisão e a cabeça do instantâneo."""
        return self.repo.situacao_recuperacao()

    def liberar_historia_indeterminada(self, *, operation_id: str, responsavel: str, justificativa: str,
                                       confirmo: bool, esperado_revisao: int, esperado_cabeca: str) -> Resultado:
        """Libera as operações financeiras. Exige ``confirmo=True`` e o estado visto (``situacao()``): se o banco
        avançou, a liberação é recusada. Só vale enquanto há pendência. Repetir o mesmo pedido devolve o replay."""
        domain.validate_id(operation_id)
        if confirmo is not True:
            raise domain.ValidationError("confirmo: a liberacao exige confirmacao explicita (True)")
        pedido = {"responsavel": _texto(responsavel, "responsavel", MAX_RESPONSAVEL),
                  "justificativa": _texto(justificativa, "justificativa", MAX_JUSTIFICATIVA)}
        dados = {**pedido, "revisao_vista": esperado_revisao, "cabeca_vista": esperado_cabeca}
        return self.repo.executar(operation_id=operation_id, tipo=TIPO_LIBERACAO,
                                  request_hash=hash_pedido(TIPO_LIBERACAO, pedido),
                                  transformar=lambda ledger: (ledger, dados),
                                  esperado_revisao=esperado_revisao, esperado_cabeca=esperado_cabeca)
