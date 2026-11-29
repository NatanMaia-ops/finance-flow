"""Integração das ações da tela com serviços e banco sintético."""
import asyncio

from casa_v2.tela_funcionarios import TelaFuncionarios
from casa_v2.interface.fluxos import FluxoPagamento, FluxoEstorno
from tests.test_pagamentos_funcionarios import AGORA, CONTA, HOJE, MEIO, CATEGORIA, _montar


class Pagina:
    def __init__(self):
        self.controls = []

    def add(self, controle):
        self.controls.append(controle)

    def update(self):
        pass


def test_tela_pagamento_estorno_e_previa_invalidada(repo):
    async def fluxo():
        fid = _montar(repo)
        tela = TelaFuncionarios(Pagina(), repo)
        tela.pagamento = FluxoPagamento(repo, hoje=lambda: HOJE, agora=lambda: AGORA)
        tela.estorno = FluxoEstorno(repo, hoje=lambda: HOJE)
        tela.montar()
        assert tela.btn_confirmar_pagamento.disabled
        assert tela.btn_confirmar_estorno.disabled and tela.btn_previa_estorno.disabled
        await tela.navegar(1)(None)
        assert tela.secoes[1].visible and not tela.secoes[0].visible
        await tela.navegar(2)(None)
        assert tela.secoes[2].visible and not tela.secoes[1].visible
        tela.selecao.value = fid
        await tela.selecionar(None)
        assert "Selecionado:" in tela.selecionado.value
        assert tela.btn_inativar.visible and not tela.btn_ativar.visible
        assert "ainda não possui pagamentos" in tela.historico_lista.controls[0].value
        tela.conta.value, tela.meio.value, tela.categoria.value = CONTA, MEIO, CATEGORIA
        tela.data_pag.value, tela.valor.value = "01/06/2026", "40,00"
        await tela.gerar_pagamento(None)
        assert tela.pagamento.tem_previa and "40,00" in tela.previa_pag.value
        assert not tela.btn_confirmar_pagamento.disabled
        await tela.mudar_pagamento(None)
        assert tela.btn_confirmar_pagamento.disabled
        await tela.confirmar_pagamento(None)
        assert "prévia" in tela.status.value and not repo.carregar().ledger.pagamentos
        await tela.gerar_pagamento(None)
        await tela.confirmar_pagamento(None)
        assert len(repo.carregar().ledger.pagamentos) == 1
        assert tela.historico_lista.controls[0].content.controls[0].controls[2].value == "Ativo"
        await tela.confirmar_pagamento(None)
        assert len(repo.carregar().ledger.pagamentos) == 1
        tela.pagamento_selecionado.value = repo.carregar().ledger.pagamentos[0].id
        await tela.mudar_estorno(None)
        assert not tela.btn_previa_estorno.disabled and "40,00" in tela.resumo_selecao_pagamento.value
        tela.data_est.value, tela.motivo.value = "01/08/2026", "Correção"
        await tela.gerar_estorno(None)
        assert tela.confirmacao_est.visible and tela.btn_confirmar_estorno.disabled
        await tela.confirmar_estorno(None)
        assert not repo.carregar().ledger.estornos
        tela.confirmacao_est.value = True
        await tela.mudar_confirmacao_estorno(None)
        assert not tela.btn_confirmar_estorno.disabled
        await tela.confirmar_estorno(None)
        assert len(repo.carregar().ledger.estornos) == 1
        assert tela.historico_lista.controls[0].content.controls[0].controls[2].value == "Estornado"
        assert "40,00" in tela.historico_lista.controls[-1].value
        assert tela.btn_previa_estorno.disabled and tela.btn_confirmar_estorno.disabled
        await tela.confirmar_estorno(None)
        assert len(repo.carregar().ledger.estornos) == 1

    asyncio.run(fluxo())


def test_cadastro_e_alteracoes_da_tela(repo):
    async def fluxo():
        tela = TelaFuncionarios(Pagina(), repo)
        tela.montar()
        tela.nome.value = "Ana"
        await tela.cadastrar(None)
        await tela.cadastrar(None)
        assert len(tela.itens) == 1
        tela.selecao.value = tela.itens[0].id
        await tela.selecionar(None)
        tela.novo_nome.value = "Ana Souza"
        await tela.renomear(None)
        assert tela.itens[0].nome == "Ana Souza"
        await tela.inativar(None)
        assert not tela.itens[0].ativo
        await tela.ativar(None)
        assert tela.itens[0].ativo

    asyncio.run(fluxo())


def test_tela_exige_confirmacao_do_saldo_negativo(repo):
    async def fluxo():
        fid = _montar(repo)
        tela = TelaFuncionarios(Pagina(), repo)
        tela.pagamento = FluxoPagamento(repo, hoje=lambda: HOJE, agora=lambda: AGORA)
        tela.montar()
        tela.selecao.value = fid
        tela.conta.value, tela.meio.value, tela.categoria.value = CONTA, MEIO, CATEGORIA
        tela.data_pag.value, tela.valor.value = "01/06/2026", "200,00"
        await tela.gerar_pagamento(None)
        assert tela.pagamento.resumo.exige_confirmacao and "negativo" in tela.aviso_saldo.value
        assert tela.aviso_saldo.visible and tela.saldo_negativo.visible
        assert tela.btn_confirmar_pagamento.disabled
        await tela.confirmar_pagamento(None)
        assert not repo.carregar().ledger.pagamentos
        tela.saldo_negativo.value = True
        await tela.mudar_confirmacao_pagamento(None)
        assert not tela.btn_confirmar_pagamento.disabled
        await tela.confirmar_pagamento(None)
        assert len(repo.carregar().ledger.pagamentos) == 1
        assert not tela.aviso_saldo.visible and not tela.saldo_negativo.visible

    asyncio.run(fluxo())


def test_inativar_e_reativar_sao_acoes_distintas_e_repeticao_nao_desfaz(repo):
    async def fluxo():
        tela = TelaFuncionarios(Pagina(), repo)
        tela.montar()
        tela.nome.value = "Ana"
        await tela.cadastrar(None)
        tela.selecao.value = tela.itens[0].id
        await tela.selecionar(None)
        await tela.inativar(None)
        assert not tela.itens[0].ativo
        assert tela.btn_ativar.visible and not tela.btn_inativar.visible
        await tela.inativar(None)
        assert not tela.itens[0].ativo
        await tela.ativar(None)
        assert tela.itens[0].ativo
        await tela.ativar(None)
        assert tela.itens[0].ativo

    asyncio.run(fluxo())
