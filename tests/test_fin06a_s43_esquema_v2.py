"""FIN-06A S4.3: esquema SQLite 2 (estrutura e contratos mínimos). Só dados sintéticos, sempre em pasta temporária.

Cobre: criação de banco novo no esquema 2; ``MIGRACOES[1]`` congelada e ``MIGRACOES[2]`` literal; ``entrada.corrige_id``;
``estorno_entrada`` e ``remocao_cadastral`` (restrições, gatilhos, FK); guardas do domínio; imutabilidade e auditoria;
compatibilidade com o histórico do esquema 1 (contrato, leitores, assinatura dourada, bancos e backups do escritor 1);
pinos por versão; e falha sem escrita. Não existe migrador do esquema 1 para o 2 (S4.4): a migração 2 é aplicada aqui só
como teste, em cópia temporária, para provar o DDL.
"""
import dataclasses
import hashlib
import json
import shutil
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from casa_v2.dominio import calculations, domain
from casa_v2.persistencia import assinatura as asg
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import canonico, esquema
from casa_v2.persistencia import identificacao as idf
from casa_v2.persistencia.legado_v1 import contrato, verificacao as vf
from casa_v2.persistencia.legado_v1.leitor import hash_de_linhas_v1
from casa_v2.persistencia.repositorio import EsquemaInvalido, RepositorioSqlite
from tests import test_dominio_reaproveitado as pinos
from tests.apoio import fixtures_v1 as fx
from tests.apoio import gerador as g
from tests.apoio.escritor_v1 import escritor_v1
from tests.conftest import semear

DDL_V2_MIGRACAO_2_DOURADO = "521439950b0cc8ece94ed02ca547e453126bfd31c87325cb4e81620f37716589"
DDL_V1_DOURADO = "31e03bf7f53a491756ceb3b91f112a8792c1758515b0c360b837ba5797634e78"
DOURADO_V1 = "cb9f1244fb75e78c6c949c97353f0a37d7e86ab8af2127eeab03e6ca00062e56"
U1, U2, U3 = "1" * 36, "2" * 36, "3" * 36


def _sha(instrucoes) -> str:
    return hashlib.sha256("\n".join(instrucoes).encode()).hexdigest()


def _con(caminho) -> sqlite3.Connection:
    con = sqlite3.connect(caminho, isolation_level=None)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def _objetos(con) -> dict[str, tuple[str, str]]:
    return {n: (t, s) for n, t, s in con.execute("SELECT name, type, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}


def _v1_em_memoria() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.execute("PRAGMA foreign_keys = ON")
    for s in contrato.DDL:
        con.execute(s)
    return con


# ================================================================== versão, migrações e contratos (T-S43-01)

def test_versao_do_esquema_e_as_duas_migracoes():
    assert esquema.VERSAO_ESQUEMA == 2
    assert tuple(esquema.MIGRACOES) == (1, 2)
    assert esquema.MIGRACOES[1] is esquema.MIGRACAO_1 and esquema.MIGRACOES[2] is esquema.MIGRACAO_2


def test_migracao_1_e_literal_congelada_e_igual_ao_contrato_do_esquema_1():
    assert esquema.MIGRACOES[1] == contrato.DDL
    assert len(esquema.MIGRACOES[1]) == 35
    assert _sha(esquema.MIGRACOES[1]) == DDL_V1_DOURADO
    # nada nela depende do esquema vivo: não contém as estruturas do esquema 2
    texto = "\n".join(esquema.MIGRACOES[1])
    assert "remocao_cadastral" not in texto and "estorno_entrada" not in texto
    assert "corrige_id" in texto  # as de pagamento e transferência, que já existiam


def test_migracao_2_tem_sete_instrucoes_e_nenhum_indice_unico_parcial_da_migracao_de_esquema():
    m2 = esquema.MIGRACOES[2]
    assert len(m2) == 7
    assert sum(s.startswith("ALTER TABLE entrada ADD COLUMN corrige_id") for s in m2) == 1
    assert sum(s.startswith("CREATE TABLE") for s in m2) == 2
    assert sum(s.startswith("CREATE TRIGGER") for s in m2) == 4
    assert not any("INDEX" in s.upper() for s in m2)           # DA-4(a): sem índice único parcial
    assert not any("migracao_esquema" in s for s in m2)
    assert _sha(m2) == DDL_V2_MIGRACAO_2_DOURADO          # valor fixado: mudar a migração 2 exige decisão e nova migração


def test_migracao_2_nao_e_derivada_de_tabelas_mas_confere_com_a_derivacao_das_tabelas_novas():
    por = esquema.POR_NOME
    assert esquema.MIGRACOES[2][1] == esquema.ddl_tabela(por["estorno_entrada"])
    assert esquema.MIGRACOES[2][2] == esquema.ddl_tabela(por["remocao_cadastral"])
    assert list(esquema.MIGRACOES[2][3:5]) == esquema.ddl_imutabilidade(por["estorno_entrada"])
    assert list(esquema.MIGRACOES[2][5:7]) == esquema.ddl_imutabilidade(por["remocao_cadastral"])


def test_tabelas_do_esquema_1_sao_o_prefixo_e_so_entrada_ganhou_coluna_no_fim():
    n = len(contrato.TABELAS_V1)
    assert [t.nome for t in esquema.TABELAS[:n]] == [t[0] for t in contrato.TABELAS_V1]
    assert [t.nome for t in esquema.TABELAS[n:]] == ["estorno_entrada", "remocao_cadastral"]
    entrada = esquema.POR_NOME["entrada"]
    assert entrada.colunas[-1].nome == "corrige_id" and entrada.colunas[-1].anulavel
    assert entrada.colunas[-1].ref == "entrada" and entrada.imutavel


def test_replay_da_migracao_2_sobre_o_esquema_1_equivale_ao_banco_novo_do_esquema_vivo(tmp_path):
    novo = tmp_path / "novo.sqlite"
    RepositorioSqlite.criar(novo, data_corte=date(2026, 1, 1)).fechar()
    mem = _v1_em_memoria()
    for s in esquema.MIGRACOES[2]:
        mem.execute(s)
    con = _con(novo)
    try:
        a, b = _objetos(con), _objetos(mem)
        assert set(a) == set(b)
        for nome in a:
            assert a[nome] == b[nome], nome
    finally:
        con.close()
        mem.close()


def test_derivacao_das_tabelas_vivas_e_estruturalmente_igual_ao_replay():
    """O DDL derivado de TABELAS (referência) e o das migrações têm as mesmas colunas, chaves e gatilhos."""
    derivado = sqlite3.connect(":memory:", isolation_level=None)
    for s in esquema.todas_as_instrucoes():
        derivado.execute(s)
    replay = _v1_em_memoria()
    for s in esquema.MIGRACOES[2]:
        replay.execute(s)
    try:
        for t in esquema.TABELAS:
            for pragma in ("table_info", "foreign_key_list"):
                a = derivado.execute(f"PRAGMA {pragma}({t.nome})").fetchall()
                b = replay.execute(f"PRAGMA {pragma}({t.nome})").fetchall()
                if pragma == "foreign_key_list":
                    a, b = sorted(a, key=lambda r: r[3]), sorted(b, key=lambda r: r[3])
                    a, b = [r[2:] for r in a], [r[2:] for r in b]
                assert a == b, (t.nome, pragma)
        nomes = lambda c: {n for (n,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}  # noqa: E731
        assert nomes(derivado) == nomes(replay)
    finally:
        derivado.close()
        replay.close()


def test_documentacao_regenerada_menciona_o_esquema_2_e_a_restricao_composta():
    doc = esquema.gerar_documentacao()
    assert "(versão 2)" in doc and "## remocao_cadastral (imutável)" in doc and "## estorno_entrada (imutável)" in doc
    assert "UNIQUE (tabela, registro_id)" in doc and "corrige_id" in doc
    assert (Path(__file__).resolve().parent.parent / "docs" / "ESQUEMA.md").read_text(encoding="utf-8") == doc


# ================================================================== banco novo (T-S43-02)

def test_banco_novo_nasce_no_esquema_2_com_as_estruturas_novas(repo, banco):
    repo.fechar()
    con = _con(banco)
    try:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 2
        assert con.execute("PRAGMA application_id").fetchone()[0] == esquema.APPLICATION_ID
        objetos = _objetos(con)
        assert {"estorno_entrada", "remocao_cadastral"} <= set(objetos)
        colunas = [r[1] for r in con.execute("PRAGMA table_info(entrada)")]
        assert colunas[-1] == "corrige_id"
        rc = [(r[1], r[2], r[3]) for r in con.execute("PRAGMA table_info(remocao_cadastral)")]
        assert rc == [("seq", "INTEGER", 0), ("id", "TEXT", 1), ("tabela", "TEXT", 1), ("registro_id", "TEXT", 1),
                      ("data", "TEXT", 1), ("motivo", "TEXT", 1), ("origem", "TEXT", 0)]
        assert [r[1] for r in con.execute("PRAGMA table_info(estorno_entrada)")] == \
            ["seq", "id", "entrada_id", "data", "valor", "motivo", "origem"]
        assert all(con.execute("SELECT strict FROM pragma_table_list(?)", (t,)).fetchone()[0] == 1
                   for t in ("estorno_entrada", "remocao_cadastral", "entrada"))
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("SELECT count(*) FROM estorno_entrada").fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM remocao_cadastral").fetchone()[0] == 0
    finally:
        con.close()


def test_banco_novo_registra_o_esquema_2_na_auditoria_e_reabre(repo, banco):
    ultimo = repo.carregar()
    assert ultimo.ledger.estornos_entrada == () and ultimo.ledger.remocoes == ()
    repo.fechar()
    con = _con(banco)
    try:
        tipo, detalhe = con.execute("SELECT tipo, detalhe FROM auditoria WHERE revisao = 0").fetchone()
        assert tipo == "criacao" and json.loads(detalhe) == {"esquema": 2}
    finally:
        con.close()
    with RepositorioSqlite.abrir(banco) as reaberto:
        assert reaberto.verificar_integridade()["integrity_check"] == ["ok"]


def test_gatilhos_do_esquema_1_foram_preservados_e_os_novos_existem(repo, banco):
    repo.fechar()
    con = _con(banco)
    try:
        v2 = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    finally:
        con.close()
    v1 = {s.split()[2] for s in contrato.DDL if s.startswith("CREATE TRIGGER")}
    assert len(v1) == 19 and v1 <= v2
    assert v2 - v1 == {"estorno_entrada_sem_update", "estorno_entrada_sem_delete",
                       "remocao_cadastral_sem_update", "remocao_cadastral_sem_delete"}


# ================================================================== restrições e rejeições estruturais (T-S43-03)

def _inserir_conta_meio_entrada(con, seq=1, entrada_id=U1):
    con.execute("INSERT INTO conta (seq,id,nome,tipo,saldo_abertura,data_abertura,ativo) "
                "VALUES (1,?,?,?,0,'2026-01-01',1)", (U2, "c", "t"))
    con.execute("INSERT INTO meio (seq,id,nome,natureza,ativo,tipo_instrumento) VALUES (1,?,?,?,1,?)",
                (U3, "m", "ambos", "comum"))
    con.execute("INSERT INTO entrada (seq,id,data,conta_id,meio_id,valor,descricao,observacao,estado) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (seq, entrada_id, "2026-02-01", U2, U3, 100, "d", "", "efetivo"))


RC = "INSERT INTO remocao_cadastral (seq,id,tabela,registro_id,data,motivo,origem) VALUES (?,?,?,?,?,?,?)"
ET = "INSERT INTO estorno_entrada (seq,id,entrada_id,data,valor,motivo,origem) VALUES (?,?,?,?,?,?,?)"


@pytest.fixture
def v2(tmp_path):
    caminho = tmp_path / "v2.sqlite"
    RepositorioSqlite.criar(caminho, data_corte=date(2026, 1, 1)).fechar()
    con = _con(caminho)
    yield con
    con.close()


REJEICOES = [
    ("remocao_id_curto", RC, (1, "curto", "conta", U1, "2026-02-01", "m", None)),
    ("remocao_tabela_fora_do_enum", RC, (1, U1, "pagamento", U2, "2026-02-01", "m", None)),
    ("remocao_tabela_nula", RC, (1, U1, None, U2, "2026-02-01", "m", None)),
    ("remocao_registro_id_curto", RC, (1, U1, "conta", "x", "2026-02-01", "m", None)),
    ("remocao_registro_id_nulo", RC, (1, U1, "conta", None, "2026-02-01", "m", None)),
    ("remocao_data_invalida", RC, (1, U1, "conta", U2, "01/02/2026", "m", None)),
    ("remocao_data_nula", RC, (1, U1, "conta", U2, None, "m", None)),
    ("remocao_motivo_nulo", RC, (1, U1, "conta", U2, "2026-02-01", None, None)),
    ("estorno_valor_zero", ET, (1, U1, U2, "2026-02-01", 0, "m", None)),
    ("estorno_valor_negativo", ET, (1, U1, U2, "2026-02-01", -5, "m", None)),
    ("estorno_valor_real", ET, (1, U1, U2, "2026-02-01", 1.5, "m", None)),
    ("estorno_data_invalida", ET, (1, U1, U2, "2026-13-01", 10, "m", None)),
    ("estorno_entrada_id_curto", ET, (1, U1, "x", "2026-02-01", 10, "m", None)),
    ("estorno_motivo_nulo", ET, (1, U1, U2, "2026-02-01", 10, None, None)),
    ("estorno_id_curto", ET, (1, "x", U2, "2026-02-01", 10, "m", None)),
]


@pytest.mark.parametrize("nome,sql,args", REJEICOES, ids=[c[0] for c in REJEICOES])
def test_banco_recusa_linha_fora_do_contrato_nas_tabelas_novas(v2, nome, sql, args):
    with pytest.raises(sqlite3.IntegrityError):
        v2.execute(sql, args)
    for t in ("remocao_cadastral", "estorno_entrada"):
        assert v2.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0


def test_unicidade_de_tabela_e_registro_id_e_do_id(v2):
    v2.execute(RC, (1, U1, "conta", U2, "2026-02-01", "m", None))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        v2.execute(RC, (2, U3, "conta", U2, "2026-02-02", "outra", None))      # mesmo (tabela, registro_id)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        v2.execute(RC, (2, U1, "meio", U2, "2026-02-02", "m", None))           # mesmo id
    v2.execute(RC, (2, U3, "meio", U2, "2026-02-02", "m", None))               # mesmo registro_id em outra tabela: ok
    assert v2.execute("SELECT count(*) FROM remocao_cadastral").fetchone()[0] == 2


def test_remocao_aceita_cada_tabela_do_enum_e_nao_tem_fk_polimorfica(v2):
    for i, t in enumerate(("fornecedor", "categoria", "conta", "meio", "funcionario"), start=1):
        v2.execute(RC, (i, f"{i}" * 36, t, "9" * 36, "2026-02-01", "m", None))  # alvo inexistente: sem FK por desenho
    v2.execute("BEGIN")
    v2.execute("COMMIT")
    assert v2.execute("PRAGMA foreign_key_check").fetchall() == []


def test_fk_de_estorno_entrada_e_verificada_no_commit(v2):
    v2.execute("BEGIN")
    v2.execute(ET, (1, U1, U2, "2026-02-01", 10, "m", None))                   # entrada inexistente
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        v2.execute("COMMIT")
    v2.execute("ROLLBACK")
    assert v2.execute("SELECT count(*) FROM estorno_entrada").fetchone()[0] == 0


def test_estorno_entrada_com_entrada_existente_e_aceito_pela_estrutura(v2):
    v2.execute("BEGIN")
    _inserir_conta_meio_entrada(v2)
    v2.execute(ET, (1, "4" * 36, U1, "2026-02-02", 100, "m", None))
    v2.execute("COMMIT")
    assert v2.execute("SELECT entrada_id FROM estorno_entrada").fetchone() == (U1,)


def test_entrada_corrige_id_e_nula_por_padrao_tem_fk_e_tamanho(v2):
    v2.execute("BEGIN")
    _inserir_conta_meio_entrada(v2)
    v2.execute("COMMIT")
    assert v2.execute("SELECT corrige_id FROM entrada").fetchone() == (None,)
    ins = ("INSERT INTO entrada (seq,id,data,conta_id,meio_id,valor,descricao,observacao,estado,corrige_id) "
           "VALUES (2,?,?,?,?,?,?,?,?,?)")
    with pytest.raises(sqlite3.IntegrityError):                                   # tamanho
        v2.execute(ins, ("5" * 36, "2026-02-03", U2, U3, 100, "d", "", "efetivo", "curto"))
    v2.execute("BEGIN")
    v2.execute(ins, ("5" * 36, "2026-02-03", U2, U3, 100, "d", "", "efetivo", "6" * 36))   # original inexistente
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        v2.execute("COMMIT")
    v2.execute("ROLLBACK")
    v2.execute("BEGIN")
    v2.execute(ins, ("5" * 36, "2026-02-03", U2, U3, 100, "d", "", "efetivo", U1))          # aponta para a original
    v2.execute("COMMIT")
    assert v2.execute("SELECT corrige_id FROM entrada WHERE seq = 2").fetchone() == (U1,)


# ================================================================== imutabilidade e auditoria (T-S43-04)

@pytest.mark.parametrize("instrucao", [
    "UPDATE remocao_cadastral SET motivo = 'x'", "DELETE FROM remocao_cadastral",
    "UPDATE estorno_entrada SET motivo = 'x'", "DELETE FROM estorno_entrada",
    "UPDATE entrada SET corrige_id = NULL", "UPDATE entrada SET valor = 1", "DELETE FROM entrada",
    "DELETE FROM auditoria", "UPDATE auditoria SET detalhe = 'x'", "DELETE FROM meta",
])
def test_imutabilidade_e_auditoria_preservadas_no_esquema_2(v2, instrucao):
    v2.execute("BEGIN")
    _inserir_conta_meio_entrada(v2)
    v2.execute(RC, (1, "7" * 36, "conta", U2, "2026-02-01", "m", None))
    v2.execute(ET, (1, "8" * 36, U1, "2026-02-02", 100, "m", None))
    v2.execute("COMMIT")
    with pytest.raises(sqlite3.DatabaseError, match="imutavel|nao pode"):
        v2.execute(instrucao)
    assert v2.execute("SELECT count(*) FROM remocao_cadastral").fetchone()[0] == 1
    assert v2.execute("SELECT count(*) FROM estorno_entrada").fetchone()[0] == 1


def test_adicionar_a_coluna_nao_dispara_os_gatilhos_nem_reescreve_linhas_do_esquema_1(tmp_path):
    """Prova do DDL da migração 2 sobre um banco do esquema 1 com dados: nenhuma linha muda, corrige_id nasce NULL."""
    with escritor_v1():
        banco = fx.fx_historico(tmp_path / "h.sqlite")
    con = _con(banco)
    try:
        antes = hash_de_linhas_v1(con)
        n_entradas = con.execute("SELECT count(*) FROM entrada").fetchone()[0]
        assert n_entradas == 3
        con.execute("BEGIN IMMEDIATE")
        for s in esquema.MIGRACOES[2]:
            con.execute(s)
        con.execute("COMMIT")
        assert hash_de_linhas_v1(con) == antes                                    # contrato de colunas do esquema 1
        assert con.execute("SELECT count(*) FROM entrada WHERE corrige_id IS NULL").fetchone()[0] == n_entradas
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        with pytest.raises(sqlite3.DatabaseError, match="imutavel"):
            con.execute("UPDATE entrada SET corrige_id = NULL")
    finally:
        con.close()


# ================================================================== domínio mínimo (T-S43-05)

def _ledger_valido() -> domain.Ledger:
    return g.com_obrigacoes(3)


def test_dataclasses_novas_e_campos_com_padrao_no_fim():
    campos = [f.name for f in dataclasses.fields(domain.Ledger)]
    assert campos[-2:] == ["estornos_entrada", "remocoes"]
    assert [f.name for f in dataclasses.fields(domain.Entrada)][-1] == "corrige_id"
    assert [f.name for f in dataclasses.fields(domain.EstornoEntrada)] == \
        ["id", "entrada_id", "data", "valor", "motivo", "origem"]
    assert [f.name for f in dataclasses.fields(domain.RemocaoCadastral)] == \
        ["id", "tabela", "registro_id", "data", "motivo", "origem"]
    entrada = domain.Entrada(id=U1, data=date(2026, 2, 1), conta_id=U2, meio_id=U3, valor=Decimal("1.00"), descricao="d")
    assert entrada.corrige_id is None
    ledger = domain.Ledger()
    assert ledger.estornos_entrada == () and ledger.remocoes == ()


def test_ledger_do_esquema_1_continua_valido():
    domain.validate_ledger(_ledger_valido())
    domain.validate_ledger(domain.Ledger())


def _com_entrada(corrige_id=None):
    base = _ledger_valido()
    e = domain.Entrada(id="a" * 8 + "-0000-4000-8000-" + "0" * 12, data=date(2026, 2, 1), conta_id=base.contas[0].id,
                       meio_id=base.meios[0].id, valor=Decimal("10.00"), descricao="d", corrige_id=corrige_id)
    return dataclasses.replace(base, entradas=(*base.entradas, e)), e


def test_guarda_recusa_estorno_de_entrada_e_corrige_id_e_remocao_com_dado():
    ledger, entrada = _com_entrada()
    domain.validate_ledger(ledger)                                              # entrada comum: válida
    estorno = domain.EstornoEntrada(id="b" * 8 + "-0000-4000-8000-" + "0" * 12, entrada_id=entrada.id,
                                    data=date(2026, 2, 2), valor=Decimal("10.00"), motivo="m")
    with pytest.raises(domain.ValidationError, match="estorno de entrada ainda nao suportado"):
        domain.validate_ledger(dataclasses.replace(ledger, estornos_entrada=(estorno,)))
    ledger_c, _ = _com_entrada(corrige_id=ledger.entradas[0].id if ledger.entradas else entrada.id)
    with pytest.raises(domain.ValidationError, match="estorno de entrada ainda nao suportado"):
        domain.validate_ledger(ledger_c)
    remocao = domain.RemocaoCadastral(id="c" * 8 + "-0000-4000-8000-" + "0" * 12, tabela="conta",
                                      registro_id=ledger.contas[0].id, data=date(2026, 2, 2), motivo="m")
    with pytest.raises(domain.ValidationError, match="remocao cadastral ainda nao suportada"):
        domain.validate_ledger(dataclasses.replace(ledger, remocoes=(remocao,)))


def test_ids_dos_grupos_novos_entram_na_unicidade_entre_entidades():
    ledger, entrada = _com_entrada()
    duplicado = domain.RemocaoCadastral(id=entrada.id, tabela="conta", registro_id=ledger.contas[0].id,
                                        data=date(2026, 2, 2), motivo="m")
    with pytest.raises(domain.ValidationError, match="ID tecnico duplicado"):
        domain.validate_ledger(dataclasses.replace(ledger, remocoes=(duplicado,)))
    invalido = domain.EstornoEntrada(id="curto", entrada_id=entrada.id, data=date(2026, 2, 2), valor=Decimal("1.00"))
    with pytest.raises(domain.ValidationError):
        domain.validate_ledger(dataclasses.replace(ledger, estornos_entrada=(invalido,)))


# ================================================================== falhas sem escrita indevida (T-S43-06)

def _estado(banco: Path):
    con = _con(banco)
    try:
        return ([con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in
                 ("auditoria", "operacao_registrada", "remocao_cadastral", "estorno_entrada", "entrada")],
                con.execute("SELECT revisao, cabeca_cadeia FROM meta").fetchone())
    finally:
        con.close()


def test_repositorio_recusa_remocao_e_estorno_de_entrada_sem_escrever_nada(repo, banco):
    semear(repo, g.com_obrigacoes(3))
    antes = _estado(banco)
    ledger = repo.carregar().ledger
    remocao = domain.RemocaoCadastral(id="d" * 8 + "-0000-4000-8000-" + "0" * 12, tabela="conta",
                                      registro_id=ledger.contas[0].id, data=date(2026, 3, 1), motivo="m")
    with pytest.raises(domain.ValidationError, match="remocao cadastral ainda nao suportada"):
        repo.executar(operation_id=g.uid("op-rm"), tipo="teste_remocao", request_hash="a" * 64,
                      transformar=lambda antigo: (dataclasses.replace(antigo, remocoes=(remocao,)), {}))
    assert _estado(banco) == antes
    nova = domain.Entrada(id=g.uid("ent-x"), data=date(2026, 3, 1), conta_id=ledger.contas[0].id,
                          meio_id=ledger.meios[0].id, valor=Decimal("5.00"), descricao="x", corrige_id=g.uid("ent-y"))
    com_corrige = dataclasses.replace(ledger, entradas=(*ledger.entradas, nova))
    with pytest.raises(domain.ValidationError, match="estorno de entrada ainda nao suportado"):
        repo.executar(operation_id=g.uid("op-ce"), tipo="teste_corrige", request_hash="b" * 64,
                      transformar=lambda antigo: (com_corrige, {}))
    assert _estado(banco) == antes
    assert repo.verificar_integridade()["integrity_check"] == ["ok"]


def test_linhas_gravadas_por_fora_nas_tabelas_novas_nao_passam_na_leitura_do_dominio(v2, tmp_path):
    """Defesa em profundidade: dado nas tabelas novas (que só a FIN-06B vai gravar) é recusado ao carregar o Ledger."""
    caminho = Path(v2.execute("PRAGMA database_list").fetchone()[2])
    v2.execute(RC, (1, g.uid("rm-externa"), "conta", g.uid("alvo"), "2026-02-01", "m", None))
    v2.close()
    with RepositorioSqlite.abrir(caminho) as r:
        ledger = r.carregar().ledger
        assert len(ledger.remocoes) == 1
        with pytest.raises(domain.ValidationError, match="remocao cadastral ainda nao suportada"):
            domain.validate_ledger(ledger)


# ================================================================== compatibilidade com o histórico V1 (T-S43-07)

@pytest.fixture(scope="module")
def pares_v1(tmp_path_factory):
    base = tmp_path_factory.mktemp("s43v1")
    banco = fx.fx_historico(base / "h.sqlite")
    return banco, fx.criar_backup_f1(banco, base / "bk")


def test_codigo_vivo_recusa_abrir_banco_v1_sem_alterar_nada_e_o_leitor_v1_continua_funcionando(pares_v1, tmp_path):
    banco, manifesto = pares_v1
    copia = tmp_path / "copia"
    shutil.copytree(banco.parent, copia)
    alvo = copia / banco.name
    antes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(copia.iterdir()) if p.is_file()}
    with pytest.raises(EsquemaInvalido, match="versao de esquema 1 nao suportada"):
        RepositorioSqlite.abrir(alvo)
    depois = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(copia.iterdir()) if p.is_file()}
    assert {k: v for k, v in depois.items() if not k.endswith(("-wal", "-shm"))} == \
        {k: v for k, v in antes.items() if not k.endswith(("-wal", "-shm"))}
    assert idf.identificar(alvo).classe == idf.ESQUEMA_1
    arquivo_do_backup = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    assert vf.inspecionar_v1(arquivo_do_backup).digest == "2603ff99ddd23c46a4fabba4af484759696898f8c74f7f571a9a4d135efe2f7a"
    assert vf.verificar_backup_v1(manifesto).manifesto.digest_ledger


def test_verificador_vivo_recusa_backup_v1_fechado_ate_a_s44_e_o_verificador_v1_aceita(pares_v1):
    _, manifesto = pares_v1
    with pytest.raises(bk.BackupInvalido):
        bk.verificar_backup(manifesto)                                         # dependência da S4.4, registrada
    assert vf.verificar_backup_v1(manifesto).manifesto.revisao >= 0


def test_assinatura_dourada_v1_versao_2_intacta_e_banco_novo_nao_a_reproduz(pares_v1, repo, banco):
    assert asg.VERSAO_ASSINATURA == 2
    arquivo = pares_v1[0]
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    try:
        assert asg.extrair(con).sha256 == DOURADO_V1
    finally:
        con.close()
    repo.fechar()
    novo = sqlite3.connect(banco)
    try:
        atual = asg.extrair(novo)
        assert atual.sha256 != DOURADO_V1                                       # a assinatura do esquema 2 é da S4.4
        referencia = vf.SHA_ASSINATURA_V1
        assert referencia == DOURADO_V1
        assert asg.comparar(atual, asg.extrair(_ref_v1())).categoria == asg.VERSAO_NAO_SUPORTADA
    finally:
        novo.close()
    assert idf.identificar(banco).classe == idf.ESQUEMA_2


def _ref_v1() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    for s in contrato.DDL:
        con.execute(s)
    con.execute(f"PRAGMA application_id = {contrato.APPLICATION_ID}")
    con.execute("PRAGMA user_version = 1")
    return con


def test_digest_historico_v1_nao_depende_das_estruturas_novas(pares_v1):
    banco, manifesto = pares_v1
    with escritor_v1():
        r = RepositorioSqlite.abrir(banco, relogio=fx.relogio())
        try:
            historico = canonico.digest_ledger(r.carregar().ledger)
        finally:
            r.fechar()
    assert historico == "2603ff99ddd23c46a4fabba4af484759696898f8c74f7f571a9a4d135efe2f7a"   # DIGEST_DOURADO["historico"]
    insp = vf.inspecionar_v1(manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo))
    assert insp.digest == historico
    # o digest do Ledger vivo (esquema 2) inclui os grupos e o campo novos: outro valor para o mesmo conteúdo (dependência S4.4)
    texto = canonico.canonico(domain.Ledger())
    assert '"estornos_entrada":[]' in texto and '"remocoes":[]' in texto


# ================================================================== pinos e valores dourados por versão (T-S43-08)

def test_pinos_historicos_do_motor_v1_inalterados_e_pinos_evoluidos_separados():
    assert pinos.PINOS_MOTOR_V1 == {
        "domain.py": "5c3d1c2c03f0e6b66be87843bea7c281559c75fdb4dbd86dff25e5fc566f1698",
        "calculations.py": "f3d21477888b3028ec46f9a14608e223f677f1ca2101f44515ed3fc1de84812f"}
    assert pinos.PINOS["domain.py"] != pinos.PINOS_MOTOR_V1["domain.py"]
    assert pinos.PINOS["calculations.py"] == pinos.PINOS_MOTOR_V1["calculations.py"]      # DA-2: calculations intacto
    assert pinos._sha(Path(calculations.__file__)) == pinos.PINOS_MOTOR_V1["calculations.py"]
    assert pinos._sha(Path(domain.__file__)) == pinos.PINOS["domain.py"]


def test_valores_dourados_por_versao():
    assert contrato.VERSAO == 1 and esquema.VERSAO_ESQUEMA == 2
    assert _sha(contrato.DDL) == DDL_V1_DOURADO == _sha(esquema.MIGRACAO_1)
    assert vf.SHA_ASSINATURA_V1 == DOURADO_V1
    assert asg.extrair(_ref_v1()).sha256 == DOURADO_V1
