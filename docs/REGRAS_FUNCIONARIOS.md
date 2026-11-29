# Regras de negócio aprovadas: pagamento de funcionários

Registro de 28/11/2026. Este documento guarda **só as regras de negócio já aprovadas** para os pagamentos e estornos de
funcionários. Não descreve implementação e não cria regra nova. Implementado hoje: cadastro, renomeação e situação
(`docs/FUNCIONARIOS.md`), os **pagamentos** P1 a P6 (`docs/PAGAMENTOS_FUNCIONARIOS.md`, DEV-01B2) e os **estornos** E1 a E5 com o
histórico por funcionário (`docs/ESTORNOS_FUNCIONARIOS.md`, DEV-01B3).

## 1. Regras aprovadas

### Pagamento

| # | Regra |
|---|---|
| P1 | Se o saldo ficar negativo, o sistema avisa e exige confirmação. |
| P2 | O saldo de **hoje** é a referência principal da confirmação. |
| P3 | O saldo na **data do pagamento** é exibido como informação adicional. |
| P4 | Pagamento retroativo é permitido desde a abertura da conta. |
| P5 | Pagamento com data futura é bloqueado. |
| P6 | Cheques a compensar são apresentados separadamente e não são descontados do saldo real. |

### Estorno

| # | Regra |
|---|---|
| E1 | Estorno com data futura é bloqueado. |
| E2 | O estorno é integral e único: um pagamento é estornado por inteiro e uma só vez. |
| E3 | O motivo do estorno é obrigatório. |
| E4 | A data do estorno não pode ser anterior à data do pagamento. |
| E5 | Funcionário inativo pode ter pagamento estornado. |

## 2. Aprovado versus implementado

| Regras | Estado |
|---|---|
| P1 a P6 (pagamento) | **implementadas** no DEV-01B2: `ServicoPagamentosFuncionarios`, testadas em `tests/test_pagamentos_funcionarios.py` |
| E1 a E5 (estorno) | **implementadas** no DEV-01B3: `ServicoEstornosFuncionarios`, testadas em `tests/test_estornos_funcionarios.py` |
| Interface | não existe (DEV-01B4) |

Quem revisa não deve tratar uma regra daqui como implementada nem como testada sem conferir o código e os testes reais.
O que o B2 decidiu fora das regras aprovadas (cadastros inativos recusados, saldo avaliado por conta, limite técnico da
observação, dia que muda)
está em `docs/PAGAMENTOS_FUNCIONARIOS.md`, seções 3 e 7, e aguarda confirmação.

## 3. O que este documento não define

Não há aqui detalhes que não foram aprovados: formato de mensagem, tela, tratamento de arredondamento, limite de valor,
política de acesso ou política de lote. Qualquer regra nova precisa de aprovação própria antes de entrar neste registro.
