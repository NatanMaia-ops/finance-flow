"""FIN-02: Cadastros em lista com ações por registro, formulários recolhidos, busca e meios completos. Nenhum teste abre janela.

O que a tela faz é conferido também pelos serviços e pelo livro financeiro, nunca só pelo texto exibido.
"""
import asyncio
from dataclasses import replace

import flet as ft

from casa_v2.aplicacao.cadastros import ServicoMeiosPagamento
from casa_v2.interface.movimentacoes import cadastros_de_movimentacao
from casa_v2.tela_cadastros import NATUREZAS_OPCOES
from tests.apoio import gerador as g
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_cadastros_interface import _app

PIX, CHEQUE = g.uid("pix"), g.uid("cheque")
CONTA0 = g.uid("conta0")


def _rodar(c):
    return asyncio.run(c)


def _botoes(raiz, nome=None):
    return [b for b in _percorrer(raiz) if isinstance(b, (ft.Button, ft.OutlinedButton)) and (nome is None or b.content == nome)]


def _linha_de(secao, titulo):
    """O cartão da linha cujo texto principal é ``titulo``."""
    for c in secao.lista.controls:
        if titulo in _textos_visiveis(c):
            return c
    raise AssertionError(f"linha {titulo!r} nao encontrada")


def _clicar(botao):
    _rodar(botao.on_click(None))


def _secoes(area):
    return (area.fornecedores, area.categorias, area.contas)


# ------------------------------------------------------------------ formulários recolhidos e Novo
def test_formularios_comecam_recolhidos_e_novo_abre_so_o_de_cadastro(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        a = app.area_cadastros
        for s in (*_secoes(a), a.meios):
            assert s.modo is None and not s.painel_novo.visible and not s.painel_editar.visible
        for s in _secoes(a):
            _rodar(s.btn_novo.on_click(None))
            assert s.modo == "novo" and s.painel_novo.visible and not s.painel_editar.visible
            _rodar(s.btn_fechar_novo.on_click(None))
            assert s.modo is None and not s.painel_novo.visible
        _rodar(a.meios.btn_novo.on_click(None))
        assert a.meios.painel_novo.visible and not a.meios.painel_editar.visible
        assert [b.content for b in (a.fornecedores.btn_novo, a.categorias.btn_novo, a.contas.btn_novo, a.meios.btn_novo)] == [
            "Novo fornecedor", "Novo categoria", "Nova conta", "Novo meio"]
    finally:
        repo.fechar()


def test_nenhuma_acao_de_exclusao_e_oferecida_em_cadastros(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        a = app.area_cadastros
        a.mostrar(0)
        for i in range(5):
            a.mostrar(i)
            for s in a.secoes[i:i + 1]:
                for b in _botoes(s):
                    assert not any(p in str(b.content).lower() for p in ("exclu", "apag", "remov", "delet")), b.content
        for s in (*_secoes(a), a.meios):
            for modo in ("novo", "editar"):
                s.modo = modo
                s._aplicar_modo()
                assert not any(p in str(b.content).lower() for b in _botoes(s.painel_novo) + _botoes(s.painel_editar)
                               for p in ("exclu", "apag", "remov"))
    finally:
        repo.fechar()


# ------------------------------------------------------------------ ações por registro (fornecedores, categorias, contas)
def test_editar_na_linha_abre_o_formulario_com_o_nome_atual_e_salvar_renomeia_sem_tocar_no_historico(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        s = app.area_cadastros.fornecedores
        antes = repo.carregar().ledger
        alvo = s.itens[0]
        _clicar(_botoes(_linha_de(s, alvo.titulo), "Editar")[0])
        assert s.modo == "editar" and s.painel_editar.visible and not s.painel_novo.visible
        assert s.selecao.value == alvo.id and s.novo_nome.value == alvo.nome
        s.novo_nome.value = "  Fornecedor Renomeado "
        _rodar(s.renomear(None))
        depois = repo.carregar().ledger
        assert next(f for f in depois.fornecedores if f.id == alvo.id).nome == "Fornecedor Renomeado"
        assert replace(depois, fornecedores=antes.fornecedores) == antes                   # obrigações e pagamentos intactos
        assert [f.id for f in depois.fornecedores] == [f.id for f in antes.fornecedores]    # ids e ordem preservados
    finally:
        repo.fechar()


def test_inativar_e_reativar_pela_linha_mostram_a_mensagem_na_lista_e_chegam_aos_formularios_financeiros(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        s = app.area_cadastros.fornecedores
        alvo = s.itens[0]
        opcoes = lambda: {f.id for f in cadastros_de_movimentacao(repo).fornecedores}
        assert alvo.id in opcoes()
        _clicar(_botoes(_linha_de(s, alvo.titulo), "Inativar")[0])
        assert not next(f for f in repo.carregar().ledger.fornecedores if f.id == alvo.id).ativo
        assert s.status.value == "Cadastro inativado." and s.slots["lista"].controls == [s.status]
        assert alvo.id not in opcoes()
        assert _botoes(_linha_de(s, alvo.titulo), "Inativar") == [] and len(_botoes(_linha_de(s, alvo.titulo), "Reativar")) == 1
        _clicar(_botoes(_linha_de(s, alvo.titulo), "Reativar")[0])
        assert next(f for f in repo.carregar().ledger.fornecedores if f.id == alvo.id).ativo and alvo.id in opcoes()
    finally:
        repo.fechar()


def test_busca_filtra_a_lista_e_avisa_quando_nada_combina(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        for s in _secoes(app.area_cadastros):
            total = len(s.lista.controls)
            alvo = s.itens[0].titulo
            s.busca.value = alvo.upper()
            _rodar(s.buscou(None))
            assert 1 <= len(s.lista.controls) <= total and alvo in _textos_visiveis(s.lista)
            s.busca.value = "zzz-nada-assim"
            _rodar(s.buscou(None))
            assert "Nenhum resultado para a busca." in _textos_visiveis(s.lista) and len(s.lista.controls) == 1
            s.busca.value = ""
            _rodar(s.buscou(None))
            assert len(s.lista.controls) == total
    finally:
        repo.fechar()


def test_conta_so_edita_o_nome_e_o_extrato_abre_no_alto_recolhendo_os_formularios(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        c = app.area_cadastros.contas
        alvo = next(i for i in c.itens if i.id == CONTA0)
        _clicar(_botoes(_linha_de(c, alvo.titulo), "Editar")[0])
        assert c.modo == "editar" and c.novo_nome.value == alvo.nome and c._selecao_id() == CONTA0
        rotulos = [str(x.label) for x in _percorrer(c.painel_editar) if isinstance(x, ft.TextField)]
        assert [r for r in rotulos if "saldo" in r.lower()] == ["Novo saldo inicial (R$)"]   # RC-04: só a correção com motivo
        assert not any("data" in r.lower() for r in rotulos)                                 # a data de abertura não se edita
        _clicar(_botoes(_linha_de(c, alvo.titulo), "Extrato")[0])
        assert c.modo is None and not c.painel_novo.visible and not c.painel_editar.visible
        assert c.extrato.container.visible and c.extrato.conta_id == CONTA0 and c.extrato.extrato is not None
        corpo = app.area_cadastros.secoes[3]
        ordem = [x for x in corpo.controls if isinstance(x, ft.Container)]
        assert ordem.index(c.extrato.container) == ordem.index(c.painel_editar) + 1          # logo depois dos formulários recolhidos
        assert ordem.index(c.extrato.container) < len(ordem) - 1                              # e antes da lista de contas
        _rodar(c.extrato.fechar(None))
        assert not c.extrato.container.visible
    finally:
        repo.fechar()


def test_extrato_continua_igual_ao_servico_depois_de_editar_e_inativar_a_conta(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        c = app.area_cadastros.contas
        alvo = next(i for i in c.itens if i.id == CONTA0)
        _clicar(_botoes(_linha_de(c, alvo.titulo), "Extrato")[0])
        antes = c.extrato.extrato
        _clicar(_botoes(_linha_de(c, alvo.titulo), "Inativar")[0])
        assert not next(x for x in repo.carregar().ledger.contas if x.id == CONTA0).ativo
        depois = c.extrato.extrato                                                          # relido por carregar()
        assert depois.saldo_atual == antes.saldo_atual and [l.saldo for l in depois.linhas] == [l.saldo for l in antes.linhas]
        assert depois.situacao != antes.situacao
    finally:
        repo.fechar()


# ------------------------------------------------------------------ meios de pagamento
def test_meios_oferecem_editar_so_para_o_comum_e_inativar_para_todos(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        por_nome = {i.nome: i for i in m.itens}
        for item in m.itens:
            linha = next(c for c in m.lista.controls if item.nome in _textos_visiveis(c))
            textos = [b.content for b in _botoes(linha)]
            assert ("Editar" in textos) is item.editavel
            assert ("Reativar" if not item.ativo else "Inativar") in textos
        assert por_nome["Cheque"].editavel is False and por_nome["PIX"].editavel is False
        assert por_nome["PIX"].padrao and "padrão do sistema" in por_nome["PIX"].observacao.lower()
    finally:
        repo.fechar()


def test_novo_meio_pela_tela_cadastra_comum_ativo_e_recusa_nome_repetido_ou_de_cheque(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        _rodar(m.btn_novo.on_click(None))
        m.nome.value, m.natureza.value = "  Vale refeição ", "saida"
        _rodar(m.cadastrar(None))
        novo = next(x for x in repo.carregar().ledger.meios if x.nome == "Vale refeição")
        assert (novo.natureza, novo.ativo, novo.tipo_instrumento) == ("saida", True, "comum")
        assert m.status.value == "Meio de pagamento cadastrado." and m.nome.value == ""
        n = len(repo.carregar().ledger.meios)
        for ruim, trecho in (("  VALE refeição ", "Já existe um meio de pagamento"), ("pix", "meio padrão do sistema"), ("  dinheiro ", "meio padrão do sistema"), ("CHEQUE", "Cheque ainda não"), ("  ", "nválido")):
            m.nome.value = ruim
            _rodar(m.cadastrar(None))
            assert trecho in m.status.value and len(repo.carregar().ledger.meios) == n and m.nome.value == ruim
        m.nome.value, m.natureza.value = "Sem natureza", None
        _rodar(m.cadastrar(None))
        assert "Escolha o que o meio faz" in m.status.value and len(repo.carregar().ledger.meios) == n
    finally:
        repo.fechar()


def test_editar_meio_renomeia_e_a_natureza_so_muda_enquanto_nao_foi_usado(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        _rodar(m.btn_novo.on_click(None))
        m.nome.value, m.natureza.value = "Depósito", "ambos"
        _rodar(m.cadastrar(None))
        livre = next(i for i in m.itens if i.nome == "Depósito")
        _clicar(_botoes(next(c for c in m.lista.controls if "Depósito" in _textos_visiveis(c)), "Editar")[0])
        assert m.modo == "editar" and m.painel_editar.visible and not m.painel_novo.visible and m.novo_nome.value == "Depósito"
        assert m.nova_natureza.disabled is False and m.nova_natureza.value == "ambos"
        m.nova_natureza.value = "entrada"
        _rodar(m.alterar_natureza(None))
        assert next(x for x in repo.carregar().ledger.meios if x.id == livre.id).natureza == "entrada"
        m.novo_nome.value = "Depósito bancário"
        _rodar(m.renomear(None))
        assert next(x for x in repo.carregar().ledger.meios if x.id == livre.id).nome == "Depósito bancário"
        # depois de usado, a natureza fica travada (o nome continua editável)
        from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
        from tests.conftest import op
        from tests.test_cadastros_interface import HOJE
        ServicoMovimentacoes(repo, hoje=lambda: HOJE).registrar_entrada(
            operation_id=op(910), conta_id=CONTA0, meio_id=livre.id, data=HOJE, valor_centavos=100, descricao="uso")
        m.carregar()
        _clicar(_botoes(next(c for c in m.lista.controls if "Depósito bancário" in _textos_visiveis(c)), "Editar")[0])
        assert m.nova_natureza.disabled is True and m.btn_salvar_natureza.disabled is True and "já foi usado" in m.aviso_natureza.value
        antes = next(x for x in repo.carregar().ledger.meios if x.id == livre.id)
        m.nova_natureza.value = "saida"
        _rodar(m.alterar_natureza(None))
        assert next(x for x in repo.carregar().ledger.meios if x.id == livre.id) == antes
        assert "movimentações" in m.status.value
    finally:
        repo.fechar()


def test_inativar_meio_pela_linha_tira_das_opcoes_e_nao_altera_o_historico(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        antes = repo.carregar().ledger
        opcoes = lambda: {x.id for x in cadastros_de_movimentacao(repo).meios_pagamento}
        assert PIX in opcoes()
        _clicar(_botoes(next(c for c in m.lista.controls if "PIX" in _textos_visiveis(c)), "Inativar")[0])
        depois = repo.carregar().ledger
        assert not next(x for x in depois.meios if x.id == PIX).ativo and PIX not in opcoes()
        assert replace(depois, meios=antes.meios) == antes and m.status.value == "Meio inativado."
        _clicar(_botoes(next(c for c in m.lista.controls if "PIX" in _textos_visiveis(c)), "Reativar")[0])
        assert PIX in opcoes()
    finally:
        repo.fechar()


def test_meio_continua_com_a_inicializacao_de_padroes_e_a_busca(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        app.area_cadastros.mostrar(4)
        assert not m.btn.disabled and m.btn in _botoes(app.area_cadastros.secoes[4])          # padrões ainda faltam na demo
        m.busca.value = "boleto"
        _rodar(m.buscou(None))
        assert len(m.lista.controls) == 1 and "Boleto" in _textos_visiveis(m.lista)
        m.busca.value = "xyz"
        _rodar(m.buscou(None))
        assert "Nenhum resultado para a busca." in _textos_visiveis(m.lista)
        assert {k for k, _ in NATUREZAS_OPCOES} == {"ambos", "saida", "entrada"}
    finally:
        repo.fechar()


def test_cadastros_monta_em_largura_normal_e_reduzida_com_um_formulario_aberto(tmp_path):
    for largura in (1280, 700):
        (tmp_path / str(largura)).mkdir()
        repo, pagina, app = _app(tmp_path / str(largura), com_inicio=True, largura=largura)
        try:
            a = app.area_cadastros
            a.ajustar_largura(largura)
            for s in (a.fornecedores, a.categorias):
                for modo in ("novo", "editar", None):
                    s.modo = modo
                    s._aplicar_modo()
                    assert s.par.controle.visible is (modo is not None)
                    assert s.par.lado_a_lado is (largura >= 900)
            a.mostrar(4)
            _rodar(a.meios.btn_novo.on_click(None))
        finally:
            repo.fechar()


def test_meio_novo_inativado_e_reativado_chega_aos_formularios_e_o_servico_tambem_recusa(tmp_path):
    from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes
    from casa_v2.interface.submissao import Intencao
    from casa_v2.navegacao import MODULO_CADASTROS
    from tests.test_cadastros_interface import HOJE

    async def fluxo():
        repo, pagina, app = _app(tmp_path, com_inicio=True)
        try:
            await app.selecionar_modulo(MODULO_CADASTROS)
            m, entrada = app.area_cadastros.meios, app.form_entrada
            chaves = lambda: {o.key for o in entrada.meio.options}
            m.nome.value, m.natureza.value = "Depósito", "ambos"
            await m.cadastrar(None)
            novo = next(i for i in m.itens if i.nome == "Depósito")
            assert novo.id in chaves()                                           # a lista de meios das entradas foi relida
            await _alternar_meio(m, "Depósito", "Inativar")
            assert novo.id not in chaves()
            d = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE).registrar_entrada(
                Intencao(), conta_id=CONTA0, meio_id=novo.id, data="13/10/2026", valor="10,00", descricao="x")
            assert not d.ok and "meio está inativo" in d.mensagem
            await _alternar_meio(m, "Depósito", "Reativar")
            assert novo.id in chaves()
        finally:
            repo.fechar()
    asyncio.run(fluxo())


async def _alternar_meio(m, nome, acao):
    linha = next(c for c in m.lista.controls if nome in _textos_visiveis(c))
    await _botoes(linha, acao)[0].on_click(None)


def test_renomear_so_a_caixa_do_proprio_nome_e_aceito_e_o_estado_visto_e_exigido_em_todas_as_edicoes(tmp_path):
    import pytest
    from casa_v2.dominio import domain
    from casa_v2.persistencia.repositorio import RevisaoDesatualizada
    from tests.conftest import op
    from tests.apoio import demo_consultas_financeiras as demo

    repo = demo.preparar_repositorio_demo(tmp_path)
    try:
        svc = ServicoMeiosPagamento(repo)
        pre = lambda: (lambda l: {"esperado_revisao": l.revisao, "esperado_cabeca": l.cabeca})(svc.listar_meios())
        livre = svc.cadastrar_meio(operation_id=op(700), nome="Vale", natureza="ambos").dados["meio_id"]
        svc.renomear_meio(operation_id=op(701), meio_id=livre, nome="VALE", **pre())              # o próprio nome não conta como repetido
        assert next(x for x in repo.carregar().ledger.meios if x.id == livre).nome == "VALE"
        velho = pre()
        svc.alterar_situacao_meio(operation_id=op(702), meio_id=livre, ativo=False, **velho)
        for chamada in (
            lambda: svc.renomear_meio(operation_id=op(703), meio_id=livre, nome="Vale Z", **velho),
            lambda: svc.alterar_situacao_meio(operation_id=op(704), meio_id=livre, ativo=True, **velho),
            lambda: svc.alterar_natureza_meio(operation_id=op(705), meio_id=livre, natureza="entrada", **velho),
        ):
            with pytest.raises(RevisaoDesatualizada):
                chamada()
        with pytest.raises(domain.ValidationError):
            svc.alterar_natureza_meio(operation_id=op(706), meio_id=livre, natureza=None, **pre())
    finally:
        repo.fechar()


def test_abrir_ou_fechar_formulario_encerra_a_mensagem_da_acao_anterior(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        s = app.area_cadastros.fornecedores
        _rodar(s.btn_novo.on_click(None))
        s.nome.value = "   "
        _rodar(s.cadastrar(None))
        assert s.status.visible and s.status.value
        _rodar(s.btn_fechar_novo.on_click(None))
        assert s.status.value == "" and not s.status.visible and s.slots["cadastro"].controls == []
        _clicar(_botoes(_linha_de(s, s.itens[0].titulo), "Inativar")[0])
        assert s.status.visible                                            # mensagem da ação na linha, na lista
        _clicar(_botoes(_linha_de(s, s.itens[1].titulo), "Editar")[0])
        assert s.status.value == "" and not s.status.visible and not s.slots["lista"].visible    # a edição não herda a mensagem
        m = app.area_cadastros.meios
        _rodar(m.btn_novo.on_click(None))
        m.nome.value = "CHEQUE"
        _rodar(m.cadastrar(None))
        assert m.status.visible
        _rodar(m.btn_fechar_novo.on_click(None))
        assert m.status.value == "" and not m.status.visible
        m.nome.value = "pix"
        _rodar(m.btn_novo.on_click(None))
        _rodar(m.cadastrar(None))
        assert m.status.visible
        m.nome.value = "Depósito"
        _rodar(m.cadastrar(None))
        assert m.status.visible
        _clicar(_botoes(next(c for c in m.lista.controls if "Depósito" in _textos_visiveis(c)), "Editar")[0])
        assert m.status.value == "" and not m.status.visible
    finally:
        repo.fechar()
