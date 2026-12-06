"""Fixtures sintéticas do esquema 1 para a FIN-06A S4.1. Só dados sintéticos e determinísticos (ids por UUID v5, relógio
fixo), gerados em pasta temporária pelo código atual sob ``escritor_v1`` (S4.3: o código vivo grava o esquema 2), que
grava o esquema 1 como os pacotes 1.0.x."""
from __future__ import annotations

import itertools
from datetime import date
from pathlib import Path

from casa_v2.aplicacao.estornos_funcionarios import ServicoEstornosFuncionarios
from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
from casa_v2.aplicacao.transferencias import ServicoTransferencias
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.apoio.escritor_v1 import com_escritor_v1
from tests.conftest import op, semear
from tests.test_pagamentos_funcionarios import _montar, _pagar, _servico

INSTALACAO = g.uid("fin06a-s41-instalacao")
CORTE = date(2026, 1, 1)
HOJE = date(2026, 10, 13)


def relogio():
    contador = itertools.count()
    return lambda: f"2026-10-13T12:{next(contador) % 3600 // 60:02d}:00+00:00"


def _criar(caminho: Path) -> RepositorioSqlite:
    return RepositorioSqlite.criar(caminho, data_corte=CORTE, installation_id=INSTALACAO, relogio=relogio())


@com_escritor_v1
def fx_vazio(caminho: Path) -> Path:
    """Banco recém-criado: só o elo ``criacao``."""
    _criar(caminho).fechar()
    return caminho


@com_escritor_v1
def fx_historico(caminho: Path) -> Path:
    """Histórico financeiro: obrigações com pagamentos parciais e totais, entradas e transferências com um estorno."""
    repo = _criar(caminho)
    try:
        semear(repo, g.com_obrigacoes(24))
        mov = ServicoMovimentacoes(repo, hoje=lambda: HOJE)
        for i, (dia, valor) in enumerate([(date(2026, 2, 3), 12_345), (date(2026, 4, 17), 99_999),
                                          (date(2026, 7, 1), 1)]):
            mov.registrar_entrada(operation_id=op(100 + i), conta_id=g.uid("conta0"), meio_id=g.uid("pix"), data=dia,
                                  valor_centavos=valor, descricao=f"Entrada sintetica {i}")
        tf = ServicoTransferencias(repo, hoje=lambda: HOJE)
        ids = []
        for i, (dia, valor) in enumerate([(date(2026, 5, 5), 50_000), (date(2026, 6, 6), 7_550)]):
            p = tf.previa_registro(conta_origem_id=g.uid("conta0"), conta_destino_id=g.uid("conta1"), data=dia,
                                   valor_centavos=valor, observacao=f"transferencia {i}")
            ids.append(tf.confirmar(operation_id=op(200 + i), previa=p,
                                    confirmacao=p.token_confirmacao).dados["transferencia_id"])
        p = tf.previa_estorno(transferencia_id=ids[1], data=date(2026, 6, 20), motivo="lancada por engano")
        tf.confirmar(operation_id=op(210), previa=p, confirmacao=p.token_confirmacao)
    finally:
        repo.fechar()
    return caminho


@com_escritor_v1
def fx_funcionarios(caminho: Path) -> Path:
    """Funcionário com dois pagamentos e um estorno integral."""
    repo = _criar(caminho)
    try:
        fid = _montar(repo)
        svc = _servico(repo)
        _pagar(svc, fid, 10, data=date(2026, 6, 1), valor_centavos=4_000)
        pid = _pagar(svc, fid, 11, data=date(2026, 7, 1), valor_centavos=2_550).dados["pagamento_id"]
        est = ServicoEstornosFuncionarios(repo, hoje=lambda: HOJE)
        previa = est.previa_estorno(funcionario_id=fid, pagamento_id=pid, data=date(2026, 8, 1),
                                    motivo="Lancado por engano")
        est.registrar_estorno(operation_id=op(20), previa=previa)
    finally:
        repo.fechar()
    return caminho


FIXTURES = {"vazio": fx_vazio, "historico": fx_historico, "funcionarios": fx_funcionarios}


@com_escritor_v1
def criar_backup_f1(banco: Path, pasta: Path) -> Path:
    """Backup F1 pelo mecanismo atual (o mesmo escritor do 1.0.x). Devolve o caminho do manifesto."""
    repo = RepositorioSqlite.abrir(banco, relogio=relogio())
    try:
        return bk.criar_backup(repo, pasta, relogio=lambda: "2026-10-13T13:00:00+00:00")
    finally:
        repo.fechar()
