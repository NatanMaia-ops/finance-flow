"""M3.3: interface dos cadastros (fornecedores, categorias, contas, meios) e sua ligação com os formulários financeiros.

Dados sintéticos do banco da demonstração do C2, relógio fixo em 13/10/2026. Nenhum teste abre janela. O que a tela mostra é
conferido também pelos serviços e pelo livro financeiro, e nunca só pelo texto exibido.
"""
import asyncio
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import flet as ft
import pytest

from casa_v2.aplicacao.configuracao import InicioOperacaoAusente, ServicoConfiguracaoOperacao
from casa_v2.dominio import domain
from casa_v2.interface import tema
from casa_v2.interface.cadastros import (
    AdaptadorCatalogo,
    AdaptadorContas,
    AdaptadorMeios,
    FluxoAberturaConta,
    data_de_abertura_sugerida,
)
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.mensagens import traduzir
from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes, cadastros_de_movimentacao
from casa_v2.interface.submissao import Intencao
from casa_v2.navegacao import AplicacaoCasaDoLeite, MODULO_CADASTROS
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 10, 13)
FORN_COM_OBRIGACOES = g.uid("forn0")                  # Fazenda Bela Vista (Leite Cru)
CONTA_BANCO = g.uid("conta1")


def _repo(tmp_path, *, com_inicio=False):
    repo = demo.preparar_repositorio_demo(tmp_path)
    if com_inicio:
        ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(77), data_inicio=g.CORTE)
    return repo


def _nomes(lista):
    return [i.nome for i in lista.itens]


# --------------------------------------------------------------------------------------------- fornecedores e categorias
@pytest.mark.parametrize("entidade, antes", [("fornecedor", 5), ("categoria", 3)])
def test_cadastro_valido_aparece_na_lista_com_id_proprio_e_nome_aparado(tmp_path, entidade, antes):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorCatalogo(repo, entidade)
        assert len(ad.listar().itens) == antes
        d = ad.cadastrar(Intencao(), "  Novo Nome  ")
        assert d.ok and d.recarregar and "cadastrad" in d.mensagem
        lista = ad.listar()
        novo = lista.itens[-1]
        assert len(lista.itens) == antes + 1 and novo.nome == "Novo Nome" and novo.ativo and novo.situacao == "Ativo"
        assert len(novo.id) == 36 and novo.id not in {i.id for i in lista.itens[:-1]}
    finally:
        repo.fechar()


@pytest.mark.parametrize("nome", ["", "   ", "x" * 201])
def test_cadastro_invalido_e_recusado_sem_rastro_e_com_mensagem_clara(tmp_path, nome):
    repo = _repo(tmp_path)
    try:
        antes = _marcas(repo)
        d = AdaptadorCatalogo(repo, "fornecedor").cadastrar(Intencao(), nome)
        assert not d.ok and "Nome inválido" in d.mensagem and "ValidationError" not in d.mensagem
        assert _marcas(repo) == antes
    finally:
        repo.fechar()


def test_nomes_iguais_sao_aceitos_aparecem_numerados_e_cada_um_e_tratado_pelo_proprio_id(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorCatalogo(repo, "categoria")
        assert ad.cadastrar(Intencao(), "Repetida").ok and ad.cadastrar(Intencao(), "Repetida").ok
        repetidas = [i for i in ad.listar().itens if i.nome == "Repetida"]
        assert [i.rotulo for i in repetidas] == ["Repetida · Ativo (1)", "Repetida · Ativo (2)"]
        assert repetidas[0].id != repetidas[1].id
        assert [i.titulo for i in repetidas] == ["Repetida (1)", "Repetida (2)"]
        assert next(i for i in ad.listar().itens if i.nome == "Despesas operacionais").titulo == "Despesas operacionais"
        assert ad.renomear(Intencao(), repetidas[1].id, "Segunda").ok             # só a escolhida muda
        nomes = {i.id: i.nome for i in ad.listar().itens}
        assert nomes[repetidas[0].id] == "Repetida" and nomes[repetidas[1].id] == "Segunda"
    finally:
        repo.fechar()


def test_mesma_intencao_repetida_nao_duplica_o_cadastro(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad, intencao = AdaptadorCatalogo(repo, "fornecedor"), Intencao()
        assert ad.cadastrar(intencao, "Unico").ok
        d = ad.cadastrar(intencao, "Unico")
        assert d.ok and "já tinha sido registrada" in d.mensagem
        assert _nomes(ad.listar()).count("Unico") == 1
        ocupada = Intencao()
        assert ocupada._trava.acquire(blocking=False)                               # envio em andamento
        antes = _marcas(repo)
        d = ad.cadastrar(ocupada, "Outro")
        assert not d.ok and "em andamento" in d.mensagem and _marcas(repo) == antes
    finally:
        repo.fechar()


def test_renomear_e_trocar_situacao_exigem_a_lista_vista_e_a_revisao_atual(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorCatalogo(repo, "fornecedor")
        assert "Atualize a lista" in ad.renomear(Intencao(), FORN_COM_OBRIGACOES, "X").mensagem      # sem lista vista
        assert "Escolha um item" in ad.renomear(Intencao(), None, "X").mensagem
        ad.listar()
        outro = AdaptadorCatalogo(repo, "fornecedor")
        assert outro.cadastrar(Intencao(), "Muda a revisao").ok                       # a revisão avança depois da lista
        antes = _marcas(repo)
        d = ad.renomear(Intencao(), FORN_COM_OBRIGACOES, "Novo nome")
        assert not d.ok and d.recarregar and "A lista foi atualizada" in d.mensagem and "prévia" not in d.mensagem
        assert _marcas(repo) == antes
        ad.listar()
        assert ad.renomear(Intencao(), FORN_COM_OBRIGACOES, "Novo nome").ok         # com a lista atual, passa
    finally:
        repo.fechar()


def test_inativar_e_reativar_respeitam_o_estado_e_recusam_repeticao(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorCatalogo(repo, "categoria")
        item = next(i for i in ad.listar().itens if i.nome == "Despesas operacionais")
        assert ad.alterar_situacao(Intencao(), item.id, False).ok
        lista = ad.listar()
        assert next(i for i in lista.itens if i.id == item.id).situacao == "Inativo"
        antes = _marcas(repo)
        d = ad.alterar_situacao(Intencao(), item.id, False)                         # já inativa
        assert not d.ok and "já está nessa situação" in d.mensagem and _marcas(repo) == antes
        assert ad.alterar_situacao(Intencao(), item.id, True).ok
        assert next(i for i in ad.listar().itens if i.id == item.id).ativo
        assert "Cadastro não encontrado" in ad.alterar_situacao(Intencao(), g.uid("nao-existe"), True).mensagem
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- contas financeiras
def test_abrir_conta_sem_inicio_da_operacao_e_recusado_com_mensagem_e_sem_rastro(tmp_path):
    repo = _repo(tmp_path)                                                           # a demonstração não tem início configurado
    try:
        antes = _marcas(repo)
        fluxo = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        d = fluxo.solicitar_previa(nome="Conta nova", tipo="banco", saldo="100,00", data="01/01/2026")
        assert not d.ok and "início da operação" in d.mensagem and not fluxo.tem_previa
        assert "inicio_operacao" not in d.mensagem and _marcas(repo) == antes
        assert issubclass(InicioOperacaoAusente, domain.ValidationError)
    finally:
        repo.fechar()


def test_abrir_conta_mostra_as_consequencias_confirma_uma_vez_e_o_saldo_inicial_entra_no_saldo(tmp_path):
    repo = _repo(tmp_path, com_inicio=True)
    try:
        assert data_de_abertura_sugerida(repo, lambda: HOJE) == "01/01/2026"         # com corte, só nessa data
        fluxo = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert "Veja a prévia" in fluxo.confirmar().mensagem                           # sem prévia não confirma
        assert fluxo.solicitar_previa(nome=" Caixa Loja ", tipo="caixa", saldo="1.234,56", data="01/01/2026").ok
        r = fluxo.resumo
        assert r.nome == "Caixa Loja" and r.tipo == "Caixa" and r.saldo_inicial == "R$ 1.234,56"
        assert "poderá ser corrigido depois" in r.aviso and "01/01/2026" in r.aviso and "R$ 1.234,56" in r.aviso
        antes = len(repo.carregar().ledger.contas)
        d = fluxo.confirmar()
        assert d.ok and "aberta com saldo inicial de R$ 1.234,56" in d.mensagem
        contas = repo.carregar().ledger.contas
        nova = next(c for c in contas if c.nome == "Caixa Loja")
        assert len(contas) == antes + 1 and nova.saldo_abertura == domain.Decimal("1234.56") and nova.data_abertura == g.CORTE
        assert nova.ativo and nova.tipo == "caixa"
        pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
        assert next(c for c in pos.contas if c.conta_id == nova.id).saldo_real_centavos == 123_456
        assert "Veja a prévia" in fluxo.confirmar().mensagem and len(repo.carregar().ledger.contas) == antes + 1
    finally:
        repo.fechar()


@pytest.mark.parametrize("campos, trecho", [
    (dict(nome="", tipo="caixa", saldo="1,00", data="01/01/2026"), "Nome inválido"),
    (dict(nome="X", tipo=None, saldo="1,00", data="01/01/2026"), "Escolha o tipo"),
    (dict(nome="X", tipo="caixa", saldo="1,234", data="01/01/2026"), "Valor inválido"),
    (dict(nome="X", tipo="caixa", saldo="", data="01/01/2026"), "Informe o valor"),
    (dict(nome="X", tipo="caixa", saldo="1,00", data="31/02/2026"), "Data inexistente"),
    (dict(nome="X", tipo="caixa", saldo="1,00", data="14/10/2026"), "não pode ser futura"),
    (dict(nome="X", tipo="caixa", saldo="1,00", data="02/01/2026"), "data de corte"),
    (dict(nome="X", tipo="caixa", saldo="1,00", data="31/12/2025"), "início da operação"),
])
def test_abertura_de_conta_recusada_mostra_mensagem_clara_e_nao_deixa_rastro(tmp_path, campos, trecho):
    repo = _repo(tmp_path, com_inicio=True)
    try:
        antes = _marcas(repo)
        fluxo = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        d = fluxo.solicitar_previa(**campos)
        assert not d.ok and trecho in d.mensagem and not fluxo.tem_previa and _marcas(repo) == antes
    finally:
        repo.fechar()


def test_saldo_inicial_zero_e_aceito(tmp_path):
    repo = _repo(tmp_path, com_inicio=True)
    try:
        fluxo = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert fluxo.solicitar_previa(nome="Zerada", tipo="banco", saldo="0,00", data="01/01/2026").ok and fluxo.confirmar().ok
    finally:
        repo.fechar()


def test_renomear_e_inativar_conta_preservam_o_historico_financeiro(tmp_path):
    repo = _repo(tmp_path)
    try:
        consultas = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
        antes = consultas.consultar_historico()
        saldo0 = next(c for c in consultas.consultar_posicao().contas if c.conta_id == CONTA_BANCO)
        ad = AdaptadorContas(repo, hoje=lambda: HOJE)
        ad.listar()
        assert ad.renomear(Intencao(), CONTA_BANCO, "Banco Renomeado").ok
        ad.listar()
        assert ad.alterar_situacao(Intencao(), CONTA_BANCO, False).ok
        depois = consultas.consultar_historico()
        assert depois.quantidade == antes.quantidade                                  # nada sumiu
        assert {i.pagamento_id for i in depois.itens} == {i.pagamento_id for i in antes.itens}
        assert any(i.conta == "Banco Renomeado" for i in depois.itens) and not any(i.conta == "Conta Cooperativa" for i in depois.itens)
        saldo1 = next(c for c in consultas.consultar_posicao().contas if c.conta_id == CONTA_BANCO)
        assert saldo1.saldo_real_centavos == saldo0.saldo_real_centavos and not saldo1.ativo   # inativa, mas o saldo é o mesmo
        item = next(i for i in ad.listar().itens if i.id == CONTA_BANCO)
        assert item.situacao == "Inativa" and item.tipo == "Banco" and item.data_abertura == "01/01/2026"
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- meios de pagamento
def test_meios_listam_com_classificacao_e_a_inicializacao_inclui_so_o_que_falta_sem_reclassificar(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorMeios(repo)
        lista = ad.listar()
        assert [m.nome for m in lista.itens] == ["PIX", "Boleto", "Cheque"]
        assert lista.faltantes == ("Dinheiro", "Cartão de débito", "Cartão de crédito", "Transferência", "Outro")
        cheque = next(m for m in lista.itens if m.nome == "Cheque")
        assert cheque.tipo == "Cheque" and "Ainda não tem fluxo" in cheque.observacao
        antes = {m.id: m for m in repo.carregar().ledger.meios}
        d = ad.inicializar_padrao(Intencao())
        assert d.ok and "5 meio(s) incluído(s)" in d.mensagem and "Já existiam e não foram alterados: PIX, Boleto, Cheque" in d.mensagem
        ledger = repo.carregar().ledger
        assert len(ledger.meios) == 8 and ad.listar().faltantes == ()
        assert all(ledger.meios[i] == m for i, m in enumerate(antes.values()))       # os que já existiam, intactos
    finally:
        repo.fechar()


def test_inicializar_de_novo_nao_duplica_e_a_mesma_intencao_devolve_replay(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad, intencao = AdaptadorMeios(repo), Intencao()
        assert ad.inicializar_padrao(intencao).ok
        d = ad.inicializar_padrao(intencao)
        assert d.ok and "já tinha sido registrada" in d.mensagem and len(repo.carregar().ledger.meios) == 8
        d = ad.inicializar_padrao(Intencao())                                          # outra intenção, nada a incluir
        assert d.ok and "Nada a incluir" in d.mensagem and len(repo.carregar().ledger.meios) == 8
    finally:
        repo.fechar()


def test_meio_pre_existente_com_nome_padrao_e_tipo_divergente_nao_e_reclassificado_A01(tmp_path):
    repo = RepositorioSqlite.criar(tmp_path / "a01.sqlite", data_corte=g.CORTE)
    try:
        divergente = domain.MeioPagamento(g.uid("meio-cheque-comum"), "CHEQUE", "saida", True, "comum")
        semear(repo, replace(g.base(), meios=(divergente,)))
        ad = AdaptadorMeios(repo)
        assert "Cheque" not in ad.listar().faltantes                                   # o nome já existe, sem distinguir maiúsculas
        assert ad.inicializar_padrao(Intencao()).ok
        meios = repo.carregar().ledger.meios
        assert meios[0] == divergente and sum(m.nome.casefold() == "cheque" for m in meios) == 1
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- integração com os formulários financeiros
def _app(tmp_path, *, com_inicio=False, largura=1280):
    repo = _repo(tmp_path, com_inicio=com_inicio)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _chaves(dropdown):
    return {o.key for o in dropdown.options}


def test_cadastro_novo_inativado_e_reativado_chega_aos_formularios_financeiros(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            area, obrig, entrada = app.area_cadastros, app.form_obrigacao, app.form_entrada

            # fornecedor e categoria novos ficam disponíveis para obrigação
            area.fornecedores.nome.value = "Fornecedor Novo"
            await area.fornecedores.cadastrar(None)
            area.categorias.nome.value = "Categoria Nova"
            await area.categorias.cadastrar(None)
            forn = next(i for i in area.fornecedores.itens if i.nome == "Fornecedor Novo")
            cat = next(i for i in area.categorias.itens if i.nome == "Categoria Nova")
            assert forn.id in _chaves(obrig.fornecedor) and cat.id in _chaves(obrig.categoria)

            # inativar: some das opções, e o serviço também recusa (a interface não é a única barreira)
            area.fornecedores.selecao.value = forn.id
            await area.fornecedores.inativar(None)
            assert forn.id not in _chaves(obrig.fornecedor)
            d = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE).criar_obrigacao(
                Intencao(), fornecedor_id=forn.id, categoria_id=cat.id, descricao="x", valor="1,00",
                data_origem="10/10/2026", vencimento="20/10/2026", condicao="a vista")
            assert not d.ok and "fornecedor está inativo" in d.mensagem

            # reativar: volta
            await area.fornecedores.ativar(None)
            assert forn.id in _chaves(obrig.fornecedor)

            # conta nova: disponível para entrada e para pagamento; inativa, some
            area.contas.nome.value, area.contas.tipo.value, area.contas.saldo.value = "Conta Nova", "banco", "500,00"
            await area.contas.gerar_previa(None)
            await area.contas.confirmar(None)
            conta = next(i for i in area.contas.itens if i.nome == "Conta Nova")
            assert conta.id in _chaves(entrada.conta)
            assert conta.id in {o.id for o in cadastros_de_movimentacao(repo).contas}
            area.contas.selecao.value = conta.id
            await area.contas.inativar(None)
            assert conta.id not in _chaves(entrada.conta)
            d = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE).registrar_entrada(
                Intencao(), conta_id=conta.id, meio_id=g.uid("pix"), data="13/10/2026", valor="10,00", descricao="x")
            assert not d.ok and "conta está inativa" in d.mensagem
            await area.contas.ativar(None)
            assert conta.id in _chaves(entrada.conta)
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_renomear_e_inativar_fornecedor_preservam_obrigacoes_e_historico(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            consultas = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
            pend0, hist0 = consultas.consultar_pendencias(), consultas.consultar_historico()
            await app.selecionar_modulo(MODULO_CADASTROS)
            f = app.area_cadastros.fornecedores
            f.selecao.value, f.novo_nome.value = FORN_COM_OBRIGACOES, "Fazenda Renomeada"
            await f.renomear(None)
            f.selecao.value = FORN_COM_OBRIGACOES
            await f.inativar(None)
            pend1, hist1 = consultas.consultar_pendencias(), consultas.consultar_historico()
            assert pend1.quantidade == pend0.quantidade and pend1.total_pendencias_fornecedores_centavos == pend0.total_pendencias_fornecedores_centavos
            assert {i.obrigacao_id for i in pend1.itens} == {i.obrigacao_id for i in pend0.itens}
            assert any(i.fornecedor == "Fazenda Renomeada" for i in pend1.itens)       # nome novo, mesma obrigação
            assert hist1.quantidade == hist0.quantidade
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# --------------------------------------------------------------------------------------------- telas
def _botoes(raiz, texto):
    return [c for c in _percorrer(raiz) if isinstance(c, (ft.Button, ft.OutlinedButton)) and c.content == texto]


def test_cadastros_tem_cinco_secoes_sem_repetir_a_navegacao_e_funcionarios_continua_inteiro(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            area = app.area_cadastros
            assert [b.content for b in area.botoes] == [
                "Funcionários", "Fornecedores", "Categorias", "Contas financeiras", "Meios de pagamento"]
            assert [s.visible for s in area.secoes] == [True, False, False, False, False]
            # Funcionários: a tela da C1, com cadastro, pagamento e histórico e estorno
            textos = _textos_visiveis(app.container_funcionarios)
            assert "Cadastrar funcionário" in textos
            for n, nome in enumerate(("Fornecedores", "Categorias", "Contas financeiras", "Meios de pagamento"), 1):
                await area.botoes[n].on_click(None)
                assert [s.visible for s in area.secoes] == [i == n for i in range(5)] and area.indice == n
            await area.botoes[0].on_click(None)
            assert area.secoes[0].visible and "Cadastrar funcionário" in _textos_visiveis(app.container_funcionarios)
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_de_fornecedores_cadastra_renomeia_e_mantem_campos_em_erro(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            f = app.area_cadastros.fornecedores
            n0 = len(f.lista.controls)
            antes = _marcas(repo)
            f.nome.value = "   "
            await f.cadastrar(None)
            assert "Nome inválido" in f.status.value and f.status.color != tema.SUCESSO
            assert f.nome.value == "   " and _marcas(repo) == antes and len(f.lista.controls) == n0
            f.nome.value = "Laticinio Teste"
            await f.cadastrar(None)
            assert f.status.value == "Fornecedor cadastrado." and f.nome.value == "" and len(f.lista.controls) == n0 + 1
            textos = _textos_visiveis(f.lista)
            assert "Laticinio Teste" in textos and "Laticinio Teste · Ativo" not in textos      # situação à parte, sem repetir
            novo = next(i for i in f.itens if i.nome == "Laticinio Teste")
            f.selecao.value = novo.id
            await f.selecionou(None)
            assert f.btn_inativar.visible and not f.btn_ativar.visible and "Laticinio Teste · Ativo" in f.selecionado.value
            f.novo_nome.value = "Laticinio Renomeado"
            await f.renomear(None)
            assert f.status.value == "Nome alterado." and f.novo_nome.value == ""
            assert any(i.nome == "Laticinio Renomeado" and i.id == novo.id for i in f.itens)
            await f.inativar(None)
            assert f.btn_ativar.visible and not f.btn_inativar.visible and "Cadastro inativado." == f.status.value
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_de_contas_abre_em_duas_etapas_com_consequencias_e_mensagem_quando_falta_o_inicio(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)                                              # sem início da operação
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            c = app.area_cadastros.contas
            assert c.data.value == "01/01/2026" and c.btn_confirmar.disabled
            c.nome.value, c.tipo.value, c.saldo.value = "Conta X", "caixa", "100,00"
            await c.gerar_previa(None)
            assert "início da operação" in c.status.value and c.btn_confirmar.disabled
            assert (c.nome.value, c.saldo.value, c.tipo.value) == ("Conta X", "100,00", "caixa")    # campos mantidos
            ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(operation_id=op(78), data_inicio=g.CORTE)
            await c.gerar_previa(None)
            assert not c.btn_confirmar.disabled and "poderá ser corrigido depois" in c.previa.value and c.status.value == ""
            await c.mudou(None)                                                            # mudar um campo invalida a prévia
            assert c.btn_confirmar.disabled
            await c.gerar_previa(None)
            await c.confirmar(None)
            assert "aberta com saldo inicial de R$ 100,00" in c.status.value and c.nome.value == c.saldo.value == ""
            assert any("Conta X" in t for t in _textos_visiveis(c.lista)) and c.btn_confirmar.disabled
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_de_meios_lista_inicializa_e_desabilita_quando_nao_falta_nada(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            m = app.area_cadastros.meios
            assert not m.btn.disabled and "Faltam no catálogo padrão: Dinheiro" in m.faltam.value and len(m.lista.controls) == 3
            assert any("Cheque" in t and "Ainda não tem fluxo" in t for t in _textos_visiveis(m.lista))
            await m.inicializar(None)
            assert "5 meio(s) incluído(s)" in m.status.value and len(m.lista.controls) == 8
            assert m.btn.disabled and m.faltam.value == "Todos os meios padrão já existem."
            # os novos meios chegam ao pagamento de funcionário e às movimentações, sem cheque
            assert {o.nome for o in cadastros_de_movimentacao(repo).meios_pagamento} >= {"Dinheiro", "Transferência", "Outro"}
            assert "Cheque" not in {o.nome for o in cadastros_de_movimentacao(repo).meios_pagamento}
            assert "Dinheiro" in {o.text for o in app.form_entrada.meio.options}
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_mensagens_de_cadastro_e_isolamento_da_interface():
    assert "início da operação" in traduzir(InicioOperacaoAusente("inicio_operacao: nao configurada")).mensagem
    for texto, trecho in [("conta.data_abertura: data futura", "abertura da conta não pode ser futura"),
                          ("conta.data_abertura: diferente do corte", "data de corte"),
                          ("conta.data_abertura: anterior ao inicio da operacao", "anterior ao início da operação"),
                          ("conta.saldo_abertura: inteiro nao negativo dentro do limite", "Saldo inicial inválido"),
                          ("conta.tipo: deve ser caixa ou banco", "caixa ou banco"),
                          ("fornecedor: situacao ja e a solicitada", "já está nessa situação"),
                          ("funcionario: situacao ja e a solicitada", "O funcionário já está")]:
        t = traduzir(domain.ValidationError(texto))
        assert trecho in t.mensagem and texto not in t.mensagem
    import pathlib
    import casa_v2
    raiz = pathlib.Path(casa_v2.__file__).parent
    for nome in ("interface/cadastros.py", "tela_cadastros.py"):
        texto = (raiz / nome).read_text(encoding="utf-8")
        assert "ServicoFinanceiro" not in texto, nome
        for proibido in ("sqlite3", ".execute(", "float(", "Decimal(", "calculations", "repo.executar", "DELETE"):
            assert proibido not in texto, (nome, proibido)


# ------------------------------------------------------------------------------------------------ ajustes finais pós-validação (M3)
def _ordem_de_foco(raiz, alvos):
    """Os controles de ``alvos`` na ordem do documento (profundidade): é a ordem em que o formulário é lido e percorrido."""
    ids = {id(a): n for n, a in enumerate(alvos)}
    return [ids[id(c)] for c in _percorrer(raiz) if id(c) in ids]


def test_b1_contas_abertura_e_edicao_ficam_empilhadas_e_a_ordem_de_foco_e_a_do_formulario(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        c = app.area_cadastros.contas
        app.area_cadastros.mostrar(3)                                            # a seção precisa estar visível para ser percorrida
        raiz = app.area_cadastros.secoes[3]
        # FIN-02: um formulário aberto por vez; em cada modo a ordem de foco é a do formulário
        for modo, alvos in (("novo", [c.nome, c.tipo, c.saldo, c.data, c.btn_previa, c.btn_confirmar]),
                            ("editar", [c.selecao, c.novo_nome, c.btn_salvar])):
            c.modo = modo
            c._aplicar_modo()
            assert _ordem_de_foco(raiz, alvos) == list(range(len(alvos))), modo
            # nenhum ResponsiveRow/Row coloca os dois painéis lado a lado (em duas colunas o Tab alternava entre eles)
            for ctl in _percorrer(raiz):
                if isinstance(ctl, (ft.Row, ft.ResponsiveRow)):
                    dentro = [x for x in _percorrer(ctl) if x is c.nome or x is c.novo_nome]
                    assert len(dentro) < 2, "abertura e edição de conta no mesmo Row"
        c.modo = None
        c._aplicar_modo()
        assert not any(x in (c.nome, c.novo_nome) for x in _percorrer(raiz))          # recolhidos: fora da ordem de foco
    finally:
        repo.fechar()


def test_b1_tipo_e_conta_selecionavel_sao_alcancaveis_por_teclado(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        c = app.area_cadastros.contas
        for dd in (c.tipo, c.selecao):
            assert dd.editable is True and dd.enable_filter is True              # o Dropdown comum não recebe foco por Tab
        assert [o.key for o in c.tipo.options] == ["caixa", "banco"]
    finally:
        repo.fechar()


def test_b2_cabecalho_de_funcionarios_fica_fixo_e_so_o_conteudo_rola(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        func = app.area_cadastros.secoes[0]
        assert func.scroll is None                                               # a coluna inteira não rola mais
        titulo, descricao, abas, status, corpo = func.controls
        assert titulo is app.funcionarios.titulo_secao and status is app.funcionarios.status
        assert isinstance(abas, ft.Row) and [b.content for b in abas.controls] == ["Cadastro", "Pagamento", "Histórico e estorno"]
        assert corpo.scroll == ft.ScrollMode.AUTO and corpo.expand is True       # a rolagem é só do conteúdo
        assert any(isinstance(x, ft.ResponsiveRow) for x in _percorrer(corpo))   # o conteúdo (painéis) está no que rola
    finally:
        repo.fechar()


def test_b4_obrigacao_quitada_tem_fundo_recuado_e_em_aberto_continua_em_destaque(tmp_path):
    repo = _repo(tmp_path)
    try:
        pagina = Pagina(width=1280)
        app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
        app.montar()
        itens = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias().itens
        aberta = next(i for i in itens if i.em_aberto and i.saldo_aberto_centavos > 0)
        quitada = replace(aberta, em_aberto=False, estado_codigo="QUITADA", estado_rotulo="Quitada",
                          saldo_aberto="R$ 0,00", saldo_aberto_centavos=0)
        ca, cq = app.financeiro._renderizar_pendencia(aberta), app.financeiro._renderizar_pendencia(quitada)
        assert ca.bgcolor == tema.SUPERFICIE and cq.bgcolor == tema.HOVER
        titulo = lambda cont: next(c for c in _percorrer(cont) if isinstance(c, ft.Text) and c.weight == ft.FontWeight.BOLD)
        assert titulo(ca).color == tema.TEXTO and titulo(cq).color == tema.SECUNDARIO
        textos_q = _textos_visiveis(cq)
        # D3: o estado vira selo (texto "Quitada") e rótulo e valor do saldo são dois textos do mesmo par; continua consultável e legível
        assert "Quitada" in textos_q
        par = next(c for c in _percorrer(cq) if isinstance(c, ft.Column)
                   and [x.value for x in c.controls if isinstance(x, ft.Text)][:1] == ["Saldo em aberto"])
        assert [x.value for x in par.controls] == ["Saldo em aberto", "R$ 0,00"]
        assert not any(isinstance(c, ft.Button) and c.content == "Pagar" for c in _percorrer(cq))   # sem ação de pagar
        assert any(isinstance(c, ft.Button) and c.content == "Pagar" for c in _percorrer(ca))
    finally:
        repo.fechar()


# ------------------------------------------------------------------------------------------------ DT-01: dropdowns editáveis de Contas
# Flet 1.1.2 (medido por UIA, M3-VALIDACAO-DEFINITIVA/exp_dd_eventos_*.jsonl): ao editar o texto de um Dropdown editável o ``value``
# anterior continua. Os testes imitam o cliente: ao escolher uma opção ``value`` e ``text`` (rótulo) mudam juntos; ao digitar só o ``text``.
def _escolher(dd, chave):
    dd.value = chave
    dd.text = next(o.text for o in dd.options if o.key == chave)


def _digitar(dd, texto):
    dd.text = texto


def _nomes_das_contas(repo):
    return {i.id: i.nome for i in AdaptadorContas(repo, hoje=lambda: HOJE).listar().itens}


def _abrir_duas_contas_com_o_mesmo_nome(repo, nome="Conta Dup"):
    for _ in range(2):
        f = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert f.solicitar_previa(nome=nome, tipo="caixa", saldo="0", data=data_de_abertura_sugerida(repo, lambda: HOJE)).ok
        assert f.confirmar().ok


def test_dt01_texto_editado_sem_nova_selecao_invalida_a_anterior_e_nenhuma_conta_e_alterada(tmp_path):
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
            assert "Selecionado: " + a.nome in c.selecionado.value
            # o operador digita o texto da Conta B sem confirmar a escolha: o value ainda é o da Conta A
            _digitar(c.selecao, rotulo[b.id])
            assert c.selecao.value == a.id
            nomes, antes = _nomes_das_contas(repo), _marcas(repo)
            c.novo_nome.value = "Nome Indevido"
            await c.renomear(None)
            assert _marcas(repo) == antes and _nomes_das_contas(repo) == nomes
            assert c.status.value == "Escolha um item da lista." and c.novo_nome.value == "Nome Indevido"   # recusa recuperável
            await c.inativar(None)
            await c.ativar(None)
            assert _marcas(repo) == antes and [i.ativo for i in AdaptadorContas(repo, hoje=lambda: HOJE).listar().itens] == [True] * len(nomes)
            # escolha explícita da Conta B: só ela é alterada
            _escolher(c.selecao, b.id)
            await c.selecionou(None)
            c.novo_nome.value = "Nome Correto"
            await c.renomear(None)
            depois = _nomes_das_contas(repo)
            assert depois[b.id] == "Nome Correto" and depois[a.id] == nomes[a.id]
            assert {k: v for k, v in depois.items() if k not in (a.id, b.id)} == {k: v for k, v in nomes.items() if k not in (a.id, b.id)}
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_dt01_nomes_duplicados_seguem_distinguiveis_e_o_texto_nunca_vira_identificador(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            _abrir_duas_contas_com_o_mesmo_nome(repo)
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            c.carregar()
            dup = [i for i in c.itens if i.nome == "Conta Dup"]
            assert len(dup) == 2
            rotulos = {o.key: o.text for o in c.selecao.options}
            assert rotulos[dup[0].id] != rotulos[dup[1].id] and "(1)" in rotulos[dup[0].id] + rotulos[dup[1].id]
            _escolher(c.selecao, dup[1].id)
            await c.selecionou(None)
            # texto igual ao rótulo da OUTRA conta homônima, sem escolher: nada é inferido a partir do texto
            _digitar(c.selecao, rotulos[dup[0].id])
            antes = _marcas(repo)
            c.novo_nome.value = "Renomeada"
            await c.renomear(None)
            assert _marcas(repo) == antes and {i.nome for i in c.itens if i.id in (dup[0].id, dup[1].id)} == {"Conta Dup"}
            _escolher(c.selecao, dup[0].id)
            await c.selecionou(None)
            await c.renomear(None)
            nomes = _nomes_das_contas(repo)
            assert nomes[dup[0].id] == "Renomeada" and nomes[dup[1].id] == "Conta Dup"
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_dt01_tipo_da_conta_editado_invalida_a_escolha_e_a_previa_e_a_abertura_limpa_texto_e_valor(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            c.nome.value, c.saldo.value = "Conta Tipo", "10,00"
            _escolher(c.tipo, "caixa")
            _digitar(c.tipo, "Banco")                              # texto de outro tipo, sem escolher
            antes = _marcas(repo)
            await c.gerar_previa(None)
            assert c.status.value == "Escolha o tipo da conta." and not c.fluxo.tem_previa and c.btn_confirmar.disabled
            assert _marcas(repo) == antes
            for texto in ("", "xyz arbitrario", "../caixa"):        # digitação arbitrária nunca é tratada como identificador
                _digitar(c.tipo, texto)
                await c.gerar_previa(None)
                assert c.status.value == "Escolha o tipo da conta." and not c.fluxo.tem_previa, texto
            c.tipo.value, c.tipo.text = "invalido", "invalido"      # valor fora das opções
            await c.gerar_previa(None)
            assert c.status.value == "Escolha o tipo da conta." and _marcas(repo) == antes
            _escolher(c.tipo, "banco")                             # escolha explícita
            await c.gerar_previa(None)
            assert c.fluxo.tem_previa and c.btn_confirmar.disabled is False and "Banco" in c.previa.value
            # editar o texto do tipo invalida a prévia (o evento de texto não mexe no value do controle)
            _digitar(c.tipo, "Banc")
            await c.tipo.on_text_change(SimpleNamespace(data="Banc"))
            assert not c.fluxo.tem_previa and c.btn_confirmar.disabled and c.tipo.text == "Banc"
            _escolher(c.tipo, "banco")
            await c.gerar_previa(None)
            await c.confirmar(None)
            assert c.status.color == tema.SUCESSO, c.status.value
            nova = next(i for i in AdaptadorContas(repo, hoje=lambda: HOJE).listar().itens if i.nome == "Conta Tipo")
            assert nova.tipo == "Banco"
            assert c.tipo.value is None and c.tipo.text == "" and c.nome.value == "" and c.saldo.value == ""
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_dt01_evento_de_texto_da_selecao_atualiza_a_tela_sem_alterar_o_controle(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            c.carregar()
            a = c.itens[0]
            _escolher(c.selecao, a.id)
            await c.selecionou(None)
            assert (c.btn_inativar.visible or c.btn_ativar.visible) and a.nome in c.selecionado.value
            _digitar(c.selecao, "Ban")
            await c.selecao.on_text_change(SimpleNamespace(data="Ban"))
            assert c.selecionado.value == "Nenhum item selecionado" and not (c.btn_inativar.visible or c.btn_ativar.visible)
            assert c.selecao.value == a.id and c.selecao.text == "Ban"          # o controle não é tocado durante a digitação
            _escolher(c.selecao, a.id)                                         # voltar a escolher a mesma opção restaura a seleção
            await c.selecionou(None)
            assert a.nome in c.selecionado.value
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_dt01_selecao_continua_coerente_depois_de_renomear_e_o_teclado_foi_preservado(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            app.area_cadastros.mostrar(3)
            c = app.area_cadastros.contas
            c.carregar()
            a = c.itens[0]
            _escolher(c.selecao, a.id)
            await c.selecionou(None)
            c.novo_nome.value = "Renomeada Uma Vez"
            await c.renomear(None)
            assert c.status.value == "Nome da conta alterado."
            assert "Renomeada Uma Vez" in c.selecionado.value                  # a escolha sobrevive à renomeação (texto ressincronizado)
            c.novo_nome.value = "Renomeada Duas Vezes"
            await c.renomear(None)
            assert _nomes_das_contas(repo)[a.id] == "Renomeada Duas Vezes"
            for dd in (c.tipo, c.selecao):                                      # foco por Tab (ajustes finais) preservado
                assert dd.editable is True and dd.enable_filter is True and dd.on_text_change is not None
            assert c.tipo.on_select is not None and c.selecao.on_select is not None
        finally:
            repo.fechar()

    asyncio.run(fluxo())
