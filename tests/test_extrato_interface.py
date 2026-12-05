"""FIN-01B: interface do extrato (Cadastros > Contas financeiras > "Ver extrato"). Nenhum teste abre janela; dados sintéticos.

O que a tela mostra é conferido contra o serviço e contra ``calc.saldo_real``, nunca só pelo texto exibido.
"""
import asyncio
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import flet as ft

from casa_v2.aplicacao import consultas_financeiras as cf
from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.aplicacao.pagamentos_funcionarios import _centavos
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain as d
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.formatacao import formatar_reais
from casa_v2.interface.mensagens import traduzir
from casa_v2.navegacao import AplicacaoCasaDoLeite
from casa_v2.tela_extrato import AVISO_MESMA_DATA
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_cadastros_interface import HOJE, _app
from tests.test_extrato_conta import C0, ledger_sintetico
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

CAIXA = g.uid("conta0")                       # "Caixa Interno" na demonstração do C2


def _rodar(corotina):
    return asyncio.run(corotina)


def _abrir(contas, conta_id):
    async def fluxo():
        contas.selecao.value = conta_id
        await contas.selecionou(None)
        await contas.ver_extrato(None)
    _rodar(fluxo())


def _app_sintetico(tmp_path, ledger):
    repo = RepositorioSqlite.criar(tmp_path / "ext.sqlite", data_corte=g.CORTE)
    semear(repo, ledger)
    pagina = Pagina(width=1280)
    app = AplicacaoCasaDoLeite(pagina, repo, hoje=lambda: HOJE)
    app.montar()
    return repo, app


def _botoes(raiz):
    return [c for c in _percorrer(raiz) if isinstance(c, (ft.Button, ft.OutlinedButton))]


# ------------------------------------------------------------------ ação "Ver extrato"
def test_ver_extrato_so_aparece_com_uma_conta_escolhida_e_fica_em_editar_conta(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        assert contas.btn_extrato.visible is False and contas.extrato.container.visible is False
        contas.selecao.value = CAIXA
        _rodar(contas.selecionou(None))
        assert contas.btn_extrato.visible is True and contas.btn_extrato.content == "Ver extrato"
        corpo = contas.construir()
        contas.modo = "editar"                                                   # FIN-02: o painel só aparece quando aberto
        contas._aplicar_modo()
        gerenciar = next(c for c in corpo.controls if "Editar conta" in _textos_visiveis(c))
        assert contas.btn_extrato in list(_percorrer(gerenciar))
        contas.selecao.value = None
        _rodar(contas.selecionou(None))
        assert contas.btn_extrato.visible is False
    finally:
        repo.fechar()


def test_extrato_abre_com_identificacao_resumo_e_linhas_conferidos_com_o_livro(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        ext = contas.extrato
        ledger = repo.carregar().ledger
        esperado = formatar_reais(_centavos(calc.saldo_real(ledger, CAIXA, HOJE)))
        textos = _textos_visiveis(ext.container)
        assert ext.container.visible is True and "Extrato da conta" in textos and "Caixa Interno" in textos
        assert any("aberta em 01/01/2026 com saldo inicial R$ 2.500,00" in t for t in textos)
        assert "Saldo de abertura" in textos and "Saldo ao final do período" in textos and "Saldo atual" in textos
        assert "Entradas no período" in textos and "Saídas no período" in textos
        assert esperado in textos and ext.extrato.saldo_atual == esperado
        assert any(t.startswith("Período: 01/01/2026 a 13/10/2026") for t in textos)
        assert len(ext.lista.controls) == len(ext.extrato.linhas) > 0
        assert any(t.startswith("Saldo ") for t in textos)
        assert any(t.startswith("Saída ") for t in textos) and any(t.startswith("Entrada ") for t in textos)
    finally:
        repo.fechar()


def test_linhas_informativas_de_cheque_dizem_que_nao_alteram_o_saldo(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, g.uid("conta1"))            # tem cheque emitido, compensado e cancelado na demonstração
        textos = _textos_visiveis(contas.extrato.container)
        assert "Cheque emitido" in textos and "Cheque compensado" in textos and "Cheque cancelado" in textos
        assert any("não altera o saldo" in t for t in textos)
        assert any(t.startswith("Cheques emitidos e ainda não compensados: R$ 2.600,00") for t in textos)
    finally:
        repo.fechar()


# ------------------------------------------------------------------ período, estado vazio e erros
def test_periodo_sem_movimentacao_mostra_estado_vazio_e_saldo_de_abertura(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        ext = contas.extrato
        ext.filtro_inicio.value, ext.filtro_fim.value = "01/01/2026", "02/01/2026"
        _rodar(ext.aplicar(None))
        textos = _textos_visiveis(ext.container)
        assert "Nenhuma movimentação no período escolhido." in textos and ext.lista.controls == []
        assert "Saldo de abertura" in textos and textos.count("R$ 2.500,00") == 2       # saldo de abertura e saldo final (o atual já mudou)
        _rodar(ext.limpar(None))
        assert ext.filtro_inicio.value == ext.filtro_fim.value == "" and len(ext.lista.controls) > 0
    finally:
        repo.fechar()


def test_periodo_historico_rotula_saldo_anterior_e_nao_confunde_final_com_atual(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        ext = contas.extrato
        ext.filtro_inicio.value, ext.filtro_fim.value = "01/10/2026", "07/10/2026"
        _rodar(ext.aplicar(None))
        v = ext.extrato
        ledger = repo.carregar().ledger
        assert v.rotulo_saldo_anterior == "Saldo anterior ao período"
        assert v.saldo_anterior == formatar_reais(_centavos(calc.saldo_real(ledger, CAIXA, date(2026, 9, 30))))
        assert v.saldo_final == formatar_reais(_centavos(calc.saldo_real(ledger, CAIXA, date(2026, 10, 7))))
        assert v.saldo_final != v.saldo_atual
        assert "Saldo anterior ao período" in _textos_visiveis(ext.container)
    finally:
        repo.fechar()


def test_periodo_invalido_mostra_mensagem_controlada_e_nenhum_valor(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        ext = contas.extrato
        for inicio, fim, trecho in [("31/02/2026", "", "Data inexistente"), ("abc", "", "Use o formato dd/mm/aaaa"),
                                    ("10/10/2026", "01/10/2026", "A data inicial não pode ser posterior"),
                                    ("14/10/2026", "", "não pode ser depois de hoje"),
                                    ("", "31/12/2025", "termina antes da abertura")]:
            ext.filtro_inicio.value, ext.filtro_fim.value = inicio, fim
            _rodar(ext.aplicar(None))
            textos = _textos_visiveis(ext.container)
            assert any(trecho in t for t in textos), (inicio, fim, textos)
            assert ext.status.visible and ext.lista.controls == [] and ext.resumo.controls == []
            assert not any(t.startswith("R$") for t in textos) and "Saldo atual" not in textos
        ext.filtro_inicio.value = ext.filtro_fim.value = ""
        _rodar(ext.aplicar(None))
        assert ext.status.visible is False and ext.resumo.controls                    # volta a funcionar
    finally:
        repo.fechar()


def test_divergencia_de_saldo_nao_exibe_valores_financeiros(tmp_path, monkeypatch):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        real = calc.saldo_real
        monkeypatch.setattr(cf.calc, "saldo_real", lambda *a, **k: real(*a, **k) + Decimal("0.01"))
        _abrir(contas, CAIXA)
        textos = _textos_visiveis(contas.extrato.container)
        assert any("não pôde ser conferido com o saldo da conta" in t for t in textos)
        assert not any(t.startswith("R$") or t.startswith("Saldo ") for t in textos)
        assert contas.extrato.lista.controls == [] and contas.extrato.resumo.controls == []
    finally:
        repo.fechar()


def test_mensagens_traduzidas_do_extrato_nao_ecoam_entrada():
    assert "não pôde ser conferido" in traduzir(d.ValidationError("extrato: divergencia com o saldo da conta (final)")).mensagem
    assert traduzir(d.ValidationError("extrato: conta inexistente")).mensagem == "Conta não encontrada. Atualize a tela."


# ------------------------------------------------------------------ paginação e leitura única
def test_paginacao_mostra_50_por_pagina_sem_reler_o_livro_e_com_totais_do_conjunto(tmp_path):
    entradas = tuple(d.Entrada(g.uid(f"e{i}"), date(2026, 2, 1) + timedelta(days=i % 60), C0, g.uid("pix"),
                               g.cents(100), f"Entrada {i}") for i in range(120))
    repo, app = _app_sintetico(tmp_path, replace(g.base(), entradas=entradas))
    try:
        contas = app.area_cadastros.contas
        leituras = []
        original = repo.carregar
        repo.carregar = lambda: (leituras.append(1), original())[1]
        _abrir(contas, C0)
        ext = contas.extrato
        assert len(leituras) == 1                                      # uma leitura do Ledger por consulta
        assert len(ext.lista.controls) == 50 and ext.paginador.paginas == 3 and len(ext.extrato.linhas) == 120
        assert "Página 1 de 3" in _textos_visiveis(ext.container) and "Exibindo 1–50 de 120" in _textos_visiveis(ext.container)
        assert ext.extrato.total_entradas == formatar_reais(120 * 100)          # total do conjunto, não da página
        _rodar(ext.paginador._proxima(None))
        _rodar(ext.paginador._proxima(None))
        assert ext.paginador.pagina == 3 and len(ext.lista.controls) == 20
        assert len(leituras) == 1                                      # mudar de página não relê o Ledger
        _rodar(ext.aplicar(None))
        assert ext.paginador.pagina == 1 and len(leituras) == 2
    finally:
        repo.fechar()


def test_conta_so_com_abertura_mostra_vazio_sem_historico(tmp_path):
    repo, app = _app_sintetico(tmp_path, g.base())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, g.uid("conta1"))
        textos = _textos_visiveis(contas.extrato.container)
        assert "Nenhuma movimentação nesta conta." in textos and contas.extrato.lista.controls == []
        assert textos.count("R$ 500.000,00") == 3          # anterior (abertura), final e atual
    finally:
        repo.fechar()


# ------------------------------------------------------------------ somente leitura, atualização e fechamento
def test_abrir_aplicar_e_fechar_nao_escrevem_nada(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        marcas, arquivo = _marcas(repo), testemunha.caminho_de(repo.caminho)
        antes, marco = arquivo.read_bytes(), testemunha.ler(repo.caminho)
        _abrir(contas, CAIXA)
        contas.extrato.filtro_inicio.value = "01/09/2026"
        _rodar(contas.extrato.aplicar(None))
        _rodar(contas.extrato.fechar(None))
        assert contas.extrato.container.visible is False
        assert _marcas(repo) == marcas and arquivo.read_bytes() == antes and testemunha.ler(repo.caminho) == marco
        assert (contas.extrato.extrato.revisao, contas.extrato.extrato.cabeca) == marcas[:2]
    finally:
        repo.fechar()


def test_renomear_a_conta_atualiza_o_extrato_aberto(tmp_path):
    repo, pagina, app = _app(tmp_path, com_inicio=True)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        contas.novo_nome.value = "Caixa Renomeado"
        _rodar(contas.renomear(None))
        assert contas.extrato.titulo.value == "Caixa Renomeado"
    finally:
        repo.fechar()


def test_trocar_de_conta_zera_o_periodo_e_a_pagina(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        contas.extrato.filtro_inicio.value = "01/09/2026"
        _rodar(contas.extrato.aplicar(None))
        _abrir(contas, g.uid("conta1"))
        assert contas.extrato.filtro_inicio.value == "" and contas.extrato.titulo.value == "Conta Cooperativa"
    finally:
        repo.fechar()


def test_adaptador_exige_conta_e_formata_sem_float(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        ad = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
        for vazio in (None, "", "   "):
            try:
                ad.consultar_extrato(vazio)
            except d.ValidationError:
                continue
            raise AssertionError("conta vazia deveria ser recusada")
        v = ad.consultar_extrato(CAIXA)
        assert v.saldo_atual_centavos == v.saldo_final_centavos and type(v.saldo_atual_centavos) is int
        assert all(isinstance(l.saldo, str) and l.saldo.startswith(("R$", "-R$")) for l in v.linhas)
    finally:
        repo.fechar()


# ------------------------------------------------------------------ ordem intradiária e rótulo do saldo por linha
def test_aviso_de_ordem_so_aparece_quando_ha_movimentacoes_na_mesma_data(tmp_path):
    repo, app = _app_sintetico(tmp_path, ledger_sintetico())
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, C0)                                    # 10/02: uma entrada e um pagamento no mesmo dia
        ext = contas.extrato
        assert AVISO_MESMA_DATA in _textos_visiveis(ext.container)
        assert "Saldo acumulado" in " ".join(_textos_visiveis(ext.container))
        assert "não indicam a ordem em que ocorreram" in AVISO_MESMA_DATA and "saldo exato é o do fim do dia" in AVISO_MESMA_DATA
        ext.filtro_inicio.value, ext.filtro_fim.value = "01/03/2026", "31/03/2026"        # 05/03 e 07/03: datas distintas
        _rodar(ext.aplicar(None))
        assert AVISO_MESMA_DATA not in _textos_visiveis(ext.container)
        _abrir(contas, g.uid("conta1"))                       # transferências em datas distintas
        assert AVISO_MESMA_DATA not in _textos_visiveis(ext.container)
        ext.filtro_fim.value = "31/12/2025"                   # erro: o aviso some junto com os valores
        _rodar(ext.aplicar(None))
        assert AVISO_MESMA_DATA not in _textos_visiveis(ext.container)
    finally:
        repo.fechar()


def test_fechar_e_reabrir_a_mesma_conta_relê_os_dados(tmp_path):
    repo, pagina, app = _app(tmp_path)
    try:
        contas = app.area_cadastros.contas
        _abrir(contas, CAIXA)
        ext = contas.extrato
        antes = ext.extrato
        _rodar(ext.fechar(None))
        assert ext.container.visible is False
        ServicoMovimentacoes(repo, hoje=lambda: HOJE).registrar_entrada(
            operation_id=op(900), conta_id=CAIXA, meio_id=g.uid("pix"), data=HOJE, valor_centavos=12_345, descricao="Entrada nova")
        _rodar(contas.ver_extrato(None))
        assert ext.container.visible is True
        depois = ext.extrato
        assert depois.revisao == antes.revisao + 1 and depois.cabeca != antes.cabeca
        assert depois.saldo_atual_centavos == antes.saldo_atual_centavos + 12_345
        assert len(depois.linhas) == len(antes.linhas) + 1
        assert depois.saldo_atual_centavos == _centavos(calc.saldo_real(repo.carregar().ledger, CAIXA, HOJE))
        assert any("Entrada nova" in t for t in _textos_visiveis(ext.container))
    finally:
        repo.fechar()
