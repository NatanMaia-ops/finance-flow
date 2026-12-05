"""M3.2: interface das movimentações (entrada, obrigação, histórico de entradas e pagamento a partir das pendências).

Dados sintéticos do banco da demonstração do C2 (``demo_consultas_financeiras``), relógio fixo em 13/10/2026. Nenhum teste
abre janela: ``Pagina`` é o substituto usado pelos testes de tela. O que a tela mostra é conferido também pelos serviços e
pelo livro financeiro, e nunca só pelo texto exibido.
"""
import asyncio
from dataclasses import replace
from datetime import date

import flet as ft
import pytest

from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.formatacao import converter_reais
from casa_v2.interface.mensagens import traduzir
from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes, FluxoPagamentoFornecedor, cadastros_de_movimentacao
from casa_v2.interface.submissao import Intencao
from casa_v2.dominio import domain
from casa_v2.navegacao import AplicacaoCasaDoLeite, MODULO_MOVIMENTACOES, MODULO_PENDENCIAS
from casa_v2.tela_financeiro import TelaFinanceiro
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 10, 13)
CONTA_CAIXA, CONTA_BANCO, PIX, BOLETO, CHEQUE = (g.uid(n) for n in ("conta0", "conta1", "pix", "boleto", "cheque"))
FORN_ATIVO, FORN_INATIVO, CATEGORIA = g.uid("forn3"), g.uid("forn4"), g.uid("cat2")


def _repo(tmp_path):
    return demo.preparar_repositorio_demo(tmp_path)


def _saldo(repo, conta_id):
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    return next(c.saldo_real_centavos for c in pos.contas if c.conta_id == conta_id)


def _aberto(repo, obrigacao_id):
    vis = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias()
    return next(i for i in vis.itens if i.obrigacao_id == obrigacao_id)


def _entrada(adaptador, **mudancas):
    dados = dict(conta_id=CONTA_BANCO, meio_id=PIX, data="13/10/2026", valor="150,00", descricao="Venda sintética")
    dados.update(mudancas)
    return adaptador.registrar_entrada(Intencao(), **dados)


def _obrigacao(adaptador, **mudancas):
    dados = dict(fornecedor_id=FORN_ATIVO, categoria_id=CATEGORIA, descricao="Compra sintética", valor="500,00",
                 data_origem="10/10/2026", vencimento="30/10/2026", condicao="20 dias")
    dados.update(mudancas)
    return adaptador.criar_obrigacao(Intencao(), **dados)


# --------------------------------------------------------------------------------------------- opções elegíveis
def test_opcoes_elegiveis_nao_oferecem_cheque_inativos_nem_meio_de_outra_natureza(tmp_path):
    repo = _repo(tmp_path)
    try:
        cad = cadastros_de_movimentacao(repo)
        assert {o.id for o in cad.contas} == {CONTA_CAIXA, CONTA_BANCO}
        assert {o.id for o in cad.meios_entrada} == {PIX}                 # boleto é só de saída; cheque nunca
        assert {o.id for o in cad.meios_pagamento} == {PIX, BOLETO}       # sem cheque
        assert FORN_INATIVO not in {o.id for o in cad.fornecedores} and FORN_ATIVO in {o.id for o in cad.fornecedores}
        assert CHEQUE not in {o.id for o in cad.meios_entrada + cad.meios_pagamento}
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- entrada
def test_entrada_valida_soma_ao_saldo_aparece_no_historico_e_e_conferida_no_livro(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE)
        antes = _saldo(repo, CONTA_BANCO)
        d = _entrada(ad, valor="1.234,56")
        assert d.ok and "R$ 1.234,56" in d.mensagem and d.recarregar
        assert _saldo(repo, CONTA_BANCO) == antes + 123_456
        ledger = repo.carregar().ledger
        nova = [e for e in ledger.entradas if e.descricao == "Venda sintética"]
        assert len(nova) == 1 and nova[0].valor == domain.Decimal("1234.56") and nova[0].conta_id == CONTA_BANCO
        vis = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_entradas(conta_id=CONTA_BANCO)
        assert vis.quantidade == 2 and vis.itens[-1].valor == "R$ 1.234,56" and vis.itens[-1].meio == "PIX"
        assert vis.total_centavos == sum(i.valor_centavos for i in vis.itens)
    finally:
        repo.fechar()


@pytest.mark.parametrize("valor", ["", "abc", "1,234", "-5,00", "1e3", "0", "0,00", "10,999"])
def test_entrada_com_valor_invalido_e_recusada_sem_rastro(tmp_path, valor):
    repo = _repo(tmp_path)
    try:
        antes = _marcas(repo)
        d = _entrada(AdaptadorMovimentacoes(repo, hoje=lambda: HOJE), valor=valor)
        assert not d.ok and d.nivel in ("erro", "aviso") and "Traceback" not in d.mensagem
        assert _marcas(repo) == antes
    finally:
        repo.fechar()


@pytest.mark.parametrize("mudanca, trecho", [
    ({"data": "14/10/2026"}, "data da entrada não pode ser futura"),
    ({"data": "31/02/2026"}, "Data inexistente"),
    ({"data": "13-10-2026"}, "dd/mm/aaaa"),
    ({"descricao": "   "}, "Informe a descrição"),
    ({"meio_id": BOLETO}, "só serve para pagamentos"),             # meio exclusivo de saída: o domínio recusa no commit
    ({"meio_id": CHEQUE}, "cheque"),
    ({"conta_id": None}, "Escolha a conta"),
    ({"meio_id": None}, "Escolha o meio"),
])
def test_entrada_recusada_mostra_mensagem_clara_e_nao_deixa_rastro(tmp_path, mudanca, trecho):
    repo = _repo(tmp_path)
    try:
        antes = _marcas(repo)
        d = _entrada(AdaptadorMovimentacoes(repo, hoje=lambda: HOJE), **mudanca)
        assert not d.ok and trecho in d.mensagem
        assert "ValidationError" not in d.mensagem and "domain" not in d.mensagem
        assert _marcas(repo) == antes
    finally:
        repo.fechar()


def test_entrada_envio_em_andamento_e_ignorado_e_repeticao_do_mesmo_pedido_nao_duplica(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        ocupada = Intencao()
        assert ocupada._trava.acquire(blocking=False)                      # um envio desta intenção já está rodando
        d = ad.registrar_entrada(ocupada, conta_id=CONTA_BANCO, meio_id=PIX, data="13/10/2026", valor="10,00",
                                 descricao="duplicada")
        assert not d.ok and "em andamento" in d.mensagem and _marcas(repo) == antes
        ocupada._trava.release()

        mesma = Intencao()                                                  # a mesma intenção repetida: replay
        args = dict(conta_id=CONTA_BANCO, meio_id=PIX, data="13/10/2026", valor="10,00", descricao="uma vez")
        assert ad.registrar_entrada(mesma, **args).ok
        d2 = ad.registrar_entrada(mesma, **args)
        assert d2.ok and "já tinha sido registrada" in d2.mensagem
        assert sum(1 for e in repo.carregar().ledger.entradas if e.descricao == "uma vez") == 1
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- obrigação
def test_obrigacao_nao_e_saida_aparece_nas_pendencias_e_aceita_divida_preexistente(tmp_path):
    repo = _repo(tmp_path)
    try:
        ad = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE)
        consultas = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
        saldos = (_saldo(repo, CONTA_CAIXA), _saldo(repo, CONTA_BANCO))
        total_antes = consultas.consultar_pendencias().total_pendencias_fornecedores_centavos
        d = _obrigacao(ad, valor="1.000,50")
        assert d.ok and "Nenhum pagamento foi feito" in d.mensagem
        assert (_saldo(repo, CONTA_CAIXA), _saldo(repo, CONTA_BANCO)) == saldos          # criar não mexe em saldo
        vis = consultas.consultar_pendencias()
        assert vis.total_pendencias_fornecedores_centavos == total_antes + 100_050
        nova = next(i for i in vis.itens if i.descricao == "Compra sintética")
        assert nova.saldo_aberto_centavos == 100_050 and nova.condicao == "20 dias"
        # dívida preexistente: origem antes do corte da operação é aceita (o valor é o que ainda falta pagar)
        antiga = _obrigacao(ad, descricao="Dívida antiga", data_origem="15/12/2025", vencimento="15/01/2026")
        assert antiga.ok
    finally:
        repo.fechar()


@pytest.mark.parametrize("mudanca, trecho", [
    ({"vencimento": "01/10/2026"}, "vencimento não pode ser anterior"),
    ({"data_origem": "14/10/2026", "vencimento": "20/10/2026"}, "origem da obrigação não pode ser futura"),
    ({"fornecedor_id": FORN_INATIVO}, "fornecedor está inativo"),
    ({"descricao": ""}, "Informe a descrição"),
    ({"condicao": " "}, "Informe a condição"),
    ({"valor": "0,00"}, "Valor inválido"),
    ({"fornecedor_id": None}, "Escolha o fornecedor"),
    ({"categoria_id": None}, "Escolha a categoria"),
])
def test_obrigacao_recusada_mostra_mensagem_clara_e_nao_deixa_rastro(tmp_path, mudanca, trecho):
    repo = _repo(tmp_path)
    try:
        antes = _marcas(repo)
        d = _obrigacao(AdaptadorMovimentacoes(repo, hoje=lambda: HOJE), **mudanca)
        assert not d.ok and trecho in d.mensagem and _marcas(repo) == antes
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- pagamento (parcial e total)
def _previa(fluxo, ob, valor, *, conta=CONTA_BANCO, meio=PIX, data="13/10/2026"):
    return fluxo.solicitar_previa(obrigacao_id=ob, conta_id=conta, meio_id=meio, data=data, valor=valor)


def test_pagamento_parcial_e_depois_total_quitam_e_batem_com_o_livro(tmp_path):
    repo = _repo(tmp_path)
    try:
        ob = g.uid("ob_hoje")                                              # R$ 1.450,00 em aberto
        fluxo = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
        saldo0 = _saldo(repo, CONTA_BANCO)

        assert _previa(fluxo, ob, "450,00").ok
        r = fluxo.resumo
        assert r.valor == "R$ 450,00" and r.saldo_aberto == "R$ 1.450,00" and not r.quita and not r.exige_confirmacao
        d = fluxo.confirmar()
        assert d.ok and "Pagamento parcial" in d.mensagem and "R$ 450,00" in d.mensagem
        assert _saldo(repo, CONTA_BANCO) == saldo0 - 45_000
        assert _aberto(repo, ob).saldo_aberto_centavos == 100_000

        assert _previa(fluxo, ob, "1.000,00").ok and fluxo.resumo.quita
        d = fluxo.confirmar()
        assert d.ok and "quitada" in d.mensagem
        assert _saldo(repo, CONTA_BANCO) == saldo0 - 145_000
        quitada = _aberto(repo, ob)
        assert quitada.saldo_aberto_centavos == 0 and quitada.estado_codigo == "QUITADA"
        pagos = [p for p in repo.carregar().ledger.pagamentos if p.obrigacao_id == ob]
        assert sorted(p.valor for p in pagos) == [domain.Decimal("450.00"), domain.Decimal("1000.00")]
    finally:
        repo.fechar()


def test_confirmacao_de_saldo_negativo_e_exigida_e_vale_so_uma_vez(tmp_path):
    repo = _repo(tmp_path)
    try:
        ob = g.uid("ob_vencida")                                            # R$ 3.200,00; o caixa tem menos que isso
        fluxo = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        assert _previa(fluxo, ob, "3.200,00", conta=CONTA_CAIXA).ok
        assert fluxo.resumo.exige_confirmacao and "saldo da conta ficará negativo" in fluxo.resumo.aviso
        d = fluxo.confirmar()                                               # sem confirmar o saldo negativo
        assert not d.ok and "Confirme o saldo negativo" in d.mensagem and _marcas(repo) == antes
        d = fluxo.confirmar(confirmou_saldo_negativo=True)
        assert d.ok and "quitada" in d.mensagem
        assert _saldo(repo, CONTA_CAIXA) < 0
        d = fluxo.confirmar(confirmou_saldo_negativo=True)                  # a prévia foi consumida: nada é repetido
        assert not d.ok and "Gere a prévia" in d.mensagem
        assert sum(1 for p in repo.carregar().ledger.pagamentos if p.obrigacao_id == ob) == 1
    finally:
        repo.fechar()


def test_previa_obsoleta_e_recusada_sem_gravar_e_o_fluxo_pede_outra(tmp_path):
    repo = _repo(tmp_path)
    try:
        ob = g.uid("ob_hoje")
        fluxo = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
        assert _previa(fluxo, ob, "100,00").ok
        # outro lançamento muda a revisão do livro depois da prévia
        assert _entrada(AdaptadorMovimentacoes(repo, hoje=lambda: HOJE), descricao="muda a revisão").ok
        antes = _marcas(repo)
        d = fluxo.confirmar()
        assert not d.ok and d.previa_obsoleta and "nova prévia" in d.mensagem
        assert not fluxo.tem_previa and _marcas(repo) == antes
        assert _previa(fluxo, ob, "100,00").ok and fluxo.confirmar().ok     # com a prévia nova, passa
    finally:
        repo.fechar()


@pytest.mark.parametrize("valor, trecho", [
    ("1.450,01", "maior que o saldo em aberto"),
    ("0,00", "Valor inválido"),
    ("abc", "Valor inválido"),
])
def test_pagamento_recusa_valor_invalido_ou_acima_do_saldo_sem_gerar_previa(tmp_path, valor, trecho):
    repo = _repo(tmp_path)
    try:
        fluxo = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = _previa(fluxo, g.uid("ob_hoje"), valor)
        assert not d.ok and trecho in d.mensagem and not fluxo.tem_previa and _marcas(repo) == antes
        assert not fluxo.confirmar().ok                                      # sem prévia não há confirmação
    finally:
        repo.fechar()


@pytest.mark.parametrize("obrigacao, mudanca, trecho", [
    ("ob_quitada", {}, "já está quitada"),
    ("ob_cancelada", {}, "cancelada"),
    ("ob_hoje", {"meio": CHEQUE}, "cheque"),
    ("ob_hoje", {"data": "14/10/2026"}, "não pode ser futura"),
    ("ob_hoje", {"data": "30/09/2026"}, "anterior à origem da obrigação"),
])
def test_pagamento_recusado_pelo_servico_mesmo_com_formulario_valido(tmp_path, obrigacao, mudanca, trecho):
    repo = _repo(tmp_path)
    try:
        fluxo = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = _previa(fluxo, g.uid(obrigacao), "10,00", **mudanca)
        assert not d.ok and trecho in d.mensagem and _marcas(repo) == antes
    finally:
        repo.fechar()


# --------------------------------------------------------------------------------------------- mensagens
@pytest.mark.parametrize("texto, esperado", [
    ("obrigacao: quitada", "já está quitada"),
    ("pagamento: acima do saldo em aberto da obrigacao", "maior que o saldo em aberto"),
    ("pagamento: soma das partes ativas excede o valor da obrigação", "maior que o saldo em aberto"),
    ("entrada: data futura", "data da entrada"),
    ("entrada: meio exclusivo de saída", "só serve para pagamentos"),
    ("fornecedor: inativo", "fornecedor está inativo"),
    ("categoria: inativo", "categoria está inativa"),
    ("conta: inativo", "conta está inativa"),
    ("meio: cheque ou indicio de cheque nao e tratado nesta etapa", "cheque"),
    ("obrigacao: nao e de fornecedor", "não é de fornecedor"),
    ("entrada: anterior à abertura da conta", "anterior à abertura da conta"),
])
def test_recusas_dos_novos_servicos_viram_mensagens_sem_detalhe_interno(texto, esperado):
    t = traduzir(domain.ValidationError(texto))
    assert esperado in t.mensagem and texto not in t.mensagem and "ValidationError" not in t.mensagem


# --------------------------------------------------------------------------------------------- telas
def _app(tmp_path, largura=1280):
    repo = _repo(tmp_path)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _botoes(raiz, texto):
    return [c for c in _percorrer(raiz) if isinstance(c, (ft.Button, ft.OutlinedButton)) and c.content == texto]


def test_movimentacoes_tem_sub_abas_formularios_e_historico_sem_titulo_duplicado(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            assert not fin.barra_movimentacoes.visible                       # só existe dentro de Movimentações
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert fin.barra_movimentacoes.visible
            assert [b.content for b in fin.barra_movimentacoes.controls] == [          # D3: o Histórico é a visão principal e vem primeiro
                "Histórico", "Registrar entrada", "Registrar obrigação", "Transferências"]
            assert fin.indice_secao == 2 and fin.secoes[2].visible
            textos = _textos_visiveis(app.container_financeiro)
            assert sum("O período filtra a data do pagamento" in t for t in textos) == 1     # sem título duplicado
            assert "Entradas registradas" in textos and "Pagamentos registrados" in textos
            assert len(fin.lista_entradas.controls) == 1 and "1 entrada(s)" in fin.resumo_entradas.value

            await fin.sub_botoes[3].on_click(None)
            assert fin.indice_secao == 3 and fin.titulo_secao.value == "Movimentações" and fin.secoes[3].visible
            assert "Registrar entrada" in _textos_visiveis(app.container_financeiro)
            await fin.sub_botoes[4].on_click(None)
            assert fin.indice_secao == 4 and fin.secoes[4].visible and not fin.secoes[3].visible

            await app.selecionar_modulo(MODULO_PENDENCIAS)
            assert not fin.barra_movimentacoes.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_registra_entrada_atualiza_historico_e_posicao_e_limpa_so_o_que_identifica_o_lancamento(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            f, fin = app.form_entrada, app.financeiro
            assert f.data.value == "13/10/2026" and {o.key for o in f.meio.options} == {PIX}
            saldo0 = _saldo(repo, CONTA_BANCO)
            f.descricao.value, f.valor.value, f.conta.value, f.meio.value = "Venda de queijo", "2.500,00", CONTA_BANCO, PIX
            await f.registrar(None)
            assert "Entrada de R$ 2.500,00 registrada" in f.status.value and f.status.color == tema_sucesso()
            assert f.descricao.value == f.valor.value == "" and f.conta.value == CONTA_BANCO
            assert _saldo(repo, CONTA_BANCO) == saldo0 + 250_000
            assert len(fin.lista_entradas.controls) == 2 and "2 entrada(s)" in fin.resumo_entradas.value
            # a posição de Início foi reconsultada
            assert any(f"R$ {(_saldo(repo, CONTA_BANCO) + _saldo(repo, CONTA_CAIXA)) // 100:,}".replace(",", ".") in t
                       for t in _textos_cartoes(fin))
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def tema_sucesso():
    from casa_v2.interface import tema
    return tema.SUCESSO


def _textos_cartoes(fin):
    return [t for c in fin.cartoes_posicao for t in _textos_visiveis(c)]


def test_tela_entrada_com_erro_mantem_os_campos_preenchidos_e_nao_grava(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            f = app.form_entrada
            antes = _marcas(repo)
            f.descricao.value, f.valor.value, f.conta.value, f.meio.value = "Venda", "1,234", CONTA_BANCO, PIX
            await f.registrar(None)
            assert "Valor inválido" in f.status.value and f.status.color != tema_sucesso()
            assert (f.descricao.value, f.valor.value, f.conta.value) == ("Venda", "1,234", CONTA_BANCO)
            f.valor.value, f.data.value = "10,00", "14/10/2026"
            await f.registrar(None)
            assert "não pode ser futura" in f.status.value and f.valor.value == "10,00"
            assert _marcas(repo) == antes
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tela_registra_obrigacao_e_ela_aparece_em_pendencias_sem_mexer_no_saldo(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            f, fin = app.form_obrigacao, app.financeiro
            assert {o.key for o in f.fornecedor.options} == {g.uid(f"forn{i}") for i in range(4)}   # sem o inativo
            saldos = (_saldo(repo, CONTA_CAIXA), _saldo(repo, CONTA_BANCO))
            f.fornecedor.value, f.categoria.value = FORN_ATIVO, CATEGORIA
            f.descricao.value, f.valor.value, f.vencimento.value, f.condicao.value = "Frete de outubro", "800,00", "25/10/2026", "À vista"
            await f.registrar(None)
            assert "Obrigação de R$ 800,00 registrada" in f.status.value and f.descricao.value == f.valor.value == ""
            assert (_saldo(repo, CONTA_CAIXA), _saldo(repo, CONTA_BANCO)) == saldos
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            assert any("Frete de outubro" in t for t in _textos_visiveis(fin.lista_pendencias))
            assert len(fin.lista_pendencias.controls) == 9
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def _pagar_da_linha(fin, obrigacao_id):
    """Clica no botão Pagar da linha da obrigação (a linha é o contêiner que traz o botão e o texto da obrigação)."""
    itens = AdaptadorConsultasFinanceiras(fin.repo, hoje=lambda: HOJE).consultar_pendencias().itens
    descricao = next(i.descricao for i in itens if i.obrigacao_id == obrigacao_id)
    linha = next(c for c in fin.lista_pendencias.controls
                 if isinstance(c, ft.Container) and any(descricao in t for t in _textos_visiveis(c)))
    (botao,) = _botoes(linha, "Pagar")
    return botao


def test_pendencias_tem_pagar_so_nas_obrigacoes_em_aberto_e_a_tela_isolada_continua_so_de_consulta(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin = app.financeiro
            em_aberto = [i for i in AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias().itens
                         if i.em_aberto and i.saldo_aberto_centavos > 0 and i.estado_codigo != "CANCELADA"]
            assert len(_botoes(fin.lista_pendencias, "Pagar")) == len(em_aberto) > 0
            assert len(fin.lista_pendencias.controls) > len(em_aberto)          # há linhas sem Pagar (quitada, cancelada)
            assert not _botoes(_linha_de(fin, g.uid("ob_quitada")), "Pagar")
            assert not _botoes(_linha_de(fin, g.uid("ob_cancelada")), "Pagar")
            assert len(_botoes(_linha_de(fin, g.uid("ob_hoje")), "Pagar")) == 1
            # tela financeira sozinha (sem a aplicação): sem Pagar
            isolada = TelaFinanceiro(Pagina(), repo, hoje=lambda: HOJE)
            isolada.montar()
            assert not _botoes(isolada.lista_pendencias, "Pagar")
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_pagar_a_partir_da_linha_parcial_total_quita_e_atualiza_pendencias_posicao_e_historico(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            ob = g.uid("ob_hoje")
            assert not p.conteudo.visible
            saldo0, hist0 = _saldo(repo, CONTA_BANCO), len(repo.carregar().ledger.pagamentos)

            await _pagar_da_linha(fin, ob).on_click(None)                   # o painel abre com a obrigação escolhida
            assert p.conteudo.visible and "Energia Rural" in p.titulo.value and p.valor.value == "1.450,00"
            assert p.conteudo in fin.lista_pendencias.controls              # logo abaixo da linha escolhida
            assert {o.key for o in p.meio.options} == {PIX, BOLETO}         # sem cheque
            p.conta.value, p.meio.value, p.valor.value = CONTA_BANCO, PIX, "450,00"
            await p.mudou(None)
            assert p.btn_confirmar.disabled                                  # ainda sem prévia
            await p.gerar_previa(None)
            assert "Pagamento parcial" in p.previa.value and not p.btn_confirmar.disabled
            assert " e em " not in p.previa.value                           # data de hoje: não repete a mesma projeção
            await p.confirmar(None)
            assert "Pagamento parcial" in p.status.value and p.status.color == tema_sucesso()
            assert not p.contexto.visible and not p.formulario.visible      # só a mensagem e "Fechar"
            assert _saldo(repo, CONTA_BANCO) == saldo0 - 45_000
            assert _aberto(repo, ob).saldo_aberto_centavos == 100_000
            assert any("R$ 1.000,00" in t for t in _textos_visiveis(fin.lista_pendencias))   # pendências reconsultadas
            assert len(repo.carregar().ledger.pagamentos) == hist0 + 1

            await p.fechar(None)
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert len(fin.lista_historico.controls) == 7 + 1
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            await _pagar_da_linha(fin, ob).on_click(None)
            assert p.contexto.visible and p.formulario.visible and "Em aberto R$ 1.000,00" in p.contexto.value
            await p.btn_total.on_click(None)
            assert p.valor.value == "1.000,00"
            p.conta.value, p.meio.value = CONTA_BANCO, PIX
            await p.gerar_previa(None)
            assert "quita a obrigação" in p.previa.value
            await p.confirmar(None)
            assert "quitada" in p.status.value
            assert _aberto(repo, ob).saldo_aberto_centavos == 0 and _saldo(repo, CONTA_BANCO) == saldo0 - 145_000
            await p.fechar(None)
            assert not p.conteudo.visible and p.conteudo not in fin.lista_pendencias.controls
            assert len(_botoes(_linha_de(fin, ob), "Pagar")) == 0           # quitada: sem Pagar
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def _linha_de(fin, obrigacao_id):
    itens = AdaptadorConsultasFinanceiras(fin.repo, hoje=lambda: HOJE).consultar_pendencias().itens
    descricao = next(i.descricao for i in itens if i.obrigacao_id == obrigacao_id)
    return next(c for c in fin.lista_pendencias.controls
                if isinstance(c, ft.Container) and any(descricao in t for t in _textos_visiveis(c)))


def test_painel_de_pagamento_exige_confirmar_o_saldo_negativo_e_descarta_previa_obsoleta(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            ob = g.uid("ob_vencida")
            await _pagar_da_linha(fin, ob).on_click(None)
            p.conta.value, p.meio.value = CONTA_CAIXA, PIX                    # o caixa não cobre R$ 3.200,00
            await p.gerar_previa(None)
            assert p.saldo_negativo.visible and p.aviso_saldo.visible and p.btn_confirmar.disabled
            assert "saldo da conta ficará negativo" in p.aviso_saldo.value
            assert p.status.value == ""                                        # o aviso aparece uma vez só, em destaque
            antes = _marcas(repo)
            await p.confirmar(None)                                           # botão desabilitado na tela; o fluxo também recusa
            assert _marcas(repo) == antes
            p.saldo_negativo.value = True
            await p.mudou_confirmacao(None)
            assert not p.btn_confirmar.disabled

            # outro lançamento muda a revisão: a prévia fica obsoleta, nada é gravado e os campos continuam
            assert _entrada(AdaptadorMovimentacoes(repo, hoje=lambda: HOJE), descricao="mudança").ok
            antes = _marcas(repo)
            await p.confirmar(None)
            assert "nova prévia" in p.status.value and p.status.color != tema_sucesso()
            assert _marcas(repo) == antes and p.btn_confirmar.disabled and not p.saldo_negativo.value
            assert p.conta.value == CONTA_CAIXA and p.valor.value == "3.200,00"
            assert _aberto(repo, ob).saldo_aberto_centavos == 320_000

            await p.gerar_previa(None)                                         # prévia nova: confirma de novo e grava
            p.saldo_negativo.value = True
            await p.mudou_confirmacao(None)
            await p.confirmar(None)
            assert "quitada" in p.status.value and _aberto(repo, ob).saldo_aberto_centavos == 0
            assert _saldo(repo, CONTA_CAIXA) < 0
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_painel_recusa_recuperavel_mantem_os_campos(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            await _pagar_da_linha(fin, g.uid("ob_hoje")).on_click(None)
            p.conta.value, p.meio.value, p.valor.value, p.obs.value = CONTA_BANCO, PIX, "9.999,00", "nota 123"
            antes = _marcas(repo)
            await p.gerar_previa(None)
            assert "maior que o saldo em aberto" in p.status.value and p.btn_confirmar.disabled
            assert (p.valor.value, p.obs.value, p.conta.value) == ("9.999,00", "nota 123", CONTA_BANCO)
            assert _marcas(repo) == antes
            p.valor.value = "100,00"                                            # corrige e segue
            await p.gerar_previa(None)
            assert not p.btn_confirmar.disabled
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_estados_vazios_explicam_e_desabilitam_quando_nao_ha_opcao_elegivel(tmp_path):
    async def fluxo():
        repo = _repo(tmp_path)
        try:
            vazio = replace(g.base(), meios=(), fornecedores=(), categorias=())
            repo.fechar()
            repo = demo.RepositorioSqlite.criar(tmp_path / "vazio.sqlite", data_corte=g.CORTE)
            semear(repo, vazio)
            pagina = Pagina()
            app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
            app.montar()
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            e, o = app.form_entrada, app.form_obrigacao
            assert e.vazio.visible and "meio de recebimento" in e.vazio.value and e.btn.disabled
            assert o.vazio.visible and "fornecedor" in o.vazio.value and o.btn.disabled
            antes = _marcas(repo)
            await e.registrar(None)
            assert "Escolha a conta" in e.status.value          # mesmo com o botão desabilitado, o envio é recusado
            assert _marcas(repo) == antes
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_servico_continua_o_unico_caminho_de_escrita_da_interface_e_nao_usa_o_servico_experimental():
    import pathlib
    import casa_v2
    raiz = pathlib.Path(casa_v2.__file__).parent
    for nome in ("interface/movimentacoes.py", "tela_movimentacoes.py"):
        texto = (raiz / nome).read_text(encoding="utf-8")
        assert "ServicoFinanceiro" not in texto and "servicos import" not in texto, nome
        for proibido in ("sqlite3", ".execute(", "float(", "Decimal(", "calculations", "repo.executar"):
            assert proibido not in texto, (nome, proibido)
    assert converter_reais("1.234,56") == 123_456                              # centavos inteiros, nunca float
    assert isinstance(ServicoMovimentacoes, type)
