"""Verificação de origem e backup V1 em dados sintéticos."""
import shutil
import hashlib
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from casa_v2.persistencia import testemunha
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_origem import verificar_origem, copiar_backup_v1, OrigemInvalida
from tests.apoio import fixtures_v1 as fx


@pytest.fixture
def origem_e_manifesto(tmp_path):
    banco = fx.fx_historico(tmp_path / "base.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backups")
    backup = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    origem = tmp_path / "origem.sqlite"
    shutil.copyfile(backup, origem)
    dados = vf.inspecionar_v1(origem).dados
    testemunha.gravar(origem, testemunha.Marco(dados.installation_id, dados.geracao, dados.revisao, dados.cabeca))
    return origem, manifesto


def test_origem_e_backup_verificados_sem_escrita(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    antes = (origem.read_bytes(), manifesto.read_bytes(), testemunha.caminho_de(origem).read_bytes())
    f0 = verificar_origem(origem, manifesto)
    assert f0.versao == 1 and len(f0.digest_v1) == 64 and len(f0.hash_por_tabela) == 13
    assert f0.tamanho_origem == len(antes[0])
    assert f0.sha256_manifesto == hashlib.sha256(antes[1]).hexdigest()
    assert f0.assinatura_v1 == vf.SHA_ASSINATURA_V1 and f0.data_corte == fx.CORTE
    assert (origem.read_bytes(), manifesto.read_bytes(), testemunha.caminho_de(origem).read_bytes()) == antes


def test_recusa_testemunha_ausente_em_historico(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    testemunha.caminho_de(origem).unlink()
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)


def test_recusa_manifesto_adulterado(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    manifesto.write_bytes(b"{}")
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)


def test_recusa_backup_de_outra_origem(origem_e_manifesto, tmp_path):
    origem, _ = origem_e_manifesto
    outro = fx.fx_vazio(tmp_path / "outro.sqlite")
    manifesto = fx.criar_backup_f1(outro, tmp_path / "outro_backup")
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)


@pytest.mark.parametrize("campo", ["revisao", "geracao"])
def test_recusa_divergencia_isolada_meta(origem_e_manifesto, monkeypatch, campo):
    # O selo vincula esses campos à cabeça; isolar o comparador exige simular
    # o resultado da inspeção após verificar os dois bancos sintéticos reais.
    origem, manifesto = origem_e_manifesto
    backup = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    arquivos = (origem, manifesto, backup, testemunha.caminho_de(origem))
    antes = tuple(p.read_bytes() for p in arquivos)
    inspecionar = vf.inspecionar_v1

    def inspecao_com_divergencia(caminho):
        resultado = inspecionar(caminho)
        if Path(caminho) == origem:
            dados = replace(resultado.dados, **{campo: getattr(resultado.dados, campo) + 1})
            return replace(resultado, dados=dados)
        return resultado

    monkeypatch.setattr(vf, "inspecionar_v1", inspecao_com_divergencia)
    with pytest.raises(OrigemInvalida, match="backup diverge da origem"):
        verificar_origem(origem, manifesto)
    assert tuple(p.read_bytes() for p in arquivos) == antes


def test_aceita_cabecalho_wal_sem_auxiliares_sem_alterar_nada(origem_e_manifesto):
    """O banco da 1.0.x fica com o modo WAL no cabeçalho depois do fechamento normal (decisão D16): sem auxiliares é aceito,
    a origem é lida de forma imutável e nenhum auxiliar é criado nem byte alterado."""
    origem, manifesto = origem_e_manifesto
    dados = bytearray(origem.read_bytes())
    dados[18:20] = b"\x02\x02"
    origem.write_bytes(dados)
    auxiliares = [Path(str(origem) + sufixo) for sufixo in ("-wal", "-shm", "-journal")]
    assert not any(p.exists() for p in auxiliares)
    antes = origem.read_bytes()
    verificada = verificar_origem(origem, manifesto)
    assert verificada.sha256_origem == hashlib.sha256(antes).hexdigest()
    assert origem.read_bytes() == antes
    assert not any(p.exists() for p in auxiliares)


def test_origem_vazia_legitima_pode_ser_verificada_sem_testemunha(tmp_path):
    banco = fx.fx_vazio(tmp_path / "vazio.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backup")
    lido = vf.verificar_backup_v1(manifesto)
    origem = tmp_path / "copia.sqlite"
    shutil.copyfile(manifesto.with_name(lido.manifesto.arquivo), origem)
    f0 = verificar_origem(origem, manifesto)
    assert (f0.revisao, f0.geracao, f0.testemunha) == (0, 1, None)


def test_recusa_testemunha_de_outra_instalacao(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    testemunha.gravar(origem, testemunha.Marco("0" * 36, 1, 0, "0" * 64))
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)


def test_recusa_auxiliar_sem_abrir_banco(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    aux = Path(str(origem) + "-wal")
    aux.write_bytes(b"sintetico")
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)
    assert aux.read_bytes() == b"sintetico"


def test_copia_e_v1_parcial_nao_promovivel(origem_e_manifesto, tmp_path):
    origem, manifesto = origem_e_manifesto
    pasta = tmp_path / "candidata"
    pasta.mkdir()
    antes = origem.read_bytes()
    resultado = copiar_backup_v1(origem, manifesto, pasta)
    assert resultado.estado == "copia_v1_nao_promovivel" and resultado.promovivel is False
    assert resultado.caminho.name == "candidata.sqlite.parcial"
    assert vf.inspecionar_v1(resultado.caminho).digest == resultado.origem.digest_v1
    assert origem.read_bytes() == antes
    with pytest.raises(OrigemInvalida):
        copiar_backup_v1(origem, manifesto, pasta)


def test_copia_recusa_mesma_pasta_da_origem(origem_e_manifesto):
    origem, manifesto = origem_e_manifesto
    with pytest.raises(OrigemInvalida):
        copiar_backup_v1(origem, manifesto, origem.parent)


@pytest.mark.parametrize("mudanca", ["cabeca", "versao", "estrutura", "arquivo_truncado"])
def test_origem_adulterada_recusada_sem_escrita(origem_e_manifesto, mudanca):
    origem, manifesto = origem_e_manifesto
    if mudanca == "arquivo_truncado":
        origem.write_bytes(origem.read_bytes()[:256])
    else:
        con = sqlite3.connect(origem, isolation_level=None)
        try:
            if mudanca == "cabeca":
                con.execute("UPDATE meta SET cabeca_cadeia = ?", ("f" * 64,))
            elif mudanca == "versao":
                con.execute("PRAGMA user_version = 8")
            else:
                con.execute("CREATE TABLE intrusa(x INTEGER) STRICT")
        finally:
            con.close()
    antes = origem.read_bytes()
    with pytest.raises(OrigemInvalida):
        verificar_origem(origem, manifesto)
    assert origem.read_bytes() == antes


def test_copia_com_falha_fsync_permanece_apenas_com_sufixo_parcial(origem_e_manifesto, tmp_path, monkeypatch):
    from casa_v2.persistencia import migracao_origem
    origem, manifesto = origem_e_manifesto
    pasta = tmp_path / "destino"
    pasta.mkdir()
    antes = origem.read_bytes()
    def falhar(_fd):
        raise OSError("falha sintetica")
    monkeypatch.setattr(migracao_origem.os, "fsync", falhar)
    with pytest.raises(OrigemInvalida):
        copiar_backup_v1(origem, manifesto, pasta)
    assert not (pasta / "candidata.sqlite").exists()
    assert (pasta / "candidata.sqlite.parcial").exists()
    assert origem.read_bytes() == antes


def test_copia_com_hash_divergente_nao_e_aceita(origem_e_manifesto, tmp_path, monkeypatch):
    from casa_v2.persistencia import migracao_origem
    origem, manifesto = origem_e_manifesto
    pasta = tmp_path / "destino"
    pasta.mkdir()
    original = migracao_origem._sha256
    monkeypatch.setattr(migracao_origem, "_sha256", lambda p: "0" * 64 if p.name.endswith(".parcial") else original(p))
    with pytest.raises(OrigemInvalida, match="copia diverge"):
        copiar_backup_v1(origem, manifesto, pasta)
    assert not (pasta / "candidata.sqlite").exists()
