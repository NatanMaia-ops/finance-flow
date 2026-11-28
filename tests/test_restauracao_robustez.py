"""DEV-01B0.2: robustez da restauração SQLite (destino corrompido, WAL, arquivo em uso, candidato, interrupção real).

Só bancos sintéticos em diretórios temporários. Propriedade central: nenhuma falha elimina a última cópia íntegra
conhecida, e o banco original continua recuperável quando a restauração não conclui.

NÃO prova: atomicidade do ``os.replace`` no NTFS (a documentação do Windows não a garante), queda de energia, falha de
disco nem comportamento de antivírus. ``os._exit`` mata o processo, mas não descarta o cache do sistema operacional.
"""
import hashlib
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import RepositorioError, RepositorioSqlite, _conectar, ler_estado
from tests.apoio import filho_funcionarios, filho_restauracao, gerador as g
from tests.conftest import op

FILHO = Path(filho_restauracao.__file__)
FILHO_F = Path(filho_funcionarios.__file__)
GANCHOS_DA_RESTAURACAO = 8
ANTES_DA_TROCA = ("destino_verificado", "copia_anterior_feita", "candidato_antes_commit", "candidato_gravado",
                  "candidato_validado", "antes_substituir")
DEPOIS_DA_TROCA = ("apos_substituir", "apos_testemunha")


# ------------------------------------------------------------------ apoio

def _sha(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


def _copias(banco):
    pasta = banco.parent / "anteriores"
    return sorted(pasta.iterdir()) if pasta.exists() else []


def _copias_do_principal(banco):
    return [p for p in _copias(banco) if p.name.endswith("-" + banco.name)]


def _aux(arquivo):
    return [arquivo.with_name(arquivo.name + s) for s in ("-wal", "-shm", "-journal")]


def _sobras_do_candidato(banco):
    candidato = banco.with_name(banco.name + ".restauracao.tmp")
    return [p for p in [candidato, *_aux(candidato)] if p.exists()]


def _nomes_de(arquivo, tmp_path):
    """Nomes de funcionários de um arquivo de banco (lido numa cópia, para não alterar a evidência)."""
    leitura = tmp_path / f"leitura-{hashlib.sha256(str(arquivo).encode()).hexdigest()[:8]}.sqlite"
    shutil.copyfile(arquivo, leitura)
    con = _conectar(leitura)
    try:
        return [f.nome for f in ler_estado(con).ledger.funcionarios]
    finally:
        con.close()


def _preparar(repo, tmp_path, relogio):
    """Backup com 1 funcionário; o destino fica com 2. Devolve o manifesto e deixa o banco fechado."""
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Depois")
    repo.fechar()
    return m0


def _wal_valido_de_outro_banco(tmp_path):
    """Bytes de um -wal válido e sem checkpoint de OUTRO banco. Ao lado de um banco novo, o SQLite o aplica: o esquema
    do banco novo é substituído pelo do outro (medido). É o risco real dos auxiliares que sobram."""
    velho = tmp_path / "outro-banco.sqlite"
    v = sqlite3.connect(velho, isolation_level=None)
    v.execute("PRAGMA journal_mode=WAL")
    v.execute("PRAGMA wal_autocheckpoint=0")
    v.execute("CREATE TABLE outra (x)")
    v.execute("INSERT INTO outra VALUES ('de outro banco')")
    conteudo = velho.with_name(velho.name + "-wal").read_bytes()
    v.close()
    return conteudo


def _nomes_abrindo(banco):
    with RepositorioSqlite.abrir(banco) as r:
        assert r.verificar_integridade()["integrity_check"] == ["ok"]
        return [f.nome for f in ServicoFuncionarios(r).listar_funcionarios().funcionarios]


# ------------------------------------------------------------------ destino corrompido ou ilegível

def test_destino_corrompido_sem_autorizacao_e_recusado_sem_tocar_em_nada(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    banco.write_bytes(b"isto nao e um banco sqlite" * 40)
    antes = _sha(banco)
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m0, banco, relogio=relogio)
    assert _sha(banco) == antes and _copias(banco) == [] and _sobras_do_candidato(banco) == []


def test_destino_corrompido_com_autorizacao_preserva_os_bytes_e_os_auxiliares(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    lixo, lixo_wal, lixo_shm = b"corrompido-principal" * 50, b"corrompido-wal" * 30, b"corrompido-shm" * 20
    banco.write_bytes(lixo)
    banco.with_name(banco.name + "-wal").write_bytes(lixo_wal)
    banco.with_name(banco.name + "-shm").write_bytes(lixo_shm)
    estado = bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]
    preservados = {p.name.split(banco.name)[1]: p.read_bytes() for p in _copias(banco)}
    assert preservados == {"": lixo, "-wal": lixo_wal, "-shm": lixo_shm}           # nada perdido, para diagnostico
    for aux, conteudo in zip(_aux(banco), (lixo_wal, lixo_shm, None)):
        assert not aux.exists() or aux.read_bytes() != conteudo                     # nao contamina o banco novo
    assert _nomes_abrindo(banco) == ["Base"]


def test_auxiliar_orfao_sem_banco_vai_para_anteriores_e_nao_contamina_o_novo(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)
    testemunha.caminho_de(banco).unlink()
    orfao = _wal_valido_de_outro_banco(tmp_path)
    banco.with_name(banco.name + "-wal").write_bytes(orfao)
    bk.restaurar_backup(m0, banco, relogio=relogio)
    assert [p.read_bytes() for p in _copias(banco)] == [orfao]                      # preservado
    assert _nomes_abrindo(banco) == ["Base"]


# ------------------------------------------------------------------ uso do destino, WAL e arquivo aberto

def test_conexao_aberta_no_destino_recusa_sem_perder_nada(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    aberto = RepositorioSqlite.abrir(banco)                                         # o aplicativo aberto
    try:
        antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
        with pytest.raises(RepositorioError) as exc:
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
        assert type(exc.value).__name__ == "DestinoEmUso"
        assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
        assert _sobras_do_candidato(banco) == []
        ServicoFuncionarios(aberto).cadastrar_funcionario(operation_id=op(3), nome="Continua")   # o app segue usavel
    finally:
        aberto.fechar()


def test_leitor_com_transacao_aberta_recusa_sem_perder_nada(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    leitor = sqlite3.connect(banco, isolation_level=None)
    try:
        leitor.execute("BEGIN")
        leitor.execute("SELECT COUNT(*) FROM meta").fetchone()
        with pytest.raises(RepositorioError) as exc:
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
        assert type(exc.value).__name__ == "DestinoEmUso"
        assert _sobras_do_candidato(banco) == []
    finally:
        leitor.close()
    assert _nomes_abrindo(banco) == ["Base", "Depois"]


def test_destino_em_modo_delete_com_leitor_recusa_antes_de_copiar_qualquer_coisa(banco, tmp_path, relogio):
    """O 'database is locked' do BEGIN EXCLUSIVE é uso do destino, não 'banco ilegível'."""
    with RepositorioSqlite.criar(tmp_path / "origem.sqlite", data_corte=g.CORTE, relogio=relogio) as origem:
        m0 = bk.criar_backup(origem, tmp_path / "bk", relogio=relogio)
    con = sqlite3.connect(banco)                                                    # SQLite comum, journal em modo DELETE
    con.execute("CREATE TABLE t (a)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    leitor = sqlite3.connect(banco, isolation_level=None)
    try:
        leitor.execute("BEGIN")
        leitor.execute("SELECT * FROM t").fetchall()
        antes = _sha(banco)
        with pytest.raises(RepositorioError) as exc:
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
        assert type(exc.value).__name__ == "DestinoEmUso"
        assert _sha(banco) == antes and _copias(banco) == [] and _sobras_do_candidato(banco) == []
    finally:
        leitor.close()


def test_wal_residual_de_processo_morto_e_consolidado_e_entra_na_copia_anterior(repo, banco, tmp_path, relogio):
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)                    # backup do banco vazio
    repo.fechar()
    p = subprocess.run([sys.executable, "-B", str(FILHO_F), str(banco), "17"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    assert p.returncode == 77                                                       # morreu depois do COMMIT
    wal = banco.with_name(banco.name + "-wal")
    assert wal.exists() and wal.stat().st_size > 0                                  # commit so no WAL, sem checkpoint
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert estado.ledger.funcionarios == ()
    copia = _copias_do_principal(banco)
    assert len(copia) == 1 and _nomes_de(copia[0], tmp_path) == ["Ana"]             # o commit so-no-WAL nao se perdeu


def test_wal_pendente_que_nao_pode_ser_consolidado_nao_e_ignorado(repo, banco, tmp_path, relogio):
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    p = subprocess.run([sys.executable, "-B", str(FILHO_F), str(banco), "17"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    assert p.returncode == 77
    wal = banco.with_name(banco.name + "-wal")
    leitor = sqlite3.connect(banco, isolation_level=None)                           # segura o WAL: sem checkpoint total
    try:
        leitor.execute("BEGIN")
        assert leitor.execute("SELECT COUNT(*) FROM funcionario").fetchone()[0] == 1
        with pytest.raises(RepositorioError) as exc:
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
        assert type(exc.value).__name__ == "DestinoEmUso"                           # o checkpoint nao concluiu
        assert wal.exists() and wal.stat().st_size > 0                              # nada foi descartado
        assert _copias(banco) == [] and _sobras_do_candidato(banco) == []
        assert leitor.execute("SELECT COUNT(*) FROM funcionario").fetchone()[0] == 1
    finally:
        leitor.close()
    assert _nomes_abrindo(banco) == ["Ana"]


def test_arquivo_em_uso_na_substituicao_falha_sem_perder_o_banco(repo, banco, tmp_path, relogio, monkeypatch):
    monkeypatch.setattr(bk, "_ESPERA_SUBSTITUICAO_S", 0.0)
    m0 = _preparar(repo, tmp_path, relogio)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    with open(banco, "rb"):                                                         # handle sem compartilhar DELETE
        with pytest.raises(RepositorioError) as exc:
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
        assert type(exc.value).__name__ == "DestinoEmUso"
        assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
        assert _sobras_do_candidato(banco) == []                                    # o candidato nao fica para tras
        assert [_sha(p) for p in _copias_do_principal(banco)] in ([], [antes])      # copia, se houve, e identica
    assert _nomes_abrindo(banco) == ["Base", "Depois"]                              # o original segue recuperavel
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)       # e a repeticao conclui
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]


# ------------------------------------------------------------------ candidato e cópia anterior

def test_candidato_adulterado_nao_substitui_o_destino(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    candidato = banco.with_name(banco.name + ".restauracao.tmp")

    def adulterar(nome):
        if nome == "candidato_gravado":
            candidato.write_bytes(b"candidato adulterado" * 100)

    with pytest.raises(RepositorioError):
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=adulterar)
    assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
    assert _sobras_do_candidato(banco) == []
    assert _nomes_abrindo(banco) == ["Base", "Depois"]


def test_sobras_do_candidato_nao_contaminam_a_proxima_tentativa(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    candidato = banco.with_name(banco.name + ".restauracao.tmp")
    candidato.write_bytes(b"candidato velho" * 50)
    candidato.with_name(candidato.name + "-wal").write_bytes(_wal_valido_de_outro_banco(tmp_path))
    candidato.with_name(candidato.name + "-shm").write_bytes(b"sobra do candidato anterior" * 30)
    candidato.with_name(candidato.name + "-journal").write_bytes(b"sobra do candidato anterior" * 30)
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]
    assert _sobras_do_candidato(banco) == []
    assert _nomes_abrindo(banco) == ["Base"]


def test_copia_anterior_confere_sha_tamanho_e_abre(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    original, tamanho = _sha(banco), banco.stat().st_size
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    copia = _copias_do_principal(banco)
    assert len(copia) == 1 and _sha(copia[0]) == original and copia[0].stat().st_size == tamanho
    assert _nomes_de(copia[0], tmp_path) == ["Base", "Depois"]
    assert not [p for p in _copias(banco) if p.name.endswith(".parcial")]


def test_copia_anterior_que_nao_confere_aborta_antes_de_substituir(repo, banco, tmp_path, relogio, monkeypatch):
    m0 = _preparar(repo, tmp_path, relogio)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    original = shutil.copyfile
    chamadas = []

    def copiar_truncando(origem, destino, *a, **kw):
        chamadas.append(1)
        r = original(origem, destino, *a, **kw)
        if len(chamadas) == 1:                                                      # a copia do banco anterior
            Path(destino).write_bytes(Path(destino).read_bytes()[:-17])
        return r

    monkeypatch.setattr(bk.shutil, "copyfile", copiar_truncando)
    with pytest.raises(RepositorioError):
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
    assert _copias(banco) == [] and _sobras_do_candidato(banco) == []
    monkeypatch.setattr(bk.shutil, "copyfile", original)
    assert _nomes_abrindo(banco) == ["Base", "Depois"]


def test_destino_alterado_depois_da_copia_anterior_aborta(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)

    def alterar(nome):
        if nome == "copia_anterior_feita":
            with open(banco, "ab") as f:
                f.write(b"\0" * 4096)                                               # alguem escreveu no destino

    with pytest.raises(RepositorioError):
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=alterar)
    assert _sobras_do_candidato(banco) == []                                        # nao substituiu


def test_exigencia_de_autorizacao_continua_e_nada_muda_na_recusa(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m0, banco, relogio=relogio)
    assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
    assert _copias(banco) == [] and _sobras_do_candidato(banco) == []


# ------------------------------------------------------------------ interrupção real (os._exit em processo filho)

def _rodar_filho(banco, manifesto, k):
    return subprocess.run([sys.executable, "-B", str(FILHO), str(banco), str(manifesto), str(k)],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


def test_o_filho_conta_todos_os_ganchos(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    p = _rodar_filho(banco, m0, 0)
    assert p.returncode == 0 and f"GANCHOS {GANCHOS_DA_RESTAURACAO}" in p.stdout
    assert _nomes_abrindo(banco) == ["Base"]


@pytest.mark.parametrize("k", range(1, GANCHOS_DA_RESTAURACAO + 1))
def test_morte_real_em_cada_ponto_deixa_estado_recuperavel_e_preserva_a_copia_integra(repo, banco, tmp_path, relogio, k):
    m0 = _preparar(repo, tmp_path, relogio)
    original, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    p = _rodar_filho(banco, m0, k)
    assert p.returncode == 77, p.stdout + p.stderr
    nome = p.stdout.split("MORREU ")[1].split()[0]
    trocado = _sha(banco) != original
    if nome in ANTES_DA_TROCA:
        assert not trocado and testemunha.caminho_de(banco).read_bytes() == marco       # estado A: nada mudou
    else:
        assert nome in DEPOIS_DA_TROCA and trocado                                       # estados C e D
    # invariante central: a ultima copia integra conhecida existe, no lugar ou preservada
    assert not trocado or any(_sha(c) == original for c in _copias_do_principal(banco))
    # a abertura seguinte reconhece o estado (A, C ou D) e o banco esta integro
    assert _nomes_abrindo(banco) == (["Base"] if trocado else ["Base", "Depois"])
    # repetir a restauracao conclui, mesmo com sobras da tentativa interrompida
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]
    assert _sobras_do_candidato(banco) == []
    assert _nomes_abrindo(banco) == ["Base"]


def test_banco_trocado_e_testemunha_antiga_apos_morte_real_e_reconhecido(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    marco_antigo = testemunha.caminho_de(banco).read_bytes()
    p = _rodar_filho(banco, m0, GANCHOS_DA_RESTAURACAO - 1)                              # morre em apos_substituir
    assert p.returncode == 77 and "MORREU apos_substituir" in p.stdout
    assert testemunha.caminho_de(banco).read_bytes() == marco_antigo                    # a testemunha nao foi atualizada
    assert _nomes_abrindo(banco) == ["Base"]                                             # mesmo assim reabre
    assert testemunha.ler(banco).revisao == _revisao(banco)                              # e a testemunha e atualizada


def _revisao(banco):
    with RepositorioSqlite.abrir(banco) as r:
        return r.carregar().revisao


# ------------------------------------------------------------------ ramos que o cenário natural não alcança

class _ConexaoFalsa:
    """Conexão que 'consolida' sem fazer nada: o checkpoint diz que terminou, mas o WAL continua com dados."""

    def execute(self, sql, *a):
        class _R:
            def fetchone(self_):
                return (0, 0, 0)

            def __iter__(self_):
                return iter([("ok",)])                                                       # integrity_check
        return _R()

    def close(self):
        pass


def test_wal_nao_vazio_depois_do_checkpoint_e_recusado_como_wal_pendente(repo, banco, tmp_path, relogio, monkeypatch):
    _preparar(repo, tmp_path, relogio)
    wal = banco.with_name(banco.name + "-wal")
    wal.write_bytes(b"frames-nao-consolidados" * 20)
    monkeypatch.setattr(bk.sqlite3, "connect", lambda *a, **kw: _ConexaoFalsa())
    antes = _sha(banco)
    with pytest.raises(bk.WalPendente):
        bk._consolidar_destino(banco)                                                        # o ramo, isolado
    assert _sha(banco) == antes and wal.read_bytes() == b"frames-nao-consolidados" * 20       # nada descartado
    assert _copias(banco) == [] and _sobras_do_candidato(banco) == []


def _falhar_a_troca(monkeypatch, destino, vezes):
    original, tentativas = bk.os.replace, []

    def replace(origem, alvo, *a, **kw):
        if Path(alvo) == destino and Path(origem).name.endswith(".restauracao.tmp") and len(tentativas) < vezes:
            tentativas.append(1)
            raise PermissionError(32, "arquivo preso (simulado)")
        return original(origem, alvo, *a, **kw)

    monkeypatch.setattr(bk.os, "replace", replace)
    return tentativas


def test_substituicao_tenta_poucas_vezes_e_conclui_quando_o_arquivo_e_liberado(repo, banco, tmp_path, relogio,
                                                                              monkeypatch):
    monkeypatch.setattr(bk, "_ESPERA_SUBSTITUICAO_S", 0.0)
    m0 = _preparar(repo, tmp_path, relogio)
    tentativas = _falhar_a_troca(monkeypatch, banco, vezes=2)                                # libera na 3a tentativa
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert len(tentativas) == 2
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]


def test_substituicao_desiste_no_limite_de_tentativas_sem_mudar_o_destino(repo, banco, tmp_path, relogio, monkeypatch):
    monkeypatch.setattr(bk, "_ESPERA_SUBSTITUICAO_S", 0.0)
    m0 = _preparar(repo, tmp_path, relogio)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    tentativas = _falhar_a_troca(monkeypatch, banco, vezes=99)
    with pytest.raises(bk.DestinoEmUso):
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert len(tentativas) == 3                                                              # limitadas, nao infinitas
    assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
    assert _sobras_do_candidato(banco) == []


def test_auxiliar_movido_volta_ao_lugar_se_a_troca_falha(repo, banco, tmp_path, relogio, monkeypatch):
    monkeypatch.setattr(bk, "_ESPERA_SUBSTITUICAO_S", 0.0)
    m0 = _preparar(repo, tmp_path, relogio)
    banco.write_bytes(b"principal corrompido" * 30)                                          # nao abre: o SQLite nao o toca
    journal = banco.with_name(banco.name + "-journal")
    journal.write_bytes(b"journal-de-diagnostico" * 25)
    _falhar_a_troca(monkeypatch, banco, vezes=99)
    with pytest.raises(bk.DestinoEmUso):
        bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert journal.exists() and journal.read_bytes() == b"journal-de-diagnostico" * 25      # voltou ao lugar


def test_copia_anterior_nunca_sobrescreve(tmp_path):
    origem, final = tmp_path / "origem.sqlite", tmp_path / "anteriores" / "copia.sqlite"
    final.parent.mkdir()
    origem.write_bytes(b"novo conteudo" * 100)
    final.write_bytes(b"copia anterior que nao pode ser perdida" * 10)
    with pytest.raises(RepositorioError):
        bk._copiar_verificado(origem, final)
    assert final.read_bytes() == b"copia anterior que nao pode ser perdida" * 10
    assert not [p for p in final.parent.iterdir() if p.name.endswith(".parcial")]


def test_candidato_valido_mas_com_outro_estado_nao_substitui_o_destino(repo, banco, tmp_path, relogio):
    m0 = _preparar(repo, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        outro = bk.criar_backup(r, tmp_path / "bk2", relogio=relogio)                       # backup valido do estado atual
    arquivo_outro = outro.with_name(bk.verificar_backup(outro).arquivo)
    antes, marco = _sha(banco), testemunha.caminho_de(banco).read_bytes()
    candidato = banco.with_name(banco.name + ".restauracao.tmp")

    def trocar_por_outro_banco_valido(nome):
        if nome == "candidato_gravado":
            shutil.copyfile(arquivo_outro, candidato)                                        # integro e fechado, mas e outro estado

    with pytest.raises(bk.BackupInvalido, match="nao confere"):                              # recusado pelo estado, nao por corrupcao
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=trocar_por_outro_banco_valido)
    assert _sha(banco) == antes and testemunha.caminho_de(banco).read_bytes() == marco
    assert _sobras_do_candidato(banco) == []


# ------------------------------------------------------------------ F2: assinatura válida, corrupção interna e WAL válido

def _banco_corrompido_com_wal(repo, banco, tmp_path, relogio):
    """Banco da V2 com assinatura válida, WAL válido (commit só no WAL, processo morto) e páginas internas corrompidas."""
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Meio")                      # a testemunha passa a diferir do backup
    repo.fechar()
    p = subprocess.run([sys.executable, "-B", str(FILHO_F), str(banco), "17"], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    assert p.returncode == 77
    with open(banco, "r+b") as f:
        for pagina in (3, 4, 5, 6):                                                 # a 1 guarda cabecalho e esquema
            f.seek(pagina * 4096)
            f.write(b"\xff" * 4096)
    assert banco.read_bytes()[:16] == bk._ASSINATURA_SQLITE                         # assinatura intacta
    assert banco.with_name(banco.name + "-wal").stat().st_size > 0
    leitura = sqlite3.connect(f"file:{banco.as_posix()}?mode=ro", uri=True)
    try:
        with pytest.raises(sqlite3.DatabaseError):                                  # corrupcao real, vista pelo SQLite
            leitura.execute("PRAGMA integrity_check").fetchall()
    finally:
        leitura.close()
    return m0


def _bytes_brutos(banco):
    return {"principal": banco.read_bytes(), "wal": banco.with_name(banco.name + "-wal").read_bytes()}


def test_recusa_de_banco_corrompido_com_wal_nao_toca_no_principal_nem_no_wal(repo, banco, tmp_path, relogio):
    m0 = _banco_corrompido_com_wal(repo, banco, tmp_path, relogio)
    antes = _bytes_brutos(banco)
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m0, banco, relogio=relogio)                             # sem autorizacao
    assert _bytes_brutos(banco) == antes                                            # nem o checkpoint rodou
    assert _copias(banco) == [] and _sobras_do_candidato(banco) == []


def test_banco_corrompido_com_wal_valido_preserva_o_principal_e_o_wal_brutos(repo, banco, tmp_path, relogio):
    m0 = _banco_corrompido_com_wal(repo, banco, tmp_path, relogio)
    antes = _bytes_brutos(banco)
    estado = bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]
    guardados = {p.name.split(banco.name)[1]: p for p in _copias(banco)}
    assert set(guardados) == {"", "-wal", "-shm"}
    assert guardados[""].read_bytes() == antes["principal"]                         # par bruto, sem checkpoint
    assert guardados["-wal"].read_bytes() == antes["wal"]                           # o -shm e indice volatil: so existe
    assert _nomes_abrindo(banco) == ["Base"]


# ------------------------------------------------------------------ F1: classificação dos erros do SQLite

def _erro(classe, codigo):
    exc = classe("erro SQLite simulado")
    if codigo is not None:
        exc.sqlite_errorcode = codigo
    return exc


class _ConexaoQueFalha:
    def __init__(self, exc):
        self._exc = exc

    def execute(self, sql, *a):
        raise self._exc

    def close(self):
        pass


def _com_erro_na_sonda(monkeypatch, destino, exc, *, na_abertura=False):
    """Faz só a conexão com o ``destino`` falhar (na abertura ou na primeira instrução), sem afetar o resto."""
    real = sqlite3.connect

    def conectar(caminho, *a, **kw):
        if Path(str(caminho)) == destino or destino.name in str(caminho):
            if na_abertura:
                raise exc
            return _ConexaoQueFalha(exc)
        return real(caminho, *a, **kw)

    monkeypatch.setattr(bk.sqlite3, "connect", conectar)


BUSY, LOCKED, NOTADB, CORRUPT = 5, 6, 26, 11
NAO_E_CORRUPCAO = [(3, "PERM"), (7, "NOMEM"), (8, "READONLY"), (10, "IOERR"), (13, "FULL"), (14, "CANTOPEN"),
                   (10 | (1 << 8), "IOERR_READ"), (14 | (2 << 8), "CANTOPEN_ISDIR"), (1, "ERROR"), (21, "MISUSE")]


@pytest.fixture
def destino_sqlite(repo, banco, tmp_path, relogio):
    return _preparar(repo, tmp_path, relogio), banco


@pytest.mark.parametrize("codigo, nome", NAO_E_CORRUPCAO)
@pytest.mark.parametrize("onde", ["abertura", "instrucao"])
def test_erro_que_nao_e_corrupcao_recusa_e_nao_trata_o_banco_como_ilegivel(destino_sqlite, relogio, monkeypatch,
                                                                            codigo, nome, onde):
    m0, banco = destino_sqlite
    original = _erro(sqlite3.OperationalError, codigo)
    antes = banco.read_bytes()
    _com_erro_na_sonda(monkeypatch, banco, original, na_abertura=(onde == "abertura"))
    with pytest.raises(bk.DestinoNaoVerificavel) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)            # mesmo com autorizacao
    assert exc.value.__cause__ is original                                          # causa preservada para diagnostico
    assert f"codigo SQLite {codigo & 0xFF}" in str(exc.value)                       # codigo primario sim...
    assert "simulado" not in str(exc.value)                                         # ...texto do SQLite nao
    assert banco.read_bytes() == antes and _copias(banco) == [] and _sobras_do_candidato(banco) == []


@pytest.mark.parametrize("codigo", [BUSY, LOCKED, BUSY | (1 << 8), LOCKED | (2 << 8)])
def test_travamento_do_sqlite_vira_destino_em_uso(destino_sqlite, relogio, monkeypatch, codigo):
    m0, banco = destino_sqlite
    original = _erro(sqlite3.OperationalError, codigo)
    _com_erro_na_sonda(monkeypatch, banco, original)
    with pytest.raises(bk.DestinoEmUso) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.__cause__ is original
    assert _copias(banco) == []


@pytest.mark.parametrize("classe, codigo", [(sqlite3.DatabaseError, None), (sqlite3.OperationalError, None),
                                            (sqlite3.InterfaceError, None), (sqlite3.ProgrammingError, None),
                                            (sqlite3.DatabaseError, "texto"), (sqlite3.DatabaseError, True)])
def test_erro_sem_codigo_confiavel_e_recusado(destino_sqlite, relogio, monkeypatch, classe, codigo):
    m0, banco = destino_sqlite
    original = _erro(classe, codigo)
    _com_erro_na_sonda(monkeypatch, banco, original)
    with pytest.raises(bk.DestinoNaoVerificavel) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.__cause__ is original and _copias(banco) == []


@pytest.mark.parametrize("codigo", [NOTADB, CORRUPT, NOTADB | (1 << 8), CORRUPT | (1 << 8)])
def test_somente_notadb_e_corrupt_contam_como_banco_ilegivel(destino_sqlite, monkeypatch, codigo):
    _, banco = destino_sqlite
    _com_erro_na_sonda(monkeypatch, banco, _erro(sqlite3.DatabaseError, codigo))
    assert bk._consolidar_destino(banco) is False                                   # ilegivel: segue o caminho conhecido


def test_ilegivel_por_notadb_simulado_ainda_exige_autorizacao_e_depois_restaura(destino_sqlite, relogio, monkeypatch):
    m0, banco = destino_sqlite
    antes = banco.read_bytes()
    _com_erro_na_sonda(monkeypatch, banco, _erro(sqlite3.DatabaseError, NOTADB))
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m0, banco, relogio=relogio)
    assert banco.read_bytes() == antes and _copias(banco) == []
    monkeypatch.undo()
    estado = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert [f.nome for f in estado.ledger.funcionarios] == ["Base"]


def _conectar_que_falha(monkeypatch, exc):
    def falhar(*a, **kw):
        raise exc
    monkeypatch.setattr(bk, "_conectar", falhar)


@pytest.mark.parametrize("erro", [_erro(sqlite3.OperationalError, 1), _erro(sqlite3.DatabaseError, NOTADB),
                                  _erro(sqlite3.DatabaseError, CORRUPT), ValueError("conteudo"), KeyError("conteudo"),
                                  TypeError("conteudo"), ArithmeticError("conteudo"),
                                  bk.RepositorioError("esquema")])
def test_leitura_do_estado_trata_como_nao_v2_somente_erros_de_conteudo(destino_sqlite, monkeypatch, erro):
    _, banco = destino_sqlite
    _conectar_que_falha(monkeypatch, erro)
    assert bk._ler_destino(banco) is None


@pytest.mark.parametrize("codigo", [10, 14, 8, 3, None])
def test_leitura_do_estado_recusa_erro_de_ambiente_ou_sem_codigo(destino_sqlite, monkeypatch, codigo):
    _, banco = destino_sqlite
    original = _erro(sqlite3.OperationalError, codigo)
    _conectar_que_falha(monkeypatch, original)
    with pytest.raises(bk.DestinoNaoVerificavel) as exc:
        bk._ler_destino(banco)
    assert exc.value.__cause__ is original


@pytest.mark.parametrize("codigo", [BUSY, LOCKED])
def test_leitura_do_estado_com_destino_travado_e_destino_em_uso(destino_sqlite, monkeypatch, codigo):
    _, banco = destino_sqlite
    _conectar_que_falha(monkeypatch, _erro(sqlite3.OperationalError, codigo))
    with pytest.raises(bk.DestinoEmUso):
        bk._ler_destino(banco)


def test_leitura_do_estado_nao_engole_erro_desconhecido(destino_sqlite, monkeypatch):
    _, banco = destino_sqlite
    _conectar_que_falha(monkeypatch, RuntimeError("desconhecido"))
    with pytest.raises(RuntimeError):
        bk._ler_destino(banco)


# ------------------------------------------------------------------ rollback dos auxiliares

def _destino_corrompido_com_tres_auxiliares(banco):
    banco.write_bytes(b"principal corrompido" * 30)
    conteudos = {}
    for sufixo in ("-wal", "-shm", "-journal"):
        conteudos[sufixo] = (b"aux" + sufixo.encode()) * 40
        banco.with_name(banco.name + sufixo).write_bytes(conteudos[sufixo])
    return conteudos


def test_falha_no_segundo_auxiliar_devolve_o_primeiro_ao_lugar(repo, banco, tmp_path, relogio, monkeypatch):
    m0 = _preparar(repo, tmp_path, relogio)
    conteudos = _destino_corrompido_com_tres_auxiliares(banco)
    original = bk.os.replace

    def replace(origem, alvo, *a, **kw):
        if Path(origem).name == banco.name + "-shm":                                # o 2o a ser movido
            raise PermissionError(32, "auxiliar preso (simulado)")
        return original(origem, alvo, *a, **kw)

    monkeypatch.setattr(bk.os, "replace", replace)
    with pytest.raises(bk.DestinoEmUso):
        bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    for sufixo, conteudo in conteudos.items():                                      # nenhum auxiliar se perdeu ou sumiu
        assert banco.with_name(banco.name + sufixo).read_bytes() == conteudo
    assert not [p for p in _copias(banco) if p.name.endswith(("-wal", "-shm", "-journal"))]
    assert _sobras_do_candidato(banco) == []


def test_reversao_que_falha_nao_e_escondida_e_os_auxiliares_ficam_preservados(repo, banco, tmp_path, relogio,
                                                                               monkeypatch):
    m0 = _preparar(repo, tmp_path, relogio)
    conteudos = _destino_corrompido_com_tres_auxiliares(banco)
    original = bk.os.replace

    def replace(origem, alvo, *a, **kw):
        if Path(alvo) == banco and Path(origem).name.endswith(".restauracao.tmp"):
            raise PermissionError(32, "banco preso (simulado)")
        if Path(origem).parent.name == "anteriores" and Path(alvo).parent != Path(origem).parent:
            raise PermissionError(5, "nao deixa devolver (simulado)")                # a reversao falha
        return original(origem, alvo, *a, **kw)

    monkeypatch.setattr(bk.os, "replace", replace)
    monkeypatch.setattr(bk, "_ESPERA_SUBSTITUICAO_S", 0.0)
    with pytest.raises(bk.AuxiliaresNaoRestaurados) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert isinstance(exc.value.__cause__, bk.DestinoEmUso)                         # a causa original continua visivel
    assert len(exc.value.preservados) == 3
    assert all(n.endswith(("-wal", "-shm", "-journal")) for n in exc.value.preservados)
    guardados = {p.name.split(banco.name)[1]: p.read_bytes() for p in _copias(banco) if p.name.endswith(tuple(conteudos))}
    assert guardados == conteudos                                                   # nada apagado: esta em anteriores/
    assert banco.read_bytes() == b"principal corrompido" * 30                       # o banco original segue no lugar


def test_reversao_incompleta_dentro_da_preservacao_tambem_e_informada(repo, banco, tmp_path, relogio, monkeypatch):
    m0 = _preparar(repo, tmp_path, relogio)
    _destino_corrompido_com_tres_auxiliares(banco)
    original = bk.os.replace

    def replace(origem, alvo, *a, **kw):
        if Path(origem).name == banco.name + "-shm":
            raise PermissionError(32, "auxiliar preso (simulado)")                  # falha no 2o movimento
        if Path(origem).parent.name == "anteriores" and Path(alvo).parent != Path(origem).parent:
            raise PermissionError(5, "nao deixa devolver (simulado)")                # e a devolucao do 1o tambem falha
        return original(origem, alvo, *a, **kw)

    monkeypatch.setattr(bk.os, "replace", replace)
    with pytest.raises(bk.AuxiliaresNaoRestaurados) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert [n.endswith("-wal") for n in exc.value.preservados] == [True]
    assert any(p.name.endswith("-wal") for p in _copias(banco))                     # o que nao voltou esta preservado


# ------------------------------------------------------------------ F1: leitura da assinatura do arquivo

def _open_que_falha(monkeypatch, destino, exc):
    """Só a abertura do ``destino`` falha; os outros arquivos (backup, manifesto) abrem normalmente."""
    import builtins

    def abrir(arquivo, *a, **kw):
        if Path(str(arquivo)) == destino:
            raise exc
        return builtins.open(arquivo, *a, **kw)

    monkeypatch.setattr(bk, "open", abrir, raising=False)


def test_arquivo_preso_na_leitura_da_assinatura_e_destino_em_uso(destino_sqlite, monkeypatch):
    _, banco = destino_sqlite
    original = PermissionError(32, "preso (simulado)")
    _open_que_falha(monkeypatch, banco, original)
    with pytest.raises(bk.DestinoEmUso) as exc:
        bk._consolidar_destino(banco)
    assert exc.value.__cause__ is original


@pytest.mark.parametrize("erro", [OSError(5, "io (simulado)"), FileNotFoundError(2, "sumiu (simulado)"),
                                  IsADirectoryError(21, "diretorio (simulado)")])
def test_outro_erro_de_arquivo_na_leitura_da_assinatura_e_recusado_nao_e_ilegivel(destino_sqlite, relogio, monkeypatch,
                                                                                  erro):
    m0, banco = destino_sqlite
    antes = banco.read_bytes()
    _open_que_falha(monkeypatch, banco, erro)
    with pytest.raises(bk.DestinoNaoVerificavel) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.__cause__ is erro and "simulado" not in str(exc.value)
    monkeypatch.undo()
    assert banco.read_bytes() == antes and _copias(banco) == [] and _sobras_do_candidato(banco) == []


class _LeituraComProblemas:
    """Conexão somente leitura cujo integrity_check DEVOLVE linhas de problema (sem levantar erro)."""

    def execute(self, sql, *a):
        assert "integrity_check" in sql
        return iter([("*** in database main *** Page 3: btreeInitPage() returns error code 11",), ("row 1 missing",)])

    def close(self):
        pass


def test_integrity_check_que_devolve_problemas_sem_erro_e_ilegivel_e_nunca_faz_checkpoint(destino_sqlite, monkeypatch):
    _, banco = destino_sqlite
    abertas = []

    def conectar(caminho, *a, **kw):
        abertas.append(str(caminho))
        if kw.get("uri"):
            return _LeituraComProblemas()
        raise AssertionError("abriu conexao de escrita (checkpoint) num banco reprovado na integridade")

    monkeypatch.setattr(bk.sqlite3, "connect", conectar)
    assert bk._consolidar_destino(banco) is False
    assert len(abertas) == 1 and "mode=ro" in abertas[0]
