"""FIN-06A, passo 4 (corte do release 1.1, D14/D15): backup do esquema 1 é identificado e recusado com segurança.

Só dados sintéticos em pasta temporária. Nenhum teste toca a pasta de dados real do cliente.
"""
import asyncio
import hashlib
import shutil
from datetime import date
from pathlib import Path

import pytest

from casa_v2.inicializacao import caminhos_em, criar_banco_novo
from casa_v2.interface import backup as ib
from casa_v2.persistencia import backup as bk
from casa_v2.tela_backup import PainelBackup
from tests.apoio import fixtures_v1 as fx
from tests.test_tela_financeiro import Pagina


def _arvore(raiz: Path) -> dict:
    return {str(p.relative_to(raiz)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(raiz.rglob("*")) if p.is_file()}


@pytest.fixture
def v1(tmp_path):
    """Par de backup F1 (esquema 1) copiado para uma pasta de backups."""
    gerado = fx.fx_historico(tmp_path / "gerado.sqlite")
    ref = fx.criar_backup_f1(gerado, tmp_path / "ref")
    pasta = tmp_path / "inst" / "backups"
    shutil.copytree(ref.parent, pasta)
    return pasta / ref.name


@pytest.fixture
def instalacao_v2(tmp_path):
    c = caminhos_em(tmp_path / "v2")
    repo = criar_banco_novo(c, confirmado=True)
    return c, repo


def test_verificar_backup_identifica_o_esquema_1_com_excecao_propria(v1):
    with pytest.raises(bk.BackupVersaoAnterior) as exc:
        bk.verificar_backup(v1)
    assert isinstance(exc.value, bk.BackupInvalido)                  # quem já falhava fechado continua falhando fechado
    assert str(exc.value) == bk.MENSAGEM_BACKUP_VERSAO_ANTERIOR
    assert str(v1.parent) not in str(exc.value) and v1.name not in str(exc.value)


def test_orientacao_diz_o_que_fazer_e_o_que_nao_fazer():
    m = bk.MENSAGEM_BACKUP_VERSAO_ANTERIOR
    assert "versão anterior" in m and "não pode ser restaurada" in m
    assert "não apague" in m.lower() and "suporte" in m.lower()


def test_restaurar_backup_v1_recusa_sem_alterar_destino_existente(v1, instalacao_v2):
    c, repo = instalacao_v2
    repo.fechar()
    antes = _arvore(c.base)
    for kwargs in ({}, {"autorizado": True}, {"autorizado": True, "aceita_historia_indeterminada": True}):
        with pytest.raises(bk.BackupVersaoAnterior):
            bk.restaurar_backup(v1, c.banco, **kwargs)
        assert _arvore(c.base) == antes                               # nem anteriores/, nem .tmp, nem testemunha nova


def test_restaurar_backup_v1_com_destino_ausente_nao_cria_nada(v1, tmp_path):
    destino = tmp_path / "vazio" / "dados" / "financeiro.sqlite3"
    destino.parent.mkdir(parents=True)
    with pytest.raises(bk.BackupVersaoAnterior):
        bk.restaurar_backup(v1, destino, autorizado=True, aceita_historia_indeterminada=True)
    assert list(destino.parent.iterdir()) == []


def test_backup_v1_adulterado_continua_sendo_invalido_comum(v1):
    arquivo = v1.with_name(bk._ler_manifesto(v1).arquivo)
    arquivo.write_bytes(arquivo.read_bytes() + b"x")                  # tamanho e hash deixam de conferir
    with pytest.raises(bk.BackupInvalido, match="sha256 ou tamanho") as exc:
        bk.verificar_backup(v1)
    assert not isinstance(exc.value, bk.BackupVersaoAnterior)         # só um par ÍNTEGRO é tratado como versão anterior


def test_backup_da_v2_continua_valido(instalacao_v2):
    c, repo = instalacao_v2
    manifesto = bk.criar_backup(repo, c.backups)
    assert bk.verificar_backup(manifesto).arquivo.endswith(".sqlite")
    repo.fechar()


def test_listagem_separa_versao_anterior_de_invalida_e_nao_a_conta_como_valida(v1, instalacao_v2):
    c, repo = instalacao_v2
    bk.criar_backup(repo, c.backups)
    repo.fechar()
    shutil.copy2(v1, c.backups / v1.name)
    shutil.copy2(v1.with_name(bk._ler_manifesto(v1).arquivo), c.backups / bk._ler_manifesto(v1).arquivo)
    r = ib.listar_backups(c.backups)
    assert r.validas == 1 and r.ultima_valida is not None
    assert r.versao_anterior == (v1.name,) and r.invalidas == ()


def test_listagem_so_com_backup_v1_nao_tem_copia_valida(v1):
    r = ib.listar_backups(v1.parent)
    assert r.validas == 0 and r.ultima_valida is None and r.versao_anterior == (v1.name,) and r.invalidas == ()


def test_painel_mostra_a_orientacao_sem_chamar_de_invalida(v1, instalacao_v2):
    c, repo = instalacao_v2
    shutil.copytree(v1.parent, c.backups, dirs_exist_ok=True)

    async def fluxo():
        pagina = Pagina()
        p = PainelBackup(pagina, repo, c.backups, relogio=lambda: "2026-12-01T10:00:00+00:00")
        await p.conferir()
        assert p.aviso.visible and "versão anterior" in p.aviso.value and "INVÁLIDO" not in p.aviso.value
        assert "Nenhuma cópia válida" in p.estado_ultima.value

    asyncio.run(fluxo())
    repo.fechar()


def test_so_cabecalho_do_esquema_1_vira_versao_anterior(v1, monkeypatch):
    """Falha por esquema com cabeçalho que NÃO é do esquema 1 segue como backup inválido comum."""
    from casa_v2.persistencia import identificacao as idn
    monkeypatch.setattr(bk, "identificar", lambda _c: idn.Identificacao(idn.ESQUEMA_2, 2, 1, mensagem="x"))
    with pytest.raises(bk.BackupInvalido) as exc:
        bk.verificar_backup(v1)
    assert not isinstance(exc.value, bk.BackupVersaoAnterior)


def test_falha_que_nao_e_de_esquema_nao_vira_versao_anterior(v1, monkeypatch):
    """Arquivo com cabeçalho do esquema 1, mas cuja verificação falha por outro motivo (ex.: integridade), é inválido comum."""
    def falha(_arquivo):
        raise bk.BackupInvalido("integrity_check falhou")
    monkeypatch.setattr(bk, "_inspecionar", falha)
    with pytest.raises(bk.BackupInvalido, match="integrity_check") as exc:
        bk.verificar_backup(v1)
    assert not isinstance(exc.value, bk.BackupVersaoAnterior)
