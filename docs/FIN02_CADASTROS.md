# FIN-02: gerenciamento de cadastros

Escopo: funcionários, fornecedores, categorias, contas financeiras e meios de pagamento. Sem alteração de `domain.py`, `calculations.py`, `esquema.py` nem do esquema SQLite (`docs/ESQUEMA.md` intacto, sem migração).

## 1. Matriz das operações

| Entidade | Cadastrar | Editar | Inativar e reativar | Excluir | Observação |
|---|---|---|---|---|---|
| Funcionários | sim (C1) | renomear (C1) | sim (C1) | não | Tela da C1 mantida sem alteração. |
| Fornecedores | sim | renomear | sim | não | Lista com ações por linha (FIN-02). |
| Categorias | sim | renomear | sim | não | Idem. |
| Contas financeiras | abrir em duas etapas | renomear | sim | não | Saldo inicial e data de abertura não se editam; "Extrato" por linha. |
| Meios de pagamento | sim (novo na FIN-02, sempre `comum`) | renomear e, se ainda sem uso, natureza | sim (novo na FIN-02) | não | O tipo (`comum`, `cheque`, `indeterminado`) nunca muda. |

"Editar" reaproveita `renomear_*` e `alterar_situacao_*` já existentes. Só os meios ganharam serviço novo, em `ServicoMeiosPagamento` (`aplicacao/cadastros.py`): `cadastrar_meio`, `renomear_meio`, `alterar_situacao_meio`, `alterar_natureza_meio` e a leitura `meios_em_uso`.

## 2. Regras dos meios

- Meio novo: nome único (sem distinguir maiúsculas), nunca "Cheque", natureza `entrada`, `saida` ou `ambos`, tipo `comum`, ativo. Cheque continua sem fluxo.
- Renomear e mudar a natureza só valem para meio `comum` sem marca de cheque (`meios_com_indicio_de_cheque`). Um meio `indeterminado` é lido pelo nome (`meio_e_cheque`); renomeá-lo poderia reinterpretar o histórico, então é recusado.
- A natureza só muda enquanto nenhum pagamento nem entrada usa o meio. Depois do uso só o nome pode mudar.
- Inativar só impede lançamentos novos (`_conferir_meio_de_movimentacao` já recusa meio inativo); pagamentos, entradas e obrigações existentes não mudam, e obrigações pendentes não dependem de meio, então nada fica sem poder ser pago.
- **Identidade dos meios padrão (FIN-02-R2).** O esquema não guarda a chave do padrão, então a identidade de um meio padrão é o seu **nome**, normalizado como na unicidade (`strip` e `casefold`). Os nomes reservados vêm de `MEIOS_PADRAO` (`NOMES_RESERVADOS`, `e_nome_reservado`, `padrao_compativel` em `aplicacao/cadastros.py`); não há segunda lista em outro módulo. Um meio é padrão **compatível** só se o nome é reservado e a natureza e o tipo de instrumento coincidem com o padrão.
  - Criar meio personalizado, ou renomear um personalizado, com nome reservado é recusado pelo serviço (`meio.nome: reservado para meio padrao`), em qualquer combinação de maiúsculas e espaços.
  - Meio padrão compatível não pode ser renomeado nem mudar de natureza (`meio: meio padrao nao pode ser editado`); o tipo nunca muda. Pode ser inativado e reativado.
  - Meio personalizado mantém a edição do nome e, enquanto não foi usado, da natureza.
  - **Registro preexistente com nome reservado e natureza ou tipo diferentes do padrão** (por exemplo um "Dinheiro" só de entrada, criado antes da R2): não é aceito em silêncio como padrão, não é corrigido, substituído nem reinterpretado. Editar é recusado com erro controlado (`meio: nome reservado com natureza ou tipo incompativeis com o padrao`), a tela o marca como "Nome reservado, mas diferente do padrão: não pode ser editado" e a inicialização o informa como incompatível. Inativar e reativar continuam permitidos. A identidade não é recuperável só pelo nome; a resolução é de suporte técnico.
  - **Inicialização** (`inicializar_meios_padrao`): idempotente. Inclui só o que falta pelo nome normalizado; **nunca recria nem reativa** um padrão inativo, e não altera os existentes. Depois de uma recusa de renomeação a repetição não duplica nada. Meios padrão renomeados **antes** da R2 não são reconhecíveis: o nome original volta a faltar e a inicialização o incluiria de novo. Isso é limitação conhecida.
  - **Se a edição de meio padrão vier a ser autorizada, será preciso uma identidade persistente** (chave do padrão no registro, por migração numerada); o nome sozinho não sustenta essa regra.
- Os quatro tipos de operação novos (`cadastrar_meio_pagamento`, `renomear_meio_pagamento`, `alterar_situacao_meio_pagamento`, `alterar_natureza_meio_pagamento`) estão em `TIPOS_FINANCEIROS`: ficam bloqueados durante `HistoriaPendente`, como a inicialização de meios e as operações de conta. Meios não são tabela cadastral livre durante a pendência. Toda escrita usa `RepositorioSqlite.executar` (uma transação, `operation_id` e `request_hash`, precondição de revisão e cabeça nas edições, auditoria encadeada, testemunha).

## 3. Exclusão: não implementada

O repositório não tem como remover registro, e isso não é um detalhe de interface:

- `mapeamento.diferencas` só aceita acréscimo ao fim e alteração por id; qualquer remoção levanta `MapeamentoError("<tabela>: remocao nao suportada")`. `executar` grava apenas o que `diferencas` devolve (inserir e atualizar).
- `seq` é a posição no Ledger e a atualização localiza a linha por `seq = posição`. Remover um registro do meio deixaria uma lacuna que desalinha as atualizações seguintes; remover o último é o único caso sem lacuna, mas ainda exigiria mudar `diferencas`.
- A auditoria registra apenas contagens de inseridos e atualizados; não há o conceito de removido na cadeia nem na testemunha.
- Tabelas de fatos (`pagamento`, `entrada`, `estorno`, `transferencia`, `estorno_transferencia`, `cheque_evento`, `operacao`) têm triggers que abortam UPDATE e DELETE, e as chaves estrangeiras são verificadas no COMMIT.

Casos:

| Caso | Situação | Resultado hoje |
|---|---|---|
| A. Cadastro nunca usado | fisicamente removível, mas só com mudança em `diferencas`, em `seq` e no formato da auditoria | Recusado pelo repositório (`remocao nao suportada`). |
| B. Cadastro com histórico financeiro | removê-lo deixaria pagamentos, entradas e obrigações apontando para um id inexistente | Recusado também pelo domínio (`validate_ledger`). |
| C. Dependência operacional pendente (obrigação em aberto, extrato, cheque a compensar) | idem B, mais a perda de contexto | Recusado. |

Provas: `tests/test_fin02_exclusao_nao_suportada.py` (5 testes): o cadastro nunca usado de funcionário, fornecedor e categoria não pode ser removido nem sendo o último da tabela, e fornecedor, conta, meio e categoria com histórico não podem ser removidos; em todos o Ledger, a revisão, a cabeça e o `operation_id` ficam intactos. Se um deles falhar, a exclusão passou a existir e a interface e este documento precisam ser revistos.

Por isso a interface **não tem botão de exclusão** (`tests/test_fin02_interface.py` confere que nenhum controle fala em excluir, apagar ou remover) e a inativação aparece com esse nome, nunca como exclusão.

### O que a FIN-05 precisa decidir

1. Substituir "remoção não suportada" por um mecanismo próprio e auditado de exclusão no repositório, e não por SQL avulso: tipo de operação com precondição de revisão e cabeça, registro do removido na auditoria (por exemplo contagem de `removidos` e o id) e atualização da testemunha.
2. Resolver a posição: renumerar `seq` das linhas seguintes na mesma transação, ou deixar de usar a posição como chave de atualização (por exemplo atualizar por `id`).
3. Definir a elegibilidade por consulta ao Ledger: só caso A (sem nenhuma referência em obrigações, pagamentos, entradas, transferências e eventos), nunca em cascata; os casos B e C continuam só inativáveis.
4. Decidir a semântica da idempotência: repetir o `operation_id` do cadastro de um item excluído devolve o resultado guardado (com id que já não existe); a exclusão precisa dizer o que significa.
5. Classificar o tipo na pendência de história (financeiro ou cadastral) e cobrir backup e restauração (cópia anterior contém o registro).
6. Confirmação explícita na interface com a consequência dita em palavras, e teste de que nada de histórico mudou.
7. Os meios padrão excluídos reapareceriam na inicialização; definir o que a inicialização faz com um padrão excluído.

## 4. Interface (Cadastros)

- Cada seção é uma lista de registros com busca simples e botão "Novo ...". Cada linha mostra o selo de situação e as ações Editar, Inativar ou Reativar (e Extrato, nas contas). Meio padrão, meio de cheque, meio ainda não classificado e meio com nome reservado incompatível não oferecem Editar; o padrão aparece como "Meio padrão do sistema". Se a leitura falha, a lista, as seleções e os formulários são invalidados, as escritas ficam bloqueadas e a tela oferece "Tentar novamente" (nos meios) ou nova tentativa pela atualização; nunca se mostram registros antigos.
- Os formulários ficam recolhidos até serem pedidos, um de cada vez (cadastro ou edição), com botão Fechar. Abrir ou fechar um formulário encerra a mensagem da ação anterior. Estados vazios convidam ao "Novo ...".
- Contas: o "Extrato" da linha recolhe os formulários e abre o painel logo abaixo da busca, acima da lista, mantendo período, saldos, paginação e o aviso de ordenação intradiária da FIN-01B. Os cálculos do extrato não mudaram.
- A ordem de foco por Tab segue o formulário aberto; como nunca há dois formulários abertos, o problema antigo de alternância entre painéis lado a lado deixou de existir. Os controles (`selecao`, `novo_nome`, `btn_*`) e os serviços são os de antes; só a apresentação mudou.
- Funcionários permanece como na C1.

## 5. Evidências

- Testes: `tests/test_fin02_meios.py` (serviço, 30), `tests/test_fin02_interface.py` (16), `tests/test_fin02_exclusao_nao_suportada.py` (5), `tests/test_fin02_r2_meios_padrao.py` (29, R2).
- Mutação seletiva em snapshot isolado: `tests/medidas/mutacao.py --fin02` (27 mutantes, só nos pontos novos) e `--fin02r2` (14 mutantes da R2: nome reservado, normalização, edição e natureza de padrão, inicialização, incompatíveis, falha de leitura). Observação: o mutante F15 prova uma regra de classificação, não necessariamente uma mudança observável de comportamento do repositório.
- Homologação em Web local isolada com dados sintéticos (Playwright auxiliar): 21 etapas semânticas e capturas em 1280 e 700 px. Veja o relatório da tarefa para o que foi inspecionado visualmente e o que não foi.

## 6. FIN-02-R2: homologação localizada

Web local isolada com dados sintéticos, 8 etapas (`cen_r2`): inicialização dos padrões, identificação e ausência de Editar nos padrões, recusa de nome reservado ("DINHEIRO") na criação e na renomeação ("PIX"), criação e edição de personalizado, inativar e reativar um padrão com a inicialização desabilitada sem recriar nem reativar, encerramento limpo. Banco do laboratório: integridade ok, 9 meios sem duplicata. Não repete a homologação completa das cinco seções.
