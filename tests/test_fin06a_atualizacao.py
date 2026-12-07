"""FIN-06A, passo 3: serviço de atualização na abertura (sem Flet). Dados sintéticos, instalação em pasta temporária."""
import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from casa_v2 import atualizacao as at
from casa_v2.inicializacao import caminhos_em
from casa_v2.persistencia import migracao_promocao as mp
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_coordenacao import CoordenacaoB4
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import fixtures_v1 as fx


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _v(caminho):
    con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def _instalar(tmp_path, gerar, *, gerar_backup=None):
    """Instalação com banco do esquema 1 (e testemunha, se houver história) e backup F1 em ``backups/``."""
    base = tmp_path / "inst"
    (base / "dados").mkdir(parents=True)
    gerado = gerar(tmp_path / "gerado.sqlite")
    referencia = fx.criar_backup_f1(gerado, tmp_path / "referencia")                    # o banco do operador (sem WAL, como o 1.0.x)
    manifesto = referencia if gerar_backup is None else fx.criar_backup_f1(gerar_backup(tmp_path / "outro.sqlite"),
                                                                           tmp_path / "outros")
    if gerar_backup is None:
        shutil.copytree(referencia.parent, base / "backups")
        manifesto = base / "backups" / referencia.name
    else:
        shutil.copytree(manifesto.parent, base / "backups")
        manifesto = base / "backups" / manifesto.name
    destino = base / "dados" / "financeiro.sqlite3"
    shutil.copyfile(referencia.with_name(vf.verificar_backup_v1(referencia).manifesto.arquivo), destino)
    d = vf.inspecionar_v1(destino).dados
    if d.revisao:
        testemunha.gravar(destino, testemunha.Marco(d.installation_id, d.geracao, d.revisao, d.cabeca))
    return caminhos_em(base), manifesto


@pytest.fixture(params=[fx.fx_vazio, fx.fx_historico], ids=["vazio", "historico"])
def inst(tmp_path, request):
    return _instalar(tmp_path, request.param)


def _arvore(raiz):
    return {str(p.relative_to(raiz)): p.read_bytes() for p in sorted(raiz.rglob("*")) if p.is_file()}


# ---------------------------------------------------------------------------------------------------- avaliar
def test_banco_v1_com_backup_verificado_do_estado_atual_esta_pronto(inst):
    c, manifesto = inst
    antes = _arvore(c.base)
    s = at.avaliar_atualizacao(c)
    assert s.estado == at.PRONTA and s.manifesto == manifesto and s.revisao is not None
    assert _arvore(c.base) == antes                                   # avaliar só lê: nenhum arquivo criado ou mudado


def test_banco_v1_sem_pasta_de_backups_ou_sem_backup_pede_backup(inst):
    c, manifesto = inst
    manifesto.unlink()
    s = at.avaliar_atualizacao(c)
    assert s.estado == at.SEM_BACKUP and "backup" in s.mensagem.lower() and s.manifesto is None
    shutil.rmtree(c.backups)
    assert at.avaliar_atualizacao(c).estado == at.SEM_BACKUP


def test_backup_de_outro_estado_nao_vale(tmp_path):
    c, _ = _instalar(tmp_path, fx.fx_historico, gerar_backup=fx.fx_vazio)
    assert at.avaliar_atualizacao(c).estado == at.SEM_BACKUP


def test_backup_adulterado_nao_vale(inst):
    c, manifesto = inst
    arquivo = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    with arquivo.open("ab") as h:
        h.write(b"x")
    assert at.avaliar_atualizacao(c).estado == at.SEM_BACKUP


def test_manifesto_ilegivel_nao_vale(inst):
    c, manifesto = inst
    manifesto.write_text("{nao e json", encoding="utf-8")
    assert at.avaliar_atualizacao(c).estado == at.SEM_BACKUP


@pytest.mark.parametrize("data_da_copia", ["2020-01-01T00:00:00+00:00", "2099-01-01T00:00:00+00:00"], ids=["copia_mais_velha", "copia_mais_nova"])
def test_escolhe_o_backup_de_criado_em_mais_recente_entre_os_que_conferem(inst, data_da_copia):
    from dataclasses import replace
    from casa_v2.persistencia import backup as bk
    c, manifesto = inst
    m = bk._ler_manifesto(manifesto)
    arquivo = manifesto.with_name(m.arquivo)
    copia = replace(m, arquivo="backup-g000-copia-antiga.sqlite", criado_em=data_da_copia)
    shutil.copyfile(arquivo, manifesto.with_name(copia.arquivo))
    bk._gravar_manifesto(manifesto.with_name("backup-g000-copia-antiga.json"), copia)
    esperado = manifesto.with_name("backup-g000-copia-antiga.json") if data_da_copia.startswith("2099") else manifesto
    s = at.avaliar_atualizacao(c)
    assert s.estado == at.PRONTA and s.manifesto == esperado


def test_banco_ausente_v2_e_lixo_nao_precisam_de_atualizacao(tmp_path):
    c = caminhos_em(tmp_path / "d")
    assert at.avaliar_atualizacao(c).estado == at.NAO_NECESSARIA      # ausente (nada é criado)
    assert not c.base.exists()
    c.dados.mkdir(parents=True)
    c.banco.write_bytes(b"lixo" * 100)
    assert at.avaliar_atualizacao(c).estado == at.NAO_NECESSARIA
    c.banco.unlink()
    RepositorioSqlite.criar(c.banco, data_corte=None).fechar()
    assert at.avaliar_atualizacao(c).estado == at.NAO_NECESSARIA      # esquema 2: abre normal


def test_banco_v1_com_auxiliares_e_bloqueado_sem_alterar(inst):
    c, _ = inst
    wal = c.banco.with_name(c.banco.name + "-wal")
    wal.write_bytes(b"")
    antes = _arvore(c.base)
    s = at.avaliar_atualizacao(c)
    assert s.estado == at.BLOQUEADA and "auxiliares" in s.mensagem
    assert _arvore(c.base) == antes


def test_banco_v2_com_auxiliares_nao_e_assunto_da_atualizacao(tmp_path):
    c = caminhos_em(tmp_path / "d")
    RepositorioSqlite.criar(c.banco if c.dados.mkdir(parents=True) is None else c.banco, data_corte=None).fechar()
    c.banco.with_name(c.banco.name + "-wal").write_bytes(b"")
    assert at.avaliar_atualizacao(c).estado == at.NAO_NECESSARIA


# --------------------------------------------------------------------------------------------------- executar
def test_sem_confirmacao_explicita_nao_executa_nada(inst):
    c, _ = inst
    antes = _arvore(c.base)
    for valor in (False, None, 1, "sim"):
        with pytest.raises(at.AtualizacaoNaoConfirmada):
            at.executar_atualizacao(c, confirmado=valor)
    assert _arvore(c.base) == antes


def test_atualiza_preserva_o_antigo_e_o_backup_e_o_banco_novo_abre(inst):
    c, manifesto = inst
    d = vf.inspecionar_v1(c.banco).dados
    sha_antigo, sha_manifesto = _sha(c.banco), _sha(manifesto)
    arquivo = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    sha_backup = _sha(arquivo)
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.CONCLUIDA and r.anterior and _sha(Path(r.anterior)) == sha_antigo
    assert _sha(manifesto) == sha_manifesto and _sha(arquivo) == sha_backup       # backup intacto
    assert _v(c.banco) == 2
    with RepositorioSqlite.abrir(c.banco) as repo:
        estado = repo.carregar()
        assert estado.installation_id == d.installation_id
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]
    assert at.avaliar_atualizacao(c).estado == at.NAO_NECESSARIA


def test_segunda_execucao_depois_de_atualizado_recusa_sem_alterar(inst):
    c, _ = inst
    assert at.executar_atualizacao(c, confirmado=True).estado == at.CONCLUIDA
    antes = _arvore(c.base)
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.RECUSADA and "não precisa" in r.mensagem
    assert _arvore(c.base) == antes


def test_sem_backup_recusa_e_nao_toca_no_banco(inst):
    c, manifesto = inst
    manifesto.unlink()
    antes = _arvore(c.base)
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.RECUSADA and "Nada foi alterado" in r.mensagem
    assert _arvore(c.base) == antes and not (c.base / "atualizacao").exists()


def test_com_auxiliares_recusa_e_nao_toca_em_nada(inst):
    c, _ = inst
    c.banco.with_name(c.banco.name + "-journal").write_bytes(b"")
    antes = _arvore(c.base)
    assert at.executar_atualizacao(c, confirmado=True).estado == at.RECUSADA
    assert _arvore(c.base) == antes


def test_outro_aplicativo_aberto_recusa_sem_alterar_o_banco(inst):
    c, _ = inst
    antes = _sha(c.banco)
    with CoordenacaoB4(c.base, papel="aplicativo"):
        r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == at.RECUSADA and _sha(c.banco) == antes and _v(c.banco) == 1


@pytest.mark.parametrize("excecao, estado", [
    (mp.PromocaoRevertida("x"), at.REVERTIDA),
    (mp.PromocaoIncerta("x", ("/a/b", "/c/d")), at.INCERTA),
    (mp.PromocaoRecusada("x"), at.RECUSADA),
    (RuntimeError("ECO " + "z" * 200), at.INCERTA),
    (OSError("sem espaco"), at.RECUSADA),
])
def test_falhas_da_promocao_viram_resultado_com_mensagem_fixa(inst, monkeypatch, excecao, estado):
    c, _ = inst

    def falha(*a, **k):
        raise excecao
    monkeypatch.setattr(at, "promover_candidata", falha)
    r = at.executar_atualizacao(c, confirmado=True)
    assert r.estado == estado and "ECO" not in r.mensagem and "z" * 50 not in r.mensagem
    if estado == at.INCERTA and isinstance(excecao, mp.PromocaoIncerta):
        assert r.preservados == ("/a/b", "/c/d")


def test_recusa_da_conferencia_da_candidata_vira_recusada(inst, monkeypatch):
    c, _ = inst

    def falha(*a, **k):
        raise at.MigracaoRecusada("conferencia")
    monkeypatch.setattr(at, "migrar_candidata", falha)
    antes = _sha(c.banco)
    assert at.executar_atualizacao(c, confirmado=True).estado == at.RECUSADA and _sha(c.banco) == antes


def test_backup_que_muda_entre_a_avaliacao_e_a_execucao_nao_atualiza(inst):
    c, manifesto = inst
    assert at.avaliar_atualizacao(c).estado == at.PRONTA
    arquivo = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    with arquivo.open("ab") as h:
        h.write(b"x")
    antes = _sha(c.banco)
    assert at.executar_atualizacao(c, confirmado=True).estado == at.RECUSADA and _sha(c.banco) == antes


def test_lancador_web_que_detem_l1_pode_atualizar_so_se_declarar(inst):
    from tests.test_fin06a_b4_coordenacao import _segurar_l1
    c, _ = inst
    k, h = _segurar_l1()                                              # o lançador Web segura L1 durante toda a vida
    try:
        antes = _sha(c.banco)
        assert at.executar_atualizacao(c, confirmado=True).estado == at.RECUSADA and _sha(c.banco) == antes
        assert at.executar_atualizacao(c, confirmado=True, l1_do_processo=True).estado == at.CONCLUIDA
        assert _v(c.banco) == 2
    finally:
        k.CloseHandle(h)
