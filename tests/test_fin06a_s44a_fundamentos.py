"""Fundamentos versionados: dados e bancos exclusivamente sintéticos em memória."""
import dataclasses
import hashlib
import json
import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.dominio import domain
from casa_v2.persistencia import assinatura, canonico, esquema
from casa_v2.persistencia.digest_versionado import digest_por_versao
from casa_v2.persistencia.assinatura_v2 import SHA_ASSINATURA_V2, assinatura_referencia_v2, conferir_assinatura_v2
from casa_v2.persistencia.legado_v1.leitor import DadosV1
from casa_v2.persistencia.legado_v1 import verificacao as vf
from casa_v2.persistencia.migracao_projecao import ProjecaoImpossivel, projetar_para_v1
from tests.apoio import fixtures_v1 as fx

GOLD_V2 = "971e9d0cb1cf0d3b59273528cd0867ba30f53c2ce605e607e8ff8f47d1b900f0"
GOLD_LEDGER = "6c0253d46774a79efd3045a384fdde5634c5db55655a638f3c13522368effb69"


def test_digest_v2_ledger_populado_golden_independente():
    """O JSON esperado é declarado campo a campo; não depende da serialização de dataclasses."""
    ledger = domain.Ledger(
        data_corte=date(2026, 1, 1),
        obrigacoes=(domain.Obrigacao("o", date(2026, 1, 2), None, "cat", "Leite", Decimal("123.40"),
                                    date(2026, 2, 1), "prazo"),),
        pagamentos=(domain.Pagamento("p", "o", date(2026, 1, 3), "c", "m", Decimal("23.40")),),
        entradas=(domain.Entrada("e", date(2026, 1, 4), "c", "m", Decimal("5.00"), "Receita", corrige_id="e0"),),
        estornos=(domain.Estorno("s", "p", date(2026, 1, 5), Decimal("3.40"), "ajuste"),),
        transferencias=(domain.Transferencia("t", date(2026, 1, 6), "c", "c2", Decimal("7.10")),),
        estornos_entrada=(domain.EstornoEntrada("se", "e", date(2026, 1, 7), Decimal("5.00"), "anulação"),),
        remocoes=(domain.RemocaoCadastral("r", "conta", "c2", date(2026, 1, 8), "encerrada"),),
    )
    representacao = {
        "fornecedores": [], "categorias": [], "contas": [], "meios": [], "funcionarios": [], "operacoes": [],
        "cheque_eventos": [], "estornos_transferencia": [], "data_corte": "T:2026-01-01",
        "obrigacoes": [{"id": "o", "data_origem": "T:2026-01-02", "fornecedor_id": None, "categoria_id": "cat",
                        "descricao": "Leite", "valor_original": "D:123.40", "vencimento": "T:2026-02-01",
                        "condicao": "prazo", "pago_antes_corte": "D:0.00", "legado_id": None, "origem": None,
                        "estado_operacional": "ativa", "data_cancelamento": None, "motivo_cancelamento": None,
                        "natureza": "fornecedor", "funcionario_id": None}],
        "pagamentos": [{"id": "p", "obrigacao_id": "o", "data": "T:2026-01-03", "conta_id": "c",
                        "meio_id": "m", "valor": "D:23.40", "observacao": "", "origem": None,
                        "legado_id": None, "estado": "efetivo", "operacao_id": None, "corrige_id": None,
                        "cheque_numero": None, "cheque_bom_para": None}],
        "entradas": [{"id": "e", "data": "T:2026-01-04", "conta_id": "c", "meio_id": "m", "valor": "D:5.00",
                      "descricao": "Receita", "observacao": "", "origem": None, "estado": "efetivo", "corrige_id": "e0"}],
        "estornos": [{"id": "s", "pagamento_id": "p", "data": "T:2026-01-05", "valor": "D:3.40",
                      "motivo": "ajuste", "origem": None}],
        "transferencias": [{"id": "t", "data": "T:2026-01-06", "conta_origem_id": "c", "conta_destino_id": "c2",
                             "valor": "D:7.10", "observacao": "", "corrige_id": None, "origem": None}],
        "estornos_entrada": [{"id": "se", "entrada_id": "e", "data": "T:2026-01-07", "valor": "D:5.00",
                               "motivo": "anulação", "origem": None}],
        "remocoes": [{"id": "r", "tabela": "conta", "registro_id": "c2", "data": "T:2026-01-08",
                      "motivo": "encerrada", "origem": None}],
    }
    esperado = json.dumps(representacao, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    assert hashlib.sha256(esperado.encode("ascii")).hexdigest() == "993ef4c951563c4c40df8ef5c50eaa3c4e20829f9fccd30b7557eb68f21b8233"
    assert canonico.canonico(ledger) == esperado
    assert digest_por_versao(ledger, 2) == "993ef4c951563c4c40df8ef5c50eaa3c4e20829f9fccd30b7557eb68f21b8233"


def _banco(versao):
    c = sqlite3.connect(":memory:")
    for v in range(1, versao + 1):
        for sql in esquema.MIGRACOES[v]:
            c.execute(sql)
    c.execute(f"PRAGMA application_id = {esquema.APPLICATION_ID}")
    c.execute(f"PRAGMA user_version = {versao}")
    return c


def test_digest_explicito_e_golden():
    assert canonico.VERSAO_DIGEST == 2
    ledger = domain.Ledger()
    assert digest_por_versao(ledger, 2) == GOLD_LEDGER
    v1 = projetar_para_v1(domain.Ledger(data_corte=date(2026, 1, 1)), installation_id="1" * 36,
                          revisao=0, geracao=1, cabeca="0" * 64)
    assert digest_por_versao(v1, 1) == "4b69333a3a9c783b7148b092e68f51d23c03f81a1a4a3602637acf3fa5eee87e"
    with pytest.raises(ValueError):
        digest_por_versao(v1, True)


@pytest.mark.parametrize("valor,versao", [(domain.Ledger(), 1), (domain.Ledger(), 3),
                                           (domain.Ledger(), True), (object(), 2), (object(), 1)])
def test_digest_recusa_tipos_e_versoes_incompativeis(valor, versao):
    with pytest.raises((ValueError, TypeError)):
        digest_por_versao(valor, versao)


def test_digest_v2_inclui_campos_novos_sem_conversao_v1():
    e = domain.Entrada("1" * 36, date(2026, 1, 1), "2" * 36, "3" * 36, Decimal("1.00"), "teste")
    a = domain.Ledger(entradas=(e,))
    b = dataclasses.replace(a, entradas=(dataclasses.replace(e, corrige_id="4" * 36),))
    assert digest_por_versao(a, 2) != digest_por_versao(b, 2)
    with pytest.raises(ProjecaoImpossivel):
        projetar_para_v1(b, installation_id="x", revisao=0, geracao=1, cabeca="x")
    remocao = domain.RemocaoCadastral("5" * 36, "conta", "2" * 36, date(2026, 1, 2))
    estorno = domain.EstornoEntrada("6" * 36, "1" * 36, date(2026, 1, 2), Decimal("1.00"))
    assert digest_por_versao(a, 2) != digest_por_versao(dataclasses.replace(a, remocoes=(remocao,)), 2)
    assert digest_por_versao(a, 2) != digest_por_versao(dataclasses.replace(a, estornos_entrada=(estorno,)), 2)


def test_referencia_v2_e_reproduzida_independentemente():
    c = _banco(2)
    try:
        assert SHA_ASSINATURA_V2 == GOLD_V2
        assert assinatura_referencia_v2().sha256 == GOLD_V2
        assert assinatura.extrair(c).sha256 == GOLD_V2
        assert conferir_assinatura_v2(c).valida
    finally:
        c.close()


def test_assinatura_v2_recusa_v1_e_objetos_extras():
    a, b = _banco(1), _banco(2)
    try:
        assert not conferir_assinatura_v2(a).valida
        b.execute("CREATE TABLE extra (id INTEGER) STRICT")
        assert not conferir_assinatura_v2(b).valida
    finally:
        a.close()
        b.close()


@pytest.mark.parametrize("mudanca", ["coluna", "fk", "unico", "gatilho", "versao"])
def test_assinatura_v2_recusa_derivas_estruturais(mudanca):
    c = sqlite3.connect(":memory:")
    try:
        for sql in esquema.MIGRACOES[1]:
            c.execute(sql)
        for sql in esquema.MIGRACOES[2]:
            if mudanca == "coluna" and sql.startswith("ALTER TABLE entrada"):
                sql = sql.replace("corrige_id TEXT", "corrige_id BLOB")
            if mudanca == "fk" and sql.startswith("ALTER TABLE entrada"):
                sql = sql.replace(" REFERENCES entrada(id) DEFERRABLE INITIALLY DEFERRED", "")
            if mudanca == "unico" and sql.startswith("CREATE TABLE remocao_cadastral"):
                sql = sql.replace(",\n  UNIQUE (tabela, registro_id)", "")
            if mudanca == "gatilho" and sql.startswith("CREATE TRIGGER estorno_entrada_sem_update"):
                continue
            c.execute(sql)
        c.execute(f"PRAGMA application_id = {esquema.APPLICATION_ID}")
        c.execute(f"PRAGMA user_version = {1 if mudanca == 'versao' else 2}")
        antes = c.total_changes
        assert not conferir_assinatura_v2(c).valida
        assert c.total_changes == antes
    finally:
        c.close()


def test_referencia_v2_falha_fechado_quando_dourado_diverge(monkeypatch):
    from casa_v2.persistencia import assinatura_v2
    assinatura_v2.assinatura_referencia_v2.cache_clear()
    monkeypatch.setattr(assinatura_v2, "SHA_ASSINATURA_V2", "0" * 64)
    try:
        with pytest.raises(assinatura.AssinaturaIndeterminada):
            assinatura_v2.assinatura_referencia_v2()
    finally:
        assinatura_v2.assinatura_referencia_v2.cache_clear()


def test_projecao_nao_modifica_ledger_e_nao_aceita_subclasse_com_novos_dados():
    @dataclasses.dataclass(frozen=True)
    class NovoLedger(domain.Ledger):
        campo_futuro: int = 7

    ledger = domain.Ledger()
    antes = dataclasses.asdict(ledger)
    projetar_para_v1(ledger, installation_id="1", revisao=0, geracao=1, cabeca="0")
    assert dataclasses.asdict(ledger) == antes
    with pytest.raises(ProjecaoImpossivel):
        projetar_para_v1(NovoLedger(), installation_id="1", revisao=0, geracao=1, cabeca="0")


def test_projecao_de_historico_v1_reproduz_digest_sem_alterar_backup(tmp_path):
    banco = fx.fx_historico(tmp_path / "historico.sqlite")
    manifesto = fx.criar_backup_f1(banco, tmp_path / "backups")
    arquivo = manifesto.with_name(vf.verificar_backup_v1(manifesto).manifesto.arquivo)
    antes = arquivo.read_bytes()
    inspecao = vf.inspecionar_v1(arquivo)
    ledger = vf.ledger_do_dominio(inspecao.dados)
    d = inspecao.dados
    projetado = projetar_para_v1(ledger, installation_id=d.installation_id, revisao=d.revisao,
                                 geracao=d.geracao, cabeca=d.cabeca)
    assert digest_por_versao(projetado, 1) == inspecao.digest
    assert arquivo.read_bytes() == antes
