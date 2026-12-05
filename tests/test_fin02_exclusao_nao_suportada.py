"""FIN-02: a exclusão cadastral NÃO existe e o repositório a recusa (registro da limitação que a FIN-05 precisa resolver).

Prova que nem o cadastro nunca usado (A) nem o usado (B) pode ser removido pelo mecanismo transacional atual: ``diferencas`` só
aceita acréscimo ao fim e alteração por id. Não se usa SQL direto. Se este teste falhar um dia, a exclusão passou a existir e a
interface e a documentação (``docs/FIN02_CADASTROS.md``) precisam ser revistas junto com a FIN-05.
"""
from dataclasses import replace

import pytest

from casa_v2.dominio.domain import ValidationError
from casa_v2.persistencia.mapeamento import MapeamentoError
from casa_v2.aplicacao.cadastros import ServicoFornecedores, ServicoCategorias
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op


@pytest.fixture
def rep(tmp_path):
    r = demo.preparar_repositorio_demo(tmp_path)
    yield r
    r.fechar()


def _tentar_remover(rep, grupo, item_id, n, erro=MapeamentoError, trecho="remocao nao suportada|reordenacao"):
    antes = rep.carregar()

    def transformar(ledger):
        return replace(ledger, **{grupo: tuple(i for i in getattr(ledger, grupo) if i.id != item_id)}), {}

    with pytest.raises(erro, match=trecho):
        rep.executar(operation_id=op(n), tipo="excluir_cadastro_teste", request_hash="b" * 64, transformar=transformar)
    depois = rep.carregar()
    assert (depois.ledger, depois.revisao, depois.cabeca) == (antes.ledger, antes.revisao, antes.cabeca)
    assert rep._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?", (op(n),)).fetchone()[0] == 0


def test_cadastro_nunca_usado_nao_pode_ser_removido_nem_o_ultimo_da_tabela(rep):
    novo = ServicoFornecedores(rep).cadastrar_fornecedor(operation_id=op(600), nome="Nunca usado").dados["fornecedor_id"]
    cat = ServicoCategorias(rep).cadastrar_categoria(operation_id=op(601), nome="Nunca usada").dados["categoria_id"]
    fun = ServicoFuncionarios(rep).cadastrar_funcionario(operation_id=op(602), nome="Nunca usado").dados["funcionario_id"]
    for grupo, item, n in (("fornecedores", novo, 610), ("categorias", cat, 611), ("funcionarios", fun, 612)):
        assert item in {i.id for i in getattr(rep.carregar().ledger, grupo)} and getattr(rep.carregar().ledger, grupo)[-1].id == item
        _tentar_remover(rep, grupo, item, n)


@pytest.mark.parametrize("grupo, item", [("fornecedores", g.uid("forn0")), ("contas", g.uid("conta0")), ("meios", g.uid("pix")),
                                          ("categorias", g.uid("cat2"))])
def test_cadastro_com_historico_financeiro_nao_pode_ser_removido(rep, grupo, item):
    # o domínio recusa antes do mapeamento: o histórico ficaria com referência a um cadastro que não existe
    _tentar_remover(rep, grupo, item, 620 + len(grupo), ValidationError, "inexistente|invalido")
