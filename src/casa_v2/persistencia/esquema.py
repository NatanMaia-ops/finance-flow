"""Esquema SQLite da POC: uma tabela por grupo do Ledger, gerada a partir de uma especificação única.

A especificação alimenta o DDL, o mapeamento Ledger <-> linhas e o documento docs/ESQUEMA.md (gerado por
``gerar_documentacao``), para os três não divergirem.

Tipos de coluna (``tipo``):
  id      TEXT UUID canônico (36 caracteres) — chave de negócio, UNIQUE
  texto   TEXT
  dinheiro INTEGER em centavos (nunca REAL). O domínio exige exatamente duas casas decimais.
  data    TEXT ISO 8601 (AAAA-MM-DD), validado por CHECK (date(data) IS data)
  bool    INTEGER 0/1
  int     INTEGER
  enum    TEXT restrito por CHECK ao conjunto indicado

Toda tabela de entidade tem ``seq INTEGER PRIMARY KEY`` = posição no Ledger (ordem determinística preservada).
"""
from __future__ import annotations

from dataclasses import dataclass

VERSAO_ESQUEMA = 1
APPLICATION_ID = 0x43444C32  # "CDL2"


@dataclass(frozen=True)
class Coluna:
    nome: str
    tipo: str
    anulavel: bool = False
    valores: tuple[str, ...] = ()      # só para enum
    ref: str | None = None             # tabela referenciada (chave de negócio ``id``)
    positivo: bool = False             # dinheiro > 0


@dataclass(frozen=True)
class Tabela:
    nome: str
    grupo: str                          # atributo do Ledger
    classe: str                         # nome da dataclass de domínio
    colunas: tuple[Coluna, ...]
    imutavel: bool = False              # trigger bloqueia UPDATE/DELETE (fatos que só se acrescentam)


def _c(nome, tipo, anulavel=False, **kw):
    return Coluna(nome, tipo, anulavel, **kw)


_ID = _c("id", "id")
ATIVO = _c("ativo", "bool")
LEG = _c("legado_id", "texto", True)
ORI = _c("origem", "texto", True)

TABELAS: tuple[Tabela, ...] = (
    Tabela("fornecedor", "fornecedores", "Fornecedor", (_ID, _c("nome", "texto"), ATIVO, LEG)),
    Tabela("categoria", "categorias", "Categoria", (_ID, _c("nome", "texto"), ATIVO, LEG)),
    Tabela("conta", "contas", "ContaFinanceira", (
        _ID, _c("nome", "texto"), _c("tipo", "texto"), _c("saldo_abertura", "dinheiro"),
        _c("data_abertura", "data"), ATIVO, LEG, ORI)),
    Tabela("meio", "meios", "MeioPagamento", (
        _ID, _c("nome", "texto"), _c("natureza", "enum", valores=("entrada", "saida", "ambos")), ATIVO,
        _c("tipo_instrumento", "enum", valores=("comum", "cheque", "indeterminado")))),
    Tabela("funcionario", "funcionarios", "Funcionario", (_ID, _c("nome", "texto"), ATIVO)),
    Tabela("obrigacao", "obrigacoes", "Obrigacao", (
        _ID, _c("data_origem", "data"), _c("fornecedor_id", "id", True, ref="fornecedor"),
        _c("categoria_id", "id", ref="categoria"), _c("descricao", "texto"),
        _c("valor_original", "dinheiro", positivo=True), _c("vencimento", "data"), _c("condicao", "texto"),
        _c("pago_antes_corte", "dinheiro"), LEG, ORI,
        _c("estado_operacional", "enum", valores=("ativa", "cancelada")),
        _c("data_cancelamento", "data", True), _c("motivo_cancelamento", "texto", True),
        _c("natureza", "enum", valores=("fornecedor", "pagamento_avulso_funcionario")),
        _c("funcionario_id", "id", True, ref="funcionario"))),
    Tabela("pagamento", "pagamentos", "Pagamento", (
        _ID, _c("obrigacao_id", "id", ref="obrigacao"), _c("data", "data"), _c("conta_id", "id", ref="conta"),
        _c("meio_id", "id", ref="meio"), _c("valor", "dinheiro", positivo=True), _c("observacao", "texto"),
        ORI, LEG, _c("estado", "enum", valores=("efetivo",)), _c("operacao_id", "id", True),
        _c("corrige_id", "id", True, ref="pagamento"), _c("cheque_numero", "texto", True),
        _c("cheque_bom_para", "data", True)), imutavel=True),
    Tabela("entrada", "entradas", "Entrada", (
        _ID, _c("data", "data"), _c("conta_id", "id", ref="conta"), _c("meio_id", "id", ref="meio"),
        _c("valor", "dinheiro", positivo=True), _c("descricao", "texto"), _c("observacao", "texto"), ORI,
        _c("estado", "enum", valores=("efetivo",))), imutavel=True),
    Tabela("estorno", "estornos", "Estorno", (
        _ID, _c("pagamento_id", "id", ref="pagamento"), _c("data", "data"),
        _c("valor", "dinheiro", positivo=True), _c("motivo", "texto"), ORI), imutavel=True),
    Tabela("transferencia", "transferencias", "Transferencia", (
        _ID, _c("data", "data"), _c("conta_origem_id", "id", ref="conta"),
        _c("conta_destino_id", "id", ref="conta"), _c("valor", "dinheiro", positivo=True),
        _c("observacao", "texto"), _c("corrige_id", "id", True, ref="transferencia"), ORI), imutavel=True),
    Tabela("estorno_transferencia", "estornos_transferencia", "EstornoTransferencia", (
        _ID, _c("transferencia_id", "id", ref="transferencia"), _c("data", "data"),
        _c("valor", "dinheiro", positivo=True), _c("motivo", "texto"), ORI), imutavel=True),
    Tabela("cheque_evento", "cheque_eventos", "ChequeEvento", (
        _ID, _c("pagamento_id", "id", ref="pagamento"),
        _c("tipo", "enum", valores=("COMPENSACAO", "DEVOLUCAO", "CANCELAMENTO")), _c("data", "data"),
        _c("motivo", "texto"), _c("criado_em", "texto", True)), imutavel=True),
    Tabela("operacao", "operacoes", "Operacao", (
        _ID, _c("tipo", "texto"), _c("requisicao_versao", "int"), _c("requisicao_hash", "texto"),
        _c("obrigacao_id", "id", ref="obrigacao"), _c("pagamento_id", "id", ref="pagamento"),
        _c("criado_em", "texto")), imutavel=True),
)

POR_NOME = {t.nome: t for t in TABELAS}


def _ddl_coluna(c: Coluna) -> str:
    nulo = "" if c.anulavel else " NOT NULL"
    n = c.nome
    if c.tipo == "id":
        base = f"{n} TEXT{nulo} CHECK ({n} IS NULL OR length({n}) = 36)"
    elif c.tipo == "texto":
        base = f"{n} TEXT{nulo}"
    elif c.tipo == "dinheiro":
        base = f"{n} INTEGER{nulo}"
        if c.positivo:
            base += f" CHECK ({n} > 0)"
    elif c.tipo == "data":
        base = f"{n} TEXT{nulo} CHECK ({n} IS NULL OR date({n}) IS {n})"
    elif c.tipo == "bool":
        base = f"{n} INTEGER{nulo} CHECK ({n} IN (0, 1))"
    elif c.tipo == "int":
        base = f"{n} INTEGER{nulo}"
    elif c.tipo == "enum":
        lista = ", ".join(f"'{v}'" for v in c.valores)
        base = f"{n} TEXT{nulo} CHECK ({n} IN ({lista}))"
    else:  # pragma: no cover
        raise ValueError(c.tipo)
    return base


def ddl_tabela(t: Tabela) -> str:
    partes = ["seq INTEGER PRIMARY KEY"]
    for c in t.colunas:
        partes.append(_ddl_coluna(c) + (" UNIQUE" if c.nome == "id" else ""))
    for c in t.colunas:
        if c.ref:
            partes.append(f"FOREIGN KEY ({c.nome}) REFERENCES {c.ref}(id) DEFERRABLE INITIALLY DEFERRED")
    return f"CREATE TABLE {t.nome} (\n  " + ",\n  ".join(partes) + "\n) STRICT"


def ddl_imutabilidade(t: Tabela) -> list[str]:
    return [
        f"CREATE TRIGGER {t.nome}_sem_update BEFORE UPDATE ON {t.nome} "
        f"BEGIN SELECT RAISE(ABORT, 'registro imutavel: {t.nome}'); END",
        f"CREATE TRIGGER {t.nome}_sem_delete BEFORE DELETE ON {t.nome} "
        f"BEGIN SELECT RAISE(ABORT, 'registro imutavel: {t.nome}'); END",
    ]


DDL_FIXO = (
    # Metadados da instalação (linha única).
    """CREATE TABLE meta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  installation_id TEXT NOT NULL CHECK (length(installation_id) = 36),
  data_corte TEXT CHECK (data_corte IS NULL OR date(data_corte) IS data_corte),
  revisao INTEGER NOT NULL CHECK (revisao >= 0),
  geracao INTEGER NOT NULL CHECK (geracao >= 1),
  cabeca_cadeia TEXT NOT NULL CHECK (length(cabeca_cadeia) = 64)
) STRICT""",
    # Operações já aplicadas: base da idempotência. O resultado fica guardado para a repetição devolver o mesmo.
    """CREATE TABLE operacao_registrada (
  seq INTEGER PRIMARY KEY,
  operation_id TEXT NOT NULL UNIQUE CHECK (length(operation_id) = 36),
  tipo TEXT NOT NULL,
  request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),
  revisao INTEGER NOT NULL,
  resultado TEXT NOT NULL
) STRICT""",
    # Trilha de auditoria encadeada por hash, somente de acréscimo.
    """CREATE TABLE auditoria (
  seq INTEGER PRIMARY KEY,
  revisao INTEGER NOT NULL UNIQUE,
  geracao INTEGER NOT NULL,
  tipo TEXT NOT NULL,
  operation_id TEXT,
  request_hash TEXT,
  detalhe TEXT NOT NULL,
  criado_em TEXT NOT NULL,
  anterior TEXT NOT NULL CHECK (length(anterior) = 64),
  hash TEXT NOT NULL UNIQUE CHECK (length(hash) = 64)
) STRICT""",
    "CREATE TRIGGER meta_sem_delete BEFORE DELETE ON meta BEGIN SELECT RAISE(ABORT, 'meta nao pode ser apagada'); END",
    "CREATE TRIGGER op_reg_sem_update BEFORE UPDATE ON operacao_registrada "
    "BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao_registrada'); END",
    "CREATE TRIGGER op_reg_sem_delete BEFORE DELETE ON operacao_registrada "
    "BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao_registrada'); END",
    "CREATE TRIGGER auditoria_sem_update BEFORE UPDATE ON auditoria "
    "BEGIN SELECT RAISE(ABORT, 'registro imutavel: auditoria'); END",
    "CREATE TRIGGER auditoria_sem_delete BEFORE DELETE ON auditoria "
    "BEGIN SELECT RAISE(ABORT, 'registro imutavel: auditoria'); END",
)


def todas_as_instrucoes() -> list[str]:
    out = []
    for t in TABELAS:
        out.append(ddl_tabela(t))
    for t in TABELAS:
        if t.imutavel:
            out.extend(ddl_imutabilidade(t))
    out.extend(DDL_FIXO)
    return out


#: Migrações numeradas. A versão 1 é a criação; versões futuras entram aqui, cada uma numa transação.
MIGRACOES: dict[int, tuple[str, ...]] = {1: tuple(todas_as_instrucoes())}


def gerar_documentacao() -> str:
    linhas = ["# Esquema SQLite da POC (versão %d)" % VERSAO_ESQUEMA, "",
              "Gerado por `casa_v2.persistencia.esquema.gerar_documentacao`. Não editar à mão.", "",
              "Convenções: dinheiro em centavos (INTEGER), datas ISO em TEXT, `seq` = posição no Ledger, tabelas STRICT, "
              "chaves estrangeiras DEFERRABLE INITIALLY DEFERRED (verificadas no COMMIT). "
              "Tabelas marcadas como imutáveis têm trigger que aborta UPDATE e DELETE.", ""]
    for t in TABELAS:
        linhas.append(f"## {t.nome}" + (" (imutável)" if t.imutavel else ""))
        linhas.append(f"Grupo do Ledger: `{t.grupo}`; classe de domínio: `{t.classe}`.")
        linhas.append("")
        linhas.append("| coluna | tipo | nulo | restrição |")
        linhas.append("|---|---|---|---|")
        linhas.append("| seq | INTEGER PK | não | posição no Ledger |")
        for c in t.colunas:
            r = []
            if c.nome == "id":
                r.append("UNIQUE, 36 caracteres")
            if c.ref:
                r.append(f"FK -> {c.ref}(id)")
            if c.valores:
                r.append("IN (" + ", ".join(c.valores) + ")")
            if c.positivo:
                r.append("> 0")
            tipo = {"id": "TEXT", "texto": "TEXT", "dinheiro": "INTEGER (centavos)", "data": "TEXT (ISO)",
                    "bool": "INTEGER 0/1", "int": "INTEGER", "enum": "TEXT"}[c.tipo]
            linhas.append(f"| {c.nome} | {tipo} | {'sim' if c.anulavel else 'não'} | {'; '.join(r)} |")
        linhas.append("")
    linhas.append("## Tabelas de controle")
    for ddl in DDL_FIXO:
        if ddl.startswith("CREATE TABLE"):
            linhas.append("```sql\n" + ddl + "\n```")
    return "\n".join(linhas) + "\n"
