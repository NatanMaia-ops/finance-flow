"""DEV-01B0.1: identidade do estado depois de restaurações (revisão + cabeça, geração monotônica, nomes de backup).

Só dados sintéticos, em diretórios temporários. Não cobre história indeterminada, ids descartados nem a troca física
do arquivo (B0.2 e B0.3).
"""
import json
import shutil
import sqlite3

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.dominio import domain
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import RepositorioError, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.conftest import op, semear


def _instantaneo(repo):
    e = repo.carregar()
    return e.revisao, e.cabeca, digest_ledger(e.ledger)


def _geracoes(estado):
    return estado.geracao, estado.revisao, estado.cabeca


def _backup_de(banco, pasta, relogio):
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        return bk.criar_backup(r, pasta, relogio=relogio)


# ------------------------------------------------------------------ geração monotônica

def test_restaurar_o_mesmo_backup_duas_vezes_nao_repete_a_geracao(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Ramo A")
    repo.fechar()
    e1 = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(3), nome="Ramo B")
    e2 = bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert e1.cabeca != e2.cabeca                       # historias diferentes...
    assert e2.geracao > e1.geracao                      # ...e a geracao nao se repete nem regride


def test_geracao_nao_regride_ao_restaurar_backup_antigo_sobre_destino_de_geracao_maior(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    a = bk.restaurar_backup(m_g1, banco, relogio=relogio)                    # mesmo estado: g2
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)
    b = bk.restaurar_backup(m_g2, banco, relogio=relogio)                    # mesmo estado: g3
    assert (a.geracao, b.geracao) == (2, 3)
    c = bk.restaurar_backup(m_g1, banco, autorizado=True, relogio=relogio)   # backup g1 sobre destino g3
    assert c.geracao == b.geracao + 1


def test_banco_trocado_com_testemunha_antiga_e_reconhecido_mesmo_com_geracao_do_backup_menor(repo, banco, tmp_path,
                                                                                            relogio):
    """Queda entre a troca do arquivo e a gravação da testemunha: o banco novo precisa ser reconhecido."""
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m_g1, banco, relogio=relogio)
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)
    bk.restaurar_backup(m_g2, banco, relogio=relogio)
    marco_antigo = testemunha.caminho_de(banco).read_bytes()                 # testemunha do destino g3
    bk.restaurar_backup(m_g1, banco, autorizado=True, relogio=relogio)       # g1 sobre g3
    testemunha.caminho_de(banco).write_bytes(marco_antigo)                   # simula a queda antes da testemunha nova
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:               # reconhece a restauracao registrada
        assert r.verificar_integridade()["integrity_check"] == ["ok"]
        atual = r.carregar()
    assert testemunha.ler(banco).triplo == (atual.geracao, atual.revisao, atual.cabeca)   # e regrava a testemunha


def test_geracao_vem_do_destino_quando_nao_ha_testemunha(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m_g1, banco, relogio=relogio)
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)
    bk.restaurar_backup(m_g2, banco, relogio=relogio)                        # destino legivel na geracao 3
    testemunha.caminho_de(banco).unlink()                                    # sem testemunha: so o destino sabe
    novo = bk.restaurar_backup(m_g1, banco, autorizado=True, relogio=relogio)
    assert novo.geracao == 4


def test_proxima_geracao_ignora_o_que_nao_e_confiavel():
    assert bk._proxima_geracao(1, None, None) == 2
    assert bk._proxima_geracao(2, 5, 3) == 6
    assert bk._proxima_geracao(2, True, False) == 3                          # booleano nao e geracao
    assert bk._proxima_geracao(2, -7, 0, "9", 4.0, 2 ** 31) == 3             # negativo, zero, texto, float e absurdo
    assert bk._proxima_geracao(2, 2 ** 31 - 1) == 2 ** 31                     # o limite ainda vale
    with pytest.raises(RepositorioError):
        bk._proxima_geracao(None, True, -1)


def test_geracao_vem_da_testemunha_quando_o_banco_de_destino_sumiu(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m_g1, banco, relogio=relogio)
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)
    bk.restaurar_backup(m_g2, banco, relogio=relogio)                        # destino e testemunha em g3
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)       # banco perdido; a testemunha ficou
    assert testemunha.ler(banco).geracao == 3
    novo = bk.restaurar_backup(m_g1, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert novo.geracao == 4


def test_geracao_vem_da_testemunha_quando_o_destino_nao_e_um_banco_v2(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m_g1, banco, relogio=relogio)
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)
    bk.restaurar_backup(m_g2, banco, relogio=relogio)                        # testemunha em g3
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)
    con = sqlite3.connect(banco)                                             # SQLite valido, mas sem esquema da V2
    con.execute("CREATE TABLE intruso (a)")
    con.commit()
    con.close()
    novo = bk.restaurar_backup(m_g1, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert novo.geracao == 4                                                 # o destino ilegivel nao conta; a testemunha sim


def test_sem_testemunha_e_com_destino_nao_v2_a_geracao_vem_so_do_backup(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)
    testemunha.caminho_de(banco).unlink()
    con = sqlite3.connect(banco)
    con.execute("CREATE TABLE intruso (a)")
    con.commit()
    con.close()
    novo = bk.restaurar_backup(m_g1, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert novo.geracao == 2                                                 # nada confiavel alem do backup (g1) + 1


def test_backup_de_geracao_maior_que_a_do_destino_soma_um_a_geracao_do_backup(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_g1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m_g1, banco, relogio=relogio)
    m_g2 = _backup_de(banco, tmp_path / "bk", relogio)                       # backup na geracao 2
    with RepositorioSqlite.criar(tmp_path / "pequeno.sqlite", data_corte=g.CORTE, relogio=relogio) as destino:
        ServicoFuncionarios(destino).cadastrar_funcionario(operation_id=op(2), nome="Outro")
    novo = bk.restaurar_backup(m_g2, tmp_path / "pequeno.sqlite", autorizado=True, relogio=relogio)
    assert novo.geracao == 3                                                 # destino e testemunha em g1; backup em g2


# ------------------------------------------------------------------ nomes de backup

def test_backups_de_estados_divergentes_com_o_mesmo_par_nao_colidem(tmp_path, relogio):
    inst = "11111111-1111-4111-8111-111111111111"
    pasta = tmp_path / "bk"
    nomes = []
    for i, nome in enumerate(("A", "B")):
        r = RepositorioSqlite.criar(tmp_path / f"clone{i}.sqlite", data_corte=g.CORTE, installation_id=inst,
                                    relogio=relogio)
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(i + 1), nome=f"Func {nome}")
        e = r.carregar()
        assert (e.geracao, e.revisao) == (1, 1)                              # o mesmo par nas duas linhagens
        nomes.append(bk.criar_backup(r, pasta, relogio=relogio))
        r.fechar()
    assert nomes[0] != nomes[1]
    infos = [bk.verificar_backup(m) for m in nomes]                          # os dois existem e verificam
    assert infos[0].cabeca != infos[1].cabeca


def test_nome_do_backup_inclui_prefixo_da_cabeca(repo, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    info = bk.verificar_backup(m)
    assert info.arquivo == f"backup-g{info.geracao:03d}-r{info.revisao:08d}-{info.cabeca[:12]}.sqlite"


def test_backup_do_mesmo_estado_continua_sem_sobrescrever(repo, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    with pytest.raises(RepositorioError):
        bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)


def test_backup_no_formato_antigo_continua_verificavel_e_restauravel(repo, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    novo = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    info = bk.verificar_backup(novo)
    legado = f"backup-g{info.geracao:03d}-r{info.revisao:08d}.sqlite"        # formato anterior ao B0.1, sem a cabeca
    pasta = tmp_path / "legado"
    pasta.mkdir()
    shutil.copyfile(novo.with_name(info.arquivo), pasta / legado)
    manifesto = pasta / legado.replace(".sqlite", ".json")
    bk._gravar_manifesto(manifesto, bk.Manifesto(**{**info.__dict__, "arquivo": legado}))
    assert bk.verificar_backup(manifesto).arquivo == legado
    restaurado = bk.restaurar_backup(manifesto, tmp_path / "destino.sqlite", relogio=relogio)
    assert restaurado.revisao == info.revisao + 1


# ------------------------------------------------------------------ precondição: revisão + cabeça (repositório)

def _executar(repo, n, **precondicao):
    return repo.executar(operation_id=op(n), tipo="x", request_hash="a" * 64, transformar=lambda l: (l, {}),
                         **precondicao)


def test_precondicao_correta_executa_e_a_cabeca_atual_vem_do_estado(repo):
    semear(repo, g.base())
    e = repo.carregar()
    r = _executar(repo, 9, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    assert not r.replay and r.revisao == e.revisao + 1


@pytest.mark.parametrize("campo", ["revisao", "cabeca"])
def test_precondicao_com_um_dos_valores_velhos_e_recusada_sem_escrever(repo, campo):
    semear(repo, g.base())
    e = repo.carregar()
    rev, cab = e.revisao, e.cabeca
    if campo == "revisao":
        rev -= 1
    else:
        cab = "b" * 64
    antes = _instantaneo(repo)
    with pytest.raises(RevisaoDesatualizada):
        _executar(repo, 9, esperado_revisao=rev, esperado_cabeca=cab)
    assert _instantaneo(repo) == antes
    assert not _executar(repo, 9, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca).replay   # id nao consumido


@pytest.mark.parametrize("rev, cab", [(0, None), (None, "a" * 64)])
def test_precondicao_incompleta_e_recusada_sem_escrever(repo, rev, cab):
    semear(repo, g.base())
    antes = _instantaneo(repo)
    with pytest.raises(RepositorioError) as exc:
        _executar(repo, 9, esperado_revisao=rev, esperado_cabeca=cab)
    assert type(exc.value) is RepositorioError              # recusa de formato, nao 'previa velha'
    assert _instantaneo(repo) == antes


@pytest.mark.parametrize("cabeca", ["", "abc", "A" * 64, "g" * 64, "a" * 63, "a" * 65, 5, b"a" * 64, 1.5])
def test_cabeca_esperada_malformada_e_recusada_sem_escrever(repo, cabeca):
    semear(repo, g.base())
    rev = repo.carregar().revisao
    antes = _instantaneo(repo)
    with pytest.raises(RepositorioError) as exc:
        _executar(repo, 9, esperado_revisao=rev, esperado_cabeca=cabeca)
    assert type(exc.value) is RepositorioError              # recusa de formato, nao 'previa velha'
    assert _instantaneo(repo) == antes


@pytest.mark.parametrize("revisao", [-1, True, False, "1", 1.0])
def test_revisao_esperada_malformada_e_recusada_sem_escrever(repo, revisao):
    semear(repo, g.base())
    cab = repo.carregar().cabeca
    antes = _instantaneo(repo)
    with pytest.raises(RepositorioError) as exc:
        _executar(repo, 9, esperado_revisao=revisao, esperado_cabeca=cab)
    assert type(exc.value) is RepositorioError              # recusa de formato, nao 'previa velha'
    assert _instantaneo(repo) == antes


def test_replay_de_operacao_ja_confirmada_ignora_a_precondicao_velha(repo):
    semear(repo, g.base())
    e = repo.carregar()
    a = _executar(repo, 9, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    b = _executar(repo, 9, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)       # velha: a cadeia ja avancou
    assert b.replay and b.revisao == a.revisao


# ------------------------------------------------------------------ precondição: Funcionários

@pytest.fixture
def svc(repo):
    return ServicoFuncionarios(repo)


def test_lista_expoe_a_cabeca_do_mesmo_instantaneo(svc, repo):
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    lista = svc.listar_funcionarios()
    e = repo.carregar()
    assert (lista.revisao, lista.cabeca) == (e.revisao, e.cabeca)


@pytest.mark.parametrize("cabeca", [None, "", "abc", "A" * 64, 5, b"a" * 64])
def test_funcionarios_recusam_cabeca_esperada_invalida_sem_escrever(svc, repo, cabeca):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    antes = _instantaneo(repo)
    with pytest.raises(domain.ValidationError):
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Bia", esperado_revisao=rev,
                                 esperado_cabeca=cabeca)
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False, esperado_revisao=rev,
                                         esperado_cabeca=cabeca)
    assert _instantaneo(repo) == antes


def test_previa_com_revisao_certa_e_cabeca_errada_e_recusada(svc, repo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    lista = svc.listar_funcionarios()
    antes = _instantaneo(repo)
    with pytest.raises(RevisaoDesatualizada):
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Bia", esperado_revisao=lista.revisao,
                                 esperado_cabeca="c" * 64)
    assert _instantaneo(repo) == antes


def test_previa_anterior_a_restauracao_e_recusada_mesmo_com_a_revisao_coincidente(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Original").dados["funcionario_id"]
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    lista = svc.listar_funcionarios()
    svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Velho", esperado_revisao=lista.revisao,
                             esperado_cabeca=lista.cabeca)
    vista = svc.listar_funcionarios()                                        # a previa que a pessoa viu antes de restaurar
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s2 = ServicoFuncionarios(r)
        atual = s2.listar_funcionarios()
        assert atual.revisao == vista.revisao                                # a revisao coincide...
        assert [f.nome for f in atual.funcionarios] == ["Original"]          # ...mas o estado e outro
        assert atual.cabeca != vista.cabeca
        antes = _instantaneo(r)
        with pytest.raises(RevisaoDesatualizada):
            s2.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Novo",
                                    esperado_revisao=vista.revisao, esperado_cabeca=vista.cabeca)
        with pytest.raises(RevisaoDesatualizada):
            s2.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=fid, ativo=False,
                                            esperado_revisao=vista.revisao, esperado_cabeca=vista.cabeca)
        assert _instantaneo(r) == antes                                      # nada gravado, ids nao consumidos
        s2.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Novo",
                                esperado_revisao=atual.revisao, esperado_cabeca=atual.cabeca)
        assert [f.nome for f in s2.listar_funcionarios().funcionarios] == ["Novo"]


def test_o_evento_de_restauracao_continua_registrando_o_estado_descartado(repo, banco, tmp_path, relogio):
    """Garantia de compatibilidade: o B0.1 não muda o conteúdo que a testemunha usa para reconhecer a restauração."""
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Depois")
    descartada = repo.carregar()
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        det = json.loads(r._con.execute("SELECT detalhe FROM auditoria WHERE tipo='restauracao'").fetchone()[0])
    assert det["descartado"]["cabeca"] == descartada.cabeca and det["descartado"]["revisao"] == descartada.revisao
