"""Verificação independente de B3.1 em transações SQLite sintéticas."""
import pytest

from tests.test_fin06a_s44c_transacao import amostra
from tests.apoio import migracao_sintetica


def test_b31_estado_legitimo_e_somente_leitura(amostra):
    from casa_v2.persistencia import verificacao_migracao
    con, f0, arquivos, antes = amostra
    migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    sql_antes = tuple(con.iterdump())
    con.execute("BEGIN")
    try:
        resultado = verificacao_migracao.conferir_evento_migracao(con, f0=f0)
        assert resultado.verificacoes == tuple(f"V{i}" for i in range(12))
        assert resultado.f0_conferido and resultado.digest_atual_verificado
        sem_f0 = verificacao_migracao.conferir_evento_migracao(con)
        assert not sem_f0.f0_conferido and sem_f0.digest_atual_verificado
    finally:
        con.execute("ROLLBACK")
    assert tuple(con.iterdump()) == sql_antes
    assert tuple(p.read_bytes() for p in arquivos) == antes


def test_b31_f0_invalido_nao_retorna_indicador(migrada):
    from dataclasses import replace
    con, f0 = migrada
    _recusa(con, "resultado_diverge_do_pedido", f0=replace(f0, digest_v1="f" * 64))


def test_b31_cabeca_meta_divergente_posicao(migrada):
    con, f0 = migrada
    con.execute("UPDATE meta SET cabeca_cadeia=? WHERE id=1", ("f" * 64,))
    _recusa(con, "posicao_inesperada", f0=f0)


def test_b31_falha_de_comparacao_historica_nao_retorna_indicador(migrada, monkeypatch):
    con, f0 = migrada
    def falhar(_con):
        raise RuntimeError("falha sintetica de leitura")
    monkeypatch.setattr(verificacao_migracao, "hash_de_linhas_v1", falhar)
    con.execute("BEGIN")
    try:
        with pytest.raises(RuntimeError, match="falha sintetica"):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_estrutura_e_precondicao_externa(migrada, monkeypatch):
    con, f0 = migrada
    class Divergente:
        valida = False
    monkeypatch.setattr(verificacao_migracao, "conferir_assinatura_v2", lambda _con: Divergente())
    con.execute("BEGIN")
    try:
        with pytest.raises(verificacao_migracao.PrecondicaoVerificacao, match="estrutura"):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_meta_ausente_e_precondicao_externa(migrada):
    con, f0 = migrada
    gatilhos = con.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='meta'").fetchall()
    for nome, _ in gatilhos:
        con.execute(f"DROP TRIGGER {nome}")
    try:
        con.execute("DELETE FROM meta WHERE id=1")
    finally:
        for _, sql in gatilhos:
            con.execute(sql)
    con.execute("BEGIN")
    try:
        with pytest.raises(verificacao_migracao.PrecondicaoVerificacao, match="metadados"):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_v10_recusa_detalhe_legado_aninhado(migrada):
    con, f0 = migrada
    elo = con.execute("SELECT seq FROM auditoria WHERE operation_id IS NOT NULL AND tipo<>? LIMIT 1", (TIPO,)).fetchone()
    if elo is None:
        pytest.skip("fixture vazia sem operação anterior")
    gatilhos = con.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='auditoria'").fetchall()
    for nome, _ in gatilhos:
        con.execute(f"DROP TRIGGER {nome}")
    try:
        detalhe = "[" * 50000 + "0" + "]" * 50000
        with pytest.raises(RecursionError):
            json.loads(detalhe)
        con.execute("UPDATE auditoria SET detalhe=? WHERE seq=?", (detalhe, elo[0]))
    finally:
        for _, sql in gatilhos:
            con.execute(sql)
    _recusa(con, "contagem_divergente", f0=f0)


def test_b31_objetos_v9_correspondem_ao_ddl_v2():
    from casa_v2.persistencia import esquema
    con = sqlite3.connect(":memory:")
    try:
        for sql in esquema.MIGRACOES[1]:
            con.execute(sql)
        antes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        colunas_antes = {r[1] for r in con.execute("PRAGMA table_info(entrada)")}
        for sql in esquema.MIGRACOES[2]:
            con.execute(sql)
        depois = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        colunas_depois = {r[1] for r in con.execute("PRAGMA table_info(entrada)")}
        assert sorted(depois - antes) == ["estorno_entrada", "remocao_cadastral"]
        assert sorted("entrada." + x for x in colunas_depois - colunas_antes) == ["entrada.corrige_id"]
    finally:
        con.close()


def test_b31_exige_instantaneo_transacional(amostra):
    from casa_v2.persistencia import verificacao_migracao
    con, f0, _arquivos, _antes = amostra
    with pytest.raises(ValueError, match="transacao"):
        verificacao_migracao.conferir_evento_migracao(con, f0=f0)


def test_b31_integrado_recusa_antes_de_commit(amostra, monkeypatch):
    from casa_v2.persistencia import verificacao_migracao
    con, f0, _arquivos, _antes = amostra
    def recusar(*args, **kwargs):
        raise verificacao_migracao.CadeiaInvalida("evento de migracao invalido (digest_divergente)")
    monkeypatch.setattr(verificacao_migracao, "conferir_evento_migracao", recusar)
    with pytest.raises(verificacao_migracao.CadeiaInvalida):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo='migracao_esquema'").fetchone()[0] == 0


# ---------------------------------------------------------------------------------------------------------------
# Matriz V0-V11 (contrato doc 05, 2A.3). Adulterações feitas FORA do escritor, em bancos sintéticos em memória:
# os gatilhos de imutabilidade são derrubados e recriados com o mesmo texto, e a cadeia pode ser reselada, o que
# reproduz o cenário "reescrita coerente" que o contrato declara (2A.5) e que só V0-V11 podem apontar.
# ---------------------------------------------------------------------------------------------------------------
import ast
import hashlib
import json
import sqlite3
from pathlib import Path

from casa_v2.persistencia import esquema as _esq
from casa_v2.persistencia.repositorio import CadeiaInvalida, selo_auditoria

OTHER = "e" * 64
TIPO = "migracao_esquema"


@pytest.fixture
def migrada(amostra):
    con, f0, arquivos, antes = amostra
    migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    return con, f0


def _canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _resultado(con):
    return json.loads(con.execute("SELECT resultado FROM operacao_registrada WHERE tipo=?", (TIPO,)).fetchone()[0])


def forjar(con, *, resultado=None, mut_detalhe=None, detalhe_bruto=None, hash_resultado=True, op_id=None, rh=None,
           anterior=None, revisao=None, reselar=True, mut_meta=None):
    """Reescreve o evento de migração já gravado. ``resultado`` é o TEXTO exato a gravar."""
    gat = con.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' "
                      "AND tbl_name IN ('auditoria','operacao_registrada','meta')").fetchall()
    op0, rh0, rev0, res0 = con.execute(
        "SELECT operation_id,request_hash,revisao,resultado FROM operacao_registrada WHERE tipo=?", (TIPO,)).fetchone()
    seq, rev, ger, tipo, _o, _r, det0, criado, ant0 = con.execute(
        "SELECT seq,revisao,geracao,tipo,operation_id,request_hash,detalhe,criado_em,anterior FROM auditoria "
        "WHERE tipo=?", (TIPO,)).fetchone()
    texto = res0 if resultado is None else resultado
    det = json.loads(det0)
    if hash_resultado:
        det["migracao"]["resultado_sha256"] = hashlib.sha256(texto.encode("utf-8")).hexdigest()
    if mut_detalhe:
        mut_detalhe(det)
    det_txt = detalhe_bruto if detalhe_bruto is not None else json.dumps(det, sort_keys=True)
    novo_op, novo_rh = op_id or op0, rh or rh0
    novo_ant = anterior or ant0
    nova_rev = rev if revisao is None else revisao
    con.execute("PRAGMA foreign_keys = OFF")
    for nome, _ in gat:
        con.execute(f"DROP TRIGGER {nome}")
    try:
        con.execute("UPDATE operacao_registrada SET operation_id=?, request_hash=?, resultado=?, revisao=? "
                    "WHERE operation_id=?", (novo_op, novo_rh, texto, nova_rev, op0))
        con.execute("UPDATE auditoria SET operation_id=?, request_hash=?, detalhe=?, anterior=?, revisao=? WHERE seq=?",
                    (novo_op, novo_rh, det_txt, novo_ant, nova_rev, seq))
        if reselar:
            h = selo_auditoria(novo_ant, nova_rev, ger, tipo, novo_op, novo_rh, det_txt, criado)
            con.execute("UPDATE auditoria SET hash=? WHERE seq=?", (h, seq))
            con.execute("UPDATE meta SET cabeca_cadeia=? WHERE id=1", (h,))
        if mut_meta:
            mut_meta(con)
    finally:
        for _, sql in gat:
            con.execute(sql)
        con.execute("PRAGMA foreign_keys = ON")


def _recusa(con, causa, **kw):
    antes = tuple(con.iterdump())
    con.execute("BEGIN")
    try:
        with pytest.raises(CadeiaInvalida, match=causa):
            verificacao_migracao.conferir_evento_migracao(con, **kw)
    finally:
        con.execute("ROLLBACK")
    assert tuple(con.iterdump()) == antes          # falha fechada e sem escrita
    assert not con.in_transaction


from casa_v2.persistencia import verificacao_migracao  # noqa: E402


def _com(**campos):
    def f(con, f0):
        r = _resultado(con)
        r.update(campos)
        forjar(con, resultado=_canon(r), mut_detalhe=lambda d: d["migracao"].update(
            {k: v for k, v in campos.items() if k in d["migracao"]}))
    return f


def _linhas_mais_um(con, f0):
    r = _resultado(con)
    r["linhas_por_tabela"]["fornecedor"] += 1
    forjar(con, resultado=_canon(r))


def _dup_chave(con, f0):
    t = con.execute("SELECT resultado FROM operacao_registrada WHERE tipo=?", (TIPO,)).fetchone()[0]
    forjar(con, resultado=t[:-1] + ',"formato":1}')


CASOS = [
    # (id, causa esperada, adulteração coerente com hash e cadeia reselados quando aplicável)
    ("V1_chave_extra", "detalhe_fora_do_contrato",
     lambda c, f0: forjar(c, mut_detalhe=lambda d: d.update({"extra": 1}))),
    ("V1_inseridos_nao_vazio", "detalhe_fora_do_contrato",
     lambda c, f0: forjar(c, mut_detalhe=lambda d: d["inseridos"].update({"entrada": 1}))),
    ("V1_migracao_sem_campo", "detalhe_fora_do_contrato",
     lambda c, f0: forjar(c, mut_detalhe=lambda d: d["migracao"].pop("digest_v2"))),
    ("V1_forma_nao_serializada_igual", "detalhe_fora_do_contrato",
     lambda c, f0: forjar(c, detalhe_bruto=json.dumps(json.loads(c.execute(
         "SELECT detalhe FROM auditoria WHERE tipo=?", (TIPO,)).fetchone()[0]), indent=1))),
    ("V2_resultado_vazio", "resultado_ausente", lambda c, f0: forjar(c, resultado="")),
    ("V2_resultado_grande", "resultado_tamanho", lambda c, f0: forjar(c, resultado="x" * 65537)),
    ("V3_hash_do_resultado", "resultado_adulterado",
     lambda c, f0: forjar(c, resultado=_canon({**_resultado(c), "digest_v2": OTHER}), hash_resultado=False)),
    ("V4_chave_duplicada", "resultado_ilegivel", _dup_chave),
    ("V4_numero_fracionario", "resultado_ilegivel",
     lambda c, f0: forjar(c, resultado=c.execute("SELECT resultado FROM operacao_registrada WHERE tipo=?",
                                                 (TIPO,)).fetchone()[0].replace('"formato":1', '"formato":1.0'))),
    ("V4_nan", "resultado_ilegivel",
     lambda c, f0: forjar(c, resultado=c.execute("SELECT resultado FROM operacao_registrada WHERE tipo=?",
                                                 (TIPO,)).fetchone()[0].replace('"formato":1', '"formato":NaN'))),
    ("V4_nao_json", "resultado_ilegivel", lambda c, f0: forjar(c, resultado="nao e json")),
    ("V5_formato_bool", "resultado_fora_do_contrato",
     lambda c, f0: forjar(c, resultado=_canon({**_resultado(c), "formato": True}))),
    ("V5_chave_extra", "resultado_fora_do_contrato",
     lambda c, f0: forjar(c, resultado=_canon({**_resultado(c), "extra": 1}))),
    ("V5_tabela_faltando", "resultado_fora_do_contrato",
     lambda c, f0: forjar(c, resultado=_canon({**_resultado(c), "linhas_por_tabela": {"conta": 0}}))),
    ("V5_contagem_negativa", "resultado_fora_do_contrato", lambda c, f0: forjar(
        c, resultado=_canon({**_resultado(c), "linhas_por_tabela": {**_resultado(c)["linhas_por_tabela"], "conta": -1}}))),
    ("V5_lista_desordenada", "resultado_fora_do_contrato",
     lambda c, f0: forjar(c, resultado=_canon({**_resultado(c), "tabelas_criadas": ["remocao_cadastral", "estorno_entrada"]}))),
    ("V6_nao_canonico", "resultado_nao_canonico",
     lambda c, f0: forjar(c, resultado=json.dumps(_resultado(c), sort_keys=True, indent=1))),
    ("V7_detalhe_diverge", "resultado_diverge_do_detalhe",
     lambda c, f0: forjar(c, mut_detalhe=lambda d: d["migracao"].update({"digest_v2": OTHER}))),
    ("V8_pedido_digest_v1_coerente_sem_rh", "resultado_diverge_do_pedido", _com(digest_v1=OTHER)),
    ("V8_cabeca_fonte", "resultado_diverge_do_pedido", _com(cabeca_fonte=OTHER)),
    ("V8_request_hash_trocado", "resultado_diverge_do_pedido", lambda c, f0: forjar(c, rh=OTHER)),
    ("V8_operation_id", "operation_id_inesperado",
     lambda c, f0: forjar(c, op_id="00000000-0000-5000-8000-000000000000")),
    ("V8_anterior", "posicao_inesperada", lambda c, f0: forjar(c, anterior=OTHER)),
    ("V8_revisao", "posicao_inesperada", lambda c, f0: forjar(c, revisao=f0.revisao + 2)),
    ("V9_listas", "resultado_diverge_da_versao", lambda c, f0: forjar(
        c, resultado=_canon({**_resultado(c), "tabelas_criadas": ["estorno_entrada"]}))),
    ("V9_colunas", "resultado_diverge_da_versao", lambda c, f0: forjar(
        c, resultado=_canon({**_resultado(c), "colunas_acrescentadas": ["entrada.outra"]}))),
    ("V10_contagem", "contagem_divergente", _linhas_mais_um),
    ("V11_digest_v2", "digest_divergente", lambda c, f0: forjar(
        c, resultado=_canon({**_resultado(c), "digest_v2": OTHER}), mut_detalhe=lambda d: d["migracao"].update(
            {"digest_v2": OTHER}))),
]


@pytest.mark.parametrize("caso", CASOS, ids=[c[0] for c in CASOS])
def test_b31_violacao_individual_e_recusada_com_causa_propria(migrada, caso):
    con, f0 = migrada
    _id, causa, forjar_caso = caso
    forjar_caso(con, f0)
    _recusa(con, causa, f0=f0)


@pytest.mark.parametrize("caso", [c for c in CASOS if not c[0].startswith("V11")], ids=lambda c: c[0])
def test_b31_violacao_e_recusada_tambem_sem_f0(migrada, caso):
    con, f0 = migrada
    caso[2](con, f0)
    _recusa(con, caso[1])


def test_b31_v8_forja_totalmente_coerente_so_e_pega_com_f0(migrada):
    """digest_v1 forjado com request_hash recalculado passa V0-V10 (limite declarado em 2A.5); F0 o recusa."""
    from casa_v2.persistencia.migracao_evento import hash_pedido_migracao
    con, f0 = migrada
    inst = f0.installation_id
    r = _resultado(con)
    r["digest_v1"] = OTHER
    rh = hash_pedido_migracao(inst, f0.geracao, f0.revisao, f0.cabeca, OTHER)
    forjar(con, resultado=_canon(r), mut_detalhe=lambda d: d["migracao"].update({"digest_v1": OTHER}), rh=rh)
    con.execute("BEGIN")
    try:
        assert verificacao_migracao.conferir_evento_migracao(con).verificacoes[-1] == "V11"
    finally:
        con.execute("ROLLBACK")
    _recusa(con, "resultado_diverge_do_pedido", f0=f0)


def test_b31_v0_par_ausente_e_duplicado(migrada):
    con, f0 = migrada
    gat = con.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name='operacao_registrada'").fetchall()
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("DROP TRIGGER op_reg_sem_delete")
    con.execute("DELETE FROM operacao_registrada WHERE tipo=?", (TIPO,))
    con.execute(gat[1][0] if "DELETE" in gat[1][0] else gat[0][0])
    con.execute("PRAGMA foreign_keys = ON")
    _recusa(con, "evento_sem_par", f0=f0)


def test_b31_v0_evento_duplicado(migrada):
    con, f0 = migrada
    con.execute("PRAGMA foreign_keys = OFF")
    con.execute("INSERT INTO operacao_registrada (operation_id,tipo,request_hash,revisao,resultado) "
                "SELECT '11111111-1111-5111-8111-111111111111',tipo,request_hash,revisao,resultado "
                "FROM operacao_registrada WHERE tipo=?", (TIPO,))
    con.execute("PRAGMA foreign_keys = ON")
    _recusa(con, "evento_duplicado", f0=f0)


def test_b31_v2_resultado_nulo_nao_existe_com_esquema_integro(migrada):
    con, f0 = migrada
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("PRAGMA trusted_schema = OFF")
        con.execute("UPDATE operacao_registrada SET resultado = NULL WHERE tipo=?", (TIPO,))


def test_b31_banco_v1_original_nao_e_suportado(amostra):
    con, f0, _a, _b = amostra            # banco V1 ainda sem evento
    con.execute("BEGIN")
    try:
        with pytest.raises(verificacao_migracao.PrecondicaoVerificacao, match="versao"):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_versao_futura_nao_e_suportada(migrada):
    con, f0 = migrada
    con.execute("PRAGMA user_version = 3")
    con.execute("BEGIN")
    try:
        with pytest.raises(verificacao_migracao.PrecondicaoVerificacao, match="versao"):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_v2_sem_evento_exigido():
    from casa_v2.persistencia import esquema
    con = sqlite3.connect(":memory:", isolation_level=None)
    for v in (1, 2):
        for sql in esquema.MIGRACOES[v]:
            con.execute(sql)
    con.execute("PRAGMA user_version = 2")
    _recusa(con, "evento_sem_par")
    con.close()


def test_b31_depois_do_uso_so_v0_a_v10_e_f0_nao_conferido(migrada, monkeypatch, tmp_path):
    from casa_v2.persistencia.repositorio import RepositorioSqlite
    from casa_v2.persistencia import testemunha
    from tests.apoio import gerador
    from tests.conftest import semear
    con, f0 = migrada
    monkeypatch.setattr(testemunha, "gravar", lambda *args: None)
    repo = RepositorioSqlite(tmp_path / "nao_usado.sqlite", con)
    if con.execute("SELECT count(*) FROM conta").fetchone()[0] == 0:
        semear(repo, gerador.com_obrigacoes(3))
    else:
        from casa_v2.aplicacao.movimentacoes import ServicoMovimentacoes
        from datetime import date
        from tests.conftest import op
        svc = ServicoMovimentacoes(repo, hoje=lambda: date(2026, 10, 13))
        svc.registrar_entrada(operation_id=op(987), conta_id=gerador.uid("conta0"), meio_id=gerador.uid("pix"),
                               data=date(2026, 8, 1), valor_centavos=123, descricao="sintetico")
    con.execute("BEGIN")
    try:
        r = verificacao_migracao.conferir_evento_migracao(con)
        r_com_f0 = verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")
    assert r.verificacoes == tuple(f"V{i}" for i in range(11)) and r.digest_atual_verificado is False
    assert not r.f0_conferido and not r_com_f0.f0_conferido and not r_com_f0.digest_atual_verificado


def test_b31_erro_de_leitura_nao_vira_aprovacao(migrada):
    con, f0 = migrada
    gat = con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='operacao_registrada'").fetchall()
    for (nome,) in gat:
        con.execute(f"DROP TRIGGER {nome}")
    con.execute("DROP TABLE operacao_registrada")
    con.execute("BEGIN")
    try:
        with pytest.raises(sqlite3.Error):
            verificacao_migracao.conferir_evento_migracao(con, f0=f0)
    finally:
        con.execute("ROLLBACK")


def test_b31_v10_conta_inseridos_de_todos_os_elos_anteriores(migrada):
    con, f0 = migrada
    r = _resultado(con)
    esperado = sum(r["linhas_por_tabela"].values())
    soma = 0
    for (det,) in con.execute("SELECT detalhe FROM auditoria WHERE tipo<>? AND operation_id IS NOT NULL", (TIPO,)):
        soma += sum(json.loads(det)["inseridos"].values())
    assert soma == esperado


# ---------------------------------------------------------------- independência entre escritor e verificador
def test_verificador_nao_importa_o_escritor_nem_o_modulo_de_identidade():
    fonte = Path(verificacao_migracao.__file__).read_text(encoding="utf-8")
    importados = set()
    for no in ast.walk(ast.parse(fonte)):
        if isinstance(no, ast.ImportFrom):
            importados.add((no.module or "").split(".")[-1] if no.level else no.module)
            importados |= {a.name for a in no.names}
        elif isinstance(no, ast.Import):
            importados |= {a.name for a in no.names}
    assert not importados & {"migracao_evento", "migracao_sintetica", "_acrescentar_auditoria", "_conferir",
                             "identidade_migracao", "hash_pedido_migracao", "_resultado_e_ledger", "transformar"}


def test_escritor_defeituoso_e_pego_pelo_verificador_com_rollback(amostra, monkeypatch):
    """Anula a autoconferência do protótipo e faz o escritor gravar uma contagem errada: só B3.1 impede o COMMIT."""
    con, f0, _arquivos, _antes = amostra
    original = migracao_sintetica._resultado_e_ledger

    def torto(c, f):
        r = dict(original(c, f))
        lp = dict(r["linhas_por_tabela"])
        lp["fornecedor"] += 1
        r["linhas_por_tabela"] = lp
        return r
    monkeypatch.setattr(migracao_sintetica, "_conferir", lambda *a, **k: None)
    monkeypatch.setattr(migracao_sintetica, "_resultado_e_ledger", torto)
    with pytest.raises(CadeiaInvalida, match="contagem_divergente"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo=?", (TIPO,)).fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM operacao_registrada WHERE tipo=?", (TIPO,)).fetchone()[0] == 0
    assert not con.in_transaction


def test_escritor_com_digest_v2_errado_e_pego_pelo_verificador(amostra, monkeypatch):
    con, f0, _a, _b = amostra
    original = migracao_sintetica._resultado_e_ledger
    monkeypatch.setattr(migracao_sintetica, "_conferir", lambda *a, **k: None)
    monkeypatch.setattr(migracao_sintetica, "_resultado_e_ledger", lambda c, f: {**original(c, f), "digest_v2": OTHER})
    with pytest.raises(CadeiaInvalida, match="digest_divergente"):
        migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert con.execute("PRAGMA user_version").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM auditoria WHERE tipo=?", (TIPO,)).fetchone()[0] == 0


def test_verificacao_pos_commit_le_o_estado_confirmado(amostra, monkeypatch):
    con, f0, _a, _b = amostra
    chamadas = []
    real = verificacao_migracao.conferir_evento_migracao

    def espiao(c, **kw):
        chamadas.append((c.in_transaction, c.execute("PRAGMA user_version").fetchone()[0]))
        return real(c, **kw)
    monkeypatch.setattr(verificacao_migracao, "conferir_evento_migracao", espiao)
    res = migracao_sintetica.transformar(con, f0, relogio=lambda: "2026-01-01")
    assert chamadas == [(True, 2), (True, 2)] and res.promovivel is False and res.b4_verificado is False
    assert not con.in_transaction


def test_b31_cadeia_nao_reselada_e_recusada(migrada):
    """Alteração fora do selo (criado_em) com V0-V10 intactos: só a cadeia de auditoria a detecta."""
    con, f0 = migrada
    gat = con.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='auditoria'").fetchall()
    for nome, _ in gat:
        con.execute(f"DROP TRIGGER {nome}")
    con.execute("UPDATE auditoria SET criado_em = 'adulterado' WHERE tipo=?", (TIPO,))
    for _, sql in gat:
        con.execute(sql)
    _recusa(con, "hash nao confere", f0=f0)


def test_b31_v9_assinatura_v2_forjada_e_coerente_so_falha_na_constante(migrada):
    """Resultado, detalhe e request_hash coerentes com uma assinatura V2 falsa: só a constante do contrato a recusa."""
    from casa_v2.persistencia.legado_v1.verificacao import SHA_ASSINATURA_V1
    con, f0 = migrada
    r = _resultado(con)
    r["assinatura_v2"] = OTHER
    pedido = {"tipo": TIPO, "de": 1, "para": 2, "installation_id": f0.installation_id, "geracao": f0.geracao,
              "revisao_fonte": f0.revisao, "cabeca_fonte": f0.cabeca, "digest_v1": f0.digest_v1,
              "assinatura_v1": SHA_ASSINATURA_V1, "assinatura_v2": OTHER}
    rh = hashlib.sha256(_canon(pedido).encode("ascii")).hexdigest()
    forjar(con, resultado=_canon(r), mut_detalhe=lambda d: d["migracao"].update({"assinatura_v2": OTHER}), rh=rh)
    _recusa(con, "resultado_diverge_da_versao", f0=f0)
