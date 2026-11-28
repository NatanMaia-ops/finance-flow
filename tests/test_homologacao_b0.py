"""DEV-01B0, homologação integrada: os três incrementos (identidade do estado, restauração SQLite, histórico e bloqueio)
numa linha do tempo única. Reaproveita os auxiliares de tests/test_historia_recuperacao.py; só dados sintéticos.

Cobre as lacunas deixadas pelos testes por incremento: o encadeamento dos fluxos, o conhecimento histórico depois de
restaurações sucessivas com liberação no meio, a consistência do Ledger com o backup restaurado e a integridade da cadeia
em cada passo; e um backup que já contém um evento de restauração anterior ao B0.3.
"""
import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.recuperacao import ServicoRecuperacao
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.repositorio import HistoriaPendente, OperacaoDescartada, RepositorioSqlite, RevisaoDesatualizada
from tests.apoio import gerador as g
from tests.apoio.previa import previa
from tests.conftest import op, semear
from tests.test_historia_recuperacao import LIXO, _evento_legado, _liberar, _obrigacao


def _integro(repo):
    rel = repo.verificar_integridade()
    assert rel["integrity_check"] == ["ok"] and rel["foreign_key_violacoes"] == 0
    assert rel["elos"] == rel["revisao"] + 1                                          # um elo por revisão, sem buraco
    return rel


def test_fluxo_integrado_do_b0_da_historia_indeterminada_ate_as_restauracoes_sucessivas(repo, banco, tmp_path, relogio):
    # ---- 1. historia financeira e cadastral; um backup no meio
    semear(repo, g.base())
    _obrigacao(repo, 10)
    svc = ServicoFuncionarios(repo)
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Base").dados["funcionario_id"]
    m_antigo = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    antigo = bk.verificar_backup(m_antigo)
    _obrigacao(repo, 11)                                                              # confirmadas depois do backup
    svc.cadastrar_funcionario(operation_id=op(2), nome="Depois")
    previa_velha = previa(svc)                                                        # o que a pessoa viu antes da perda
    repo.fechar()

    # ---- 2. destino corrompido: so com o aceite especifico; a recusa nao toca em nada
    banco.write_bytes(LIXO)
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita):
        bk.restaurar_backup(m_antigo, banco, autorizado=True, relogio=relogio)
    assert banco.read_bytes() == LIXO
    est1 = bk.restaurar_backup(m_antigo, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert digest_ledger(est1.ledger) == antigo.digest_ledger                         # o Ledger e o do backup

    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        _integro(r)
        s = ServicoRecuperacao(r).situacao()
        assert s.pendente is True and [m for _, m in s.incertezas] == ["destino_ilegivel"]
        svc_r = ServicoFuncionarios(r)
        with pytest.raises(RevisaoDesatualizada):                                      # a previa antiga nao autoriza nada
            svc_r.renomear_funcionario(operation_id=op(60), funcionario_id=fid, nome="Renomeado", **previa_velha)
        antes = r.carregar()
        with pytest.raises(HistoriaPendente):                                          # financeiro bloqueado
            _obrigacao(r, 20)
        svc_r.cadastrar_funcionario(operation_id=op(3), nome="Cadastro durante a pendencia")   # cadastro permitido
        assert _obrigacao(r, 10).replay                                                # replay permitido
        assert r.carregar().revisao == antes.revisao + 1                               # so o cadastro escreveu
        _liberar(r)                                                                    # liberacao auditada
        assert not _obrigacao(r, 21).replay                                            # financeiro permitido de novo
        bk.criar_backup(r, tmp_path / "bk2", relogio=relogio)
        assert not _obrigacao(r, 22).replay
        svc_r.cadastrar_funcionario(operation_id=op(4), nome="Mais um")
        _integro(r)
    posterior = tmp_path / "bk2"
    m_pos = next(posterior.glob("*.json"))
    pos = bk.verificar_backup(m_pos)

    # ---- 3. segunda restauracao do backup antigo, agora sobre um destino legivel: o conhecimento e preservado
    est2 = bk.restaurar_backup(m_antigo, banco, autorizado=True, relogio=relogio)
    assert digest_ledger(est2.ledger) == antigo.digest_ledger
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        _integro(r)
        s = ServicoRecuperacao(r).situacao()
        assert s.pendente is False                                                     # a liberacao vale para este destino
        assert [m for _, m in s.incertezas] == ["destino_ilegivel"]                    # a incerteza da 1a nao se perde
        for n in (21, 22, 3, 4):
            with pytest.raises(OperacaoDescartada):
                if n in (21, 22):
                    _obrigacao(r, n)
                else:
                    ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(n), nome="Reuso indevido")
        assert _obrigacao(r, 10).replay                                                # o que o backup tem e replay

    # ---- 4. terceira: um backup mais novo reinstala parte das operacoes; o replay vence, o resto continua descartado
    est3 = bk.restaurar_backup(m_pos, banco, autorizado=True, relogio=relogio)
    assert digest_ledger(est3.ledger) == pos.digest_ledger
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        rel = _integro(r)
        s = ServicoRecuperacao(r).situacao()
        assert s.pendente is False and [m for _, m in s.incertezas] == ["destino_ilegivel"]
        antes = r.carregar().revisao
        assert _obrigacao(r, 21).replay                                                # voltou pelo backup: replay
        with pytest.raises(OperacaoDescartada):                                        # nao voltou: segue descartada
            _obrigacao(r, 22)
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(4), nome="Mais um")
        assert r.carregar().revisao == antes                                           # nenhuma recusa escreveu
        assert rel["revisao"] == antes
        assert not _obrigacao(r, 23).replay                                            # e o financeiro segue funcionando


def test_backup_que_ja_contem_evento_de_restauracao_anterior_ao_b0_3_verifica_restaura_e_exige_liberacao(
        repo, banco, tmp_path, relogio):
    semear(repo, g.base())
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _evento_legado(repo)                                                              # formato anterior ao B0.3
    m = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    info = bk.verificar_backup(m)                                                     # continua verificavel
    repo.fechar()
    novo = tmp_path / "novo" / "v2.sqlite"
    novo.parent.mkdir()
    estado = bk.restaurar_backup(m, novo, relogio=relogio)                            # instalacao nova: sem aceite
    assert digest_ledger(estado.ledger) == info.digest_ledger
    with RepositorioSqlite.abrir(novo, relogio=relogio) as r:
        _integro(r)
        s = ServicoRecuperacao(r).situacao()
        assert s.pendente is True and "evento_legado" in [m_ for _, m_ in s.incertezas]
        with pytest.raises(HistoriaPendente):                                          # conservador: historia desconhecida
            _obrigacao(r, 20)
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Cadastro permitido")
        _liberar(r)
        assert not _obrigacao(r, 20).replay
        assert "evento_legado" in [m_ for _, m_ in ServicoRecuperacao(r).situacao().incertezas]   # incerteza permanece
        _integro(r)


def test_restaurar_backup_limpo_antes_da_liberacao_mantem_a_pendencia_e_a_liberacao_depois_funciona(repo, banco, tmp_path,
                                                                                                    relogio):
    semear(repo, g.base())
    _obrigacao(repo, 10)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m_limpo = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)                 # backup sem nenhuma pendencia
    _obrigacao(repo, 11)
    repo.fechar()
    banco.write_bytes(LIXO)
    bk.restaurar_backup(m_limpo, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    # o destino agora esta pendente; restaurar de novo o MESMO backup limpo (destino legivel: sem novo aceite)
    bk.restaurar_backup(m_limpo, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s = ServicoRecuperacao(r).situacao()
        assert s.pendente is True and [m for _, m in s.incertezas] == ["destino_ilegivel"]   # um backup limpo nao apaga
        with pytest.raises(HistoriaPendente):
            _obrigacao(r, 30)
        _liberar(r)
        assert not _obrigacao(r, 30).replay
        _integro(r)
