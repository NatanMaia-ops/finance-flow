# Esquema SQLite da POC (versão 2)

Gerado por `casa_v2.persistencia.esquema.gerar_documentacao`. Não editar à mão.

Convenções: dinheiro em centavos (INTEGER), datas ISO em TEXT, `seq` = posição no Ledger, tabelas STRICT, chaves estrangeiras DEFERRABLE INITIALLY DEFERRED (verificadas no COMMIT). Tabelas marcadas como imutáveis têm trigger que aborta UPDATE e DELETE.

## fornecedor
Grupo do Ledger: `fornecedores`; classe de domínio: `Fornecedor`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| nome | TEXT | não |  |
| ativo | INTEGER 0/1 | não |  |
| legado_id | TEXT | sim |  |

## categoria
Grupo do Ledger: `categorias`; classe de domínio: `Categoria`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| nome | TEXT | não |  |
| ativo | INTEGER 0/1 | não |  |
| legado_id | TEXT | sim |  |

## conta
Grupo do Ledger: `contas`; classe de domínio: `ContaFinanceira`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| nome | TEXT | não |  |
| tipo | TEXT | não |  |
| saldo_abertura | INTEGER (centavos) | não |  |
| data_abertura | TEXT (ISO) | não |  |
| ativo | INTEGER 0/1 | não |  |
| legado_id | TEXT | sim |  |
| origem | TEXT | sim |  |

## meio
Grupo do Ledger: `meios`; classe de domínio: `MeioPagamento`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| nome | TEXT | não |  |
| natureza | TEXT | não | IN (entrada, saida, ambos) |
| ativo | INTEGER 0/1 | não |  |
| tipo_instrumento | TEXT | não | IN (comum, cheque, indeterminado) |

## funcionario
Grupo do Ledger: `funcionarios`; classe de domínio: `Funcionario`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| nome | TEXT | não |  |
| ativo | INTEGER 0/1 | não |  |

## obrigacao
Grupo do Ledger: `obrigacoes`; classe de domínio: `Obrigacao`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| data_origem | TEXT (ISO) | não |  |
| fornecedor_id | TEXT | sim | FK -> fornecedor(id) |
| categoria_id | TEXT | não | FK -> categoria(id) |
| descricao | TEXT | não |  |
| valor_original | INTEGER (centavos) | não | > 0 |
| vencimento | TEXT (ISO) | não |  |
| condicao | TEXT | não |  |
| pago_antes_corte | INTEGER (centavos) | não |  |
| legado_id | TEXT | sim |  |
| origem | TEXT | sim |  |
| estado_operacional | TEXT | não | IN (ativa, cancelada) |
| data_cancelamento | TEXT (ISO) | sim |  |
| motivo_cancelamento | TEXT | sim |  |
| natureza | TEXT | não | IN (fornecedor, pagamento_avulso_funcionario) |
| funcionario_id | TEXT | sim | FK -> funcionario(id) |

## pagamento (imutável)
Grupo do Ledger: `pagamentos`; classe de domínio: `Pagamento`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| obrigacao_id | TEXT | não | FK -> obrigacao(id) |
| data | TEXT (ISO) | não |  |
| conta_id | TEXT | não | FK -> conta(id) |
| meio_id | TEXT | não | FK -> meio(id) |
| valor | INTEGER (centavos) | não | > 0 |
| observacao | TEXT | não |  |
| origem | TEXT | sim |  |
| legado_id | TEXT | sim |  |
| estado | TEXT | não | IN (efetivo) |
| operacao_id | TEXT | sim |  |
| corrige_id | TEXT | sim | FK -> pagamento(id) |
| cheque_numero | TEXT | sim |  |
| cheque_bom_para | TEXT (ISO) | sim |  |

## entrada (imutável)
Grupo do Ledger: `entradas`; classe de domínio: `Entrada`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| data | TEXT (ISO) | não |  |
| conta_id | TEXT | não | FK -> conta(id) |
| meio_id | TEXT | não | FK -> meio(id) |
| valor | INTEGER (centavos) | não | > 0 |
| descricao | TEXT | não |  |
| observacao | TEXT | não |  |
| origem | TEXT | sim |  |
| estado | TEXT | não | IN (efetivo) |
| corrige_id | TEXT | sim | FK -> entrada(id) |

## estorno (imutável)
Grupo do Ledger: `estornos`; classe de domínio: `Estorno`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| pagamento_id | TEXT | não | FK -> pagamento(id) |
| data | TEXT (ISO) | não |  |
| valor | INTEGER (centavos) | não | > 0 |
| motivo | TEXT | não |  |
| origem | TEXT | sim |  |

## transferencia (imutável)
Grupo do Ledger: `transferencias`; classe de domínio: `Transferencia`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| data | TEXT (ISO) | não |  |
| conta_origem_id | TEXT | não | FK -> conta(id) |
| conta_destino_id | TEXT | não | FK -> conta(id) |
| valor | INTEGER (centavos) | não | > 0 |
| observacao | TEXT | não |  |
| corrige_id | TEXT | sim | FK -> transferencia(id) |
| origem | TEXT | sim |  |

## estorno_transferencia (imutável)
Grupo do Ledger: `estornos_transferencia`; classe de domínio: `EstornoTransferencia`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| transferencia_id | TEXT | não | FK -> transferencia(id) |
| data | TEXT (ISO) | não |  |
| valor | INTEGER (centavos) | não | > 0 |
| motivo | TEXT | não |  |
| origem | TEXT | sim |  |

## cheque_evento (imutável)
Grupo do Ledger: `cheque_eventos`; classe de domínio: `ChequeEvento`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| pagamento_id | TEXT | não | FK -> pagamento(id) |
| tipo | TEXT | não | IN (COMPENSACAO, DEVOLUCAO, CANCELAMENTO) |
| data | TEXT (ISO) | não |  |
| motivo | TEXT | não |  |
| criado_em | TEXT | sim |  |

## operacao (imutável)
Grupo do Ledger: `operacoes`; classe de domínio: `Operacao`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| tipo | TEXT | não |  |
| requisicao_versao | INTEGER | não |  |
| requisicao_hash | TEXT | não |  |
| obrigacao_id | TEXT | não | FK -> obrigacao(id) |
| pagamento_id | TEXT | não | FK -> pagamento(id) |
| criado_em | TEXT | não |  |

## estorno_entrada (imutável)
Grupo do Ledger: `estornos_entrada`; classe de domínio: `EstornoEntrada`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| entrada_id | TEXT | não | FK -> entrada(id) |
| data | TEXT (ISO) | não |  |
| valor | INTEGER (centavos) | não | > 0 |
| motivo | TEXT | não |  |
| origem | TEXT | sim |  |

## remocao_cadastral (imutável)
Grupo do Ledger: `remocoes`; classe de domínio: `RemocaoCadastral`.

| coluna | tipo | nulo | restrição |
|---|---|---|---|
| seq | INTEGER PK | não | posição no Ledger |
| id | TEXT | não | UNIQUE, 36 caracteres |
| tabela | TEXT | não | IN (fornecedor, categoria, conta, meio, funcionario) |
| registro_id | TEXT | não |  |
| data | TEXT (ISO) | não |  |
| motivo | TEXT | não |  |
| origem | TEXT | sim |  |

Restrição composta: UNIQUE (tabela, registro_id).

## Migrações
Migração 1: criação do esquema 1 (literal congelada, 35 instruções). Migração 2: `entrada.corrige_id` (nula) e as tabelas imutáveis `estorno_entrada` e `remocao_cadastral` (literal, 7 instruções). Um banco novo nasce no esquema 2 por replay das migrações; não há migrador do esquema 1 para o 2 nesta versão.

## Tabelas de controle
```sql
CREATE TABLE meta (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  installation_id TEXT NOT NULL CHECK (length(installation_id) = 36),
  data_corte TEXT CHECK (data_corte IS NULL OR date(data_corte) IS data_corte),
  revisao INTEGER NOT NULL CHECK (revisao >= 0),
  geracao INTEGER NOT NULL CHECK (geracao >= 1),
  cabeca_cadeia TEXT NOT NULL CHECK (length(cabeca_cadeia) = 64)
) STRICT
```
```sql
CREATE TABLE operacao_registrada (
  seq INTEGER PRIMARY KEY,
  operation_id TEXT NOT NULL UNIQUE CHECK (length(operation_id) = 36),
  tipo TEXT NOT NULL,
  request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),
  revisao INTEGER NOT NULL,
  resultado TEXT NOT NULL
) STRICT
```
```sql
CREATE TABLE auditoria (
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
) STRICT
```
