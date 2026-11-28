# Regras de negócio aprovadas: pagamento de funcionários

Registro de 28/11/2026. Este documento guarda **só as regras de negócio já aprovadas** para os pagamentos e estornos de
funcionários. Não descreve implementação e não cria regra nova. Funcionalidade implementada hoje: apenas cadastro,
renomeação e situação (`docs/FUNCIONARIOS.md`).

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

Nenhuma das regras acima tem caso de uso implementado na V2: pagamentos, estornos e interface de funcionários não existem
(`docs/FUNCIONARIOS.md`, seção 8). O domínio e o banco já aceitam a natureza `pagamento_avulso_funcionario`, e a tabela de
estornos existe, mas as regras de negócio de pagamento e estorno de funcionários ainda não estão ligadas a um serviço
(`docs/GARANTIAS.md`, seção 3, item 9).

Quem revisa não deve tratar uma regra daqui como implementada nem como testada sem conferir o código e os testes
reais. Antes de habilitar pagamentos, a recuperação segura do banco (DEV-01B0) deve estar concluída.

## 3. O que este documento não define

Não há aqui detalhes que não foram aprovados: formato de mensagem, tela, tratamento de arredondamento, limite de valor,
política de acesso ou política de lote. Qualquer regra nova precisa de aprovação própria antes de entrar neste registro.
