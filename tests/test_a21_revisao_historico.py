"""A2.1-R: revisão independente do histórico sob demanda (cadastro, recuperação de falha e filtros); dados sintéticos."""
import asyncio

from casa_v2.aplicacao.cadastros import ServicoFornecedores
from casa_v2.navegacao import MODULO_INICIO, MODULO_MOVIMENTACOES
from tests.conftest import op
from tests.test_c2_ajustes_interface import _textos_visiveis
from tests.test_movimentacoes_interface import _app


def _texto_historico(fin):
    return " | ".join(_textos_visiveis(fin.lista_historico))


def test_renomear_fornecedor_aparece_no_historico_ao_voltar_a_movimentacoes(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            texto0 = _texto_historico(fin)
            alvo = next(f for f in repo.carregar().ledger.fornecedores if f.nome in texto0)
            await app.selecionar_modulo(MODULO_INICIO)
            est = repo.carregar()
            ServicoFornecedores(repo).renomear_fornecedor(
                operation_id=op(9101), fornecedor_id=alvo.id, nome="Nome Novo Sintetico",
                esperado_revisao=est.revisao, esperado_cabeca=est.cabeca)
            assert any(f.nome == "Nome Novo Sintetico" for f in repo.carregar().ledger.fornecedores)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            texto = _texto_historico(fin)
            assert "Nome Novo Sintetico" in texto and alvo.nome not in texto
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_historico_recupera_depois_de_falha_da_consulta(tmp_path, monkeypatch):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            esperado = len(fin.lista_historico.controls)
            original = fin.consultas.consultar_historico

            def falhar(**_):
                raise ValueError("falha sintetica")
            monkeypatch.setattr(fin.consultas, "consultar_historico", falhar)
            assert not fin.atualizar_historico()
            assert fin.erros_secao[2]
            monkeypatch.setattr(fin.consultas, "consultar_historico", original)
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)      # mesma revisão: a falha não pode ter virado cache
            assert len(fin.lista_historico.controls) == esperado and esperado > 1
            assert "Não foi possível" not in _texto_historico(fin)
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_historico_recupera_depois_de_falha_da_leitura_do_estado(tmp_path, monkeypatch):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            esperado = len(fin.lista_historico.controls)
            original = repo.carregar

            def falhar():
                raise ValueError("falha sintetica")
            monkeypatch.setattr(repo, "carregar", falhar)
            assert not fin.garantir_historico()
            monkeypatch.setattr(repo, "carregar", original)
            assert fin.garantir_historico()
            assert len(fin.lista_historico.controls) == esperado
            assert "Não foi possível" not in _texto_historico(fin)
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_filtro_do_historico_sobrevive_a_navegacao_entre_areas(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            fin.filtro_hist_inicio.value = "01/01/2099"
            await fin.aplicar_filtros_historico(None)
            assert "Nenhum pagamento encontrado" in _texto_historico(fin)
            await app.selecionar_modulo(MODULO_INICIO)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.filtro_hist_inicio.value == "01/01/2099"
            assert "Nenhum pagamento encontrado" in _texto_historico(fin)
            await fin.limpar_filtros_historico(None)
            assert "Nenhum pagamento encontrado" not in _texto_historico(fin)
        finally:
            repo.fechar()
    asyncio.run(fluxo())
