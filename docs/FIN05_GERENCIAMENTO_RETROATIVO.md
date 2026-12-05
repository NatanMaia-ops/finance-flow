# FIN-05: gerenciamento financeiro retroativo (FIN-05B)

Branch `feature/fin-01-gerenciamento-financeiro`, sobre o HEAD `cd67d0f`; sem commit nem push. Só dados sintéticos. Arquivos
protegidos (`domain.py`, `calculations.py`, `esquema.py`, `docs/ESQUEMA.md`) intocados; esquema SQLite na versão 1.

## 1. Decisões de negócio aprovadas pelo responsável (D01 a D10)

| Decisão | Conteúdo | Onde vale |
|---|---|---|
| D01 | Permitir anulação retroativa de lançamentos incorretos na data original | FIN-05B (pagamentos e transferências); entradas na FIN-06B |
| D02 | Permitir alterações auditadas nos totais de períodos históricos | FIN-05B |
| D03 | Permitir correção de data e valor, inclusive de pagamentos de funcionários | FIN-05B (funcionário: só data igual ou posterior); data anterior na FIN-06B |
| D04 | Exclusão cadastral híbrida: definitiva quando segura, lógica quando houver histórico | FIN-06B (não implementada aqui nem na FIN-05C) |
| D05 | Bloquear exclusão de contas com saldo diferente de zero ou dependências impeditivas | FIN-06B (não implementada aqui nem na FIN-05C) |
| D06 | Exigir motivo e preservar a relação entre original e substituto | FIN-05B (motivo obrigatório; `corrige_id`; contrato de vínculos) |
| D07 | Sem prazo arbitrário para retificação; respeitar corte, abertura, origem e demais invariantes | FIN-05B |
| D08 | Concentrar mudanças nos arquivos protegidos na FIN-06 | FIN-05B não toca protegidos; mudança estrutural na FIN-06A |
| D09 | Migração controlada, backup verificável e downgrade assistido, sem descarte silencioso | FIN-06A (homologação estrutural na FIN-06C) |
| D10 | Escopo enxuto: sem cheques, permissões multiusuário ou infraestrutura desnecessária | todas |

A aprovação não autoriza antecipar a FIN-06 (FIN-06A, FIN-06B e FIN-06C; roteiro na seção 9).

## 2. Semântica

- **Estorno** (existente, FIN-03/FIN-04/B3): reversão de uma operação efetivada, na data em que a reversão ocorreu (entre a data
  do registro e hoje). Entre as duas datas o saldo continua mostrando o registro. Inalterado.
- **Anulação** (novo): neutralização de um lançamento incorreto por estorno integral **na data do próprio registro**. A data é
  determinada pelo serviço a partir do Ledger; o pedido não tem campo de data e a confirmação recusa um pedido com chave a mais
  (`previa: pedido invalido`). O efeito some em todas as datas; relatórios de períodos passados mudam (D02). O registro e o
  estorno continuam no Ledger.
- **Retificação** (novo): anulação do original na sua data + registro substituto (com `corrige_id` = original) na data
  corrigida, numa única chamada de `executar`. A data corrigida pode ser anterior, igual ou posterior à original (funcionário:
  igual ou posterior). Só a data mudar já é retificação; nenhum campo mudar é recusado (`retificacao: sem alteracao`).
- **Correção** (existente, FIN-03/FIN-04): estorno e substituto na mesma data, a do pedido. Inalterada.

A data financeira (do registro, do estorno, do substituto) não se confunde com a data de registro da operação na auditoria
(`criado_em`, relógio do repositório).

Nenhum UPDATE ou DELETE em registro imutável: tudo é acréscimo (`Estorno`, `EstornoTransferencia`, `Pagamento`, `Transferencia`,
`Obrigacao` técnica e `Operacao` do funcionário).

## 3. Contratos

`ServicoGestaoFinanceira` (`src/casa_v2/aplicacao/gestao_financeira.py`), confirmados por `confirmar(operation_id, previa,
confirmacao)`:

| Prévia | Tipo (auditoria) | Pedido |
|---|---|---|
| `previa_anulacao_pagamento_fornecedor(pagamento_id, motivo)` | `anular_pagamento_fornecedor` | sem data |
| `previa_retificacao_pagamento_fornecedor(pagamento_id, data, motivo, conta_id, meio_id, valor_centavos, observacao)` | `retificar_pagamento_fornecedor` | data corrigida |
| `previa_anulacao_pagamento_funcionario(funcionario_id, pagamento_id, motivo)` | `anular_pagamento_funcionario` | sem data |
| `previa_retificacao_pagamento_funcionario(funcionario_id, pagamento_id, data, motivo, conta_id, meio_id, categoria_id, valor_centavos, observacao)` | `retificar_pagamento_funcionario` | data igual ou posterior |

`ServicoTransferencias` (`src/casa_v2/aplicacao/transferencias.py`): `previa_anulacao(transferencia_id, motivo)`
(`anular_transferencia`) e `previa_retificacao(transferencia_id, data, motivo, conta_origem_id, conta_destino_id,
valor_centavos, observacao)` (`retificar_transferencia`).

`PreviaGestao` e `PreviaTransferencia` ganharam `datas` (somente leitura): `original`, `anulacao` e, na retificação,
`substituto`. `PreviaTransferencia.data_efetiva` da anulação é a data original. O resultado (`dados`) da retificação traz
`data_original`. Os tipos novos estão em `repositorio.TIPOS_FINANCEIROS`.

Consulta (contrato para a FIN-05C): `ServicoVinculosFinanceiros(repo).consultar_neutralizacoes()` e `por_registro()`
(`src/casa_v2/aplicacao/vinculos_financeiros.py`) devolvem, para cada estorno de pagamento e de transferência, a natureza
(`estorno`, `anulacao`, `retificacao`, `correcao`, `cancelamento_obrigacao` ou `indeterminada`), o tipo e o `operation_id` da
operação, as datas do original, da neutralização e do substituto, valor, motivo e o substituto. A natureza vem do tipo da
operação registrada, lida com `RepositorioSqlite.carregar_com_procedencia` no mesmo instantâneo do Ledger, com a cadeia de
auditoria recalculada e correspondência bidirecional exata (seção 11). **Não** é inferida pela coincidência de datas (um estorno
real pode cair no dia do registro). Só é `indeterminada` o estorno inserido por operação que não é de neutralização (semeado) e
que nenhuma neutralização reivindica; divergência entre auditoria e operações, ou operação que aponta para registro ausente,
alheio ou incoerente, é erro (falha fechado). Sem mudança de esquema, de formato da auditoria ou da testemunha.

Integridade da prévia (FIN-05B-R2): `valores` e `datas` são `MappingProxyType` com cópia própria; `contas`, `mudancas`,
`avisos` e `ocorrencias` são tuplas próprias. A confirmação não confia nisso: dentro da transação reconstrói a prévia a partir do
efeito recalculado, pela mesma função que a gerou (`_montar_previa`), e compara a forma canônica estrita de **todos** os campos
(`_previa_canonica.forma_canonica`) com a da prévia recebida; diferença é `previa: conteudo diferente do apresentado`, sem
gravar. Detalhes na seção 11.

## 4. Regras temporais

- Nenhuma data futura; nenhuma anterior à abertura das contas envolvidas (que respeita o corte), à origem da obrigação ou à do
  pagamento/transferência para o estorno. Sem prazo máximo (D07).
- Excedente da obrigação em qualquer data histórica (outros pagamentos e estornos) continua recusado pelo domínio
  (`pagamento: excedente em data historica`), sem gravação.
- **Janela de avaliação de saldo negativo** (`_saldos_temporais.avaliar_contas`, parâmetro `datas_afetadas`): começa em
  `min(data_original, data_anulacao, data_substituto)` (`inicio_da_janela`) e vai até hoje, com toda data de evento das contas
  nos livros original e projetado (a operação inteira, nunca as partes), sempre por `calculations.saldo_real`. Política
  preservada: conta só negativo criado ou agravado; preexistente inalterado, melhorado ou recomposto não exige; a regra do saldo
  de hoje negativo dos pagamentos continua valendo (OU). Para uma conta aberta depois do início da janela (só participa de um
  dos lados), a avaliação começa na abertura.
- Bloqueador da FIN-05A-R1 resolvido: retificar uma transferência para data posterior tira o crédito do destino desde a data
  original. Cenário obrigatório (destino 100,00; recebe 500,00 em 10/11; paga 300,00 em 15/11; retifica para 20/11): saldo final
  300,00, -200,00 em 15/11, prévia indica conta, data e valor, confirmação explícita obrigatória, sem ela nada é gravado
  (`tests/test_fin05b_transferencias.py`). O teste prova também que a janela iniciada na data substituta escondia o negativo.
- Para pagamentos (fornecedor e funcionário) `datas_afetadas` não muda o resultado: movido para frente, o pagamento só devolve
  dinheiro entre as duas datas; para trás, a janela já começa na data substituta. Fica por segurança e coerência; por isso esse
  mutante não entra na campanha (equivalente).
- Anulação de pagamento só devolve dinheiro: não exige confirmação. Anulação de transferência pode deixar o destino negativo
  desde a data original e passa pela avaliação temporal.

## 5. Funcionários (limitação temporária, pendência obrigatória da FIN-06B)

O domínio exige que o estorno do pagamento corrigido tenha data não posterior à do substituto
(`domain._validar_operacoes_funcionarios`). Por isso: anulação permitida (inclusive com funcionário inativo, regra E5); substituto
na mesma data ou posterior permitido (substituto exige funcionário, conta, meio e categoria ativos, como o pagamento comum);
**substituto em data anterior recusado** com `retificacao funcionario: data anterior ao pagamento original ainda nao e suportada`.
Nada contorna a invariante. A `Operacao` do substituto usa o tipo `correcao_pagamento_funcionario` (o único que o domínio aceita
com `corrige_id`); a distinção fica no tipo da operação registrada e no hash do pedido.

## 6. Cadeias

Cada operação mira um registro ainda não estornado; o estorno duplicado é recusado pelo serviço e pelo domínio. Cadeias mistas
(retificação, correção FIN-03, retificação, anulação) preservam todos os registros e os `corrige_id`; testado A -> B -> C -> D.

## 7. Cancelamento de obrigação

Sem mudança de código: o cancelamento já aceitava qualquer data entre a origem e hoje, não anterior a pagamento ou estorno da
obrigação, estornando os pagamentos ativos na data do cancelamento (nunca antes do próprio pagamento). Mantidos os bloqueios de
`pago_antes_corte`, obrigação técnica de funcionário e cheque. Testes do cancelamento na data de origem e com pagamentos.

## 8. Relatórios

Sem mudança em `calculations.py`. Saldo real, consolidado, extrato e pendências refletem a neutralização desde a data original.
Despesas por período (`pago_no_periodo`) subtraem o estorno pela data do estorno: a anulação zera o período do original e a
retificação move a saída para o período do substituto. Compras originadas não mudam com a anulação de pagamento. Os eventos
brutos (registro e estorno) continuam no histórico e no extrato. Receitas por período não são afetadas (entradas fora do escopo).

## 9. Pendências (roteiro corrigido na FIN-05B-R2)

- **FIN-05C**: só interface das anulações, retificações e vínculos (telas de anulação e retificação, apresentação dos vínculos com
  `ServicoVinculosFinanceiros`, rótulo "anulado") e a homologação visual dessa interface. **Não** inclui exclusão cadastral.
  Implementada (sem commit, aguardando revisão independente; seção 12).
- **FIN-06A**: migração estrutural v1 -> v2 (arquivos protegidos, `esquema` v2, digest versionado: o campo novo do Ledger muda
  `digest_ledger` mesmo vazio), backup verificável, listagem e restauração de backups v1 (`_inspecionar` exige a mesma versão),
  migração do candidato antes da troca, downgrade assistido (a 1.0.2 recusa banco v2), testemunha fora da transação.
- **FIN-06B**: exclusões cadastrais (D04, D05), estorno e retificação de entradas (exige `calculations.saldo_real`/
  `entrou_no_periodo`, `domain` e o esquema da FIN-06A), configurações financeiras e retificação de pagamento de funcionário para
  data anterior.
- **FIN-06C**: homologação estrutural (migração, compatibilidade de backups, atualização e downgrade).

## 10. Testes, mutação e evidências

Baseline pré-FIN-05 (GATE-PRE-FIN05, sobre `cd67d0f`, suíte completa): 2344 coletados, 2340 aprovados e 4 pulados (oráculo
V1, `CDL_ENGINE_ROOT` não definido). **Não** foi repetida nesta etapa.

Testes dirigidos desta etapa (40 arquivos: os dois novos e os que dependem dos módulos alterados; lista em
`arquivos_dirigidos.txt`): **1650 aprovados e 2 pulados** (oráculo), saída 0. Novos: `tests/test_fin05b_pagamentos.py` (53) e
`tests/test_fin05b_transferencias.py` (34), 87 no total; os outros 1563 já existiam e passam sem mudança.

Mutação (harness isolado, original intacto em todas as execuções):

- `--fin05b`: 20 mutantes, **20 mortos** (19 na primeira passada; V20, vínculo com substituto incoerente, sobreviveu, virou
  teste e morreu na reexecução isolada).
- Mutantes antigos cujo trecho mudou com o código compartilhado (trechos atualizados em `tests/medidas/mutacao.py`, mesma
  intenção): `--fin03` I5, `--fin04` F15, F21 e F32 mortos; `--fin04b` G1 a G7 mortos e G8 sobrevivente, que já era um dos 4
  equivalentes justificados da FIN-04B (seção correspondente de `docs/FIN04B_CONSISTENCIA_TEMPORAL.md`).
- Equivalente não incluído: retirar `datas_afetadas` dos pagamentos (seção 4).
- Trechos já desatualizados no HEAD `cd67d0f`, fora do escopo e não corrigidos: `--b2` M5 e M24, `--c2-ajustes` A12, `--d4`
  D4_5, D4_6 e D4_13, `--d5` D5_7, `--m1` M1_7.

`scripts/validar.py --modo integridade`: PASS. `scripts/diagnostico.py --falhar-violacoes`: zero violações do domínio; o ciclo
de 9 módulos da interface não mudou (dívida da UX-01). Hashes de `domain.py` e `calculations.py` iguais aos PINOS; protegidos
sem diferença contra o HEAD.

Não executados: regressão completa, oráculo V1, homologação visual (FIN-05C), desempenho com volume.

Evidências: `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-05B\execucao-01\`.

## 11. FIN-05B-R2: correção dos bloqueadores da revisão independente

**B1, integridade do conteúdo da prévia.** Antes, o selo cobria só tipo e pedido: `valores` era `dict` mutável e `datas`,
`contas`, `ocorrencias`, `avisos`, `mudancas`, `n_estornos`, `data_efetiva` e a necessidade de confirmação podiam ser trocados por
`dataclasses.replace`; a confirmação executava um pedido cujo resumo apresentado divergia do efeito. Reproduzido antes da correção
(27 testes falhando). Correção, sem criptografia nova:

- as prévias são montadas por uma única função (`_montar_previa`, em `ServicoGestaoFinanceira` e `ServicoTransferencias`), com
  `valores` e `datas` em `MappingProxyType` de cópia própria e tuplas próprias; duas prévias não compartilham estruturas;
- na confirmação, dentro da transação (depois da conferência de revisão, cabeça e dia), o efeito é recalculado e a prévia esperada
  é reconstruída pela mesma função; a forma canônica estrita (`src/casa_v2/aplicacao/_previa_canonica.py`) de **todos** os campos
  da dataclass tem de ser igual à da prévia recebida, senão `previa: conteudo diferente do apresentado`, sem gravar. A comparação
  vem antes da conferência do token, que continua igual;
- a forma canônica só aceita tipos exatos (None, bool, int, str, date, tuple, list, dict, MappingProxyType com chaves str,
  `ContaAfetada`); subclasses e mapas de outros tipos são `previa: conteudo invalido`, mesmo com conteúdo igual (um objeto pode
  mostrar uma coisa e entregar outra). Não se confia só na imutabilidade superficial.

Campos protegidos: `tipo`, `pedido`, `referencia`, `revisao`, `cabeca`, `valores`, `contas`, `mudancas`, `n_estornos`,
`exige_confirmacao`, `motivo_confirmacao`, `token_confirmacao`, `avisos`, `selo`, `ocorrencias`, `datas` (gestão) e `tipo`,
`pedido`, `referencia`, `revisao`, `cabeca`, `data_efetiva`, `valores`, `contas`, `exige_confirmacao`, `motivo_confirmacao`,
`token_confirmacao`, `selo`, `datas` (transferências). Vale para todas as operações dos dois serviços, inclusive as anteriores à
FIN-05B. Replay: `RepositorioSqlite.executar` devolve o resultado guardado antes de chamar `transformar`, portanto o estado
posterior à operação não invalida o replay legítimo (inclusive depois de falha posterior ao COMMIT); nenhum caminho novo de replay
foi criado. Prévia obsoleta continua recusada pela revisão e cabeça; conflito de `operation_id` e confirmação de saldo negativo,
inalterados.

**B2, correspondência bidirecional.** Antes, `carregar_com_operacoes` só conferia "operação dos tipos consultados tem elo": um
tipo trocado em `operacao_registrada`, ou a linha apagada, escondia a operação e o estorno virava `indeterminada`. Reproduzido
num banco sintético temporário, derrubando as travas só nele (`DROP TRIGGER op_reg_sem_update`/`op_reg_sem_delete` no próprio
teste; nenhum código de produção altera triggers): 8 testes falhando e a observação `anulacao` -> `indeterminada`. Correção
(`RepositorioSqlite.carregar_com_procedencia`; `carregar_com_operacoes` delega a ele), tudo no mesmo instantâneo do Ledger:

- todas as linhas de `auditoria` e de `operacao_registrada`, sem filtro por tipo; cada operação tem exatamente um elo com os
  mesmos operation_id, tipo, request_hash e revisão; cada elo com operation_id tem exatamente uma operação; elo sem operation_id
  só `criacao` ou `restauracao`; duplicado ou divergente é `CadeiaInvalida`;
- procedência: o `detalhe["inseridos"]` de cada elo (formato existente desde o início da V2, inalterado), acumulado na ordem da
  cadeia, diz qual operação inseriu cada estorno; detalhe ilegível ou soma diferente do número de linhas do Ledger é
  `CadeiaInvalida`;
- em `ServicoVinculosFinanceiros`, estorno inserido por operação de neutralização tem de ser reivindicado por ela; estorno inserido
  por operação de outro tipo (semente, legado) não pode ser reivindicado por nenhuma neutralização e só então é `indeterminada`;
  o resto é `vinculos: operacao registrada incoerente com o Ledger`. Consulta continua em lote (uma leitura).

Sem mudança de esquema, de formato da auditoria ou da testemunha; protegidos intactos.

**Testes.** Novos: `tests/test_fin05b_r2_gestao.py` (22), `tests/test_fin05b_r2_transferencias.py` (13) e
`tests/test_fin05b_r2_vinculos.py` (20). Dois testes de `tests/test_fin05b_pagamentos.py` que substituíam a leitura por
monkeypatch passaram a substituir `carregar_com_procedencia` (mesma intenção, mesmo número de testes). Regressão dirigida (45
arquivos: os 40 da FIN-05B, os 3 novos e mais 2 de recuperação, `test_recuperacao_limites.py` e `test_restauracao_identidade.py`):
**1752 aprovados e 2 pulados** (oráculo), saída 0; conta: 1650 + 55 + 47.

**Mutação** (harness isolado, original intacto): `--fin05br2` 16 mutantes, **16 mortos** (W7, W11, W13, W14 e W15 sobreviveram
na primeira passada; W11 e W13 por defeito do teste, cuja revisão forjada já divergia; W7, W14 e W15 por cenário ausente; todos
viraram testes e morreram na reexecução). Mutantes antigos diretamente afetados, reexecutados: `--fin03` I7 e I15, `--fin04` E1
e E4, `--fin04b` G7, `--fin05b` V15, V17, V19 (trecho atualizado para a nova conferência) e V20 mortos; **V18 sobreviveu** e
fica como equivalente por redundância: uma operação que aponta para estorno inexistente ou de outra espécie deixa sem
reivindicação o estorno que ela mesma inseriu, e a procedência recusa (`incoerente`); a guarda continua no código como defesa em
profundidade.

Integridade: `scripts/validar.py --modo integridade` PASS; `scripts/diagnostico.py`: zero violações do domínio, ciclo de 9 módulos
da interface inalterado; `git diff --check` limpo; hashes protegidos iguais aos da FIN-05B. Não executados: regressão completa,
oráculo V1, homologação visual, benchmark. Fora do escopo, só registrados: trechos de mutação antigos desatualizados (seção 10),
ciclo de importação da interface e desempenho da consulta de vínculos com volume. Evidências:
`C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-05B-R2\`.

## 12. FIN-05C: integração e homologação da interface (sem commit, aguardando revisão independente)

Só adaptadores e telas; nenhum serviço, regra financeira, esquema ou arquivo protegido mudou. A FIN-05 **não** está concluída:
depende da revisão independente e do commit.

**Onde.** Pagamentos: ações na lista do Histórico de Movimentações (`tela_financeiro.py`, `_renderizar_item_historico`); o
pagamento de funcionário que aparece ali é aberto no modo de funcionário (`interface/gestao.py`, `DO_FUNCIONARIO`; `tela_gestao.py`,
`abrir_pagamento`). Transferências: sub-aba Transferências (`tela_transferencias.py`). Nenhuma área nova.

**Ações por estado.** Pagamento efetivo sem cheque: Estornar, Corrigir, Anular e Retificar. Transferência efetiva: Detalhes,
Estornar, Corrigir, Anular e Retificar. Registro neutralizado (estornado, anulado, retificado, corrigido): nenhuma ação de
neutralização; continua visível com situação e detalhe (transferência: Detalhes, com "Motivo da neutralização" e "Vínculo").
Substituto: é um registro efetivo e recebe as mesmas ações. Cheque (qualquer estado) segue sem ações. Falha de leitura ou vínculo
incoerente: cartão de erro, lista vazia (nada enganoso à vista).

**Formulários.** Anulação: só motivo (obrigatório); a data não é pedida, é a do registro, definida pelo serviço e mostrada na
prévia ("Data da anulação (definida pelo sistema)"). Retificação: data corrigida (pré-preenchida com a original), valor, conta, meio
e, para funcionário, categoria; motivo obrigatório. Funcionário: a ajuda avisa que a data corrigida não pode ser anterior à
original; a recusa do serviço vira a mensagem "Para pagamento de funcionário, a data corrigida não pode ser anterior à data original
nesta versão." (`interface/mensagens.py`). Os textos dizem que nada é apagado e que não é devolução bancária nem operação bancária
real.

**Distinção.** Situação e detalhe vêm da natureza devolvida por `ServicoVinculosFinanceiros` (nunca de datas): Estornado, Anulado,
Retificado, Corrigido, "Estornado (obrigação cancelada)"; transferência "Anulada desde a data original (d)", "Retificada (deixou de
valer desde d)", "Estornada por correção em d", "Estornada em d". Substituto: "Substitui o pagamento de d (retificação|correção)";
transferência "Retifica/Corrige a transferência de d" e "Retificada/Corrigida pela transferência de d". `indeterminada` mantém
exatamente o texto anterior ("Estornado em d: motivo"), sem natureza inventada.

**Consulta em lote.** Uma chamada a `por_registro()` por carregamento do histórico (`AdaptadorConsultasFinanceiras.consultar_historico`)
e uma por carregamento da lista de transferências (`linhas_de_transferencias`); nunca por linha. As duas leituras (vínculos e
consulta) não são do mesmo instantâneo: se discordarem sobre o que está neutralizado (ou a data), lê de novo uma vez e, persistindo,
recusa com "Os dados mudaram durante a consulta. Atualize a tela." Troca de página reaproveita os dados já lidos (chave de revisão
existente, sem cache persistente). Depois de uma operação: 2 chamadas (histórico e transferências), medido em teste.

**Prévia e confirmação.** Os fluxos usam as prévias oficiais (`previa_anulacao_*`, `previa_retificacao_*`), sem recálculo:
datas original, da anulação e corrigida, valores antigo e novo, contas (saldo hoje e na data), pior saldo negativo por conta (data e
valor), em aberto da obrigação (fornecedor). A confirmação explícita (caixa de seleção) é sempre exigida nas retroativas, porque
mudam o passado; o token do serviço só é enviado quando o serviço o exige. A confirmação envia o mesmo objeto de prévia apresentado,
sem modificá-lo (teste por identidade e conteúdo). Alterar qualquer campo invalida a prévia. Prévia obsoleta ou de conteúdo
diferente: mensagem controlada e nova prévia.

**Negativo intermediário.** O aviso e a linha "Pior saldo negativo" mostram o negativo devolvido pelo serviço mesmo com saldo final
positivo. Cenário obrigatório validado em teste e na homologação: transferência de 15/11 retificada para 25/11, pagamento de 300,00
em 20/11, Caixa Lab -200,00 em 20/11 e 300,00 hoje.

**Replay.** `Desfecho.replay` (`interface/mensagens.py`) é preenchido por `rodar` (`interface/submissao.py`) quando o serviço
devolve `replay=True`. A mensagem começa com "Esta operação já tinha sido registrada; nada foi duplicado." e continua com
"Situação registrada anteriormente:" e os dados devolvidos pelo serviço (`Resultado.dados`), nunca os da prévia; as consultas são
recarregadas; cliques seguintes pedem nova prévia. Nenhum caminho novo de persistência. Coberto por teste determinístico (falha
injetada depois do COMMIT e nova confirmação), sem forçar corrida.

**Atualização.** Depois de sucesso ou replay: `ao_gravar` recarrega financeiro, Início e transferências; a lista de transferências
volta à página 1. Falha na recarga mostra o cartão de erro da lista, sem desfazer nem esconder o sucesso já anunciado.

**Achados da homologação, corrigidos.** (1) O rótulo da confirmação com o sufixo do saldo negativo era cortado a 1280 px: os
quatro rótulos retroativos foram encurtados (a consequência completa continua no aviso e na prévia). (2) O rodapé de Movimentações
dizia que "correção retroativa da data" e "retificação de transferências" não existiam: o texto passou a listar só o que continua
fora (cheques, exclusão física, entradas e retificação de pagamento de funcionário para data anterior).

**Limitações.** O histórico por funcionário em Cadastros (B3) não mostra a natureza; `atualizar_consultas` não recarrega a tela de
funcionários (recarrega ao abri-la). A obrigação técnica de um pagamento de funcionário anulado ou retificado mostra saldo aberto em
`calc.saldo_aberto` pelo id, como já documentado em `docs/ESTORNOS_FUNCIONARIOS.md`; não entra em pendências, totais nem disponível
(conferido no banco da homologação); a substituta de uma retificação de funcionário tem obrigação técnica própria. Rótulos de
confirmação e formulários foram observados só a 1280 px. Custo da consulta de vínculos com volume não medido.

**Testes.** Novo `tests/test_fin05c_interface.py` (21 testes). Alterados: `tests/test_fin03_interface.py` e
`tests/test_fin04_interface.py` (conjuntos de ações esperados ganharam Anular e Retificar) e `tests/test_d5_acabamento.py` (texto do
rodapé). Regressão dirigida, 45 arquivos (lista em `arquivos_dirigidos.txt` nas evidências): **1309 aprovados**, 0 pulados,
saída 0. Contra um snapshot do HEAD `6008935`, 17 dos 18 testes iniciais do arquivo novo falharam; o que passava é guarda de
regressão do texto de `indeterminada`. A falha de recarga depois do sucesso tem teste próprio.

**Mutação** (harness isolado, original intacto): `--fin05c` 21 mutantes, **21 mortos** no estado final. Trechos antigos
atualizados ao código atual, mesma intenção, reexecutados e mortos: `--fin03` I17 e `--fin04` A3, A4 e A11. As campanhas das
camadas financeiras não foram repetidas.

**Homologação.** Web local (`scripts/executar_web.py`, laboratório isolado) e Playwright do ambiente auxiliar, banco sintético
semeado. Run6 (estado final): 11 de 11 etapas, encerramento espontâneo com código 0. Banco depois do encerramento: 40 de 42
conferências do esperado definido antes; as 2 divergências são do critério de verificação, que contou obrigações técnicas de
funcionário (ver Limitações), e a conferência complementar pelo critério documentado deu 5 de 5. Runs 1 a 3 falharam por
automação (fusão de nós de texto do Flet; marcador ambíguo); runs 4 e 5 revelaram os dois achados acima.

Integridade: `scripts/validar.py --modo integridade` PASS; `scripts/diagnostico.py --falhar-violacoes`: zero violações, ciclo de 9
módulos inalterado; `git diff --check` limpo; hashes de `domain.py`, `calculations.py`, `esquema.py` e `docs/ESQUEMA.md`
inalterados. Não executados: regressão completa, oráculo V1. Evidências: `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-05C\`.
