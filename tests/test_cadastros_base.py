"""M1: fornecedores, categorias e inicialização explícita de meios de pagamento."""
import pytest

from casa_v2.aplicacao.cadastros import (
    MEIOS_PADRAO,
    ServicoCategorias,
    ServicoFornecedores,
    ServicoMeiosPagamento,
)
from casa_v2.dominio import domain
from casa_v2.persistencia.repositorio import (
    HistoriaPendente,
    IdempotenciaConflito,
    RepositorioSqlite,
    RevisaoDesatualizada,
)
from tests.conftest import op
from tests.test_historia_recuperacao import _banco_pendente, _liberar


@pytest.mark.parametrize("cls,listar_m,cad_m,ren_m,sit_m,id_kw", [
    (ServicoFornecedores, "listar_fornecedores", "cadastrar_fornecedor", "renomear_fornecedor",
     "alterar_situacao_fornecedor", "fornecedor_id"),
    (ServicoCategorias, "listar_categorias", "cadastrar_categoria", "renomear_categoria",
     "alterar_situacao_categoria", "categoria_id"),
])
def test_fornecedores_e_categorias_crud_limites_duplicidade_e_concorrencia(
    repo, cls, listar_m, cad_m, ren_m, sit_m, id_kw,
):
    svc = cls(repo)
    listar = getattr(svc, listar_m)
    cadastrar = getattr(svc, cad_m)
    renomear = getattr(svc, ren_m)
    alterar_sit = getattr(svc, sit_m)

    # Nome vazio e acima de 200 caracteres recusados sem escrever
    for ruim in ("", "   ", "x" * 201, "x" * 200 + " "):
        with pytest.raises(domain.ValidationError):
            cadastrar(operation_id=op(1), nome=ruim)
    assert listar().itens == ()

    # Cadastro válido no limite exato de 200 caracteres + homônimos
    r1 = cadastrar(operation_id=op(1), nome="  Alfa Laticínios  ")
    r2 = cadastrar(operation_id=op(2), nome="Alfa Laticínios")
    r3 = cadastrar(operation_id=op(3), nome="x" * 200)
    assert not r1.replay and cadastrar(operation_id=op(1), nome="Alfa Laticínios").replay
    with pytest.raises(IdempotenciaConflito):
        cadastrar(operation_id=op(1), nome="Outro")

    lista = listar()
    assert [i.nome for i in lista.itens] == ["Alfa Laticínios", "Alfa Laticínios", "x" * 200]
    assert [i.rotulo for i in lista.itens[:2]] == ["Alfa Laticínios · Ativo (1)", "Alfa Laticínios · Ativo (2)"]
    assert r1.dados[id_kw] != r2.dados[id_kw] != r3.dados[id_kw]

    # Renomeação preserva ordem, id e situação; revisão obsoleta é recusada
    fid = lista.itens[0].id
    renomear(
        operation_id=op(4), **{id_kw: fid}, nome="Beta Laticínios",
        esperado_revisao=lista.revisao, esperado_cabeca=lista.cabeca,
    )
    with pytest.raises(RevisaoDesatualizada):
        renomear(
            operation_id=op(5), **{id_kw: fid}, nome="Gama",
            esperado_revisao=lista.revisao, esperado_cabeca=lista.cabeca,
        )

    # Ativar e inativar (situação igual à atual é recusada)
    l2 = listar()
    alterar_sit(
        operation_id=op(6), **{id_kw: fid}, ativo=False,
        esperado_revisao=l2.revisao, esperado_cabeca=l2.cabeca,
    )
    l3 = listar()
    assert l3.itens[0].ativo is False and l3.itens[0].nome == "Beta Laticínios"
    assert [i.id for i in listar(incluir_inativos=False).itens] == [r2.dados[id_kw], r3.dados[id_kw]]

    with pytest.raises(domain.ValidationError, match="situacao ja e a solicitada"):
        alterar_sit(
            operation_id=op(7), **{id_kw: fid}, ativo=False,
            esperado_revisao=l3.revisao, esperado_cabeca=l3.cabeca,
        )

    alterar_sit(
        operation_id=op(7), **{id_kw: fid}, ativo=True,
        esperado_revisao=l3.revisao, esperado_cabeca=l3.cabeca,
    )
    assert listar().itens[0].ativo is True
    assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_fornecedores_e_categorias_permitidos_durante_historia_pendente(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        sf = ServicoFornecedores(r)
        sc = ServicoCategorias(r)
        fid = sf.cadastrar_fornecedor(operation_id=op(310), nome="Fornecedor Pendente").dados["fornecedor_id"]
        cid = sc.cadastrar_categoria(operation_id=op(311), nome="Categoria Pendente").dados["categoria_id"]
        lf = sf.listar_fornecedores()
        sf.renomear_fornecedor(
            operation_id=op(312), fornecedor_id=fid, nome="Fornecedor Editado",
            esperado_revisao=lf.revisao, esperado_cabeca=lf.cabeca,
        )
        lc = sc.listar_categorias()
        sc.alterar_situacao_categoria(
            operation_id=op(313), categoria_id=cid, ativo=False,
            esperado_revisao=lc.revisao, esperado_cabeca=lc.cabeca,
        )
        assert sf.listar_fornecedores().itens[-1].nome == "Fornecedor Editado"
        assert sc.listar_categorias().itens[-1].ativo is False


def test_meios_pagamento_inicializacao_classificacao_e_idempotencia(repo):
    svc = ServicoMeiosPagamento(repo)
    res = svc.inicializar_meios_padrao(operation_id=op(1))
    assert res.replay is False
    assert len(res.dados["inseridos"]) == 8
    assert res.dados["ja_existentes"] == []

    # Replay pelo mesmo operation_id
    assert svc.inicializar_meios_padrao(operation_id=op(1)).replay is True

    # Reexecução com outro operation_id não duplica nenhum meio
    res2 = svc.inicializar_meios_padrao(operation_id=op(2))
    assert res2.replay is False
    assert res2.dados["inseridos"] == []
    assert len(res2.dados["ja_existentes"]) == 8

    meios = svc.listar_meios().itens
    assert len(meios) == len(MEIOS_PADRAO) == 8
    assert all(m.tipo_instrumento in ("comum", "cheque") for m in meios)
    assert all(m.tipo_instrumento != "indeterminado" for m in meios)

    por_nome = {m.nome: m for m in meios}
    for nome in ("PIX", "Dinheiro", "Cartão de débito", "Cartão de crédito"):
        assert (por_nome[nome].natureza, por_nome[nome].tipo_instrumento, por_nome[nome].eh_cheque,
                por_nome[nome].elegivel_pagamento_comum) == ("ambos", "comum", False, True)
    for nome in ("Boleto", "Transferência", "Outro"):
        assert (por_nome[nome].natureza, por_nome[nome].tipo_instrumento, por_nome[nome].eh_cheque,
                por_nome[nome].elegivel_pagamento_comum) == ("saida", "comum", False, True)
    assert (por_nome["Cheque"].natureza, por_nome["Cheque"].tipo_instrumento, por_nome["Cheque"].eh_cheque,
            por_nome["Cheque"].elegivel_pagamento_comum) == ("saida", "cheque", True, False)


def test_meios_pagamento_bloqueados_durante_historia_pendente(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc_p = ServicoMeiosPagamento(r)
        with pytest.raises(HistoriaPendente):
            svc_p.inicializar_meios_padrao(operation_id=op(350))
        _liberar(r)
        assert svc_p.inicializar_meios_padrao(operation_id=op(350)).replay is False
