"""FIN-06A, passo 1: migrador de produção sobre o arquivo candidato. Dados sintéticos; nada é promovido."""
import hashlib
import shutil
import sqlite3
from dataclasses import replace

import pytest

from casa_v2.persistencia import esquema, testemunha
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_candidata import (CandidataV2, EstadoIncerto, MigracaoRecusada, NOME_CANDIDATA,
                                                     NOME_PARCIAL, migrar_candidata)
from casa_v2.persistencia.migracao_origem import copiar_backup_v1
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import fixtures_v1 as fx


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(params=[fx.fx_vazio, fx.fx_historico], ids=["vazio", "historico"])
def cenario(tmp_path, request):
    banco = request.param(tmp_path / "original.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backups")
    backup = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    origem = tmp_path / "origem.sqlite"
    shutil.copyfile(backup, origem)
    d = vf.inspecionar_v1(origem).dados
    if d.revisao:
        testemunha.gravar(origem, testemunha.Marco(d.installation_id, d.geracao, d.revisao, d.cabeca))
    pasta = tmp_path / "copia"
    pasta.mkdir()
    copia = copiar_backup_v1(origem, manifesto, pasta)
    fixos = (origem, backup, manifesto)
    return copia, fixos, tuple(p.read_bytes() for p in fixos), d


def _falhar(fase_alvo):
    def gancho(fase):
        if fase == fase_alvo:
            raise RuntimeError("falha injetada")
    return gancho


def _v(con_caminho):
    con = sqlite3.connect(f"{con_caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def test_migra_para_candidata_v2_conferida_sem_promover_nem_tocar_origem(cenario):
    copia, fixos, antes, d = cenario
    parcial = copia.caminho
    c = migrar_candidata(copia, relogio=lambda: "2026-01-01T00:00:00+00:00")
    assert isinstance(c, CandidataV2) and not c.promovivel and c.estado == "candidata_v2_verificada_nao_promovida"
    assert c.caminho.name == NOME_CANDIDATA and c.caminho.exists() and not parcial.exists()
    assert _v(c.caminho) == 2 and c.sha256 == _sha(c.caminho)
    assert (c.marco.installation_id, c.marco.geracao, c.marco.revisao) == (d.installation_id, d.geracao, d.revisao + 1)
    assert c.marco.cabeca != d.cabeca
    assert tuple(p.read_bytes() for p in fixos) == antes                         # origem, backup e manifesto intactos
    con = sqlite3.connect(f"{c.caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        assert con.execute("SELECT count(*) FROM operacao_registrada WHERE tipo = 'migracao_esquema'").fetchone()[0] == 1
        assert con.execute("SELECT count(*) FROM auditoria WHERE tipo = 'migracao_esquema'").fetchone()[0] == 1
    finally:
        con.close()
    assert not [p for p in c.caminho.parent.iterdir() if p.suffix in (".wal", ".shm", ".journal") or "-wal" in p.name]


def test_candidata_so_abre_no_repositorio_com_a_testemunha_e_preserva_o_ledger(cenario):
    copia, _, _, d = cenario
    c = migrar_candidata(copia, relogio=lambda: "2026-01-01T00:00:00+00:00")
    esperado = vf.ledger_do_dominio(d)
    testemunha.gravar(c.caminho, c.marco)                                          # o que o passo 2 fará ao promover
    with RepositorioSqlite.abrir(c.caminho) as repo:
        estado = repo.carregar()
        assert (estado.revisao, estado.cabeca) == (d.revisao + 1, c.marco.cabeca)
        assert estado.ledger.entradas == esperado.entradas and estado.ledger.pagamentos == esperado.pagamentos
        assert estado.ledger.contas == esperado.contas and estado.ledger.obrigacoes == esperado.obrigacoes
        assert not estado.ledger.estornos_entrada and not estado.ledger.remocoes
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_migracao_usa_as_instrucoes_literais_da_migracao_2(cenario):
    copia, *_ = cenario
    fases = []
    c = migrar_candidata(copia, relogio=lambda: "2026-01-01T00:00:00+00:00", gancho=fases.append)
    assert fases.count("durante_ddl") == len(esquema.MIGRACOES[2])
    assert fases[0] == "antes_ddl" and fases[-1] == "apos_verificacao" and c.caminho.exists()


@pytest.mark.parametrize("fase", ["antes_ddl", "durante_ddl", "antes_evento", "durante_auditoria", "antes_validacao",
                                  "antes_commit"])
def test_falha_antes_do_commit_reverte_tudo_e_nao_cria_candidata(cenario, fase):
    copia, fixos, antes, _ = cenario
    parcial, sha0 = copia.caminho, _sha(copia.caminho)
    with pytest.raises(RuntimeError, match="falha injetada"):
        migrar_candidata(copia, gancho=_falhar(fase))
    assert parcial.exists() and not parcial.with_name(NOME_CANDIDATA).exists()      # nada é apagado nem promovido
    assert _sha(parcial) == sha0 and _v(parcial) == 1                                # ROLLBACK: continua o esquema 1
    assert tuple(p.read_bytes() for p in fixos) == antes


@pytest.mark.parametrize("fase", ["apos_commit", "apos_verificacao"])
def test_falha_depois_do_commit_e_estado_incerto_sem_nova_escrita(cenario, fase):
    copia, *_ = cenario
    with pytest.raises(EstadoIncerto):
        migrar_candidata(copia, gancho=_falhar(fase))
    assert not copia.caminho.with_name(NOME_CANDIDATA).exists()                      # o nome definitivo só existe se conferida
    with pytest.raises(MigracaoRecusada):                                            # não reexecuta sobre o mesmo arquivo
        migrar_candidata(copia)


def test_recusas_de_pre_condicao(cenario, tmp_path):
    copia, *_ = cenario
    with pytest.raises(MigracaoRecusada):
        migrar_candidata("nao e copia")
    outra = tmp_path / "copia" / "outro.sqlite.parcial"
    shutil.copyfile(copia.caminho, outra)
    with pytest.raises(MigracaoRecusada, match="arquivo parcial invalido"):
        migrar_candidata(replace(copia, caminho=outra))
    copia.caminho.with_name(NOME_CANDIDATA).write_bytes(b"x")                       # destino já existe
    with pytest.raises(MigracaoRecusada, match="ja existe"):
        migrar_candidata(copia)
    assert copia.caminho.exists() and _v(copia.caminho) == 1


def test_recusa_copia_alterada_depois_da_verificacao(cenario):
    copia, *_ = cenario
    con = sqlite3.connect(copia.caminho)
    con.execute("CREATE TABLE intruso (x)")
    con.commit()
    con.close()
    with pytest.raises(MigracaoRecusada, match="nao e mais igual ao backup"):
        migrar_candidata(copia)
    assert not copia.caminho.with_name(NOME_CANDIDATA).exists()


def test_recusa_auxiliares_presentes(cenario):
    copia, *_ = cenario
    copia.caminho.with_name(NOME_PARCIAL + "-wal").write_bytes(b"")
    with pytest.raises(MigracaoRecusada, match="auxiliares"):
        migrar_candidata(copia)


def test_f0_divergente_do_conteudo_reverte_sem_alterar_a_copia(cenario):
    copia, *_ = cenario
    sha0 = _sha(copia.caminho)
    falsa = replace(copia, origem=replace(copia.origem, revisao=copia.origem.revisao + 1))
    with pytest.raises(MigracaoRecusada, match="diverge de F0"):
        migrar_candidata(falsa)
    assert _sha(copia.caminho) == sha0 and not copia.caminho.with_name(NOME_CANDIDATA).exists()


def test_evento_de_migracao_preexistente_e_recusado_e_reverte(cenario, monkeypatch):
    from casa_v2.persistencia import migracao_candidata as mc
    copia, *_ = cenario
    original = mc.v1._cadeia
    monkeypatch.setattr(mc.v1, "_cadeia", lambda con, dados: list(original(con, dados)) + [(None, "migracao_esquema", None, 0, None)])
    monkeypatch.setattr(mc.v1, "_conferir_operacoes", lambda *a: None)       # isola a regra do evento preexistente
    sha0 = _sha(copia.caminho)
    with pytest.raises(MigracaoRecusada, match="evento de migracao preexistente"):
        migrar_candidata(copia)
    assert _sha(copia.caminho) == sha0 and _v(copia.caminho) == 1


def test_verificador_b31_reprova_antes_do_commit_e_reverte(cenario, monkeypatch):
    """A reprovação do B3.1 dentro da transação é ROLLBACK (esquema 1 intacto), não estado incerto depois do COMMIT."""
    from casa_v2.persistencia import migracao_candidata as mc
    from casa_v2.persistencia.verificacao_migracao import PrecondicaoVerificacao
    copia, *_ = cenario

    def reprovar(con, *, f0=None):
        raise PrecondicaoVerificacao("reprovado de proposito")
    monkeypatch.setattr(mc.verificacao_migracao, "conferir_evento_migracao", reprovar)
    sha0 = _sha(copia.caminho)
    with pytest.raises(PrecondicaoVerificacao):
        migrar_candidata(copia)
    assert _sha(copia.caminho) == sha0 and _v(copia.caminho) == 1
    assert not copia.caminho.with_name(NOME_CANDIDATA).exists()


def test_falha_da_verificacao_final_ou_do_rename_nao_deixa_candidata_com_nome_definitivo(cenario, monkeypatch):
    from casa_v2.persistencia import migracao_candidata as mc
    copia, *_ = cenario
    alvo = copia.caminho.with_name(NOME_CANDIDATA)

    def reprovar(*a, **k):
        raise MigracaoRecusada("verificacao final reprovada")
    with monkeypatch.context() as m:
        m.setattr(mc, "_verificar_leitura", reprovar)
        with pytest.raises(EstadoIncerto):
            migrar_candidata(copia)
    assert not alvo.exists() and copia.caminho.exists() and _v(copia.caminho) == 2   # migrada, mas jamais com o nome final
    with monkeypatch.context() as m:
        m.setattr(mc.os, "rename", lambda *a: (_ for _ in ()).throw(OSError("rename falhou")))
        with pytest.raises(MigracaoRecusada):                                        # já não é igual ao backup: não reutilizável
            migrar_candidata(copia)
    assert not alvo.exists()


def test_falha_do_rename_deixa_so_o_parcial(cenario, monkeypatch):
    from casa_v2.persistencia import migracao_candidata as mc
    copia, *_ = cenario
    monkeypatch.setattr(mc.os, "rename", lambda *a: (_ for _ in ()).throw(OSError("rename falhou")))
    with pytest.raises(EstadoIncerto):
        migrar_candidata(copia)
    assert copia.caminho.exists() and not copia.caminho.with_name(NOME_CANDIDATA).exists()


def test_conexao_so_e_aceita_se_for_exclusivamente_da_candidata(tmp_path):
    from casa_v2.persistencia.migracao_candidata import _verificar_conexao
    arq = tmp_path / "c.sqlite"
    outro = tmp_path / "outro.sqlite"

    def abrir(**kw):
        con = sqlite3.connect(arq, isolation_level=None, **kw)
        con.execute("PRAGMA foreign_keys = ON")
        return con
    con = abrir()
    _verificar_conexao(con, arq)                                                     # o caso válido passa
    con.execute("PRAGMA foreign_keys = OFF")
    with pytest.raises(MigracaoRecusada, match="foreign keys"):
        _verificar_conexao(con, arq)
    con.execute("PRAGMA foreign_keys = ON")
    with pytest.raises(MigracaoRecusada, match="somente da candidata"):
        _verificar_conexao(con, outro)
    con.execute(f"ATTACH DATABASE '{outro.as_posix()}' AS extra")
    with pytest.raises(MigracaoRecusada, match="somente da candidata"):
        _verificar_conexao(con, arq)
    con.execute("DETACH DATABASE extra")
    con.execute("BEGIN")
    with pytest.raises(MigracaoRecusada, match="sem transacao"):
        _verificar_conexao(con, arq)
    con.execute("ROLLBACK")
    con.execute("PRAGMA journal_mode = WAL")
    with pytest.raises(MigracaoRecusada, match="journal_mode"):
        _verificar_conexao(con, arq)
    con.close()
    with pytest.raises(MigracaoRecusada):
        _verificar_conexao("nao e conexao", arq)


def test_adulteracao_do_historico_ou_da_estrutura_durante_a_migracao_reverte(cenario, monkeypatch):
    copia, _, _, d = cenario
    sha0 = _sha(copia.caminho)
    migracao_2 = esquema.MIGRACOES[2]
    if d.revisao:                                          # com histórico há conta para alterar escondido na migração
        monkeypatch.setitem(esquema.MIGRACOES, 2, migracao_2 + ("UPDATE conta SET nome = nome || 'x'",))
        with pytest.raises(MigracaoRecusada, match="historico alterado"):
            migrar_candidata(copia)
        assert _sha(copia.caminho) == sha0 and _v(copia.caminho) == 1
    monkeypatch.setitem(esquema.MIGRACOES, 2, migracao_2 + ("CREATE TABLE extra_nao_prevista (x)",))
    with pytest.raises(MigracaoRecusada, match="estrutura V2 divergente"):
        migrar_candidata(copia)
    assert _sha(copia.caminho) == sha0 and _v(copia.caminho) == 1


def test_producao_e_o_prototipo_em_memoria_geram_exatamente_o_mesmo_banco(cenario):
    """Contra a divergência silenciosa entre a cópia de produção e o protótipo de ``tests/apoio``."""
    from tests.apoio import migracao_sintetica
    copia, *_ = cenario
    relogio = lambda: "2026-01-01T00:00:00+00:00"
    mem = sqlite3.connect(":memory:", isolation_level=None)
    ro = sqlite3.connect(f"{copia.caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        ro.backup(mem)
    finally:
        ro.close()
    mem.execute("PRAGMA foreign_keys = ON")
    migracao_sintetica.transformar(mem, copia.origem, relogio=relogio)
    c = migrar_candidata(copia, relogio=relogio)
    arq = sqlite3.connect(f"{c.caminho.resolve().as_uri()}?mode=ro", uri=True)
    try:
        assert list(arq.iterdump()) == list(mem.iterdump())
        assert arq.execute("PRAGMA user_version").fetchone() == mem.execute("PRAGMA user_version").fetchone() == (2,)
    finally:
        arq.close()
        mem.close()
