# Estornos e histórico de funcionários (DEV-01B3)

Implementação das regras E1 a E5 de `docs/REGRAS_FUNCIONARIOS.md` e da consulta de histórico por funcionário. Código:
`src/casa_v2/aplicacao/estornos_funcionarios.py` (`ServicoEstornosFuncionarios`) e
`src/casa_v2/aplicacao/historico_funcionarios.py` (`ServicoHistoricoFuncionarios`). Testes: `tests/test_estornos_funcionarios.py`.
Prova por mutação: `python -B tests\medidas\mutacao.py --b3` (30 mutantes). Só dados sintéticos. **Não existem**: edição de
pagamento, estorno parcial, correção de pagamento (`correcao_pagamento_funcionario`) e estorno em lote. A interface de
funcionários foi implementada no DEV-01C1 (`docs/INTERFACE_FUNCIONARIOS.md`).

## 1. O que foi reaproveitado (nada de domínio ou esquema novo)

- `domain.Estorno` e a tabela `estorno` (imutável). O domínio já exige estorno integral (`valor == valor do pagamento`), data não
  anterior à do pagamento, motivo não vazio e um estorno por pagamento; recusa estorno de parte em cheque.
- `calculations.saldo_real`, que já devolve o valor ao saldo da conta a partir da data do estorno.
- `RepositorioSqlite.executar`: transação `BEGIN IMMEDIATE`, replay por `operation_id`, id descartado, bloqueio por pendência,
  precondição (revisão e cabeça), `validate_ledger` antes do COMMIT, auditoria encadeada.
- `domain.py`, `calculations.py` e o esquema **não mudaram** (hashes pinados passam; teste de drift passa).
- Única mudança fora dos arquivos novos: o tipo `estornar_pagamento_funcionario` entrou em `TIPOS_FINANCEIROS`
  (`persistencia/repositorio.py`), portanto é bloqueado enquanto há história indeterminada pendente.

## 2. Fluxo do estorno

1. `previa_estorno(funcionario_id, pagamento_id, data, motivo)` não escreve. Valida, aplica o estorno a uma cópia do Ledger,
   confere `validate_ledger` e devolve `PreviaEstorno`: valor e data do pagamento, conta, saldo real de hoje da conta antes e
   depois do estorno (centavos inteiros), o "hoje" usado e a revisão e a cabeça do mesmo instantâneo.
2. `registrar_estorno(operation_id, previa)` escreve de forma atômica, uma vez por `operation_id`. Dentro da transação:
   replay (antes de tudo), id descartado, pendência, precondição de revisão e cabeça (`RevisaoDesatualizada`), conferência do dia
   (se `hoje` mudou desde a prévia, `RevisaoDesatualizada`), e **todas as regras são recalculadas do Ledger**. Os campos
   calculados da prévia recebida (valor, saldos, data e conta do pagamento) não são confiados: há teste com prévia forjada.

O estorno é um registro novo. O pagamento, a obrigação técnica e a `Operacao` originais ficam intactos (testado por igualdade
das tuplas antes e depois). Não há exclusão física nem alteração de registro existente (as tabelas são imutáveis).

**Identidade.** O `id` do estorno é o próprio `operation_id`. Assim a reversão tem identificador, ligado à linha de auditoria e à
`operacao_registrada`, sem campo novo. O identificador da operação original é o `operacao_id` do pagamento. O pedido que entra
no `request_hash` é `{funcionario_id, pagamento_id, data, motivo (aparado)}`; a prévia não entra.

## 3. Regras E1 a E5 e como são demonstradas

| # | Regra | Implementação | Testes |
|---|---|---|---|
| E1 | Data futura bloqueada | `data > hoje` recusa; hoje é aceito | `test_e1_data_futura...`, `test_fronteiras_validas...` |
| E2 | Integral e único | valor = valor do pagamento (domínio); segundo estorno recusado com qualquer outro `operation_id` | `test_e2_...`, `test_previa_forjada...`, `test_efeito_financeiro...` |
| E3 | Motivo obrigatório | texto não vazio depois de aparado; limite técnico de 500 caracteres; gravado aparado | `test_e3_motivo...`, `test_motivo_e_aparado...` |
| E4 | Data não anterior à do pagamento | `data < data do pagamento` recusa; o mesmo dia é aceito | `test_e4_...`, `test_fronteiras_validas...` |
| E5 | Funcionário inativo pode ter pagamento estornado | a situação do funcionário não é consultada | `test_e5_pagamento_de_funcionario_inativo...` |

Também recusados (sempre sem escrever): funcionário ou pagamento inexistente; pagamento que não é de funcionário ou de outro
funcionário (vínculo funcionário, obrigação, pagamento e operação); ids que não são UUID canônico; `data` que não é `date`
(`datetime` é recusado); motivo que não é texto.

## 4. Histórico por funcionário

`ServicoHistoricoFuncionarios.historico(funcionario_id)` é somente leitura e devolve `HistoricoFuncionario` (funcionário, nome,
situação, revisão e cabeça do instantâneo e os itens). Cada `ItemHistorico` traz: funcionário, `pagamento_id`, `operacao_id`
(original), data, valor em centavos, conta e meio (id e nome), categoria, observação, `corrige_id`, situação (`ativo` ou
`estornado`) e, se estornado, `estorno_data`, `estorno_motivo` e `estorno_operacao_id` (o `operation_id` da reversão). A ordem é
a da data do pagamento e, no mesmo dia, a do Ledger. A situação é **derivada** do Ledger a cada consulta: nada é gravado, não
existe tabela nem campo de histórico. Funcionários inativos têm histórico. Funcionário inexistente é recusado. Fica disponível
durante a pendência de história indeterminada (é consulta).

## 5. Integração com o B0 e o B2

- Replay antes da comparação de precondição e do dia: testado com prévia obsoleta e com outro dia.
- `operation_id` com outro pedido: `IdempotenciaConflito`, inclusive o id de um pagamento reutilizado como estorno.
- Id descartado por restauração: `OperacaoDescartada`; um id novo vale depois da restauração.
- História indeterminada: o estorno é bloqueado (`HistoriaPendente`), a prévia e o histórico não; a liberação reabre sem ter
  consumido o id. A guarda do B0 contra gravar estorno sob tipo cadastral também foi testada.
- Atomicidade: falha em cada um dos pontos de `executar` (antes e depois do COMMIT), falha na construção do `Estorno` e
  recusa do `validate_ledger` (colisão de id) não deixam escrita parcial, e o `operation_id` volta a valer quando nada foi
  confirmado.
- Pagamentos do B2 (anteriores ao B3, sem nenhum estorno) aparecem como ativos e podem ser estornados.

## 6. Decisões do B3 e limitações

- Decisões fora das regras aprovadas, a confirmar com o negócio: limite técnico de 500 caracteres no motivo; a prévia é
  invalidada se o dia muda; o estorno de pagamento de um funcionário exige informar o funcionário e o vínculo é conferido.
- O saldo mostrado na prévia é o da conta do pagamento (como no B2). O estorno só aumenta o saldo, então não há confirmação de
  saldo negativo nem token.
- Não há deduplicação semântica: a identidade do pedido é o `operation_id`. Reenviar com outro id um estorno do mesmo pagamento é
  recusado pela regra E2, não por deduplicação.
- O motivo não é autenticado nem atribuído a uma pessoa (não há autenticação).
- Um pagamento estornado deixa a obrigação técnica sem pagamento líquido; a obrigação não é cancelada nem removida (o domínio exige
  `estado_operacional = "ativa"` para a obrigação técnica).
  Em **consulta individual** (`calculations.saldo_aberto` e `estado_obrigacao` pelo id da obrigação técnica) ela passa a mostrar
  saldo aberto (o valor do pagamento) e estado PENDENTE, como mostra `calculations`, que não foi alterado. Isso **não** a torna
  dívida: `obrigacoes_pendentes`, `total_pendencias_fornecedores`, o disponível operacional, o total gerado no período e a
  `posicao()` do serviço financeiro só consideram obrigações de fornecedor (`obrigacao_de_fornecedor`). Teste:
  `test_obrigacao_tecnica_estornada_nao_vira_pendencia...`. Quem consultar a obrigação técnica pelo id deve saber desse limite.
- Mutantes **equivalentes**, deliberadamente fora de `--b3`: a conferência de natureza da obrigação, a do vínculo com a `Operacao`
  e o filtro de natureza no histórico repetem garantias de `validate_ledger`; remover qualquer uma não muda o comportamento.
  Ficam como defesa redundante.
- Desempenho não foi medido: cada prévia e cada escrita recalculam o saldo com o Ledger inteiro, como no B2.
- Correção de pagamento (estorno seguido de novo pagamento ligado por `corrige_id`) não existe: é caso de uso à parte.
- Interface de funcionários implementada no DEV-01C1 (`docs/INTERFACE_FUNCIONARIOS.md`); consultas financeiras centralizadas e navegação compartilhada implementadas no DEV-01C2 (`docs/CONSULTAS_FINANCEIRAS.md`).
