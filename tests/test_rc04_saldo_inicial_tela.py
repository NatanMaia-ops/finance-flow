"""RC-04: tela de correção do saldo inicial (Cadastros, Contas). Dados sintéticos da demonstração; relógio fixo; nenhuma janela."""
import asyncio
from datetime import date
from decimal import Decimal

from casa_v2.interface.cadastros import FluxoCorrecaoSaldoInicial
from casa_v2.navegacao import MODULO_CADASTROS
from tests.test_cadastros_interface import HOJE, _app
from tests.test_c2_ajustes_interface import _textos_visiveis


def _conta(repo, nome):
    return next(c for c in repo.carregar().ledger.contas if c.nome == nome)


async def _abrir(tmp_path):
    repo, pagina, app = _app(tmp_path)
    await app.selecionar_modulo(MODULO_CADASTROS)
    c = app.area_cadastros.contas
    return repo, app, c


def test_correcao_pela_tela_sem_saldo_negativo(tmp_path):
    async def fluxo():
        repo, app, c = await _abrir(tmp_path)
        try:
            conta = _conta(repo, "Caixa Interno")
            c._escolher_item(next(i for i in c.itens if i.id == conta.id))
            assert c.btn_confirmar_correcao.disabled and not c.chk_negativo.visible
            c.saldo_novo.value, c.motivo.value = "3.000,00", "conferido com o extrato do banco"
            await c.gerar_previa_correcao(None)
            assert "R$ 2.500,00" in c.previa_correcao.value and "R$ 3.000,00" in c.previa_correcao.value
            assert "não muda" in c.previa_correcao.value
            assert not c.btn_confirmar_correcao.disabled and not c.chk_negativo.visible and c.status.value == ""
            await c.confirmar_correcao(None)
            assert "corrigido para R$ 3.000,00" in c.status.value and c.saldo_novo.value == c.motivo.value == ""
            assert c.btn_confirmar_correcao.disabled
            nova = _conta(repo, "Caixa Interno")
            assert nova.saldo_abertura == Decimal("3000.00") and nova.data_abertura == conta.data_abertura
            assert any("saldo inicial R$ 3.000,00" in t for t in _textos_visiveis(c.lista))
            aud = repo._con.execute("SELECT COUNT(*) FROM auditoria WHERE tipo = 'corrigir_saldo_inicial_conta'").fetchone()[0]
            assert aud == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_saldo_negativo_exige_o_aceite_na_tela(tmp_path):
    async def fluxo():
        repo, app, c = await _abrir(tmp_path)
        try:
            conta = _conta(repo, "Caixa Interno")
            c._escolher_item(next(i for i in c.itens if i.id == conta.id))
            c.saldo_novo.value, c.motivo.value = "100,00", "erro de digitacao na abertura"
            await c.gerar_previa_correcao(None)
            assert c.chk_negativo.visible and c.btn_confirmar_correcao.disabled
            assert "negativo" in c.previa_correcao.value
            await c.confirmar_correcao(None)                                   # sem o aceite: nada é gravado
            assert "Confirme o saldo negativo" in c.status.value
            assert _conta(repo, "Caixa Interno").saldo_abertura == conta.saldo_abertura
            c.chk_negativo.value = True
            await c.correcao_reconhecida(None)
            assert not c.btn_confirmar_correcao.disabled
            await c.confirmar_correcao(None)
            assert "corrigido para R$ 100,00" in c.status.value
            assert _conta(repo, "Caixa Interno").saldo_abertura == Decimal("100.00")
            assert not c.chk_negativo.visible and not c.chk_negativo.value
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_mudar_campo_ou_conta_invalida_a_previa(tmp_path):
    async def fluxo():
        repo, app, c = await _abrir(tmp_path)
        try:
            a, b = _conta(repo, "Caixa Interno"), _conta(repo, "Conta Cooperativa")
            c._escolher_item(next(i for i in c.itens if i.id == a.id))
            c.saldo_novo.value, c.motivo.value = "3.000,00", "motivo"
            await c.gerar_previa_correcao(None)
            assert not c.btn_confirmar_correcao.disabled
            for campo in (c.saldo_novo, c.motivo):                             # digitar em qualquer campo invalida
                assert campo.on_change is not None
                await campo.on_change(None)
                assert c.btn_confirmar_correcao.disabled and not c.fluxo_correcao.tem_previa
                await c.gerar_previa_correcao(None)
                assert not c.btn_confirmar_correcao.disabled
            c._atualizar_selecao()                                             # mesma conta: a prévia continua valendo
            assert not c.btn_confirmar_correcao.disabled and c.fluxo_correcao.tem_previa
            c._escolher_item(next(i for i in c.itens if i.id == b.id))         # outra conta: a prévia era da primeira
            assert c.btn_confirmar_correcao.disabled and not c.fluxo_correcao.tem_previa
            await c.confirmar_correcao(None)
            assert "Veja a prévia" in c.status.value
            assert _conta(repo, "Caixa Interno").saldo_abertura == a.saldo_abertura
            assert _conta(repo, "Conta Cooperativa").saldo_abertura == b.saldo_abertura
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_recusas_viram_mensagem_clara_e_nao_gravam(tmp_path):
    async def fluxo():
        repo, app, c = await _abrir(tmp_path)
        try:
            await c.gerar_previa_correcao(None)                                # nenhuma conta escolhida
            assert "Escolha uma conta" in c.status.value and c.btn_confirmar_correcao.disabled
            conta = _conta(repo, "Caixa Interno")
            c._escolher_item(next(i for i in c.itens if i.id == conta.id))
            c.saldo_novo.value, c.motivo.value = "2.500,00", "motivo"          # igual ao atual
            await c.gerar_previa_correcao(None)
            assert "igual ao saldo inicial atual" in c.status.value and c.btn_confirmar_correcao.disabled
            c.saldo_novo.value, c.motivo.value = "3.000,00", "   "             # sem motivo
            await c.gerar_previa_correcao(None)
            assert "motivo" in c.status.value.lower() and c.btn_confirmar_correcao.disabled
            c.saldo_novo.value, c.motivo.value = "abc", "motivo"
            await c.gerar_previa_correcao(None)
            assert c.btn_confirmar_correcao.disabled and c.status.value
            assert _conta(repo, "Caixa Interno").saldo_abertura == conta.saldo_abertura
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_fluxo_sem_flet_confirma_so_com_previa_e_aceite(tmp_path):
    from tests.test_cadastros_interface import _repo
    repo = _repo(tmp_path)
    try:
        f = FluxoCorrecaoSaldoInicial(repo, hoje=lambda: HOJE)
        assert not f.confirmar().ok and "prévia" in f.confirmar().mensagem
        conta = _conta(repo, "Caixa Interno")
        d = f.solicitar_previa(conta_id=conta.id, saldo="100,00", motivo="m")
        assert d.ok and d.nivel == "aviso" and f.resumo.exige_confirmacao
        assert f.confirmar().ok is False and "negativo" in f.confirmar(confirmou_saldo_negativo=False).mensagem
        assert f.confirmar(confirmou_saldo_negativo=1).ok is False             # só True conta
        assert _conta(repo, "Caixa Interno").saldo_abertura == conta.saldo_abertura
        assert f.confirmar(confirmou_saldo_negativo=True).ok
        assert not f.tem_previa                                                # consumida
    finally:
        repo.fechar()
