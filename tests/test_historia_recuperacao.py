"""DEV-01B0.3: histórico cumulativo de operações descartadas, história indeterminada, bloqueio financeiro e liberação.

Só bancos sintéticos em diretórios temporários. O que a liberação registra é RESPONSABILIDADE operacional: nenhum teste
afirma que ela prove reconciliação, e nenhum afirma autenticidade (não há chave nem assinatura).
"""
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.recuperacao import ServicoRecuperacao
from casa_v2.aplicacao.servicos import ServicoFinanceiro
from casa_v2.dominio import domain
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import repositorio as rp
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import (
    HistoriaPendente, IdempotenciaConflito, OperacaoDescartada, RepositorioError, RepositorioSqlite,
    RevisaoDesatualizada, SemPendencia, _acrescentar_auditoria,
)
from tests.apoio import filho_restauracao, gerador as g
from tests.apoio.previa import previa
from tests.conftest import op, semear

FILHO = Path(filho_restauracao.__file__)
LIXO = b"banco corrompido para o teste" * 40
ANTES_DA_TROCA = ("destino_verificado", "copia_anterior_feita", "candidato_antes_commit", "candidato_gravado",
                  "candidato_validado", "antes_substituir")


# ------------------------------------------------------------------ apoio

def _sha(caminho):
    return hashlib.sha256(Path(caminho).read_bytes()).hexdigest()


def _copias(banco):
    pasta = banco.parent / "anteriores"
    return sorted(pasta.iterdir()) if pasta.exists() else []


def _sobras_do_candidato(banco):
    candidato = banco.with_name(banco.name + ".restauracao.tmp")
    return [p for p in [candidato] + [candidato.with_name(candidato.name + s) for s in ("-wal", "-shm", "-journal")]
            if p.exists()]


def _marcas(repo):
    con = repo._con
    e = repo.carregar()
    return (e.revisao, e.cabeca, con.execute("SELECT COUNT(*) FROM operacao_registrada").fetchone()[0],
            con.execute("SELECT COUNT(*) FROM auditoria").fetchone()[0])


def _obrigacao(repo, n):
    return ServicoFinanceiro(repo).criar_obrigacao(
        operation_id=op(n), data_origem=date(2026, 3, 1), fornecedor_id=g.uid("forn0"), categoria_id=g.uid("cat0"),
        descricao=f"C{n}", valor_original=Decimal("100.00"), vencimento=date(2026, 4, 1), condicao="30")


def _ultimo_evento(banco):
    with RepositorioSqlite.abrir(banco) as r:
        linha = r._con.execute("SELECT detalhe FROM auditoria WHERE tipo = 'restauracao' ORDER BY seq DESC LIMIT 1")
        return json.loads(linha.fetchone()[0])


def _situacao(banco):
    with RepositorioSqlite.abrir(banco) as r:
        return ServicoRecuperacao(r).situacao()


def _historia_completa(repo, banco, tmp_path, relogio):
    """Backup m0 com 'Base' (op1); o destino ganha 'Depois' (op2). Banco fechado. Histórico conhecido (destino íntegro)."""
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Depois")
    repo.fechar()
    return m0


def _banco_pendente(repo, banco, tmp_path, relogio):
    """Restaura sobre um destino corrompido (história indeterminada, com o aceite). Devolve o manifesto do backup.
    O backup tem uma obrigação financeira (op10) e 'Base' (op1); o destino perdido tinha mais duas (op11 e op2)."""
    semear(repo, g.base())
    _obrigacao(repo, 10)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _obrigacao(repo, 11)
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Depois")
    repo.fechar()
    banco.write_bytes(LIXO)
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    return m0


def _liberar(repo, n=90, responsavel="Maria", justificativa="Conferi os extratos", **kw):
    s = ServicoRecuperacao(repo).situacao()
    args = dict(operation_id=op(n), responsavel=responsavel, justificativa=justificativa, confirmo=True,
                esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
    args.update(kw)
    return ServicoRecuperacao(repo).liberar_historia_indeterminada(**args)


def _evento_legado(repo):
    """Acrescenta um evento 'restauracao' no formato anterior ao B0.3 (sem ids, incertezas nem pendência)."""
    _evento_forjado(repo, {"backup": {"geracao": 1, "revisao": 0, "cabeca": "0" * 64}, "descartado": None,
                           "autorizado": True})


def _evento_forjado(repo, conteudo):
    """Acrescenta à cadeia (hash válido) um evento 'restauracao' com o conteúdo dado."""
    _evento_bruto(repo, json.dumps(conteudo, sort_keys=True))


def _evento_bruto(repo, detalhe):
    """Idem, com o texto do ``detalhe`` exatamente como dado (inclusive JSON inválido)."""
    con, e = repo._con, repo.carregar()
    con.execute("BEGIN IMMEDIATE")
    h = _acrescentar_auditoria(con, revisao=e.revisao + 1, geracao=e.geracao + 1, tipo="restauracao",
                               operation_id=None, request_hash=None, detalhe=detalhe,
                               criado_em="2026-10-13T12:00:00+00:00", anterior=e.cabeca)
    con.execute("UPDATE meta SET revisao = ?, geracao = ?, cabeca_cadeia = ? WHERE id = 1",
                (e.revisao + 1, e.geracao + 1, h))
    con.execute("COMMIT")
    testemunha.gravar(repo.caminho, testemunha.Marco(e.installation_id, e.geracao + 1, e.revisao + 1, h))


# ================================================================== Etapa 2: operações descartadas

def test_id_descartado_nao_pode_ser_reutilizado_com_o_mesmo_pedido(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco) as r:
        antes = _marcas(r)
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Depois")
        assert _marcas(r) == antes                                                  # nada escrito, nenhum elo novo
        assert r._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?",
                              (op(2),)).fetchone()[0] == 0                          # e o id nao foi consumido


def test_id_descartado_e_recusado_mesmo_com_outro_pedido_e_nao_vira_conflito(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco) as r:
        with pytest.raises(OperacaoDescartada) as exc:
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Um pedido diferente")
        assert not isinstance(exc.value, IdempotenciaConflito)


def test_id_descartado_de_operacao_financeira_tambem_e_recusado(repo, banco, tmp_path, relogio):
    semear(repo, g.base())
    _obrigacao(repo, 10)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _obrigacao(repo, 11)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco) as r:
        antes = _marcas(r)
        with pytest.raises(OperacaoDescartada):
            _obrigacao(r, 11)
        assert _marcas(r) == antes
        assert not _obrigacao(r, 12).replay                                         # um id novo segue normal
        assert _obrigacao(r, 10).replay                                             # e o do backup e replay


def test_replay_de_operacao_registrada_no_banco_restaurado_vence_o_descarte(repo, banco, tmp_path, relogio):
    """O id está na lista de descartados de um evento antigo, mas voltou ao banco por um backup mais novo."""
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m1 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    svc.cadastrar_funcionario(operation_id=op(2), nome="Depois")
    m2 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)                   # contem op1 e op2
    repo.fechar()
    bk.restaurar_backup(m1, banco, autorizado=True, relogio=relogio)               # descarta op2
    with RepositorioSqlite.abrir(banco) as r:
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Depois")
    bk.restaurar_backup(m2, banco, autorizado=True, relogio=relogio)               # op2 volta por este backup
    with RepositorioSqlite.abrir(banco) as r:
        s = ServicoFuncionarios(r)
        antes = _marcas(r)
        assert s.cadastrar_funcionario(operation_id=op(2), nome="Depois").replay    # replay, nao OperacaoDescartada
        with pytest.raises(IdempotenciaConflito):                                    # e o conflito tambem vence o descarte
            s.cadastrar_funcionario(operation_id=op(2), nome="Outro pedido")
        assert _marcas(r) == antes


def test_restauracoes_sucessivas_preservam_os_ids_descartados_anteriormente(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)               # R1 descarta op2
    with RepositorioSqlite.abrir(banco) as r:
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(3), nome="Tres")
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)               # R2, com um backup que nao conhece R1
    evento = _ultimo_evento(banco)
    assert set(evento["descartados"]) == {op(2), op(3)}                             # op2 vem do conhecimento de R1
    with RepositorioSqlite.abrir(banco) as r:
        for n in (2, 3):
            with pytest.raises(OperacaoDescartada):
                ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(n), nome="X")


def test_backup_feito_depois_da_restauracao_leva_os_descartados_a_outro_destino(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco) as r:
        posterior = bk.criar_backup(r, tmp_path / "bk2", relogio=relogio)
    outro = tmp_path / "outro" / "v2.sqlite"
    outro.parent.mkdir()
    bk.restaurar_backup(posterior, outro, relogio=relogio)
    with RepositorioSqlite.abrir(outro) as r:
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Depois")


def test_restaurar_o_mesmo_estado_nao_descarta_nada(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    bk.restaurar_backup(m, banco, relogio=relogio)
    evento = _ultimo_evento(banco)
    assert evento["descartados"] == [] and evento["historia_completa"] is True and evento["pendente"] is False


def test_recusa_do_descartado_nao_depende_de_cache_outra_conexao_ve_a_cadeia_atual(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco) as a, RepositorioSqlite.abrir(banco) as b:
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(a).cadastrar_funcionario(operation_id=op(2), nome="Depois")
        ServicoFuncionarios(b).cadastrar_funcionario(operation_id=op(5), nome="Novo")     # a cadeia avanca em b
        with pytest.raises(OperacaoDescartada):                                           # a continua recusando
            ServicoFuncionarios(a).cadastrar_funcionario(operation_id=op(2), nome="Depois")


# ================================================================== Etapa 3: história indeterminada

def test_destino_corrompido_exige_o_aceite_alem_da_autorizacao_e_nada_muda_na_recusa(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    banco.write_bytes(LIXO)
    marco = testemunha.caminho_de(banco).read_bytes()
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_ilegivel"] and isinstance(exc.value, bk.RestauracaoNaoAutorizada)
    assert banco.read_bytes() == LIXO and testemunha.caminho_de(banco).read_bytes() == marco
    assert _copias(banco) == [] and _sobras_do_candidato(banco) == []             # recusou antes de copiar ou substituir


def test_o_aceite_sozinho_nao_basta_e_nao_substitui_a_autorizacao(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    banco.write_bytes(LIXO)
    with pytest.raises(bk.RestauracaoNaoAutorizada) as exc:
        bk.restaurar_backup(m0, banco, aceita_historia_indeterminada=True, relogio=relogio)
    assert not isinstance(exc.value, bk.HistoriaIndeterminadaNaoAceita)
    assert banco.read_bytes() == LIXO and _copias(banco) == []


def test_historia_indeterminada_aceita_registra_motivo_pendencia_e_conhecimento_disponivel(repo, banco, tmp_path,
                                                                                         relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    banco.write_bytes(LIXO)
    estado = bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    evento = _ultimo_evento(banco)
    assert evento["historia_completa"] is False and evento["pendente"] is True
    assert evento["aceita_historia_indeterminada"] is True and evento["autorizado"] is True
    assert evento["incertezas"] == [{"geracao": estado.geracao, "motivo": "destino_ilegivel"}]
    assert evento["descartados"] == []                                               # nada legivel para conhecer
    s = _situacao(banco)
    assert s.pendente is True and s.incertezas == ((estado.geracao, "destino_ilegivel"),)
    assert [p.read_bytes() for p in _copias(banco) if p.name.endswith("v2.sqlite")] == [LIXO]   # evidencia preservada


def _destino_com_cadeia_invalida(banco):
    con = sqlite3.connect(banco)
    con.execute("UPDATE meta SET cabeca_cadeia = ? WHERE id = 1", ("a" * 64,))
    con.commit()
    con.close()


def test_destino_legivel_com_cadeia_invalida_tem_historia_indeterminada(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    _destino_com_cadeia_invalida(banco)
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_invalido"]
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    evento = _ultimo_evento(banco)
    assert evento["pendente"] is True and evento["descartados"]                      # o que era legivel foi aproveitado


def test_destino_que_e_sqlite_mas_nao_e_da_v2_tem_historia_indeterminada(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    banco.unlink()
    con = sqlite3.connect(banco)
    con.execute("CREATE TABLE intruso (a)")
    con.commit()
    con.close()
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_nao_v2"]


def _apagar_banco(banco):
    for sufixo in ("", "-wal", "-shm"):
        (banco.parent / (banco.name + sufixo)).unlink(missing_ok=True)


def test_destino_ausente_com_testemunha_valida_exige_o_aceite(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    _apagar_banco(banco)
    with pytest.raises(bk.RestauracaoNaoAutorizada):
        bk.restaurar_backup(m0, banco, relogio=relogio)
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_ausente_com_testemunha"] and not banco.exists()
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert _situacao(banco).pendente is True


def test_testemunha_corrompida_sem_banco_nao_e_instalacao_nova(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    _apagar_banco(banco)
    testemunha.caminho_de(banco).write_text("{corrompida", encoding="utf-8")
    with pytest.raises(bk.RestauracaoNaoAutorizada) as exc:                           # nem a autorizacao era dispensada
        bk.restaurar_backup(m0, banco, relogio=relogio)
    assert not isinstance(exc.value, bk.HistoriaIndeterminadaNaoAceita)
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc2:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc2.value.motivos == ["testemunha_corrompida_sem_banco"] and not banco.exists()
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert _situacao(banco).pendente is True


def test_instalacao_nova_continua_sem_autorizacao_nem_aceite_e_sem_pendencia(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    _apagar_banco(banco)
    testemunha.caminho_de(banco).unlink()                                            # nem banco nem testemunha
    bk.restaurar_backup(m0, banco, relogio=relogio)
    evento = _ultimo_evento(banco)
    assert evento["historia_completa"] is True and evento["pendente"] is False and evento["descartados"] == []
    assert _situacao(banco).pendente is False


def test_destino_legivel_e_integro_nao_precisa_do_aceite(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    evento = _ultimo_evento(banco)
    assert evento["historia_completa"] is True and evento["pendente"] is False and evento["incertezas"] == []


def test_destino_atras_da_testemunha_tem_historia_indeterminada(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    repo.fechar()
    antiga = tmp_path / "antiga.sqlite"
    shutil.copyfile(banco, antiga)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Depois")   # a testemunha avanca
    shutil.copyfile(antiga, banco)                                                   # o banco volta, a testemunha nao
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_atras_da_testemunha"]


def test_testemunha_de_outra_instalacao_tem_historia_indeterminada(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.criar(tmp_path / "outro.sqlite", data_corte=g.CORTE, relogio=relogio):
        pass
    shutil.copyfile(testemunha.caminho_de(tmp_path / "outro.sqlite"), testemunha.caminho_de(banco))
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["testemunha_de_outra_instalacao"]


# ------------------------------------------------------------------ propagação da incerteza

def test_backup_antigo_nao_limpa_a_pendencia_do_destino(repo, banco, tmp_path, relogio):
    m0 = _banco_pendente(repo, banco, tmp_path, relogio)
    pendente = _situacao(banco)
    assert pendente.pendente is True
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)                 # historia do destino agora e conhecida
    depois = _situacao(banco)
    assert depois.pendente is True                                                   # a pendencia anterior foi carregada
    assert pendente.incertezas[0] in depois.incertezas
    evento = _ultimo_evento(banco)
    assert evento["historia_completa"] is True and evento["pendente"] is True


def test_backup_que_ja_contem_historia_indeterminada_restaura_com_a_pendencia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        com_pendencia = bk.criar_backup(r, tmp_path / "bk2", relogio=relogio)
    limpo = tmp_path / "limpo" / "v2.sqlite"
    limpo.parent.mkdir()
    bk.restaurar_backup(com_pendencia, limpo, relogio=relogio)                       # instalacao nova: sem aceite
    s = _situacao(limpo)
    assert s.pendente is True and s.incertezas
    with RepositorioSqlite.abrir(limpo) as r:
        with pytest.raises(HistoriaPendente):
            _obrigacao(r, 20)


def test_incertezas_acumulam_em_restauracoes_sucessivas(repo, banco, tmp_path, relogio):
    """Enquanto o destino segue legivel, o conhecimento da restauracao anterior e carregado para a nova."""
    m0 = _banco_pendente(repo, banco, tmp_path, relogio)
    primeira = _situacao(banco).incertezas
    _destino_com_cadeia_invalida(banco)                                               # legivel, mas a cadeia nao fecha
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    segunda = _situacao(banco).incertezas
    assert set(primeira) < set(segunda) and len(segunda) == len(primeira) + 1
    assert [m for _, m in segunda] == ["destino_ilegivel", "destino_invalido"]


def test_destino_que_volta_a_ficar_ilegivel_nao_limpa_a_pendencia_mas_perde_o_que_so_ele_sabia(repo, banco, tmp_path,
                                                                                               relogio):
    """Limite inevitavel: o conhecimento que so existia no destino corrompido fica em anteriores/, nao no banco novo."""
    m0 = _banco_pendente(repo, banco, tmp_path, relogio)
    banco.write_bytes(LIXO)
    estado = bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    s = _situacao(banco)
    assert s.pendente is True and s.incertezas == ((estado.geracao, "destino_ilegivel"),)


def test_restauracao_posterior_reavalia_a_pendencia_depois_da_liberacao(repo, banco, tmp_path, relogio):
    m0 = _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        com_pendencia = bk.criar_backup(r, tmp_path / "bk2", relogio=relogio)       # tirado durante a pendencia
        _liberar(r)
        assert ServicoRecuperacao(r).situacao().pendente is False
        limpo = bk.criar_backup(r, tmp_path / "bk3", relogio=relogio)                # tirado depois de liberar
    bk.restaurar_backup(com_pendencia, banco, autorizado=True, relogio=relogio)       # volta a um estado com pendencia
    assert _situacao(banco).pendente is True
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        _liberar(r, n=91)
    bk.restaurar_backup(limpo, banco, autorizado=True, relogio=relogio)              # backup sem pendencia, destino liberado
    assert _situacao(banco).pendente is False
    assert m0                                                                        # (so para o linter: usado acima)


def test_evento_legado_conta_como_incerteza_e_pendencia_sem_bloquear_ids(repo, banco, tmp_path, relogio):
    semear(repo, g.base())
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _evento_legado(repo)
    s = ServicoRecuperacao(repo).situacao()
    assert s.pendente is True and [m for _, m in s.incertezas] == ["evento_legado"] and s.descartados == 0
    with pytest.raises(HistoriaPendente):
        _obrigacao(repo, 30)                                                         # historia desconhecida: falha fechado
    assert not ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois").replay
    _liberar(repo)
    assert not _obrigacao(repo, 30).replay


# ================================================================== Etapa 4: bloqueio e liberação

def test_operacoes_financeiras_ficam_bloqueadas_sem_escrever_e_sem_consumir_o_id(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco) as r:
        antes = _marcas(r)
        with pytest.raises(HistoriaPendente):
            _obrigacao(r, 20)
        with pytest.raises(HistoriaPendente):
            ServicoFinanceiro(r).registrar_pagamento(
                operation_id=op(21), obrigacao_id=g.uid("qualquer"), data=date(2026, 3, 5), conta_id=g.uid("conta0"),
                meio_id=g.uid("pix"), valor=Decimal("10.00"))
        assert _marcas(r) == antes
        _liberar(r)
        assert not _obrigacao(r, 20).replay                                          # o id nao tinha sido consumido


def test_consultas_e_operacoes_cadastrais_continuam_durante_a_pendencia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc = ServicoFuncionarios(r)
        assert r.carregar().revisao > 0 and ServicoFinanceiro(r).posicao(date(2026, 10, 13)) is not None
        assert r.verificar_integridade()["integrity_check"] == ["ok"]
        assert [f.nome for f in svc.listar_funcionarios().funcionarios] == ["Base"]
        fid = svc.cadastrar_funcionario(operation_id=op(40), nome="Cadastro permitido").dados["funcionario_id"]
        svc.renomear_funcionario(operation_id=op(41), funcionario_id=fid, nome="Renomeado", **previa(svc))
        svc.alterar_situacao_funcionario(operation_id=op(42), funcionario_id=fid, ativo=False, **previa(svc))
        bk.criar_backup(r, tmp_path / "bk-pendente", relogio=relogio)                 # backup tambem segue disponivel
        assert ServicoRecuperacao(r).situacao().pendente is True


def test_replay_de_operacao_financeira_ja_registrada_segue_permitido_durante_a_pendencia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco) as r:
        antes = _marcas(r)
        assert _obrigacao(r, 10).replay                                              # estava no backup restaurado
        assert _marcas(r) == antes


def test_ordem_replay_descarte_bloqueio(repo, banco, tmp_path, relogio):
    """Id descartado E pendência: a recusa é a do descarte. Só pendência: o bloqueio. Replay vence os dois."""
    semear(repo, g.base())
    _obrigacao(repo, 10)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _obrigacao(repo, 11)
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)                 # historia conhecida: descarta op11
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        _evento_legado(r)                                                            # e agora ha pendencia
        assert ServicoRecuperacao(r).situacao().pendente is True
        with pytest.raises(OperacaoDescartada):
            _obrigacao(r, 11)                                                        # descartado e pendente: descarte
        with pytest.raises(HistoriaPendente):
            _obrigacao(r, 12)                                                        # so pendente: bloqueio
        assert _obrigacao(r, 10).replay                                              # registrado: replay vence


def test_tipo_nao_classificado_e_bloqueado_por_padrao_durante_a_pendencia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco) as r:
        with pytest.raises(HistoriaPendente):
            r.executar(operation_id=op(50), tipo="tipo_novo_nao_classificado", request_hash="a" * 64,
                       transformar=lambda ledger: (ledger, {}))
        _liberar(r)
        assert not r.executar(operation_id=op(50), tipo="tipo_novo_nao_classificado", request_hash="a" * 64,
                              transformar=lambda ledger: (ledger, {})).replay


def test_todo_tipo_de_operacao_da_aplicacao_esta_classificado():
    raiz = Path(rp.__file__).resolve().parents[1] / "aplicacao"
    usados = set()
    for arquivo in raiz.glob("*.py"):
        usados |= set(re.findall(r'tipo="([a-z_]+)"', arquivo.read_text(encoding="utf-8")))
    assert usados, "nenhum tipo encontrado: o teste perdeu o alvo"
    assert not (rp.TIPOS_CADASTRAIS & rp.TIPOS_FINANCEIROS)
    assert usados <= rp.TIPOS_CADASTRAIS | rp.TIPOS_FINANCEIROS, usados - (rp.TIPOS_CADASTRAIS | rp.TIPOS_FINANCEIROS)


def test_liberacao_registra_na_cadeia_com_responsavel_justificativa_e_o_estado_visto(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        visto = ServicoRecuperacao(r).situacao()
        res = _liberar(r, responsavel="  Maria Souza ", justificativa=" Conferi os extratos de outubro ")
        assert not res.replay and res.revisao == visto.revisao + 1
        assert res.dados == {"responsavel": "Maria Souza", "justificativa": "Conferi os extratos de outubro",
                             "revisao_vista": visto.revisao, "cabeca_vista": visto.cabeca}
        ultimo = r._con.execute("SELECT tipo, operation_id FROM auditoria ORDER BY seq DESC LIMIT 1").fetchone()
        assert ultimo == (rp.TIPO_LIBERACAO, op(90))
        assert r.verificar_integridade()["integrity_check"] == ["ok"]
        assert ServicoRecuperacao(r).situacao().pendente is False
        assert not _obrigacao(r, 60).replay                                          # financeiro liberado


def test_liberacao_nao_elimina_ids_descartados_nem_incertezas(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)                 # R1: descarta op2 (historia conhecida)
    _destino_com_cadeia_invalida(banco)
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)   # R2: incerta
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        antes = ServicoRecuperacao(r).situacao()
        assert antes.pendente is True and antes.incertezas and antes.descartados >= 1
        _liberar(r)
        depois = ServicoRecuperacao(r).situacao()
        assert depois.pendente is False and depois.incertezas == antes.incertezas
        assert depois.descartados == antes.descartados
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(2), nome="Depois")


def test_liberacao_e_idempotente_e_o_conflito_e_explicito(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s = ServicoRecuperacao(r).situacao()
        primeira = _liberar(r)
        antes = _marcas(r)
        igual = ServicoRecuperacao(r).liberar_historia_indeterminada(          # mesmo pedido, previa ja velha
            operation_id=op(90), responsavel="Maria", justificativa="Conferi os extratos", confirmo=True,
            esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
        assert igual.replay and igual.dados == primeira.dados and _marcas(r) == antes
        with pytest.raises(IdempotenciaConflito):
            ServicoRecuperacao(r).liberar_historia_indeterminada(
                operation_id=op(90), responsavel="Outra pessoa", justificativa="Conferi os extratos", confirmo=True,
                esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
        assert _marcas(r) == antes


def test_liberacao_sem_pendencia_e_recusada(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    antes = _marcas(repo)
    with pytest.raises(SemPendencia):
        _liberar(repo)
    assert _marcas(repo) == antes


def test_liberacao_com_estado_visto_obsoleto_e_recusada_sem_escrever(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        visto = ServicoRecuperacao(r).situacao()
        ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(70), nome="Avanca a cadeia")
        antes = _marcas(r)
        with pytest.raises(RevisaoDesatualizada):
            _liberar(r, esperado_revisao=visto.revisao, esperado_cabeca=visto.cabeca)
        assert _marcas(r) == antes and ServicoRecuperacao(r).situacao().pendente is True
        with pytest.raises(RevisaoDesatualizada):                                    # revisao certa, cabeca errada
            _liberar(r, esperado_revisao=ServicoRecuperacao(r).situacao().revisao, esperado_cabeca="c" * 64)


@pytest.mark.parametrize("campo, valor", [
    ("confirmo", False), ("confirmo", None), ("confirmo", 1), ("confirmo", "sim"),
    ("responsavel", ""), ("responsavel", "   "), ("responsavel", None), ("responsavel", 5),
    ("responsavel", "x" * 81), ("justificativa", ""), ("justificativa", "  "), ("justificativa", None),
    ("justificativa", "x" * 501), ("operation_id", "nao-e-uuid"), ("operation_id", None)])
def test_liberacao_com_pedido_invalido_e_recusada_sem_escrever(repo, banco, tmp_path, relogio, campo, valor):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        antes = _marcas(r)
        with pytest.raises(domain.ValidationError):
            _liberar(r, **{campo: valor})
        assert _marcas(r) == antes and ServicoRecuperacao(r).situacao().pendente is True


@pytest.mark.parametrize("rev, cab", [(None, None), (1, None), (None, "a" * 64), (-1, "a" * 64), (True, "a" * 64),
                                       (1, "A" * 64), (1, "abc")])
def test_liberacao_exige_a_previa_completa_e_bem_formada(repo, banco, tmp_path, relogio, rev, cab):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        antes = _marcas(r)
        with pytest.raises(RepositorioError):
            _liberar(r, esperado_revisao=rev, esperado_cabeca=cab)
        assert _marcas(r) == antes


def test_a_liberacao_nao_pode_ser_usada_para_alterar_o_ledger(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s = ServicoRecuperacao(r).situacao()
        antes = _marcas(r)
        from dataclasses import replace
        with pytest.raises(RepositorioError):
            r.executar(operation_id=op(91), tipo=rp.TIPO_LIBERACAO, request_hash="a" * 64,
                       transformar=lambda ledger: (replace(ledger, funcionarios=()), {}),
                       esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
        assert _marcas(r) == antes and ServicoRecuperacao(r).situacao().pendente is True


def test_liberacao_feita_por_outra_conexao_vale_na_hora_sem_cache(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as a, RepositorioSqlite.abrir(banco, relogio=relogio) as b:
        with pytest.raises(HistoriaPendente):
            _obrigacao(a, 80)
        _liberar(b)                                                                  # outra conexao libera
        assert not _obrigacao(a, 80).replay                                          # a, sem reabrir, ja enxerga
        assert ServicoRecuperacao(a).situacao().pendente is False


def test_situacao_traz_a_previa_do_mesmo_instantaneo(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco) as r:
        s, e = ServicoRecuperacao(r).situacao(), r.carregar()
        assert (s.revisao, s.cabeca, s.geracao) == (e.revisao, e.cabeca, e.geracao)


def test_historia_com_muitos_ids_descartados_e_recusada_e_reconhecida(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    for n in range(100, 220):
        repo.executar(operation_id=op(n), tipo="cadastrar_funcionario", request_hash="b" * 64,
                      transformar=lambda ledger: (ledger, {}))
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert len(_ultimo_evento(banco)["descartados"]) == 120
    with RepositorioSqlite.abrir(banco) as r:
        with pytest.raises(OperacaoDescartada):
            r.executar(operation_id=op(150), tipo="cadastrar_funcionario", request_hash="b" * 64,
                       transformar=lambda ledger: (ledger, {}))


# ================================================================== interrupção real com história indeterminada

def _rodar_filho(banco, manifesto, k):
    return subprocess.run([sys.executable, "-B", str(FILHO), str(banco), str(manifesto), str(k), "aceita"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)


@pytest.mark.parametrize("k", range(1, 9))
def test_morte_real_em_cada_ponto_com_historia_indeterminada_nao_perde_nem_inventa_pendencia(repo, banco, tmp_path,
                                                                                               relogio, k):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    banco.write_bytes(LIXO)
    p = _rodar_filho(banco, m0, k)
    assert p.returncode == 77, p.stdout + p.stderr
    nome = p.stdout.split("MORREU ")[1].split()[0]
    if nome in ANTES_DA_TROCA:
        assert banco.read_bytes() == LIXO                                            # ilegivel como estava
    else:
        s = _situacao(banco)                                                         # trocado: a pendencia veio junto
        assert s.pendente is True and s.incertezas and s.incertezas[0][1] == "destino_ilegivel"
        assert any(_sha(c) == hashlib.sha256(LIXO).hexdigest() for c in _copias(banco) if c.name.endswith("v2.sqlite"))
    # repetir conclui, com o aceite; o banco fica com pendencia
    bk.restaurar_backup(m0, banco, autorizado=True, aceita_historia_indeterminada=True, relogio=relogio)
    assert _situacao(banco).pendente is True
    assert _sobras_do_candidato(banco) == []


# ================================================================== evento malformado: falha fechado

MALFORMADOS = [
    {"descartados": "nao-e-lista", "pendente": False, "incertezas": []},
    {"descartados": [1, 2], "pendente": False, "incertezas": []},
    {"descartados": [], "pendente": "sim", "incertezas": []},
    {"descartados": [], "pendente": False, "incertezas": "x"},
    {"descartados": [], "pendente": False, "incertezas": [{"geracao": "2", "motivo": "m"}]},
    {"descartados": [], "pendente": False, "incertezas": [5]},
]


@pytest.mark.parametrize("conteudo", MALFORMADOS)
def test_evento_de_restauracao_malformado_bloqueia_escritas_e_consulta_falha_fechado(repo, banco, tmp_path, relogio,
                                                                                    conteudo):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _evento_forjado(repo, conteudo)
    antes = _marcas(repo)
    with pytest.raises(rp.CadeiaInvalida):
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois")
    with pytest.raises(rp.CadeiaInvalida):
        ServicoRecuperacao(repo).situacao()
    assert _marcas(repo) == antes


def test_destino_com_evento_malformado_tem_historia_indeterminada(repo, banco, tmp_path, relogio):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _evento_forjado(repo, MALFORMADOS[0])                                            # cadeia valida, evento ilegivel
    repo.fechar()
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_invalido"]


# ================================================================== D1: tipo cadastral não altera dados financeiros

def _t_obrigacao(ledger):
    ob = domain.Obrigacao(g.uid("ob-d1"), date(2026, 3, 1), g.uid("forn0"), g.uid("cat0"), "D1", Decimal("100.00"),
                          date(2026, 4, 1), "30")
    return replace(ledger, obrigacoes=ledger.obrigacoes + (ob,)), {}


def _t_pagamento(ledger):
    pg = domain.Pagamento(id=g.uid("pg-d1"), obrigacao_id=ledger.obrigacoes[0].id, data=date(2026, 3, 5),
                          conta_id=g.uid("conta0"), meio_id=g.uid("pix"), valor=Decimal("10.00"))
    return replace(ledger, pagamentos=ledger.pagamentos + (pg,)), {}


def _t_funcionario_e_pagamento(ledger):
    novo, dados = _t_pagamento(ledger)
    return replace(novo, funcionarios=novo.funcionarios + (domain.Funcionario(g.uid("func-d1"), "Misturado"),)), dados


def _t_conta(ledger):
    return replace(ledger, contas=ledger.contas + (
        domain.ContaFinanceira(g.uid("conta-d1"), "Conta Nova", "caixa", Decimal("10.00"), g.CORTE),
    )), {}


def _t_conta_alterada(ledger):
    return replace(ledger, contas=(replace(ledger.contas[0], nome="Alterada sob tipo cadastral"),)
                   + ledger.contas[1:]), {}


def _t_so_funcionario(ledger):
    return replace(ledger, funcionarios=ledger.funcionarios + (domain.Funcionario(g.uid("func-d1"), "So cadastro"),)), {}


FINANCEIRAS = [("obrigacao", _t_obrigacao), ("pagamento", _t_pagamento), ("funcionario_e_pagamento", _t_funcionario_e_pagamento),
               ("conta", _t_conta), ("conta_alterada", _t_conta_alterada)]
TIPOS_CADASTRAIS_DE_FUNCIONARIO = sorted(rp.TIPOS_CADASTRAIS - {rp.TIPO_LIBERACAO})


def _executar_como(r, tipo, transformar, n=200):
    return r.executar(operation_id=op(n), tipo=tipo, request_hash="d" * 64, transformar=transformar)


@pytest.mark.parametrize("tipo", TIPOS_CADASTRAIS_DE_FUNCIONARIO)
@pytest.mark.parametrize("nome, transformar", FINANCEIRAS, ids=[n for n, _ in FINANCEIRAS])
def test_tipo_cadastral_nao_altera_dados_financeiros_durante_a_pendencia(repo, banco, tmp_path, relogio, tipo, nome,
                                                                          transformar):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        antes = _marcas(r)
        digest = r.carregar().ledger
        r._gancho = lambda n: (_ for _ in ()).throw(AssertionError("chegou a gravar")) if n == "antes_gravar" else None
        with pytest.raises(HistoriaPendente):
            _executar_como(r, tipo, transformar)
        r._gancho = lambda n: None
        assert _marcas(r) == antes and r.carregar().ledger == digest                # nada gravado: Ledger, elo e revisao
        assert r._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE operation_id = ?",
                              (op(200),)).fetchone()[0] == 0                        # o id nao foi consumido
        _liberar(r)
        assert not _executar_como(r, tipo, transformar).replay                       # o mesmo id e pedido passa depois


def test_tipo_cadastral_que_so_altera_funcionario_continua_permitido_durante_a_pendencia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        res = _executar_como(r, "cadastrar_funcionario", _t_so_funcionario)
        assert not res.replay and ServicoRecuperacao(r).situacao().pendente is True


def test_a_liberacao_tambem_nao_passa_alteracao_financeira(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        s = ServicoRecuperacao(r).situacao()
        antes = _marcas(r)
        with pytest.raises(RepositorioError):
            r.executar(operation_id=op(201), tipo=rp.TIPO_LIBERACAO, request_hash="e" * 64,
                       transformar=_t_obrigacao, esperado_revisao=s.revisao, esperado_cabeca=s.cabeca)
        assert _marcas(r) == antes and ServicoRecuperacao(r).situacao().pendente is True


def test_fora_da_pendencia_a_classificacao_por_tipo_nao_restringe_as_tabelas_limite_documentado(repo):
    """O tipo é um nome informado por quem chama. A conferência de tabelas vale só durante a pendência."""
    semear(repo, g.base())
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    assert not _executar_como(repo, "cadastrar_funcionario", _t_obrigacao).replay


def test_conferencia_de_tabelas_cobre_todos_os_grupos_do_ledger():
    """O contrato de diferencas(): cada grupo do Ledger é uma tabela, então 'tabelas tocadas' é tudo o que muda."""
    from casa_v2.persistencia.esquema import TABELAS
    grupos = {f for f in domain.Ledger.__dataclass_fields__ if f != "data_corte"}
    assert {t.grupo for t in TABELAS} == grupos
    assert rp.TABELAS_CADASTRAIS == {"funcionario", "fornecedor", "categoria"} and rp.TABELAS_CADASTRAIS <= {
        t.nome for t in TABELAS
    }


# ================================================================== D2: uma regra semântica para todos os eventos

VALIDO = {"backup": {"geracao": 1, "revisao": 0, "cabeca": "0" * 64}, "descartado": None, "autorizado": True,
          "descartados": [], "historia_completa": True, "aceita_historia_indeterminada": False, "pendente": False,
          "incertezas": []}


def _com(**campos):
    return {**VALIDO, **campos}


def _sem(*nomes):
    return {k: v for k, v in VALIDO.items() if k not in nomes}


INVALIDOS = [
    ("json_invalido", "{corrompido"), ("nao_e_objeto_lista", "[]"), ("nao_e_objeto_string", "\"x\""),
    ("nao_e_objeto_null", "null"),
    ("so_descartados", {"descartados": []}), ("so_pendente", {"pendente": False}), ("so_incertezas", {"incertezas": []}),
    ("sem_incertezas", _sem("incertezas")), ("sem_pendente", _sem("pendente")), ("sem_descartados", _sem("descartados")),
    ("so_historia_completa", {"historia_completa": True}),
    ("so_aceita", {"aceita_historia_indeterminada": True}),
    ("descartados_string", _com(descartados=op(2))), ("descartados_objeto", _com(descartados={"k": op(2)})),
    ("descartados_numeros", _com(descartados=[1, 2])), ("descartados_nao_uuid", _com(descartados=["abc"])),
    ("descartados_vazio", _com(descartados=[""])), ("descartados_repetido", _com(descartados=[op(2), op(2)])),
    ("descartados_aninhado", _com(descartados=[[op(2)]])), ("descartados_nulo", _com(descartados=[None])),
    ("descartados_maiusculo", _com(descartados=[op(2).upper()])),
    ("pendente_texto", _com(pendente="sim")), ("pendente_inteiro", _com(pendente=1)), ("pendente_nulo", _com(pendente=None)),
    ("incertezas_texto", _com(incertezas="x")), ("incertezas_numeros", _com(incertezas=[5])),
    ("incerteza_chave_extra", _com(incertezas=[{"geracao": 2, "motivo": "m", "x": 1}])),
    ("incerteza_sem_motivo", _com(incertezas=[{"geracao": 2}])),
    ("incerteza_geracao_zero", _com(incertezas=[{"geracao": 0, "motivo": "m"}])),
    ("incerteza_geracao_bool", _com(incertezas=[{"geracao": True, "motivo": "m"}])),
    ("incerteza_geracao_texto", _com(incertezas=[{"geracao": "2", "motivo": "m"}])),
    ("incerteza_motivo_vazio", _com(incertezas=[{"geracao": 2, "motivo": ""}])),
    ("incerteza_motivo_longo", _com(incertezas=[{"geracao": 2, "motivo": "m" * 81}])),
    ("historia_completa_texto", _com(historia_completa="sim")), ("aceita_texto", _com(aceita_historia_indeterminada=0)),
]
IDS = [n for n, _ in INVALIDOS]


def _forjar(repo, conteudo):
    """Forja um evento (hash válido) com o conteúdo, que pode ser texto bruto (JSON inválido incluído)."""
    if isinstance(conteudo, str):
        _evento_bruto(repo, conteudo)
    else:
        _evento_forjado(repo, conteudo)


@pytest.mark.parametrize("nome, conteudo", INVALIDOS, ids=IDS)
def test_evento_invalido_e_recusado_na_escrita_mesmo_quando_nao_e_o_ultimo(repo, banco, tmp_path, relogio, nome,
                                                                          conteudo):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _forjar(repo, conteudo)                                                          # o evento ruim...
    _forjar(repo, VALIDO)                                                            # ...seguido de um valido
    antes = _marcas(repo)
    with pytest.raises(rp.CadeiaInvalida) as exc:
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois")
    assert not isinstance(exc.value, sqlite3.Error) and not isinstance(exc.value.__cause__, sqlite3.Error)
    with pytest.raises(rp.CadeiaInvalida):                                           # situacao e escrita: a mesma regra
        ServicoRecuperacao(repo).situacao()
    assert _marcas(repo) == antes                                                    # nada gravado


@pytest.mark.parametrize("nome, conteudo", INVALIDOS[:6] + INVALIDOS[12:15], ids=IDS[:6] + IDS[12:15])
def test_evento_invalido_como_ultimo_tambem_e_recusado(repo, banco, tmp_path, relogio, nome, conteudo):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _forjar(repo, conteudo)
    with pytest.raises(rp.CadeiaInvalida):
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois")


def test_erro_semantico_conhecido_nunca_e_erro_bruto_do_sqlite(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _forjar(repo, "{corrompido")
    with pytest.raises(rp.CadeiaInvalida) as exc:
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois")
    assert isinstance(exc.value.__cause__, ValueError) and "corrompido" not in str(exc.value)    # causa JSON; sem eco


@pytest.mark.parametrize("nome, conteudo", INVALIDOS[:3] + INVALIDOS[12:14], ids=IDS[:3] + IDS[12:14])
def test_destino_com_evento_antigo_invalido_tem_historia_indeterminada(repo, banco, tmp_path, relogio, nome, conteudo):
    svc = ServicoFuncionarios(repo)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Base")
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    _forjar(repo, conteudo)
    _forjar(repo, VALIDO)
    repo.fechar()
    with pytest.raises(bk.HistoriaIndeterminadaNaoAceita) as exc:
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    assert exc.value.motivos == ["destino_invalido"]


def test_descarte_e_situacao_interpretam_os_mesmos_eventos(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _forjar(repo, _com(descartados=sorted([op(30), op(31), op(32)])))
    _forjar(repo, _com(descartados=[op(33)], incertezas=[{"geracao": 2, "motivo": "teste"}]))
    s = ServicoRecuperacao(repo).situacao()
    assert s.descartados == 4 and s.incertezas == ((2, "teste"),)
    for n in (30, 31, 32, 33):
        with pytest.raises(OperacaoDescartada):
            ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(n), nome="X")
    assert not ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(34), nome="Y").replay


def test_evento_legado_antigo_seguido_de_evento_valido_deixa_o_ultimo_decidir_e_a_incerteza_fica(repo, banco, tmp_path,
                                                                                               relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _evento_legado(repo)
    assert ServicoRecuperacao(repo).situacao().pendente is True                      # conservador
    _forjar(repo, VALIDO)                                                            # e um evento novo, sem pendencia
    s = ServicoRecuperacao(repo).situacao()
    assert s.pendente is False and [m for _, m in s.incertezas] == ["evento_legado"]
    assert s.descartados == 0                                                        # o legado nao inventa ids


def test_evento_legado_nao_conta_ids_nem_na_escrita_nem_na_situacao(repo, banco, tmp_path, relogio):
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(1), nome="Base")
    _evento_legado(repo)
    assert ServicoRecuperacao(repo).situacao().descartados == 0
    assert not ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(2), nome="Dois").replay


# ================================================================== consistência do snapshot da restauração

def test_destino_que_muda_entre_a_analise_e_a_copia_aborta_sem_substituir(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    antes = testemunha.caminho_de(banco).read_bytes()

    def alguem_grava_e_fecha(nome):
        if nome == "destino_verificado":                                             # depois da analise, antes da copia
            with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
                ServicoFuncionarios(r).cadastrar_funcionario(operation_id=op(3), nome="Escrita concorrente")

    with pytest.raises(RepositorioError, match="entre a analise da historia e a copia"):
        bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=alguem_grava_e_fecha)
    assert _sobras_do_candidato(banco) == []
    assert testemunha.caminho_de(banco).read_bytes() != antes                        # a escrita concorrente valeu...
    with RepositorioSqlite.abrir(banco) as r:                                        # ...e nada foi descartado
        assert [f.nome for f in ServicoFuncionarios(r).listar_funcionarios().funcionarios] == [
            "Base", "Depois", "Escrita concorrente"]


def test_escrita_que_fica_so_no_wal_entre_a_analise_e_a_copia_tambem_aborta(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    aberta = []

    def escreve_e_mantem_aberta(nome):
        if nome == "destino_verificado":
            con = sqlite3.connect(banco, isolation_level=None)
            con.execute("CREATE TABLE intruso_concorrente (a)")                      # commit so no WAL: o principal nao muda
            aberta.append(con)

    try:
        with pytest.raises(bk.WalPendente, match="depois da analise"):
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=escreve_e_mantem_aberta)
        assert _sobras_do_candidato(banco) == []
    finally:
        for con in aberta:
            con.close()


def test_escrita_no_wal_entre_a_validacao_do_candidato_e_a_troca_tambem_aborta(repo, banco, tmp_path, relogio):
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    aberta = []

    def escreve_antes_da_troca(nome):
        if nome == "candidato_validado":
            con = sqlite3.connect(banco, isolation_level=None)
            con.execute("CREATE TABLE intruso_concorrente (a)")
            aberta.append(con)

    try:
        with pytest.raises(bk.WalPendente, match="antes da troca"):
            bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio, ganchos=escreve_antes_da_troca)
        assert _sobras_do_candidato(banco) == []
    finally:
        for con in aberta:
            con.close()


def test_a_cadeia_de_descartados_corresponde_ao_snapshot_copiado(repo, banco, tmp_path, relogio):
    """Sem concorrência: os ids do evento são exatamente os do banco que foi copiado para anteriores/."""
    m0 = _historia_completa(repo, banco, tmp_path, relogio)
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    copia = [p for p in _copias(banco) if p.name.endswith("v2.sqlite")]
    assert len(copia) == 1
    leitura = tmp_path / "snapshot.sqlite"
    shutil.copyfile(copia[0], leitura)
    con = sqlite3.connect(leitura)
    try:
        ids_do_snapshot = {r[0] for r in con.execute("SELECT operation_id FROM operacao_registrada")}
    finally:
        con.close()
    with RepositorioSqlite.abrir(banco) as r:
        ids_do_backup = {x[0] for x in r._con.execute("SELECT operation_id FROM operacao_registrada")}
    assert set(_ultimo_evento(banco)["descartados"]) == ids_do_snapshot - ids_do_backup
