"""FIN-06A, passo 2: promoção da candidata V2 sobre o banco do esquema 1. Dados sintéticos, instalação em pasta temporária."""
import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from casa_v2.persistencia import migracao_promocao as mp
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_candidata import migrar_candidata
from casa_v2.persistencia.migracao_coordenacao import CoordenacaoB4
from casa_v2.persistencia.migracao_origem import copiar_backup_v1
from casa_v2.persistencia.migracao_promocao import (PromocaoIncerta, PromocaoRecusada, PromocaoRevertida, promover_candidata)
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import fixtures_v1 as fx

RELOGIO = lambda: "2026-01-01T00:00:00+00:00"


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _v(caminho):
    con = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


@pytest.fixture(params=[fx.fx_vazio, fx.fx_historico], ids=["vazio", "historico"])
def cenario(tmp_path, request):
    base = tmp_path / "inst"
    (base / "dados").mkdir(parents=True)
    gerado = request.param(tmp_path / "gerado.sqlite")
    manifesto = fx.criar_backup_f1(gerado, base / "backups")
    backup = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    destino = base / "dados" / "financeiro.sqlite3"
    shutil.copyfile(backup, destino)
    d = vf.inspecionar_v1(destino).dados
    if d.revisao:
        testemunha.gravar(destino, testemunha.Marco(d.installation_id, d.geracao, d.revisao, d.cabeca))
    trabalho = tmp_path / "trabalho"
    trabalho.mkdir()
    cand = migrar_candidata(copiar_backup_v1(destino, manifesto, trabalho), relogio=RELOGIO)
    return base, destino, manifesto, backup, cand, d


def _falhar(fase_alvo):
    def gancho(fase):
        if fase == fase_alvo:
            raise RuntimeError("falha injetada")
    return gancho


def _estado_fixo(destino, manifesto, backup):
    arquivos = [destino, manifesto, backup]
    marco = testemunha.caminho_de(destino)
    if marco.exists():
        arquivos.append(marco)
    return {p: p.read_bytes() for p in arquivos}


def test_promove_preserva_o_antigo_grava_a_testemunha_e_abre_no_repositorio(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    sha_antigo = _sha(destino)
    na_troca = []
    r = promover_candidata(cand, base=base, manifesto=manifesto,
                           gancho=lambda fase: na_troca.append(_sha(destino)) if fase == "apos_substituir" else None)
    sobras = [p.name for p in destino.parent.iterdir() if p.name.endswith(("-wal", "-shm", "-journal"))]
    assert not sobras, sobras                                          # a promoção não deixa auxiliares (antes de qualquer leitura nossa)
    assert na_troca == [cand.sha256]                                   # a troca põe exatamente os bytes da candidata conferida
    assert r.caminho == destino and _v(destino) == 2                   # (abrir o banco depois regrava o cabeçalho: o sha muda)
    assert testemunha.ler(destino) == cand.marco == r.marco
    assert r.anterior.parent.name == "anteriores" and _sha(r.anterior) == sha_antigo == r.sha256_anterior
    if d.revisao:                                                      # a testemunha antiga também foi preservada
        assert r.testemunha_anterior is not None and r.testemunha_anterior.exists()
    assert manifesto.read_bytes() == antes[manifesto] and backup.read_bytes() == antes[backup]   # backup anterior intacto
    assert cand.caminho.exists() and _sha(cand.caminho) == cand.sha256                          # a candidata não é consumida
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()
    with RepositorioSqlite.abrir(destino) as repo:
        estado = repo.carregar()
        esperado = vf.ledger_do_dominio(d)
        assert (estado.revisao, estado.cabeca) == (d.revisao + 1, cand.marco.cabeca)
        assert estado.ledger.contas == esperado.contas and estado.ledger.entradas == esperado.entradas
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_testemunha_antiga_e_preservada_byte_a_byte(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    if not d.revisao:
        pytest.skip("o banco vazio não tem testemunha")
    antiga = testemunha.caminho_de(destino).read_bytes()
    r = promover_candidata(cand, base=base, manifesto=manifesto)
    assert r.testemunha_anterior.read_bytes() == antiga


@pytest.mark.parametrize("fase", ["f0_revalidado", "candidata_preparada", "anterior_preservado", "antes_substituir"])
def test_falha_antes_da_troca_nao_altera_o_banco(cenario, fase):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    with pytest.raises(RuntimeError, match="falha injetada"):
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=_falhar(fase))
    assert {p: p.read_bytes() for p in antes} == antes and _v(destino) == 1
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


@pytest.mark.parametrize("fase", ["apos_substituir", "apos_testemunha", "apos_abertura"])
def test_falha_depois_da_troca_reverte_e_guarda_o_banco_novo(cenario, fase):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    with pytest.raises(PromocaoRevertida) as exc:
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=_falhar(fase))
    assert isinstance(exc.value.__cause__, RuntimeError)
    assert _sha(destino) == _sha(backup) and _v(destino) == 1                      # o antigo, de volta, igual ao backup
    marco = testemunha.caminho_de(destino)
    if d.revisao:
        assert marco.read_bytes() == antes[marco]                                   # a testemunha antiga, de volta
    else:
        assert not marco.exists()                                                   # antes não havia: a nova foi guardada
    guardados = [p.name for p in (destino.parent / "anteriores").iterdir()]
    assert any("-reversao-financeiro.sqlite3" in n and not n.endswith("testemunha.json") for n in guardados)
    assert not destino.with_name(destino.name + mp.SUFIXO_REVERSAO).exists()
    assert vf.inspecionar_v1(destino).dados.cabeca == d.cabeca                     # e continua um banco do esquema 1 válido


def test_falha_ao_gravar_a_testemunha_reverte(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    monkeypatch.setattr(mp.testemunha, "gravar", lambda *a: (_ for _ in ()).throw(OSError("disco cheio")))
    with pytest.raises(PromocaoRevertida):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert _sha(destino) == _sha(backup) and _v(destino) == 1


def test_reversao_que_nao_se_confirma_e_incerta_e_o_antigo_continua_preservado(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    real = mp._substituir
    chamadas = []

    def so_a_primeira(preparo, alvo):
        chamadas.append(alvo)
        if len(chamadas) == 2:
            raise OSError("reversao impedida")
        real(preparo, alvo)
    monkeypatch.setattr(mp, "_substituir", so_a_primeira)
    with pytest.raises(PromocaoIncerta) as exc:
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=_falhar("apos_testemunha"))
    assert exc.value.preservados and all(Path(p).exists() for p in exc.value.preservados)
    assert _sha(Path(exc.value.preservados[0])) == _sha(backup)


def test_banco_em_uso_recusa_sem_alterar(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    from casa_v2.persistencia.backup import DestinoEmUso
    monkeypatch.setattr(mp, "_substituir", lambda *a: (_ for _ in ()).throw(DestinoEmUso("preso")))
    with pytest.raises(PromocaoRecusada, match="em uso"):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


def test_recusas_antes_de_qualquer_coisa(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    with pytest.raises(PromocaoRecusada):
        promover_candidata("nao e candidata", base=base, manifesto=manifesto)
    from dataclasses import replace
    with pytest.raises(PromocaoRecusada, match="obrigatoria"):
        promover_candidata(replace(cand, estado="candidata_promovida"), base=base, manifesto=manifesto)
    with pytest.raises(PromocaoRecusada, match="invalido"):
        outro = cand.caminho.with_name("outro.sqlite")
        shutil.copyfile(cand.caminho, outro)
        promover_candidata(replace(cand, caminho=outro), base=base, manifesto=manifesto)
    with pytest.raises(PromocaoRecusada, match="mudou depois de conferida"):
        promover_candidata(replace(cand, sha256="0" * 64), base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes


def test_origem_alterada_depois_do_f0_recusa_e_nao_substitui(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    con = sqlite3.connect(destino)
    con.execute("CREATE TABLE intruso (x)")
    con.commit()
    con.close()
    bytes_antes = destino.read_bytes()
    with pytest.raises(PromocaoRecusada, match="exclusividade ou origem"):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert destino.read_bytes() == bytes_antes and _v(destino) == 1


def test_exclusividade_ocupada_recusa(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    with CoordenacaoB4(base, papel="aplicativo"):
        with pytest.raises(PromocaoRecusada, match="exclusividade"):
            promover_candidata(cand, base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes


def test_preparo_anterior_pendente_recusa_sem_sobrescrever(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    pendente = destino.with_name(destino.name + mp.SUFIXO_PREPARO)
    pendente.write_bytes(b"resto de uma tentativa anterior")
    with pytest.raises(PromocaoRecusada, match="pendente"):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert pendente.read_bytes() == b"resto de uma tentativa anterior" and _v(destino) == 1


def test_nao_promove_duas_vezes(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    promover_candidata(cand, base=base, manifesto=manifesto)
    sha = _sha(destino)
    with pytest.raises(PromocaoRecusada):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert _sha(destino) == sha and _v(destino) == 2


def test_candidata_preparada_com_marco_diferente_e_recusada(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    monkeypatch.setattr(mp, "_verificar_leitura", lambda *a: testemunha.Marco(cand.marco.installation_id, 99, 99, "f" * 64))
    with pytest.raises(PromocaoRecusada, match="nao confere"):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


def test_banco_que_muda_depois_da_revalidacao_nao_e_substituido(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    marcas = []

    def mexer(fase):
        if fase == "f0_revalidado":
            con = sqlite3.connect(destino)
            con.execute("CREATE TABLE intruso (x)")
            con.commit()
            con.close()
            marcas.append(destino.read_bytes())
    with pytest.raises(PromocaoRecusada, match="mudou depois da revalidacao"):
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=mexer)
    assert destino.read_bytes() == marcas[0] and _v(destino) == 1               # ficou como o intruso deixou: nada foi trocado


def test_auxiliar_que_aparece_depois_da_revalidacao_recusa(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    aux = destino.with_name(destino.name + "-wal")

    def criar(fase):
        if fase == "f0_revalidado":
            aux.write_bytes(b"")
    with pytest.raises(PromocaoRecusada, match="auxiliares"):
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=criar)
    assert _sha(destino) == _sha(backup) and aux.exists()                       # nada foi trocado, nada foi apagado


def test_banco_promovido_que_nao_confere_na_abertura_e_revertido(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    monkeypatch.setattr(mp.RepositorioSqlite, "verificar_integridade", lambda self: {"integrity_check": ["ruim"]})
    with pytest.raises(PromocaoRevertida):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert _sha(destino) == _sha(backup) and _v(destino) == 1


# ---- tratamento da revisão independente (passo 2) ----

def test_interrupcao_logo_depois_da_troca_tambem_reverte(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    real = mp._substituir
    chamadas = []

    def troca_e_interrompe(preparo, alvo):
        real(preparo, alvo)
        chamadas.append(alvo)
        if len(chamadas) == 1:
            raise KeyboardInterrupt()
    monkeypatch.setattr(mp, "_substituir", troca_e_interrompe)
    with pytest.raises(PromocaoRevertida) as exc:
        try:
            promover_candidata(cand, base=base, manifesto=manifesto)
        except KeyboardInterrupt:
            pytest.fail("a interrupcao escapou sem reversao")
    assert isinstance(exc.value.__cause__, KeyboardInterrupt)
    assert _sha(destino) == _sha(backup) and _v(destino) == 1
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


@pytest.mark.parametrize("fase", ["apos_substituir", "apos_testemunha", "apos_abertura"])
def test_interrupcao_de_teclado_depois_da_troca_reverte(cenario, fase):
    base, destino, manifesto, backup, cand, d = cenario

    def gancho(f):
        if f == fase:
            raise KeyboardInterrupt()
    with pytest.raises(PromocaoRevertida):
        try:
            promover_candidata(cand, base=base, manifesto=manifesto, gancho=gancho)
        except KeyboardInterrupt:
            pytest.fail("a interrupcao escapou sem reversao")
    assert _sha(destino) == _sha(backup) and _v(destino) == 1


def test_reversao_guarda_os_auxiliares_do_banco_novo(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    wal = destino.with_name(destino.name + "-wal")

    def gancho(f):
        if f == "apos_abertura":
            wal.write_bytes(b"wal sintetico")
            raise RuntimeError("falha injetada")
    with pytest.raises(PromocaoRevertida):
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=gancho)
    assert not wal.exists() and _sha(destino) == _sha(backup)
    guardados = list((destino.parent / "anteriores").iterdir())
    assert any(p.name.endswith("-wal") and p.read_bytes() == b"wal sintetico" for p in guardados)


def test_reversao_com_copia_anterior_divergente_e_incerta_e_nada_e_apagado(cenario):
    base, destino, manifesto, backup, cand, d = cenario

    def gancho(f):
        if f == "apos_testemunha":
            anterior = next(p for p in (destino.parent / "anteriores").iterdir() if p.name.endswith("-financeiro.sqlite3"))
            with anterior.open("ab") as h:
                h.write(b"x")
            raise RuntimeError("falha injetada")
    with pytest.raises(PromocaoIncerta) as exc:
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=gancho)
    assert _v(destino) == 2                                                        # o banco novo segue no lugar, nada foi misturado
    assert exc.value.preservados and all(Path(p).exists() for p in exc.value.preservados)


def test_preparo_de_reversao_preexistente_e_incerta_sem_sobrescrever(cenario):
    base, destino, manifesto, backup, cand, d = cenario
    rev = destino.with_name(destino.name + mp.SUFIXO_REVERSAO)

    def gancho(f):
        if f == "apos_testemunha":
            rev.write_bytes(b"alheio")
            raise RuntimeError("falha injetada")
    with pytest.raises(PromocaoIncerta) as exc:
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=gancho)
    assert rev.read_bytes() == b"alheio"
    assert str(rev) in exc.value.preservados


def test_recusa_da_candidata_no_preparo_vira_promocao_recusada(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)

    def recusa(*a, **k):
        raise mp.MigracaoRecusada("candidata preparada invalida")
    monkeypatch.setattr(mp, "_verificar_leitura", recusa)
    with pytest.raises(PromocaoRecusada):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


def test_falha_ao_criar_anteriores_recusa_sem_alterar(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    antes = _estado_fixo(destino, manifesto, backup)
    monkeypatch.setattr(Path, "mkdir", lambda self, *a, **k: (_ for _ in ()).throw(OSError("sem permissao")))
    with pytest.raises(PromocaoRecusada):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert {p: p.read_bytes() for p in antes} == antes and _v(destino) == 1
    assert not destino.with_name(destino.name + mp.SUFIXO_PREPARO).exists()


def test_destino_que_e_link_simbolico_e_recusado(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    real = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: True if self == destino.resolve() or self == destino else real(self))
    with pytest.raises(PromocaoRecusada, match="simbolico"):
        promover_candidata(cand, base=base, manifesto=manifesto)
    assert _sha(destino) == _sha(backup)


def test_copiar_sobre_recusa_parcial_existente_e_confere_a_copia(tmp_path):
    origem, destino = tmp_path / "o", tmp_path / "d"
    origem.write_bytes(b"abc")
    destino.write_bytes(b"velho")
    parcial = tmp_path / "d.parcial"
    parcial.write_bytes(b"alheio")
    with pytest.raises(mp.RepositorioError):
        mp._copiar_sobre(origem, destino)
    assert parcial.read_bytes() == b"alheio" and destino.read_bytes() == b"velho"
    parcial.unlink()
    mp._copiar_sobre(origem, destino)
    assert destino.read_bytes() == b"abc" and not parcial.exists()


def test_reversao_que_deixa_o_banco_diferente_do_antigo_e_incerta(cenario, monkeypatch):
    base, destino, manifesto, backup, cand, d = cenario
    real = mp._substituir
    chamadas = []

    def troca_certa_e_reversao_torta(preparo, alvo):
        real(preparo, alvo)
        chamadas.append(alvo)
        if len(chamadas) == 2:
            alvo.write_bytes(b"corrompido")
    monkeypatch.setattr(mp, "_substituir", troca_certa_e_reversao_torta)
    with pytest.raises(PromocaoIncerta) as exc:
        promover_candidata(cand, base=base, manifesto=manifesto, gancho=_falhar("apos_testemunha"))
    assert exc.value.preservados and all(Path(p).exists() for p in exc.value.preservados)
    assert _sha(Path(exc.value.preservados[0])) == _sha(backup)
