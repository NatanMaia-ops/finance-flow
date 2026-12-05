# FIN-04B: consistência temporal financeira compartilhada

Branch `feature/fin-01-gerenciamento-financeiro`, sobre o HEAD `873756c`; sem commit nem push. Só dados sintéticos.

## 1. Lacuna original

Depois da FIN-04-R2 as transferências avaliavam o saldo negativo em toda data relevante entre a data efetiva e hoje. Os pagamentos de fornecedor (M2), de funcionário (B2) e as correções de pagamento (FIN-03) só exigiam confirmação quando o saldo projetado de **hoje** ficava negativo. Um pagamento retroativo que deixasse a conta negativa só numa data intermediária (por exemplo, caixa 100,00; pagamento existente de 40,00 em 10/11; entrada de 30,00 em 25/11; novo pagamento de 80,00 em 05/11: 10/11 = -20,00, hoje = +10,00) passava sem aviso.

## 2. Arquitetura

`src/casa_v2/aplicacao/_saldos_temporais.py` (extraído de `transferencias.py` sem mudar a lógica):

- `datas_de_eventos(ledger, conta, de, ate)`: datas de entradas, pagamentos, estornos de pagamento, transferências (e estornos) e eventos de cheque da conta, as mesmas fontes de `calculations.saldo_real`.
- `avaliar_contas(antes, depois, hoje, dia, contas)`: para cada conta distinta, avalia a data efetiva, hoje e cada data de evento nos dois livros (original e projetado), só com `saldo_real(validar=False, indice=...)`. Ocorrência = saldo projetado negativo e menor que o original na mesma data (negativo criado ou agravado). Preexistente inalterado, melhorado ou recomposto depois não conta; zero não é negativo. Devolve `ContaAfetada` por conta (saldos de hoje e da data efetiva, pior ocorrência e quantidade) e o menor saldo negativo.
- `chave_do_saldo(...)`: o menor saldo negativo, que amarra o token.

Cada serviço combina o resultado com a sua regra anterior por **OU**: `saldo projetado de hoje < 0` **ou** ocorrência temporal. Nenhuma proteção que já existia foi removida. Quando não há risco temporal além de hoje, a chave é a de antes e os tokens não mudam.

## 3. Serviços corrigidos

| Operação | Serviço | Avaliação |
|---|---|---|
| Registro, estorno e correção de transferência | `transferencias.py` | já era temporal (R2); passou a usar o helper |
| Pagamento de fornecedor | `movimentacoes.py` | livro projetado = livro + o pagamento; conta que paga |
| Pagamento de funcionário | `pagamentos_funcionarios.py` | idem |
| Correção de pagamento de fornecedor | `gestao_financeira.py` | livro projetado = estorno + pagamento substituto (resultado **líquido**); as duas contas |
| Correção de pagamento de funcionário | `gestao_financeira.py` | idem |
| Estorno de pagamento, edição e cancelamento de obrigação | `gestao_financeira.py` | **não alterados**: só devolvem dinheiro ao saldo e não criam nem agravam saldo negativo (provado por teste) |

O pagamento projetado usa um id provisório apenas na análise; nunca é gravado. Na entrega original esse id era fixo (`_ID_PREVIA`), o que a revisão FIN-04B-R1 reprovou (ver a seção 11): desde a FIN-04B-R2 ele vem de `id_provisorio`, que garante a ausência no Ledger.

## 4. Contratos preservados

Prévia sem escrita, selo do pedido, token amarrado a pedido, dia, motivo, chave, revisão e cabeça; revalidação dentro da transação; `executar` (BEGIN IMMEDIATE, `validate_ledger`, replay por `operation_id` + hash, conflito recusado, cadeia de auditoria e testemunha); bloqueio por história pendente. A confirmação nunca é guardada: é argumento de cada chamada.

Mudança deliberada de contrato: antes, o teste de P2/P3 em `test_pagamentos_funcionarios.py` afirmava que saldo negativo só na data do pagamento apenas informava; agora exige confirmação (autorizado pelo escopo da FIN-04B). Outro teste (`test_fin03_r2.py`) teve um valor reduzido de 40,00 para 10,00 para não criar saldo negativo intermediário que não era o objeto dele.

## 5. Interface

Só texto: `texto_pior_saldo` (`interface/formatacao.py`) monta "Conta (valor em data)"; os adaptadores de pagamento de fornecedor, de funcionário e de gestão (correções) trocam o aviso "negativo hoje" por "Atenção: o saldo da conta ficará negativo: Caixa (-R$ 20,00 em 10/11/2026). Para registrar, confirme o saldo negativo." quando há ocorrência. Mudar um campo invalida a prévia; sem a marca, o botão de confirmar continua desabilitado. Sem redesenho de telas.

## 6. Testes

`tests/test_fin04b_temporal.py` (25 testes): intermediário só; recusa sem token e com token inválido, sem escrita; replay legítimo e conflito de `operation_id`; prévia obsoleta; pior saldo preexistente maior que a ocorrência nova; zero exato; regra antiga preservada; correção com resultado líquido (melhora com negativo preexistente, nos dois serviços, e com hoje ainda negativo mantendo a confirmação antiga); duas contas; estorno e cancelamento sem ocorrência; helper (deduplicação, datas); transferência depois da extração; adaptadores de interface.

Regressão dirigida (sem suíte completa): 705 passam, 0 puladas, 40,9 s (13 arquivos: FIN-04B, Movimentações e sua interface, pagamentos e estornos de funcionários, FIN-03 e FIN-03-R2 e sua interface, FIN-04, FIN-04-R2, fluxos e formatação), mais 45 passam e 2 puladas (`CDL_ENGINE_ROOT` não definido) em arquivos complementares. A regressão completa será a barreira antes da FIN-05.

## 7. Mutação

`--fin04b`: 23 mutantes; 19 mortos e 4 equivalentes (a entrega original registrou, por erro de contagem, 24 e 20; a lista do harness tem G1 a G8, P1 a P6, Q1 a Q5 e U1 a U4, e a reexecução da R2 confirma 19 mortos). G3 sobreviveu na primeira passada, ganhou o teste da correção de funcionário com resultado líquido melhorado e morreu na reexecução. `--fin04` (51 mutantes, com F18 e F21 a F32 redirecionados ao helper): 51 de 51 mortos. Origem intacta por SHA-256 nas duas.

Equivalentes (justificativa concreta):

- P2 e Q2 (pagamento de fornecedor e de funcionário sem a regra antiga): um pagamento sempre reduz o saldo; se o projetado de hoje é negativo, é também menor que o original, então a ocorrência temporal em hoje já o cobre. A regra antiga fica redundante nestes dois serviços (mantida por prudência).
- P6 e G8 (chave do token sem o menor saldo temporal): o token já amarra revisão e cabeça da auditoria, que mudam com qualquer alteração do livro; a chave adicional não altera nenhum resultado observável.
- Na correção (`gestao_financeira.py`) a regra antiga **não** é redundante: G6 foi morto pelo teste que mantém a confirmação quando o resultado líquido melhora mas hoje ainda fica negativo.

## 8. Desempenho

Medição sintética pontual, 7 repetições, mediana e máximo em ms; preparo do banco, avaliação e geração da prévia separados. Evidências em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-04B\perf_*.csv`. A data efetiva foi posta antes de todos os eventos (pior caso).

| Eventos | Datas distintas | Preparo | Avaliação (1 conta) | Prévia de pagamento | Prévia de transferência (2 contas), HEAD FIN-04 / agora |
|---|---|---|---|---|---|
| 100 | 10 | 42 | 0,2 | 1,1 | 1,6 / 1,6 |
| 100 | 100 | 40 | 0,7 | 1,7 | 2,7 / 2,7 |
| 1000 | 100 | 80 | 4,7 | 12,6 | 19,5 / 19,8 |
| 1000 | 1000 | 104 | 38,7 | 46,1 | 91,2 / 88,3 |
| 5000 | 100 | 169 | 21,0 | 57,8 | 95,3 / 92,0 |
| 5000 | 1000 | 173 | 185,9 | 223,7 | 424,4 / 433,6 |
| 5000 | 5000 | 195 | 1014,3 | 1407,9 | 1992,3 / 2399,1 |

O custo cresce com (datas distintas × eventos): cada data exige um `saldo_real` por livro. Na transferência, as medianas ficaram próximas nos cenários menores, mas no extremo (5000 eventos e 5000 datas) houve aumento observado de cerca de 20% (1992 para 2399 ms); a significância dessa diferença não foi comprovada (7 repetições, uma máquina, sem teste estatístico), e a versão exata medida tem rastreabilidade limitada (árvore de trabalho sem commit; a base foi o `git archive` do HEAD `873756c`). A afirmação anterior de que a diferença era ruído foi retirada (FIN-04B-R2). Para o uso esperado (centenas de datas distintas na janela entre a data efetiva e hoje) a prévia fica abaixo de 100 ms; o caso extremo (5000 datas distintas numa única janela) chega a cerca de 1,4 s no pagamento e 2,4 s na transferência. Causa provável: `saldo_real` percorre os eventos por data. Recomendação: nenhuma otimização preventiva; se o volume real aproximar o extremo, avaliar como reduzir o custo por data (por exemplo, menos chamadas de `saldo_real` por avaliação, ou mudança no domínio, que exigiria autorização por ser protegido). Cada confirmação reavalia (duas avaliações por operação).

## 9. Homologação localizada

Web local isolado, dados sintéticos, Playwright auxiliar; evidências em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-04B\` (`relatorio-run1.json`, `verificacao-banco-run1.txt`, capturas `tela-*.png`). Quatro contas independentes, cada uma negativa só numa data intermediária: A pagamento de fornecedor, B pagamento de funcionário, C correção de pagamento de fornecedor, D transferência. Na prévia, os quatro fluxos nomearam conta, data e valor do pior saldo, e o botão de confirmar ficou desabilitado até a marca explícita; depois dela, cada operação foi gravada. Conferência independente do banco: integridade e chaves estrangeiras ok, cadeia e testemunha ok na reabertura, `validate_ledger` ok, saldos esperados nas datas intermediárias e em hoje, pagamento original preservado e estornado (C), substituto de 55,00 na data da correção, consolidado coerente, revisão +4. Encerramento espontâneo, código 0, sem forçar. Uma só rodada de cenário completa precedida de calibração dos cliques (harness); nenhuma falha do aplicativo.

## 10. Limitações residuais

- A correção retroativa da data continua pendência estrutural (FIN-05); cheques, estorno parcial e exclusão física seguem fora do escopo.
- A ordem dos eventos no mesmo dia não é cronologia: vale o saldo de fim de dia (como `saldo_real`).
- Estorno de pagamento, edição e cancelamento não foram alterados; a prova de que não geram ocorrência é por teste e por argumento (só acrescentam entradas).
- Homologação em um navegador, uma resolução e dados sintéticos; sem oráculo V1; regressão completa não repetida.
- (Corrigido na FIN-04B-R2) O texto interno de confirmação ausente dizia "saldo projetado de hoje negativo" nos serviços de pagamento, mesmo quando o motivo era só o risco histórico.

## 11. FIN-04B-R2: colisão de identificadores projetados

**Reprovação (FIN-04B-R1).** Os pagamentos projetados de `movimentacoes.py` e `pagamentos_funcionarios.py` usavam ids fixos (`...0004` e `...0005`) sem verificar a ausência no Ledger. `calculations.construir_indice` agrega pagamentos por id (`setdefault`); um pagamento existente com o mesmo id corrompia a projeção. Reproduzido antes da correção (`colisao_antes_da_correcao.log`): o saldo projetado de hoje saiu 50,00 em vez de 10,00 (fornecedor) e 60,00 em vez de 20,00 (funcionário), e a confirmação do saldo negativo intermediário não foi exigida.

**Correção.** `id_provisorio(ledger, base)` em `_saldos_temporais.py`: devolve a `base` se ela estiver ausente de `ids_do_livro` (todo id de todas as coleções do Ledger e as referências de pagamento, obrigação e transferência); senão, o primeiro livre de `uuid5(base, "previa:k")`, k = 1, 2, ... Determinístico, válido para `domain.validate_id` e, sem colisão, idêntico ao comportamento anterior. Os tokens não dependem do id; prévia, revalidação e replay não mudam. Mensagem interna da confirmação ausente ou inválida nos dois serviços: "a operacao exige confirmacao explicita devido ao risco de saldo negativo identificado na previa" (o tipo `ConfirmacaoDeSaldoNegativoInvalida` e a tradução da interface não mudaram).

**Demais projeções.** Gestão (correções) e transferências derivam os ids de um `operation_id` fixo da prévia e validam o Ledger projetado com `domain.validate_ledger`. Forçada a colisão (`outras_projecoes.py`), a prévia é recusada com `ValidationError` ("ID duplicado"), sem escrita: falha fechada, sem saldo incorreto. Não é o mesmo defeito e não foi alterado; resta uma indisponibilidade teórica se algum registro real tiver exatamente um desses ids derivados.

**Testes.** `tests/test_fin04b_r2_colisao.py` (6): colisão com o id antes reservado, nos dois serviços (cenário aceito pelo domínio; existente e projetado considerados; saldos oficiais esperados; negativo só intermediário não ocultado; confirmação exigida; recusa sem escrita; originais preservados; id provisório fora da persistência; replay), colisões sucessivas nos dois serviços, estabilidade de prévia e token, e o próprio `id_provisorio`. Antes da correção: 2 de 3 testes de colisão falharam (o de estabilidade não depende do id). Depois: 6 de 6. Regressão dirigida: 769 passam, 0 puladas, 37,1 s (17 arquivos).

**Mutação.** `--fin04br2`: 6 de 6 mortos (R1 e R2 reintroduzem o id fixo em cada serviço; R3 a R6 enfraquecem o helper). O R3, compartilhado, foi conferido sem parar na primeira falha num snapshot isolado: falham os testes dos dois fluxos (`mutante_R3_dois_fluxos.log`). `--fin04b` reexecutado: 19 mortos e os mesmos 4 equivalentes. As equivalências P2, Q2, P6 e G8 tiveram parecer favorável na revisão estática independente, sem reprodução independente da campanha. `--fin04` não foi repetido (transferências inalteradas na R2).

**Rastreabilidade Git.** O relatório da FIN-04B disse que havia 11 arquivos modificados e 1 novo antes da fase. Esse número vem do retrato de `git status` registrado no início da sessão de trabalho que continuou a implementação (a extração do helper e a integração nos serviços já tinham sido feitas antes, na mesma tarefa, numa parte da conversa que não está preservada em detalhe). Não há commit intermediário, então a origem temporal de cada alteração não pode ser reconstruída; o diff inteiro pertence à FIN-04B.

Evidências em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-04B-R2\`. Desempenho não remedido: a correção acrescenta um conjunto de ids por prévia (linear no tamanho do Ledger) e não muda a avaliação temporal.
