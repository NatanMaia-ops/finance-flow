"""M4.2-D5: acabamento visual. Dados sintéticos; nenhum teste abre janela.

Protege só o que a D5 muda em comportamento ou estrutura que carrega significado: filtros recolhidos (aplicado x editado),
indicadores de Pendências por largura, identificador técnico completo no rodapé, mensagens junto do formulário que as originou,
par de painéis por largura, Funcionários sem título repetido, tela de erro com detalhes recolhidos e progresso da configuração
derivado dos passos reais. Nada aqui afirma cor, espaçamento ou posição em pixels.
"""
import asyncio
import hashlib
from dataclasses import replace

import flet as ft

from casa_v2.componentes import PainelFiltros, aba, marcar_aba, painel
from casa_v2.inicializacao import caminhos_em
from casa_v2.interface import tema
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.main import Inicializador, separar_detalhe
from casa_v2.tela_cadastros import LARGURA_PAR_DE_PAINEIS, ParDePaineis
from tests.test_c2_ajustes_interface import _Resize, _montar_fin, _percorrer, _textos_visiveis
from tests.test_cadastros_interface import HOJE, _app
from tests.test_tela_financeiro import Pagina


# --------------------------------------------------------------------------------------------- UX-03 abas
def test_aba_selecionada_tem_borda_alem_da_cor_e_a_secundaria_so_reduz_a_altura():
    sel, nao = aba("A", None, True), aba("B", None, False)
    assert sel.style.side is not None and nao.style.side is None and sel.bgcolor == tema.DOURADO and nao.bgcolor == tema.SUPERFICIE
    marcar_aba(sel, False)
    marcar_aba(nao, True)
    assert sel.style.side is None and nao.style.side is not None                      # a marca acompanha a seleção
    sec, pri = aba("S", None, secundaria=True), aba("P", None)
    assert sec.style.padding.top < pri.style.padding.top and sec.content == "S" and pri.content == "P"


def test_sub_abas_de_movimentacoes_mantem_rotulos_indices_e_ganham_icone(tmp_path):
    repo, pagina, app = _montar_fin(tmp_path)
    try:
        fin = app.financeiro
        assert {i: b.content for i, b in fin.sub_botoes.items()} == {2: "Histórico", 3: "Registrar entrada", 4: "Registrar obrigação", 5: "Transferências"}
        assert all(b.icon is not None for b in fin.sub_botoes.values())
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- UX-02 filtros recolhidos
def test_painel_de_filtros_recolhido_mostra_titulo_resumo_aviso_e_controle_e_alternar_nao_mexe_em_nada():
    async def fluxo():
        campo = ft.TextField(value="editado")
        pagina = Pagina(width=1280)
        f = PainelFiltros(pagina, "Filtrar teste", [campo], subtitulo="Nota que continua visível")
        f.definir_resumo("Filtro aplicado: X", nao_aplicado=True)
        visiveis = _textos_visiveis(f.painel)
        assert "Filtrar teste" in visiveis and "Filtro aplicado: X" in visiveis and "Nota que continua visível" in visiveis
        assert any("ainda não foram aplicados" in t for t in visiveis)
        assert f.botao.visible and f.corpo.visible is False and f.botao.content == "Mostrar filtros"
        antes = (f.resumo.value, f.aviso.value, f.aviso.visible, campo.value)
        await f.alternar()
        assert f.corpo.visible and f.botao.content == "Ocultar filtros"
        await f.alternar()
        assert not f.corpo.visible and (f.resumo.value, f.aviso.value, f.aviso.visible, campo.value) == antes
    asyncio.run(fluxo())


def test_painel_com_acao_poe_a_acao_na_linha_do_titulo():
    botao = ft.Button("Agir")
    p = painel("Titulo", [ft.Text("corpo")], acao=botao)
    primeira = p.content.controls[0]
    assert isinstance(primeira, ft.Row) and botao in primeira.controls and primeira.controls[0].value == "Titulo"
    assert isinstance(painel("T", []).content.controls[0], ft.Text)               # sem ação: como antes


# --------------------------------------------------------------------------------------------- UX-04/05/06 Pendências
def test_indicadores_de_pendencias_total_em_linha_propria_abaixo_de_1100_e_tres_em_linha_acima(tmp_path):
    async def fluxo():
        repo, pagina, app = _montar_fin(tmp_path, largura=1366)
        try:
            fin = app.financeiro
            for largura, formato in {1366: [3], 1100: [3], 1099: [1, 2], 576: [1, 2], 575: [1, 1, 1]}.items():
                await pagina.on_resize(_Resize(largura))
                assert [len(r.controls) for r in fin.resumo_pendencias.controls] == formato, largura
            total = fin.cartoes_resumo_pendencias[2]
            await pagina.on_resize(_Resize(700))
            assert fin.resumo_pendencias.controls[0].controls == [total]
            assert [c.content.controls[1].value for c in fin.cartoes_resumo_pendencias][2] == total.content.controls[1].value
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_identificador_da_obrigacao_fica_completo_no_rodape_e_o_cabecalho_nao_o_traz(tmp_path):
    repo, pagina, app = _montar_fin(tmp_path)
    try:
        fin = app.financeiro
        item = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias().itens[0]
        for quitada in (False, True):
            it = replace(item, em_aberto=False, estado_codigo="QUITADA", saldo_aberto_centavos=0, saldo_aberto="R$ 0,00") if quitada else item
            cartao = fin._renderizar_pendencia(it)
            textos = [c for c in _percorrer(cartao) if isinstance(c, ft.Text)]
            ids = [t for t in textos if (t.value or "").startswith("ID: ")]
            assert [t.value for t in ids] == [f"ID: {item.obrigacao_id}"]        # inteiro, em Text simples (visível à UIA)
            cabecalho = next(t.value for t in textos if (t.value or "").startswith("Categoria: "))
            assert item.obrigacao_id not in cabecalho and item.categoria in cabecalho and item.condicao in cabecalho
    finally:
        repo.fechar()


def test_aviso_de_escopo_continua_com_o_mesmo_texto_mas_vem_depois_do_conteudo(tmp_path):
    repo, pagina, app = _montar_fin(tmp_path)
    try:
        fin = app.financeiro
        filhos = app.container_financeiro.content.controls
        assert filhos[-1] is fin.aviso_escopo and filhos.index(fin.aviso_escopo) > filhos.index(fin.secoes[0])
        # FIN-05C: anulação e retificação (inclusive de data e de transferências) passaram a existir e saíram do aviso
        assert fin.aviso_escopo.value.startswith("Ainda não existem: eventos de cheque")
        assert "retificação de transferências" not in fin.aviso_escopo.value
        assert "correção retroativa da data" not in fin.aviso_escopo.value
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- UX-10/12/13/14 Cadastros
def test_concordancia_dos_titulos_das_listas(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        a = app.area_cadastros
        assert (a.fornecedores.plural, a.fornecedores.cadastrados) == ("Fornecedores", "cadastrados")
        assert (a.categorias.plural, a.categorias.cadastrados) == ("Categorias", "cadastradas")
        def titulos(sec):
            a.mostrar(sec)                                                       # seção invisível não é percorrida
            return [t.value for t in _percorrer(a.secoes[sec]) if isinstance(t, ft.Text)]
        assert "Categorias cadastradas" in titulos(2) and "Categorias cadastrados" not in titulos(2)
        assert "Fornecedores cadastrados" in titulos(1)
    finally:
        repo.fechar()


def _contem(painel_, controle) -> bool:
    return any(c is controle for c in _percorrer(painel_))


def test_mensagem_de_validacao_aparece_so_dentro_do_painel_que_a_originou(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(1)
            s = app.area_cadastros.fornecedores
            par = s.par
            cadastrar, gerenciar = par.esquerdo, par.direito
            assert not s.status.visible and not any(sl.controls for sl in s.slots.values())
            s.modo = "novo"                                                 # FIN-02: o formulário precisa estar aberto
            s._aplicar_modo()
            s.nome.value = "   "
            await s.cadastrar(None)                                         # nome inválido: o erro nasce do formulário de cadastro
            assert s.status.visible and s.status.color == tema.ALERTA and "nválido" in s.status.value
            assert _contem(cadastrar, s.status) and not _contem(gerenciar, s.status)
            assert s.slots["cadastro"].controls == [s.status] and s.slots["gerenciar"].controls == [] and s.slots["lista"].controls == []
            assert s.nome.value == "   "                                    # os campos ficam como estavam
            s.modo = "editar"
            s._aplicar_modo()
            await s.renomear(None)                                          # sem item escolhido: o erro é do gerenciamento
            assert s.status.value == "Escolha um item da lista." and _contem(gerenciar, s.status) and not _contem(cadastrar, s.status)
            s.modo = "novo"
            s._aplicar_modo()
            s.nome.value = "Fornecedor D5"
            await s.cadastrar(None)
            assert s.status.color == tema.SUCESSO and _contem(cadastrar, s.status) and not _contem(gerenciar, s.status)
            assert s.nome.value == "" and "Fornecedor D5" in [i.nome for i in s.itens]
            # uma única instância de mensagem em toda a seção: nunca duplicada
            assert sum(1 for c in _percorrer(app.area_cadastros.secoes[1]) if c is s.status) == 1
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_mensagens_de_contas_ficam_em_abrir_ou_em_gerenciar_conforme_a_origem(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            secao = app.area_cadastros.secoes[3]
            paineis = [x for x in secao.controls if isinstance(x, ft.Container)]
            abrir, gerenciar = paineis[0], paineis[1]
            c.modo = "novo"
            c._aplicar_modo()
            c.nome.value, c.saldo.value = "Conta D5", "abc"
            await c.gerar_previa(None)
            assert c.status.visible and _contem(abrir, c.status) and not _contem(gerenciar, c.status)
            c.modo = "editar"
            c._aplicar_modo()
            await c.renomear(None)
            assert c.status.value == "Escolha um item da lista." and _contem(gerenciar, c.status) and not _contem(abrir, c.status)
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_par_de_paineis_lado_a_lado_a_partir_do_limite_e_empilhado_abaixo():
    e, d = painel("E", []), painel("D", [])
    par = ParDePaineis(e, d, None)
    assert par.lado_a_lado                                                         # sem largura conhecida: lado a lado
    for largura, lado in ((LARGURA_PAR_DE_PAINEIS, True), (LARGURA_PAR_DE_PAINEIS - 1, False), (640, False), (1280, True)):
        par.ajustar(largura)
        corpo = par.controle.content
        assert par.lado_a_lado is lado and isinstance(corpo, ft.Row if lado else ft.Column), largura
        assert corpo.controls == [e, d]                                            # a ordem (e a ordem de foco) é sempre a mesma
        if lado:
            assert corpo.intrinsic_height and corpo.vertical_alignment == ft.CrossAxisAlignment.STRETCH and e.expand == d.expand == 1
        else:
            assert not e.expand and not d.expand


def test_largura_da_janela_reposiciona_os_paineis_de_fornecedores_e_categorias(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, largura=1280)
        try:
            a = app.area_cadastros
            assert a.fornecedores.par.lado_a_lado and a.categorias.par.lado_a_lado
            await pagina.on_resize(_Resize(640))
            assert not a.fornecedores.par.lado_a_lado and not a.categorias.par.lado_a_lado
            await pagina.on_resize(_Resize(1280))
            assert a.fornecedores.par.lado_a_lado
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_funcionarios_aba_cadastro_sem_titulo_repetido_e_as_tres_responsabilidades_intactas(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            f = app.funcionarios
            assert not f.titulo_secao.visible and not f.descricao_secao.visible                # aba Cadastro
            assert not f.status.visible                                                         # sem mensagem não ocupa linha
            assert [b.content for b in f.navegacao] == ["Cadastro", "Pagamento", "Histórico e estorno"]
            assert all(b.data == {"secundaria": True} for b in f.navegacao)
            await f.navegacao[1].on_click(None)
            assert f.titulo_secao.visible and f.titulo_secao.value == "Pagamentos" and f.descricao_secao.visible
            assert [s.visible for s in f.secoes] == [False, True, False]
            await f.navegacao[2].on_click(None)
            assert f.titulo_secao.value == "Histórico e estornos" and [s.visible for s in f.secoes] == [False, False, True]
            await f.navegacao[0].on_click(None)
            assert not f.titulo_secao.visible and [s.visible for s in f.secoes] == [True, False, False]
            assert f.navegacao[0].bgcolor == tema.DOURADO and f.navegacao[1].bgcolor == tema.SUPERFICIE
        finally:
            repo.fechar()
    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- UX-08 erro de inicialização
def test_separar_detalhe_leva_o_local_para_os_detalhes_e_nao_reescreve_o_resto():
    m = "O banco está inconsistente. Procure o responsável. O arquivo foi preservado, sem alteração, em: C:\\x\\banco.sqlite3"
    assert separar_detalhe(m) == ("O banco está inconsistente. Procure o responsável.",
                                  "O arquivo foi preservado, sem alteração, em: C:\\x\\banco.sqlite3")
    assert separar_detalhe("Sem marca conhecida.") == ("Sem marca conhecida.", "")


def test_tela_de_erro_esconde_o_local_ate_pedir_os_detalhes_e_preserva_o_arquivo(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        c.dados.mkdir(parents=True)
        c.banco.write_bytes(b"lixo" * 100)
        antes = hashlib.sha256(c.banco.read_bytes()).hexdigest()
        pagina = Pagina(width=1280)
        pagina.controls = []
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        raiz = pagina.controls[0]
        visiveis = " ".join(_textos_visiveis(raiz))
        assert "Não foi possível abrir o banco" in visiveis and "preservado" in visiveis and "Procure o responsável" in visiveis
        assert str(c.banco) not in visiveis and str(c.dados) not in visiveis                  # o local não se repete na tela
        assert ini.btn_detalhes.content == "Mostrar detalhes técnicos" and ini.detalhes_erro.visible is False
        await ini.btn_detalhes.on_click(None)
        depois = " ".join(_textos_visiveis(raiz))
        assert ini.btn_detalhes.content == "Ocultar detalhes técnicos" and str(c.banco) in depois        # completo e acessível
        assert all(isinstance(t, ft.Text) and t.value for t in ini.detalhes_erro.controls)
        await ini.btn_detalhes.on_click(None)
        assert ini.detalhes_erro.visible is False
        assert c.banco.exists() and hashlib.sha256(c.banco.read_bytes()).hexdigest() == antes     # nada foi tocado
        assert not any(isinstance(x, ft.Button) and x.content == "Criar banco novo" for x in _percorrer(raiz))
    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- UX-09 configuração
def test_progresso_da_configuracao_vem_dos_passos_reais_e_o_estado_e_dito_por_texto(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        pi = app.painel_inicio
        pi.carregar()
        pendentes = len(pi.estado.passos)
        assert 0 < pendentes < 3                                                      # início definido: há o que mostrar nos dois estados
        assert pi.barra.value == (3 - pendentes) / 3 and pi.progresso.value == f"{3 - pendentes} de 3 etapas concluídas"
        for cartao in pi.passos.controls:
            selos = [t.value for t in _percorrer(cartao) if isinstance(t, ft.Text) and t.value in ("Concluído", "Pendente")]
            assert selos == (["Concluído"] if cartao.data == "concluido" else ["Pendente"])
        assert [c.data for c in pi.passos.controls].count("pendente") == pendentes
    finally:
        repo.fechar()
