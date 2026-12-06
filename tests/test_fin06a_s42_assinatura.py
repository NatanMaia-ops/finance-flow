"""FIN-06A S4.2: assinatura estrutural canônica (doc 08), integração na inspeção V1 e geração monotônica da cadeia.

Só bancos sintéticos: em memória ou em cópias dentro de pastas temporárias. O pacote 1.0.2 é só lido.
"""
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.persistencia import assinatura as asg
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.legado_v1 import contrato, verificacao as vf
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import fixtures_v1 as fx
from tests.apoio.escritor_v1 import com_escritor_v1
from tests.apoio import oraculo_102
from tests.test_fin06a_s41_compat_v1 import _alterar, _arquivos, _campos, _copia_do_par, _resselar
from tests.test_fin06a_s41_r1_meta_oraculo import _ressselar_cadeia

#: Valor dourado, fixado aqui de forma independente do código: uma troca do extrator, da serialização ou do DDL
#: congelado tem de falhar este teste, nunca regravar o valor em silêncio. Versão 2 da assinatura (S4.2-R1): a versão 1
#: (``c362a9f7...``) fundia delimitado com palavra-chave em expressões; o DDL congelado é o mesmo.
DOURADO_V1 = "cb9f1244fb75e78c6c949c97353f0a37d7e86ab8af2127eeab03e6ca00062e56"

_LITERAL = re.compile(r"'(?:[^']|'')*'")


# ------------------------------------------------------------------ apoio
def _banco(ddl=contrato.DDL, *, depois=(), antes=(), app=contrato.APPLICATION_ID, uv=1, caminho=":memory:"):
    con = sqlite3.connect(caminho, isolation_level=None)
    for sql in antes:
        con.execute(sql)
    for sql in ddl:
        con.execute(sql)
    for sql in depois:
        con.execute(sql)
    con.execute(f"PRAGMA application_id = {app}")
    con.execute(f"PRAGMA user_version = {uv}")
    return con


def _ddl(*transformacoes):
    """Aplica cada transformação ao DDL congelado e exige que cada uma mude ao menos uma instrução."""
    ddl = list(contrato.DDL)
    for f in transformacoes:
        novo = [f(s) for s in ddl]
        assert novo != ddl, "transformacao sem efeito"
        ddl = novo
    return tuple(s for s in ddl if s is not None)


def _tab(tabela, de, para):
    return lambda s: s.replace(de, para, 1) if s.startswith(f"CREATE TABLE {tabela} (") else s


def _gat(nome, de, para):
    return lambda s: s.replace(de, para, 1) if s.startswith(f"CREATE TRIGGER {nome} ") else s


def _sem(prefixo):
    return lambda s: None if s is not None and s.startswith(prefixo) else s


def _fora_de_literais(sql, f):
    """Aplica ``f`` só ao texto fora dos literais de texto (a caixa de um literal é dado)."""
    partes, pos = [], 0
    for m in _LITERAL.finditer(sql):
        partes += [f(sql[pos:m.start()]), m.group()]
        pos = m.end()
    return "".join(partes + [f(sql[pos:])])


def _comparar(con, *, com_cabecalho=True):
    return asg.comparar(asg.extrair(con), vf.assinatura_referencia_v1(), com_cabecalho=com_cabecalho)


def _arquivo(manifesto: Path) -> Path:
    return manifesto.with_name(_campos(manifesto)["arquivo"])


def _assinatura_do_arquivo(arquivo: Path) -> asg.Assinatura:
    con = sqlite3.connect(f"{Path(arquivo).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        return asg.extrair(con)
    finally:
        con.close()


def _reescrever_sql(arquivo: Path, nome: str, de: str, para: str) -> None:
    """Adulteração sem recriar dados: troca o SQL de um objeto direto em ``sqlite_master`` (writable_schema)."""
    con = sqlite3.connect(arquivo, isolation_level=None)
    try:
        sql = con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (nome,)).fetchone()[0]
        assert sql.count(de) == 1
        con.execute("PRAGMA writable_schema = ON")
        con.execute("UPDATE sqlite_master SET sql = ? WHERE name = ?", (sql.replace(de, para), nome))
        con.execute("PRAGMA writable_schema = OFF")
    finally:
        con.close()


def _recriar_com_ddl(origem: Path, destino: Path, ddl) -> Path:
    """Recria um banco do esquema 1 com outro texto de DDL e as MESMAS linhas (cópia por nome de coluna e ``rowid``)."""
    con = sqlite3.connect(f"{destino.resolve().as_uri()}?mode=rwc", uri=True, isolation_level=None)
    try:
        for sql in ddl:
            con.execute(sql)
        con.execute("ATTACH DATABASE ? AS o", (f"{origem.resolve().as_uri()}?mode=ro",))
        con.execute("BEGIN")
        for (tabela,) in con.execute("SELECT name FROM o.sqlite_master WHERE type = 'table'").fetchall():
            cols = ", ".join(r[1] for r in con.execute(f"PRAGMA o.table_info({tabela})").fetchall())
            con.execute(f"INSERT INTO main.{tabela} ({cols}) SELECT {cols} FROM o.{tabela} ORDER BY rowid")
        con.execute("COMMIT")
        con.execute("DETACH DATABASE o")
        con.execute(f"PRAGMA application_id = {contrato.APPLICATION_ID}")
        con.execute("PRAGMA user_version = 1")
    finally:
        con.close()
    return destino


@pytest.fixture(scope="module")
@com_escritor_v1
def pares(tmp_path_factory):
    """Backups F1: fixtures do S4.1 e um banco com duas restaurações e uma operação entre elas (gerações 1, 2 e 3)."""
    base = tmp_path_factory.mktemp("s42")
    saida = {}
    for nome, construir in fx.FIXTURES.items():
        saida[nome] = fx.criar_backup_f1(construir(base / f"{nome}.sqlite"), base / f"bk_{nome}")
    banco = fx.fx_historico(base / "geracoes.sqlite")
    estado = bk.restaurar_backup(fx.criar_backup_f1(banco, base / "bk_g1"), banco,
                                 relogio=lambda: "2026-10-13T14:00:00+00:00")
    assert estado.geracao == 2
    repo = RepositorioSqlite.abrir(banco, relogio=fx.relogio())
    try:
        ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=fx.op(90), nome="Bia")
    finally:
        repo.fechar()
    estado = bk.restaurar_backup(fx.criar_backup_f1(banco, base / "bk_g2"), banco,
                                 relogio=lambda: "2026-10-13T15:00:00+00:00")
    assert estado.geracao == 3
    saida["geracoes"] = fx.criar_backup_f1(banco, base / "bk_g3")
    return saida


def _geracoes(arquivo: Path) -> list[tuple[str, int]]:
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute("SELECT tipo, geracao FROM auditoria ORDER BY seq").fetchall()
    finally:
        con.close()


# ================================================================== referência e valor dourado (T-ASS-01, esquema 1)

def test_valor_dourado_v1_fixado_e_reproduzido_pelo_extrator():
    assert vf.SHA_ASSINATURA_V1 == DOURADO_V1
    ref = vf.assinatura_referencia_v1()
    assert ref.sha256 == DOURADO_V1
    e = ref.estrutura
    assert e["assinatura_versao"] == asg.VERSAO_ASSINATURA == 2
    assert e["cabecalho"] == {"application_id": contrato.APPLICATION_ID, "user_version": 1, "encoding": "UTF-8"}
    assert len(e["objetos"]) == 35 and len(e["tabelas"]) == 16 and len(e["gatilhos"]) == 19
    assert e["indices"] == {} and e["visoes"] == {}
    assert all(t["lista"] == {"tipo": "table", "ncol": t["lista"]["ncol"], "wr": 0, "strict": 1}
               for t in e["tabelas"].values())


def test_referencia_e_reproduzivel_em_arquivo_e_independe_dos_dados(tmp_path):
    vazio = _banco(caminho=str(tmp_path / "vazio.sqlite"))
    assert asg.extrair(vazio).sha256 == DOURADO_V1
    vazio.execute(f"INSERT INTO fornecedor (id, nome, ativo) VALUES ('{'1' * 36}', 'Sintetico', 1)")
    vazio.execute("INSERT INTO meta (id, installation_id, data_corte, revisao, geracao, cabeca_cadeia) "
                  f"VALUES (1, '{'2' * 36}', '2026-01-01', 0, 1, '{'0' * 64}')")
    assert asg.extrair(vazio).sha256 == DOURADO_V1   # linhas não entram na assinatura
    vazio.close()


@pytest.mark.parametrize("nome", ["vazio", "historico", "funcionarios", "geracoes"])
def test_bancos_v1_legitimos_tem_a_assinatura_dourada(pares, nome):
    assert _assinatura_do_arquivo(_arquivo(pares[nome])).sha256 == DOURADO_V1
    insp = vf.inspecionar_v1(_arquivo(pares[nome]))
    assert vf.verificar_backup_v1(pares[nome]).manifesto.digest_ledger == insp.digest


def test_banco_criado_pelo_codigo_atual_tem_a_assinatura_dourada(tmp_path):
    caminho = fx.fx_vazio(tmp_path / "atual.sqlite")
    con = sqlite3.connect(caminho, isolation_level=None)
    try:
        assert asg.extrair(con).sha256 == DOURADO_V1
    finally:
        con.close()


def test_extrair_e_somente_leitura(pares, tmp_path):
    par = _copia_do_par(pares["historico"], tmp_path / "ro")
    antes = _arquivos(par.parent)
    _assinatura_do_arquivo(_arquivo(par))
    vf.inspecionar_v1(_arquivo(par))
    assert _arquivos(par.parent) == antes


# ================================================================== equivalência textual permitida (T-ASS-03)

def _espacos(s):
    return _fora_de_literais(s, lambda t: t.replace(" (", "\n\t  (").replace(", ", " ,\n    ").replace("\n  ", "\n\n      "))


_PALAVRAS = ("CREATE", "TABLE", "TRIGGER", "INTEGER", "TEXT", "PRIMARY", "KEY", "NOT", "NULL", "CHECK", "UNIQUE",
             "IS", "OR", "IN", "FOREIGN", "REFERENCES", "DEFERRABLE", "INITIALLY", "DEFERRED", "STRICT", "BEFORE",
             "UPDATE", "DELETE", "ON", "BEGIN", "SELECT", "RAISE", "ABORT", "END")


def _caixa(s):
    def trocar(t):
        for i, p in enumerate(_PALAVRAS):
            t = re.sub(rf"\b{p}\b", p.lower() if i % 2 else p.capitalize(), t)
        return t
    return _fora_de_literais(s, trocar)


def _comentarios(s):
    s = "/* comentario inicial */ " + s
    s = s.replace(" (\n", " ( -- comentario de linha\n", 1)
    return s.replace(" BEGIN ", " /* corpo */ BEGIN ")


def _aspas(s):
    s = re.sub(r"^CREATE TABLE (\w+)", r'CREATE TABLE "\1"', s)
    s = re.sub(r" ON (\w+) BEGIN", r" ON [\1] BEGIN", s)
    s = re.sub(r"REFERENCES (\w+)\((\w+)\)", r'REFERENCES "\1"(`\2`)', s)
    return re.sub(r"\n  (\w+) (TEXT|INTEGER)", r"\n  `\1` \2", s)


def _ordem_das_colunas(s):
    """Inverte a ordem das definições de coluna (as restrições de tabela continuam no fim, como o SQLite exige)."""
    if not s.startswith("CREATE TABLE "):
        return s
    cabeca, corpo = s.split(" (\n", 1)
    corpo, cauda = corpo.rsplit("\n)", 1)
    linhas = [ln.rstrip(",") for ln in corpo.split(",\n")]
    colunas = [ln for ln in linhas if not ln.lstrip().startswith(("FOREIGN KEY", "UNIQUE", "CHECK", "PRIMARY KEY"))]
    restricoes = linhas[len(colunas):]
    assert linhas == colunas + restricoes
    return cabeca + " (\n" + ",\n".join(colunas[::-1] + restricoes) + "\n)" + cauda


@pytest.mark.parametrize("caso,transformacoes", [
    ("espacos_e_quebras", (_espacos,)),
    ("caixa_das_palavras_chave", (_caixa,)),
    ("comentarios", (_comentarios,)),
    ("aspas_equivalentes", (_aspas,)),
    ("ordem_das_colunas", (_ordem_das_colunas,)),
    ("tudo_junto", (_ordem_das_colunas, _aspas, _comentarios, _caixa, _espacos)),
])
def test_texto_equivalente_nao_e_deriva(caso, transformacoes):
    con = _banco(_ddl(*transformacoes))
    textos = [r[0] for r in con.execute("SELECT sql FROM sqlite_master")]
    assert set(textos) != set(contrato.DDL)          # o texto armazenado mudou de fato
    comp = _comparar(con)
    assert comp.valida and comp.diferencas == ()
    assert asg.extrair(con).sha256 == DOURADO_V1
    vf.conferir_assinatura_v1(con)
    vf.conferir_estrutura_v1(con)
    con.close()


def test_add_column_equivale_a_create_com_a_coluna_em_outra_posicao():
    sem_legado = _ddl(_tab("conta", "  legado_id TEXT,\n", ""))
    con = _banco(sem_legado, depois=["ALTER TABLE conta ADD COLUMN legado_id TEXT"])
    assert "legado_id TEXT" in con.execute("SELECT sql FROM sqlite_master WHERE name = 'conta'").fetchone()[0]
    assert asg.extrair(con).sha256 == DOURADO_V1
    con.close()


def test_caixa_dos_identificadores_nao_conta():
    """Decisão: nomes são comparados sem caixa, como o SQLite os resolve (``Fornecedor`` e ``fornecedor`` são o mesmo)."""
    con = _banco(_ddl(_tab("fornecedor", "CREATE TABLE fornecedor (", "CREATE TABLE Fornecedor (")))
    assert con.execute("SELECT name FROM sqlite_master WHERE name = 'Fornecedor'").fetchone() == ("Fornecedor",)
    assert asg.extrair(con).sha256 == DOURADO_V1
    con.close()


def test_banco_com_dados_e_ddl_equivalente_passa_na_inspecao_completa(pares, tmp_path):
    """A inspeção V1 aceita o mesmo conteúdo com DDL textualmente diferente e colunas em outra ordem (a comparação N1
    estrita da S4.1 reprovaria), com o mesmo digest e os mesmos hashes por tabela."""
    original = _arquivo(pares["funcionarios"])
    variante = _recriar_com_ddl(original, tmp_path / "variante.sqlite",
                                _ddl(_ordem_das_colunas, _aspas, _comentarios, _caixa, _espacos))
    a, b = vf.inspecionar_v1(original), vf.inspecionar_v1(variante)
    assert (b.digest, b.hash_por_tabela, b.elos) == (a.digest, a.hash_por_tabela, a.elos)


def test_reescrita_equivalente_no_sqlite_master_de_banco_com_dados_e_aceita(pares, tmp_path):
    par = _copia_do_par(pares["historico"], tmp_path / "eq")
    arquivo = _arquivo(par)
    _reescrever_sql(arquivo, "pagamento", "CHECK (valor > 0)", "check(  valor>0 ) /* igual */")
    _reescrever_sql(arquivo, "auditoria_sem_update", "BEFORE UPDATE ON auditoria",
                    'before   update on "auditoria"')
    assert vf.inspecionar_v1(arquivo).digest == vf.inspecionar_v1(_arquivo(pares["historico"])).digest


# ================================================================== catálogo de deriva (T-ASS-02)

A, I, V = asg.ESTRUTURA_ADULTERADA, asg.ESTRUTURA_INESPERADA, asg.VERSAO_NAO_SUPORTADA
_ENTRADA_MEIO = "REFERENCES meio(id) DEFERRABLE INITIALLY DEFERRED"

DERIVAS = {
    # colunas
    "coluna_extra": (dict(depois=["ALTER TABLE conta ADD COLUMN extra TEXT"]), A, "tabelas conta: colunas"),
    "coluna_ausente": (dict(ddl=_ddl(_tab("fornecedor", ",\n  legado_id TEXT", ""))), A, "tabelas fornecedor: colunas"),
    "coluna_renomeada": (dict(ddl=_ddl(_tab("funcionario", "  nome TEXT NOT NULL", "  nome_completo TEXT NOT NULL"))),
                         A, "tabelas funcionario: colunas"),
    "tipo_alterado": (dict(ddl=_ddl(_tab("conta", "saldo_abertura INTEGER NOT NULL", "saldo_abertura INT NOT NULL"))),
                      A, "tabelas conta: colunas"),
    "not_null_removido": (dict(ddl=_ddl(_tab("entrada", "descricao TEXT NOT NULL", "descricao TEXT"))),
                          A, "tabelas entrada: colunas"),
    "default_acrescentado": (dict(ddl=_ddl(_tab("funcionario", "ativo INTEGER NOT NULL CHECK",
                                                "ativo INTEGER NOT NULL DEFAULT 1 CHECK"))),
                             A, "tabelas funcionario: colunas"),
    "colacao_diferente": (dict(ddl=_ddl(_tab("funcionario", "nome TEXT NOT NULL", "nome TEXT NOT NULL COLLATE NOCASE"))),
                          A, "tabelas funcionario: itens"),
    "coluna_gerada": (dict(ddl=_ddl(_tab("funcionario", "CHECK (ativo IN (0, 1))\n)",
                                         "CHECK (ativo IN (0, 1)),\n  nome_b TEXT GENERATED ALWAYS AS (lower(nome)) "
                                         "VIRTUAL\n)"))), A, "tabelas funcionario: colunas"),
    "chave_primaria_removida": (dict(ddl=_ddl(_tab("categoria", "seq INTEGER PRIMARY KEY", "seq INTEGER"))),
                                A, "tabelas categoria: colunas"),
    "autoincrement_cria_sqlite_sequence": (dict(ddl=_ddl(_tab("categoria", "seq INTEGER PRIMARY KEY",
                                                              "seq INTEGER PRIMARY KEY AUTOINCREMENT"))),
                                           I, "objeto inesperado: table sqlite_sequence"),
    # unicidade e índices
    "unique_removido": (dict(ddl=_ddl(_tab("meio", "length(id) = 36) UNIQUE", "length(id) = 36)"))),
                        A, "tabelas meio: indices"),
    "indice_unico_com_outra_colacao": (dict(ddl=_ddl(_tab("meio", "id TEXT NOT NULL CHECK",
                                                          "id TEXT NOT NULL COLLATE NOCASE CHECK"))),
                                       A, "tabelas meio: indices"),
    "indice_unico_com_outras_colunas": (dict(ddl=_ddl(_tab("meio", "length(id) = 36) UNIQUE,", "length(id) = 36),"),
                                                      _tab("meio", "'indeterminado'))\n)",
                                                           "'indeterminado')),\n  UNIQUE (id, nome)\n)"))),
                                        A, "tabelas meio: indices"),
    "indice_extra": (dict(depois=["CREATE INDEX ix_extra ON entrada(data)"]), I, "objeto inesperado: index ix_extra"),
    "indice_unico_extra": (dict(depois=["CREATE UNIQUE INDEX ix_u ON conta(nome)"]), I, "objeto inesperado: index ix_u"),
    "indice_parcial_extra": (dict(depois=["CREATE INDEX ix_p ON entrada(data) WHERE valor > 100"]),
                             I, "objeto inesperado: index ix_p"),
    # chaves estrangeiras
    "fk_para_outra_tabela": (dict(ddl=_ddl(_tab("entrada", "REFERENCES meio(id)", "REFERENCES conta(id)"))),
                             A, "tabelas entrada: chaves_estrangeiras"),
    "fk_nao_diferida": (dict(ddl=_ddl(_tab("entrada", _ENTRADA_MEIO, "REFERENCES meio(id)"))),
                        A, "tabelas entrada: itens"),
    "fk_removida": (dict(ddl=_ddl(_tab("entrada", ",\n  FOREIGN KEY (meio_id) " + _ENTRADA_MEIO, ""))),
                    A, "tabelas entrada: chaves_estrangeiras"),
    "fk_com_acao": (dict(ddl=_ddl(_tab("entrada", "REFERENCES meio(id) DEFERRABLE",
                                       "REFERENCES meio(id) ON DELETE CASCADE DEFERRABLE"))),
                    A, "tabelas entrada: chaves_estrangeiras"),
    # CHECK (inclusive texto parecido que não é equivalente)
    "check_removido": (dict(ddl=_ddl(_tab("pagamento", " CHECK (valor > 0)", ""))), A, "tabelas pagamento: itens"),
    "check_alterado": (dict(ddl=_ddl(_tab("pagamento", "CHECK (valor > 0)", "CHECK (valor >= 0)"))),
                       A, "tabelas pagamento: itens"),
    "check_literal_com_outra_caixa": (dict(ddl=_ddl(_tab("meio", "'cheque'", "'Cheque'"))), A, "tabelas meio: itens"),
    "check_identificador_virou_literal": (dict(ddl=_ddl(_tab("meio", "CHECK (natureza IN", "CHECK ('natureza' IN"))),
                                          A, "tabelas meio: itens"),
    # gatilhos e imutabilidade
    "gatilho_removido": (dict(depois=["DROP TRIGGER pagamento_sem_update"]),
                         A, "objeto ausente: trigger pagamento_sem_update"),
    "gatilho_enfraquecido": (dict(ddl=_ddl(_gat("pagamento_sem_update", "ON pagamento BEGIN",
                                                "ON pagamento WHEN 0 BEGIN"))),
                             A, "gatilhos pagamento_sem_update: sql"),
    "gatilho_outro_evento": (dict(ddl=_ddl(_gat("pagamento_sem_delete", "BEFORE DELETE", "AFTER DELETE"))),
                             A, "gatilhos pagamento_sem_delete: sql"),
    "gatilho_em_outra_tabela": (dict(ddl=_ddl(_gat("pagamento_sem_update", "ON pagamento", "ON entrada"))),
                                A, "objeto em outra tabela: trigger pagamento_sem_update"),
    "texto_do_raise_alterado": (dict(ddl=_ddl(_gat("entrada_sem_update", "'registro imutavel: entrada'",
                                                   "'Registro imutavel: entrada'"))),
                                A, "gatilhos entrada_sem_update: sql"),
    "imutabilidade_trocada_por_ignore": (dict(ddl=_ddl(_gat("auditoria_sem_update",
                                                            "RAISE(ABORT, 'registro imutavel: auditoria')",
                                                            "RAISE(IGNORE)"))),
                                         A, "gatilhos auditoria_sem_update: sql"),
    # opções de tabela
    "strict_removido": (dict(ddl=_ddl(_tab("categoria", ") STRICT", ")"))), A, "tabelas categoria: lista"),
    "without_rowid": (dict(ddl=_ddl(_tab("categoria", ") STRICT", ") STRICT, WITHOUT ROWID"))),
                      A, "tabelas categoria: lista"),
    # objetos
    "tabela_ausente": (dict(ddl=_ddl(_sem("CREATE TABLE funcionario ("))), A, "objeto ausente: table funcionario"),
    "tabela_extra": (dict(depois=["CREATE TABLE extra (x INTEGER) STRICT"]), I, "objeto inesperado: table extra"),
    "visao_extra": (dict(depois=["CREATE VIEW v AS SELECT 1"]), I, "objeto inesperado: view v"),
    "sqlite_stat1_por_analyze": (dict(depois=[f"INSERT INTO fornecedor (id, nome, ativo) VALUES ('{'1' * 36}', 'x', 1)",
                                              "ANALYZE"]), I, "objeto inesperado: table sqlite_stat1"),
    "esquema_2_sob_user_version_1": (dict(depois=["ALTER TABLE entrada ADD COLUMN corrige_id TEXT",
                                                  "CREATE TABLE nova (seq INTEGER PRIMARY KEY) STRICT"]),
                                     I, "objeto inesperado: table nova"),
    # cabeçalho
    "application_id_diferente": (dict(app=7), I, "cabecalho: application_id"),
    "user_version_2_com_esquema_1": (dict(uv=2), V, "cabecalho: user_version"),
    "codificacao_utf16": (dict(antes=["PRAGMA encoding = 'UTF-16le'"]), I, "cabecalho: encoding"),
}
_SO_CABECALHO = {"application_id_diferente", "user_version_2_com_esquema_1", "codificacao_utf16"}


@pytest.mark.parametrize("caso", sorted(DERIVAS))
def test_catalogo_de_deriva_e_detectado(caso):
    kwargs, categoria, diferenca = DERIVAS[caso]
    con = _banco(**kwargs)
    comp = _comparar(con)
    assert comp.categoria == categoria and diferenca in comp.diferencas, comp
    assert asg.extrair(con).sha256 != DOURADO_V1
    with pytest.raises(vf.EstruturaV1Reprovada) as exc:
        vf.conferir_assinatura_v1(con)
    assert exc.value.comparacao == comp
    if caso in _SO_CABECALHO:                          # as camadas estruturais em si estão íntegras
        assert _comparar(con, com_cabecalho=False).valida
        if caso == "codificacao_utf16":
            with pytest.raises(vf.InspecaoV1Reprovada, match="codificacao inesperada"):
                vf.conferir_estrutura_v1(con)
    else:
        with pytest.raises(vf.EstruturaV1Reprovada, match="estrutura"):
            vf.conferir_estrutura_v1(con)
    con.close()


def test_indice_parcial_alterado_e_detectado_contra_referencia_com_indice_parcial():
    """O esquema 1 não tem índice explícito: a mudança de um índice parcial é provada contra uma referência que tem um."""
    ix = "CREATE INDEX ix_p ON entrada(data) WHERE valor > 100"
    ref = asg.extrair(_banco(depois=[ix]))
    for variante, camadas in (
            # só a condição muda: o PRAGMA continua partial = 1 com as mesmas colunas; só o SQL normalizado acusa
            ("CREATE INDEX ix_p ON entrada(data) WHERE valor > 200", {"indices ix_p: sql"}),
            ("CREATE INDEX ix_p ON entrada(data)", {"indices ix_p: sql", "tabelas entrada: indices"}),
            ("CREATE INDEX ix_p ON entrada(data DESC) WHERE valor > 100",
             {"indices ix_p: sql", "tabelas entrada: indices"}),
            ("create   index IX_P on \"entrada\" ( data ) where valor>100", set())):
        comp = asg.comparar(asg.extrair(_banco(depois=[variante])), ref)
        if camadas:
            assert comp.categoria == asg.ESTRUTURA_ADULTERADA and set(comp.diferencas) == camadas, (variante, comp)
        else:
            assert comp.valida, (variante, comp)


def test_coluna_gerada_difere_da_mesma_coluna_comum_pelo_pragma_e_pelo_item():
    comum = "ALTER TABLE funcionario ADD COLUMN nome_b TEXT"
    gerada = "ALTER TABLE funcionario ADD COLUMN nome_b TEXT GENERATED ALWAYS AS (lower(nome)) VIRTUAL"
    ref = asg.extrair(_banco(depois=[comum]))
    comp = asg.comparar(asg.extrair(_banco(depois=[gerada])), ref)
    assert comp.categoria == asg.ESTRUTURA_ADULTERADA
    assert set(comp.diferencas) == {"tabelas funcionario: colunas", "tabelas funcionario: itens"}


def test_diferencas_nao_ecoam_nomes_sem_limite():
    longo = "t" + "x" * 200
    comp = _comparar(_banco(depois=[f"CREATE TABLE {longo} (a INTEGER) STRICT"]))
    assert comp.categoria == asg.ESTRUTURA_INESPERADA
    assert all(len(d) < 80 for d in comp.diferencas) and longo not in " ".join(comp.diferencas)


# ================================================================== integração na inspeção (falha fechada com dados)

@pytest.mark.parametrize("caso,adulterar,categoria", [
    ("check_removido_no_sqlite_master",
     lambda a: _reescrever_sql(a, "pagamento", " CHECK (valor > 0)", ""), asg.ESTRUTURA_ADULTERADA),
    ("fk_nao_diferida_no_sqlite_master",
     lambda a: _reescrever_sql(a, "entrada", _ENTRADA_MEIO, "REFERENCES meio(id)"), asg.ESTRUTURA_ADULTERADA),
    ("gatilho_enfraquecido_no_sqlite_master",
     lambda a: _reescrever_sql(a, "auditoria_sem_update", "ON auditoria BEGIN", "ON auditoria WHEN 0 BEGIN"),
     asg.ESTRUTURA_ADULTERADA),
    ("raise_alterado_no_sqlite_master",
     lambda a: _reescrever_sql(a, "entrada_sem_delete", "'registro imutavel: entrada'", "'imutavel'"),
     asg.ESTRUTURA_ADULTERADA),
    ("strict_removido_no_sqlite_master",
     lambda a: _reescrever_sql(a, "categoria", ") STRICT", ")"), asg.ESTRUTURA_ADULTERADA),
    ("indice_extra", lambda a: _alterar(a, "CREATE INDEX ix ON pagamento(data)"), asg.ESTRUTURA_INESPERADA),
    ("analyze", lambda a: _alterar(a, "ANALYZE"), asg.ESTRUTURA_INESPERADA),
])
def test_inspecao_e_backup_recalculado_recusam_estrutura_invalida_com_dados(pares, tmp_path, caso, adulterar,
                                                                              categoria):
    par = _copia_do_par(pares["historico"], tmp_path / caso)
    arquivo = _arquivo(par)
    adulterar(arquivo)
    with pytest.raises(vf.EstruturaV1Reprovada) as exc:
        vf.inspecionar_v1(arquivo)
    assert exc.value.comparacao.categoria == categoria
    novo = _resselar(par, arquivo, "recalculado.json")   # SHA e tamanho do arquivo adulterado; selo refeito
    antes = _arquivos(par.parent)
    with pytest.raises(bk.BackupInvalido, match="estrutura"):
        vf.verificar_backup_v1(novo)
    assert _arquivos(par.parent) == antes


def test_versao_do_sqlite_insuficiente_falha_fechado(pares, monkeypatch):
    monkeypatch.setattr(asg.sqlite3, "sqlite_version_info", (3, 36, 0))
    with pytest.raises(asg.AssinaturaIndeterminada, match="versao do sqlite insuficiente"):
        asg.extrair(sqlite3.connect(":memory:"))
    with pytest.raises(vf.InspecaoV1Reprovada, match="versao do sqlite insuficiente"):
        vf.inspecionar_v1(_arquivo(pares["vazio"]))


def test_referencia_que_nao_reproduz_o_dourado_falha_fechado(pares, monkeypatch):
    vf.assinatura_referencia_v1.cache_clear()
    monkeypatch.setattr(vf, "SHA_ASSINATURA_V1", "0" * 64)
    try:
        with pytest.raises(vf.InspecaoV1Reprovada, match="nao reproduz o valor dourado"):
            vf.inspecionar_v1(_arquivo(pares["vazio"]))
    finally:
        monkeypatch.undo()
        vf.assinatura_referencia_v1.cache_clear()
    assert vf.inspecionar_v1(_arquivo(pares["vazio"])).elos == 1


@pytest.mark.parametrize("sql,motivo", [
    ("CREATE TABLE x", "sem corpo"),
    ("CREATE TABLE x (a INTEGER", "desbalanceados"),
    ("CREATE TABLE x (a INTEGER,, b TEXT)", "item vazio"),
    ("CREATE TABLE x ()", "item vazio"),
])
def test_sql_de_tabela_nao_classificavel_e_indeterminado(sql, motivo):
    with pytest.raises(asg.AssinaturaIndeterminada, match=motivo):
        asg._partes_da_tabela(sql)


def test_tokens_preservam_literais_e_nao_fundem_identificadores():
    assert asg.tokens("SELECT 'Abc' -- x\n") == ["select", "'Abc'"]
    assert asg.tokens('"a b" c') != asg.tokens("a b c")
    assert asg.tokens('"A""B"') == ['q:"A""B"']                      # fora de posição de nome: texto exato
    assert asg.tokens('"x" `x` [x] X') == ['q:"x"', "q:`x`", "q:[x]", "x"]
    assert asg.tokens('CREATE TABLE "x" (`Y` TEXT, [z] TEXT, w TEXT)')[:3] == ["create", "table", '"x"']
    assert vf.normalizar_sql is asg.normalizar_sql      # uma única normalização N1


def test_comparar_nunca_aceita_hash_diferente_sem_camada_apontada():
    ref = vf.assinatura_referencia_v1()
    falsa = asg.Assinatura(ref.canonico, "f" * 64)
    assert asg.comparar(falsa, ref) == asg.Comparacao(asg.ESTRUTURA_ADULTERADA, ("assinatura: hash diverge",))


# ================================================================== geração monotônica da cadeia

def test_geracao_constante_e_restauracoes_que_aumentam_sao_aceitas(pares):
    gers = _geracoes(_arquivo(pares["geracoes"]))
    assert [g for t, g in gers if t == "restauracao"] == [2, 3]
    assert gers[0] == ("criacao", 1) and gers[-1] == ("restauracao", 3)
    assert {g for t, g in gers if t not in ("criacao", "restauracao")} == {1, 2}
    insp = vf.inspecionar_v1(_arquivo(pares["geracoes"]))
    assert (insp.dados.geracao, insp.elos) == (3, len(gers))
    assert vf.verificar_backup_v1(pares["geracoes"]).manifesto.geracao == 3


def _seq_de(arquivo: Path, condicao: str) -> int:
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return con.execute(f"SELECT seq FROM auditoria WHERE {condicao} ORDER BY seq").fetchall()[0][0]
    finally:
        con.close()


@pytest.mark.parametrize("caso,base,alvo,geracao,meta,motivo", [
    # operação depois da 1a restauração (geração 2) volta a 1: regressão no meio da cadeia
    ("regressiva_no_meio", "geracoes", "tipo NOT IN ('criacao', 'restauracao') AND geracao = 2", 1, None,
     "geracao regressiva"),
    # último elo (restauração, geração 3) volta a 1, com a meta acompanhando: o último elo bate com a meta
    ("regressiva_no_fim_com_meta_coerente", "geracoes", "tipo = 'restauracao' AND geracao = 3", 1, 1,
     "geracao regressiva"),
    # operação comum que aumenta a geração
    ("aumento_fora_de_restauracao", "historico", "tipo NOT IN ('criacao', 'restauracao') AND revisao = 2", 2, None,
     "geracao alterada fora de restauracao"),
    # aumento no último elo comum, com a meta acompanhando
    ("aumento_fora_de_restauracao_no_fim", "historico", "revisao = (SELECT max(revisao) FROM auditoria)", 2, 2,
     "geracao alterada fora de restauracao"),
    # restauração que não aumenta a geração
    ("restauracao_sem_nova_geracao", "geracoes", "tipo = 'restauracao' AND geracao = 2", 1, None,
     "restauracao sem nova geracao"),
])
def test_geracao_fora_da_regra_e_rejeitada_mesmo_com_cadeia_ressselada(pares, tmp_path, caso, base, alvo, geracao,
                                                                         meta, motivo):
    par = _copia_do_par(pares[base], tmp_path / caso)
    arquivo = _arquivo(par)
    seq = _seq_de(arquivo, alvo)
    instr = [f"UPDATE auditoria SET geracao = {geracao} WHERE seq = {seq}"]
    if meta is not None:
        instr.append(f"UPDATE meta SET geracao = {meta}")
    _alterar(arquivo, *instr, sem_gatilhos=["auditoria_sem_update"])
    _ressselar_cadeia(arquivo)                          # selos, encadeamento e cabeça coerentes de novo
    with pytest.raises(vf.InspecaoV1Reprovada, match=motivo):
        vf.inspecionar_v1(arquivo)
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    rev, ger = con.execute("SELECT revisao, geracao FROM meta").fetchone()
    con.close()
    novo = _resselar(par, arquivo, "recalculado.json", revisao=rev, geracao=ger)
    with pytest.raises(bk.BackupInvalido, match=motivo):
        vf.verificar_backup_v1(novo)


def test_elo_de_operacao_com_tipo_restauracao_nao_pode_aumentar_a_geracao(pares, tmp_path):
    """Só o elo de restauração SEM operação (o que ``restaurar_backup`` grava) aumenta a geração; um elo de operação
    rotulado ``restauracao`` não."""
    par = _copia_do_par(pares["historico"], tmp_path / "rotulo")
    arquivo = _arquivo(par)
    seq = _seq_de(arquivo, "operation_id IS NOT NULL AND revisao = 2")
    _alterar(arquivo, f"UPDATE auditoria SET tipo = 'restauracao', geracao = 2 WHERE seq = {seq}",
             "UPDATE auditoria SET geracao = 2 WHERE seq > " + str(seq), "UPDATE meta SET geracao = 2",
             sem_gatilhos=["auditoria_sem_update"])
    _ressselar_cadeia(arquivo)
    with pytest.raises(vf.InspecaoV1Reprovada, match="geracao alterada fora de restauracao"):
        vf.inspecionar_v1(arquivo)


# ================================================================== compatibilidade com o pacote 1.0.2

def test_banco_e_backup_do_pacote_102_tem_a_assinatura_dourada(tmp_path):
    s = oraculo_102.situacao()
    if s.estado == oraculo_102.INDISPONIVEL:
        pytest.skip(s.motivo)
    assert s.estado == oraculo_102.INTEGRO, s.motivo
    r = oraculo_102.gerar_banco_e_backup(tmp_path)
    manifesto = Path(r["manifesto"])
    lido = vf.verificar_backup_v1(manifesto)
    backup = manifesto.with_name(lido.manifesto.arquivo)
    assert _assinatura_do_arquivo(backup).sha256 == DOURADO_V1
    copia = Path(shutil.copy2(r["banco"], tmp_path / "copia_do_banco.sqlite"))   # o banco do pacote não é reaberto
    for aux in ("-wal", "-shm"):
        origem = Path(r["banco"] + aux)
        if origem.exists():
            shutil.copy2(origem, tmp_path / ("copia_do_banco.sqlite" + aux))
    con = sqlite3.connect(copia, isolation_level=None)
    try:
        assert asg.extrair(con).sha256 == DOURADO_V1
    finally:
        con.close()
    assert vf.inspecionar_v1(backup).digest == r["digest"]


def test_caixa_de_nomes_nao_ascii_nao_e_fundida():
    """O SQLite só ignora a caixa em ASCII: ``"Á"`` e ``"á"`` são tabelas distintas e continuam distintas aqui."""
    con = _banco(depois=['CREATE TABLE "Á" (x INTEGER) STRICT', 'CREATE TABLE "á" (x INTEGER) STRICT'])
    objetos = asg.extrair(con).estrutura["objetos"]
    assert ["table", "Á", "Á"] in objetos and ["table", "á", "á"] in objetos
    assert asg.tokens('"Á" Á') == ['q:"Á"', "Á"]
    con.close()


# ================================================================== S4.2-R1, B1: equivalência só quando semanticamente segura

_X = "CREATE TABLE x (a INTEGER, s TEXT, {}) STRICT"
_G = "CREATE TRIGGER g BEFORE INSERT ON x {} BEGIN SELECT RAISE(ABORT, 'r'){}; END"

#: Pares que o texto faz parecer iguais e que o SQLite trata de forma diferente: cada um tem de dar assinaturas
#: diferentes. Na versão 1 da normalização todos colidiam (``03_reproducao_*`` nas evidências da R1).
PARES_DISTINTOS = {
    "codex_null_em_check": ([_X.format("CHECK (s IS NULL)")], [_X.format('CHECK (s IS "NULL")')]),
    # colchetes e crases não têm fallback para string: com uma coluna chamada NULL, ``[NULL]`` é a coluna
    "null_entre_colchetes": ([_X.format("[NULL] TEXT, CHECK (s IS NULL)")],
                             [_X.format("[NULL] TEXT, CHECK (s IS [NULL])")]),
    "null_entre_crases": ([_X.format("[NULL] TEXT, CHECK (s IS NULL)")],
                          [_X.format("[NULL] TEXT, CHECK (s IS `NULL`)")]),
    "true_em_check": ([_X.format("CHECK (a IS TRUE)")], [_X.format('CHECK (a IS "TRUE")')]),
    "false_em_check": ([_X.format("CHECK (a IS NOT FALSE)")], [_X.format('CHECK (a IS NOT "FALSE")')]),
    "current_date_em_check": ([_X.format("CHECK (s IS NOT CURRENT_DATE)")],
                              [_X.format('CHECK (s IS NOT "CURRENT_DATE")')]),
    "string_por_aspas_duplas_com_outra_caixa": ([_X.format('CHECK (s IN ("Efetivo"))')],
                                               [_X.format('CHECK (s IN ("efetivo"))')]),
    "coluna_delimitada_contra_nua_em_check": ([_X.format("CHECK (s <> '')")], [_X.format("CHECK (\"s\" <> '')")]),
    "default_null_contra_string": ([_X.format("b TEXT DEFAULT NULL")], [_X.format('b TEXT DEFAULT "NULL"')]),
    "gatilho_when": ([_X.format("CHECK (1)"), _G.format("WHEN NEW.s IS NULL", "")],
                     [_X.format("CHECK (1)"), _G.format('WHEN NEW.s IS "NULL"', "")]),
    "gatilho_corpo": ([_X.format("CHECK (1)"), _G.format("", " WHERE NEW.s IS NULL")],
                      [_X.format("CHECK (1)"), _G.format("", ' WHERE NEW.s IS "NULL"')]),
    "indice_parcial_where": ([_X.format("CHECK (1)"), "CREATE INDEX ix ON x(a) WHERE s IS NULL"],
                             [_X.format("CHECK (1)"), 'CREATE INDEX ix ON x(a) WHERE s IS "NULL"']),
    "numero_com_expoente_contra_apelido": (["CREATE VIEW v AS SELECT 1e5"], ["CREATE VIEW v AS SELECT 1 e5"]),
    "hexadecimal_contra_apelido": (["CREATE VIEW v AS SELECT 0x10"], ["CREATE VIEW v AS SELECT 0 x10"]),
    "separador_de_digitos_contra_apelido": (["CREATE VIEW v AS SELECT 1_000"], ["CREATE VIEW v AS SELECT 1 _000"]),
    "blob_contra_coluna_com_apelido": (["CREATE TABLE t (x INTEGER) STRICT", "CREATE VIEW v AS SELECT x'AB' FROM t"],
                                       ["CREATE TABLE t (x INTEGER) STRICT", "CREATE VIEW v AS SELECT x 'AB' FROM t"]),
    "visao_null_contra_string_por_aspas_duplas": (["CREATE VIEW v AS SELECT NULL"], ['CREATE VIEW v AS SELECT "NULL"']),
    "literal_contendo_marcas_de_comentario": ([_X.format("CHECK (s <> '--x/*y*/')")], [_X.format("CHECK (s <> '')")]),
}


@pytest.mark.parametrize("caso", sorted(PARES_DISTINTOS))
def test_pares_semanticamente_diferentes_tem_assinaturas_diferentes(caso):
    a, b = PARES_DISTINTOS[caso]
    sa, sb = asg.extrair(_banco(depois=a)), asg.extrair(_banco(depois=b))
    assert sa.sha256 != sb.sha256
    comp = asg.comparar(sb, sa)
    assert comp.categoria == asg.ESTRUTURA_ADULTERADA, comp


def test_colisao_do_codex_e_recusada_contra_a_referencia_v1():
    con = _banco(_ddl(_tab("fornecedor", "id IS NULL", 'id IS "NULL"')))
    comp = _comparar(con)
    assert comp == asg.Comparacao(asg.ESTRUTURA_ADULTERADA, ("tabelas fornecedor: itens",))
    with pytest.raises(vf.EstruturaV1Reprovada):
        vf.conferir_assinatura_v1(con)
    con.close()


@pytest.mark.parametrize("tabela,de,para", [
    ("fornecedor", "id IS NULL", 'id IS "NULL"'),
    ("meio", "CHECK (natureza IN", 'CHECK ("natureza" IN'),
    ("pagamento", "estado IN ('efetivo')", 'estado IN ("efetivo")'),
])
def test_inspecao_e_backup_recalculado_recusam_delimitado_em_expressao(pares, tmp_path, tabela, de, para):
    """No banco com dados, a troca é feita direto no ``sqlite_master`` (o SQLite aceita os dois textos)."""
    par = _copia_do_par(pares["historico"], tmp_path / tabela)
    arquivo = _arquivo(par)
    _reescrever_sql(arquivo, tabela, de, para)
    with pytest.raises(vf.EstruturaV1Reprovada) as exc:
        vf.inspecionar_v1(arquivo)
    assert exc.value.comparacao.diferencas == (f"tabelas {tabela}: itens",)
    novo = _resselar(par, arquivo, "recalculado.json")
    antes = _arquivos(par.parent)
    with pytest.raises(bk.BackupInvalido, match="estrutura adulterada"):
        vf.verificar_backup_v1(novo)
    assert _arquivos(par.parent) == antes


@pytest.mark.parametrize("referencia,variante", [
    # nome de tabela, de coluna, de restrição, colação e tabela/colunas de FK: qualquer delimitador, sem caixa
    ("CREATE TABLE t (a TEXT COLLATE NOCASE, b TEXT, CONSTRAINT u UNIQUE (a, b), FOREIGN KEY (b) REFERENCES t (a))",
     'CREATE TABLE "T" ([A] TEXT COLLATE "nocase", `b` TEXT, CONSTRAINT [U] UNIQUE ("a", `B`), '
     'FOREIGN KEY ("b") REFERENCES [t] ("A"))'),
    # colunas de PRIMARY KEY de tabela com COLLATE e ordem
    ("CREATE TABLE t (a TEXT, b TEXT, PRIMARY KEY (a COLLATE nocase DESC, b))",
     'CREATE TABLE t ("a" TEXT, [b] TEXT, PRIMARY KEY ("A" COLLATE [NOCASE] desc, `b`))'),
    # cabeçalho de gatilho: nome, colunas de UPDATE OF e tabela
    ("CREATE TABLE t (a TEXT, b TEXT) | CREATE TRIGGER g BEFORE UPDATE OF a, b ON t BEGIN SELECT 1; END",
     'CREATE TABLE t (a TEXT, b TEXT) | CREATE TRIGGER "G" before update of [a], "B" on `T` BEGIN SELECT 1; END'),
    # cabeçalho de visão: nome e lista de colunas
    ("CREATE VIEW v (a) AS SELECT 1", 'CREATE VIEW "V" ([A]) AS SELECT 1'),
    # cabeçalho de índice: nome e tabela
    ("CREATE TABLE t (a TEXT) | CREATE INDEX ix ON t(a)", 'CREATE TABLE t (a TEXT) | CREATE INDEX "IX" ON [t](a)'),
    # comentário com aspas e apóstrofo não interfere; literal com a mesma caixa é igual
    ("CREATE TABLE t (a TEXT CHECK (a <> 'X'))",
     "CREATE TABLE t (a TEXT /* \"NULL\" it's */ CHECK (a <> 'X')) -- it's \"x\""),
])
def test_delimitadores_equivalentes_em_posicao_de_nome_sao_aceitos(referencia, variante):
    ra = asg.extrair(_banco(ddl=(), depois=referencia.split(" | ")))
    rb = asg.extrair(_banco(ddl=(), depois=variante.split(" | ")))
    assert asg.comparar(rb, ra).valida and ra.sha256 == rb.sha256


@pytest.mark.parametrize("referencia,variante", [
    # coluna de índice pode ser expressão: delimitado ali fica estrito (falha fechado, limitação aceita)
    ("CREATE TABLE t (a TEXT) | CREATE INDEX ix ON t(a)", 'CREATE TABLE t (a TEXT) | CREATE INDEX ix ON t("a")'),
    # tipo declarado delimitado
    ("CREATE TABLE t (a TEXT)", 'CREATE TABLE t (a "TEXT")'),
    # FOR EACH ROW é opcional e equivalente no SQLite, mas a assinatura não o omite (falso positivo aceito)
    ("CREATE TABLE t (a TEXT) | CREATE TRIGGER g AFTER INSERT ON t FOR EACH ROW BEGIN SELECT 1; END",
     "CREATE TABLE t (a TEXT) | CREATE TRIGGER g AFTER INSERT ON t BEGIN SELECT 1; END"),
])
def test_casos_nao_demonstrados_seguros_ficam_estritos(referencia, variante):
    ra = asg.extrair(_banco(ddl=(), depois=referencia.split(" | ")))
    rb = asg.extrair(_banco(ddl=(), depois=variante.split(" | ")))
    assert not asg.comparar(rb, ra).valida


def test_lexer_respeita_as_fronteiras_de_token_do_sqlite():
    assert asg.tokens("SELECT 1e5, 1 e5, 0X1F, 1_000, .5, x'AB', X'ab'") == [
        "select", "1e5", ",", "1", "e5", ",", "0x1f", ",", "1_000", ",", ".5", ",", "x'ab'", ",", "x'ab'"]
    assert asg.tokens("a<=b a< =b a||b a->>'$' a->'$'") == [
        "a", "<=", "b", "a", "<", "=", "b", "a", "||", "b", "a", "->>", "'$'", "a", "->", "'$'"]
    assert asg.tokens("SELECT 'it''s -- nao e comentario' /* \"x\" */ -- fim") == [
        "select", "'it''s -- nao e comentario'"]
    assert asg.tokens("SELECT a /* sem fim") == ["select", "a"]          # o SQLite aceita comentário final aberto
    assert asg.tokens("SELECT a\u00a0b") == ["select", "a\u00a0b"]        # U+00A0 não é espaço no SQLite
    # no início de token: o SQLite lê U+00A0 como letra de identificador e VT como token não reconhecido
    assert asg.tokens("SELECT 1, b") == ["select", "1", ",", " b"]
    assert asg.tokens("SELECT ab") == ["select", "a", "", "b"]


def test_nome_delimitado_com_delimitador_duplicado_tem_forma_unica():
    """Em posição de nome, o escape de cada delimitador é desfeito antes de comparar e a aspa interna é reescapada."""
    assert asg.tokens('CREATE TABLE "a""b" (x TEXT)') == asg.tokens('CREATE TABLE [a"b] (x TEXT)')
    assert asg.tokens("CREATE TABLE `a``b` (x TEXT)") == asg.tokens("CREATE TABLE [a`b] (x TEXT)")
    assert asg.tokens('CREATE TABLE [a"b] (x TEXT)')[2] == '"a""b"'
    assert asg.tokens('CREATE TABLE "a""b" (x TEXT)') != asg.tokens('CREATE TABLE "ab" (x TEXT)')


# ================================================================== S4.2-R1, B2: criacao só no primeiro elo

def _inserir_criacao_no_fim(arquivo: Path) -> None:
    """Acrescenta um elo ``criacao`` coerente no fim (selo pela fórmula congelada, meta acompanhando)."""
    con = sqlite3.connect(arquivo, isolation_level=None)
    try:
        rev, ger, cab = con.execute("SELECT revisao, geracao, cabeca_cadeia FROM meta").fetchone()
        det, cri = '{"inseridos": {}}', "2026-10-13T16:00:00+00:00"
        h = contrato.selo_auditoria_v1(cab, rev + 1, ger, "criacao", None, None, det, cri)
        con.execute("INSERT INTO auditoria (revisao, geracao, tipo, operation_id, request_hash, detalhe, criado_em, "
                    "anterior, hash) VALUES (?, ?, 'criacao', NULL, NULL, ?, ?, ?, ?)", (rev + 1, ger, det, cri, cab, h))
        con.execute("UPDATE meta SET revisao = ?, cabeca_cadeia = ?", (rev + 1, h))
    finally:
        con.close()


@pytest.mark.parametrize("caso,base", [
    ("criacao_no_fim_do_historico", "historico"),
    ("criacao_no_fim_do_restaurado", "geracoes"),
    ("criacao_no_fim_do_estado_inicial", "vazio"),
    ("operacao_renomeada_para_criacao_no_meio", "historico"),
    ("operacao_renomeada_para_criacao_com_operation_id", "historico"),
])
def test_criacao_fora_do_primeiro_elo_e_rejeitada(pares, tmp_path, caso, base):
    par = _copia_do_par(pares[base], tmp_path / caso)
    arquivo = _arquivo(par)
    if caso.startswith("criacao_no_fim"):
        _inserir_criacao_no_fim(arquivo)                # já sai com selo, encadeamento e cabeça coerentes
    else:
        seq = _seq_de(arquivo, "operation_id IS NOT NULL AND revisao = 2")
        sem_op = ", operation_id = NULL, request_hash = NULL" if caso.endswith("_no_meio") else ""
        _alterar(arquivo, f"UPDATE auditoria SET tipo = 'criacao'{sem_op} WHERE seq = {seq}",
                 sem_gatilhos=["auditoria_sem_update"])
        _ressselar_cadeia(arquivo)
    con = sqlite3.connect(f"{arquivo.resolve().as_uri()}?mode=ro", uri=True)
    rev, ger = con.execute("SELECT revisao, geracao FROM meta").fetchone()
    con.close()
    antes = _arquivos(par.parent)
    with pytest.raises(vf.InspecaoV1Reprovada, match="criacao fora do primeiro elo"):
        vf.inspecionar_v1(arquivo)
    novo = _resselar(par, arquivo, "recalculado.json", revisao=rev, geracao=ger)
    depois_do_manifesto = _arquivos(par.parent)
    with pytest.raises(bk.BackupInvalido, match="criacao fora do primeiro elo"):
        vf.verificar_backup_v1(novo)
    assert _arquivos(par.parent) == depois_do_manifesto
    assert {k: v for k, v in depois_do_manifesto.items() if k != "recalculado.json"} == antes


@pytest.mark.parametrize("nome", ["vazio", "historico", "funcionarios", "geracoes"])
def test_cadeias_legitimas_tem_uma_unica_criacao_no_inicio_e_sao_aceitas(pares, nome):
    tipos = [t for t, _g in _geracoes(_arquivo(pares[nome]))]
    assert tipos[0] == "criacao" and tipos.count("criacao") == 1
    assert vf.inspecionar_v1(_arquivo(pares[nome])).elos == len(tipos)
