"""FIN-03: ações de estorno, correção, edição e cancelamento nas telas de Pendências e Movimentações. Nenhum teste abre janela.

Banco sintético da demonstração do C2 (relógio fixo em 13/10/2026). O que a tela faz é conferido também pelos serviços e pelo
livro financeiro, nunca só pelo texto exibido.
"""
import asyncio
from datetime import date
from decimal import Decimal

import flet as ft

from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.navegacao import AplicacaoCasaDoLeite, MODULO_MOVIMENTACOES, MODULO_PENDENCIAS
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_movimentacoes_interface import HOJE
from tests.test_tela_financeiro import Pagina

OB_PARCIAL = "ff677dc9"            # Fermento: 2.000,00, pago 750,00 em PIX (06/10)
PAG_FORNECEDOR = "965e0021"        # esse pagamento de 750,00
PAG_FUNCIONARIO = "0b007e92"       # 620,00 em 10/10, funcionário, efetivo
OB_PENDENTE = "f93998d1"           # Coleta quinzenal: 3.200,00, sem pagamentos
OB_CHEQUE = "d83f4954"             # em compensação (pagamento em cheque)
OB_CANCELADA = "6dbd464e"


def _app(tmp_path):
    repo = demo.preparar_repositorio_demo(tmp_path)
    pagina = Pagina(width=1280)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _ob(app, prefixo):
    app.financeiro.atualizar_pendencias()
    item = next(i for i in app.financeiro.consultas.consultar_pendencias().itens if i.obrigacao_id.startswith(prefixo))
    return item


def _linha_pend(app, item):
    for c in app.financeiro.lista_pendencias.controls:
        if c in (app.gestao_obrigacao.conteudo, app.painel_pagamento.conteudo):
            continue
        if any(item.descricao in t for t in _textos_visiveis(c)) and any(item.obrigacao_id in t for t in _textos_visiveis(c)):
            return c
    raise AssertionError("linha nao encontrada")


def _pg(app, prefixo):
    app.financeiro.atualizar_historico()
    return next(i for i in app.financeiro._itens_historico if i.pagamento_id.startswith(prefixo))


def _linha_pag(app, item):
    for c in app.financeiro.lista_historico.controls:
        if c is app.gestao_pagamento.conteudo:
            continue
        if any(item.beneficiario in t for t in _textos_visiveis(c)) and any(item.data in t for t in _textos_visiveis(c)) \
                and any(item.valor in t for t in _textos_visiveis(c)):
            return c
    raise AssertionError("linha de pagamento nao encontrada")


def _r(c):
    return asyncio.run(c)


def _saldo(repo, conta_nome):
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    return next(c.saldo_real_centavos for c in pos.contas if c.nome == conta_nome)


def _nomes(raiz):
    return [b.content for b in _percorrer(raiz) if isinstance(b, (ft.Button, ft.OutlinedButton))]


# ================================================================== ações conforme o estado do registro
def test_acoes_das_pendencias_dependem_do_estado_e_nada_e_oferecido_a_cancelada_ou_a_cheque(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        fin = app.financeiro
        for prefixo, esperado in (
                (OB_PENDENTE, {"Pagar", "Detalhes", "Editar", "Cancelar obrigação"}),
                (OB_PARCIAL, {"Pagar", "Detalhes", "Editar", "Cancelar obrigação"}),
                ("ffb1ee16", {"Detalhes", "Editar"}),                       # quitada com cheque: sem cancelamento em cadeia
                (OB_CHEQUE, {"Detalhes", "Editar"}),
                (OB_CANCELADA, {"Detalhes"})):                              # cancelada: só consulta
            item = _ob(app, prefixo)
            assert set(_nomes(_linha_pend(app, item))) == esperado, prefixo
    finally:
        repo.fechar()


def test_acoes_do_historico_so_para_pagamento_efetivo_sem_cheque(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        app.financeiro.atualizar_historico()
        por_acao = {}
        for item in app.financeiro._itens_historico:
            por_acao[item.pagamento_id[:8]] = set(_nomes(_linha_pag(app, item)))
        # FIN-05C: o pagamento efetivo ganhou Anular e Retificar (retroativos); o resto do teste não mudou.
        assert por_acao[PAG_FORNECEDOR] == por_acao[PAG_FUNCIONARIO] == {"Estornar", "Corrigir", "Anular", "Retificar"}
        for pid, nomes in por_acao.items():
            if pid not in (PAG_FORNECEDOR, PAG_FUNCIONARIO):
                assert nomes == set(), pid                                 # estornado, cheque (qualquer estado): nenhuma ação
    finally:
        repo.fechar()


def test_paineis_comecam_recolhidos_e_abrir_um_recolhe_os_outros(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        assert not app.gestao_obrigacao.aberto and not app.gestao_pagamento.aberto
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        item = _ob(app, OB_PARCIAL)
        _r(app._abrir_pagamento(item))
        assert app.painel_pagamento.conteudo.visible
        _r(app._gerir_obrigacao(item, "editar_obrigacao"))
        assert app.gestao_obrigacao.aberto and not app.painel_pagamento.conteudo.visible
        assert app.financeiro.pagamento_obrigacao_id is None
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "estornar_fornecedor"))
        assert app.gestao_pagamento.aberto and not app.gestao_obrigacao.aberto and app.financeiro.gestao_obrigacao_id is None
    finally:
        repo.fechar()


# ================================================================== estorno de pagamento
def test_estorno_de_pagamento_de_fornecedor_pela_tela_com_previa_e_confirmacao(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        item = _pg(app, PAG_FORNECEDOR)
        saldo = _saldo(repo, "Caixa Interno")
        _r(app._gerir_pagamento(item, "estornar_fornecedor"))
        p = app.gestao_pagamento
        assert p.conteudo.visible and p.titulo.value.startswith("Estornar pagamento")
        assert "estorná-lo" in p.ajuda.value and "histórico permanecem" in p.ajuda.value       # a consequência é explicada
        assert p.btn_confirmar.disabled                                                        # sem prévia, sem confirmar
        _r(p.confirmar(None))
        assert "Gere a prévia" in p.status.value
        p.motivo.value = "Lançado por engano"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa and not p.btn_confirmar.disabled and not p.confirma.visible
        textos = " ".join(_textos_visiveis(p.conteudo))
        assert "R$ 750,00" in textos and "Em aberto da obrigação" in textos and "Saldo hoje, Caixa Interno" in textos
        marcas = _marcas(repo)
        _r(p.mudou(None))                                                                       # editar um campo invalida a prévia
        assert not p.fluxo.tem_previa and p.btn_confirmar.disabled and _marcas(repo) == marcas
        _r(p.gerar_previa(None))
        _r(p.confirmar(None))
        assert "estornado" in p.status.value.lower() and not p.formulario.visible
        led = repo.carregar().ledger
        assert len(led.estornos) == 3 and led.estornos[-1].pagamento_id.startswith(PAG_FORNECEDOR)
        assert led.estornos[-1].data == HOJE and any(x.id.startswith(PAG_FORNECEDOR) for x in led.pagamentos)   # original fica
        assert _saldo(repo, "Caixa Interno") == saldo + 75_000
        # consultas e histórico atualizados: o pagamento aparece estornado e sem ações; o em aberto voltou
        item2 = _pg(app, PAG_FORNECEDOR)
        assert item2.inativo_financeiro and _nomes(_linha_pag(app, item2)) == []
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        assert _ob(app, OB_PARCIAL).saldo_aberto_centavos == 200_000
    finally:
        repo.fechar()


def test_estorno_de_pagamento_de_funcionario_pela_tela_reaproveita_o_servico_existente(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        item = _pg(app, PAG_FUNCIONARIO)
        _r(app._gerir_pagamento(item, "estornar_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "estornar_funcionario" and p.pagamento.funcionario
        p.motivo.value = "Pago em duplicidade"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa
        _r(p.confirmar(None))
        led = repo.carregar().ledger
        assert led.estornos[-1].pagamento_id.startswith(PAG_FUNCIONARIO) and led.estornos[-1].motivo == "Pago em duplicidade"
        assert _pg(app, PAG_FUNCIONARIO).inativo_financeiro
    finally:
        repo.fechar()


def test_recusas_do_estorno_mostram_mensagem_clara_e_nao_gravam(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "estornar_fornecedor"))
        p, marcas = app.gestao_pagamento, _marcas(repo)
        for data, motivo, trecho in (("14/10/2026", "x", "não pode ser futura"), ("05/10/2026", "x", "anterior à data do pagamento"),
                                     ("13/10/2026", "  ", "Informe o motivo"), ("31/02/2026", "x", "Data inexistente"),
                                     ("2026-10-13", "x", "dd/mm/aaaa")):
            p.data.value, p.motivo.value = data, motivo
            _r(p.gerar_previa(None))
            assert not p.fluxo.tem_previa and trecho in p.status.value and p.btn_confirmar.disabled, (data, motivo)
            assert "Traceback" not in p.status.value and _marcas(repo) == marcas
    finally:
        repo.fechar()


# ================================================================== correção de pagamento
def test_correcao_de_pagamento_de_fornecedor_pela_tela_e_atomica_e_mostra_a_prévia(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "corrigir_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "corrigir_fornecedor" and "mesma data" in p.ajuda.value and p.valor.value == "750,00"
        assert p.conta.value and p.meio.value and not p.categoria_func.visible
        p.valor.value, p.motivo.value = "700,00", "Valor digitado errado"
        _r(p.gerar_previa(None))
        textos = " ".join(_textos_visiveis(p.conteudo))
        assert "R$ 750,00" in textos and "R$ 700,00" in textos
        antes, saldo = repo.carregar(), _saldo(repo, "Caixa Interno")
        _r(p.confirmar(None))
        depois = repo.carregar()
        assert depois.revisao == antes.revisao + 1                                              # uma única operação
        led = depois.ledger
        assert led.estornos[-1].pagamento_id.startswith(PAG_FORNECEDOR) and led.pagamentos[-1].corrige_id.startswith(PAG_FORNECEDOR)
        assert led.pagamentos[-1].valor == Decimal("700.00") and led.pagamentos[-1].data == HOJE
        assert _saldo(repo, "Caixa Interno") == saldo + 5_000                                   # 750,00 de volta, 700,00 pagos
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        assert _ob(app, OB_PARCIAL).saldo_aberto_centavos == 130_000
    finally:
        repo.fechar()


def test_correcao_sem_alteracao_e_valor_acima_do_saldo_sao_recusados_sem_rastro(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(app._gerir_pagamento(_pg(app, PAG_FORNECEDOR), "corrigir_fornecedor"))
        p, marcas = app.gestao_pagamento, _marcas(repo)
        p.motivo.value = "Nada muda"
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and "Nada foi alterado" in p.status.value
        p.valor.value = "2.000,01"
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and "maior que o saldo em aberto" in p.status.value
        p.valor.value, p.meio.value = "700,00", None
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and "Escolha o meio" in p.status.value
        assert _marcas(repo) == marcas
    finally:
        repo.fechar()


def test_correcao_de_pagamento_de_funcionario_pela_tela(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_MOVIMENTACOES))
        _r(app._gerir_pagamento(_pg(app, PAG_FUNCIONARIO), "corrigir_fornecedor"))
        p = app.gestao_pagamento
        assert p.modo == "corrigir_funcionario" and p.categoria_func.visible and p.categoria_func.value
        p.valor.value, p.motivo.value = "600,00", "Valor errado"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa
        _r(p.confirmar(None))
        led = repo.carregar().ledger
        assert led.operacoes[-1].tipo == "correcao_pagamento_funcionario" and led.pagamentos[-1].corrige_id.startswith(PAG_FUNCIONARIO)
        assert _pg(app, PAG_FUNCIONARIO).inativo_financeiro
    finally:
        repo.fechar()


# ================================================================== edição e cancelamento de obrigação
def test_edicao_de_obrigacao_sem_pagamentos_libera_valor_e_fornecedor(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        item = _ob(app, OB_PENDENTE)
        _r(app._gerir_obrigacao(item, "editar_obrigacao"))
        p = app.gestao_obrigacao
        assert p.modo == "editar_obrigacao" and not p.valor_ob.disabled and not p.fornecedor.disabled and not p.nota_bloqueio.visible
        p.descricao.value, p.valor_ob.value = "Coleta quinzenal (corrigida)", "3.300,00"
        _r(p.gerar_previa(None))
        textos = " ".join(_textos_visiveis(p.conteudo))
        assert "de R$ 3.200,00 para R$ 3.300,00" in textos
        _r(p.confirmar(None))
        ob = next(o for o in repo.carregar().ledger.obrigacoes if o.id.startswith(OB_PENDENTE))
        assert ob.descricao == "Coleta quinzenal (corrigida)" and ob.valor_original == Decimal("3300.00")
        assert _ob(app, OB_PENDENTE).saldo_aberto_centavos == 330_000
    finally:
        repo.fechar()


def test_edicao_de_obrigacao_com_pagamentos_bloqueia_valor_e_fornecedor_na_tela_e_no_servico(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        _r(app._gerir_obrigacao(_ob(app, OB_PARCIAL), "editar_obrigacao"))
        p = app.gestao_obrigacao
        assert p.valor_ob.disabled and p.fornecedor.disabled and p.nota_bloqueio.visible
        assert "já teve pagamentos" in p.nota_bloqueio.value
        marcas = _marcas(repo)
        p.valor_ob.value = "1.000,00"                                       # mesmo forçando o campo, o serviço recusa
        _r(p.gerar_previa(None))
        assert not p.fluxo.tem_previa and "já teve pagamentos" in p.status.value and _marcas(repo) == marcas
        p.valor_ob.value = "2.000,00"
        p.vencimento.value = "31/10/2026"
        _r(p.gerar_previa(None))
        _r(p.confirmar(None))
        ob = next(o for o in repo.carregar().ledger.obrigacoes if o.id.startswith(OB_PARCIAL))
        assert ob.vencimento == date(2026, 10, 31)
    finally:
        repo.fechar()


def test_cancelamento_sem_pagamentos_nao_pede_confirmacao_extra(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        _r(app._gerir_obrigacao(_ob(app, OB_PENDENTE), "cancelar_obrigacao"))
        p = app.gestao_obrigacao
        p.motivo.value = "Compra duplicada"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa and not p.confirma.visible and not p.btn_confirmar.disabled
        _r(p.confirmar(None))
        item = _ob(app, OB_PENDENTE)
        assert item.estado_codigo == "CANCELADA" and set(_nomes(_linha_pend(app, item))) == {"Detalhes"}
    finally:
        repo.fechar()


def test_cancelamento_com_pagamentos_exige_marcar_a_confirmacao_explicita(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        saldo = _saldo(repo, "Caixa Interno")
        _r(app._gerir_obrigacao(_ob(app, OB_PARCIAL), "cancelar_obrigacao"))
        p = app.gestao_obrigacao
        p.motivo.value = "Fornecedor devolveu a mercadoria"
        _r(p.gerar_previa(None))
        assert p.fluxo.tem_previa and p.confirma.visible and p.btn_confirmar.disabled
        assert "estorna" in p.previa.value and "estornar 1 pagamento" in p.confirma.label
        assert "Pagamentos que serão estornados" in " ".join(_textos_visiveis(p.conteudo))
        marcas = _marcas(repo)
        _r(p.confirmar(None))                                                  # sem marcar: nada acontece
        assert _marcas(repo) == marcas
        p.confirma.value = True
        _r(p.mudou_confirmacao(None))
        assert not p.btn_confirmar.disabled
        _r(p.confirmar(None))
        led = repo.carregar().ledger
        assert led.estornos[-1].pagamento_id.startswith(PAG_FORNECEDOR) and _saldo(repo, "Caixa Interno") == saldo + 75_000
        assert _ob(app, OB_PARCIAL).estado_codigo == "CANCELADA"
    finally:
        repo.fechar()


def test_detalhes_da_obrigacao_listam_pagamentos_e_situacao_sem_formulario(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        _r(app.selecionar_modulo(MODULO_PENDENCIAS))
        _r(app._gerir_obrigacao(_ob(app, OB_PARCIAL), "detalhes"))
        p = app.gestao_obrigacao
        assert p.detalhes.visible and not p.formulario.visible
        textos = " ".join(_textos_visiveis(p.conteudo))
        assert "06/10/2026" in textos and "R$ 750,00" in textos and "Efetivo" in textos
        _r(app._gerir_obrigacao(_ob(app, "ffb1ee16"), "detalhes"))
        assert "Nenhum pagamento" not in " ".join(_textos_visiveis(p.conteudo))
        _r(p.fechar())
        assert not p.aberto and app.financeiro.gestao_obrigacao_id is None
    finally:
        repo.fechar()
