"""M4.2-E2.1 (A3): o texto "Selecionado: ..." preserva a numeração (n) dos homônimos que o seletor e a listagem já mostram.
Dados sintéticos; sem janela. O identificador da escolha continua sendo o do item (DT-01 intacto)."""
import asyncio

from casa_v2.interface.adaptadores import AdaptadorFuncionarios
from casa_v2.interface.cadastros import AdaptadorCatalogo
from casa_v2.interface.submissao import Intencao
from tests.test_cadastros_interface import _app


def test_selecionado_de_fornecedores_homonimos_mostra_a_numeracao_e_o_id_certo(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            ad = AdaptadorCatalogo(repo, "fornecedor")
            for _ in range(2):
                assert ad.cadastrar(Intencao(), "Laticínios Gêmeos").ok
            s = app.area_cadastros.fornecedores
            s.carregar()
            gemeos = [i for i in s.itens if i.nome == "Laticínios Gêmeos"]
            assert len(gemeos) == 2 and gemeos[0].titulo != gemeos[1].titulo
            textos = []
            for item in gemeos:
                s.selecao.value = item.id
                await s.selecionou(None)
                assert s.selecionado.value == f"Selecionado: {item.titulo} · {item.situacao}"
                assert s._item_selecionado().id == item.id                      # o texto continua ligado à entidade escolhida
                textos.append(s.selecionado.value)
            assert textos[0] != textos[1]
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_selecionado_de_funcionarios_homonimos_mostra_a_numeracao_e_o_id_certo(tmp_path):
    from casa_v2.tela_funcionarios import titulo_funcionario

    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            ad = AdaptadorFuncionarios(repo)
            for _ in range(2):
                assert ad.cadastrar(Intencao(), "Maria Souza").ok
            f = app.funcionarios
            f.carregar()
            marias = [i for i in f.itens if i.nome == "Maria Souza"]
            assert len(marias) == 2
            textos = []
            for item in marias:
                f.selecao.value = item.id
                await f.selecionar(None)
                assert f.selecionado.value == f"Selecionado: {titulo_funcionario(item)} · {item.situacao}"
                assert next(i for i in f.itens if i.id == f.selecao.value).id == item.id
                textos.append(f.selecionado.value)
            assert textos[0] != textos[1]
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_selecionado_sem_homonimo_continua_igual(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            assert AdaptadorCatalogo(repo, "fornecedor").cadastrar(Intencao(), "Único Ltda").ok
            s = app.area_cadastros.fornecedores
            s.carregar()
            item = next(i for i in s.itens if i.nome == "Único Ltda")
            s.selecao.value = item.id
            await s.selecionou(None)
            assert s.selecionado.value == "Selecionado: Único Ltda · Ativo"
        finally:
            repo.fechar()
    asyncio.run(fluxo())
