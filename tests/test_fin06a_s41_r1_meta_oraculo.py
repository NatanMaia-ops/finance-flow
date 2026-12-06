"""FIN-06A S4.1-R1: cadeia de auditoria contra a meta, identificação preliminar e integridade do oráculo 1.0.2.

Só bancos sintéticos, sempre em cópias dentro de pastas temporárias. O pacote 1.0.2 é só lido; os testes de adulteração
usam uma cópia dele.
"""
import shutil
import sqlite3
from pathlib import Path

import pytest

from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import identificacao as idf
from casa_v2.persistencia.legado_v1 import contrato, verificacao as vf
from casa_v2.persistencia.repositorio import RepositorioSqlite, verificar_cadeia
from tests.apoio import fixtures_v1 as fx
from tests.apoio.escritor_v1 import com_escritor_v1, escritor_v1
from tests.apoio import oraculo_102
from tests.test_fin06a_s41_compat_v1 import (
    _alterar, _arquivos, _campos, _copia_do_arquivo, _copia_do_par, _resselar,
)

ZERO = "0" * 64


@pytest.fixture(scope="module")
@com_escritor_v1
def pares(tmp_path_factory):
    """Backups F1 (modo DELETE) das fixtures vazio e histórico e de um banco restaurado (geração 2)."""
    base = tmp_path_factory.mktemp("r1")
    saida = {}
    for nome in ("vazio", "historico"):
        banco = fx.FIXTURES[nome](base / f"{nome}.sqlite")
        saida[nome] = fx.criar_backup_f1(banco, base / f"bk_{nome}")
    banco = fx.fx_historico(base / "restaurado.sqlite")
    m = fx.criar_backup_f1(banco, base / "bk_antes")
    estado = bk.restaurar_backup(m, banco, relogio=lambda: "2026-10-13T14:00:00+00:00")
    assert estado.geracao == 2
    saida["restaurado"] = fx.criar_backup_f1(banco, base / "bk_restaurado")
    return saida


def _arquivo(manifesto: Path) -> Path:
    return manifesto.with_name(_campos(manifesto)["arquivo"])


def _cadeia_legada_aprova(arquivo: Path) -> int:
    """A cadeia e a cabeça continuam válidas pela regra do repositório atual (que não confronta revisão e geração)."""
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        return verificar_cadeia(con)
    finally:
        con.close()


def _ressselar_cadeia(arquivo: Path) -> None:
    """Reescreve anterior/hash de todos os elos com a fórmula congelada e a cabeça da meta (adulteração coerente)."""
    con = sqlite3.connect(arquivo, isolation_level=None)
    try:
        upd = con.execute("SELECT sql FROM sqlite_master WHERE name = 'auditoria_sem_update'").fetchone()[0]
        con.execute("DROP TRIGGER auditoria_sem_update")
        anterior = ZERO
        for seq, rev, ger, tipo, op, rh, det, cri in con.execute(
                "SELECT seq, revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em FROM auditoria "
                "ORDER BY seq").fetchall():
            h = contrato.selo_auditoria_v1(anterior, rev, ger, tipo, op, rh, det, cri)
            con.execute("UPDATE auditoria SET anterior = ?, hash = ? WHERE seq = ?", (anterior, h, seq))
            anterior = h
        con.execute("UPDATE meta SET cabeca_cadeia = ?", (anterior,))
        con.execute(upd)
    finally:
        con.close()


# ================================================================== bloqueador A: auditoria x meta

@pytest.mark.parametrize("nome", ["vazio", "historico", "restaurado"])
def test_banco_v1_integro_continua_aceito(pares, nome):
    insp = vf.inspecionar_v1(_arquivo(pares[nome]))
    assert vf.verificar_backup_v1(pares[nome]).manifesto.revisao == insp.dados.revisao
    if nome == "restaurado":
        assert insp.dados.geracao == 2                    # geração legítima diferente de 1 continua aceita


@pytest.mark.parametrize("nome", ["historico", "restaurado"])
@pytest.mark.parametrize("instrucoes,campos", [
    (["UPDATE meta SET revisao = revisao + 1"], "revisao"),
    (["UPDATE meta SET revisao = revisao - 1"], "revisao"),
    (["UPDATE meta SET geracao = geracao + 1"], "geracao"),
    (["UPDATE meta SET revisao = revisao + 3, geracao = geracao + 1"], "revisao, geracao"),
])
def test_meta_divergente_com_cadeia_e_cabeca_validas_e_rejeitada(pares, tmp_path, nome, instrucoes, campos):
    copia = _copia_do_arquivo(pares[nome], tmp_path / "c")
    _alterar(copia, *instrucoes)
    assert _cadeia_legada_aprova(copia) > 0               # cadeia e cabeça continuam válidas
    with pytest.raises(vf.InspecaoV1Reprovada, match=f"meta diverge do ultimo elo da cadeia: {campos}$"):
        vf.inspecionar_v1(copia)


def test_banco_restaurado_com_meta_voltando_a_geracao_1_e_rejeitado(pares, tmp_path):
    copia = _copia_do_arquivo(pares["restaurado"], tmp_path / "c")
    _alterar(copia, "UPDATE meta SET geracao = 1")
    assert _cadeia_legada_aprova(copia) > 0
    with pytest.raises(vf.InspecaoV1Reprovada, match="meta diverge do ultimo elo da cadeia: geracao$"):
        vf.inspecionar_v1(copia)


def test_estado_inicial_legitimo_so_com_o_elo_de_criacao_e_aceito(pares):
    insp = vf.inspecionar_v1(_arquivo(pares["vazio"]))
    assert (insp.elos, insp.dados.revisao, insp.dados.geracao) == (1, 0, 1)


@pytest.mark.parametrize("instrucoes,campos", [
    (["UPDATE meta SET revisao = 1"], "revisao"),
    (["UPDATE meta SET geracao = 2"], "geracao"),
    (["UPDATE meta SET revisao = 5, geracao = 3"], "revisao, geracao"),
])
def test_estado_inicial_com_meta_inconsistente_e_rejeitado(pares, tmp_path, instrucoes, campos):
    copia = _copia_do_arquivo(pares["vazio"], tmp_path / "c")
    _alterar(copia, *instrucoes)
    assert _cadeia_legada_aprova(copia) == 1
    with pytest.raises(vf.InspecaoV1Reprovada, match=f"meta diverge do ultimo elo da cadeia: {campos}$"):
        vf.inspecionar_v1(copia)


@pytest.mark.parametrize("meta", ["revisao = 0, geracao = 1", "revisao = 3, geracao = 2"])
def test_cadeia_sem_nenhum_elo_e_rejeitada_mesmo_com_cabeca_zerada(pares, tmp_path, meta):
    """O 1.0.x grava o elo ``criacao`` na mesma transação da meta: cadeia vazia não é estado legítimo do esquema 1."""
    copia = _copia_do_arquivo(pares["vazio"], tmp_path / "c")
    _alterar(copia, "DELETE FROM auditoria", f"UPDATE meta SET cabeca_cadeia = '{ZERO}', {meta}",
             sem_gatilhos=["auditoria_sem_delete"])
    assert _cadeia_legada_aprova(copia) == 0              # a regra atual aceitaria a cadeia vazia
    with pytest.raises(vf.InspecaoV1Reprovada, match="cadeia de auditoria vazia"):
        vf.inspecionar_v1(copia)


def test_primeiro_elo_que_nao_e_criacao_e_rejeitado_mesmo_com_cadeia_ressselada(pares, tmp_path):
    copia = _copia_do_arquivo(pares["historico"], tmp_path / "c")
    _alterar(copia, "UPDATE auditoria SET tipo = 'restauracao' WHERE revisao = 0", sem_gatilhos=["auditoria_sem_update"])
    _ressselar_cadeia(copia)
    assert _cadeia_legada_aprova(copia) > 0
    with pytest.raises(vf.InspecaoV1Reprovada, match="sem o elo de criacao"):
        vf.inspecionar_v1(copia)
    copia2 = _copia_do_arquivo(pares["historico"], tmp_path / "c2")
    _alterar(copia2, "UPDATE auditoria SET geracao = 2 WHERE revisao = 0", sem_gatilhos=["auditoria_sem_update"])
    _ressselar_cadeia(copia2)
    with pytest.raises(vf.InspecaoV1Reprovada, match="sem o elo de criacao"):
        vf.inspecionar_v1(copia2)


def test_elo_final_ressselado_com_geracao_diferente_da_meta_e_rejeitado(pares, tmp_path):
    """Cadeia inteira refeita de forma coerente, mas a geração do último elo não bate com a meta."""
    copia = _copia_do_arquivo(pares["historico"], tmp_path / "c")
    _alterar(copia, "UPDATE auditoria SET geracao = 7 WHERE revisao = (SELECT max(revisao) FROM auditoria)",
             sem_gatilhos=["auditoria_sem_update"])
    _ressselar_cadeia(copia)
    assert _cadeia_legada_aprova(copia) > 0
    with pytest.raises(vf.InspecaoV1Reprovada, match="meta diverge do ultimo elo da cadeia: geracao$"):
        vf.inspecionar_v1(copia)


@pytest.mark.parametrize("instrucao,campos", [
    ("UPDATE meta SET revisao = revisao + 1", "revisao"),
    ("UPDATE meta SET geracao = geracao + 1", "geracao"),
])
def test_backup_e_manifesto_recalculados_para_arquivo_inconsistente_nao_contornam(pares, tmp_path, instrucao, campos):
    """O manifesto é refeito com SHA, tamanho e triplo da meta adulterada: selo, SHA e triplo conferem, a cadeia não."""
    par = _copia_do_par(pares["historico"], tmp_path / "par")
    arquivo = par.parent / _campos(par)["arquivo"]
    _alterar(arquivo, instrucao)
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    rev, ger = con.execute("SELECT revisao, geracao FROM meta").fetchone()
    con.close()
    novo = _resselar(par, arquivo, "recalculado.json", revisao=rev, geracao=ger)
    antes = _arquivos(par.parent)
    with pytest.raises(bk.BackupInvalido, match=f"meta diverge do ultimo elo da cadeia: {campos}$"):
        vf.verificar_backup_v1(novo)
    assert _arquivos(par.parent) == antes


# ================================================================== identificação preliminar

def test_identificacao_e_sempre_preliminar_e_a_inspecao_e_que_verifica(pares, tmp_path):
    arquivo = _arquivo(pares["historico"])
    i = idf.identificar(arquivo)
    assert (i.categoria, i.suportado, i.verificado) == (idf.IDENTIFICADO_PRELIMINARMENTE, True, False)
    assert "preliminar" in i.mensagem and "integridade nao verificada" in i.mensagem
    assert isinstance(vf.inspecionar_v1(arquivo), vf.InspecaoV1)
    adulterado = _copia_do_arquivo(pares["historico"], tmp_path / "a")
    _alterar(adulterado, "UPDATE meta SET revisao = revisao + 1")
    i2 = idf.identificar(adulterado)                       # o cabeçalho não muda: a identificação não vê a adulteração
    assert (i2.categoria, i2.verificado) == (idf.IDENTIFICADO_PRELIMINARMENTE, False)
    with pytest.raises(vf.InspecaoV1Reprovada):
        vf.inspecionar_v1(adulterado)


def _banco_cru(caminho: Path, *, user_version=1, application_id=contrato.APPLICATION_ID) -> Path:
    con = sqlite3.connect(caminho, isolation_level=None)
    try:
        con.execute("CREATE TABLE t (x)")
        con.execute(f"PRAGMA user_version = {user_version}")
        con.execute(f"PRAGMA application_id = {application_id}")
    finally:
        con.close()
    return caminho


def test_categorias_distinguem_os_cinco_casos(pares, tmp_path):
    casos = {
        idf.IDENTIFICADO_PRELIMINARMENTE: _arquivo(pares["vazio"]),
        idf.VERSAO_NAO_SUPORTADA: _banco_cru(tmp_path / "v2.sqlite", user_version=2),
        idf.NAO_RECONHECIDO: _banco_cru(tmp_path / "outro.sqlite", application_id=9),
    }
    texto = tmp_path / "texto.sqlite"
    texto.write_bytes(b"nao e banco" * 30)
    truncado = tmp_path / "truncado.sqlite"
    truncado.write_bytes(_arquivo(pares["vazio"]).read_bytes()[:70])
    for categoria, arquivo in casos.items():
        assert idf.identificar(arquivo).categoria == categoria
    assert idf.identificar(_banco_cru(tmp_path / "v9.sqlite", user_version=9)).categoria == idf.VERSAO_NAO_SUPORTADA
    assert idf.identificar(_banco_cru(tmp_path / "v0.sqlite", user_version=0)).categoria == idf.VERSAO_NAO_SUPORTADA
    assert idf.identificar(texto).categoria == idf.NAO_RECONHECIDO
    assert idf.identificar(truncado).categoria == idf.ILEGIVEL
    assert idf.identificar(tmp_path / "nada.sqlite").categoria == idf.INDISPONIVEL
    for c in (casos[idf.VERSAO_NAO_SUPORTADA], texto, truncado):
        i = idf.identificar(c)
        assert not i.suportado and not i.verificado


# ================================================================== oráculo 1.0.2

def _pacote_real_ou_pular():
    s = oraculo_102.situacao()
    if s.estado == oraculo_102.INDISPONIVEL:
        pytest.skip(s.motivo)
    assert s.estado == oraculo_102.INTEGRO, s.motivo
    return oraculo_102.PACOTE


def test_oraculo_integro_confere_todos_os_arquivos():
    _pacote_real_ou_pular()
    s = oraculo_102.situacao()
    assert (s.estado, s.motivo) == (oraculo_102.INTEGRO, "manifesto e 107 arquivos conferidos")


def test_oraculo_indisponivel_e_distinto_de_adulterado(tmp_path):
    assert oraculo_102.situacao(tmp_path / "nao_existe").estado == oraculo_102.INDISPONIVEL
    (tmp_path / "vazio").mkdir()
    assert oraculo_102.situacao(tmp_path / "vazio").estado == oraculo_102.ADULTERADO   # pasta sem manifesto


@pytest.mark.parametrize("caso,motivo", [
    ("arquivo_alterado", "alterado: arquivo com SHA-256"), ("arquivo_ausente", "incompleto: arquivo listado ausente"),
    ("modulo_extra", "arquivo nao listado"), ("pyc_plantado", "arquivo nao listado"),
    ("manifesto_alterado", "manifesto do pacote"), ("arquivo_fora_de_src_alterado", "alterado: arquivo com SHA-256"),
])
def test_oraculo_adulterado_ou_incompleto_e_recusado(tmp_path, caso, motivo):
    real = _pacote_real_ou_pular()
    copia = Path(shutil.copytree(real, tmp_path / "pacote"))
    alvo = copia / "src" / "casa_v2" / "persistencia" / "backup.py"
    if caso == "arquivo_alterado":
        alvo.write_bytes(alvo.read_bytes() + b"\n# alterado\n")
    elif caso == "arquivo_ausente":
        alvo.unlink()
    elif caso == "modulo_extra":
        (alvo.parent / "intruso.py").write_text("x = 1\n", encoding="utf-8")
    elif caso == "pyc_plantado":
        (alvo.parent / "__pycache__").mkdir(exist_ok=True)
        (alvo.parent / "__pycache__" / "backup.cpython-314.pyc").write_bytes(b"\x00" * 16)
    elif caso == "manifesto_alterado":
        m = copia / "MANIFESTO.sha256"
        m.write_bytes(m.read_bytes() + b"\n")
    else:
        leia = copia / "LEIA-ME_INSTALACAO.md"
        leia.write_bytes(leia.read_bytes() + b" ")
    s = oraculo_102.situacao(copia)
    assert s.estado == oraculo_102.ADULTERADO and motivo in s.motivo, s
    with pytest.raises(RuntimeError, match="adulterado"):
        oraculo_102.gerar_banco_e_backup(tmp_path, copia)
    assert oraculo_102.situacao(real).estado == oraculo_102.INTEGRO   # o pacote real não foi tocado


def test_pacote_102_continua_produzindo_backups_aceitos(tmp_path):
    _pacote_real_ou_pular()
    r = oraculo_102.gerar_banco_e_backup(tmp_path)
    manifesto = Path(r["manifesto"])
    lido = vf.verificar_backup_v1(manifesto)
    insp = vf.inspecionar_v1(manifesto.with_name(lido.manifesto.arquivo))
    assert lido.manifesto.digest_ledger == r["digest"] == insp.digest
    assert (insp.dados.revisao, insp.dados.geracao) == (lido.manifesto.revisao, lido.manifesto.geracao)
    with escritor_v1(), RepositorioSqlite.abrir(Path(r["banco"])) as repo:  # o código vivo grava o esquema 2 (S4.3)
        assert repo.carregar().revisao == insp.dados.revisao
