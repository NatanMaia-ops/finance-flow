"""FIN-06A, passo 3: tela "Atualização necessária" na abertura (Inicializador). Banco sintético do esquema 1 em pasta temporária."""
import asyncio
import hashlib
from datetime import date
from types import SimpleNamespace

import flet as ft
import pytest

from casa_v2 import atualizacao as at
from casa_v2.main import Inicializador
from casa_v2.persistencia import migracao_promocao as mp
from tests.apoio import fixtures_v1 as fx
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_fin06a_atualizacao import _arvore, _instalar, _sha, _v
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 11, 30)


def _pagina():
    p = Pagina(width=1280)
    fechada = []

    async def fechar():
        fechada.append(True)

    p.window = SimpleNamespace(close=fechar)
    p.fechada = fechada
    return p


def _controles(pagina, tipo):
    return [c for ctl in pagina.controls for c in _percorrer(ctl) if isinstance(c, tipo)]


def _botao(pagina, rotulo):
    achados = [b for b in _controles(pagina, (ft.Button, ft.OutlinedButton, ft.TextButton)) if getattr(b, "content", None) == rotulo]
    assert len(achados) == 1, (rotulo, achados)
    return achados[0]


def _tem_botao(pagina, rotulo):
    return any(getattr(b, "content", None) == rotulo for b in _controles(pagina, (ft.Button, ft.OutlinedButton, ft.TextButton)))


def _todos(pagina):
    return " ".join(t for ctl in pagina.controls for t in _textos_visiveis(ctl))


@pytest.fixture
def inst(tmp_path):
    return _instalar(tmp_path, fx.fx_historico)


def test_banco_v1_com_backup_mostra_a_tela_e_nada_muda_ate_confirmar(inst):
    async def fluxo():
        c, _ = inst
        antes = _arvore(c.base)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        todos = _todos(pagina)
        assert "Atualização necessária" in todos and "Backup verificado" in todos
        assert "Não foi possível abrir o banco" not in todos and ini.app is None and ini.repo is None
        assert _botao(pagina, "Atualizar agora").disabled is True            # sem a caixa marcada o botão fica travado
        await ini.atualizar(None)                                              # clique mesmo assim: inerte
        assert _arvore(c.base) == antes and ini.app is None

    asyncio.run(fluxo())


def test_caixa_habilita_o_botao_e_o_clique_atualiza_e_abre_o_sistema_so_depois(inst):
    async def fluxo():
        c, manifesto = inst
        sha_antigo = _sha(c.banco)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        ini.chk_atualizar.value = True
        await ini.chk_atualizar.on_change(None)
        assert _botao(pagina, "Atualizar agora").disabled is False
        ini.chk_atualizar.value = False                                        # desmarcar volta a travar o botão
        await ini.chk_atualizar.on_change(None)
        assert _botao(pagina, "Atualizar agora").disabled is True
        ini.chk_atualizar.value = True
        await ini.chk_atualizar.on_change(None)
        await ini.atualizar(None)
        todos = _todos(pagina)
        assert "Atualização concluída" in todos and "preservado" in todos and ini.app is None
        assert _v(c.banco) == 2 and any(_sha(p) == sha_antigo for p in (c.dados / "anteriores").glob("*-financeiro.sqlite3"))
        await _botao(pagina, "Abrir o sistema").on_click(None)
        assert ini.app is not None and ini.repo is not None
        ini.fechar_banco()

    asyncio.run(fluxo())


def test_segundo_clique_durante_a_atualizacao_e_inerte(inst, monkeypatch):
    async def fluxo():
        c, _ = inst
        chamadas = []
        real = at.executar_atualizacao

        def conta(*a, **k):
            chamadas.append(1)
            return real(*a, **k)
        monkeypatch.setattr(at, "executar_atualizacao", conta)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        ini.chk_atualizar.value = True
        await asyncio.gather(ini.atualizar(None), ini.atualizar(None))
        assert len(chamadas) == 1 and _v(c.banco) == 2
        ini.fechar_banco()

    asyncio.run(fluxo())


def test_sem_backup_so_orienta_e_nao_oferece_atualizar(inst):
    async def fluxo():
        c, manifesto = inst
        manifesto.unlink()
        antes = _arvore(c.base)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        todos = _todos(pagina)
        assert "Atualização necessária" in todos and "crie um backup" in todos
        assert not _tem_botao(pagina, "Atualizar agora") and _tem_botao(pagina, "Verificar de novo")
        await ini.atualizar(None)                                              # sem caixa: inerte
        assert _arvore(c.base) == antes and ini.app is None

    asyncio.run(fluxo())


def test_verificar_de_novo_oferece_a_atualizacao_depois_que_o_backup_aparece(inst):
    async def fluxo():
        c, manifesto = inst
        guardado = {p.name: p.read_bytes() for p in c.backups.iterdir()}
        for p in c.backups.iterdir():
            p.unlink()
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        assert not _tem_botao(pagina, "Atualizar agora")
        for nome, dados in guardado.items():
            (c.backups / nome).write_bytes(dados)
        await _botao(pagina, "Verificar de novo").on_click(None)
        assert _tem_botao(pagina, "Atualizar agora")

    asyncio.run(fluxo())


def test_auxiliares_ao_lado_do_banco_bloqueiam_com_orientacao(inst):
    async def fluxo():
        c, _ = inst
        c.banco.with_name(c.banco.name + "-wal").write_bytes(b"")
        antes = _arvore(c.base)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        assert "auxiliares" in _todos(pagina) and not _tem_botao(pagina, "Atualizar agora")
        assert _arvore(c.base) == antes

    asyncio.run(fluxo())


@pytest.mark.parametrize("excecao, titulo", [(mp.PromocaoRevertida("x"), "A atualização não foi concluída"),
                                              (mp.PromocaoIncerta("x", ("C:/guardado/a.sqlite3",)), "C:/guardado/a.sqlite3")])
def test_falha_na_atualizacao_mostra_resultado_sem_abrir_o_sistema(inst, monkeypatch, excecao, titulo):
    async def fluxo():
        c, _ = inst

        def falha(*a, **k):
            raise excecao
        monkeypatch.setattr(at, "promover_candidata", falha)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        ini.chk_atualizar.value = True
        await ini.atualizar(None)
        todos = _todos(pagina)
        assert titulo in todos and ini.app is None and not _tem_botao(pagina, "Abrir o sistema")
        assert _v(c.banco) == 1

    asyncio.run(fluxo())


def test_banco_v2_e_ausente_seguem_o_fluxo_de_antes(tmp_path):
    from casa_v2.inicializacao import caminhos_em, criar_banco_novo

    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        pagina = _pagina()
        Inicializador(pagina, c, hoje=lambda: HOJE).iniciar()
        assert "Criar um banco novo?" in _todos(pagina)
        criar_banco_novo(c, confirmado=True).fechar()
        pagina2 = _pagina()
        ini = Inicializador(pagina2, c, hoje=lambda: HOJE)
        ini.iniciar()
        assert ini.app is not None and "Atualização necessária" not in _todos(pagina2)
        ini.fechar_banco()

    asyncio.run(fluxo())


@pytest.mark.parametrize("declarado", [False, True])
def test_inicializador_repassa_a_posse_de_l1_do_lancador(inst, monkeypatch, declarado):
    async def fluxo():
        c, _ = inst
        recebido = {}

        def captura(caminhos, **k):
            recebido.update(k)
            return at.ResultadoAtualizacao(at.RECUSADA, "Nada foi alterado.")
        monkeypatch.setattr(at, "executar_atualizacao", captura)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE, l1_do_processo=declarado)
        ini.iniciar()
        ini.chk_atualizar.value = True
        await ini.atualizar(None)
        assert recebido == {"confirmado": True, "l1_do_processo": declarado}

    asyncio.run(fluxo())
