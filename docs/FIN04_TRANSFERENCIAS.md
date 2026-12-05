# FIN-04 - Transferências entre contas

Serviço: `src/casa_v2/aplicacao/transferencias.py`. Adaptador sem Flet: `src/casa_v2/interface/transferencias.py`. Tela: `src/casa_v2/tela_transferencias.py`, sub-aba "Transferências" de Movimentações (sem nova seção principal). Sem mudança de esquema, de `domain.py`, `calculations.py` ou `esquema.py`: a transferência e o estorno de transferência já existiam no domínio e nas tabelas (append-only).

## 1. Matriz das operações

| Operação | Estado | Observação |
|---|---|---|
| Registrar transferência (origem, destino, valor, data, observação) | Implementada | Prévia obrigatória e confirmação |
| Consultar (lista, mais recente primeiro; paginada de 50 em 50) | Implementada | Somente leitura; todas as transferências ficam acessíveis pelas páginas e continuam no extrato das contas |
| Detalhes | Implementada | Sem formulário, sem gravação |
| Estornar (integral) | Implementada | Registro novo (`EstornoTransferencia`); o original permanece |
| Corrigir (estorno + nova transferência, mesma data, uma transação) | Implementada | Até quatro contas envolvidas |
| Estorno duplicado | Bloqueada | "transferencia ja estornada" |
| Corrigir a data para trás (retificação retroativa) | Bloqueada | Pendência estrutural (FIN-05); nenhum botão a oferece |
| Estorno parcial, tarifas, agendamento, cheque, exclusão física | Fora do escopo | Não existem |

## 2. Regras financeiras

- Uma transferência tira da conta de origem e põe na de destino o mesmo valor, a partir da sua data. Não é receita, despesa, obrigação nem pagamento: o saldo consolidado não muda em nenhuma data (conferido por teste em todas as datas).
- Validação: contas existentes, **ativas** e distintas; valor positivo em centavos inteiros (limites e precisão do contrato monetário); data real, nunca futura, nunca anterior à abertura de **qualquer das duas** contas.
- Estorno: data entre a da transferência e hoje; contas inativadas depois **não** impedem a reversão; um único estorno por transferência.
- Correção: estorno da original e nova transferência na **mesma data**; recusa "sem alteração" se nada mudou; a nova guarda `corrige_id` da original.
- Saldo negativo: exige confirmação explícita quando QUALQUER conta afetada fica negativa, em QUALQUER data entre a data efetiva e hoje (inclusive no meio, ainda que recomposta depois), por causa da operação. Saldo negativo criado ou agravado conta; negativo preexistente e inalterado, melhorado ou recomposto não exige confirmação. No estorno avalia-se a conta que recebeu o dinheiro originalmente. Os saldos vêm sempre de `saldo_real` do domínio.
- Em todas as telas e prévias consta que o sistema **não executa transferência bancária real**.

## 3. Semântica temporal

Igual à da FIN-03. O estorno e a correção valem a partir da data informada; entre a data da transferência e a do estorno o extrato continua mostrando a transferência. A prévia mostra, para cada conta afetada, o saldo hoje e, se a data efetiva difere de hoje, o saldo nela, antes e depois. Desde a R2 os saldos intermediários SÃO avaliados (seção 3.1). A correção exige contas novas ativas.

### 3.1 Saldo negativo intermediário (FIN-04-R2)

`_contas_afetadas` avalia, por conta, a data efetiva, hoje e toda data de evento entre as duas (entradas, pagamentos e seus estornos, transferências e seus estornos, eventos de cheque que já existam), nos livros original e projetado, sempre com `calculations.saldo_real` (com índice) e sem fórmula paralela. O saldo só muda em datas de evento, por isso não se percorre o calendário. Contas e datas são deduplicadas (até quatro contas; contas coincidentes entre a transferência original e a substituta aparecem uma vez). Ocorrência = saldo projetado negativo e menor que o original na mesma data. A prévia traz, por conta, a pior ocorrência (data, saldo original, saldo projetado) e quantas datas ficam negativas, e o aviso nomeia conta, valor e data; nenhuma ocorrência que exija confirmação fica oculta, porque o resumo é a pior por conta e o menor saldo amarra o token. O token continua vinculado ao pedido, ao dia, ao menor saldo negativo, à revisão e à cabeça. Ordem de eventos do mesmo dia não é cronologia: o saldo de um dia é o do fim do dia. O custo cresce com (datas de evento no intervalo) x (tamanho do livro); o intervalo é da data efetiva até hoje.

## 4. Prévia e confirmação (reuso da FIN-03-R2)

Sem infraestrutura nova de confirmação. `PreviaTransferencia` carrega: tipo, pedido canônico imutável (`MappingProxyType`, só `str` e `int`), referência (dia), revisão, cabeça da auditoria, valores, saldos de todas as contas afetadas, `selo` do pedido e, quando há saldo negativo, token de confirmação amarrado ao pedido, ao dia, ao menor saldo, à revisão e à cabeça. `confirmar` revalida o pedido como se chegasse agora, recusa selo diferente ("previa: pedido diferente do apresentado"), recusa dia, revisão ou cabeça diferentes (prévia obsoleta) e valida o token dentro da transação. A repetição legítima do mesmo `operation_id` com o mesmo pedido devolve o resultado original sem gravar de novo; o mesmo `operation_id` com pedido diferente é conflito.

## 5. Persistência, atomicidade e auditoria

Toda gravação passa por `RepositorioSqlite.executar` (um `BEGIN IMMEDIATE`, `validate_ledger` antes do COMMIT, replay por `operation_id` + `request_hash`, cadeia de auditoria e testemunha). Os tipos `registrar_transferencia`, `estornar_transferencia` e `corrigir_transferencia` estão em `TIPOS_FINANCEIROS` (ficam bloqueados durante a pendência de história). A correção é uma única chamada: falha antes do COMMIT não deixa nada; falha depois do COMMIT é reconciliada por replay.

## 6. Interface

Sub-aba "Transferências" em Movimentações: botão "Nova transferência", lista com ações por estado (Detalhes sempre; Estornar e Corrigir só em transferência efetiva; estornada só consulta), painel de ação único recolhido até ser pedido, prévia com aviso de saldo negativo e caixa "Confirmo o saldo negativo". Editar qualquer campo invalida a prévia. Depois de gravar, a lista, o Início e as pendências são relidos do banco. Mensagens de recusa traduzidas em `interface/mensagens.py`.

## 7. Efeitos em consultas

Extratos de origem e destino mostram transferência enviada/recebida e estorno; cada extrato fecha com o `saldo_real`. Saldo real e operacional e Início refletem o movimento; a posição consolidada não muda. Pendências, pagamentos, entradas e histórico de pagamentos não são inflados (não há receita nem despesa).

## 8. Testes

`tests/test_fin04_r2_temporal.py` (14 testes do saldo intermediário: cenário obrigatório da revisão, estorno, correção de quatro contas, não exige confirmação em negativo preexistente, melhorado ou recomposto, token, replay, consolidado, fontes de datas incluindo cheque), `tests/test_fin04_transferencias.py` (serviço: regras, saldos, 4 contas, prévia adulterada, replay, atomicidade, auditoria, testemunha, pendência de história, extratos, posição) e `tests/test_fin04_interface.py` (sub-aba, fluxos de registro, recusas, saldo negativo, estorno, correção, detalhes, limite da lista, painel isolado). Total: 87 testes na entrega original, mais 14 (R2 temporal), 3 de paginação e 1 de prévia intermediária na interface. Dirigido da R2: 699 aprovados, nenhum pulado. Dois testes antigos que fixavam a lista exata de sub-abas (`test_d5_acabamento.py`, `test_movimentacoes_interface.py`) foram atualizados para incluir a nova aba. Conjunto dirigido (FIN-02, FIN-03, formatação, D4, D5, E2.1, C2, navegação, pendência de história, isolamento da mutação): 654 aprovados, nenhum pulado. Regressão completa não executada nesta etapa.

## 9. Mutação (`--fin04`)

38 mutantes: 20 financeiros (F), 9 estruturais (E) e 9 de apresentação (A). Primeira passada: 34 mortos, 4 sobreviventes (F8 abertura da origem ignorada; F17 saldo negativo só na data efetiva; E8 estorno fora de `TIPOS_FINANCEIROS`; A9 lista não relida depois de gravar). Cada um virou teste novo (origem com abertura posterior; saldo negativo só hoje; classificação dos tipos; painel isolado) e os quatro foram reexecutados: mortos. Estado final: 38 de 38, no snapshot isolado, origem intacta por SHA-256. Diretamente afetados e reexecutados: `--fin03` 22 de 22 e `--fin03r2` 14 de 14. Não há mutante que isole a atomicidade da correção por separação em duas transações; ela é garantida por haver uma só chamada a `executar` e provada pelos testes de falha antes e depois do COMMIT.

Campanha `--fin04` após a R2: 51 mutantes (a entrega original tinha 38; a R2 trocou os que dependiam do código antigo e acrescentou os da varredura temporal e da paginação), 51 de 51 mortos, original intacto. Na primeira passada da R2 sobreviveu o F31 (saldo exatamente zero tratado como negativo), que virou teste e morreu. O mutante "data efetiva fora da avaliação" foi retirado por ser equivalente: a data efetiva sempre é data de evento do livro projetado. Uma execução intermediária foi invalidada pelo harness ("original ALTERADO") porque `docs/` foi editado durante a campanha; ela foi refeita sem tocar em nada, e o resultado válido é o da refeita.

## 10. Homologação localizada

Web local isolado, dados sintéticos (Caixa Lab 1.000,00; Banco Lab 5.000,00), Playwright auxiliar. Roteiro executado (9 etapas, todas aprovadas): abrir a sub-aba; registrar Banco para Caixa de 700,00 com prévia; confirmar; Início (consolidado R$ 6.000,00, Caixa 1.700,00, Banco 4.300,00); estorno com data futura recusado; correção para 6.000,00 exigindo confirmação do saldo negativo (Confirmar desabilitado até marcar; não confirmada); correção para 900,00 (4.100,00 e 1.900,00); estorno da corrigida (volta a 5.000,00 e 1.000,00; estornada sem ações); encerramento pelo menu (código 0, sem forçar, mutex liberado). Verificação independente do banco: `integrity_check` ok, sem violação de chave estrangeira, cadeia e testemunha conferidas na abertura, revisão 4 para 7, duas transferências (700,00 e 900,00) preservadas e estornadas, nenhuma entrada, pagamento ou obrigação. Evidências: `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-04\` (capturas, relatório, esperado e verificação do banco; sem tokens ou cookies). A única requisição externa registrada é um recurso de animação do Flet, bloqueado pelo harness e sem efeito na tela.

### 10.1 Homologação da R2 (janela real)

Web local isolado, dados sintéticos: Caixa Lab 100,00, Banco Lab 500,00, Reserva Lab 10,00 (cenário intermediário com eventos em hoje-8 e hoje-6) e 105 transferências antigas entre Fundo A e Fundo B, 107 no total. Nove etapas aprovadas, encerramento pelo menu com código 0, sem forçar e com o mutex liberado:

- A lista abre paginada ("107 transferência(s)", Página 1 de 3, Exibindo 1-50 de 107).
- Registro retroativo Caixa para Banco de 80,00 em hoje-10: a prévia mostra "Pior saldo negativo, Caixa Lab: de R$ 60,00 para -R$ 20,00" na data do meio, o aviso nomeia conta, valor e data, e Confirmar fica desabilitado até marcar "Confirmo o saldo negativo". Depois da confirmação legítima a transferência persiste (108).
- Última página (101-108 de 108) acessada por "Próxima". Pela última página, a mais antiga (lote 000) foi estornada e a seguinte (lote 001) foi corrigida de 1,00 para 2,00, ambas com prévia e confirmação; a estornada ficou só com Detalhes; a lista foi a 109 transferências.
- Banco conferido de forma independente: `integrity_check` ok, sem violação de chave estrangeira, cadeia e testemunha conferidas na abertura, revisão 113 para 116, saldos finais iguais aos esperados (Caixa Lab 10,00 hoje e -20,00 em hoje-8; Banco Lab 580,00; consolidado igual ao inicial, inclusive no meio), 109 transferências e 2 estornos, originais preservados, nenhuma entrada, pagamento ou obrigação. Auditoria: registro, estorno e correção, nessa ordem.
- Evidências em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-04-R2\` (seis capturas, relatório, esperado e verificação do banco; sem tokens ou cookies). A única requisição externa é o recurso de animação do Flet, bloqueado pelo harness.

Limites: as linhas estornada e substituta ficam abaixo da dobra e foram provadas pelo texto da página e pelo banco, não por pixels; o bloco "Preparar a operação" aparece na captura porque a semente não inicializou os meios de pagamento; uma máquina, um monitor, 96 DPI; dropdowns por clique de ponteiro.

Limites: uma máquina, um monitor, 96 DPI; dropdowns do Flet web acionados por clique de ponteiro; extratos das contas não foram abertos na janela (cobertos por testes do serviço); a janela só foi exercida na data de hoje.

## 11. Limitações e pendências estruturais para a FIN-05

- Correção retroativa da data (retificação do passado), com reescrita ou ressalva do extrato intermediário.
- Correção para contas hoje inativas (exige reativar antes).
- Lista da tela paginada de 50 em 50 (R2), sem filtros (por conta ou período).
- Estorno parcial, tarifas, agendamento e cheques.
- (Histórico, FIN-04-R2) Mesma lacuna temporal na FIN-03 e na M2, não corrigida na FIN-04. **Corrigida na FIN-04B** nos pagamentos de fornecedor e de funcionário e nas correções de pagamento (ver `docs/FIN04B_CONSISTENCIA_TEMPORAL.md`); as referências de linha abaixo descrevem o estado anterior (ver `docs/FIN03_PAGAMENTOS_OBRIGACOES.md` e o relatório da R2): a confirmação de saldo negativo olha só o saldo projetado de HOJE (`movimentacoes.py:132` e `:158-161`, `gestao_financeira.py:94`, `pagamentos_funcionarios.py:98-99`), e o saldo na data efetiva é só informativo.
- Pequeno espaço vazio sob o título do painel "Nova transferência" (cosmético).
