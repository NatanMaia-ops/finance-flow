"""M3.4: configuração inicial da operação, preparo de primeiro acesso, tela Início e navegação entre as áreas (quatro na M3; cinco desde a M4.2-D1, com Sistema).

Bancos sintéticos temporários, relógio fixo em 13/10/2026. Nenhum teste abre janela. O que a tela mostra é conferido também
pelos serviços e pelas marcas do banco (revisão, cabeça, operações e auditoria), nunca só pelo texto exibido.
"""
import asyncio
from datetime import date

import flet as ft
import pytest

from casa_v2.aplicacao.cadastros import MEIOS_PADRAO
from casa_v2.aplicacao.configuracao import ServicoConfiguracaoOperacao
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.dominio import domain
from casa_v2.interface import tema
from casa_v2.interface.cadastros import AdaptadorMeios, FluxoAberturaConta
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.formatacao import formatar_data
from casa_v2.interface.inicio import (
    DESTINO_CONTAS,
    DESTINO_INICIO,
    DESTINO_MEIOS,
    FluxoInicioOperacao,
    consultar_estado_operacao,
)
from casa_v2.interface.mensagens import traduzir
from casa_v2.interface.submissao import Intencao
from casa_v2.navegacao import (
    AplicacaoCasaDoLeite,
    MODULO_CADASTROS,
    MODULO_INICIO,
    MODULO_MOVIMENTACOES,
    MODULO_PENDENCIAS,
    _DESTINO_FORMULARIO,
)
from casa_v2.persistencia.repositorio import RepositorioSqlite
from casa_v2.tela_financeiro import SECAO_ENTRADA, SECAO_OBRIGACAO
from tests.conftest import op
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 10, 13)
INICIO = date(2026, 10, 1)


def _relogio():
    n = iter(range(10_000))
    return lambda: f"2026-10-13T12:{(next(n) // 60) % 60:02d}:{next(n) % 60:02d}+00:00"


def _novo(tmp_path, *, corte=None, nome="novo.sqlite"):
    """Banco novo e vazio: só o esquema (a infraestrutura de teste), nenhuma configuração."""
    return RepositorioSqlite.criar(tmp_path / nome, data_corte=corte, relogio=_relogio())


def _app(tmp_path, *, corte=None, largura=1280):
    repo = _novo(tmp_path, corte=corte)
    pagina = Pagina(width=largura)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, pagina, app


def _definir_inicio(repo, dia=INICIO):
    f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
    assert f.solicitar_previa(formatar_data(dia)).ok
    d = f.confirmar()
    assert d.ok, d.mensagem
    return f


# ------------------------------------------------------------------------------------------------ estado do banco novo
def test_banco_novo_mostra_todos_os_passos_na_ordem_e_nao_esta_preparado(tmp_path):
    repo = _novo(tmp_path)
    try:
        e = consultar_estado_operacao(repo, lambda: HOJE)
        assert e.inicio is None and not e.inicio_definido and not e.preparada
        assert e.corte is None and e.contas_total == 0 and e.contas_ativas == 0
        assert [p.chave for p in e.passos] == [DESTINO_INICIO, DESTINO_MEIOS, DESTINO_CONTAS]
        assert len(e.meios_faltantes) == len(MEIOS_PADRAO)
        assert "depois de definir o início" in e.passos[2].texto
    finally:
        repo.fechar()


def test_estado_acompanha_cada_etapa_ate_ficar_preparado(tmp_path):
    repo = _novo(tmp_path)
    try:
        _definir_inicio(repo)
        e = consultar_estado_operacao(repo, lambda: HOJE)
        assert e.inicio == formatar_data(INICIO) and [p.chave for p in e.passos] == [DESTINO_MEIOS, DESTINO_CONTAS]
        assert "depois de definir" not in e.passos[1].texto
        assert AdaptadorMeios(repo).inicializar_padrao(Intencao()).ok
        assert [p.chave for p in consultar_estado_operacao(repo, lambda: HOJE).passos] == [DESTINO_CONTAS]
        f = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert f.solicitar_previa(nome="Caixa Teste", tipo="caixa", saldo="100,00", data=formatar_data(HOJE)).ok
        assert f.confirmar().ok
        e = consultar_estado_operacao(repo, lambda: HOJE)
        assert e.preparada and e.contas_ativas == 1 and e.passos == ()
    finally:
        repo.fechar()


def test_conta_so_inativa_mantem_o_passo_de_conta(tmp_path):
    repo = _novo(tmp_path)
    try:
        _definir_inicio(repo)
        f = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        f.solicitar_previa(nome="Caixa", tipo="caixa", saldo="0", data=formatar_data(HOJE))
        f.confirmar()
        svc = ServicoContasFinanceiras(repo, hoje=lambda: HOJE)
        lista = svc.listar_contas(incluir_inativos=True)
        svc.alterar_situacao_conta(operation_id=op(5), conta_id=lista.itens[0].id, ativo=False,
                                   esperado_revisao=lista.revisao, esperado_cabeca=lista.cabeca)
        e = consultar_estado_operacao(repo, lambda: HOJE)
        assert e.contas_total == 1 and e.contas_ativas == 0
        assert any(p.chave == DESTINO_CONTAS and "Não há conta ativa" in p.texto for p in e.passos)
    finally:
        repo.fechar()


# ------------------------------------------------------------------------------------------------ configuração inicial
def test_configuracao_valida_grava_uma_vez_e_o_servico_a_le(tmp_path):
    repo = _novo(tmp_path)
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = f.solicitar_previa("01/10/2026")
        assert d.ok and f.tem_previa and "01/10/2026" in f.resumo.aviso and "não pode ser alterada" in f.resumo.aviso
        assert "a partir de 01/10/2026" in f.resumo.aviso
        assert _marcas(repo) == antes                                  # a prévia não grava
        d = f.confirmar()
        assert d.ok and d.mensagem == "Início da operação definido em 01/10/2026."
        lido = ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).exigir_inicio_operacao()
        assert lido.data == INICIO
        depois = _marcas(repo)
        assert depois[0] == antes[0] + 1 and depois[2] == antes[2] + 1 and depois[3] == antes[3] + 1
        assert not f.tem_previa
    finally:
        repo.fechar()


@pytest.mark.parametrize("texto, trecho", [("", "Informe a data"), ("31/02/2026", "inexistente"),
                                           ("2026-10-01", "dd/mm/aaaa"), ("abc", "dd/mm/aaaa"),
                                           ("14/10/2026", "não pode ser futura"), ("01/01/2027", "não pode ser futura")])
def test_datas_invalidas_e_futuras_sao_recusadas_sem_rastro(tmp_path, texto, trecho):
    repo = _novo(tmp_path)
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = f.solicitar_previa(texto)
        assert not d.ok and trecho in d.mensagem and not f.tem_previa
        assert f.confirmar().ok is False                                # sem prévia não há o que confirmar
        assert _marcas(repo) == antes
        assert ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).obter_inicio_operacao() is None
    finally:
        repo.fechar()


def test_hoje_e_aceito_e_o_servico_tambem_recusa_data_futura_com_mensagem_traduzida(tmp_path):
    repo = _novo(tmp_path)
    try:
        svc = ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE)
        with pytest.raises(domain.ValidationError) as exc:
            svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 10, 14))
        assert traduzir(exc.value).mensagem == "A data de início não pode ser futura."
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        assert f.solicitar_previa("13/10/2026").ok and f.confirmar().ok
    finally:
        repo.fechar()


def test_segunda_configuracao_e_recusada_pela_tela_e_pelo_servico(tmp_path):
    repo = _novo(tmp_path)
    try:
        _definir_inicio(repo)
        antes = _marcas(repo)
        d = FluxoInicioOperacao(repo, hoje=lambda: HOJE).solicitar_previa("02/10/2026")
        assert not d.ok and "já foi definido e não pode ser alterado" in d.mensagem
        with pytest.raises(domain.ValidationError) as exc:                 # o serviço decide de novo
            ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(
                operation_id=op(2), data_inicio=date(2026, 10, 2))
        assert traduzir(exc.value).mensagem == "O início da operação já foi definido e não pode ser alterado."
        assert _marcas(repo) == antes
        assert ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).exigir_inicio_operacao().data == INICIO
    finally:
        repo.fechar()


def test_cancelar_antes_de_confirmar_nao_grava_e_nao_deixa_confirmar(tmp_path):
    repo = _novo(tmp_path)
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        assert f.solicitar_previa("01/10/2026").ok
        f.cancelar()
        assert not f.tem_previa and f.resumo is None
        d = f.confirmar()
        assert not d.ok and "antes de confirmar" in d.mensagem
        assert _marcas(repo) == antes
        assert f.solicitar_previa("05/10/2026").ok and f.confirmar().ok          # depois pode configurar normalmente
        assert ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).exigir_inicio_operacao().data == date(2026, 10, 5)
    finally:
        repo.fechar()


def test_confirmar_duas_vezes_nao_duplica_e_replay_do_servico_e_idempotente(tmp_path):
    repo = _novo(tmp_path)
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        f.solicitar_previa("01/10/2026")
        assert f.confirmar().ok
        depois = _marcas(repo)
        assert not f.confirmar().ok and _marcas(repo) == depois                  # o segundo clique não faz nada
        n = repo._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE tipo = 'configurar_inicio_operacao'").fetchone()[0]
        assert n == 1
        svc = ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE)
        r = svc.configurar_inicio_operacao(operation_id=f.intencao.operation_id, data_inicio=INICIO)
        assert r.replay is True and _marcas(repo) == depois
    finally:
        repo.fechar()


def test_com_data_de_corte_o_inicio_nao_pode_ser_posterior_a_ela(tmp_path):
    repo = _novo(tmp_path, corte=date(2026, 9, 1))
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = f.solicitar_previa("02/09/2026")
        assert not d.ok and "data de corte em 01/09/2026" in d.mensagem and "nenhuma conta poderia ser aberta" in d.mensagem
        assert _marcas(repo) == antes
        d = f.solicitar_previa("01/09/2026")
        assert d.ok and "01/09/2026, a data de corte do banco" in f.resumo.aviso
        assert f.confirmar().ok
        e = consultar_estado_operacao(repo, lambda: HOJE)
        assert e.corte == "01/09/2026" and e.inicio == "01/09/2026"
        # com início igual ao corte a primeira conta realmente pode abrir (na data de corte)
        c = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert c.solicitar_previa(nome="Conta", tipo="banco", saldo="10,00", data="01/09/2026").ok and c.confirmar().ok
    finally:
        repo.fechar()


def test_inicio_anterior_ao_corte_e_aceito_e_a_conta_abre_no_corte(tmp_path):
    repo = _novo(tmp_path, corte=date(2026, 9, 1))
    try:
        f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
        assert f.solicitar_previa("15/08/2026").ok and f.confirmar().ok
        c = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert c.solicitar_previa(nome="Conta", tipo="banco", saldo="0", data="01/09/2026").ok and c.confirmar().ok
    finally:
        repo.fechar()


def test_abertura_de_conta_antes_e_depois_da_configuracao(tmp_path):
    repo = _novo(tmp_path)
    try:
        c = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        antes = _marcas(repo)
        d = c.solicitar_previa(nome="Caixa", tipo="caixa", saldo="0", data=formatar_data(HOJE))
        assert not d.ok and "Defina-a na tela Início" in d.mensagem and _marcas(repo) == antes
        _definir_inicio(repo)
        assert c.solicitar_previa(nome="Caixa", tipo="caixa", saldo="0", data="30/09/2026").ok is False     # antes do início
        assert c.solicitar_previa(nome="Caixa", tipo="caixa", saldo="0", data=formatar_data(HOJE)).ok
        assert c.confirmar().ok
    finally:
        repo.fechar()


# ------------------------------------------------------------------------------------------------ telas
def test_primeiro_acesso_na_tela_mostra_preparo_formulario_e_posicao_nao_apurada(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        pi = app.painel_inicio
        assert pi.conteudo.visible and pi.painel_preparo.visible and pi.formulario.visible
        textos = _textos_visiveis(pi.conteudo)
        assert "Defina a data de início da operação." in textos
        assert any("meios de pagamento padrão" in t for t in textos)
        assert any("Abra a primeira conta financeira" in t for t in textos)
        assert pi.data.value in (None, "")                       # nenhuma data presumida para um campo irreversível
        assert pi.btn_confirmar.disabled
        # a posição não é apresentada como zero apurado
        assert app.financeiro.cartoes_posicao == []
        assert "ainda não apurada" in app.financeiro.resumo_referencia_posicao.value
        assert app.financeiro.bloco_inicio is pi.conteudo
    finally:
        repo.fechar()


def test_tela_configura_o_inicio_em_duas_etapas_e_exibe_somente_leitura(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            pi = app.painel_inicio
            antes = _marcas(repo)
            pi.data.value = "14/10/2026"
            await pi.gerar_previa(None)
            assert "não pode ser futura" in pi.status.value and pi.status.color != tema.SUCESSO
            assert pi.data.value == "14/10/2026" and pi.btn_confirmar.disabled and _marcas(repo) == antes
            pi.data.value = "01/10/2026"
            await pi.gerar_previa(None)
            assert pi.btn_confirmar.disabled is False and pi.btn_cancelar.visible and "01/10/2026" in pi.previa.value
            await pi.cancelar(None)
            assert pi.btn_confirmar.disabled and not pi.btn_cancelar.visible and _marcas(repo) == antes
            assert "Nada foi gravado" in pi.status.value
            await pi.gerar_previa(None)
            await pi.confirmar(None)
            assert pi.status.value == "Início da operação definido em 01/10/2026." and pi.status.color == tema.SUCESSO
            assert not pi.formulario.visible and pi.estado.inicio == "01/10/2026"
            assert pi.lido.visible and "não pode ser alterada" in pi.lido.value
            assert all("Defina a data de início" not in t for t in _textos_visiveis(pi.painel_preparo))
            assert ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).exigir_inicio_operacao().data == INICIO
            n = repo._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE tipo = 'configurar_inicio_operacao'").fetchone()[0]
            assert n == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_preparado_o_bloco_some_e_ficam_os_atalhos_com_a_data_somente_leitura(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            _definir_inicio(repo)
            AdaptadorMeios(repo).inicializar_padrao(Intencao())
            c = FluxoAberturaConta(repo, hoje=lambda: HOJE)
            c.solicitar_previa(nome="Caixa", tipo="caixa", saldo="250,00", data=formatar_data(HOJE))
            c.confirmar()
            await app.selecionar_modulo(MODULO_INICIO)
            pi = app.painel_inicio
            assert not pi.painel_preparo.visible and pi.atalhos.visible and pi.lido.visible
            assert "Início da operação: 01/10/2026" in pi.lido.value
            assert {"Registrar entrada", "Registrar obrigação", "Ver pendências", "Abrir Cadastros"} <= set(_textos_botoes(pi.atalhos))
            # com conta aberta a posição é apurada de verdade (R$ 250,00), sem esconder
            assert app.financeiro.cartoes_posicao and any("250,00" in t for t in _textos_visiveis(app.financeiro.cards_consolidados))
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def _textos_botoes(raiz) -> list[str]:
    import flet as ft
    saida = []
    for c in _percorrer(raiz):
        if isinstance(c, (ft.Button, ft.OutlinedButton, ft.TextButton)):
            conteudo = c.content if getattr(c, "content", None) is not None else getattr(c, "text", "")
            if isinstance(conteudo, str):
                saida.append(conteudo)
    return saida


def test_atalhos_abrem_o_formulario_ou_a_secao_correspondente(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.ir_para("entrada")
            assert app.modulo_atual == MODULO_MOVIMENTACOES and app.financeiro.indice_secao == SECAO_ENTRADA
            assert app.financeiro.secoes[SECAO_ENTRADA].visible and not app.financeiro.secoes[SECAO_OBRIGACAO].visible
            await app.ir_para("obrigacao")
            assert app.modulo_atual == MODULO_MOVIMENTACOES and app.financeiro.indice_secao == SECAO_OBRIGACAO
            await app.ir_para("pendencias")
            assert app.modulo_atual == MODULO_PENDENCIAS and app.financeiro.indice_secao == 0
            for destino, indice in (("fornecedores", 1), ("categorias", 2), ("contas", 3), ("meios", 4), ("cadastros", 0)):
                await app.ir_para(destino)
                assert app.modulo_atual == MODULO_CADASTROS and app.area_cadastros.indice == indice, destino
            await app.ir_para("inicio")
            assert app.modulo_atual == MODULO_INICIO and app.painel_inicio.conteudo.visible
            antes = app.modulo_atual
            await app.ir_para("destino-inexistente")
            assert app.modulo_atual == antes
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_bloco_de_inicio_so_aparece_na_area_inicio(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            assert app.painel_inicio.conteudo.visible
            for chave in (MODULO_MOVIMENTACOES, MODULO_PENDENCIAS):
                await app.selecionar_modulo(chave)
                assert not app.painel_inicio.conteudo.visible, chave
            await app.selecionar_modulo(MODULO_INICIO)
            assert app.painel_inicio.conteudo.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_estado_vazio_dos_formularios_leva_ao_cadastro_que_resolve(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            e, o = app.form_entrada, app.form_obrigacao
            assert e.vazio.visible and e.btn_cadastros.visible and e.btn.disabled
            assert "Cadastre em Cadastros" in e.vazio.value and "próxima versão" not in e.vazio.value
            await e._ir_cadastros(None)
            assert app.modulo_atual == MODULO_CADASTROS and app.area_cadastros.indice == 3     # contas (não há conta)
            assert o.vazio.visible and o._destino_vazio == "fornecedores"
            await app.ir_para("entrada")
            await o._ir_cadastros(None)
            assert app.area_cadastros.indice == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_cadastro_alterado_atualiza_o_bloco_de_inicio_sem_voltar_a_tela(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            pi = app.painel_inicio
            assert [p.data for p in pi.passos.controls] == ["pendente", "pendente", "pendente"]
            await app.selecionar_modulo(MODULO_CADASTROS)
            _definir_inicio(repo)                                      # mudança feita por outro caminho de serviço
            app.area_cadastros.meios.btn.disabled = False
            await app.area_cadastros.meios.inicializar(None)           # a tela de meios avisa a aplicação
            assert [p.data for p in pi.passos.controls] == ["concluido", "concluido", "pendente"]
            assert pi.estado.inicio == "01/10/2026" and not pi.estado.meios_faltantes
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_fluxo_completo_por_telas_entrada_obrigacao_pagamento_atualizam_inicio_e_pendencias(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            pi = app.painel_inicio
            pi.data.value = "01/10/2026"
            await pi.gerar_previa(None)
            await pi.confirmar(None)
            await app.ir_para("meios")
            await app.area_cadastros.meios.inicializar(None)
            cont = app.area_cadastros.contas
            await app.ir_para("contas")
            cont.nome.value, cont.tipo.value, cont.saldo.value, cont.data.value = "Conta Banco", "banco", "1000,00", "13/10/2026"
            await cont.gerar_previa(None)
            await cont.confirmar(None)
            assert cont.status.value.startswith("Conta 'Conta Banco' aberta")
            f, c = app.area_cadastros.fornecedores, app.area_cadastros.categorias
            f.nome.value = "Fornecedor A"
            await f.cadastrar(None)
            c.nome.value = "Categoria A"
            await c.cadastrar(None)
            assert pi.estado.preparada and not pi.painel_preparo.visible

            await app.ir_para("entrada")
            fe = app.form_entrada
            fe.descricao.value, fe.valor.value = "Venda", "200,00"
            fe.conta.value = fe.conta.options[0].key
            fe.meio.value = next(o.key for o in fe.meio.options if o.text == "PIX")
            await fe.registrar(None)
            assert fe.status.color == tema.SUCESSO, fe.status.value

            await app.ir_para("obrigacao")
            fo = app.form_obrigacao
            fo.fornecedor.value, fo.categoria.value = fo.fornecedor.options[0].key, fo.categoria.options[0].key
            fo.descricao.value, fo.valor.value, fo.condicao.value, fo.vencimento.value = "Leite", "300,00", "À vista", "20/10/2026"
            await fo.registrar(None)
            assert fo.status.color == tema.SUCESSO, fo.status.value

            await app.ir_para("pendencias")
            assert any("Leite" in t for t in _textos_visiveis(app.financeiro.lista_pendencias))
            await app.ir_para("inicio")
            posicao = " ".join(_textos_visiveis(app.financeiro.cards_consolidados))
            assert "R$ 1.200,00" in posicao and "R$ 300,00" in posicao, posicao     # 1.000 + 200; pendência 300
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_reabrir_o_banco_preserva_a_configuracao_e_recusa_nova(tmp_path):
    repo = _novo(tmp_path)
    caminho = repo.caminho
    _definir_inicio(repo)
    repo.fechar()
    repo2 = RepositorioSqlite.abrir(caminho, relogio=_relogio())
    try:
        e = consultar_estado_operacao(repo2, lambda: HOJE)
        assert e.inicio == "01/10/2026" and not any(p.chave == DESTINO_INICIO for p in e.passos)
        d = FluxoInicioOperacao(repo2, hoje=lambda: HOJE).solicitar_previa("05/10/2026")
        assert not d.ok and "não pode ser alterado" in d.mensagem
        pagina = Pagina()
        app = AplicacaoCasaDoLeite(pagina, repo2, hoje=lambda: HOJE)
        app.montar()
        assert not app.painel_inicio.formulario.visible and app.painel_inicio.lido.visible
        n = repo2._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE tipo = 'configurar_inicio_operacao'").fetchone()[0]
        assert n == 1
    finally:
        repo2.fechar()


@pytest.mark.parametrize("largura", [1280, 900, 640])
def test_quatro_areas_montam_em_todas_as_larguras_e_preservam_as_secoes(tmp_path, largura):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, largura=largura)
        try:
            for chave in (MODULO_MOVIMENTACOES, MODULO_PENDENCIAS, MODULO_CADASTROS, MODULO_INICIO):
                await app.selecionar_modulo(chave)
            assert app.area_cadastros.botoes and len(app.area_cadastros.secoes) == 5
            assert app.financeiro.bloco_inicio is not None
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ contratos e arquitetura
def test_constantes_de_navegacao_acompanham_as_secoes_da_tela_financeira():
    assert _DESTINO_FORMULARIO == {"entrada": SECAO_ENTRADA, "obrigacao": SECAO_OBRIGACAO}


def test_interface_do_inicio_nao_usa_sql_float_nem_servico_experimental():
    import pathlib
    import casa_v2
    raiz = pathlib.Path(casa_v2.__file__).parent
    for nome in ("interface/inicio.py", "tela_inicio.py"):
        texto = (raiz / nome).read_text(encoding="utf-8")
        assert "ServicoFinanceiro" not in texto, nome
        for proibido in ("sqlite3", ".execute(", "float(", "Decimal(", "calculations", "repo.executar", "DELETE"):
            assert proibido not in texto, (nome, proibido)
    assert "import flet" not in (raiz / "interface/inicio.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------ M3.5-A: painel de contas e início sugerido
def _cenario_varias_contas(repo):
    """Banco novo sem corte: início explícito, meios e quatro contas (caixa zerado e três bancos). Só serviços/adaptadores."""
    from casa_v2.interface.cadastros import AdaptadorCatalogo
    _definir_inicio(repo)
    assert AdaptadorMeios(repo).inicializar_padrao(Intencao()).ok
    for nome, tipo, saldo in (("Caixa Loja", "caixa", "0"), ("Banco A", "banco", "1.000,00"),
                              ("Banco B", "banco", "500,00"), ("Banco C", "banco", "200,00")):
        f = FluxoAberturaConta(repo, hoje=lambda: HOJE)
        assert f.solicitar_previa(nome=nome, tipo=tipo, saldo=saldo, data=formatar_data(HOJE)).ok, nome
        assert f.confirmar().ok, nome
    assert AdaptadorCatalogo(repo, "fornecedor").cadastrar(Intencao(), "Forn Painel").ok
    assert AdaptadorCatalogo(repo, "categoria").cadastrar(Intencao(), "Cat Painel").ok


def _cartoes(app):
    """Nome da conta -> (textos, cartão). A tela só exibe o que o serviço devolveu."""
    saida = {}
    for c in app.financeiro.cartoes_contas:
        t = _textos_visiveis(c)
        saida[t[0]] = (t, c)
    return saida


def _movimentar(app, repo):
    """Entrada de R$ 300 no Banco A e pagamento de R$ 100 pelo Caixa (saldo zero: fica negativo, com confirmação)."""
    from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes, FluxoPagamentoFornecedor, cadastros_de_movimentacao
    cad = cadastros_de_movimentacao(repo)
    conta = {o.nome: o.id for o in cad.contas}
    pix = next(o.id for o in cad.meios_pagamento if o.nome == "PIX")
    mov = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE)
    assert mov.registrar_entrada(Intencao(), conta_id=conta["Banco A"], meio_id=pix, data=formatar_data(HOJE),
                                 valor="300,00", descricao="Venda").ok
    assert mov.criar_obrigacao(Intencao(), fornecedor_id=cad.fornecedores[0].id, categoria_id=cad.categorias[0].id,
                               descricao="Insumo", valor="100,00", data_origem=formatar_data(HOJE),
                               vencimento="20/12/2026", condicao="A vista").ok
    ob = next(i.obrigacao_id for i in AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias().itens)
    f = FluxoPagamentoFornecedor(repo, hoje=lambda: HOJE)
    assert f.solicitar_previa(obrigacao_id=ob, conta_id=conta["Caixa Loja"], meio_id=pix, data=formatar_data(HOJE),
                              valor="100,00").ok
    assert f.resumo.exige_confirmacao
    assert f.confirmar(confirmou_saldo_negativo=True).ok
    app.atualizar_consultas()


def test_banco_novo_sem_corte_com_varias_contas_mostra_cartoes_e_consolidado_do_servico(tmp_path):
    repo, pagina, app = _app(tmp_path)                       # corte=None: o banco do MVP
    try:
        assert repo.carregar().ledger.data_corte is None
        _cenario_varias_contas(repo)
        app.atualizar_apos_cadastro()
        cartoes = _cartoes(app)
        assert list(cartoes) == ["Caixa Loja", "Banco A", "Banco B", "Banco C"]
        assert all(any(t.startswith("Tipo: ") for t in textos) for textos, _ in cartoes.values())
        servico = {c.nome: c.saldo_real for c in AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao().contas}
        for nome, (textos, _) in cartoes.items():
            assert servico[nome] in textos, nome                       # o valor exibido é o do serviço
        assert "R$ 0,00" in cartoes["Caixa Loja"][0] and "Saldo real" in cartoes["Caixa Loja"][0]     # zero: normal, sem alarme
        assert "R$ 1.000,00" in cartoes["Banco A"][0] and "R$ 500,00" in cartoes["Banco B"][0]
        destaque = app.financeiro.cartoes_posicao[0]                                              # 0 + 1.000 + 500 + 200
        assert "R$ 1.700,00" in _textos_visiveis(destaque) and destaque.border is not None
        # cartões da mesma linha com a mesma altura (Row esticada); até 3 por linha, mesmo com poucas contas
        linhas = app.financeiro.lista_contas_posicao.controls
        assert all(isinstance(r, ft.Row) and r.intrinsic_height for r in linhas) and len(linhas) == 2      # 3 + 1 no grande
    finally:
        repo.fechar()


def test_cartoes_atualizam_apos_entrada_e_pagamento_com_saldo_negativo_em_destaque(tmp_path):
    from casa_v2.interface.formatacao import formatar_reais
    repo, pagina, app = _app(tmp_path)
    try:
        _cenario_varias_contas(repo)
        app.atualizar_apos_cadastro()
        _movimentar(app, repo)
        cartoes = _cartoes(app)
        assert "R$ 1.300,00" in cartoes["Banco A"][0]                  # entrada
        textos, cartao = cartoes["Caixa Loja"]
        assert formatar_reais(-10_000) in textos and "Saldo real (negativo)" in textos      # texto além da cor
        assert cartao.border is not None and cartao.border.top.color == tema.ALERTA
        assert "Saldo real" in cartoes["Banco A"][0] and cartoes["Banco A"][1].border.top.color == tema.BORDA
        assert "R$ 1.900,00" in _textos_visiveis(app.financeiro.cartoes_posicao[0])         # -100 + 1.300 + 500 + 200
    finally:
        repo.fechar()


def test_conta_inativa_com_saldo_continua_no_painel_marcada_como_inativa(tmp_path):
    from casa_v2.interface.cadastros import AdaptadorContas
    repo, pagina, app = _app(tmp_path)
    try:
        _cenario_varias_contas(repo)
        ad = AdaptadorContas(repo, hoje=lambda: HOJE)
        banco_b = next(i.id for i in ad.listar().itens if i.nome == "Banco B")
        assert ad.alterar_situacao(Intencao(), banco_b, False).ok
        app.atualizar_apos_cadastro()
        cartoes = _cartoes(app)
        assert list(cartoes) == ["Caixa Loja", "Banco A", "Banco B", "Banco C"]            # nada some
        textos, cartao = cartoes["Banco B"]
        assert "R$ 500,00" in textos and any(t.startswith("Conta inativa") for t in textos)
        assert cartao.bgcolor == tema.BORDA                                                 # aparência distinta, além do texto
        assert not any(t.startswith("Conta inativa") for t in cartoes["Banco A"][0])
        assert "R$ 1.700,00" in _textos_visiveis(app.financeiro.cartoes_posicao[0])         # o consolidado vem do serviço
    finally:
        repo.fechar()


def test_reabrir_o_banco_preserva_contas_e_saldos_e_mostra_os_mesmos_cartoes(tmp_path):
    repo, pagina, app = _app(tmp_path)
    caminho = repo.caminho
    _cenario_varias_contas(repo)
    app.atualizar_apos_cadastro()
    _movimentar(app, repo)
    antes = {n: t for n, (t, _) in _cartoes(app).items()}
    repo.fechar()
    repo2 = RepositorioSqlite.abrir(caminho, relogio=_relogio())
    try:
        app2 = AplicacaoCasaDoLeite(Pagina(), repo2, hoje=lambda: HOJE)
        app2.montar()
        assert {n: t for n, (t, _) in _cartoes(app2).items()} == antes
        assert repo2.carregar().ledger.data_corte is None
    finally:
        repo2.fechar()


@pytest.mark.parametrize("largura", [1280, 900, 640])
def test_varias_contas_montam_nas_tres_larguras(tmp_path, largura):
    async def fluxo():
        repo, pagina, app = _app(tmp_path, largura=largura)
        try:
            _cenario_varias_contas(repo)
            _movimentar(app, repo)
            await app.selecionar_modulo(MODULO_INICIO)
            assert len(app.financeiro.cartoes_contas) == 4
            por_linha = {1280: 3, 900: 2, 640: 2}[largura]
            linhas = app.financeiro.lista_contas_posicao.controls
            assert len(linhas) == -(-4 // por_linha) and all(len(r.controls) == por_linha for r in linhas)
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_data_de_hoje_e_apenas_sugestao_e_nunca_e_gravada_sozinha(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            pi = app.painel_inicio
            assert pi.data.value in (None, "") and "Sugestão: a data de hoje, 13/10/2026" in pi.sugestao.value
            antes = _marcas(repo)
            await pi.usar_hoje(None)
            assert pi.data.value == "13/10/2026" and pi.btn_confirmar.disabled and not pi.fluxo.tem_previa
            assert _marcas(repo) == antes and consultar_estado_operacao(repo, lambda: HOJE).inicio is None
            await pi.gerar_previa(None)
            assert pi.btn_confirmar.disabled is False and _marcas(repo) == antes              # prévia ainda não grava
            await pi.confirmar(None)
            assert consultar_estado_operacao(repo, lambda: HOJE).inicio == "13/10/2026"
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_painel_de_contas_nao_calcula_saldo_nem_cria_conta_principal():
    import pathlib
    import casa_v2
    texto = (pathlib.Path(casa_v2.__file__).parent / "tela_financeiro.py").read_text(encoding="utf-8")
    inicio = texto.index("def _cartao_conta")
    trecho = texto[inicio:texto.index("class TelaFinanceiro")].split("def _colunas_de_cartoes")[0]
    for proibido in ("sum(", "float(", "Decimal(", "principal", "preferencia", "sorted(", "max(", "min("):
        assert proibido not in trecho, proibido
