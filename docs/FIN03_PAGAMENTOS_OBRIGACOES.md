# FIN-03: gerenciamento de pagamentos e obrigações

Estado: implementado na branch `feature/fin-01-gerenciamento-financeiro`, sem commit. Sem mudança em `domain.py`, `calculations.py`, `esquema.py` nem no esquema SQLite. Serviço: `src/casa_v2/aplicacao/gestao_financeira.py`; adaptador sem Flet: `src/casa_v2/interface/gestao.py`; painel: `src/casa_v2/tela_gestao.py`.

## 1. Matriz das operações

| Operação | Estado | Serviço | Observação |
| --- | --- | --- | --- |
| Estornar pagamento de fornecedor | novo | `ServicoGestaoFinanceira.previa_estorno_pagamento_fornecedor` e `confirmar` | integral, motivo obrigatório |
| Corrigir pagamento de fornecedor | novo | `previa_correcao_pagamento_fornecedor` e `confirmar` | estorno + novo pagamento numa única transação |
| Editar obrigação de fornecedor | novo | `previa_edicao_obrigacao` e `confirmar` | ver regras abaixo |
| Cancelar obrigação de fornecedor | novo | `previa_cancelamento_obrigacao` e `confirmar` | com pagamentos, estorna todos na mesma transação |
| Estornar pagamento de funcionário | reaproveitado | `ServicoEstornosFuncionarios` (B3) | agora também a partir do Histórico |
| Corrigir pagamento de funcionário | novo | `previa_correcao_pagamento_funcionario` e `confirmar` | estorno + obrigação técnica + pagamento + `Operacao` de correção |
| Detalhes da obrigação | novo (consulta) | `interface/gestao.py: contexto_de_obrigacao` | pagamentos e situação, sem escrita |
| Excluir fisicamente qualquer fato | não existe | | fora do escopo; nada é apagado |

Toda escrita passa por `RepositorioSqlite.executar`: uma transação (`BEGIN IMMEDIATE`), `validate_ledger` antes do COMMIT, replay por `operation_id` + `request_hash`, precondição de revisão e cabeça, auditoria encadeada, testemunha, bloqueio durante história indeterminada. Os cinco tipos novos estão em `TIPOS_FINANCEIROS`.

## 2. Semântica temporal (decisão desta etapa)

O domínio representa o estorno como um registro novo, com data própria: o dinheiro volta ao saldo a partir da **data do estorno**; os dias entre o pagamento e o estorno continuam mostrando a saída. Isso é fiel ao que aconteceu e não reescreve a história.

- **Estorno** (a operação de fato ocorreu e foi desfeita): data do estorno entre a data do pagamento e hoje; nunca futura, nunca anterior ao pagamento.
- **Correção** (o lançamento foi registrado errado): estorno + novo pagamento **na mesma data**, a "data da correção". Um novo pagamento com data anterior à do estorno duplicaria a saída nos saldos históricos da conta (e, nas obrigações, o domínio recusa excedentes históricos); por isso a correção só existe na forma "hoje ou outra data posterior ao pagamento". **Corrigir a data de um lançamento para trás não é suportado.** O texto da tela diz isso.
- **Cancelamento com pagamentos**: estorna todos os pagamentos efetivos e cancela a obrigação, tudo na mesma data (≥ pagamentos, ≥ origem, ≤ hoje). Pagamento posterior à data do cancelamento (inclusive estornado) impede a data.
- Respeitam-se a abertura das contas e o início da operação (regras do domínio e do pagamento comum). Nenhuma data ou horário é inventado: a data é digitada pelo operador (padrão: hoje).

## 3. Regras

- Estorno: um por pagamento (pagamento já estornado é recusado); sem cheque (o domínio já exige `ChequeEvento`); o pagamento original e o estorno permanecem. Funcionário e fornecedor usam o mesmo contrato.
- Correção de fornecedor: o novo pagamento é analisado sobre o Ledger **já estornado**, com as regras do pagamento comum (conta e meio ativos, meio sem cheque, valor até o saldo reaberto, data ≥ abertura da conta); o novo pagamento guarda `corrige_id`. Correção idêntica ao original é recusada ("sem alteração").
- Correção de funcionário: mesmas regras do pagamento avulso (funcionário, conta, meio e categoria ativos; sem cheque); a `Operacao` nova é `correcao_pagamento_funcionario`, vinculada ao mesmo funcionário.
- Edição de obrigação (só de fornecedor, só `ativa`): descrição, vencimento (≥ origem) e categoria mudam sempre (com os avisos da seção 3.1); **valor e fornecedor só mudam enquanto a obrigação não teve nenhum pagamento** (nem estornado) e não tem base paga de migração, para não reinterpretar a história. Fornecedor e categoria novos precisam estar ativos; mantê-los inativos não é bloqueado.
- Cancelamento: obrigação `ativa`, sem pagamento em cheque, sem base paga de migração. A tela não oferece "Cancelar obrigação" quando há cheque. A data não pode ser anterior à de nenhum pagamento nem **à de nenhum estorno já registrado** da obrigação (mensagem própria: "A data do cancelamento precisa respeitar os estornos já registrados"); data igual à do estorno é aceita. A recusa ocorre na prévia, antes de qualquer escrita (revisão, cabeça, testemunha e `operation_id` intactos).
- Confirmação explícita (token amarrado ao pedido, ao dia, ao motivo, ao valor que a exige, à revisão e à cabeça): **saldo negativo hoje** na correção (conta que paga; a FIN-04B acrescentou o saldo negativo criado ou agravado em qualquer data entre a efetiva e hoje, avaliado sobre o resultado líquido, sem retirar a regra de hoje; ver `docs/FIN04B_CONSISTENCIA_TEMPORAL.md`), e **estorno em cadeia** no cancelamento com pagamentos. Sem token válido, nada é gravado.
- Prévia obsoleta (Ledger mudou ou o dia virou): `RevisaoDesatualizada`; a tela descarta a prévia e pede outra.

### 3.1 Integridade da prévia e avisos históricos (FIN-03-R2)

- **Selo do pedido.** `PreviaGestao.pedido` é uma cópia própria e somente leitura (`MappingProxyType`; os valores só podem ser `str` ou `int`, qualquer outra coisa é recusada) e a prévia traz `selo`, o hash do pedido apresentado. `confirmar` revalida o pedido como se tivesse chegado agora, recalcula o selo e recusa com "previa: pedido diferente do apresentado" se divergir, **em toda operação**, exija ou não o token de confirmação. O token de saldo negativo e de estornos em cadeia continua amarrado ao mesmo pedido. O selo amarra; não autentica (quem recria a prévia inteira com selo próprio é o próprio chamador, que já tem acesso ao serviço). Não há segunda infraestrutura de confirmação: o mecanismo de token e o `request_hash` são os existentes, e o replay por `operation_id` segue idêntico (o hash do pedido não mudou). Uma recusa por selo ocorre antes de abrir a transação: nada é gravado e o `operation_id` não é consumido.
- **Avisos da edição.** Alterar a **categoria** vale para toda a obrigação: os pagamentos já feitos passam a aparecer na categoria nova, inclusive em extratos e relatórios de datas passadas (reclassificação). Alterar o **vencimento** vale para toda a obrigação: indicadores de atraso de datas passadas podem mudar. A prévia traz só os avisos dos campos alterados (`PreviaGestao.avisos`); só a descrição não mostra aviso financeiro. Os avisos distinguem classificação e indicadores de valores e saldos ("Valores e saldos das contas não mudam") e **não** afirmam que a apresentação histórica é preservada. Não existe versionamento temporal de obrigações nesta etapa: a obrigação é alterada por id e a leitura histórica usa o valor atual.
- **Cancelamento com pagamentos.** O texto da prévia, o aviso e o rótulo da confirmação dizem que os pagamentos são estornados **no sistema** e que os saldos dos livros são recompostos; não é devolução de dinheiro. O operador confirma que a reversão corresponde à realidade financeira ou corrige um lançamento indevido. Não há integração bancária nem conciliação.
- **Obrigações migradas (`pago_antes_corte` > 0).** Cobertas em `tests/test_fin03_r2.py` com fixture sintética criada pelo mecanismo existente (`RepositorioSqlite.executar` com corte, `legado_id` e `origem`; sem mudança de esquema): valor e fornecedor recusados mesmo sem pagamentos; cancelamento recusado; edição permitida, estorno e correção de pagamento posterior ao corte preservam a base paga; pendências, posição e extrato coerentes; integridade, cadeia e testemunha conferidas (a testemunha, por reabertura do banco). A recusa do cancelamento de migrada é protegida também pelo domínio (outra mensagem); o teste exige a mensagem do serviço.

## 4. Atomicidade

A correção e o cancelamento montam todos os registros no mesmo `transformar` e validam o Ledger final antes do COMMIT: se qualquer parte falha (conta inativa, valor acima do saldo reaberto, falha de disco antes do COMMIT), **nada** é gravado; depois do COMMIT a repetição com o mesmo `operation_id` devolve o resultado (replay). Testado com falha injetada em todos os pontos antes e depois do COMMIT (`tests/test_fin03_gestao.py`). Nenhuma operação usa duas chamadas ao repositório.

## 5. Interface

- Pendências: cada obrigação ganha **Detalhes**, **Editar** e **Cancelar obrigação** (esta só se não for cancelada nem tiver cheque). O painel abre logo abaixo da linha. Canceladas só têm "Detalhes".
- Movimentações > Histórico: pagamento efetivo, sem cheque, ganha **Estornar** e **Corrigir** (fornecedor e funcionário). O painel abre no topo da lista. Estornados e cheques não têm ações.
- Um só painel de gestão/pagamento aberto por vez; abrir outro recolhe o anterior. A prévia mostra registro original, alteração, saldos da conta antes e depois e o "em aberto" da obrigação; a frase explica que **excluir é estornar**.
- A seta "→" não é usada (o glifo pode faltar na fonte do navegador); os saldos aparecem como "de R$ X para R$ Y".
- O aviso de escopo no rodapé foi atualizado.

## 6. Efeitos em consultas e saldos

Não há cálculo novo. Extrato, histórico, posição e pendências leem o Ledger pelos mesmos serviços; `test_extrato_e_historico_acompanham_estorno_e_correcao_e_conferem_com_o_saldo_real` exercita `consultar_extrato` (que confere cada saldo com `calc.saldo_real`), histórico, posição e pendências depois de uma correção.

## 7. Limitações e pendências para a FIN-05

1. Retificação **retroativa** da data (corrigir "para trás") não é representável: o domínio só tem estorno com data própria. Exigiria um conceito de retificação com vigência no passado.
2. Pagamentos em **cheque**: estorno, correção e cancelamento em cadeia dependem de `ChequeEvento` e não foram tratados.
3. **Edição de valor/fornecedor** de obrigação com pagamentos ou com base paga de migração não é permitida; só estorno/cancelamento.
4. Obrigação de migração com parte paga (`pago_antes_corte`) não pode ser cancelada por aqui (recusa por regra, agora testada com fixture sintética; a migração real e seus dados não foram exercitados).
5. Correção de pagamento de funcionário **inativo** é recusada (o pagamento novo exige funcionário ativo); o estorno continua permitido (regra E5).
6. Exclusão física/cadastral, retificação de transferência e correção de saldo inicial continuam fora do escopo; exclusão segue como pendência obrigatória da FIN-05.
7. O estorno de pagamento de funcionário continua pelo serviço da B3 (`registrar_estorno`), com o motivo e as mensagens dele.

## 8. Evidências

- Testes: `tests/test_fin03_gestao.py` (serviço, 42), `tests/test_fin03_interface.py` (tela, 14) e `tests/test_fin03_r2.py` (R2, 26).
- Mutação seletiva em snapshot isolado: `tests/medidas/mutacao.py --fin03` (22 mutantes, só nas regras novas). Observação: I2 e I3 são mortos pela mensagem da regra do serviço; o domínio já recusaria o mesmo caso com outra mensagem, então protegem a mensagem e a ordem das regras, não um comportamento exclusivo do serviço.
- Homologação semântica em Web local isolada (dados sintéticos, Playwright auxiliar): 8 etapas, banco conferido por leitura independente. Capturas inspecionadas: cancelamento com prévia, correção com prévia, estorno recusado em 700 px.
- FIN-03-R2: mutação `--fin03r2` (14 mutantes, todos mortos; R9, R11 e R14 protegem só a mensagem ou a ordem das regras, porque o domínio recusaria os mesmos casos com outro texto) e reexecução do `--fin03` (os 22 originais). Homologação localizada em Web local isolada dos fluxos alterados (edição de categoria e vencimento, prévia de cancelamento com pagamentos, data incompatível com estorno existente); evidências externas em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-03-R2\`.
