"""Processo filho para a interrupção real de escritas de funcionários (DEV-01B1).

Uso: filho_funcionarios.py <banco> <k>.  k = 0 não mata. Código de saída 77 = morreu de propósito (os._exit).
As quatro escritas cobrem os três tipos (cadastro, renomeação, situação) e a renomeação para o mesmo nome.
"""
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios  # noqa: E402
from casa_v2.persistencia.repositorio import RepositorioSqlite  # noqa: E402
from tests.apoio import gerador as g  # noqa: E402

N_ESCRITAS = 4
TIPOS = ["cadastrar_funcionario", "renomear_funcionario", "alterar_situacao_funcionario", "renomear_funcionario"]


def escritas(svc: ServicoFuncionarios) -> None:
    fid = svc.cadastrar_funcionario(operation_id=g.uid("filho-f-cad"), nome="Ana").dados["funcionario_id"]
    svc.renomear_funcionario(operation_id=g.uid("filho-f-ren"), funcionario_id=fid, nome="Ana Souza",
                             esperado_revisao=svc.listar_funcionarios().revisao)
    svc.alterar_situacao_funcionario(operation_id=g.uid("filho-f-sit"), funcionario_id=fid, ativo=False,
                                     esperado_revisao=svc.listar_funcionarios().revisao)
    svc.renomear_funcionario(operation_id=g.uid("filho-f-mesmo"), funcionario_id=fid, nome="Ana Souza",
                             esperado_revisao=svc.listar_funcionarios().revisao)


if __name__ == "__main__":
    banco, k = sys.argv[1], int(sys.argv[2])
    contador = [0]

    def gancho(nome):
        contador[0] += 1
        if k and contador[0] == k:
            os._exit(77)

    with RepositorioSqlite.abrir(banco, ganchos=gancho) as repo:
        escritas(ServicoFuncionarios(repo))
    sys.exit(0)
