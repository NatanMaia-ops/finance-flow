# Movimentações financeiras essenciais (M2)

Estado: implementada na working tree da branch `feature/dev-01c2-consultas-financeiras`, **não commitada** (HEAD `1c5bba5`, o commit da M1). Não é produto nem está pronta para produção. Só dados sintéticos.

Entradas, obrigações de fornecedor, pagamentos de fornecedor (parciais e totais) e a consulta de entradas. Nenhum arquivo protegido (`domain.py`, `calculations.py`, `esquema.py`) foi alterado e não há mudança de esquema SQLite. **A interface definitiva deve usar `ServicoMovimentacoes`, e não o `ServicoFinanceiro` experimental de `servicos.py`**, que continua como estava (API `Decimal` livre, sem prévia, sem checagem de cadastro ativo nem de data futura).

## 1. Serviços (`src/casa_v2/aplicacao/movimentacoes.py`)

`ServicoMovimentacoes(repo, hoje=date.today)`. Toda a API monetária é em **centavos inteiros** (`int`, positivo, até `MAX_CENTAVOS`); `bool`, `float` e `Decimal` são recusados, então o `Decimal` extremo da dívida A06 não alcança estes serviços.

| Operação | Tipo gravado | Pedido |
|---|---|---|
| `registrar_entrada` | `registrar_entrada` | conta, meio, data, valor, descrição (até 200), observação (até 500) |
| `criar_obrigacao_fornecedor` | `criar_obrigacao_fornecedor` | fornecedor, categoria, descrição (até 200), valor, origem, vencimento, condição (até 80) |
| `previa_pagamento_fornecedor` | (leitura) | obrigação, conta, meio, data, valor, observação |
| `pagar_obrigacao` | `registrar_pagamento_fornecedor` | `operation_id`, a prévia e, se exigida, o token de confirmação |

Os três tipos estão em `TIPOS_FINANCEIROS` (`persistencia/repositorio.py`), portanto são **bloqueados durante `HistoriaPendente`**. Cada escrita é uma única transação de `executar`, com replay, `IdempotenciaConflito`, auditoria e `validate_ledger` antes da gravação. Os ids derivam do `operation_id` (`uuid5`). Toda recusa antes da gravação deixa revisão, cabeça, registros e auditoria intactos e **não consome o `operation_id`**.

**Entrada.** Conta e meio existentes e ativos; data não futura; meio sem indício de cheque. Não anterior à abertura da conta e meio não exclusivo de saída são regras do domínio, aplicadas no commit. Não há prévia (não há risco de saldo negativo).

**Obrigação de fornecedor.** Fornecedor e categoria existentes e ativos; origem não futura; vencimento não anterior à origem. Criar a obrigação **não é saída de dinheiro** e não muda nenhum saldo. A origem pode ser anterior ao início da operação e ao corte (dívida preexistente). Como o domínio só aceita pagamento a partir da abertura da conta, `valor_centavos` deve ser o **saldo ainda devido**; o saldo inicial da conta já reflete o que saiu antes, e assim a dívida não é contada duas vezes. `pago_antes_corte` continua reservado à migração.

**Pagamento de fornecedor, parcial ou total.** A prévia devolve o valor original, o já pago, o saldo em aberto, o valor pedido, o saldo real da conta hoje, o saldo projetado de hoje e na data, a necessidade de confirmação, o token, a revisão e a cabeça do mesmo instantâneo. Pagamento total é o valor igual ao saldo em aberto. Recusas: obrigação inexistente, cancelada, quitada ou de funcionário; valor acima do saldo em aberto; conta ou meio inativos; meio exclusivo de entrada; meio com indício de cheque; data futura, anterior à abertura da conta ou anterior à origem da obrigação.

Saldo projetado de hoje **negativo** (`saldo_real_hoje - valor < 0`, zero não conta) exige confirmação explícita, e, desde a FIN-04B, também o saldo negativo criado ou agravado pelo pagamento em qualquer data de evento entre a do pagamento e hoje (`docs/FIN04B_CONSISTENCIA_TEMPORAL.md`): o token é um SHA-256 que amarra pedido, dia, projeção, revisão e cabeça. Ele amarra; **não autentica** quem confirma. `pagar_obrigacao` revalida tudo dentro da transação (dia, cadastros, datas, saldo em aberto e confirmação) a partir do Ledger, sem confiar na prévia; uma prévia de outro estado ou de outro dia levanta `RevisaoDesatualizada`. A exceção de confirmação é a mesma dos funcionários (`ConfirmacaoDeSaldoNegativoInvalida`).

## 2. Consulta (`consultas_financeiras.py`)

`historico_entradas(data_inicio, data_fim, conta_id)` devolve as entradas em ordem cronológica (estável), o total listado em centavos e a revisão e a cabeça. Somente leitura. Posição, pendências e histórico de pagamentos não mudaram: o saldo vem de `calculations` e já inclui as entradas; os pagamentos de fornecedor aparecem no histórico unificado e nas pendências; os de funcionário seguem separados.

## 3. A01 e A06 neste contexto

A01: entradas e pagamentos recusam, por `domain.meios_com_indicio_de_cheque`, o meio chamado "cheque" (mesmo classificado como comum), o marcado como cheque e o que tem histórico de cheque. Nada é reclassificado. Não existe importador de legado nesta V2 e a restauração só copia um banco da própria V2; isso é leitura de código, não prova de que nenhum outro caminho possa criar um meio divergente.
A06: não reaberta, porque a API é em centavos inteiros. O `ServicoFinanceiro` experimental continua exposto ao `Decimal` extremo e não deve ser usado pela aplicação.

## 4. Limitações do MVP

Sem fluxo de cheque, sem estorno ou cancelamento de obrigação ou de pagamento de fornecedor, sem correção de lançamento, sem transferência entre contas, sem interface Flet (as quatro áreas ficam para uma etapa seguinte), sem regra de unicidade de nome (A03). `descricao` e `condicao` são texto livre. A origem da obrigação não tem limite inferior.

## 5. Provas

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_movimentacoes.py
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --m2
```

`--m2`: 30 mutantes (N1 a N30) sobre os serviços, a consulta e a classificação dos tipos. Resultados e evidências em `CLAUDE.md` e `docs/MUTACAO.md`.
