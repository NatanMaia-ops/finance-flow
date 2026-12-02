"""DEV-01C2, correções pós-homologação visual (P1 a P5 e preservação de navegação).

Comportamento observável, sem pixels: textos visíveis na árvore de controles, valores dos campos, larguras estimadas por
breakpoint do ``ResponsiveRow`` e estrutura dos grupos de cartões. A confirmação em pixels é a homologação visual.
"""
import asyncio
from datetime import date

import flet as ft

from casa_v2.interface import tema
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.fluxos import FluxoPagamento
from casa_v2.navegacao import (
    AplicacaoCasaDoLeite,
    LARGURA_COMPACTA,
    LARGURA_MENU,
    MODULO_FUNCIONARIOS,
    MODULO_INICIO,
    MODULO_MOVIMENTACOES,
    MODULO_PENDENCIAS,
)
from casa_v2.tela_financeiro import TelaFinanceiro
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g

HOJE = date(2026, 10, 13)
BREAKPOINTS = (("xs", 0), ("sm", 576), ("md", 768), ("lg", 992), ("xl", 1200), ("xxl", 1400))
# Larguras medidas nas capturas da homologação de 29/11/2026 (fonte de 16 px): 35 caracteres de dropdown ocuparam 255 px
# (7,3 px por caractere) e 31 caracteres de rótulo de campo ocuparam 249 px (8,0 px por caractere).
PX_CARACTERE_DROPDOWN = 7.4
PX_CARACTERE_CAMPO = 8.0
FOLGA_DROPDOWN = 56   # padding horizontal + seta
FOLGA_CAMPO = 32      # padding horizontal


class Pagina:
    def __init__(self, width=1280):
        self.controls = []
        self.width = width
        self.on_resize = None
        self.title = ""

    def add(self, controle):
        self.controls.append(controle)

    def update(self):
        pass


class _Resize:
    def __init__(self, width):
        self.width = width


def _percorrer(controle):
    """Controles visíveis, em profundidade (um filho invisível exclui toda a sua subárvore)."""
    if getattr(controle, "visible", True) is False:
        return
    yield controle
    filhos = list(getattr(controle, "controls", None) or [])
    conteudo = getattr(controle, "content", None)
    if conteudo is not None and not isinstance(conteudo, str):
        filhos.append(conteudo)
    for filho in filhos:
        yield from _percorrer(filho)


def _textos_visiveis(raiz) -> list[str]:
    return [c.value for c in _percorrer(raiz) if isinstance(c, ft.Text) and c.value]


def _col_em(controle, largura: int) -> float:
    col = getattr(controle, "col", None)
    if col is None:
        return 12
    if isinstance(col, (int, float)):
        return col
    escolhido = 12
    for nome, minimo in BREAKPOINTS:
        if largura >= minimo and nome in col:
            escolhido = col[nome]
    return escolhido


def _largura_conteudo(largura: int, preenchimento_painel: int) -> float:
    if largura < LARGURA_COMPACTA:
        area = largura - 28
    else:
        area = min(largura - LARGURA_MENU, 1200) - 48
    return area - preenchimento_painel


def _largura_estimada(controle, largura: int, preenchimento_painel: int) -> float:
    return _largura_conteudo(largura, preenchimento_painel) * _col_em(controle, largura) / 12 - 12


def _largura_necessaria(controle) -> float:
    if isinstance(controle, ft.Dropdown):
        maior = max(len(o.text) for o in controle.options)
        return maior * PX_CARACTERE_DROPDOWN + FOLGA_DROPDOWN
    return len(controle.label) * PX_CARACTERE_CAMPO + FOLGA_CAMPO


def _todos(controle):
    """Todos os controles da árvore, visíveis ou não."""
    yield controle
    filhos = list(getattr(controle, "controls", None) or [])
    conteudo = getattr(controle, "content", None)
    if conteudo is not None and not isinstance(conteudo, str):
        filhos.append(conteudo)
    for filho in filhos:
        yield from _todos(filho)


def _controle_com_col(raiz, campo):
    """Quem carrega o ``col`` do campo na grade: o próprio campo, ou o Row que envolve um Dropdown."""
    if not isinstance(campo, ft.Dropdown):
        return campo
    assert campo.expand is True, campo.label       # sem expand o campo encolhe ao texto do menu e corta o valor
    envoltorios = [c for c in _todos(raiz) if isinstance(c, ft.Row) and len(c.controls) == 1 and c.controls[0] is campo]
    assert len(envoltorios) == 1, campo.label
    return envoltorios[0]


def _montar_fin(tmp_path, largura=1280):
    repo = demo.preparar_repositorio_demo(tmp_path)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


# --------------------------------------------------------------------------------------------- P1
def test_p1_filtros_e_referencia_mantem_o_texto_completo_em_todos_os_breakpoints(tmp_path):
    repo, pagina, app = _montar_fin(tmp_path)
    try:
        fin = app.financeiro
        raiz = pagina.controls[0]
        campos_painel = [
            fin.filtro_janela, fin.filtro_situacao, fin.filtro_fornecedor, fin.filtro_venc_inicio, fin.filtro_venc_fim,
            fin.filtro_tipo_beneficiario, fin.filtro_beneficiario, fin.filtro_conta_historico,
            fin.filtro_hist_inicio, fin.filtro_hist_fim,
        ]
        assert len(fin.filtro_fornecedor.options) > 1 and len(fin.filtro_beneficiario.options) > 1
        for largura in (576, 640, 700, 759, 760, 768, 800, 900, 991, 992, 1100, 1280, 1920):
            for campo in campos_painel:
                dona_do_col = _controle_com_col(raiz, campo)
                assert _largura_estimada(dona_do_col, largura, 36) >= _largura_necessaria(campo), (campo.label, largura)
            assert _largura_estimada(fin.referencia, largura, 28) >= _largura_necessaria(fin.referencia), largura
    finally:
        repo.fechar()


def test_p1_rotulos_dos_filtros_continuam_completos_sem_abreviacao(tmp_path):
    repo, _, app = _montar_fin(tmp_path)
    try:
        fin = app.financeiro
        textos = {o.text for o in fin.filtro_situacao.options} | {o.text for o in fin.filtro_janela.options}
        assert "Todas as situações" in textos and "Próximos 30 dias" in textos
        assert fin.filtro_fornecedor.options[0].text == "Todos os fornecedores"
        assert fin.filtro_beneficiario.options[0].text == "Todos os beneficiários"
        assert fin.filtro_conta_historico.options[0].text == "Todas as contas"
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- P3
def _contar(raiz, trecho: str) -> int:
    return sum(trecho in t for t in _textos_visiveis(raiz))


def test_p3_periodo_invalido_em_pendencias_aparece_uma_unica_vez_e_remove_resultados(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin.filtro_venc_inicio.value = "25/10/2026"
            fin.filtro_venc_fim.value = "05/10/2026"
            await fin.aplicar_filtros_pendencias(None)
            assert _contar(pagina.controls[0], "posterior à data final") == 1
            assert fin.resumo_pendencias.controls == []
            assert fin.erros_secao[0] and "posterior" in fin.erros_secao[0]
            assert len(fin.lista_pendencias.controls) == 1
            cartao = fin.lista_pendencias.controls[0]
            assert isinstance(cartao, ft.ResponsiveRow) and _col_em(cartao.controls[0], 700) == 12
            await fin.limpar_filtros_pendencias(None)
            assert _contar(pagina.controls[0], "posterior à data final") == 0
            assert len(fin.lista_pendencias.controls) == 8
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p3_erro_de_posicao_e_de_historico_tambem_aparecem_uma_unica_vez(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path)
        try:
            fin = app.financeiro
            fin.referencia.value = "31/02/2026"
            await fin.aplicar_referencia(None)
            await fin.navegar(1)(None)
            assert _contar(pagina.controls[0], "inexistente") == 1
            assert fin.cards_consolidados.controls == [] and fin.cartoes_posicao == []
            await fin.usar_data_atual(None)
            assert _contar(pagina.controls[0], "inexistente") == 0 and len(fin.cartoes_posicao) == 4

            await fin.navegar(2)(None)
            fin.filtro_hist_inicio.value = "31/02/2026"
            await fin.aplicar_filtros_historico(None)
            assert _contar(pagina.controls[0], "inexistente") == 1
            assert len(fin.lista_historico.controls) == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p3_erro_de_uma_secao_nao_aparece_em_outra_e_sobrevive_a_navegacao(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path)
        try:
            fin = app.financeiro
            fin.filtro_venc_inicio.value = "25/10/2026"
            fin.filtro_venc_fim.value = "05/10/2026"
            await fin.aplicar_filtros_pendencias(None)
            await fin.navegar(2)(None)
            assert _contar(pagina.controls[0], "posterior à data final") == 0
            assert len(fin.lista_historico.controls) == 7 and fin.erros_secao[2] is None
            await fin.navegar(0)(None)
            assert _contar(pagina.controls[0], "posterior à data final") == 1 and fin.erros_secao[0]
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- P4
def test_p4_faixa_compacta_acompanha_a_largura_da_janela(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path, largura=1280)
        try:
            est = app.estrutura
            raiz = pagina.controls[0]
            await pagina.on_resize(_Resize(700))
            assert est.barra_compacta.visible and not est.sidebar.visible
            assert est.barra_compacta in raiz.controls
            # a faixa recebe a largura toda do pai (sem largura própria fixa) e não rola na horizontal
            assert raiz.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
            assert est.barra_compacta.width is None and est.barra_compacta.expand in (None, False)
            assert not raiz.scroll
            # os botões continuam acionáveis
            await est.botoes_compactos[MODULO_FUNCIONARIOS].on_click(None)
            assert app.modulo_atual == MODULO_FUNCIONARIOS
            await est.botoes_compactos[MODULO_PENDENCIAS].on_click(None)
            assert app.modulo_atual == MODULO_PENDENCIAS
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- P5
TITULOS_POSICAO = [
    "Saldo real consolidado",
    "Total de cheques a compensar",
    "Total de pendências de fornecedores",
    "Disponível operacional (consolidado)",
]


def _linhas_de_cartoes(holder) -> list[list]:
    linhas = []
    for linha in holder.controls:
        assert isinstance(linha, ft.Row)
        linhas.append([c for c in linha.controls if getattr(c, "data", None) != "preenchimento"])
    return linhas


def _titulo(cartao) -> str:
    return cartao.content.controls[0].value


def test_p5_cartoes_da_posicao_igualam_altura_sem_altura_fixa_em_cada_largura(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path, largura=1366)
        try:
            fin = app.financeiro
            await fin.navegar(1)(None)
            esperado = {1366: [1, 3], 900: [1, 3], 500: [1, 1, 1, 1]}
            for largura, formato in esperado.items():
                await pagina.on_resize(_Resize(largura))
                linhas = _linhas_de_cartoes(fin.cards_consolidados)
                assert [len(x) for x in linhas] == formato, largura
                assert [_titulo(c) for x in linhas for c in x] == TITULOS_POSICAO
                for original, linha in zip(linhas, fin.cards_consolidados.controls):
                    if len(original) > 1:
                        assert linha.intrinsic_height is True
                        assert linha.vertical_alignment == ft.CrossAxisAlignment.STRETCH
                    for cartao in original:
                        assert cartao.expand == 1
                        assert cartao.height is None and cartao.width is None
            # cartões de conta: mesma regra (sem altura fixa, esticados na linha), com até 3 por linha
            por_linha_contas = {1366: [2], 900: [2], 500: [1, 1]}
            for largura, formato in por_linha_contas.items():
                await pagina.on_resize(_Resize(largura))
                linhas = _linhas_de_cartoes(fin.lista_contas_posicao)
                assert [len(x) for x in linhas] == formato, largura
                for original, linha in zip(linhas, fin.lista_contas_posicao.controls):
                    if len(linha.controls) > 1:
                        assert linha.intrinsic_height is True and linha.vertical_alignment == ft.CrossAxisAlignment.STRETCH
                    for cartao in original:
                        assert cartao.expand == 1 and cartao.height is None and cartao.width is None
            valores = [c.content.controls[1].value for c in fin.cartoes_posicao]
            assert valores == ["R$ 22.230,00", "R$ 2.600,00", "R$ 8.600,00", "R$ 11.030,00"]
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p5_cartoes_do_resumo_de_pendencias_seguem_a_mesma_regra(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path, largura=1366)
        try:
            fin = app.financeiro
            # D5 (UX-04): larga, os três lado a lado; abaixo de 1100 px o total em linha própria e os outros dois em duas colunas
            # (uma coluna abaixo de 576 px). A ordem dos cartões e os valores não mudam.
            for largura, formato in {1366: [3], 700: [1, 2], 500: [1, 1, 1]}.items():
                await pagina.on_resize(_Resize(largura))
                linhas = _linhas_de_cartoes(fin.resumo_pendencias)
                assert [len(x) for x in linhas] == formato, largura
                if largura < 1100:
                    assert linhas[0][0] is fin.cartoes_resumo_pendencias[2]           # o total, em destaque, sozinho no topo
            assert [c.content.controls[1].value for c in fin.cartoes_resumo_pendencias] == [
                "8 registro(s)", "R$ 8.600,00", "R$ 8.600,00"]
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- P2
def _preencher_pagamento(tela, valor="130,00", data="13/10/2026", obs="Diária sintética"):
    tela.conta.value = g.uid("conta0")
    tela.meio.value = g.uid("pix")
    tela.categoria.value = g.uid("cat2")
    tela.data_pag.value = data
    tela.valor.value = valor
    tela.obs.value = obs


def _campos_vazios(tela) -> bool:
    return (tela.conta.value is None and tela.meio.value is None and tela.categoria.value is None
            and tela.data_pag.value == "" and tela.valor.value == "" and tela.obs.value == "")


async def _selecionar_ativo(app, tela):
    await app.selecionar_modulo(MODULO_FUNCIONARIOS)
    ativo = next(i.id for i in tela.itens if i.nome == "Funcionário Sintético Ativo")
    tela.selecao.value = ativo
    await tela.selecionar(None)


def test_p2_sucesso_limpa_campos_e_previa_mantem_mensagem_e_exige_nova_previa(tmp_path):
    async def fluxo():
        repo, _, app = _montar_fin(tmp_path)
        try:
            tela = app.funcionarios
            await _selecionar_ativo(app, tela)
            _preencher_pagamento(tela)
            await tela.gerar_pagamento(None)
            assert tela.pagamento.tem_previa and not tela.btn_confirmar_pagamento.disabled
            antes = len(repo.carregar().ledger.pagamentos)
            await tela.confirmar_pagamento(None)
            assert len(repo.carregar().ledger.pagamentos) == antes + 1

            assert _campos_vazios(tela)
            assert not tela.pagamento.tem_previa and tela.pagamento.resumo is None
            assert tela.btn_confirmar_pagamento.disabled
            assert "Preencha os dados" in tela.previa_pag.value
            assert tela.saldo_negativo.value is False and not tela.saldo_negativo.visible
            assert "registrado" in tela.status.value and tela.status.color == tema.SUCESSO
            assert tela.selecao.value is not None

            # a prévia anterior não pode ser reutilizada
            await tela.confirmar_pagamento(None)
            assert len(repo.carregar().ledger.pagamentos) == antes + 1
            await tela.gerar_pagamento(None)
            assert not tela.pagamento.tem_previa and tela.btn_confirmar_pagamento.disabled
            assert len(repo.carregar().ledger.pagamentos) == antes + 1

            # novo pagamento exige novo preenchimento e nova prévia, e é registrado como operação distinta
            _preencher_pagamento(tela, valor="10,00")
            await tela.gerar_pagamento(None)
            await tela.confirmar_pagamento(None)
            assert len(repo.carregar().ledger.pagamentos) == antes + 2
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p2_mensagem_de_sucesso_some_ao_iniciar_novo_preenchimento(tmp_path):
    async def fluxo():
        repo, _, app = _montar_fin(tmp_path)
        try:
            tela = app.funcionarios
            await _selecionar_ativo(app, tela)
            _preencher_pagamento(tela)
            await tela.gerar_pagamento(None)
            await tela.confirmar_pagamento(None)
            assert "registrado" in tela.status.value
            tela.valor.value = "5,00"
            await tela.mudar_pagamento(None)
            assert tela.status.value == ""
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p2_falhas_nao_apagam_o_que_o_usuario_digitou(tmp_path):
    async def fluxo():
        repo, _, app = _montar_fin(tmp_path)
        try:
            tela = app.funcionarios
            await _selecionar_ativo(app, tela)
            antes = len(repo.carregar().ledger.pagamentos)

            # 1. data futura: a prévia é recusada
            _preencher_pagamento(tela, data="14/10/2026")
            await tela.gerar_pagamento(None)
            assert "futura" in tela.status.value and not tela.pagamento.tem_previa
            assert tela.data_pag.value == "14/10/2026" and tela.valor.value == "130,00"
            assert tela.conta.value == g.uid("conta0") and tela.obs.value == "Diária sintética"

            # 2. confirmar sem prévia: recusado, campos intactos
            tela.data_pag.value = "13/10/2026"
            await tela.confirmar_pagamento(None)
            assert "prévia" in tela.status.value
            assert tela.valor.value == "130,00" and tela.meio.value == g.uid("pix")

            # 3. prévia obsoleta (outro pagamento gravou antes): recusa, nova prévia exigida, campos intactos
            await tela.gerar_pagamento(None)
            assert tela.pagamento.tem_previa
            outro = FluxoPagamento(repo, hoje=lambda: HOJE)
            outro.solicitar_previa(funcionario_id=tela.selecao.value, conta_id=g.uid("conta0"), meio_id=g.uid("pix"),
                                   categoria_id=g.uid("cat2"), data="13/10/2026", valor="1,00")
            assert outro.confirmar().ok
            gravados = len(repo.carregar().ledger.pagamentos)
            assert gravados == antes + 1
            await tela.confirmar_pagamento(None)
            assert not tela.status.color == tema.SUCESSO
            assert len(repo.carregar().ledger.pagamentos) == gravados
            assert not tela.pagamento.tem_previa and tela.btn_confirmar_pagamento.disabled
            assert tela.valor.value == "130,00" and tela.data_pag.value == "13/10/2026"
            assert tela.conta.value == g.uid("conta0") and tela.categoria.value == g.uid("cat2")
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- navegação
def test_historico_preserva_filtros_e_reflete_operacao_feita_em_funcionarios(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path)
        try:
            fin, tela = app.financeiro, app.funcionarios
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            fin.filtro_tipo_beneficiario.value = "funcionario"
            await fin.mudar_tipo_beneficiario(None)
            assert len(fin.lista_historico.controls) == 2
            # erro em Pendências antes de sair: não pode contaminar o Histórico ao voltar
            fin.filtro_venc_inicio.value = "25/10/2026"
            fin.filtro_venc_fim.value = "05/10/2026"
            await fin.aplicar_filtros_pendencias(None)

            await _selecionar_ativo(app, tela)
            _preencher_pagamento(tela)
            await tela.gerar_pagamento(None)
            await tela.confirmar_pagamento(None)
            assert "registrado" in tela.status.value

            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.indice_secao == 2 and fin.secoes[2].visible
            assert fin.filtro_tipo_beneficiario.value == "funcionario"
            assert all("Funcionário:" in o.text for o in fin.filtro_beneficiario.options[1:])
            assert len(fin.lista_historico.controls) == 3
            assert fin.resumo_historico.value.startswith("3 pagamento")
            assert fin.erros_secao[2] is None and _contar(pagina.controls[0], "posterior à data final") == 0
            assert fin.erros_secao[0] and "posterior" in fin.erros_secao[0]
            # sem dados velhos: saldo e histórico completo refletem o pagamento
            await app.selecionar_modulo(MODULO_INICIO)
            assert fin.cartoes_posicao[0].content.controls[1].value == "R$ 22.100,00"
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            await fin.limpar_filtros_historico(None)
            assert len(fin.lista_historico.controls) == 8
            await fin.limpar_filtros_pendencias(None)
            assert len(fin.lista_pendencias.controls) == 8
            assert fin.cartoes_resumo_pendencias[2].content.controls[1].value == "R$ 8.600,00"
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- rodada final C2
def test_p1_posicao_consolidada_em_erro_mantem_largura_integral_sem_largura_fixa(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path, largura=1280)
        try:
            fin = app.financeiro
            raiz_fin = app.container_financeiro.content
            await fin.navegar(1)(None)
            assert len(fin.cartoes_posicao) == 4

            fin.referencia.value = "31/02/2026"
            await fin.aplicar_referencia(None)

            assert _contar(pagina.controls[0], "inexistente") == 1
            assert fin.cartoes_posicao == []
            assert fin.cards_consolidados.controls == []
            assert fin.resumo_referencia_posicao.visible is False
            assert fin.situacao_disponivel_texto.value == ""
            assert isinstance(fin.lista_contas_posicao.controls[0], ft.ResponsiveRow)

            # A coluna raiz e a seção de Posição esticam ambos os painéis até a largura integral da seção, sem width fixo.
            assert raiz_fin.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
            secao_posicao = fin.secoes[1]
            assert secao_posicao.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
            painel_consolidado, painel_contas = secao_posicao.controls
            assert painel_consolidado.width is None and painel_contas.width is None

            await pagina.on_resize(_Resize(900))
            assert _contar(pagina.controls[0], "inexistente") == 1
            assert fin.cards_consolidados.controls == [] and fin.cartoes_posicao == []
            assert secao_posicao.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
            assert painel_consolidado.width is None and painel_contas.width is None

            await fin.usar_data_atual(None)
            assert _contar(pagina.controls[0], "inexistente") == 0
            assert len(fin.cartoes_posicao) == 4
            assert fin.resumo_referencia_posicao.visible is True
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_p2_historico_funcionarios_preserva_data_e_valor_em_linha_unica_em_900px(tmp_path):
    async def fluxo():
        repo, _, app = _montar_fin(tmp_path, largura=900)
        try:
            tela = app.funcionarios
            await _selecionar_ativo(app, tela)
            assert tela.historico_lista.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
            assert len(tela.linhas_historico) == 1

            cartao = tela.historico_lista.controls[0]
            cabecalho = cartao.content.controls[0]
            assert isinstance(cabecalho, ft.Row)
            assert cabecalho.wrap is True
            assert len(cabecalho.controls) == 3
            data_txt, valor_txt, sit_txt = cabecalho.controls
            assert data_txt.value == "10/10/2026" and data_txt.no_wrap is True
            assert valor_txt.value == "R$ 620,00" and valor_txt.no_wrap is True
            assert sit_txt.value == "Ativo" and sit_txt.no_wrap is True
            assert "Pago: R$ 620,00" in tela.historico_lista.controls[-1].value

            inativo = next(i.id for i in tela.itens if i.nome == "Funcionário Sintético Inativo")
            tela.selecao.value = inativo
            await tela.selecionar(None)
            cab_inat = tela.historico_lista.controls[0].content.controls[0]
            assert isinstance(cab_inat, ft.Row) and cab_inat.wrap is True
            assert [c.no_wrap for c in cab_inat.controls] == [True, True, True]
            assert cab_inat.controls[0].value == "04/10/2026"
            assert cab_inat.controls[1].value == "R$ 300,00"
            assert cab_inat.controls[2].value == "Estornado"
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_data_hoje_formatada_usa_relogio_sem_calcular_posicao(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        chamado = False

        def falhar_se_chamado(*args, **kwargs):
            nonlocal chamado
            chamado = True
            raise AssertionError("posicao_financeira não deve ser chamada")

        adaptador = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
        adaptador._svc.posicao_financeira = falhar_se_chamado
        assert adaptador.data_hoje_formatada() == "13/10/2026"
        assert chamado is False
    finally:
        repo.fechar()


def test_tela_financeiro_isolada_monta_apenas_o_proprio_modulo_sem_botao_morto(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        pagina = Pagina(width=1280)
        fin = TelaFinanceiro(pagina, repo, hoje=lambda: HOJE)
        fin.montar()
        raiz = pagina.controls[0]
        barra_compacta = raiz.controls[0]
        botoes_compactos = barra_compacta.content.controls[1].controls
        assert [b.content.controls[1].value for b in botoes_compactos] == ["Pendências e Pagamentos (atual)"]
        sidebar = raiz.controls[1].controls[0]
        itens_sidebar = [c.content.controls[1].value for c in sidebar.content.controls
                         if isinstance(c, (ft.Container, ft.TextButton))]
        assert itens_sidebar == ["Pendências e Pagamentos (atual)"]
    finally:
        repo.fechar()
