"""M4.2-D3: Movimentações e Pendências remodeladas (filtros recolhíveis, linhas estruturadas, formulários em grupos, prévia em painel).

Dados sintéticos da demonstração do C2, relógio fixo em 13/10/2026, nenhuma janela aberta. O que a tela mostra é sempre conferido
contra o serviço ou o adaptador de consultas (nunca contra um valor digitado no teste), e o que não pode acontecer é conferido no
livro financeiro. Os fluxos financeiros em si (prévia obsoleta, saldo negativo, envio duplicado) têm os testes de
``test_movimentacoes_interface.py``, que continuam valendo e passam sem alteração de comportamento.
"""
import asyncio

import flet as ft

from casa_v2.interface import tema
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.navegacao import MODULO_MOVIMENTACOES, MODULO_PENDENCIAS
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_movimentacoes_interface import (HOJE, CONTA_BANCO, CONTA_CAIXA, PIX, _app, _botoes, _linha_de, _pagar_da_linha,
                                                g)

CONSULTAS = ("consultar_pendencias", "consultar_historico", "consultar_entradas", "consultar_posicao")


def _contar_consultas(fin):
    """Troca as consultas do adaptador por contadores que delegam ao original (nada de efeito além de contar)."""
    chamadas = []
    for nome in CONSULTAS:
        original = getattr(fin.consultas, nome)

        def contado(*a, _n=nome, _o=original, **k):
            chamadas.append(_n)
            return _o(*a, **k)
        setattr(fin.consultas, nome, contado)
    return chamadas


# ------------------------------------------------------------------------------------------------ filtros recolhíveis
def test_filtros_comecam_recolhidos_com_resumo_e_alternar_nao_consulta_nem_mexe_nos_campos(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            for painel in (fin.filtros_pendencias, fin.filtros_historico):
                assert not painel.expandido and not painel.corpo.visible and painel.botao.content == "Mostrar filtros"
                assert painel.resumo.value.startswith("Nenhum filtro aplicado") and not painel.aviso.visible
            fin.filtro_venc_inicio.value = "01/10/2026"               # uma edição ainda não aplicada
            await fin._editou_pendencias(None)
            antes = (fin.filtro_venc_inicio.value, fin.filtro_janela.value, fin.filtro_situacao.value, fin.filtro_fornecedor.value,
                     len(fin.lista_pendencias.controls), fin.filtros_pendencias.resumo.value, fin.filtros_pendencias.aviso.value)
            chamadas = _contar_consultas(fin)
            marcas = _marcas(repo)
            for _ in range(3):                                       # expande e recolhe várias vezes
                await fin.filtros_pendencias.alternar(None)
                assert fin.filtros_pendencias.expandido and fin.filtros_pendencias.corpo.visible
                assert fin.filtros_pendencias.botao.content == "Ocultar filtros"
                await fin.filtros_pendencias.alternar(None)
                assert not fin.filtros_pendencias.corpo.visible
            assert chamadas == []                                    # nenhuma consulta foi disparada
            assert (fin.filtro_venc_inicio.value, fin.filtro_janela.value, fin.filtro_situacao.value, fin.filtro_fornecedor.value,
                    len(fin.lista_pendencias.controls), fin.filtros_pendencias.resumo.value,
                    fin.filtros_pendencias.aviso.value) == antes     # campos, resultados e resumo intactos
            assert _marcas(repo) == marcas
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_resumo_mostra_o_que_foi_aplicado_e_o_aviso_o_que_foi_editado_sem_aplicar(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            rotulo_situacao = next(o.text for o in fin.filtro_situacao.options if o.key != fin.filtro_situacao.value)
            chave_situacao = next(o.key for o in fin.filtro_situacao.options if o.text == rotulo_situacao)
            fin.filtro_situacao.value = chave_situacao
            await fin.aplicar_filtros_pendencias(None)               # os dropdowns aplicam ao escolher
            aplicado = fin.filtros_pendencias.resumo.value
            assert aplicado == f"Filtros aplicados: Situação: {rotulo_situacao}" and not fin.filtros_pendencias.aviso.visible

            fin.filtro_venc_inicio.value, fin.filtro_venc_fim.value = "01/10/2026", "31/10/2026"
            await fin._editou_pendencias(None)                       # editado, não aplicado: o resumo CONTINUA o aplicado
            assert fin.filtros_pendencias.resumo.value == aplicado and fin.filtros_pendencias.aviso.visible
            assert "ainda não foram aplicados" in fin.filtros_pendencias.aviso.value
            await fin.aplicar_filtros_pendencias(None)
            assert fin.filtros_pendencias.resumo.value == (
                f"Filtros aplicados: Situação: {rotulo_situacao} · Vencimento: de 01/10/2026 até 31/10/2026")
            assert not fin.filtros_pendencias.aviso.visible

            fin.filtro_venc_fim.value = "05/09/2026"                 # período invertido: a consulta recusa
            await fin._editou_pendencias(None)
            await fin.aplicar_filtros_pendencias(None)
            assert fin.erros_secao[0] and fin.filtros_pendencias.aviso.visible       # nada foi aplicado
            assert "Vencimento: de 01/10/2026 até 31/10/2026" in fin.filtros_pendencias.resumo.value   # o anterior segue valendo

            await fin.limpar_filtros_pendencias(None)
            assert fin.filtros_pendencias.resumo.value.startswith("Nenhum filtro aplicado") and not fin.filtros_pendencias.aviso.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_resumo_do_historico_usa_os_rotulos_vistos_pelo_operador_e_o_periodo(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            fin.filtro_conta_historico.value = CONTA_BANCO
            fin.filtro_hist_inicio.value = "01/09/2026"
            await fin._editou_historico(None)
            assert fin.filtros_historico.aviso.visible and fin.filtros_historico.resumo.value.startswith("Nenhum filtro")
            await fin.aplicar_filtros_historico(None)
            rotulo_conta = next(o.text for o in fin.filtro_conta_historico.options if o.key == CONTA_BANCO)
            assert fin.filtros_historico.resumo.value == f"Filtros aplicados: Conta: {rotulo_conta} · Período: a partir de 01/09/2026"
            assert CONTA_BANCO not in fin.filtros_historico.resumo.value        # nunca o identificador
            assert not fin.filtros_historico.aviso.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ histórico
def test_historico_mostra_tipo_por_texto_e_icone_e_o_valor_exatamente_como_o_servico(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            cons = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
            pagamentos, entradas = cons.consultar_historico().itens, cons.consultar_entradas().itens
            assert len(fin.lista_historico.controls) == len(pagamentos) and len(fin.lista_entradas.controls) == len(entradas) > 0
            for item, linha in zip(pagamentos, fin.lista_historico.controls):
                textos = _textos_visiveis(linha)
                assert "Pagamento" in textos and item.valor in textos and item.data in textos       # tipo por texto, valor do serviço
                assert item.situacao_rotulo in textos and item.conta in " ".join(textos)
                assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.ARROW_UPWARD for c in _percorrer(linha))
            for item, linha in zip(entradas, fin.lista_entradas.controls):
                textos = _textos_visiveis(linha)
                assert "Entrada" in textos and item.valor in textos and item.descricao in textos
                assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.ARROW_DOWNWARD for c in _percorrer(linha))
                # o valor é exibido como veio: a interface não acrescenta sinal nem recalcula
                assert not any(t in (f"+{item.valor}", f"-{item.valor}", f"− {item.valor}") for t in textos)
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_historico_sem_resultado_continua_explicando_e_o_erro_continua_unico(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_MOVIMENTACOES)
            fin.filtro_hist_inicio.value, fin.filtro_hist_fim.value = "01/01/2026", "02/01/2026"
            await fin.aplicar_filtros_historico(None)
            assert [c.value for c in fin.lista_historico.controls] == ["Nenhum pagamento encontrado para os filtros informados."]
            fin.filtro_hist_fim.value = "01/12/2025"
            await fin.aplicar_filtros_historico(None)
            assert fin.erros_secao[2] and len(fin.lista_historico.controls) == 1
            assert fin.filtros_historico.aviso.visible              # o período inválido não foi aplicado
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ formulários em grupos
def test_formularios_agrupam_os_mesmos_campos_na_mesma_ordem_sem_campos_novos(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            def grupos(painel_raiz):
                titulos = [t for t in _textos_visiveis(painel_raiz)]
                return titulos
            entrada, obrigacao = app.form_entrada, app.form_obrigacao
            ent = _textos_visiveis(entrada.construir())
            for titulo in ("Identificação da movimentação", "Valor e data", "Conta e meio de recebimento", "Informações complementares"):
                assert titulo in ent
            assert [t for t in ent if t in ("Identificação da movimentação", "Valor e data", "Conta e meio de recebimento",
                                            "Informações complementares")] == [
                "Identificação da movimentação", "Valor e data", "Conta e meio de recebimento", "Informações complementares"]
            campos_ent = [c for c in _percorrer(entrada.construir()) if isinstance(c, (ft.TextField, ft.Dropdown))]
            assert [c.label for c in campos_ent] == ["Descrição", "Valor (R$)", "Data da entrada (dd/mm/aaaa)", "Conta financeira",
                                                      "Meio de recebimento", "Observação (opcional)"]
            campos_obr = [c for c in _percorrer(obrigacao.construir()) if isinstance(c, (ft.TextField, ft.Dropdown))]
            assert [c.label for c in campos_obr] == [
                "Fornecedor", "Categoria", "Descrição", "Valor ainda devido (R$)",
                "Condição de pagamento (ex.: À vista, 30 dias)", "Data de origem (dd/mm/aaaa)", "Vencimento (dd/mm/aaaa)"]
            obr = _textos_visiveis(obrigacao.construir())
            for titulo in ("Identificação da obrigação", "Valor e condição de pagamento", "Datas"):
                assert titulo in obr
            # os dropdowns continuam sendo Dropdown nativos, com as opções elegíveis do serviço
            assert isinstance(entrada.conta, ft.Dropdown) and {o.key for o in entrada.conta.options} >= {CONTA_BANCO, CONTA_CAIXA}
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ pendências
def test_pendencias_destacam_o_total_do_servico_e_nova_obrigacao_leva_ao_formulario_existente(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            visao = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias()
            total = fin.cartoes_resumo_pendencias[2]
            assert total.bgcolor == tema.MARROM and total.content.controls[1].value == visao.total_pendencias_fornecedores
            assert fin.cartoes_resumo_pendencias[0].bgcolor != tema.MARROM
            (botao,) = _botoes(fin.secoes[0], "Nova obrigação")
            assert botao.visible
            marcas = _marcas(repo)
            await botao.on_click(None)                               # só navega: o formulário é o de Movimentações
            assert app.modulo_atual == MODULO_MOVIMENTACOES and fin.indice_secao == 4 and fin.secoes[4].visible
            assert _marcas(repo) == marcas
            isolada = type(fin)(pagina, repo, hoje=lambda: HOJE)
            isolada.construir_conteudo()
            assert not isolada.btn_nova_obrigacao.visible            # tela isolada (só consulta): sem a ação
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_linhas_diferenciam_estados_por_texto_e_icone_e_encerradas_ficam_recuadas_sem_acao(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            fin = app.financeiro
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            itens = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_pendencias().itens
            por_id = {i.obrigacao_id: i for i in itens}
            esperado = {i.obrigacao_id: _linha_de(fin, i.obrigacao_id) for i in itens}
            vistos = set()
            for item in itens:
                linha = esperado[item.obrigacao_id]
                textos = _textos_visiveis(linha)
                vistos.add(item.estado_codigo)
                assert any(item.estado_rotulo in t for t in textos)                      # o estado é TEXTO, vindo do serviço
                assert item.saldo_aberto in textos and item.valor_original in textos
                tem_pagar = bool(_botoes(linha, "Pagar"))
                assert tem_pagar == (item.em_aberto and item.saldo_aberto_centavos > 0 and item.estado_codigo != "CANCELADA")
                assert linha.bgcolor == (tema.SUPERFICIE if item.em_aberto else tema.HOVER)
                if item.vencida and item.em_aberto:
                    assert any("Vencida" in t for t in textos)
                    assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.WARNING_AMBER for c in _percorrer(linha))
                    assert linha.border.top.color == tema.ALERTA
            assert {"QUITADA", "CANCELADA"} <= vistos and len(vistos) >= 4          # a demonstração cobre os estados suportados
            assert por_id and not fin.erros_secao[0]
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ prévia em painel próprio
def test_previa_apresenta_so_valores_do_servico_projecao_na_data_so_quando_difere_e_invalida_ao_editar(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            ob = g.uid("ob_hoje")
            await _pagar_da_linha(fin, ob).on_click(None)
            assert not p.previa_valores.visible and p.bloco_previa.bgcolor == tema.BRANCO
            p.conta.value, p.meio.value, p.valor.value = CONTA_BANCO, PIX, "450,00"
            await p.gerar_previa(None)
            r = p.fluxo.resumo
            celulas = {c.controls[0].value: c.controls[1].value for c in p.previa_valores.controls}
            assert p.previa_valores.visible and celulas == {
                "Valor original": r.valor_original, "Já pago": r.ja_pago, "Em aberto": r.saldo_aberto,
                "Saldo da conta hoje": r.saldo_real_hoje, "Saldo projetado hoje": r.saldo_projetado_hoje}
            assert not p.bloco_aviso.visible and not p.saldo_negativo.visible

            await p.mudou(None)                                      # qualquer edição invalida a prévia e esconde o quadro
            assert not p.previa_valores.visible and p.btn_confirmar.disabled and not p.fluxo.tem_previa

            p.data.value = "12/10/2026"                              # data anterior a hoje: a projeção na data pode diferir da de hoje
            await p.gerar_previa(None)
            r = p.fluxo.resumo
            assert r is not None and p.previa_valores.visible       # o serviço aceitou a data; a quantidade de células é a do serviço
            rotulos = [c.controls[0].value for c in p.previa_valores.controls]
            assert (f"Saldo projetado em {r.data}" in rotulos) == (r.saldo_projetado_na_data != r.saldo_projetado_hoje)
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_previa_negativa_tem_aviso_texto_icone_e_painel_de_alerta_e_a_confirmacao_segue_exigida(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            ob = g.uid("ob_vencida")
            await _pagar_da_linha(fin, ob).on_click(None)
            p.conta.value, p.meio.value = CONTA_CAIXA, PIX
            await p.gerar_previa(None)
            assert p.bloco_aviso.visible and p.aviso_saldo.visible and "saldo da conta ficará negativo" in p.aviso_saldo.value
            assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.WARNING_AMBER for c in _percorrer(p.bloco_aviso))
            assert p.bloco_previa.bgcolor == tema.SUPERFICIE_ALERTA and p.bloco_previa.border.top.color == tema.ALERTA
            assert p.saldo_negativo.visible and p.btn_confirmar.disabled
            marcas = _marcas(repo)
            await p.confirmar(None)                                  # sem marcar a confirmação: nada é gravado
            assert _marcas(repo) == marcas and p.btn_confirmar.disabled

            await p.mudou(None)                                      # editar volta ao painel neutro e some com o aviso
            assert not p.bloco_aviso.visible and p.bloco_previa.bgcolor == tema.BRANCO and not p.saldo_negativo.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_rejeicao_de_pagamento_nao_deixa_efeito_financeiro_e_confirmar_duas_vezes_grava_uma(tmp_path):
    async def fluxo():
        repo, pagina, app = _app(tmp_path)
        try:
            await app.selecionar_modulo(MODULO_PENDENCIAS)
            fin, p = app.financeiro, app.painel_pagamento
            ob = g.uid("ob_hoje")
            await _pagar_da_linha(fin, ob).on_click(None)
            p.conta.value, p.meio.value, p.valor.value = CONTA_BANCO, PIX, "999.999,00"   # acima do saldo em aberto
            marcas = _marcas(repo)
            await p.gerar_previa(None)
            assert not p.fluxo.tem_previa and not p.previa_valores.visible and _marcas(repo) == marcas

            p.valor.value = "450,00"
            await p.gerar_previa(None)
            pagamentos = len(repo.carregar().ledger.pagamentos)
            await asyncio.gather(p.confirmar(None), p.confirmar(None))                  # duplo envio
            assert len(repo.carregar().ledger.pagamentos) == pagamentos + 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_valor_extenso_do_total_em_destaque_desce_de_tamanho_para_nao_quebrar_no_meio(tmp_path):
    from casa_v2.interface import tokens
    from casa_v2.tela_financeiro import _bloco_metrica, _tamanho_valor_destaque
    assert _tamanho_valor_destaque("R$ 850,00") == tokens.TAM_SALDO_CONSOLIDADO                  # curto: o corpo cheio de sempre
    tamanhos = [_tamanho_valor_destaque("R$ " + "9" * n) for n in (3, 6, 8, 10, 12)]
    assert tamanhos == sorted(tamanhos, reverse=True) and tamanhos[-1] <= 24 and tamanhos[0] == tokens.TAM_SALDO_CONSOLIDADO
    assert _tamanho_valor_destaque("R$ 4.573.667,12") == 20                                      # o caso visto na janela real (15 caracteres)
    assert _bloco_metrica("T", "R$ 4.573.667,12", "d", destaque=True, ajustar_valor=True).content.controls[1].size == 20
    assert _bloco_metrica("T", "R$ 4.573.667,12", "d", destaque=True).content.controls[1].size == tokens.TAM_SALDO_CONSOLIDADO   # Posição inalterada
