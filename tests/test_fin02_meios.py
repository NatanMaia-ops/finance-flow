"""FIN-02: manutenção segura dos meios de pagamento (criar, renomear, inativar/reativar, natureza). Dados sintéticos.

Cada escrita usa o repositório (uma transação, idempotência, auditoria, testemunha). O que o serviço recusa é conferido também
no livro financeiro: nada pode mudar em pagamentos, entradas ou obrigações existentes.
"""
from dataclasses import replace
from datetime import date

import pytest

from casa_v2.aplicacao.cadastros import ServicoMeiosPagamento
from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.dominio import domain
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import (
    HistoriaPendente,
    IdempotenciaConflito,
    RepositorioSqlite,
    RevisaoDesatualizada,
    verificar_cadeia,
)
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_historia_recuperacao import _banco_pendente

PIX, BOLETO, CHEQUE = g.uid("pix"), g.uid("boleto"), g.uid("cheque")
CONTA = g.uid("conta0")


@pytest.fixture
def rep(tmp_path):
    r = demo.preparar_repositorio_demo(tmp_path)
    yield r
    r.fechar()


def _pre(svc):
    lista = svc.listar_meios()
    return {"esperado_revisao": lista.revisao, "esperado_cabeca": lista.cabeca}


def _meio(rep, meio_id):
    return next(m for m in rep.carregar().ledger.meios if m.id == meio_id)


def _vale(rep, nome="Vale", natureza="ambos", usar=False):
    """Meio personalizado (os padrão não se editam). ``usar`` registra uma entrada para ele ter histórico."""
    meio = ServicoMeiosPagamento(rep).cadastrar_meio(operation_id=op(800 + len(nome)), nome=nome, natureza=natureza).dados["meio_id"]
    if usar:
        ServicoMovimentacoes(rep, hoje=lambda: demo.HOJE_SINTETICO).registrar_entrada(
            operation_id=op(850 + len(nome)), conta_id=CONTA, meio_id=meio, data=demo.HOJE_SINTETICO, valor_centavos=700,
            descricao="uso")
    return meio


def _sem_meios(ledger):
    return replace(ledger, meios=())


# ------------------------------------------------------------------ criação
def test_cadastrar_meio_cria_comum_ativo_com_nome_aparado_e_id_derivado(rep):
    svc = ServicoMeiosPagamento(rep)
    antes = rep.carregar().ledger
    r = svc.cadastrar_meio(operation_id=op(500), nome="  Vale-alimentação  ", natureza="saida")
    novo = _meio(rep, r.dados["meio_id"])
    assert (novo.nome, novo.natureza, novo.ativo, novo.tipo_instrumento) == ("Vale-alimentação", "saida", True, "comum")
    assert rep.carregar().ledger.meios[:-1] == antes.meios                       # os existentes não mudam, nem a ordem
    assert _sem_meios(rep.carregar().ledger) == _sem_meios(antes)                # nada fora dos meios mudou
    assert svc.cadastrar_meio(operation_id=op(500), nome="Vale-alimentação", natureza="saida").replay
    assert len(rep.carregar().ledger.meios) == len(antes.meios) + 1
    with pytest.raises(IdempotenciaConflito):
        svc.cadastrar_meio(operation_id=op(500), nome="Outro", natureza="saida")


@pytest.mark.parametrize("nome", ["", "   ", "x" * 201, "pix", "  PIX ", "BOLETO", "Cheque", "CHEQUE", " cheque "])
def test_cadastrar_meio_recusa_nome_invalido_duplicado_ou_de_cheque_sem_rastro(rep, nome):
    svc = ServicoMeiosPagamento(rep)
    rev = rep.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.cadastrar_meio(operation_id=op(501), nome=nome, natureza="ambos")
    assert rep.carregar().revisao == rev


@pytest.mark.parametrize("natureza", [None, "", "Ambos", "todos", 1])
def test_cadastrar_meio_exige_natureza_valida(rep, natureza):
    rev = rep.carregar().revisao
    with pytest.raises(domain.ValidationError):
        ServicoMeiosPagamento(rep).cadastrar_meio(operation_id=op(502), nome="Novo", natureza=natureza)
    assert rep.carregar().revisao == rev


# ------------------------------------------------------------------ renomear
def test_renomear_meio_preserva_id_natureza_tipo_situacao_posicao_e_o_historico(rep):
    svc = ServicoMeiosPagamento(rep)
    vale = _vale(rep, usar=True)
    antes = rep.carregar().ledger
    pos = [m.id for m in antes.meios].index(vale)
    assert any(e.meio_id == vale for e in antes.entradas)                        # o meio tem histórico
    svc.renomear_meio(operation_id=op(510), meio_id=vale, nome="  Vale Novo ", **_pre(svc))
    depois = rep.carregar().ledger
    novo, velho = depois.meios[pos], antes.meios[pos]
    assert novo == replace(velho, nome="Vale Novo")
    assert replace(depois, meios=antes.meios) == antes                           # pagamentos, entradas e obrigações intactos
    domain.validate_ledger(depois)


def test_renomear_meio_recusa_duplicidade_nome_de_cheque_e_meio_nao_comum(rep):
    svc = ServicoMeiosPagamento(rep)
    vale, _outro = _vale(rep), _vale(rep, "Segundo")
    pre = _pre(svc)
    for meio, nome in [(vale, "boleto"), (vale, "Cheque"), (vale, "  CHEQUE"), (vale, "SEGUNDO"), (vale, " segundo "), (vale, "OUTRO")]:
        with pytest.raises(domain.ValidationError):
            svc.renomear_meio(operation_id=op(511), meio_id=meio, nome=nome, **pre)
    with pytest.raises(domain.ValidationError, match="so meio comum"):            # o meio de cheque não é editável
        svc.renomear_meio(operation_id=op(512), meio_id=CHEQUE, nome="Título", **pre)
    with pytest.raises(domain.ValidationError, match="inexistente"):
        svc.renomear_meio(operation_id=op(513), meio_id=g.uid("nao-existe"), nome="X", **pre)
    assert _pre(svc) == pre                                                      # nenhuma escrita


def test_renomear_meio_indeterminado_ou_com_marca_de_cheque_e_recusado(rep):
    svc = ServicoMeiosPagamento(rep)
    indet = g.uid("indeterminado")
    rep.executar(operation_id=op(514), tipo="carga_sintetica", request_hash="a" * 64, transformar=lambda led: (
        replace(led, meios=led.meios + (domain.MeioPagamento(indet, "Legado", "ambos", True, "indeterminado"),)), {}))
    with pytest.raises(domain.ValidationError, match="so meio comum"):
        svc.renomear_meio(operation_id=op(515), meio_id=indet, nome="Cheque", **_pre(svc))
    with pytest.raises(domain.ValidationError, match="so meio comum"):
        svc.renomear_meio(operation_id=op(516), meio_id=indet, nome="Outro", **_pre(svc))


def test_renomear_meio_exige_o_estado_visto_e_a_mesma_operacao_devolve_replay(rep):
    svc = ServicoMeiosPagamento(rep)
    vale = _vale(rep)
    velho = _pre(svc)
    r = svc.renomear_meio(operation_id=op(517), meio_id=vale, nome="Vale bancário", **velho)
    assert svc.renomear_meio(operation_id=op(517), meio_id=vale, nome="Vale bancário", **velho).replay
    with pytest.raises(RevisaoDesatualizada):
        svc.renomear_meio(operation_id=op(518), meio_id=vale, nome="Vale Z", **velho)
    assert _meio(rep, vale).nome == "Vale bancário" and r.revisao == _pre(svc)["esperado_revisao"]


# ------------------------------------------------------------------ situação
def test_inativar_meio_nao_mexe_no_historico_e_bloqueia_novas_entradas_e_reativar_libera(rep):
    svc = ServicoMeiosPagamento(rep)
    antes = rep.carregar().ledger
    svc.alterar_situacao_meio(operation_id=op(520), meio_id=PIX, ativo=False, **_pre(svc))
    assert _meio(rep, PIX).ativo is False
    assert replace(rep.carregar().ledger, meios=antes.meios) == antes
    mov = ServicoMovimentacoes(rep, hoje=lambda: demo.HOJE_SINTETICO)
    with pytest.raises(domain.ValidationError, match="meio: inativo"):
        mov.registrar_entrada(operation_id=op(521), conta_id=CONTA, meio_id=PIX, data=demo.HOJE_SINTETICO,
                              valor_centavos=100, descricao="x")
    with pytest.raises(domain.ValidationError, match="ja e a solicitada"):
        svc.alterar_situacao_meio(operation_id=op(522), meio_id=PIX, ativo=False, **_pre(svc))
    svc.alterar_situacao_meio(operation_id=op(523), meio_id=PIX, ativo=True, **_pre(svc))
    mov.registrar_entrada(operation_id=op(524), conta_id=CONTA, meio_id=PIX, data=demo.HOJE_SINTETICO,
                          valor_centavos=100, descricao="x")


def test_situacao_exige_booleano_e_precondicao_valida(rep):
    svc = ServicoMeiosPagamento(rep)
    for ruim in (None, 1, "sim"):
        with pytest.raises(domain.ValidationError):
            svc.alterar_situacao_meio(operation_id=op(525), meio_id=PIX, ativo=ruim, **_pre(svc))
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_meio(operation_id=op(526), meio_id=PIX, ativo=False, esperado_revisao=-1, esperado_cabeca="a" * 64)


# ------------------------------------------------------------------ natureza
def test_natureza_so_muda_para_meio_comum_ainda_sem_movimentacoes(rep):
    svc = ServicoMeiosPagamento(rep)
    livre = svc.cadastrar_meio(operation_id=op(529), nome="Vale", natureza="ambos").dados["meio_id"]
    assert livre not in svc.meios_em_uso() and PIX in svc.meios_em_uso()
    svc.alterar_natureza_meio(operation_id=op(530), meio_id=livre, natureza="entrada", **_pre(svc))
    assert _meio(rep, livre).natureza == "entrada"
    with pytest.raises(domain.ValidationError, match="ja e a solicitada"):
        svc.alterar_natureza_meio(operation_id=op(531), meio_id=livre, natureza="entrada", **_pre(svc))
    with pytest.raises(domain.ValidationError, match="natureza"):
        svc.alterar_natureza_meio(operation_id=op(532), meio_id=livre, natureza="qualquer", **_pre(svc))
    usado = _vale(rep, "Usado", usar=True)
    with pytest.raises(domain.ValidationError, match="depois de usado"):
        svc.alterar_natureza_meio(operation_id=op(533), meio_id=usado, natureza="entrada", **_pre(svc))
    with pytest.raises(domain.ValidationError, match="meio padrao"):             # PIX é padrão: natureza é identidade
        svc.alterar_natureza_meio(operation_id=op(535), meio_id=PIX, natureza="entrada", **_pre(svc))
    with pytest.raises(domain.ValidationError, match="so meio comum"):
        svc.alterar_natureza_meio(operation_id=op(534), meio_id=CHEQUE, natureza="ambos", **_pre(svc))
    assert _meio(rep, PIX).natureza == "ambos"


def test_natureza_nao_muda_depois_que_uma_entrada_usou_o_meio(rep):
    svc = ServicoMeiosPagamento(rep)
    novo = svc.cadastrar_meio(operation_id=op(535), nome="Depósito", natureza="ambos").dados["meio_id"]
    ServicoMovimentacoes(rep, hoje=lambda: demo.HOJE_SINTETICO).registrar_entrada(
        operation_id=op(536), conta_id=CONTA, meio_id=novo, data=demo.HOJE_SINTETICO, valor_centavos=500, descricao="d")
    assert novo in svc.meios_em_uso()
    with pytest.raises(domain.ValidationError, match="depois de usado"):
        svc.alterar_natureza_meio(operation_id=op(537), meio_id=novo, natureza="saida", **_pre(svc))
    assert _meio(rep, novo).natureza == "ambos"


# ------------------------------------------------------------------ padrões, pendência, auditoria e falhas
def test_inicializacao_dos_padroes_continua_idempotente_com_meios_adicionais(rep):
    svc = ServicoMeiosPagamento(rep)
    svc.cadastrar_meio(operation_id=op(540), nome="Depósito", natureza="ambos")
    r1 = svc.inicializar_meios_padrao(operation_id=op(541))
    n = len(svc.listar_meios().itens)
    r2 = svc.inicializar_meios_padrao(operation_id=op(542))
    assert r2.dados["inseridos"] == [] and len(svc.listar_meios().itens) == n
    assert svc.inicializar_meios_padrao(operation_id=op(541)).replay and r1.dados == svc.inicializar_meios_padrao(operation_id=op(541)).dados


def test_operacoes_de_meio_sao_bloqueadas_pela_historia_pendente_e_o_id_nao_e_consumido(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc = ServicoMeiosPagamento(r)
        rev = r.carregar().revisao
        with pytest.raises(HistoriaPendente):
            svc.cadastrar_meio(operation_id=op(550), nome="Novo", natureza="ambos")
        pre = _pre(svc)
        alvo = r.carregar().ledger.meios[0]
        for chamada in (
            lambda: svc.renomear_meio(operation_id=op(551), meio_id=alvo.id, nome="Zzz", **pre),
            lambda: svc.alterar_situacao_meio(operation_id=op(552), meio_id=alvo.id, ativo=not alvo.ativo, **pre),
            lambda: svc.alterar_natureza_meio(operation_id=op(553), meio_id=alvo.id, natureza="entrada", **pre),
        ):
            with pytest.raises((HistoriaPendente, domain.ValidationError)):
                chamada()
        assert r.carregar().revisao == rev
        assert r._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?", (op(550),)).fetchone()[0] == 0


def test_tipos_de_meio_estao_classificados_como_financeiros_e_nao_cadastrais():
    from casa_v2.persistencia import repositorio as rp
    novos = {"cadastrar_meio_pagamento", "renomear_meio_pagamento", "alterar_situacao_meio_pagamento",
             "alterar_natureza_meio_pagamento"}
    assert novos <= rp.TIPOS_FINANCEIROS and not novos & rp.TIPOS_CADASTRAIS


def test_auditoria_cadeia_e_testemunha_acompanham_cada_operacao_de_meio(rep):
    svc = ServicoMeiosPagamento(rep)
    vale = _vale(rep)
    n0 = verificar_cadeia(rep._con)
    novo = svc.cadastrar_meio(operation_id=op(560), nome="Depósito", natureza="ambos").dados["meio_id"]
    svc.renomear_meio(operation_id=op(561), meio_id=vale, nome="Vale 2", **_pre(svc))
    svc.alterar_situacao_meio(operation_id=op(562), meio_id=vale, ativo=False, **_pre(svc))
    svc.alterar_natureza_meio(operation_id=op(563), meio_id=novo, natureza="entrada", **_pre(svc))
    assert verificar_cadeia(rep._con) == n0 + 4
    tipos = [t for (t,) in rep._con.execute("SELECT tipo FROM auditoria ORDER BY seq DESC LIMIT 4")]
    assert tipos == ["alterar_natureza_meio_pagamento", "alterar_situacao_meio_pagamento", "renomear_meio_pagamento",
                     "cadastrar_meio_pagamento"]
    est = rep.carregar()
    marco = testemunha.ler(rep.caminho)
    assert (marco.geracao, marco.revisao, marco.cabeca) == (est.geracao, est.revisao, est.cabeca)
    rep.verificar_integridade()


@pytest.mark.parametrize("ponto", ["antes_gravar", "apos_inserir_meio", "antes_commit"])
def test_falha_no_meio_da_gravacao_desfaz_tudo(rep, ponto):
    svc = ServicoMeiosPagamento(rep)
    vale = _vale(rep)
    antes, rev, cab = rep.carregar().ledger, rep.carregar().revisao, rep.carregar().cabeca
    pre = _pre(svc)

    def gancho(nome):
        if nome == ponto:
            raise RuntimeError("falha simulada")
    rep._gancho = gancho
    with pytest.raises(RuntimeError):
        svc.renomear_meio(operation_id=op(570), meio_id=vale, nome="Vale falho", **pre)
    with pytest.raises(RuntimeError):
        svc.cadastrar_meio(operation_id=op(571), nome="Novo falho", natureza="ambos")
    rep._gancho = lambda nome: None
    est = rep.carregar()
    assert (est.ledger, est.revisao, est.cabeca) == (antes, rev, cab)
    assert rep._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id IN (?, ?)",
                            (op(570), op(571))).fetchone()[0] == 0
    svc.renomear_meio(operation_id=op(570), meio_id=vale, nome="Vale falho", **pre)   # o mesmo id passa depois
