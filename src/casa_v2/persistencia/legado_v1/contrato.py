"""Contrato congelado do esquema 1, como os pacotes 1.0.0 a 1.0.2 o produzem (FIN-06A, contrato B1).

Tudo aqui é literal: este módulo não importa o esquema nem o domínio vivos, para que a semântica histórica (o que o
1.0.x gravou e calculou) não dependa do código que vai evoluir. O DDL foi copiado uma única vez de ``MIGRACOES[1]``
(``esquema.py`` com SHA-256 da1cc2f6...74cb8, o mesmo dos pacotes 1.0.0 a 1.0.2), e os campos, das dataclasses de
``domain.py`` com SHA-256 5c3d1c2c...f1698.

Regra de manutenção: este módulo nunca muda. Mudá-lo exige nova versão do contrato e decisão explícita; os testes
fixam o SHA-256 de cada instrução e o do conjunto.
"""
from __future__ import annotations

import hashlib

APPLICATION_ID = 0x43444C32
VERSAO = 1

#: As 35 instruções de ``MIGRACOES[1]``, byte a byte, na ordem de execução (16 CREATE TABLE e 19 CREATE TRIGGER).
DDL: tuple[str, ...] = (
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

#: Tabelas de entidade, na ordem do Ledger 1.0.x: (tabela, grupo do Ledger, classe de domínio, colunas).
#: Cada coluna é (nome, tipo); a ordem é a do SELECT e a dos campos da dataclass. ``seq`` não é campo.
TABELAS_V1: tuple[tuple[str, str, str, tuple[tuple[str, str], ...]], ...] = (
    ('fornecedor', 'fornecedores', 'Fornecedor', (('id', 'id'), ('nome', 'texto'), ('ativo', 'bool'), ('legado_id', 'texto'),)),
    ('categoria', 'categorias', 'Categoria', (('id', 'id'), ('nome', 'texto'), ('ativo', 'bool'), ('legado_id', 'texto'),)),
    ('conta', 'contas', 'ContaFinanceira', (('id', 'id'), ('nome', 'texto'), ('tipo', 'texto'), ('saldo_abertura', 'dinheiro'), ('data_abertura', 'data'), ('ativo', 'bool'), ('legado_id', 'texto'), ('origem', 'texto'),)),
    ('meio', 'meios', 'MeioPagamento', (('id', 'id'), ('nome', 'texto'), ('natureza', 'enum'), ('ativo', 'bool'), ('tipo_instrumento', 'enum'),)),
    ('funcionario', 'funcionarios', 'Funcionario', (('id', 'id'), ('nome', 'texto'), ('ativo', 'bool'),)),
    ('obrigacao', 'obrigacoes', 'Obrigacao', (('id', 'id'), ('data_origem', 'data'), ('fornecedor_id', 'id'), ('categoria_id', 'id'), ('descricao', 'texto'), ('valor_original', 'dinheiro'), ('vencimento', 'data'), ('condicao', 'texto'), ('pago_antes_corte', 'dinheiro'), ('legado_id', 'texto'), ('origem', 'texto'), ('estado_operacional', 'enum'), ('data_cancelamento', 'data'), ('motivo_cancelamento', 'texto'), ('natureza', 'enum'), ('funcionario_id', 'id'),)),
    ('pagamento', 'pagamentos', 'Pagamento', (('id', 'id'), ('obrigacao_id', 'id'), ('data', 'data'), ('conta_id', 'id'), ('meio_id', 'id'), ('valor', 'dinheiro'), ('observacao', 'texto'), ('origem', 'texto'), ('legado_id', 'texto'), ('estado', 'enum'), ('operacao_id', 'id'), ('corrige_id', 'id'), ('cheque_numero', 'texto'), ('cheque_bom_para', 'data'),)),
    ('entrada', 'entradas', 'Entrada', (('id', 'id'), ('data', 'data'), ('conta_id', 'id'), ('meio_id', 'id'), ('valor', 'dinheiro'), ('descricao', 'texto'), ('observacao', 'texto'), ('origem', 'texto'), ('estado', 'enum'),)),
    ('estorno', 'estornos', 'Estorno', (('id', 'id'), ('pagamento_id', 'id'), ('data', 'data'), ('valor', 'dinheiro'), ('motivo', 'texto'), ('origem', 'texto'),)),
    ('transferencia', 'transferencias', 'Transferencia', (('id', 'id'), ('data', 'data'), ('conta_origem_id', 'id'), ('conta_destino_id', 'id'), ('valor', 'dinheiro'), ('observacao', 'texto'), ('corrige_id', 'id'), ('origem', 'texto'),)),
    ('estorno_transferencia', 'estornos_transferencia', 'EstornoTransferencia', (('id', 'id'), ('transferencia_id', 'id'), ('data', 'data'), ('valor', 'dinheiro'), ('motivo', 'texto'), ('origem', 'texto'),)),
    ('cheque_evento', 'cheque_eventos', 'ChequeEvento', (('id', 'id'), ('pagamento_id', 'id'), ('tipo', 'enum'), ('data', 'data'), ('motivo', 'texto'), ('criado_em', 'texto'),)),
    ('operacao', 'operacoes', 'Operacao', (('id', 'id'), ('tipo', 'texto'), ('requisicao_versao', 'int'), ('requisicao_hash', 'texto'), ('obrigacao_id', 'id'), ('pagamento_id', 'id'), ('criado_em', 'texto'),)),
)

#: Campos do Ledger 1.0.x, na ordem da dataclass: os 13 grupos e ``data_corte``.
CAMPOS_LEDGER_V1: tuple[str, ...] = ('fornecedores', 'categorias', 'contas', 'meios', 'obrigacoes', 'pagamentos', 'entradas', 'estornos', 'data_corte', 'transferencias', 'estornos_transferencia', 'cheque_eventos', 'funcionarios', 'operacoes')


def selo_auditoria_v1(anterior: str, revisao: int, geracao: int, tipo: str, operation_id: str | None,
                      request_hash: str | None, detalhe: str, criado_em: str) -> str:
    """Selo de um elo de auditoria, como o 1.0.x o calcula (``repositorio.selo_auditoria``)."""
    texto = "|".join([anterior, str(revisao), str(geracao), tipo, operation_id or "", request_hash or "",
                      detalhe, criado_em])
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()
