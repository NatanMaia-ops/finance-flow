"""FIN-02-R2: identidade dos meios padrão (nomes reservados) e falha de carregamento em Cadastros. Dados sintéticos.

A identidade do meio padrão é o NOME, porque o esquema não guarda a chave (limitação documentada em ``docs/FIN02_CADASTROS.md``).
As regras valem no serviço de aplicação; a interface só as reflete.
"""
import sqlite3
from dataclasses import replace

import pytest

from casa_v2.aplicacao.cadastros import MEIOS_PADRAO, NOMES_RESERVADOS, ServicoMeiosPagamento, chave_nome_meio
from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.dominio import domain
from casa_v2.interface.submissao import Intencao
from casa_v2.persistencia import testemunha
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_cadastros_interface import _app
from tests.test_c2_ajustes_interface import _textos_visiveis
from tests.test_fin02_interface import _botoes, _clicar, _rodar

NOMES = [nome for _, nome, _, _ in MEIOS_PADRAO]


@pytest.fixture
def rep(tmp_path):
    r = demo.preparar_repositorio_demo(tmp_path)
    ServicoMeiosPagamento(r).inicializar_meios_padrao(operation_id=op(1000))       # os oito padrão existem
    yield r
    r.fechar()


def _pre(svc):
    lista = svc.listar_meios()
    return {"esperado_revisao": lista.revisao, "esperado_cabeca": lista.cabeca}


def _estado(rep):
    e = rep.carregar()
    m = testemunha.ler(rep.caminho)
    return e.ledger, e.revisao, e.cabeca, (m.geracao, m.revisao, m.cabeca)


def _padrao(rep, nome):
    return next(m for m in rep.carregar().ledger.meios if chave_nome_meio(m.nome) == chave_nome_meio(nome))


def test_nomes_reservados_derivam_da_unica_definicao_dos_padroes():
    assert NOMES_RESERVADOS == {chave_nome_meio(n) for n in NOMES} and len(NOMES_RESERVADOS) == len(MEIOS_PADRAO) == 8


# ------------------------------------------------------------------ criação e renomeação para nome reservado
@pytest.mark.parametrize("nome", NOMES)
def test_criar_meio_personalizado_com_nome_padrao_e_recusado_em_qualquer_variacao(rep, nome):
    svc = ServicoMeiosPagamento(rep)
    antes = _estado(rep)
    for variacao in (nome, nome.upper(), nome.lower(), f"  {nome}  ", f"\t{nome.upper()} "):
        with pytest.raises(domain.ValidationError):
            svc.cadastrar_meio(operation_id=op(1010), nome=variacao, natureza="ambos")
    assert _estado(rep) == antes                                                   # nada mudou: Ledger, revisão, cabeça, testemunha


def test_personalizado_nao_pode_ser_renomeado_para_nome_reservado(rep):
    svc = ServicoMeiosPagamento(rep)
    vale = svc.cadastrar_meio(operation_id=op(1011), nome="Vale", natureza="ambos").dados["meio_id"]
    antes = _estado(rep)
    for nome in NOMES + [" PIX ", "cartão DE crédito"]:
        with pytest.raises(domain.ValidationError, match="reservado|cheque"):
            svc.renomear_meio(operation_id=op(1012), meio_id=vale, nome=nome, **_pre(svc))
    assert _estado(rep) == antes
    svc.renomear_meio(operation_id=op(1013), meio_id=vale, nome="Vale ticket", **_pre(svc))     # renomeação válida segue funcionando
    assert next(m for m in rep.carregar().ledger.meios if m.id == vale).nome == "Vale ticket"


# ------------------------------------------------------------------ padrão: só inativa e reativa
@pytest.mark.parametrize("nome", NOMES)
def test_meio_padrao_nao_muda_de_nome_nem_de_natureza_e_pode_inativar_e_reativar(rep, nome):
    svc = ServicoMeiosPagamento(rep)
    meio = _padrao(rep, nome)
    antes = _estado(rep)
    for novo in ("Outro nome", meio.nome, meio.nome.upper()):                       # inclusive o mesmo nome: não há alteração efetiva
        with pytest.raises(domain.ValidationError):
            svc.renomear_meio(operation_id=op(1020), meio_id=meio.id, nome=novo, **_pre(svc))
    for nat in ("entrada", "saida", "ambos"):
        with pytest.raises(domain.ValidationError):
            svc.alterar_natureza_meio(operation_id=op(1021), meio_id=meio.id, natureza=nat, **_pre(svc))
    assert _estado(rep) == antes
    assert _padrao(rep, nome) == meio                                              # tipo, natureza, nome e id intactos
    svc.alterar_situacao_meio(operation_id=op(1022), meio_id=meio.id, ativo=not meio.ativo, **_pre(svc))
    svc.alterar_situacao_meio(operation_id=op(1023), meio_id=meio.id, ativo=meio.ativo, **_pre(svc))
    assert _padrao(rep, nome) == meio


def test_recusa_de_renomear_padrao_nao_deixa_a_inicializacao_recriar_nada(rep):
    svc = ServicoMeiosPagamento(rep)
    pix = _padrao(rep, "PIX")
    with pytest.raises(domain.ValidationError):
        svc.renomear_meio(operation_id=op(1030), meio_id=pix.id, nome="Pix Banco", **_pre(svc))
    n = len(rep.carregar().ledger.meios)
    r = svc.inicializar_meios_padrao(operation_id=op(1031))
    assert r.dados["inseridos"] == [] and r.dados["incompativeis"] == [] and len(rep.carregar().ledger.meios) == n
    assert [m.nome for m in rep.carregar().ledger.meios if chave_nome_meio(m.nome) == "pix"] == ["PIX"]


def test_inicializacao_repetida_e_idempotente_e_o_mesmo_id_devolve_replay(rep):
    svc = ServicoMeiosPagamento(rep)
    n = len(rep.carregar().ledger.meios)
    primeira = svc.inicializar_meios_padrao(operation_id=op(1032))
    segunda = svc.inicializar_meios_padrao(operation_id=op(1033))
    assert primeira.dados["inseridos"] == segunda.dados["inseridos"] == [] and len(rep.carregar().ledger.meios) == n
    assert svc.inicializar_meios_padrao(operation_id=op(1032)).replay


def test_padrao_inativo_nao_e_recriado_nem_reativado_pela_inicializacao(rep):
    svc = ServicoMeiosPagamento(rep)
    dinheiro = _padrao(rep, "Dinheiro")
    svc.alterar_situacao_meio(operation_id=op(1040), meio_id=dinheiro.id, ativo=False, **_pre(svc))
    antes = rep.carregar().ledger.meios
    r = svc.inicializar_meios_padrao(operation_id=op(1041))
    assert r.dados["inseridos"] == [] and "Dinheiro" in r.dados["ja_existentes"] and r.dados["incompativeis"] == []
    assert rep.carregar().ledger.meios == antes and _padrao(rep, "Dinheiro").ativo is False
    assert len([m for m in rep.carregar().ledger.meios if chave_nome_meio(m.nome) == "dinheiro"]) == 1


def test_padrao_ausente_continua_sendo_incluido_com_a_definicao_do_padrao(tmp_path, repo):
    semear(repo, g.base())                                                         # só PIX, Boleto e Cheque
    svc = ServicoMeiosPagamento(repo)
    r = svc.inicializar_meios_padrao(operation_id=op(1042))
    assert len(r.dados["inseridos"]) == 5 and r.dados["incompativeis"] == []
    for _, nome, natureza, tipo in MEIOS_PADRAO:
        m = next(x for x in repo.carregar().ledger.meios if x.nome == nome)
        assert (m.natureza, m.tipo_instrumento, m.ativo) == (natureza, tipo, True) or nome in ("PIX", "Boleto", "Cheque")


# ------------------------------------------------------------------ registro preexistente incompatível
def _com_incompativel(repo):
    semear(repo, g.base())
    ruim = domain.MeioPagamento(g.uid("dinheiro-ruim"), "dinheiro", "entrada", True, "comum")      # nome reservado, conteúdo diferente
    repo.executar(operation_id=op(1050), tipo="carga_sintetica", request_hash="c" * 64,
                  transformar=lambda led: (replace(led, meios=led.meios + (ruim,)), {}))
    return ruim


def test_registro_com_nome_reservado_e_conteudo_diferente_nao_vale_como_padrao_e_nao_e_corrigido(repo):
    ruim = _com_incompativel(repo)
    svc = ServicoMeiosPagamento(repo)
    item = next(m for m in svc.listar_meios().itens if m.id == ruim.id)
    assert item.incompativel_padrao is True and item.padrao is False
    assert next(m for m in svc.listar_meios().itens if m.nome == "PIX").padrao is True
    antes = _estado(repo)
    with pytest.raises(domain.ValidationError, match="incompativeis com o padrao"):
        svc.renomear_meio(operation_id=op(1051), meio_id=ruim.id, nome="Dinheiro vivo", **_pre(svc))
    with pytest.raises(domain.ValidationError):
        svc.alterar_natureza_meio(operation_id=op(1052), meio_id=ruim.id, natureza="ambos", **_pre(svc))
    assert _estado(repo) == antes
    r = svc.inicializar_meios_padrao(operation_id=op(1053))
    assert "Dinheiro" in r.dados["ja_existentes"] and r.dados["incompativeis"] == ["Dinheiro"]
    assert "Dinheiro" not in r.dados["inseridos"]                                   # não recriado
    assert next(m for m in repo.carregar().ledger.meios if m.id == ruim.id) == ruim  # não corrigido nem reinterpretado
    svc.alterar_situacao_meio(operation_id=op(1054), meio_id=ruim.id, ativo=False, **_pre(svc))   # inativar continua possível


# ------------------------------------------------------------------ histórico
def test_nada_do_historico_financeiro_muda_com_as_operacoes_de_meio(rep):
    svc = ServicoMeiosPagamento(rep)
    vale = svc.cadastrar_meio(operation_id=op(1060), nome="Vale", natureza="ambos").dados["meio_id"]
    ServicoMovimentacoes(rep, hoje=lambda: demo.HOJE_SINTETICO).registrar_entrada(
        operation_id=op(1061), conta_id=g.uid("conta0"), meio_id=vale, data=demo.HOJE_SINTETICO, valor_centavos=900, descricao="x")
    antes = rep.carregar().ledger
    svc.renomear_meio(operation_id=op(1062), meio_id=vale, nome="Vale refeição", **_pre(svc))
    svc.alterar_situacao_meio(operation_id=op(1063), meio_id=vale, ativo=False, **_pre(svc))
    svc.inicializar_meios_padrao(operation_id=op(1064))
    depois = rep.carregar().ledger
    assert replace(depois, meios=antes.meios) == antes and [e for e in depois.entradas if e.meio_id == vale]
    domain.validate_ledger(depois)


# ------------------------------------------------------------------ interface
def test_interface_mostra_meios_padrao_sem_edicao_de_campos_imutaveis_e_mantem_inativar(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        _rodar(m.btn.on_click(None))                                                # inclui os padrão que faltam
        _rodar(m.btn_novo.on_click(None))
        m.nome.value = "Vale"
        _rodar(m.cadastrar(None))
        for item in m.itens:
            linha = next(c for c in m.lista.controls if item.nome in _textos_visiveis(c) and (item.nome != "Vale" or item.nome == "Vale"))
            nomes = [b.content for b in _botoes(linha)]
            if item.padrao:
                assert "Editar" not in nomes and "Meio padrão do sistema." in " ".join(_textos_visiveis(linha)), item.nome
            elif item.nome == "Vale":
                assert "Editar" in nomes and "Meio padrão do sistema." not in " ".join(_textos_visiveis(linha))
            assert ("Reativar" if not item.ativo else "Inativar") in nomes
        _rodar(m.btn_novo.on_click(None))
        for ruim, trecho in (("Dinheiro", "meio padrão do sistema"), ("  pix ", "meio padrão do sistema")):
            m.nome.value = ruim
            _rodar(m.cadastrar(None))
            assert trecho in m.status.value and m.nome.value == ruim
        _clicar(_botoes(next(c for c in m.lista.controls if "Vale" in _textos_visiveis(c)), "Editar")[0])
        m.novo_nome.value = "PIX"
        _rodar(m.renomear(None))
        assert "padrão do sistema" in m.status.value
        _clicar(_botoes(next(c for c in m.lista.controls if "Dinheiro" in _textos_visiveis(c)), "Inativar")[0])
        assert next(x for x in repo.carregar().ledger.meios if x.nome == "Dinheiro").ativo is False
        _rodar(m.btn.on_click(None))                                                # inicialização não reativa nem recria
        assert next(x for x in repo.carregar().ledger.meios if x.nome == "Dinheiro").ativo is False
        assert len([x for x in repo.carregar().ledger.meios if x.nome == "Dinheiro"]) == 1
    finally:
        repo.fechar()


def _falha(*a, **k):
    raise sqlite3.OperationalError("falha simulada de leitura")


def test_falha_de_carregamento_dos_meios_nao_deixa_dados_nem_acoes_obsoletas_e_recupera(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        m = app.area_cadastros.meios
        _clicar(_botoes(next(c for c in m.lista.controls if "PIX" in _textos_visiveis(c)), "Inativar")[0])    # lista vista e válida
        _rodar(m.btn_novo.on_click(None))
        m.nome.value = "Rascunho"
        antes = repo.carregar()
        original = m.adaptador.listar
        m.adaptador.listar = _falha
        m.carregar()
        assert m.valido is False and m.itens == () and m.sel_id is None and m.modo is None
        assert not m.painel_novo.visible and not m.painel_editar.visible and m.nome.value == "" and m.novo_nome.value == ""
        assert len(m.lista.controls) == 1 and "Não foi possível carregar" in " ".join(_textos_visiveis(m.lista))
        assert not any(b.content in ("Editar", "Inativar", "Reativar") for b in _botoes(m.lista))
        assert m.status.visible and "Nada foi alterado" in m.status.value and m.btn_recarregar.visible
        assert all(b.disabled for b in (m.btn, m.btn_novo, m.btn_cadastrar, m.btn_salvar_nome, m.btn_salvar_natureza))
        assert m.adaptador._visao is None                                            # nenhuma edição parte da lista antiga
        m.nome.value, m.novo_nome.value = "Vale", "Zzz"
        for acao in (m.cadastrar, m.renomear, m.alterar_natureza, m.inicializar, m.novo):
            _rodar(acao(None))
        depois = repo.carregar()
        assert (depois.revisao, depois.cabeca) == (antes.revisao, antes.cabeca)    # nenhuma escrita
        assert m.adaptador.renomear(Intencao(), PIX_ID, "X").recarregar                # o adaptador também pede a lista de novo
        m.adaptador.listar = original                                               # recuperação
        _rodar(m.btn_recarregar.on_click(None))
        assert m.valido and len(m.itens) >= 3 and not m.btn_recarregar.visible and m.btn_novo.disabled is False
        assert any(b.content == "Inativar" or b.content == "Reativar" for b in _botoes(m.lista))
        m.nome.value = "Vale"
        _rodar(m.btn_novo.on_click(None))
        _rodar(m.cadastrar(None))
        assert any(x.nome == "Vale" for x in repo.carregar().ledger.meios)
    finally:
        repo.fechar()


PIX_ID = g.uid("pix")


@pytest.mark.parametrize("secao", ["fornecedores", "categorias", "contas"])
def test_falha_de_carregamento_nas_outras_secoes_tambem_limpa_a_lista_e_a_selecao(tmp_path, secao):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        s = getattr(app.area_cadastros, secao)
        alvo = s.itens[0]
        _clicar(_botoes(next(c for c in s.lista.controls if alvo.titulo in _textos_visiveis(c)), "Editar")[0])
        assert s.modo == "editar" and s.novo_nome.value == alvo.nome
        antes = repo.carregar()
        original = s.adaptador.listar
        s.adaptador.listar = _falha
        s.carregar()
        assert s.itens == () and s.modo is None and s.selecao.value is None and s.novo_nome.value == "" and s.selecao.options == []
        assert not s.painel_editar.visible and s.adaptador._visao is None
        assert not any(b.content in ("Editar", "Inativar", "Reativar") for b in _botoes(s.lista))
        assert s.status.visible and "Nada foi alterado" in s.status.value and "Não foi possível carregar" in " ".join(_textos_visiveis(s.lista))
        assert not s.btn_ativar.visible and not s.btn_inativar.visible
        d = s.adaptador.alterar_situacao(Intencao(), alvo.id, False)                  # sem lista vista: recusa e pede atualização
        assert not d.ok and d.recarregar
        depois = repo.carregar()
        assert (depois.revisao, depois.cabeca) == (antes.revisao, antes.cabeca)
        s.adaptador.listar = original
        s.carregar()
        assert len(s.itens) >= 1 and any(b.content == "Editar" for b in _botoes(s.lista))
        assert s.adaptador._visao is not None
    finally:
        repo.fechar()
