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

VERSAO_ESQUEMA = 2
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
    unicos: tuple[tuple[str, ...], ...] = ()  # UNIQUE composto (além do UNIQUE por ``id``)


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
        _c("estado", "enum", valores=("efetivo",)),
        _c("corrige_id", "id", True, ref="entrada")), imutavel=True),  # corrige_id: esquema 2 (DA-3), última coluna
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
    # ---- esquema 2 (migração 2): tabelas novas sempre no fim, para o prefixo ser o contrato do esquema 1
    Tabela("estorno_entrada", "estornos_entrada", "EstornoEntrada", (
        _ID, _c("entrada_id", "id", ref="entrada"), _c("data", "data"),
        _c("valor", "dinheiro", positivo=True), _c("motivo", "texto"), ORI), imutavel=True),
    Tabela("remocao_cadastral", "remocoes", "RemocaoCadastral", (
        _ID, _c("tabela", "enum", valores=("fornecedor", "categoria", "conta", "meio", "funcionario")),
        _c("registro_id", "id"),  # polimórfico: sem FK
        _c("data", "data"), _c("motivo", "texto"), ORI), imutavel=True, unicos=(("tabela", "registro_id"),)),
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
    for u in t.unicos:
        partes.append("UNIQUE (" + ", ".join(u) + ")")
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
    """DDL do esquema vivo derivado de ``TABELAS`` (referência do teste de deriva; não é uma migração)."""
    out = []
    for t in TABELAS:
        out.append(ddl_tabela(t))
    for t in TABELAS:
        if t.imutavel:
            out.extend(ddl_imutabilidade(t))
    out.extend(DDL_FIXO)
    return out


#: Migração 1, a criação do esquema 1, **congelada**: tupla literal, byte a byte, como os pacotes 1.0.0 a 1.0.2 a gravaram
#: (as 35 instruções: 16 CREATE TABLE e 19 CREATE TRIGGER). Nunca é derivada de ``TABELAS``: mudar ``TABELAS`` não pode
#: alterar o que a migração 1 cria. Os testes fixam o SHA-256 de cada instrução e a igualdade com ``legado_v1.contrato.DDL``.
MIGRACAO_1: tuple[str, ...] = (
    'CREATE TABLE fornecedor (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  nome TEXT NOT NULL,\n  ativo INTEGER NOT NULL CHECK (ativo IN (0, 1)),\n  legado_id TEXT\n) STRICT',
    'CREATE TABLE categoria (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  nome TEXT NOT NULL,\n  ativo INTEGER NOT NULL CHECK (ativo IN (0, 1)),\n  legado_id TEXT\n) STRICT',
    'CREATE TABLE conta (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  nome TEXT NOT NULL,\n  tipo TEXT NOT NULL,\n  saldo_abertura INTEGER NOT NULL,\n  data_abertura TEXT NOT NULL CHECK (data_abertura IS NULL OR date(data_abertura) IS data_abertura),\n  ativo INTEGER NOT NULL CHECK (ativo IN (0, 1)),\n  legado_id TEXT,\n  origem TEXT\n) STRICT',
    "CREATE TABLE meio (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  nome TEXT NOT NULL,\n  natureza TEXT NOT NULL CHECK (natureza IN ('entrada', 'saida', 'ambos')),\n  ativo INTEGER NOT NULL CHECK (ativo IN (0, 1)),\n  tipo_instrumento TEXT NOT NULL CHECK (tipo_instrumento IN ('comum', 'cheque', 'indeterminado'))\n) STRICT",
    'CREATE TABLE funcionario (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  nome TEXT NOT NULL,\n  ativo INTEGER NOT NULL CHECK (ativo IN (0, 1))\n) STRICT',
    "CREATE TABLE obrigacao (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  data_origem TEXT NOT NULL CHECK (data_origem IS NULL OR date(data_origem) IS data_origem),\n  fornecedor_id TEXT CHECK (fornecedor_id IS NULL OR length(fornecedor_id) = 36),\n  categoria_id TEXT NOT NULL CHECK (categoria_id IS NULL OR length(categoria_id) = 36),\n  descricao TEXT NOT NULL,\n  valor_original INTEGER NOT NULL CHECK (valor_original > 0),\n  vencimento TEXT NOT NULL CHECK (vencimento IS NULL OR date(vencimento) IS vencimento),\n  condicao TEXT NOT NULL,\n  pago_antes_corte INTEGER NOT NULL,\n  legado_id TEXT,\n  origem TEXT,\n  estado_operacional TEXT NOT NULL CHECK (estado_operacional IN ('ativa', 'cancelada')),\n  data_cancelamento TEXT CHECK (data_cancelamento IS NULL OR date(data_cancelamento) IS data_cancelamento),\n  motivo_cancelamento TEXT,\n  natureza TEXT NOT NULL CHECK (natureza IN ('fornecedor', 'pagamento_avulso_funcionario')),\n  funcionario_id TEXT CHECK (funcionario_id IS NULL OR length(funcionario_id) = 36),\n  FOREIGN KEY (fornecedor_id) REFERENCES fornecedor(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (categoria_id) REFERENCES categoria(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (funcionario_id) REFERENCES funcionario(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT",
    "CREATE TABLE pagamento (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  obrigacao_id TEXT NOT NULL CHECK (obrigacao_id IS NULL OR length(obrigacao_id) = 36),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  conta_id TEXT NOT NULL CHECK (conta_id IS NULL OR length(conta_id) = 36),\n  meio_id TEXT NOT NULL CHECK (meio_id IS NULL OR length(meio_id) = 36),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  observacao TEXT NOT NULL,\n  origem TEXT,\n  legado_id TEXT,\n  estado TEXT NOT NULL CHECK (estado IN ('efetivo')),\n  operacao_id TEXT CHECK (operacao_id IS NULL OR length(operacao_id) = 36),\n  corrige_id TEXT CHECK (corrige_id IS NULL OR length(corrige_id) = 36),\n  cheque_numero TEXT,\n  cheque_bom_para TEXT CHECK (cheque_bom_para IS NULL OR date(cheque_bom_para) IS cheque_bom_para),\n  FOREIGN KEY (obrigacao_id) REFERENCES obrigacao(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (conta_id) REFERENCES conta(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (meio_id) REFERENCES meio(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (corrige_id) REFERENCES pagamento(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT",
    "CREATE TABLE entrada (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  conta_id TEXT NOT NULL CHECK (conta_id IS NULL OR length(conta_id) = 36),\n  meio_id TEXT NOT NULL CHECK (meio_id IS NULL OR length(meio_id) = 36),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  descricao TEXT NOT NULL,\n  observacao TEXT NOT NULL,\n  origem TEXT,\n  estado TEXT NOT NULL CHECK (estado IN ('efetivo')),\n  FOREIGN KEY (conta_id) REFERENCES conta(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (meio_id) REFERENCES meio(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT",
    'CREATE TABLE estorno (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  pagamento_id TEXT NOT NULL CHECK (pagamento_id IS NULL OR length(pagamento_id) = 36),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  motivo TEXT NOT NULL,\n  origem TEXT,\n  FOREIGN KEY (pagamento_id) REFERENCES pagamento(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT',
    'CREATE TABLE transferencia (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  conta_origem_id TEXT NOT NULL CHECK (conta_origem_id IS NULL OR length(conta_origem_id) = 36),\n  conta_destino_id TEXT NOT NULL CHECK (conta_destino_id IS NULL OR length(conta_destino_id) = 36),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  observacao TEXT NOT NULL,\n  corrige_id TEXT CHECK (corrige_id IS NULL OR length(corrige_id) = 36),\n  origem TEXT,\n  FOREIGN KEY (conta_origem_id) REFERENCES conta(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (conta_destino_id) REFERENCES conta(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (corrige_id) REFERENCES transferencia(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT',
    'CREATE TABLE estorno_transferencia (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  transferencia_id TEXT NOT NULL CHECK (transferencia_id IS NULL OR length(transferencia_id) = 36),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  motivo TEXT NOT NULL,\n  origem TEXT,\n  FOREIGN KEY (transferencia_id) REFERENCES transferencia(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT',
    "CREATE TABLE cheque_evento (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  pagamento_id TEXT NOT NULL CHECK (pagamento_id IS NULL OR length(pagamento_id) = 36),\n  tipo TEXT NOT NULL CHECK (tipo IN ('COMPENSACAO', 'DEVOLUCAO', 'CANCELAMENTO')),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  motivo TEXT NOT NULL,\n  criado_em TEXT,\n  FOREIGN KEY (pagamento_id) REFERENCES pagamento(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT",
    'CREATE TABLE operacao (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  tipo TEXT NOT NULL,\n  requisicao_versao INTEGER NOT NULL,\n  requisicao_hash TEXT NOT NULL,\n  obrigacao_id TEXT NOT NULL CHECK (obrigacao_id IS NULL OR length(obrigacao_id) = 36),\n  pagamento_id TEXT NOT NULL CHECK (pagamento_id IS NULL OR length(pagamento_id) = 36),\n  criado_em TEXT NOT NULL,\n  FOREIGN KEY (obrigacao_id) REFERENCES obrigacao(id) DEFERRABLE INITIALLY DEFERRED,\n  FOREIGN KEY (pagamento_id) REFERENCES pagamento(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT',
    "CREATE TRIGGER pagamento_sem_update BEFORE UPDATE ON pagamento BEGIN SELECT RAISE(ABORT, 'registro imutavel: pagamento'); END",
    "CREATE TRIGGER pagamento_sem_delete BEFORE DELETE ON pagamento BEGIN SELECT RAISE(ABORT, 'registro imutavel: pagamento'); END",
    "CREATE TRIGGER entrada_sem_update BEFORE UPDATE ON entrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: entrada'); END",
    "CREATE TRIGGER entrada_sem_delete BEFORE DELETE ON entrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: entrada'); END",
    "CREATE TRIGGER estorno_sem_update BEFORE UPDATE ON estorno BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno'); END",
    "CREATE TRIGGER estorno_sem_delete BEFORE DELETE ON estorno BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno'); END",
    "CREATE TRIGGER transferencia_sem_update BEFORE UPDATE ON transferencia BEGIN SELECT RAISE(ABORT, 'registro imutavel: transferencia'); END",
    "CREATE TRIGGER transferencia_sem_delete BEFORE DELETE ON transferencia BEGIN SELECT RAISE(ABORT, 'registro imutavel: transferencia'); END",
    "CREATE TRIGGER estorno_transferencia_sem_update BEFORE UPDATE ON estorno_transferencia BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno_transferencia'); END",
    "CREATE TRIGGER estorno_transferencia_sem_delete BEFORE DELETE ON estorno_transferencia BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno_transferencia'); END",
    "CREATE TRIGGER cheque_evento_sem_update BEFORE UPDATE ON cheque_evento BEGIN SELECT RAISE(ABORT, 'registro imutavel: cheque_evento'); END",
    "CREATE TRIGGER cheque_evento_sem_delete BEFORE DELETE ON cheque_evento BEGIN SELECT RAISE(ABORT, 'registro imutavel: cheque_evento'); END",
    "CREATE TRIGGER operacao_sem_update BEFORE UPDATE ON operacao BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao'); END",
    "CREATE TRIGGER operacao_sem_delete BEFORE DELETE ON operacao BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao'); END",
    'CREATE TABLE meta (\n  id INTEGER PRIMARY KEY CHECK (id = 1),\n  installation_id TEXT NOT NULL CHECK (length(installation_id) = 36),\n  data_corte TEXT CHECK (data_corte IS NULL OR date(data_corte) IS data_corte),\n  revisao INTEGER NOT NULL CHECK (revisao >= 0),\n  geracao INTEGER NOT NULL CHECK (geracao >= 1),\n  cabeca_cadeia TEXT NOT NULL CHECK (length(cabeca_cadeia) = 64)\n) STRICT',
    'CREATE TABLE operacao_registrada (\n  seq INTEGER PRIMARY KEY,\n  operation_id TEXT NOT NULL UNIQUE CHECK (length(operation_id) = 36),\n  tipo TEXT NOT NULL,\n  request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),\n  revisao INTEGER NOT NULL,\n  resultado TEXT NOT NULL\n) STRICT',
    'CREATE TABLE auditoria (\n  seq INTEGER PRIMARY KEY,\n  revisao INTEGER NOT NULL UNIQUE,\n  geracao INTEGER NOT NULL,\n  tipo TEXT NOT NULL,\n  operation_id TEXT,\n  request_hash TEXT,\n  detalhe TEXT NOT NULL,\n  criado_em TEXT NOT NULL,\n  anterior TEXT NOT NULL CHECK (length(anterior) = 64),\n  hash TEXT NOT NULL UNIQUE CHECK (length(hash) = 64)\n) STRICT',
    "CREATE TRIGGER meta_sem_delete BEFORE DELETE ON meta BEGIN SELECT RAISE(ABORT, 'meta nao pode ser apagada'); END",
    "CREATE TRIGGER op_reg_sem_update BEFORE UPDATE ON operacao_registrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao_registrada'); END",
    "CREATE TRIGGER op_reg_sem_delete BEFORE DELETE ON operacao_registrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: operacao_registrada'); END",
    "CREATE TRIGGER auditoria_sem_update BEFORE UPDATE ON auditoria BEGIN SELECT RAISE(ABORT, 'registro imutavel: auditoria'); END",
    "CREATE TRIGGER auditoria_sem_delete BEFORE DELETE ON auditoria BEGIN SELECT RAISE(ABORT, 'registro imutavel: auditoria'); END",
)

#: Migração 2, **literal** (nunca derivada de ``TABELAS``): acrescenta ``entrada.corrige_id`` (nula, sem reescrever linha;
#: os gatilhos de ``entrada`` não disparam em ``ADD COLUMN``) e as tabelas imutáveis ``estorno_entrada`` e
#: ``remocao_cadastral``. Sem índice único parcial para o evento ``migracao_esquema`` (DA-4, alternativa a).
MIGRACAO_2: tuple[str, ...] = (
    'ALTER TABLE entrada ADD COLUMN corrige_id TEXT CHECK (corrige_id IS NULL OR length(corrige_id) = 36) REFERENCES entrada(id) DEFERRABLE INITIALLY DEFERRED',
    'CREATE TABLE estorno_entrada (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  entrada_id TEXT NOT NULL CHECK (entrada_id IS NULL OR length(entrada_id) = 36),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  valor INTEGER NOT NULL CHECK (valor > 0),\n  motivo TEXT NOT NULL,\n  origem TEXT,\n  FOREIGN KEY (entrada_id) REFERENCES entrada(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT',
    "CREATE TABLE remocao_cadastral (\n  seq INTEGER PRIMARY KEY,\n  id TEXT NOT NULL CHECK (id IS NULL OR length(id) = 36) UNIQUE,\n  tabela TEXT NOT NULL CHECK (tabela IN ('fornecedor', 'categoria', 'conta', 'meio', 'funcionario')),\n  registro_id TEXT NOT NULL CHECK (registro_id IS NULL OR length(registro_id) = 36),\n  data TEXT NOT NULL CHECK (data IS NULL OR date(data) IS data),\n  motivo TEXT NOT NULL,\n  origem TEXT,\n  UNIQUE (tabela, registro_id)\n) STRICT",
    "CREATE TRIGGER estorno_entrada_sem_update BEFORE UPDATE ON estorno_entrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno_entrada'); END",
    "CREATE TRIGGER estorno_entrada_sem_delete BEFORE DELETE ON estorno_entrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno_entrada'); END",
    "CREATE TRIGGER remocao_cadastral_sem_update BEFORE UPDATE ON remocao_cadastral BEGIN SELECT RAISE(ABORT, 'registro imutavel: remocao_cadastral'); END",
    "CREATE TRIGGER remocao_cadastral_sem_delete BEFORE DELETE ON remocao_cadastral BEGIN SELECT RAISE(ABORT, 'registro imutavel: remocao_cadastral'); END",
)

#: Migrações numeradas, cada uma numa transação. Um banco novo nasce no esquema vigente por replay de 1 até
#: ``VERSAO_ESQUEMA``. Não existe migrador de bancos do esquema 1 para o 2 (S4.4).
MIGRACOES: dict[int, tuple[str, ...]] = {1: MIGRACAO_1, 2: MIGRACAO_2}
assert tuple(MIGRACOES) == tuple(range(1, VERSAO_ESQUEMA + 1))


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
        for u in t.unicos:
            linhas.append("Restrição composta: UNIQUE (" + ", ".join(u) + ").")
            linhas.append("")
    linhas.append("## Migrações")
    linhas.append("Migração 1: criação do esquema 1 (literal congelada, %d instruções). Migração 2: `entrada.corrige_id` "
                  "(nula) e as tabelas imutáveis `estorno_entrada` e `remocao_cadastral` (literal, %d instruções). "
                  "Um banco novo nasce no esquema %d por replay das migrações; não há migrador do esquema 1 para o 2 "
                  "nesta versão." % (len(MIGRACAO_1), len(MIGRACAO_2), VERSAO_ESQUEMA))
    linhas.append("")
    linhas.append("## Tabelas de controle")
    for ddl in DDL_FIXO:
        if ddl.startswith("CREATE TABLE"):
            linhas.append("```sql\n" + ddl + "\n```")
    return "\n".join(linhas) + "\n"
