"""M4.2-D4: remodelagem de Cadastros (Rural Premium). Dados sintéticos; nenhum teste abre janela.

Cobre o que a D4 muda na apresentação (sub-abas com ícone, linha de listagem com selo de situação, estado vazio, formulário de conta
em duas colunas, homônimos na listagem de funcionários) e confere que os contratos da M3 continuam valendo: o que a tela mostra é
sempre conferido também pelos adaptadores/serviços.
"""
import asyncio

import flet as ft

from casa_v2.componentes import linha_cadastro
from casa_v2.inicializacao import caminhos_em, criar_banco_novo
from casa_v2.interface import tema
from casa_v2.interface.adaptadores import AdaptadorFuncionarios
from casa_v2.interface.cadastros import AdaptadorCatalogo
from casa_v2.interface.submissao import Intencao
from casa_v2.navegacao import AplicacaoCasaDoLeite, MODULO_CADASTROS
from casa_v2.tela_funcionarios import titulo_funcionario
from casa_v2.tela_cadastros import COL_DUAS, ICONES_CADASTROS, SECOES_CADASTROS
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_cadastros_interface import HOJE, _app
from tests.test_tela_financeiro import Pagina


def _app_vazio(tmp_path, largura=1280):
    repo = criar_banco_novo(caminhos_em(tmp_path / "vazio"), confirmado=True)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _selos(ctl):
    """Textos dos selos (Container com Row de Icon + Text) dentro de um controle, na ordem."""
    return [next(t.value for t in x.content.controls if isinstance(t, ft.Text))
            for x in _percorrer(ctl) if isinstance(x, ft.Container) and isinstance(x.content, ft.Row)
            and any(isinstance(c, ft.Icon) for c in x.content.controls)]


# --------------------------------------------------------------------------------------------- faixa de sub-abas
def test_faixa_de_sub_abas_tem_os_cinco_cadastros_com_texto_icone_e_uma_so_selecionada(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        area = app.area_cadastros
        assert [b.content for b in area.botoes] == list(SECOES_CADASTROS) == [
            "Funcionários", "Fornecedores", "Categorias", "Contas financeiras", "Meios de pagamento"]
        assert [b.icon for b in area.botoes] == list(ICONES_CADASTROS) and len(set(ICONES_CADASTROS)) == 5
        for n in range(5):
            area.mostrar(n)
            assert [b.bgcolor for b in area.botoes].count(tema.DOURADO) == 1 and area.botoes[n].bgcolor == tema.DOURADO
            assert [s.visible for s in area.secoes] == [i == n for i in range(5)]
    finally:
        repo.fechar()


def test_cada_sub_aba_abre_pelo_clique_e_atualiza_a_lista_da_secao(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            area = app.area_cadastros
            for n in range(5):
                await area.botoes[n].on_click(None)
                assert area.indice == n and area.secoes[n].visible
        finally:
            repo.fechar()
    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- linha de listagem
def test_linha_ativa_e_inativa_dizem_a_situacao_por_texto_e_icone_e_a_inativa_continua_legivel():
    ativa = linha_cadastro("Fazenda Bela Vista", "Ativo", True, detalhe="Leite cru")
    inativa = linha_cadastro("Fazenda Antiga", "Inativo", False)
    assert _selos(ativa) == ["Ativo"] and _selos(inativa) == ["Inativo"]
    sel = lambda lin: next(x for x in _percorrer(lin) if isinstance(x, ft.Container) and isinstance(x.content, ft.Row)
                           and any(isinstance(c, ft.Icon) for c in x.content.controls))
    assert sel(ativa).bgcolor == tema.SUPERFICIE_SUCESSO and sel(inativa).bgcolor == tema.HOVER
    titulo = lambda lin: next(x for x in _percorrer(lin) if isinstance(x, ft.Text))
    assert titulo(ativa).color == tema.TEXTO and titulo(inativa).color == tema.SECUNDARIO         # neutra, mas legível
    assert "Leite cru" in _textos_visiveis(ativa)


def test_linha_selecionada_ganha_selo_texto_e_destaque_sem_depender_so_da_cor():
    normal, escolhida = linha_cadastro("A", "Ativo", True), linha_cadastro("A", "Ativo", True, selecionado=True)
    assert _selos(normal) == ["Ativo"] and _selos(escolhida) == ["Selecionado", "Ativo"]
    assert normal.bgcolor == tema.SUPERFICIE and escolhida.bgcolor == tema.HOVER


# --------------------------------------------------------------------------------------------- listagens reais
def test_listas_dos_catalogos_mostram_situacao_e_distinguem_homonimos(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            ad = AdaptadorCatalogo(repo, "fornecedor")
            for _ in range(2):
                assert ad.cadastrar(Intencao(), "Laticínios Gêmeos").ok
            forn = app.area_cadastros.fornecedores
            forn.carregar()
            ids = [i.id for i in forn.itens if i.nome == "Laticínios Gêmeos"]
            assert len(ids) == 2
            titulos = [i.titulo for i in forn.itens if i.nome == "Laticínios Gêmeos"]
            assert len(set(titulos)) == 2                                                  # numerados pelo serviço
            textos = _textos_visiveis(forn.lista)
            assert all(t in textos for t in titulos)
            # inativa um: o selo muda para Inativo e só aparece o botão Ativar para ele
            forn.selecao.value = ids[0]
            await forn.selecionou(None)
            assert forn.btn_inativar.visible and not forn.btn_ativar.visible
            await forn.inativar(None)
            assert [i.ativo for i in forn.itens if i.id == ids[0]] == [False]
            assert "Inativo" in _selos(forn.lista) and "Selecionado" in _selos(forn.lista)
            assert forn.btn_ativar.visible and not forn.btn_inativar.visible
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_lista_de_funcionarios_usa_o_rotulo_desambiguado_e_o_mesmo_selo_de_situacao(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            ad = AdaptadorFuncionarios(repo)
            for _ in range(2):
                assert ad.cadastrar(Intencao(), "Maria Souza").ok
            f = app.funcionarios
            f.carregar()
            titulos = [titulo_funcionario(i) for i in f.itens if i.nome == "Maria Souza"]
            assert len(titulos) == 2 and len(set(titulos)) == 2 and all(t.startswith("Maria Souza") for t in titulos)
            assert not any("Ativo" in t or "·" in t for t in titulos)                  # a situação fica só no selo
            textos = _textos_visiveis(f.lista)
            assert all(t in textos for t in titulos)
            assert set(_selos(f.lista)) <= {"Ativo", "Inativo", "Selecionado"} and len(_selos(f.lista)) == len(f.itens)
            f.selecao.value = f.itens[0].id
            await f.selecionar(None)
            assert _selos(f.lista).count("Selecionado") == 1 and "Selecionado:" in f.selecionado.value
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_estados_vazios_convidam_a_primeira_acao_e_nao_deixam_a_lista_sem_conteudo(tmp_path):
    repo, pagina, app = _app_vazio(tmp_path)
    try:
        a = app.area_cadastros
        a.carregar()
        app.funcionarios.carregar()
        assert "Cadastre o primeiro funcionário para começar." in _textos_visiveis(app.funcionarios.lista)
        assert "Nenhum fornecedor cadastrado. Use \"Novo fornecedor\" para cadastrar o primeiro." in _textos_visiveis(a.fornecedores.lista)
        assert "Nenhum categoria cadastrado. Use \"Novo categoria\" para cadastrar o primeiro." in _textos_visiveis(a.categorias.lista)
        assert "Nenhuma conta aberta. Use \"Nova conta\" para abrir a primeira." in _textos_visiveis(a.contas.lista)
        assert "Nenhum meio de pagamento cadastrado." in _textos_visiveis(a.meios.lista)
        assert not a.meios.btn.disabled and "Faltam no catálogo padrão" in a.meios.faltam.value     # configuração inicial preservada
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- contas e meios
def test_formulario_de_abertura_de_conta_fica_em_duas_colunas_na_ordem_de_foco_do_formulario(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        c = app.area_cadastros.contas
        app.area_cadastros.mostrar(3)                                                       # seção invisível não é percorrida
        c.modo = "novo"                                                                     # FIN-02: formulário recolhido até "Nova conta"
        c._aplicar_modo()
        linha = next(x for x in _percorrer(app.area_cadastros.secoes[3]) if isinstance(x, ft.ResponsiveRow)
                     and any(y is c.nome for y in x.controls))
        campos = [next((y for y in _percorrer(ctl) if y in (c.nome, c.tipo, c.saldo, c.data)), None) for ctl in linha.controls]
        assert campos == [c.nome, c.tipo, c.saldo, c.data]                                  # Tab percorre nesta ordem
        assert all(x.col == COL_DUAS for x in (c.nome, c.saldo, c.data)) and COL_DUAS == {"xs": 12, "md": 6}
        assert c.tipo.editable is True and c.selecao.editable is True                       # DT-01: dropdowns editáveis preservados
        assert [o.key for o in c.tipo.options] == ["caixa", "banco"]
    finally:
        repo.fechar()


def test_lista_de_contas_mostra_tipo_saldo_inicial_e_data_de_abertura_como_detalhe(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        c = app.area_cadastros.contas
        c.carregar()
        textos = _textos_visiveis(c.lista)
        for i in c.itens:
            assert i.titulo in textos and f"{i.tipo} · saldo inicial {i.saldo_inicial} · aberta em {i.data_abertura}" in textos
    finally:
        repo.fechar()


def test_lista_de_meios_mostra_natureza_e_tipo_e_so_oferece_a_inicializacao_do_que_falta(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        m = app.area_cadastros.meios
        m.carregar()
        assert len(m.lista.controls) == len(m.adaptador.listar().itens)
        assert all(" · " in t for t in _textos_visiveis(m.lista) if "·" in t)
        assert len(_selos(m.lista)) == len(m.lista.controls)
        assert not [c for c in _percorrer(app.area_cadastros.secoes[4]) if isinstance(c, ft.Button) and c.content != m.btn.content]
    finally:
        repo.fechar()


def test_aba_continua_a_ser_botao_nativo_com_texto_como_rotulo():
    from casa_v2.componentes import aba
    b = aba("Teste", None, True, icone=ft.Icons.LABEL)
    assert isinstance(b, ft.Button) and b.content == "Teste" and b.icon == ft.Icons.LABEL and b.bgcolor == tema.DOURADO
    assert aba("Sem", None).icon is None


def test_cadastros_continuam_acessiveis_pela_navegacao_principal(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            assert app.container_funcionarios.visible and pagina.title == "Casa do Leite · Cadastros"
            assert app.funcionarios.titulo_secao.value == "Cadastro de funcionários"
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_dt01_lista_de_contas_so_marca_selecionado_enquanto_o_texto_exibido_e_o_da_escolha(tmp_path):
    from tests.test_cadastros_interface import _digitar, _escolher

    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            c.carregar()
            a, b = c.itens[0], c.itens[1]
            rotulo = {o.key: o.text for o in c.selecao.options}
            _escolher(c.selecao, a.id)
            await c.selecionou(None)
            assert _selos(c.lista).count("Selecionado") == 1 and f"Selecionado: {a.nome}" in c.selecionado.value
            _digitar(c.selecao, rotulo[b.id])                      # texto de outra conta, sem confirmar a escolha
            await c.selecao_texto_mudou(None)
            assert c.selecao.value == a.id                         # o value antigo continua no controle...
            assert "Selecionado" not in _selos(c.lista)            # ...mas já não vale: a lista não marca ninguém
            assert c.selecionado.value == "Nenhum item selecionado" and not c.btn_ativar.visible and not c.btn_inativar.visible
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_titulo_do_funcionario_tira_a_situacao_do_rotulo_e_cai_no_rotulo_inteiro_fora_do_formato():
    from types import SimpleNamespace as N
    assert titulo_funcionario(N(nome="Ana", situacao="Ativo", rotulo="Ana · Ativo")) == "Ana"
    assert titulo_funcionario(N(nome="Ana", situacao="Inativo", rotulo="Ana · Inativo (2)")) == "Ana (2)"
    assert titulo_funcionario(N(nome="Ana", situacao="Ativo", rotulo="Ana (outro formato)")) == "Ana (outro formato)"
