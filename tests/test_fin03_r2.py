"""FIN-03-R2: integridade da prévia, avisos históricos da edição, data do cancelamento e obrigações migradas.

Só dados sintéticos. A obrigação migrada é construída pelo mecanismo existente (``RepositorioSqlite.executar`` com o
domínio validando o Ledger): corte em 01/11/2026, ``legado_id``, ``origem`` e ``pago_antes_corte`` maior que zero.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.gestao_financeira import (AVISO_CATEGORIA, AVISO_VENCIMENTO, ServicoGestaoFinanceira, _congelar)
from casa_v2.aplicacao.servicos import hash_pedido
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.gestao import CANCELAR_OBRIGACAO, EDITAR_OBRIGACAO, FluxoGestao
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.conftest import op
from tests.test_fin03_gestao import D, HOJE, PAG, _cancelar, _corrigir, _editar, _estornar, _led, _pago, _recusa, cen  # noqa: F401
from tests.test_movimentacoes import INICIO, Cenario

OB_MIG = "00000000-0000-4000-8000-0000000000aa"


# ================================================================== integridade da prévia
def _previas(cen):
    """Uma prévia de cada operação que não exige confirmação adicional, mais uma que exige."""
    oid, pid = _pago(cen)
    livre = cen.obrigacao(5_000)
    ob = next(o for o in _led(cen).obrigacoes if o.id == livre)
    g = cen.gestao
    return {
        "estorno": (g.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano"),
                    {"motivo": "Outro motivo"}),
        "correcao": (g.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Erro", conta_id=cen.conta,
                                                            meio_id=cen.pix, valor_centavos=3_000),
                     {"valor_centavos": 3_500}),
        "edicao": (g.previa_edicao_obrigacao(obrigacao_id=livre, descricao="Nova", vencimento=ob.vencimento,
                                             categoria_id=ob.categoria_id, fornecedor_id=ob.fornecedor_id,
                                             valor_centavos=5_000),
                   {"descricao": "Trocada depois"}),
        "cancelamento": (g.previa_cancelamento_obrigacao(obrigacao_id=livre, data=D, motivo="Duplicada"),
                         {"data": "2026-11-24"}),
    }


@pytest.mark.parametrize("nome", ["estorno", "correcao", "edicao", "cancelamento"])
def test_pedido_da_previa_e_somente_leitura(cen, nome):
    previa, mudanca = _previas(cen)[nome]
    chave = next(iter(mudanca))
    with pytest.raises(TypeError):
        previa.pedido[chave] = mudanca[chave]
    with pytest.raises(TypeError):
        del previa.pedido[chave]
    assert previa.pedido[chave] != mudanca[chave]


@pytest.mark.parametrize("nome", ["estorno", "correcao", "edicao", "cancelamento"])
def test_pedido_trocado_depois_da_previa_nao_e_executado_e_nao_consome_o_operation_id(cen, nome):
    previa, mudanca = _previas(cen)[nome]
    op_id = cen.novo()
    for forja in (replace(previa, pedido={**previa.pedido, **mudanca}),):
        _recusa(cen, lambda forja=forja: cen.gestao.confirmar(operation_id=op_id, previa=forja,
                                                              confirmacao=previa.token_confirmacao),
                "previa: pedido diferente do apresentado")
    forjado = previa.__class__(**{**previa.__dict__, "pedido": {**previa.pedido, **mudanca}})
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=op_id, previa=forjado, confirmacao=previa.token_confirmacao),
            "previa: pedido diferente do apresentado")
    # o operation_id não foi consumido: a prévia legítima ainda grava com ele, e o que grava é o que foi apresentado
    r = cen.gestao.confirmar(operation_id=op_id, previa=previa, confirmacao=previa.token_confirmacao)
    assert r.replay is False


def test_pedido_trocado_por_setattr_direto_tambem_e_recusado(cen):
    previa, mudanca = _previas(cen)["estorno"]
    forjado = replace(previa)
    object.__setattr__(forjado, "pedido", {**previa.pedido, **mudanca})
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=forjado), "pedido diferente do apresentado")


def test_pedido_alterado_com_confirmacao_adicional_e_recusado_pelo_selo_e_pelo_token(cen):
    oid, pid = _pago(cen, valor_ob=30_000, valor_pag=4_000)
    previa = cen.gestao.previa_correcao_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Erro", conta_id=cen.conta,
                                                             meio_id=cen.pix, valor_centavos=15_000)
    assert previa.exige_confirmacao                                              # saldo negativo: exige token
    forjado = replace(previa, pedido={**previa.pedido, "valor_centavos": 5_000})
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=forjado,
                                              confirmacao=previa.token_confirmacao), "pedido diferente do apresentado")


def test_selo_ausente_ou_malformado_e_recusado(cen):
    previa, _ = _previas(cen)["estorno"]
    for selo in ("", "zz", None):
        _recusa(cen, lambda selo=selo: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(previa, selo=selo)),
                "previa: pedido invalido")
    _recusa(cen, lambda: cen.gestao.confirmar(operation_id=cen.novo(), previa=replace(previa, pedido=["x"])),
            "previa: pedido invalido")


def test_pedido_nao_compartilha_estruturas_mutaveis_e_recusa_valores_nao_escalares(cen):
    previa, _ = _previas(cen)["estorno"]
    assert all(type(v) in (str, int) for v in previa.pedido.values())
    with pytest.raises(domain.ValidationError, match="previa: pedido invalido"):
        _congelar({"a": ["lista"]})
    with pytest.raises(domain.ValidationError, match="previa: pedido invalido"):
        _congelar({"a": {"b": 1}})
    origem = {"a": "x", "b": 1}
    congelado = _congelar(origem)
    origem["a"] = "mudou"
    assert congelado["a"] == "x"                                                # copia propria, sem referencia compartilhada


def test_replay_legitimo_e_hash_do_pedido_preservados(cen):
    oid, pid = _pago(cen)
    previa = cen.gestao.previa_estorno_pagamento_fornecedor(pagamento_id=pid, data=D, motivo="Engano")
    r1 = cen.gestao.confirmar(operation_id=op(7900), previa=previa)
    marcas = cen.marcas()
    r2 = cen.gestao.confirmar(operation_id=op(7900), previa=previa)
    assert r1.replay is False and r2.replay is True and cen.marcas() == marcas
    guardado = cen.repo._con.execute("SELECT request_hash FROM operacao_registrada WHERE operation_id = ?",
                                     (op(7900),)).fetchone()[0]
    assert guardado == hash_pedido("estornar_pagamento_fornecedor", dict(previa.pedido))   # hash canônico inalterado


# ================================================================== avisos históricos da edição
def _cadastros(cen):
    from casa_v2.aplicacao.cadastros import ServicoCategorias
    ServicoCategorias(cen.repo).cadastrar_categoria(operation_id=cen.novo(), nome="Embalagens")
    return next(c.id for c in _led(cen).categorias if c.nome == "Embalagens")


def _previa_edicao(cen, oid, **mudar):
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    campos = dict(obrigacao_id=oid, descricao=ob.descricao, vencimento=ob.vencimento, categoria_id=ob.categoria_id,
                  fornecedor_id=ob.fornecedor_id, valor_centavos=int(ob.valor_original * 100))
    campos.update(mudar)
    return cen.gestao.previa_edicao_obrigacao(**campos)


def test_avisos_da_edicao_sao_condicionais(cen):
    cat2 = _cadastros(cen)
    oid, _ = _pago(cen)
    assert _previa_edicao(cen, oid, descricao="So a descricao").avisos == ()
    assert _previa_edicao(cen, oid, categoria_id=cat2).avisos == (AVISO_CATEGORIA,)
    assert _previa_edicao(cen, oid, vencimento=date(2026, 12, 30)).avisos == (AVISO_VENCIMENTO,)
    assert _previa_edicao(cen, oid, categoria_id=cat2, vencimento=date(2026, 12, 30)).avisos == (
        AVISO_CATEGORIA, AVISO_VENCIMENTO)
    assert _previa_edicao(cen, oid, descricao="Outra", categoria_id=cat2).avisos == (AVISO_CATEGORIA,)


def test_avisos_distinguem_classificacao_de_valores_e_saldos_e_nao_prometem_historia_intacta(cen):
    for t in (AVISO_CATEGORIA, AVISO_VENCIMENTO):
        assert "Valores e saldos das contas nao mudam" in t
        assert "intact" not in t and "preserv" not in t
    assert "passadas" in AVISO_CATEGORIA and "passadas" in AVISO_VENCIMENTO


def _fluxo_edicao(cen, oid, **mudar):
    ob = next(o for o in _led(cen).obrigacoes if o.id == oid)
    c = dict(obrigacao_id=oid, descricao=ob.descricao, vencimento=ob.vencimento.strftime("%d/%m/%Y"),
             categoria_id=ob.categoria_id, fornecedor_id=ob.fornecedor_id, valor="100,00")
    c.update(mudar)
    fluxo = FluxoGestao(cen.repo, hoje=lambda: HOJE)
    d = fluxo.solicitar_previa(EDITAR_OBRIGACAO, **c)
    return fluxo, d


def test_tela_mostra_o_aviso_so_quando_categoria_ou_vencimento_mudam(cen):
    cat2 = _cadastros(cen)
    oid = cen.obrigacao(10_000)
    f, d = _fluxo_edicao(cen, oid, descricao="Somente texto")
    assert d.ok and f.resumo.aviso is None and not f.resumo.exige_confirmacao
    f, d = _fluxo_edicao(cen, oid, categoria_id=cat2)
    assert d.ok and "categoria nova" in f.resumo.aviso and "vencimento" not in f.resumo.aviso
    assert "Valores e saldos não mudam" in f.resumo.aviso and not f.resumo.exige_confirmacao
    f, d = _fluxo_edicao(cen, oid, vencimento="30/12/2026")
    assert d.ok and "vencimento novo" in f.resumo.aviso and "categoria" not in f.resumo.aviso
    f, d = _fluxo_edicao(cen, oid, categoria_id=cat2, vencimento="30/12/2026")
    assert "categoria nova" in f.resumo.aviso and "vencimento novo" in f.resumo.aviso
    assert f.confirmar().ok                                                      # o aviso informa, não bloqueia


# ================================================================== cancelamento e estornos existentes
def test_cancelamento_antes_de_estorno_existente_tem_validacao_e_mensagem_especificas(cen):
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 10))
    pid = cen.pagar(oid, 4_000, data=date(2026, 11, 20)).dados["pagamento_id"]
    _estornar(cen, pid, data=date(2026, 11, 25))
    _recusa(cen, lambda: _cancelar(cen, oid, data=date(2026, 11, 24)), "anterior a data de um estorno existente")
    f = FluxoGestao(cen.repo, hoje=lambda: HOJE)
    d = f.solicitar_previa(CANCELAR_OBRIGACAO, obrigacao_id=oid, data="24/11/2026", motivo="Duplicada")
    assert not d.ok and "estornos já registrados" in d.mensagem


def test_cancelamento_no_dia_do_estorno_e_depois_e_aceito_e_um_dia_antes_nao(cen):
    for dia, aceito in ((date(2026, 11, 24), False), (date(2026, 11, 25), True), (date(2026, 11, 26), True)):
        oid = cen.obrigacao(10_000, origem=date(2026, 11, 10))
        pid = cen.pagar(oid, 4_000, data=date(2026, 11, 20)).dados["pagamento_id"]
        _estornar(cen, pid, data=date(2026, 11, 25))
        if aceito:
            antes = cen.marcas()[0]
            _cancelar(cen, oid, data=dia)
            assert cen.marcas()[0] == antes + 1
            assert calc.estado_obrigacao(_led(cen), oid, HOJE) == domain.EstadoObrigacao.CANCELADA
        else:
            _recusa(cen, lambda oid=oid, dia=dia: _cancelar(cen, oid, data=dia), "anterior a data de um estorno existente")
            assert next(o for o in _led(cen).obrigacoes if o.id == oid).estado_operacional == "ativa"


def test_recusa_por_estorno_nao_consome_operation_id_nem_altera_testemunha(cen, tmp_path):
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 10))
    pid = cen.pagar(oid, 4_000, data=date(2026, 11, 20)).dados["pagamento_id"]
    _estornar(cen, pid, data=date(2026, 11, 25))
    testemunha = [tmp_path / "fin03.sqlite.testemunha.json"]
    assert testemunha[0].exists()
    bytes_antes = [p.read_bytes() for p in testemunha]
    op_id = cen.novo()
    previa_ok = cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=D, motivo="Duplicada")
    _recusa(cen, lambda: cen.gestao.previa_cancelamento_obrigacao(obrigacao_id=oid, data=date(2026, 11, 24), motivo="x"),
            "estorno existente")
    assert [p.read_bytes() for p in testemunha] == bytes_antes
    assert cen.gestao.confirmar(operation_id=op_id, previa=previa_ok).replay is False   # id livre


def test_cancelamento_com_pagamentos_diz_que_estorna_no_sistema_e_nao_devolve_dinheiro(cen):
    oid = cen.obrigacao(10_000)
    cen.pagar(oid, 4_000, data=PAG)
    f = FluxoGestao(cen.repo, hoje=lambda: HOJE)
    d = f.solicitar_previa(CANCELAR_OBRIGACAO, obrigacao_id=oid, data="25/11/2026", motivo="Compra duplicada")
    assert d.ok
    frase, aviso, rotulo = f.resumo.frase, f.resumo.aviso, f.resumo.rotulo_confirmacao
    assert "no sistema" in frase and "Não é devolução de dinheiro" in frase and "recompõe" in frase
    assert "Não devolve dinheiro" in aviso and "nos livros" in aviso
    assert "realidade" in rotulo and "lançamento indevido" in rotulo
    assert f.confirmar(confirmou=False).ok is False                              # sem marcar a confirmação, nada grava


# ================================================================== obrigações migradas (pago_antes_corte > 0)
@pytest.fixture
def mig(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "mig.sqlite", data_corte=INICIO, relogio=relogio) as r:
        c = Cenario(r)
        c.gestao = ServicoGestaoFinanceira(r, hoje=lambda: HOJE)
        ob = domain.Obrigacao(OB_MIG, date(2026, 10, 10), c.fornecedor, c.categoria, "Migrada", Decimal("100.00"),
                              date(2026, 12, 10), "30 dias", pago_antes_corte=Decimal("40.00"), legado_id="L-1",
                              origem="migracao")
        r.executar(operation_id=op(9001), tipo="criar_obrigacao_fornecedor", request_hash=hash_pedido("mig", {"a": 1}),
                   transformar=lambda l: (replace(l, obrigacoes=l.obrigacoes + (ob,)), {"obrigacao_id": OB_MIG}))
        yield c


def _mig(cen):
    return next(o for o in _led(cen).obrigacoes if o.id == OB_MIG)


def _abertos(cen):
    pend = AdaptadorConsultasFinanceiras(cen.repo, hoje=lambda: HOJE).consultar_pendencias()
    return next(i.saldo_aberto for i in pend.itens if i.obrigacao_id == OB_MIG)


def _integro(cen):
    v = cen.repo.verificar_integridade()
    assert v["integrity_check"] == ["ok"] and v["foreign_key_violacoes"] == 0
    # a testemunha é conferida na reabertura: o banco precisa abrir como está
    caminho = cen.repo._con.execute("PRAGMA database_list").fetchone()[2]
    with RepositorioSqlite.abrir(caminho) as r2:
        assert r2.carregar().revisao == cen.repo.carregar().revisao


def test_fixture_migrada_e_valida_e_o_aberto_desconta_a_base_paga(mig):
    assert _mig(mig).pago_antes_corte == Decimal("40.00")
    assert calc.saldo_aberto(_led(mig), OB_MIG, HOJE) == Decimal("60.00") and _abertos(mig) == "R$ 60,00"
    _integro(mig)


def test_migrada_recusa_valor_fornecedor_e_cancelamento_mesmo_sem_pagamentos(mig):
    from casa_v2.aplicacao.cadastros import ServicoFornecedores
    ServicoFornecedores(mig.repo).cadastrar_fornecedor(operation_id=mig.novo(), nome="Outro Fornecedor")
    forn2 = next(f.id for f in _led(mig).fornecedores if f.nome == "Outro Fornecedor")
    _recusa(mig, lambda: _editar(mig, OB_MIG, valor_centavos=12_000), "valor e fornecedor so mudam sem pagamentos")
    _recusa(mig, lambda: _editar(mig, OB_MIG, fornecedor_id=forn2), "valor e fornecedor so mudam sem pagamentos")
    _recusa(mig, lambda: _cancelar(mig, OB_MIG), "cancelamento: obrigacao com base paga antes do corte")
    f = FluxoGestao(mig.repo, hoje=lambda: HOJE)
    d = f.solicitar_previa(CANCELAR_OBRIGACAO, obrigacao_id=OB_MIG, data="25/11/2026", motivo="x")
    assert not d.ok and "migração" in d.mensagem
    _integro(mig)


def test_migrada_aceita_edicao_permitida_e_preserva_a_base_paga(mig):
    cat2 = _cadastros(mig)
    antes = mig.marcas()[0]
    _editar(mig, OB_MIG, descricao="Migrada ajustada", categoria_id=cat2, vencimento=date(2026, 12, 20))
    ob = _mig(mig)
    assert (ob.descricao, ob.categoria_id, ob.vencimento) == ("Migrada ajustada", cat2, date(2026, 12, 20))
    assert ob.pago_antes_corte == Decimal("40.00") and ob.valor_original == Decimal("100.00")
    assert ob.legado_id == "L-1" and ob.origem == "migracao"
    assert mig.marcas()[0] == antes + 1 and _abertos(mig) == "R$ 60,00"          # uma única operação de edição
    _integro(mig)


def test_migrada_estorno_de_pagamento_posterior_ao_corte_preserva_a_base_paga(mig):
    pid = mig.pagar(OB_MIG, 2_000, data=PAG).dados["pagamento_id"]
    assert _abertos(mig) == "R$ 40,00" and mig.saldo() == Decimal("80.00")
    _estornar(mig, pid)
    ob = _mig(mig)
    assert ob.pago_antes_corte == Decimal("40.00") and calc.saldo_aberto(_led(mig), OB_MIG, HOJE) == Decimal("60.00")
    assert _abertos(mig) == "R$ 60,00" and mig.saldo() == Decimal("100.00")
    _integro(mig)


def test_migrada_correcao_de_pagamento_posterior_ao_corte_preserva_a_base_paga(mig):
    pid = mig.pagar(OB_MIG, 2_000, data=PAG).dados["pagamento_id"]
    _corrigir(mig, pid, valor=3_000)
    ob = _mig(mig)
    assert ob.pago_antes_corte == Decimal("40.00") and calc.saldo_aberto(_led(mig), OB_MIG, HOJE) == Decimal("30.00")
    assert _abertos(mig) == "R$ 30,00" and mig.saldo() == Decimal("70.00")
    # corrigir para valor acima do que sobra depois da base paga é recusado e nada grava
    pid2 = next(p.id for p in _led(mig).pagamentos if p.corrige_id == pid)
    _recusa(mig, lambda: _corrigir(mig, pid2, valor=6_100), None)
    _integro(mig)


def test_migrada_pendencias_e_saldos_ficam_coerentes_com_o_livro(mig):
    pid = mig.pagar(OB_MIG, 2_000, data=PAG).dados["pagamento_id"]
    _estornar(mig, pid)
    cons = AdaptadorConsultasFinanceiras(mig.repo, hoje=lambda: HOJE)
    pos = cons.consultar_posicao()
    assert pos.total_pendencias_fornecedores_centavos == 6_000 and pos.saldo_real_consolidado_centavos == 10_000
    assert cons.consultar_extrato(mig.conta).saldo_atual == "R$ 100,00"
    _integro(mig)
