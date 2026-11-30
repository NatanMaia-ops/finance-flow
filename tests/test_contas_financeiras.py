"""M1: abertura auditável e manutenção cadastral de contas financeiras."""
from datetime import date

import pytest

from casa_v2.aplicacao.configuracao import InicioOperacaoAusente, ServicoConfiguracaoOperacao
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.contas_financeiras import PreviaAberturaConta, ServicoContasFinanceiras
from casa_v2.dominio import domain
from casa_v2.persistencia.repositorio import (
    HistoriaPendente,
    IdempotenciaConflito,
    RepositorioSqlite,
    RevisaoDesatualizada,
)
from tests.conftest import op
from tests.test_historia_recuperacao import _banco_pendente, _liberar

INICIO = date(2026, 11, 10)
HOJE = date(2026, 11, 30)


def _abrir_base(tmp_path, relogio, *, configurar=True):
    r = RepositorioSqlite.criar(tmp_path / "contas.sqlite", data_corte=None, relogio=relogio)
    if configurar:
        ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(0), data_inicio=INICIO,
        )
    return r


def test_abertura_caixa_banco_multiplas_contas_saldo_zero_e_consulta_posicao(tmp_path, relogio):
    with _abrir_base(tmp_path, relogio) as r:
        svc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)

        # Caixa com saldo inicial zero na própria data de início
        p1 = svc.previa_abertura_conta(
            nome="Caixa Balcão", tipo="caixa", saldo_abertura_centavos=0, data_abertura=INICIO,
        )
        r1 = svc.abrir_conta(operation_id=op(1), previa=p1)
        assert not r1.replay

        # Banco aberto posteriormente com saldo inicial positivo
        p2 = svc.previa_abertura_conta(
            nome="Banco Cooperativa", tipo="Banco", saldo_abertura_centavos=250_000,
            data_abertura=date(2026, 11, 20),
        )
        r2 = svc.abrir_conta(operation_id=op(2), previa=p2)
        assert not r2.replay

        # Terceira conta também na data de início
        p3 = svc.previa_abertura_conta(
            nome="Cofre Interno", tipo="caixa", saldo_abertura_centavos=50_000, data_abertura=INICIO,
        )
        svc.abrir_conta(operation_id=op(3), previa=p3)

        contas = svc.listar_contas().itens
        assert [(c.nome, c.tipo, c.saldo_abertura_centavos, c.data_abertura) for c in contas] == [
            ("Caixa Balcão", "caixa", 0, INICIO),
            ("Banco Cooperativa", "banco", 250_000, date(2026, 11, 20)),
            ("Cofre Interno", "caixa", 50_000, INICIO),
        ]

        # Posição financeira em 15/11 vê só as duas primeiras; em 30/11 vê todas
        cons = ServicoConsultasFinanceiras(r, hoje=lambda: HOJE)
        pos_15 = cons.posicao_financeira(referencia=date(2026, 11, 15))
        assert [c.nome for c in pos_15.contas] == ["Caixa Balcão", "Cofre Interno"]
        assert pos_15.saldo_real_consolidado_centavos == 50_000

        pos_30 = cons.posicao_financeira(referencia=HOJE)
        assert len(pos_30.contas) == 3
        assert pos_30.saldo_real_consolidado_centavos == 300_000

        # Auditoria e integridade
        aud = r._con.execute(
            "SELECT tipo, operation_id FROM auditoria WHERE tipo = 'abrir_conta_financeira' ORDER BY seq",
        ).fetchall()
        assert len(aud) == 3
        assert r.verificar_integridade()["integrity_check"] == ["ok"]


def test_recusas_na_abertura_de_conta(tmp_path, relogio):
    with _abrir_base(tmp_path, relogio, configurar=False) as r:
        svc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        with pytest.raises(InicioOperacaoAusente):
            svc.previa_abertura_conta(
                nome="Caixa", tipo="caixa", saldo_abertura_centavos=0, data_abertura=INICIO,
            )

    with RepositorioSqlite.criar(tmp_path / "c2.sqlite", data_corte=None, relogio=relogio) as r2:
        ServicoConfiguracaoOperacao(r2, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(0), data_inicio=INICIO,
        )
        svc = ServicoContasFinanceiras(r2, hoje=lambda: HOJE)

        with pytest.raises(domain.ValidationError, match="nao negativo"):
            svc.previa_abertura_conta(nome="Caixa", tipo="caixa", saldo_abertura_centavos=-1, data_abertura=INICIO)
        with pytest.raises(domain.ValidationError, match="nao negativo"):
            svc.previa_abertura_conta(nome="Caixa", tipo="caixa", saldo_abertura_centavos=True, data_abertura=INICIO)
        with pytest.raises(domain.ValidationError, match="anterior ao inicio"):
            svc.previa_abertura_conta(
                nome="Caixa", tipo="caixa", saldo_abertura_centavos=0, data_abertura=date(2026, 11, 9),
            )
        with pytest.raises(domain.ValidationError, match="data futura"):
            svc.previa_abertura_conta(
                nome="Caixa", tipo="caixa", saldo_abertura_centavos=0, data_abertura=date(2026, 12, 1),
            )
        with pytest.raises(domain.ValidationError, match="caixa ou banco"):
            svc.previa_abertura_conta(
                nome="Carteira", tipo="investimento", saldo_abertura_centavos=0, data_abertura=INICIO,
            )


def test_editar_nome_ativar_inativar_e_imutabilidade_do_saldo_inicial(tmp_path, relogio):
    with _abrir_base(tmp_path, relogio) as r:
        svc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        prev = svc.previa_abertura_conta(
            nome="Caixa 1", tipo="caixa", saldo_abertura_centavos=12_345, data_abertura=INICIO,
        )
        cid = svc.abrir_conta(operation_id=op(1), previa=prev).dados["conta_id"]

        # Replay e conflito na abertura
        assert svc.abrir_conta(operation_id=op(1), previa=prev).replay is True
        prev_outro = svc.previa_abertura_conta(
            nome="Caixa 2", tipo="caixa", saldo_abertura_centavos=999, data_abertura=INICIO,
        )
        with pytest.raises(IdempotenciaConflito):
            svc.abrir_conta(operation_id=op(1), previa=prev_outro)
        # Prévia obsoleta (revisão/cabeça mudou depois de prev) é recusada na abertura
        with pytest.raises(RevisaoDesatualizada):
            svc.abrir_conta(operation_id=op(9), previa=prev)

        # Renomear preserva saldo_abertura e data_abertura
        l1 = svc.listar_contas()
        svc.renomear_conta(
            operation_id=op(2), conta_id=cid, nome="Caixa Principal",
            esperado_revisao=l1.revisao, esperado_cabeca=l1.cabeca,
        )
        with pytest.raises(RevisaoDesatualizada):
            svc.renomear_conta(
                operation_id=op(3), conta_id=cid, nome="Outro",
                esperado_revisao=l1.revisao, esperado_cabeca=l1.cabeca,
            )

        l2 = svc.listar_contas()
        svc.alterar_situacao_conta(
            operation_id=op(4), conta_id=cid, ativo=False,
            esperado_revisao=l2.revisao, esperado_cabeca=l2.cabeca,
        )
        l3 = svc.listar_contas()
        assert l3.itens[0].ativo is False
        assert l3.itens[0].nome == "Caixa Principal"
        assert l3.itens[0].saldo_abertura_centavos == 12_345
        assert l3.itens[0].data_abertura == INICIO

        svc.alterar_situacao_conta(
            operation_id=op(5), conta_id=cid, ativo=True,
            esperado_revisao=l3.revisao, esperado_cabeca=l3.cabeca,
        )
        assert svc.listar_contas().itens[0].ativo is True


def test_contas_bloqueadas_durante_historia_pendente(tmp_path, relogio):
    from casa_v2.persistencia.backup import criar_backup, restaurar_backup

    b = tmp_path / "pend_conta.sqlite"
    with RepositorioSqlite.criar(b, data_corte=None, relogio=relogio) as r:
        ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(1), data_inicio=date(2026, 10, 1),
        )
        svc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        prev = svc.previa_abertura_conta(
            nome="Caixa Base", tipo="caixa", saldo_abertura_centavos=500, data_abertura=date(2026, 10, 1),
        )
        cid = svc.abrir_conta(operation_id=op(2), previa=prev).dados["conta_id"]
        manifesto = criar_backup(r, tmp_path / "bkp", relogio=relogio)

    # Outro arquivo sem banco mas com testemunha ausente ou banco corrompido -> restauração com história indeterminada
    dest = tmp_path / "dest" / "v2.sqlite"
    dest.parent.mkdir()
    dest.write_bytes(b"nao e sqlite")
    restaurar_backup(manifesto, dest, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)

    with RepositorioSqlite.abrir(dest, relogio=relogio) as r_pend:
        svc_p = ServicoContasFinanceiras(r_pend, hoje=lambda: HOJE)
        prev_novo = svc_p.previa_abertura_conta(
            nome="Banco", tipo="banco", saldo_abertura_centavos=100, data_abertura=date(2026, 10, 1),
        )
        with pytest.raises(HistoriaPendente):
            svc_p.abrir_conta(operation_id=op(3), previa=prev_novo)
        l_p = svc_p.listar_contas()
        with pytest.raises(HistoriaPendente):
            svc_p.renomear_conta(
                operation_id=op(4), conta_id=cid, nome="X",
                esperado_revisao=l_p.revisao, esperado_cabeca=l_p.cabeca,
            )
        with pytest.raises(HistoriaPendente):
            svc_p.alterar_situacao_conta(
                operation_id=op(5), conta_id=cid, ativo=False,
                esperado_revisao=l_p.revisao, esperado_cabeca=l_p.cabeca,
            )

        # Após liberação, as operações voltam a funcionar
        from casa_v2.aplicacao.recuperacao import ServicoRecuperacao
        sit = ServicoRecuperacao(r_pend).situacao()
        ServicoRecuperacao(r_pend).liberar_historia_indeterminada(
            operation_id=op(6), responsavel="Admin", justificativa="Conferido",
            confirmo=True, esperado_revisao=sit.revisao, esperado_cabeca=sit.cabeca,
        )
        prev_pos_lib = svc_p.previa_abertura_conta(
            nome="Banco", tipo="banco", saldo_abertura_centavos=100, data_abertura=date(2026, 10, 1),
        )
        assert svc_p.abrir_conta(operation_id=op(3), previa=prev_pos_lib).replay is False


def test_previa_forjada_com_data_fora_do_corte_e_recusada_na_gravacao_sem_deixar_rastro(tmp_path, relogio):
    """A4 (M1-R1.2A): a regra do corte mora no domínio (`validate_ledger`) e vale no commit, mesmo sem `previa_abertura_conta`."""
    corte = date(2026, 11, 1)
    with RepositorioSqlite.criar(tmp_path / "corte.sqlite", data_corte=corte, relogio=relogio) as r:
        ServicoConfiguracaoOperacao(r, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=op(0), data_inicio=corte,
        )
        svc = ServicoContasFinanceiras(r, hoje=lambda: HOJE)
        aberta = svc.abrir_conta(operation_id=op(1), previa=svc.previa_abertura_conta(
            nome="Caixa", tipo="caixa", saldo_abertura_centavos=1_000, data_abertura=corte,
        ))
        assert aberta.replay is False

        # A prévia verdadeira já recusa; a forjada contorna essa função e usa o estado atual de revisão e cabeça.
        with pytest.raises(domain.ValidationError, match="diferente do corte"):
            svc.previa_abertura_conta(
                nome="Banco", tipo="banco", saldo_abertura_centavos=500, data_abertura=date(2026, 11, 10),
            )
        estado = r.carregar()
        forjada = PreviaAberturaConta(
            nome="Banco", tipo="banco", saldo_abertura_centavos=500, data_abertura=date(2026, 11, 10),
            referencia=HOJE, revisao=estado.revisao, cabeca=estado.cabeca,
        )

        def marcas():
            e = r.carregar()
            return (e.revisao, e.cabeca, e.ledger.contas, tuple(
                r._con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("operacao_registrada", "auditoria")
            ))

        antes = marcas()
        with pytest.raises(domain.ValidationError, match="diferente do corte"):
            svc.abrir_conta(operation_id=op(2), previa=forjada)
        assert marcas() == antes                                    # revisão, cabeça, contas, operações e auditoria

        # A recusa não consumiu o operation_id: o mesmo id serve para uma abertura válida.
        valida = PreviaAberturaConta(
            nome="Banco", tipo="banco", saldo_abertura_centavos=500, data_abertura=corte,
            referencia=HOJE, revisao=estado.revisao, cabeca=estado.cabeca,
        )
        depois = svc.abrir_conta(operation_id=op(2), previa=valida)
        assert depois.replay is False and len(r.carregar().ledger.contas) == 2
