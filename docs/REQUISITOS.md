# Requisitos do cliente

Exclusivo para o que o **cliente** precisa. Decisões do responsável ou de engenharia ficam em `docs/DECISOES.md`; estado de implementação em `docs/STATUS.md`. Nada aqui é inventado: cada item cita a fonte e, quando não há confirmação do cliente, está na seção 3.

## Situação da fonte (verificada em 06/12/2026)

Não existe, no repositório nem na pasta de evidências, um documento com os requisitos originais do cliente (nome, data, quem pediu). O que existe são descrições do produto (`README.md`), da rotina de uso (`.agents/skills/casa-ux-workflow/SKILL.md`), dois pontos de decisão do cliente deixados em aberto na POC (`docs/RELATORIO-POC.md`) e a especificação de engenharia da FIN-06 (fora do repositório, `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-06A-ESPECIFICACAO\10_REQUISITOS_FIN06B.md`, que trata de estrutura, não de pedido do cliente). A única solicitação direta do cliente registrada até agora é a de gerenciamento de contas (seção 1), repassada pelo responsável em 06/12/2026 como mensagem de WhatsApp; a mensagem original não está no repositório. Os demais itens seguem na seção 3.

## 1. Requisitos confirmados pelo cliente

Solicitação direta do cliente (WhatsApp, via responsável; 06/12/2026), **necessária para a oficialização do sistema**: ao selecionar uma conta em Cadastros, Contas, mostrar um histórico semelhante a um extrato bancário, com saldo inicial e lançamentos, e permitir corrigir informações financeiras incorretas. Não tratar outras funcionalidades como requisito sem confirmação explícita.

| ID | Requisito | Código (leitura do código em 06/12/2026; nada executado) |
|---|---|---|
| RC-01 | Selecionar uma conta e acessar seu extrato | implementado, fora da `main` (FIN-02): botões "Extrato" e "Ver extrato" em Cadastros, Contas (`tela_cadastros.py`, `tela_extrato.py`) |
| RC-02 | Exibir o saldo inicial da conta | implementado, fora da `main`: "aberta em ... com saldo inicial ..." e saldo anterior do período; o serviço confere o saldo com `calc.saldo_real` a cada consulta |
| RC-03 | Exibir as movimentações da conta | implementado, fora da `main`: entradas, pagamentos de fornecedor e de funcionário, transferências, estornos e cheques informativos, com saldo acumulado, filtro de período e paginação. Obrigações não aparecem (não movem saldo) |
| RC-04 | Corrigir o saldo inicial da conta | **implementado (06/12/2026; serviço `dda9b6f`, tela `2fd181b`; revisão independente aprovada com ressalvas, tratadas)**: `ServicoContasFinanceiras.corrigir_saldo_inicial` (commit `dda9b6f`) e, em Cadastros, Contas, "Editar conta", o painel "Corrigir saldo inicial" (novo saldo, motivo, impacto no saldo, aceite se ficar negativo). Data de abertura e corte não mudam; fica auditado com saldo anterior, novo e motivo |
| RC-05 | Corrigir movimentações registradas incorretamente | **implementado (commit `2ed5882`; homologado pela UI Web em 07/12/2026, dados sintéticos)**: cada linha viva de entrada, pagamento (fornecedor ou funcionário) ou transferência no extrato tem "Corrigir", que abre a retificação já existente em Movimentações (prévia, motivo, confirmação de saldo negativo, auditoria). Estornar e anular continuam nas linhas de Movimentações. Pagamento de funcionário para data anterior segue recusado pelo serviço (pendência da FIN-06B) |

Critérios de aceite propostos pelo cliente: extrato acessível pelo gerenciamento de contas; saldo inicial e movimentações coerentes com a conta; saldo inicial e movimentações corrigíveis; saldos e consultas refletem as correções; consistência e rastreabilidade preservadas.

Restrições: preservar invariantes financeiros e de persistência; reaproveitar serviços e mecanismos de correção existentes, sem duplicar; nunca alterar registros financeiros por fora dos mecanismos de integridade; operação simples.

Pontos a esclarecer (análise em `docs/STATUS.md`, Próxima ação): tipos de movimentação corrigíveis, campos corrigíveis e tratamento de efeitos sobre outras contas e obrigações.

## 2. Decisões posteriores que afetam requisitos

Decididas pelo responsável do projeto, não necessariamente pedidas pelo cliente (detalhe em `docs/DECISOES.md`): P2 (uso local e individual), P6 e D10 (cheques fora do escopo), D01 a D09 (correção e anulação retroativas, exclusão cadastral, migração controlada com backup e downgrade assistido).

## 3. Itens a confirmar com o cliente

"Fonte" é onde o item aparece hoje; não prova o pedido do cliente. "Código" é a situação em `docs/STATUS.md`.

| ID | Requisito, como entendido | Fonte | Código |
|---|---|---|---|
| R01 | Registrar entradas em conta e meio de pagamento | `README.md` | implementado (1.0.2) |
| R02 | Registrar obrigações de fornecedor (vencimento, categoria) | `README.md`, `casa-ux-workflow` | implementado (1.0.2) |
| R03 | Pagar obrigações, inteiras ou em parcelas | `casa-ux-workflow` | implementado (1.0.2) |
| R04 | Ver pendências por vencimento (vencidas, hoje, próximos dias) | `casa-ux-workflow` | implementado (1.0.2) |
| R05 | Ver a posição: saldo por conta, pendências e disponível | `README.md`, `casa-ux-workflow` | implementado (1.0.2) |
| R06 | Pagamentos de funcionários e seus estornos | `README.md` | implementado (1.0.2) |
| R07 | Histórico financeiro unificado | `README.md` | implementado (1.0.2) |
| R08 | Cadastros de funcionários, fornecedores, categorias, meios e contas | `README.md` | implementado (1.0.2); ampliações da FIN-02 (extrato por conta, meios) fora da `main` |
| R09 | Backup operacional com verificação, e cópia externa feita pelo operador | `docs/BACKUP_OPERACIONAL.md` | implementado; cópia externa é orientação, não confirmada no cliente |
| R10 | Corrigir ou anular lançamento errado (pagamento, obrigação, transferência) com histórico preservado (acionamento pelo extrato: RC-05) | D01 a D03 | implementado fora da `main` (FIN-03, FIN-05) |
| R11 | Corrigir ou anular uma entrada (parte de RC-05) | D01 | cancelamento, correção e retificação implementados e commitados; extrato exibe o estorno (correção de 07/12/2026, sem commit) |
| R12 | Transferir valor entre contas próprias | FIN-04 | implementado fora da `main` |
| R13 | Excluir cadastros (contas, funcionários, fornecedores, categorias e meios): definitiva se não houver histórico, lógica se houver; conta só com saldo zero e sem dependências. Flexibilidade pedida pelo responsável em 06/12/2026 | D04, D05 | **não implementado (verificado em 06/12/2026)**: hoje só há inativar e reativar. A tabela `remocao_cadastral` e `RemocaoCadastral` existem no esquema v2, mas `validate_ledger` recusa qualquer remoção ("remocao cadastral ainda nao suportada") e nenhum serviço ou tela exclui cadastro. Previsto na FIN-06B |
| R14 | Alterar a data de início da operação, com auditoria (a correção do saldo de abertura passou a RC-04) | especificação FIN-06 (externa) | não implementado |
| R15 | Atualizar a versão instalada sem perder dados, com backup e possibilidade de voltar | D09, `CLAUDE.md` | atualização verificada e homologada (Web e Desktop, sintético); backup do esquema 1 identificado e recusado na 1.1; retorno à 1.0.2 por procedimento manual (D14 e D15, emendadas), não automático |
| R16 | Operar em um só computador e com um operador | P2; ponto aberto em `RELATORIO-POC.md` | assumido, não confirmado |
| R17 | Trazer dados da V1 (planilha) para a V2, com reconciliação | `RELATORIO-POC.md` (importador "não avaliado") | não implementado; necessidade não confirmada |
| R18 | Continuar editando a planilha Excel em paralelo | `RELATORIO-POC.md` (decisão aberta) | não aplicável à V2; confirmar se ainda importa |
| R19 | Impedir cópia do sistema para outra máquina | `RELATORIO-POC.md` (decisão aberta) | não implementado; SQLite não resolve |
| R20 | Cheques | P6, D10 | fora do escopo por decisão; confirmar se o cliente os usa |
| R21 | Excluir lançamentos errados (pagamentos de fornecedor e de funcionário, entradas, transferências, obrigações) sem perder o histórico. Flexibilidade pedida pelo responsável em 06/12/2026 | D01, D03, D06; regra de `CLAUDE.md` (nada é apagado fisicamente) | **implementado como estorno, cancelamento ou anulação, não como exclusão física (verificado em 06/12/2026)**: pagamento (estorno, anulação retroativa, correção, retificação; a tela diz "Excluir um pagamento é estorná-lo"), pagamento de funcionário (estorno), transferência (estorno, anulação, retificação), obrigação (cancelamento), entrada (cancelamento, correção, retificação). Exclusão física fica vetada de propósito: apagar mudaria saldos passados sem rastro. Lacuna: o rótulo "Excluir" só aparece no texto de pagamento; entrada e transferência usam "Cancelar" e "Estornar" |

## 4. Perguntas em aberto

1. Existe um documento, mensagem ou ata dos requisitos originais? Onde?
2. Há relatórios, exportações ou impressões exigidas? Nenhuma consta no repositório.
3. Além de RC-01 a RC-05, quais itens R10 a R15 o cliente pediu e quais nasceram da engenharia?
4. Qual é o critério de aceite do cliente para o MVP?
5. O cliente espera "excluir" no sentido de sumir da tela (R13 e R21)? Se sim, a opção segura é ocultar o registro estornado ou cancelado da lista padrão, com filtro para vê-lo, e nunca apagar do banco.
