"""Histórico sob demanda e atualizado após alterações; somente dados sintéticos."""
import asyncio

from casa_v2.navegacao import (MODULO_INICIO, MODULO_MOVIMENTACOES, MODULO_PENDENCIAS,
                               MODULO_CADASTROS, MODULO_SISTEMA)
from tests.test_movimentacoes_interface import _app, _entrada
from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes


def test_historico_so_monta_quando_solicitado_e_preserva_controles(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            assert not fin.lista_entradas.controls
            for area in (MODULO_INICIO, MODULO_PENDENCIAS, MODULO_CADASTROS, MODULO_SISTEMA):
                await app.selecionar_modulo(area)
                assert not fin.lista_entradas.controls
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            antes = tuple(fin.lista_entradas.controls)
            assert antes and fin.resumo_entradas.value.startswith('1 entrada')
            await fin.aplicar_filtros_historico(None)
            assert all(a is b for a, b in zip(antes, fin.lista_entradas.controls))
            for area in (MODULO_INICIO, MODULO_PENDENCIAS, MODULO_CADASTROS, MODULO_SISTEMA, MODULO_MOVIMENTACOES):
                await app.selecionar_modulo(area)
            assert len(antes) == len(fin.lista_entradas.controls)
            assert all(a is b for a, b in zip(antes, fin.lista_entradas.controls))
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_alteracao_financeira_e_filtro_atualizam_historico(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            anteriores = tuple(fin.lista_entradas.controls)
            ad = AdaptadorMovimentacoes(repo, hoje=app.painel_inicio._hoje)
            assert _entrada(ad).ok
            await app.selecionar_modulo(MODULO_INICIO)
            assert all(a is b for a, b in zip(anteriores, fin.lista_entradas.controls))
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert len(fin.lista_entradas.controls) == len(anteriores) + 1
            fin.filtro_hist_inicio.value = '01/01/2099'
            await fin.aplicar_filtros_historico(None)
            assert 'Nenhuma entrada encontrada' in fin.lista_entradas.controls[0].value
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_atalho_para_formulario_nao_materializa_historico(tmp_path):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            await app.ir_para('entrada')
            assert not app.financeiro.lista_entradas.controls
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_falha_ao_verificar_revisao_nao_mantem_historico_como_atual(tmp_path, monkeypatch):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            fin = app.financeiro
            assert fin.lista_entradas.controls
            def falhar():
                raise ValueError('falha sintetica')
            monkeypatch.setattr(repo, 'carregar', falhar)
            assert not fin.atualizar_historico()
            assert not fin.resumo_entradas.value
            assert fin.erros_secao[2]
            assert len(fin.lista_entradas.controls) == 1
            assert 'Não foi possível' in fin.lista_entradas.controls[0].value
        finally:
            repo.fechar()
    asyncio.run(fluxo())


def test_navegacao_atualiza_apenas_consultas_da_area(tmp_path, monkeypatch):
    async def fluxo():
        repo, page, app = _app(tmp_path)
        try:
            fin = app.financeiro
            chamadas = []
            inicio_original = app.painel_inicio.carregar
            def contar_inicio():
                chamadas.append('inicio')
                return inicio_original()
            monkeypatch.setattr(app.painel_inicio, 'carregar', contar_inicio)
            for nome in ('atualizar_pendencias', 'atualizar_posicao'):
                original = getattr(fin, nome)
                def contar(*args, _nome=nome, _original=original, **kwargs):
                    chamadas.append(_nome)
                    return _original(*args, **kwargs)
                monkeypatch.setattr(fin, nome, contar)
            await app.selecionar_modulo(MODULO_INICIO)
            assert chamadas == ['atualizar_posicao', 'inicio']
            chamadas.clear()
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            assert chamadas == ['atualizar_pendencias']
            chamadas.clear()
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            assert chamadas == []
        finally:
            repo.fechar()
    asyncio.run(fluxo())
