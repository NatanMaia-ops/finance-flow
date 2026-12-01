from datetime import date

from casa_v2.interface import tema, tokens
from casa_v2.navegacao import AplicacaoCasaDoLeite
from tests.apoio import demo_consultas_financeiras as demo
from tests.test_tela_financeiro import Pagina


def test_inicio_destaca_saldo_real_e_cartoes_individuais(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: date(2026, 10, 13))
        app.montar()
        financeiro = app.financeiro
        consolidado = financeiro.cartoes_posicao[0]
        assert consolidado.bgcolor == tema.MARROM
        assert consolidado.content.controls[0].color == tema.DOURADO
        assert consolidado.content.controls[1].size == tokens.TAM_SALDO_CONSOLIDADO
        assert consolidado.content.controls[1].color == tema.BRANCO
        for cartao in financeiro.cartoes_contas:
            assert any(getattr(c, 'size', None) == tokens.TAM_SALDO_INDIVIDUAL for c in cartao.content.controls)
            assert cartao.border is not None
    finally:
        repo.fechar()


def test_inicio_posiciona_consultas_antes_dos_atalhos(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: date(2026, 10, 13))
        app.montar()
        controles = app.container_financeiro.content.controls
        assert controles.index(app.financeiro.barra_referencia) < controles.index(app.financeiro.secoes[1])
        assert controles.index(app.financeiro.secoes[1]) < controles.index(app.painel_inicio.atalhos)
        assert not app.financeiro.aviso_escopo.visible
    finally:
        repo.fechar()


def test_cartoes_identificam_tipo_e_situacao_real():
    from dataclasses import replace
    import flet as ft
    from casa_v2.interface.consultas import PosicaoContaVisao
    from casa_v2.tela_financeiro import _cartao_conta
    conta = PosicaoContaVisao('1', 'Conta longa', 'banco', 'Ativa', True, 'R$ 0,00', 0,
                             'R$ 0,00', 0, 'R$ 0,00', 0, '', False)
    banco = _cartao_conta(conta)
    caixa = _cartao_conta(replace(conta, natureza_conta='caixa', ativo=False, situacao_cadastro='Inativa'))
    assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.ACCOUNT_BALANCE for c in banco.content.controls[1].controls)
    assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.POINT_OF_SALE for c in caixa.content.controls[1].controls)
    assert any('Ativa' in getattr(c, 'value', '') for c in banco.content.controls[1].controls)
    assert any('inativa' in getattr(c, 'value', '').lower() for c in caixa.content.controls[1].controls)



def test_preparo_apresenta_tres_etapas_com_estado_atual(tmp_path):
    from tests.test_inicio_interface import _app, _definir_inicio
    repo, _, app = _app(tmp_path)
    try:
        painel = app.painel_inicio
        assert len(painel.passos.controls) == 3
        assert [c.data for c in painel.passos.controls] == ['pendente', 'pendente', 'pendente']
        _definir_inicio(repo)
        painel.carregar()
        assert [c.data for c in painel.passos.controls] == ['concluido', 'pendente', 'pendente']
    finally:
        repo.fechar()


def test_primeiro_acesso_apresenta_boas_vindas_e_marca(tmp_path):
    from casa_v2.inicializacao import resolver_caminhos
    from casa_v2.main import Inicializador
    from tests.test_inicializacao import _pagina, _textos_visiveis
    pagina = _pagina()
    caminhos = resolver_caminhos(base=tmp_path / 'novo')
    Inicializador(pagina, caminhos).iniciar()
    textos = _textos_visiveis(pagina.controls[0])
    assert 'Casa do Leite' in textos
    assert 'Boas-vindas' in textos
    assert any(str(caminhos.banco) in t for t in textos)
    assert not caminhos.banco.exists()


def test_menu_lateral_identifica_grupos_e_preserva_botoes():
    import flet as ft
    from casa_v2.navegacao import EstruturaNavegacao, ITENS_PRINCIPAIS
    estrutura = EstruturaNavegacao(Pagina())
    filhos = estrutura.sidebar.content.controls
    textos = [c.value for c in filhos if isinstance(c, ft.Text)]
    assert 'OPERAÇÃO' in textos and 'ADMINISTRAÇÃO' in textos
    assert all(estrutura.botoes_laterais[i.chave].height >= 44 for i in ITENS_PRINCIPAIS)


def test_atalhos_tem_icones_e_destinos_existentes(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: date(2026, 10, 13))
        app.montar()
        painel = app.painel_inicio
        for botao in (painel.btn_entrada, painel.btn_obrigacao, painel.btn_pendencias, painel.btn_cadastros):
            assert botao.icon is not None and callable(botao.on_click)
    finally:
        repo.fechar()


def test_menu_compacto_distribui_cinco_botoes_em_uma_linha():
    import flet as ft
    from casa_v2.navegacao import EstruturaNavegacao
    estrutura = EstruturaNavegacao(Pagina(width=640))
    linha = estrutura.barra_compacta.content.controls[1]
    assert not linha.wrap and len(linha.controls) == 5
    assert all(b.expand == 1 and isinstance(b.content, ft.Column) for b in linha.controls)
    assert all(isinstance(b.content.controls[0], ft.Icon) for b in linha.controls)


def test_inicio_tem_cabecalho_compacto_sem_repetir_descricao(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: date(2026, 10, 13))
        app.montar()
        assert app.financeiro.descricao_secao.visible is False
    finally:
        repo.fechar()


def test_saldo_consolidado_ocupa_linha_exclusiva(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: date(2026, 10, 13))
        app.montar()
        linhas = app.financeiro.cards_consolidados.controls
        assert linhas[0].controls == [app.financeiro.cartoes_posicao[0]]
        assert sum(len(l.controls) for l in linhas[1:]) == 3
    finally:
        repo.fechar()


def test_linha_de_cartao_unico_nao_estica_altura_sem_limite():
    import flet as ft
    from casa_v2.tela_financeiro import _grade_de_cartoes
    linha = _grade_de_cartoes([ft.Container()], 1280, 1)[0]
    assert linha.vertical_alignment != ft.CrossAxisAlignment.STRETCH


def test_preparo_pendente_precede_posicao_e_etapas_ocupam_largura(tmp_path):
    from tests.test_inicio_interface import _app
    repo, _, app = _app(tmp_path)
    try:
        fin, inicio = app.financeiro, app.painel_inicio
        controles = app.container_financeiro.content.controls
        assert controles.index(inicio.conteudo) < controles.index(fin.secoes[1])
        assert controles.index(inicio.atalhos) > controles.index(fin.secoes[1])
        assert inicio.passos.horizontal_alignment.value == 'stretch'
        assert inicio.progresso.value == '0 de 3 etapas concluídas'
    finally:
        repo.fechar()
