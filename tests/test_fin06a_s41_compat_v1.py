"""FIN-06A S4.1: compatibilidade de leitura e verificação de bancos e backups do esquema 1 (contratos B1 e B2).

Só dados sintéticos, em pastas temporárias. Nada aqui escreve no banco ou no backup que está sendo lido; as adulterações
são feitas em cópias.
"""
import ast
import hashlib
import json
import shutil
import sqlite3
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from casa_v2.persistencia import backup as bk
from casa_v2.persistencia import esquema, identificacao as idf, manifesto as mf
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.legado_v1 import contrato, verificacao as vf
from casa_v2.persistencia.legado_v1.digest import digest_v1
from casa_v2.persistencia.legado_v1.leitor import LeituraV1Invalida, hash_de_linhas_v1, ler_v1
from casa_v2.persistencia.repositorio import RepositorioSqlite
from casa_v2.dominio import domain
from tests.apoio import fixtures_v1 as fx
from tests.apoio import oraculo_102
from tests.apoio.escritor_v1 import escritor_v1, tabelas_v1

#: Digests dourados do esquema 1, gerados uma vez com o código do HEAD ec2fdff (antes de qualquer mudança de domínio).
DIGEST_DOURADO = {
    "vazio": "4b69333a3a9c783b7148b092e68f51d23c03f81a1a4a3602637acf3fa5eee87e",
    "historico": "2603ff99ddd23c46a4fabba4af484759696898f8c74f7f571a9a4d135efe2f7a",
    "funcionarios": "2dc895c8aeeaa0b6de634a4d6cded17dc88b58133394ff856f9af50731d186fe",
}
#: SHA-256 de "\n".join(DDL) do esquema 1 (igual ao de MIGRACOES[1] do esquema.py da1cc2f6...74cb8).
DDL_DOURADO = "31e03bf7f53a491756ceb3b91f112a8792c1758515b0c360b837ba5797634e78"


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _arquivos(pasta: Path) -> dict[str, str]:
    return {p.name: _sha(p) for p in sorted(Path(pasta).iterdir()) if p.is_file()}


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory):
    """Para cada fixture: o banco (fechado) e o manifesto de um backup F1 dele."""
    base = tmp_path_factory.mktemp("fx_v1")
    saida = {}
    for nome, construir in fx.FIXTURES.items():
        banco = construir(base / f"{nome}.sqlite")
        saida[nome] = (banco, fx.criar_backup_f1(banco, base / f"backups_{nome}"))
    return saida


def _copia_do_par(manifesto: Path, destino: Path) -> Path:
    destino.mkdir(parents=True, exist_ok=True)
    m = json.loads(manifesto.read_text(encoding="utf-8"))
    shutil.copy2(manifesto, destino / manifesto.name)
    shutil.copy2(manifesto.with_name(m["arquivo"]), destino / m["arquivo"])
    return destino / manifesto.name


def _copia_do_arquivo(manifesto: Path, destino: Path) -> Path:
    m = json.loads(manifesto.read_text(encoding="utf-8"))
    destino.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copy2(manifesto.with_name(m["arquivo"]), destino / m["arquivo"]))


def _alterar(arquivo: Path, *instrucoes, sem_gatilhos=()):
    """Altera uma CÓPIA: derruba os gatilhos indicados, executa e recria cada gatilho com o mesmo texto."""
    con = sqlite3.connect(arquivo, isolation_level=None)
    try:
        con.execute("PRAGMA foreign_keys = OFF")
        textos = {n: con.execute("SELECT sql FROM sqlite_master WHERE name = ?", (n,)).fetchone()[0]
                  for n in sem_gatilhos}
        for n in sem_gatilhos:
            con.execute(f"DROP TRIGGER {n}")
        for sql in instrucoes:
            con.execute(sql)
        for sql in textos.values():
            con.execute(sql)
    finally:
        con.close()


def _manifesto_novo(pasta: Path, nome_json: str, **campos) -> Path:
    """Grava um manifesto com o escritor do 1.0.x (selo recalculado), num nome novo."""
    caminho = pasta / nome_json
    bk._gravar_manifesto(caminho, bk.Manifesto(**campos))
    return caminho


def _campos(manifesto: Path) -> dict:
    corpo = json.loads(manifesto.read_text(encoding="utf-8"))
    corpo.pop("selo")
    return corpo


def _json_selado(caminho: Path, campos: dict, *, crlf=False) -> Path:
    corpo = dict(campos)
    corpo["selo"] = mf.selo_dos_campos(campos)
    texto = json.dumps(corpo, sort_keys=True, indent=1)
    caminho.write_bytes((texto.replace("\n", "\r\n") if crlf else texto).encode("utf-8"))
    return caminho


# ================================================================== contrato congelado (T-B1-09)

def test_contrato_tem_as_35_instrucoes_douradas_e_igual_ao_esquema_vivo_de_hoje():
    assert len(contrato.DDL) == 35
    assert sum(s.startswith("CREATE TABLE") for s in contrato.DDL) == 16
    assert sum(s.startswith("CREATE TRIGGER") for s in contrato.DDL) == 19
    assert hashlib.sha256("\n".join(contrato.DDL).encode()).hexdigest() == DDL_DOURADO
    assert contrato.DDL == esquema.MIGRACOES[1]          # a migração 1 viva é literal e igual ao contrato (S4.3)
    assert contrato.APPLICATION_ID == esquema.APPLICATION_ID and contrato.VERSAO == 1


def test_contrato_nao_importa_esquema_nem_dominio_vivos():
    arvore = ast.parse(Path(contrato.__file__).read_text(encoding="utf-8"))
    importados = {n.name for no in ast.walk(arvore) if isinstance(no, ast.Import) for n in no.names}
    importados |= {no.module for no in ast.walk(arvore) if isinstance(no, ast.ImportFrom)}
    assert importados <= {"__future__", "hashlib"}


def test_tabelas_e_campos_do_contrato_correspondem_ao_layout_1x():
    # S4.3: o esquema vivo é o 2; as 13 tabelas do contrato são o prefixo de TABELAS e só ``entrada`` ganhou uma coluna (no fim).
    n = len(contrato.TABELAS_V1)
    assert [(t, g, c) for t, g, c, _ in contrato.TABELAS_V1] == [(t.nome, t.grupo, t.classe) for t in esquema.TABELAS[:n]]
    for (nome, _g, _c, colunas), viva in zip(contrato.TABELAS_V1, esquema.TABELAS[:n]):
        v2 = tuple((c.nome, c.tipo) for c in viva.colunas)
        assert v2 == colunas + ((("corrige_id", "id"),) if nome == "entrada" else ()), nome
    assert set(contrato.CAMPOS_LEDGER_V1) == {t.grupo for t in esquema.TABELAS[:n]} | {"data_corte"}


def test_selo_de_auditoria_congelado_igual_ao_do_repositorio():
    from casa_v2.persistencia.repositorio import selo_auditoria
    args = ("0" * 64, 3, 1, "registrar_entrada", "a" * 36, "b" * 64, '{"inseridos":{}}', "2026-10-13T12:00:00+00:00")
    assert contrato.selo_auditoria_v1(*args) == selo_auditoria(*args)
    assert contrato.selo_auditoria_v1("0" * 64, 0, 1, "criacao", None, None, "{}", "x") == \
        selo_auditoria("0" * 64, 0, 1, "criacao", None, None, "{}", "x")


# ================================================================== identificação (T-B1-01)

def _banco_cru(caminho: Path, *, user_version=1, application_id=contrato.APPLICATION_ID) -> Path:
    con = sqlite3.connect(caminho, isolation_level=None)
    try:
        con.execute("CREATE TABLE t (x)")
        con.execute(f"PRAGMA user_version = {user_version}")
        con.execute(f"PRAGMA application_id = {application_id}")
    finally:
        con.close()
    return caminho


def test_identifica_banco_v1_sem_criar_nem_alterar_arquivos(fixtures):
    banco, manifesto = fixtures["historico"]
    for arquivo, wal in ((banco, True), (manifesto.with_name(_campos(manifesto)["arquivo"]), False)):
        antes = _arquivos(arquivo.parent)
        i = idf.identificar(arquivo)
        assert (i.classe, i.versao, i.modo_wal, i.suportado) == (idf.ESQUEMA_1, 1, wal, True)
        assert _arquivos(arquivo.parent) == antes


@pytest.mark.parametrize("versao,classe,trecho", [
    (2, idf.ESQUEMA_2, "ainda nao suportado"),
    (3, idf.ESQUEMA_DESCONHECIDO, "versao mais nova"),
    (99, idf.ESQUEMA_DESCONHECIDO, "versao mais nova"),
    (0, idf.ESQUEMA_DESCONHECIDO, "nao reconhecida"),
    (-1, idf.ESQUEMA_DESCONHECIDO, "nao reconhecida"),
])
def test_versoes_nao_suportadas_tem_mensagem_explicita(tmp_path, versao, classe, trecho):
    i = idf.identificar(_banco_cru(tmp_path / "b.sqlite", user_version=versao))
    assert (i.classe, i.versao, i.suportado) == (classe, versao, False)
    assert trecho in i.mensagem


def test_application_id_errado_nao_e_banco_cdl(tmp_path):
    assert idf.identificar(_banco_cru(tmp_path / "b.sqlite", application_id=7)).classe == idf.NAO_CDL


def test_arquivo_que_nao_e_sqlite_e_auxiliares_nunca_sao_apagados(tmp_path):
    texto = tmp_path / "b.sqlite"
    texto.write_bytes(b"isto nao e um banco" * 20)
    assert idf.identificar(texto).classe == idf.NAO_CDL
    (tmp_path / "b.sqlite-wal").write_bytes(b"w")
    (tmp_path / "b.sqlite-shm").write_bytes(b"s")
    antes = _arquivos(tmp_path)
    i = idf.identificar(texto)
    assert (i.classe, i.auxiliares) == (idf.AUXILIARES_PRESENTES, ("-wal", "-shm"))
    assert _arquivos(tmp_path) == antes


def test_cabecalho_truncado_ou_invalido_e_ilegivel_e_ausente_e_ausente(tmp_path, fixtures):
    banco, _ = fixtures["vazio"]
    curto = tmp_path / "curto.sqlite"
    curto.write_bytes(banco.read_bytes()[:60])
    assert idf.identificar(curto).classe == idf.ILEGIVEL
    pagina = tmp_path / "pagina.sqlite"
    bruto = bytearray(banco.read_bytes()[:4096])
    bruto[16:18] = (300).to_bytes(2, "big")
    pagina.write_bytes(bytes(bruto))
    assert idf.identificar(pagina).classe == idf.ILEGIVEL
    assert idf.identificar(tmp_path / "nao_existe.sqlite").classe == idf.AUSENTE
    assert idf.identificar(tmp_path).classe == idf.AUSENTE


# ================================================================== leitura, digest e hash (T-B1-03, 04, 07, 11)

@pytest.mark.parametrize("nome", sorted(fx.FIXTURES))
def test_digest_v1_reproduz_o_digest_historico(fixtures, nome):
    banco, _ = fixtures[nome]
    with escritor_v1():  # o código vivo grava o esquema 2; o digest histórico é o do escritor 1 (S4.3)
        repo = RepositorioSqlite.abrir(banco, relogio=fx.relogio())
        try:
            vivo = digest_ledger(repo.carregar().ledger)
        finally:
            repo.fechar()
    con = sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
    try:
        dados = ler_v1(con)
    finally:
        con.close()
    assert digest_v1(dados) == vivo == DIGEST_DOURADO[nome]


def test_leitor_devolve_tipos_e_ordem_do_layout(fixtures):
    _, manifesto = fixtures["historico"]
    insp = vf.inspecionar_v1(manifesto.with_name(_campos(manifesto)["arquivo"]))
    d = insp.dados
    assert d.installation_id == fx.INSTALACAO and d.data_corte == fx.CORTE and d.geracao == 1
    obr = d.grupos["obrigacoes"]
    assert [o["descricao"] for o in obr] == [f"Compra {i:05d}" for i in range(24)]
    assert all(type(o["valor_original"]) is Decimal and o["valor_original"].as_tuple().exponent == -2 for o in obr)
    assert all(type(o["data_origem"]) is date for o in obr)
    assert all(type(c["ativo"]) is bool for c in d.grupos["contas"])
    assert d.grupos["entradas"][2]["valor"] == Decimal("0.01")
    assert len(d.grupos["estornos_transferencia"]) == 1 and d.grupos["cheque_eventos"] == ()


def test_dominio_vivo_aceita_os_ledgers_lidos_do_esquema_1(fixtures):
    for banco, manifesto in fixtures.values():
        insp = vf.inspecionar_v1(manifesto.with_name(_campos(manifesto)["arquivo"]))
        domain.validate_ledger(vf.ledger_do_dominio(insp.dados))


def _linha_valida(tabela, seq=1):
    """Uma linha que satisfaz os CHECK do esquema 1 (valores sintéticos; FKs desligadas no banco de teste)."""
    t = {x.nome: x for x in tabelas_v1()}[tabela]
    valores = {"seq": seq}
    for c in t.colunas:
        valores[c.nome] = {"id": "1" * 36, "texto": "a", "dinheiro": 150, "data": "2026-01-01", "bool": 1,
                           "int": 1}.get(c.tipo) if c.tipo != "enum" else c.valores[0]
    return valores


def _alternativo(coluna, valor):
    if coluna.tipo == "enum":
        outros = [v for v in coluna.valores if v != valor]
        return outros[0] if outros else (None if coluna.anulavel else ...)
    return {"id": "2" * 36, "texto": "b", "dinheiro": 151, "data": "2026-01-02", "bool": 0, "int": 2}[coluna.tipo]


def _banco_de_linhas(linhas):
    con = sqlite3.connect(":memory:", isolation_level=None)
    for sql in contrato.DDL:
        con.execute(sql)
    for tabela, valores in linhas.items():
        nomes = ", ".join(valores)
        con.execute(f"INSERT INTO {tabela} ({nomes}) VALUES ({', '.join('?' * len(valores))})", tuple(valores.values()))
    return con


def test_hash_por_tabela_muda_com_qualquer_celula_e_com_seq_em_cada_uma_das_13_tabelas():
    base = {t.nome: _linha_valida(t.nome) for t in tabelas_v1()}
    con = _banco_de_linhas(base)
    referencia = hash_de_linhas_v1(con)
    con.close()
    assert set(referencia) == {t.nome for t in tabelas_v1()}
    casos = 0
    for t in tabelas_v1():
        variantes = [("seq", 2)] + [(c.nome, _alternativo(c, base[t.nome][c.nome])) for c in t.colunas]
        for coluna, novo in variantes:
            if novo is ...:
                continue                                  # enum de um único valor, não anulável
            linhas = {**base, t.nome: {**base[t.nome], coluna: novo}}
            con = _banco_de_linhas(linhas)
            h = hash_de_linhas_v1(con)
            con.close()
            assert h[t.nome] != referencia[t.nome], (t.nome, coluna)
            assert {k: v for k, v in h.items() if k != t.nome} == {k: v for k, v in referencia.items() if k != t.nome}
            casos += 1
    assert casos > 100


def test_leitor_recusa_celula_fora_do_contrato():
    con = sqlite3.connect(":memory:", isolation_level=None)
    for sql in contrato.DDL:
        con.execute(sql.replace(") STRICT", ")"))         # sem STRICT, o SQLite aceitaria texto em coluna de dinheiro
    con.execute("INSERT INTO meta VALUES (1, ?, NULL, 0, 1, ?)", ("1" * 36, "0" * 64))
    linha = _linha_valida("conta")
    linha["saldo_abertura"] = "1.50"
    con.execute(f"INSERT INTO conta ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})", tuple(linha.values()))
    with pytest.raises(LeituraV1Invalida, match="dinheiro fora do contrato"):
        ler_v1(con)


# ================================================================== inspeção (T-B1-08, assinatura N1 estrita)

@pytest.mark.parametrize("caso,instrucoes,gatilhos,motivo", [
    ("selo_do_elo", ["UPDATE auditoria SET criado_em = 'x' WHERE revisao = 1"], ["auditoria_sem_update"],
     "selo que nao confere"),
    ("cabeca_da_meta", [f"UPDATE meta SET cabeca_cadeia = '{'e' * 64}'"], [], "cabeca da cadeia diverge"),
    ("operacao_sem_elo", ["DELETE FROM operacao_registrada WHERE seq = (SELECT max(seq) FROM operacao_registrada)"],
     ["op_reg_sem_delete"], "nao correspondem"),
    ("operacao_divergente", [f"UPDATE operacao_registrada SET request_hash = '{'f' * 64}' WHERE seq = 1"],
     ["op_reg_sem_update"], "sem elo correspondente"),
    ("resultado_ilegivel", ["UPDATE operacao_registrada SET resultado = 'nao json' WHERE seq = 1"],
     ["op_reg_sem_update"], "resultado ilegivel"),
    ("linha_sem_procedencia", [f"INSERT INTO fornecedor (id, nome, ativo) VALUES ('{'3' * 36}', 'Intruso', 1)"], [],
     "sem procedencia"),
    ("chave_estrangeira", [f"UPDATE obrigacao SET fornecedor_id = '{'4' * 36}' WHERE seq = 1"], [],
     "foreign_key_check"),
    ("ledger_invalido", ["UPDATE obrigacao SET valor_original = 1 WHERE seq = 1"], [], "ledger invalido"),
    ("coluna_extra", ["ALTER TABLE fornecedor ADD COLUMN extra TEXT"], [], "estrutura"),
    ("gatilho_removido", ["DROP TRIGGER pagamento_sem_update"], [], "estrutura"),
    ("gatilho_enfraquecido", ["DROP TRIGGER pagamento_sem_delete",
                              "CREATE TRIGGER pagamento_sem_delete BEFORE DELETE ON pagamento WHEN 0 "
                              "BEGIN SELECT RAISE(ABORT, 'registro imutavel: pagamento'); END"], [], "estrutura"),
    ("indice_extra", ["CREATE INDEX extra ON entrada(data)"], [], "estrutura"),
    ("view_extra", ["CREATE VIEW v AS SELECT 1"], [], "estrutura"),
    ("tabela_extra", ["CREATE TABLE extra (x INTEGER) STRICT"], [], "estrutura"),
    ("versao_trocada", ["PRAGMA user_version = 2"], [], "versao de esquema diferente de 1"),
    ("application_id", ["PRAGMA application_id = 7"], [], "application_id"),
])
def test_inspecao_reprova_adulteracoes(fixtures, tmp_path, caso, instrucoes, gatilhos, motivo):
    _, manifesto = fixtures["historico"]
    copia = _copia_do_arquivo(manifesto, tmp_path / caso)
    _alterar(copia, *instrucoes, sem_gatilhos=gatilhos)
    with pytest.raises(vf.InspecaoV1Reprovada, match=motivo):
        vf.inspecionar_v1(copia)


def test_texto_equivalente_do_ddl_nao_e_deriva():
    variado = sqlite3.connect(":memory:")
    for sql in contrato.DDL:
        variado.execute("/* comentario */ " + sql.replace(" (", "  (\n").replace("CREATE", "create"))
    vf.conferir_estrutura_v1(variado)
    variado.close()
    assert vf.normalizar_sql("CREATE TABLE \"a\" ( x  INTEGER ) -- c") == vf.normalizar_sql("create table a (x integer)")
    assert vf.normalizar_sql("SELECT 'Abc'") != vf.normalizar_sql("SELECT 'abc'")


def test_inspecao_aceita_modo_wal_sem_auxiliares_e_reprova_auxiliares_e_corrupcao(fixtures, tmp_path):
    """O banco da 1.0.x fica com o modo WAL no cabeçalho depois do fechamento normal: sem auxiliares ele é aceito, lido de
    forma imutável (nada é escrito) e dá o mesmo resultado que a cópia em modo rollback (decisão D16)."""
    _, manifesto = fixtures["vazio"]
    wal = _copia_do_arquivo(manifesto, tmp_path / "wal")
    rollback = vf.inspecionar_v1(wal)
    _alterar(wal, "PRAGMA journal_mode = WAL")
    assert idf.identificar(wal).modo_wal
    antes = wal.read_bytes()
    lida = vf.inspecionar_v1(wal)
    assert (lida.digest, lida.hash_por_tabela) == (rollback.digest, rollback.hash_por_tabela)
    assert wal.read_bytes() == antes and not [p for p in wal.parent.glob(wal.name + "-*")]
    aux = _copia_do_arquivo(manifesto, tmp_path / "aux")
    journal = aux.with_name(aux.name + "-journal")
    journal.write_bytes(b"")
    with pytest.raises(vf.InspecaoV1Reprovada, match="auxiliares"):
        vf.inspecionar_v1(aux)
    assert journal.exists()
    _, manifesto_h = fixtures["historico"]
    corrompido = _copia_do_arquivo(manifesto_h, tmp_path / "corrompido")
    bruto = bytearray(corrompido.read_bytes())
    for i in range(4096 + 100, len(bruto) - 4096, 997):
        bruto[i] ^= 0xFF
    corrompido.write_bytes(bytes(bruto))
    with pytest.raises(vf.InspecaoV1Reprovada):
        vf.inspecionar_v1(corrompido)


# ================================================================== manifestos (T-B2-01, 03, 04, 05)

def test_manifesto_f1_do_escritor_legado_lido_em_crlf_e_lf(fixtures, tmp_path):
    _, manifesto = fixtures["funcionarios"]
    campos = _campos(manifesto)
    lido = mf.ler(manifesto)
    assert (lido.formato, lido.esquema, lido.avisos) == ("F1", 1, ())
    assert lido.manifesto == bk.Manifesto(**campos)
    for crlf in (True, False):
        p = _json_selado(tmp_path / f"{manifesto.stem}.json", campos, crlf=crlf)
        assert (b"\r\n" in p.read_bytes()) is crlf
        assert mf.ler(p).manifesto == lido.manifesto


def test_ler_e_verificar_nao_alteram_nenhum_par_legado(fixtures):
    for _, manifesto in fixtures.values():
        antes = _arquivos(manifesto.parent)
        mf.ler(manifesto)
        vf.verificar_backup_v1(manifesto)
        idf.identificar(manifesto.with_name(_campos(manifesto)["arquivo"]))
        assert _arquivos(manifesto.parent) == antes


def _variar(campos, **alteracoes):
    novo = dict(campos)
    for k, v in alteracoes.items():
        if v is KeyError:
            novo.pop(k)
        else:
            novo[k] = v
    return novo


@pytest.mark.parametrize("alteracoes,motivo", [
    ({"tamanho": True}, "tamanho"), ({"tamanho": -1}, "tamanho"), ({"tamanho": 0}, "tamanho"),
    ({"tamanho": 10.0}, "tamanho"), ({"sha256": "A" * 64}, "sha256"), ({"cabeca": "a" * 63}, "cabeca"),
    ({"digest_ledger": 1}, "digest_ledger"), ({"installation_id": "x" * 36}, "installation_id"),
    ({"installation_id": "A1B2C3D4-0000-0000-0000-000000000000"}, "installation_id"),
    ({"geracao": 0}, "geracao"), ({"geracao": "1"}, "geracao"), ({"revisao": -1}, "revisao"),
    ({"criado_em": ""}, "criado_em"), ({"criado_em": "x" * 65}, "criado_em"), ({"criado_em": "diaç"}, "criado_em"),
    ({"arquivo": "..\\fora.sqlite"}, "arquivo"), ({"arquivo": "../fora.sqlite"}, "arquivo"),
    ({"arquivo": "C:fora.sqlite"}, "arquivo"), ({"arquivo": "backup.db"}, "arquivo"), ({"arquivo": ".sqlite"}, "arquivo"),
    ({"arquivo": "CON.sqlite"}, "arquivo"), ({"arquivo": "a|b.sqlite"}, "arquivo"),
    ({"extra": 1}, "formato nao reconhecido"), ({"criado_em": KeyError}, "formato nao reconhecido"),
])
def test_campos_invalidos_extras_e_ausentes_sao_rejeitados_com_selo_correto(fixtures, tmp_path, alteracoes, motivo):
    _, manifesto = fixtures["vazio"]
    p = _json_selado(tmp_path / "m.json", _variar(_campos(manifesto), **alteracoes))
    with pytest.raises(mf.ManifestoInvalido, match=motivo) as erro:
        mf.ler(p)
    assert isinstance(erro.value, bk.BackupInvalido)
    assert len(str(erro.value)) <= 80                     # não ecoa o valor recebido


def test_rejeicoes_de_forma(fixtures, tmp_path):
    _, manifesto = fixtures["vazio"]
    original = manifesto.read_bytes()
    corpo = json.loads(original)
    casos = {
        "selo adulterado": json.dumps({**corpo, "selo": "0" * 64}).encode(),
        "sem selo": json.dumps({k: v for k, v in corpo.items() if k != "selo"}).encode(),
        "selo nao texto": json.dumps({**corpo, "selo": 5}).encode(),
        "valor adulterado": json.dumps({**corpo, "revisao": corpo["revisao"] + 1}).encode(),
        "chave duplicada": original.replace(b'"revisao":', b'"revisao": 0, "revisao":', 1),
        "bom": b"\xef\xbb\xbf" + original,
        "truncado": original[: len(original) // 2],
        "utf8 invalido": original.replace(b'"criado_em"', b'"criado_em\xff"', 1),
        "nan": original.replace(b'"tamanho": ', b'"tamanho": NaN, "x": ', 1),
        "lista no topo": b"[1, 2]",
        "grande": b" " * (mf.LIMITE_BYTES + 1),
    }
    for nome, bruto in casos.items():
        p = tmp_path / f"{nome}.json"
        p.write_bytes(bruto)
        with pytest.raises(mf.ManifestoInvalido):
            mf.ler(p)
    with pytest.raises(bk.BackupInvalido, match="ausente ou corrompido"):
        mf.ler(tmp_path / "nao_existe.json")


def test_f1_com_esquema_e_f2_sem_esquema_e_versoes(fixtures, tmp_path):
    _, manifesto = fixtures["vazio"]
    campos = _campos(manifesto)
    corpo = json.loads(manifesto.read_text(encoding="utf-8"))
    f1_com_esquema = tmp_path / "a.json"
    f1_com_esquema.write_text(json.dumps({**corpo, "esquema": 1}), encoding="utf-8")
    with pytest.raises(mf.ManifestoInvalido, match="selo"):
        mf.ler(f1_com_esquema)                            # as chaves mudaram: é F2, e o selo F2 não confere
    f2 = {**campos, "esquema": 2}
    f2_sem_esquema = tmp_path / "b.json"
    f2_sem_esquema.write_text(json.dumps({**campos, "selo": mf.selo_dos_campos(f2)}), encoding="utf-8")
    with pytest.raises(mf.ManifestoInvalido, match="selo"):
        mf.ler(f2_sem_esquema)
    for esquema_, erro in ((1, mf.ManifestoInvalido), (0, mf.ManifestoInvalido), (True, mf.ManifestoInvalido),
                           ("2", mf.ManifestoInvalido), (2, mf.ManifestoNaoSuportado),
                           (3, mf.ManifestoDeVersaoMaisNova), (40, mf.ManifestoDeVersaoMaisNova)):
        p = _json_selado(tmp_path / f"e_{esquema_!r}.json", {**campos, "esquema": esquema_})
        with pytest.raises(erro) as e:
            mf.ler(p)
        assert isinstance(e.value, bk.BackupInvalido)
    with pytest.raises(mf.ManifestoNaoSuportado, match="esquema 2: ainda nao suportado"):
        mf.ler(_json_selado(tmp_path / "f2.json", {**campos, "esquema": 2}))


def test_nome_divergente_e_aviso_e_nome_sem_cabeca_e_aceito(fixtures, tmp_path):
    _, manifesto = fixtures["historico"]
    par = _copia_do_par(manifesto, tmp_path / "par")
    campos = _campos(par)
    sem_cabeca = f"backup-g{campos['geracao']:03d}-r{campos['revisao']:08d}.sqlite"
    (par.parent / campos["arquivo"]).rename(par.parent / sem_cabeca)
    par.unlink()
    novo = _manifesto_novo(par.parent, sem_cabeca.replace(".sqlite", ".json"), **{**campos, "arquivo": sem_cabeca})
    assert mf.ler(novo).avisos == ()
    assert vf.verificar_backup_v1(novo).manifesto.arquivo == sem_cabeca
    with escritor_v1():  # o leitor vivo é o do esquema 2 (S4.3); o do esquema 1 é o escritor 1
        assert bk.verificar_backup(novo).arquivo == sem_cabeca  # o leitor do esquema 1 também aceita
    outro = novo.with_name("outro-nome.json")
    shutil.copy2(novo, outro)
    assert mf.ler(outro).avisos == (mf.AVISO_NOME_DIVERGENTE,)
    assert vf.verificar_backup_v1(outro).avisos == (mf.AVISO_NOME_DIVERGENTE,)


# ================================================================== verificação do par F1 (T-B2-02, 06)

@pytest.mark.parametrize("nome", sorted(fx.FIXTURES))
def test_backup_f1_verificado_como_o_leitor_atual(fixtures, nome):
    _, manifesto = fixtures[nome]
    lido = vf.verificar_backup_v1(manifesto)
    with escritor_v1():  # o leitor vivo é o do esquema 2 (S4.3); o do esquema 1 é o escritor 1
        assert lido.manifesto == bk.verificar_backup(manifesto)
    assert lido.manifesto.digest_ledger == DIGEST_DOURADO[nome]


def test_verificacao_do_par_falha_fechada(fixtures, tmp_path):
    _, manifesto = fixtures["historico"]

    def par(nome):
        return _copia_do_par(manifesto, tmp_path / nome)

    ausente = par("ausente")
    (ausente.parent / _campos(ausente)["arquivo"]).unlink()
    truncado = par("truncado")
    alvo = truncado.parent / _campos(truncado)["arquivo"]
    alvo.write_bytes(alvo.read_bytes()[:-4096])
    trocado = par("trocado")
    alvo = trocado.parent / _campos(trocado)["arquivo"]
    bruto = bytearray(alvo.read_bytes())
    bruto[5000] ^= 1
    alvo.write_bytes(bytes(bruto))
    casos = [(ausente, "ausente"), (truncado, "sha256 ou tamanho"), (trocado, "sha256 ou tamanho")]
    for m, motivo in casos:
        with pytest.raises(bk.BackupInvalido, match=motivo):
            vf.verificar_backup_v1(m)
        with pytest.raises(bk.BackupInvalido):
            bk.verificar_backup(m)                         # o leitor atual também recusa


def _resselar(par: Path, arquivo: Path, nome_json: str, **alteracoes) -> Path:
    campos = {**_campos(par), "sha256": _sha(arquivo), "tamanho": arquivo.stat().st_size, **alteracoes}
    return _manifesto_novo(par.parent, nome_json, **campos)


def test_esquema_do_arquivo_divergente_e_conteudo_divergente(fixtures, tmp_path):
    _, manifesto = fixtures["historico"]
    p = _copia_do_par(manifesto, tmp_path / "v2")
    arquivo = p.parent / _campos(p)["arquivo"]
    _alterar(arquivo, "PRAGMA user_version = 2")
    with pytest.raises(bk.BackupInvalido, match="esquema do arquivo diverge do manifesto"):
        vf.verificar_backup_v1(_resselar(p, arquivo, "v2.json"))
    p = _copia_do_par(manifesto, tmp_path / "conteudo")
    arquivo = p.parent / _campos(p)["arquivo"]
    with pytest.raises(bk.BackupInvalido, match="conteudo diverge do manifesto"):
        vf.verificar_backup_v1(_resselar(p, arquivo, "c.json", digest_ledger="0" * 64))
    with pytest.raises(bk.BackupInvalido, match="conteudo diverge do manifesto"):
        vf.verificar_backup_v1(_resselar(p, arquivo, "r.json", revisao=_campos(p)["revisao"] + 1))
    _alterar(arquivo, "ALTER TABLE fornecedor ADD COLUMN extra TEXT")
    with pytest.raises(bk.BackupInvalido, match="estrutura"):
        vf.verificar_backup_v1(_resselar(p, arquivo, "e.json"))


def test_digest_divergente_mesmo_com_sha_e_selo_corretos(fixtures, tmp_path):
    """Um banco adulterado com selo de manifesto refeito: o SHA confere, a inspeção e o digest V1 recusam."""
    _, manifesto = fixtures["funcionarios"]
    p = _copia_do_par(manifesto, tmp_path / "d")
    arquivo = p.parent / _campos(p)["arquivo"]
    _alterar(arquivo, "UPDATE conta SET saldo_abertura = saldo_abertura + 1 WHERE seq = 1")
    with pytest.raises(bk.BackupInvalido, match="conteudo diverge do manifesto"):
        vf.verificar_backup_v1(_resselar(p, arquivo, "d.json"))


# ================================================================== preservação da abertura V1 (T-B1-02 parcial)

def test_abertura_v1_atual_preservada_depois_das_leituras_de_compatibilidade(fixtures):
    banco, manifesto = fixtures["funcionarios"]
    antes_banco = _arquivos(banco.parent)
    idf.identificar(banco)
    assert _arquivos(banco.parent) == antes_banco
    vf.verificar_backup_v1(manifesto)
    with escritor_v1():  # o código vivo grava o esquema 2 (S4.3); a abertura do esquema 1 é o escritor 1
        repo = RepositorioSqlite.abrir(banco, relogio=fx.relogio())
        try:
            assert digest_ledger(repo.carregar().ledger) == DIGEST_DOURADO["funcionarios"]
            assert repo.verificar_integridade()["integrity_check"] == ["ok"]
        finally:
            repo.fechar()
    assert idf.identificar(banco).classe == idf.ESQUEMA_1


# ================================================================== oráculo 1.0.2 (T-B1-05 e T-B2-08, parte inversa)

def test_backup_gerado_pelo_pacote_102_e_verificado_pelo_codigo_novo(tmp_path):
    s = oraculo_102.situacao()
    if s.estado == oraculo_102.INDISPONIVEL:
        pytest.skip(s.motivo)
    assert s.estado == oraculo_102.INTEGRO, s.motivo        # adulterado ou incompleto falha, nunca pula
    r = oraculo_102.gerar_banco_e_backup(tmp_path)
    assert r["ddl"] == DDL_DOURADO
    manifesto = Path(r["manifesto"])
    antes = _arquivos(manifesto.parent)
    lido = vf.verificar_backup_v1(manifesto)
    assert lido.manifesto.digest_ledger == r["digest"] == r["digest_verificado"]
    assert _arquivos(manifesto.parent) == antes
    assert idf.identificar(Path(r["banco"])).classe == idf.ESQUEMA_1
