"""M1: configuração única e imutável da data de início da operação."""
from datetime import date, datetime
import sqlite3

import pytest

from casa_v2.aplicacao.configuracao import InicioOperacaoAusente, ServicoConfiguracaoOperacao
from casa_v2.dominio import domain
from casa_v2.persistencia.backup import criar_backup, restaurar_backup
from casa_v2.persistencia.repositorio import (
    CadeiaInvalida,
    HistoriaPendente,
    IdempotenciaConflito,
    RepositorioError,
    RepositorioSqlite,
    TIPO_INICIO_OPERACAO,
)
from tests.conftest import op
from tests.test_historia_recuperacao import _banco_pendente, _liberar

HOJE = date(2026, 11, 30)


def _repo_sem_corte(tmp_path, relogio, nome="v2.sqlite"):
    return RepositorioSqlite.criar(tmp_path / nome, data_corte=None, relogio=relogio)


def test_configuracao_ausente_identificada_explicitamente(tmp_path, relogio):
    with _repo_sem_corte(tmp_path, relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        assert svc.obter_inicio_operacao() is None
        with pytest.raises(InicioOperacaoAusente, match="nao configurada"):
            svc.exigir_inicio_operacao()


def test_configuracao_valida_replay_conflito_e_segunda_configuracao_recusada(tmp_path, relogio):
    with _repo_sem_corte(tmp_path, relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        res = svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 11, 15))
        assert res.replay is False
        assert res.revisao == 1
        assert res.dados == {"data_inicio_operacao": "2026-11-15"}

        lido = svc.exigir_inicio_operacao()
        assert lido.data == date(2026, 11, 15)
        assert lido.operation_id == op(1)
        assert lido.revisao == 1
        assert r.carregar().ledger.data_corte is None
        assert r.verificar_integridade()["integrity_check"] == ["ok"]

        # Replay idempotente pelo mesmo operation_id e mesmo pedido
        replay = svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 11, 15))
        assert replay.replay is True and replay.revisao == 1

        # Mesmo operation_id com outro pedido -> IdempotenciaConflito
        with pytest.raises(IdempotenciaConflito):
            svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 11, 10))

        # Segunda configuração com outro operation_id -> recusada sem alterar o estado
        with pytest.raises(domain.ValidationError, match="ja configurada"):
            svc.configurar_inicio_operacao(operation_id=op(2), data_inicio=date(2026, 11, 16))
        assert svc.exigir_inicio_operacao().data == date(2026, 11, 15)
        assert r.carregar().revisao == 1


def test_data_futura_e_tipos_invalidos_recusados(tmp_path, relogio):
    with _repo_sem_corte(tmp_path, relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        with pytest.raises(domain.ValidationError, match="data futura"):
            svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 12, 1))
        with pytest.raises(domain.ValidationError, match="date obrigatorio"):
            svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=datetime(2026, 11, 15))
        with pytest.raises(domain.ValidationError, match="relogio"):
            ServicoConfiguracaoOperacao(r, hoje=lambda: datetime(2026, 11, 30)).configurar_inicio_operacao(
                operation_id=op(1), data_inicio=date(2026, 11, 15),
            )
        assert svc.obter_inicio_operacao() is None
        assert r.carregar().revisao == 0


def test_bloqueio_durante_historia_pendente(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        with pytest.raises(HistoriaPendente):
            svc.configurar_inicio_operacao(operation_id=op(301), data_inicio=date(2026, 1, 1))
        _liberar(r)
        # o banco desta fixture tem corte em 01/01/2026: o início não pode ser posterior a ele (M3.5-A)
        res = svc.configurar_inicio_operacao(operation_id=op(301), data_inicio=date(2026, 1, 1))
        assert res.replay is False
        assert svc.exigir_inicio_operacao().data == date(2026, 1, 1)


def test_configurar_inicio_nao_pode_alterar_ledger(tmp_path, relogio):
    with _repo_sem_corte(tmp_path, relogio) as r:
        with pytest.raises(RepositorioError, match="nao pode alterar o Ledger"):
            r.executar(
                operation_id=op(1),
                tipo=TIPO_INICIO_OPERACAO,
                request_hash="a" * 64,
                transformar=lambda led: (
                    domain.Ledger(
                        data_corte=led.data_corte,
                        fornecedores=(domain.Fornecedor(op(9), "X"),),
                    ),
                    {"data_inicio_operacao": "2026-11-15"},
                ),
            )


def test_detecta_inconsistencia_entre_resultado_hash_e_auditoria(tmp_path, relogio):
    caminho = tmp_path / "adulterado.sqlite"
    with RepositorioSqlite.criar(caminho, data_corte=None, relogio=relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 11, 15))

    # Caso 1: resultado em operacao_registrada alterado (triggers removidos simulando adulteração externa)
    con = sqlite3.connect(caminho)
    con.execute("DROP TRIGGER op_reg_sem_update")
    con.execute(
        "UPDATE operacao_registrada SET resultado = ? WHERE tipo = ?",
        ('{"data_inicio_operacao":"2026-11-01"}', TIPO_INICIO_OPERACAO),
    )
    con.commit()
    con.close()
    with RepositorioSqlite.abrir(caminho, relogio=relogio) as r:
        with pytest.raises(CadeiaInvalida, match="request_hash diverge"):
            ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).obter_inicio_operacao()

    # Caso 2: divergência entre operacao_registrada e auditoria (duas linhas simuladas)
    caminho2 = tmp_path / "duplicado.sqlite"
    with RepositorioSqlite.criar(caminho2, data_corte=None, relogio=relogio) as r:
        ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(1), data_inicio=date(2026, 11, 15),
        )
    con2 = sqlite3.connect(caminho2)
    con2.execute("DROP TRIGGER op_reg_sem_update")
    con2.execute(
        "UPDATE operacao_registrada SET operation_id = ? WHERE tipo = ?",
        (op(99), TIPO_INICIO_OPERACAO),
    )
    con2.commit()
    con2.close()
    with RepositorioSqlite.abrir(caminho2, relogio=relogio) as r:
        with pytest.raises(CadeiaInvalida, match="divergencia"):
            ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).obter_inicio_operacao()


def test_backup_e_restore_preservam_inicio_operacao(tmp_path, relogio):
    origem = tmp_path / "origem.sqlite"
    with RepositorioSqlite.criar(origem, data_corte=None, relogio=relogio) as r:
        ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(1), data_inicio=date(2026, 11, 17),
        )
        manifesto = criar_backup(r, tmp_path / "backups", relogio=relogio)

    destino = tmp_path / "restaurado" / "v2.sqlite"
    destino.parent.mkdir()
    restaurar_backup(manifesto, destino, autorizado=True, relogio=relogio)

    with RepositorioSqlite.abrir(destino, relogio=relogio) as r_dest:
        svc_dest = ServicoConfiguracaoOperacao(r_dest, hoje=lambda: HOJE)
        assert svc_dest.exigir_inicio_operacao().data == date(2026, 11, 17)
        assert r_dest.verificar_integridade()["integrity_check"] == ["ok"]


# ------------------------------------------------------------------------------------------------ M3.5-A: início x data de corte
def _marcas_banco(r):
    e = r.carregar()
    con = r._con
    return (e.revisao, e.cabeca, con.execute("SELECT COUNT(*) FROM operacao_registrada").fetchone()[0],
            con.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0])


def test_com_corte_inicio_posterior_ao_corte_e_recusado_sem_rastro_e_sem_consumir_o_operation_id(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "v2.sqlite", data_corte=date(2026, 9, 1), relogio=relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        antes = _marcas_banco(r)
        with pytest.raises(domain.ValidationError, match="posterior ao corte"):
            svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 9, 2))
        assert _marcas_banco(r) == antes and svc.obter_inicio_operacao() is None
        # a recusa não consumiu o operation_id: o mesmo id vale para um pedido válido
        res = svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=date(2026, 9, 1))
        assert res.replay is False and svc.exigir_inicio_operacao().data == date(2026, 9, 1)


@pytest.mark.parametrize("inicio", [date(2026, 9, 1), date(2026, 8, 15)])
def test_com_corte_inicio_no_corte_ou_antes_e_aceito_com_replay_idempotente(tmp_path, relogio, inicio):
    with RepositorioSqlite.criar(tmp_path / "v2.sqlite", data_corte=date(2026, 9, 1), relogio=relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        primeiro = svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=inicio)
        depois = _marcas_banco(r)
        again = svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=inicio)
        assert primeiro.replay is False and again.replay is True and _marcas_banco(r) == depois
        assert r.carregar().ledger.data_corte == date(2026, 9, 1)            # o corte não foi tocado
        assert r.verificar_integridade()["integrity_check"] == ["ok"]


def test_sem_corte_inicio_continua_livre_ate_hoje(tmp_path, relogio):
    with _repo_sem_corte(tmp_path, relogio) as r:
        svc = ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE)
        assert svc.configurar_inicio_operacao(operation_id=op(1), data_inicio=HOJE).replay is False
