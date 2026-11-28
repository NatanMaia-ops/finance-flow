"""Prévia que a pessoa viu: revisão e cabeça do mesmo instantâneo, no formato aceito pelas escritas de funcionários.

Uso: ``svc.renomear_funcionario(..., **previa(svc))``. A revisão sozinha não basta (DEV-01B0.1): depois de uma
restauração o mesmo número volta com outro conteúdo, e é a cabeça da cadeia que o distingue.
"""


def previa(svc) -> dict:
    lista = svc.listar_funcionarios()
    return {"esperado_revisao": lista.revisao, "esperado_cabeca": lista.cabeca}


def previa_do_repo(repo) -> dict:
    estado = repo.carregar()
    return {"esperado_revisao": estado.revisao, "esperado_cabeca": estado.cabeca}
