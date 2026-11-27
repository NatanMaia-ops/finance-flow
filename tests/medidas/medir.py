"""Medição de desempenho da POC (não é teste: grava evidence/medidas.json). Dados sintéticos, disco local temporário.

Uso: python -B tests/medidas/medir.py [saida.json]
Mede por N (compromissos): carga inicial, abertura+leitura do Ledger, criar_obrigacao, registrar_pagamento (p50/p95/max
de REPS repetições, cada uma é uma transação completa com validate_ledger do Ledger inteiro), posicao, backup+verificação
e tamanho do arquivo. Relógio de parede (perf_counter); sem aquecimento descartado, para não esconder a primeira chamada.
"""
import json
import statistics
import sys
import tempfile
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

from casa_v2.aplicacao.servicos import ServicoFinanceiro, hash_pedido  # noqa: E402
from casa_v2.persistencia import backup as bk  # noqa: E402
from casa_v2.persistencia.repositorio import RepositorioSqlite  # noqa: E402
from tests.apoio import gerador as g  # noqa: E402

REPS = 30
TAMANHOS = (100, 1000, 5000)


def cronometrar(f):
    t = time.perf_counter()
    r = f()
    return time.perf_counter() - t, r


def resumo(xs):
    xs = sorted(xs)
    return {"n": len(xs), "p50_ms": round(statistics.median(xs) * 1000, 1),
            "p95_ms": round(xs[max(0, int(len(xs) * 0.95) - 1)] * 1000, 1), "max_ms": round(xs[-1] * 1000, 1)}


def medir(n):
    pasta = Path(tempfile.mkdtemp(prefix=f"casa-v2-medida-{n}-"))
    banco = pasta / "v2.sqlite"
    ledger = g.com_obrigacoes(n)
    out = {"compromissos": n, "pagamentos": len(ledger.pagamentos)}
    repo = RepositorioSqlite.criar(banco, data_corte=g.CORTE)
    t, _ = cronometrar(lambda: repo.executar(operation_id=g.uid("carga"), tipo="carga_sintetica",
                                             request_hash=hash_pedido("carga", {"n": n}),
                                             transformar=lambda antigo: (ledger, {})))
    out["carga_inicial_s"] = round(t, 3)
    repo.fechar()
    t, repo = cronometrar(lambda: RepositorioSqlite.abrir(banco))
    t2, _ = cronometrar(repo.carregar)
    out["abrir_ms"] = round(t * 1000, 1)
    out["carregar_ledger_ms"] = round(t2 * 1000, 1)
    svc = ServicoFinanceiro(repo)
    tempos_ob, tempos_pg, ids = [], [], []
    for i in range(REPS):
        dt, r = cronometrar(lambda i=i: svc.criar_obrigacao(
            operation_id=g.uid(f"m-ob{i}"), data_origem=date(2026, 5, 1), fornecedor_id=g.uid("forn0"),
            categoria_id=g.uid("cat0"), descricao=f"M{i}", valor_original=Decimal("1000.00"),
            vencimento=date(2026, 6, 1), condicao="30"))
        tempos_ob.append(dt)
        ids.append(r.dados["obrigacao_id"])
    for i, oid in enumerate(ids):
        dt, _ = cronometrar(lambda i=i, oid=oid: svc.registrar_pagamento(
            operation_id=g.uid(f"m-pg{i}"), obrigacao_id=oid, data=date(2026, 5, 10), conta_id=g.uid("conta0"),
            meio_id=g.uid("pix"), valor=Decimal("250.00")))
        tempos_pg.append(dt)
    tempos_replay = []
    for i in range(REPS):
        dt, r = cronometrar(lambda i=i: svc.criar_obrigacao(
            operation_id=g.uid(f"m-ob{i}"), data_origem=date(2026, 5, 1), fornecedor_id=g.uid("forn0"),
            categoria_id=g.uid("cat0"), descricao=f"M{i}", valor_original=Decimal("1000.00"),
            vencimento=date(2026, 6, 1), condicao="30"))
        assert r.replay
        tempos_replay.append(dt)
    out["criar_obrigacao"] = resumo(tempos_ob)
    out["registrar_pagamento"] = resumo(tempos_pg)
    out["repeticao_idempotente"] = resumo(tempos_replay)
    tp, pos = cronometrar(lambda: svc.posicao(date(2026, 10, 13)))
    out["posicao_ms"] = round(tp * 1000, 1)
    out["pendencias_na_posicao"] = len(pos["pendencias"])
    tb, m = cronometrar(lambda: bk.criar_backup(repo, pasta / "bk"))
    tv, _ = cronometrar(lambda: bk.verificar_backup(m))
    out["backup_s"] = round(tb, 3)
    out["verificar_backup_s"] = round(tv, 3)
    repo.fechar()
    out["tamanho_banco_kb"] = round(banco.stat().st_size / 1024, 1)
    out["tamanho_backup_kb"] = round(m.with_suffix(".sqlite").stat().st_size / 1024, 1)
    return out


if __name__ == "__main__":
    destino = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "evidence" / "medidas.json"
    resultados = {"python": sys.version.split()[0], "sqlite": __import__("sqlite3").sqlite_version, "reps": REPS,
                  "cenarios": []}
    for n in TAMANHOS:
        r = medir(n)
        resultados["cenarios"].append(r)
        print(json.dumps(r), flush=True)
    destino.write_text(json.dumps(resultados, indent=1, sort_keys=True) + "\n", encoding="utf-8")
