# Status e roadmap

Único lugar do estado atual. Atualize ao fim de cada etapa (data, HEAD, baseline, pendências). Regras: `CLAUDE.md`. Decisões: `docs/DECISOES.md`. Requisitos do cliente: `docs/REQUISITOS.md`. Histórico anterior: `docs/HISTORICO.md`. **[V]** = verificado no git em 06/12/2026; **[R]** = registrado em documento, não reexecutado.

## Situação (06/12/2026)

- Branch `feature/rc04-saldo-inicial`, criada em `2ed5882` (fim do RC-05, na `feature/fin06b-entradas`), vários commits locais à frente da `main` (`c9d3385`, 04/12/2026); HEAD por `git log`. Sem tags. Sem push. Working tree com o RC-04 (serviço) **não commitado**: `aplicacao/contas_financeiras.py`, `tests/medidas/mutacao.py`, novo `tests/test_rc04_saldo_inicial.py` e estes documentos; conferir com `git status`.
- **Instalado no cliente:** MVP 1.0.2, esquema v1, Web local, em validação operacional; aceite do cliente pendente **[R]**. A `main` contém essa versão e nada além **[V]**.
- Ponto de corte do próximo release: **não definido**. Depende de confrontar `docs/REQUISITOS.md` com o que existe.

## O que existe, por marco

| Marco | Conteúdo | Onde está | Doc |
|---|---|---|---|
| MVP 1.0.2 | Início e posição, contas, entradas, obrigações e pagamentos de fornecedor, pagamentos e estornos de funcionário, histórico, cadastros básicos, backup operacional, Web local | `main` **[V]** | `docs/M1_FUNDACAO_OPERACIONAL.md`, `MOVIMENTACOES.md`, `BACKUP_OPERACIONAL.md`, `INICIALIZACAO.md` |
| Extrato e cadastros (FIN-02) | extrato por conta, cadastro e inativação de fornecedores, categorias, contas, meios | commits `2727d2a`, `16191a3`, fora da `main` **[V]** | `docs/FIN02_CADASTROS.md` |
| Pagamentos e obrigações (FIN-03) | estorno, correção, edição e cancelamento | `d79cafd` **[V]** | `docs/FIN03_PAGAMENTOS_OBRIGACOES.md` |
| Transferências (FIN-04, 04B) | registro, estorno, correção, saldo negativo temporal compartilhado | `873756c`, `cd67d0f` **[V]** | `docs/FIN04_TRANSFERENCIAS.md`, `FIN04B_CONSISTENCIA_TEMPORAL.md` |
| Anulações e retificações retroativas (FIN-05B, 05C) | serviço e interface, vínculos | `6008935`, `ec2fdff` **[V]** | `docs/FIN05_GERENCIAMENTO_RETROATIVO.md` |
| Migração v1 para v2 (FIN-06A), **parcial** | assinatura, leitores v1, esquema v2, cópia e verificação isoladas, verificador B31 integrado às leituras, coordenação B4 isolada | `5a1ab2b` a `86b5dd6` **[V]** | `docs/ESQUEMA.md`; sem documento próprio da FIN-06A |
| Cancelamento de entrada (FIN-06B.1) | serviço e Flet, com `corrige_id` e domínio evoluído | `e2591f4` **[V]** | `docs/FIN06B_ENTRADAS.md`; pinos em `docs/INVENTARIO.md` |
| RC-05, Corrigir pelo extrato | linha viva do extrato abre a retificação existente (entrada, pagamento, transferência) | `2ed5882` **[V]** | este documento |
| RC-04, Corrigir saldo inicial | serviço (`dda9b6f`) e painel "Corrigir saldo inicial" em Cadastros, Contas | serviço commitado; tela no working tree, sem commit **[V]** | este documento |
| Correção e retificação de entrada (FIN-06B.2) | serviço, tela, 14 mutantes `--fin06b-correcao` | commitada (ver `git log`), revisão independente aprovada com ressalvas **[V]** | `docs/FIN06B_ENTRADAS.md` |

## Pendências

**Concluídas:** FIN-06B.2 (correção e retificação de entrada), com a verificação abaixo, e RC-05 (commitado). Em andamento: RC-04, serviço commitado e tela pronta no working tree; falta a revisão independente. Próxima: ponto de corte do release (E6).

### Verificação da FIN-06B.2 (06/12/2026, risco alto; sem processo concorrente, estado Git conferido)

- Direcionados: os 3 arquivos da FIN-06B e da interface da FIN-05C passaram; vizinhos afetados (histórico, consultas, extrato, movimentações, navegação, tela, esquema v2, domínio e protegidos) 384 passaram e 2 puladas (oráculo V1); depois das correções da revisão, 8 arquivos de interface e FIN-06B: **160 passam**.
- Falha que já existia no HEAD, corrigida: `test_interface_consultas.py::test_telas_flet_e_interface_pura_respeitam_separacao_arquitetural` casava `self._confirmar_cancelamento` com a substring `._con` (commit `e2591f4`). O teste passou a usar fronteira de palavra (`\._con\b`, só `repo._con`); a revisão confirmou os bytes e que o padrão ainda barra `repo._con`.
- Mutação em snapshot isolado, original INTACTO: `--fin06b-correcao` **18 de 18 mortos** (C1 a C14 e C15 a C18, das traduções); `--fin06b-cancelamento` 3 de 3, `--fin06b-cancelamento-flet` 2 de 2, `--fin06b-cancelamento-revisao` 3 de 3.
- Revisão independente (subagente somente leitura, sem acesso às conclusões do implementador): **APROVADO COM RESSALVAS, sem bloqueadores**. Ressalvas tratadas: mensagens ao usuário sem tradução ("entrada já estornada", "sem alteração", "anterior à entrada original", "prévia divergente"), agora traduzidas com teste e 4 mutantes; teste de idempotência agora exige `IdempotenciaConflito`. Registradas, não tratadas: o teste do rodapé inspeciona constantes do código (frágil, coberto por `test_fin05c_interface.py`); falta teste do reuso do `operation_id` em erro não obsoleto na tela; legibilidade da variável `igual` em `_analisar_correcao_entrada`.
- Não executado: regressão completa; oráculo V1; homologação em janela real (a tela foi testada com página simulada); concorrência real entre processos; classificação de vínculos para os tipos novos em `carregar_com_procedencia` e `ServicoVinculosFinanceiros` (hipótese: sem regressão, o cancelamento já usa o mesmo caminho).

### Verificação do RC-05 (06/12/2026, risco médio; sem processo concorrente)

- Mudança: `LinhaExtrato.corrigivel` (serviço de consulta marca só entrada, pagamento comum e transferência sem estorno), `LinhaExtratoVisao.acao` e `origem_id` (adaptador), botão "Corrigir" em `tela_extrato.py` e despacho em `navegacao.py` (`_corrigir_lancamento`) para os fluxos existentes: pagamento abre a retificação no Histórico, transferência na sub-aba Transferências, entrada no Histórico com os filtros repostos ao padrão (`TelaFinanceiro.abrir_correcao_de_entrada`). Nenhum serviço, regra, esquema ou arquivo protegido foi alterado.
- Testes: `tests/test_rc05_extrato_corrigir.py` (10) passam; com os vizinhos afetados (extrato, navegação, cadastros, consultas, histórico, FIN-03, FIN-04, FIN-05C, FIN-06B, esquema e protegidos) **368 passam, 2 puladas** (oráculo V1).
- Mutação em snapshot isolado, original INTACTO: `--rc05` **17 de 17 mortos**; `--fin06b-correcao` reexecutado (tocou `tela_financeiro.py`): 18 de 18.
- Não executado: revisão independente (não exigida no risco médio), regressão completa, homologação em janela real (a tela foi testada com página simulada), oráculo V1.
- Limites: "Corrigir" leva só à retificação; estornar e anular seguem em Movimentações. A conta aberta em Cadastros relê o extrato ao voltar a Cadastros (não há atualização em tempo real).

### Verificação do RC-04, serviço (06/12/2026, risco alto; sem processo concorrente)

- Mudança: `previa_correcao_saldo_inicial` e `corrigir_saldo_inicial` em `contas_financeiras.py`. Prévia selada com o impacto medido por `avaliar_contas` desde a `data_abertura` até hoje (a mesma avaliação temporal das demais operações), motivo obrigatório (até 500), confirmação de saldo negativo por token (criado ou agravado em qualquer data de evento, inclusive recomposto depois), auditoria `corrigir_saldo_inicial_conta` com saldo anterior, novo e motivo no resultado guardado. `data_abertura` e `data_corte` não mudam; só o saldo da conta muda. Tipo financeiro (não cadastral): bloqueado por história pendente. Conta inativa pode ser corrigida e continua inativa. Nenhum arquivo protegido, esquema ou serviço de outra área foi alterado.
- Viabilidade pendente da D11, confirmada em teste: nenhuma verificação compara o saldo da conta com a operação de abertura; `validate_ledger`, `verificar_integridade`, reabertura do banco e extrato aceitam o novo saldo.
- Testes: `tests/test_rc04_saldo_inicial.py` (15) passam; com vizinhos (contas, extrato, consultas, cadastros, esquema, domínio e protegidos, isolamento da mutação) **212 passam, 2 puladas** (oráculo V1). O teste foi escrito junto com o código, não antes; a prova de que ele falha sem o código é a mutação.
- Mutação em snapshot isolado, original INTACTO: `--rc04` **18 de 18 mortos**.
- Tela (06/12/2026): `FluxoCorrecaoSaldoInicial` em `interface/cadastros.py` (sem Flet), painel no "Editar conta" de `tela_cadastros.py` (novo saldo, motivo, "Ver impacto", aceite de saldo negativo que só então libera "Confirmar"; mudar campo ou conta invalida a prévia), tradução de "sem alteração" em `mensagens.py`. Textos que diziam que o saldo inicial não muda foram corrigidos; dois testes antigos (`test_cadastros_interface.py`, `test_fin02_interface.py`) tinham a regra antiga e foram atualizados. `tests/test_rc04_saldo_inicial_tela.py` (5) passam; com os vizinhos de interface, cadastros, extrato, esquema, protegidos e mensagens: **663 passam, 2 puladas**. Mutação isolada: `--rc04-tela` **14 de 14 mortos** (T9 e T10 sobreviveram na primeira passada, porque o teste não disparava o `on_change` dos campos; o teste foi corrigido), `--rc05` reexecutado (tocou `tela_cadastros.py`).
- Revisão independente (subagente somente leitura, sem acesso às conclusões do implementador, 06/12/2026): **APROVADO COM RESSALVAS, sem bloqueadores**. Tratadas: (1) textos antigos em `M1_FUNDACAO_OPERACIONAL.md`, `ESTRUTURA_INTERFACE.md` e `REQUISITOS.md` corrigidos; (2) teste do bloqueio por história pendente e da volta após a liberação, com o mutante K21; (3) testes de transferência posterior como pior saldo (outra conta intacta) e de negativo que melhora mas continua negativo (exige confirmação, conservador, mutante K20); (4) confirmação não ASCII virava `TypeError` cru e agora é `ConfirmacaoDeSaldoNegativoInvalida` (comparação em bytes; mutante K19). Registrada, não tratada: `contas_financeiras.py` importa `_id` e `_texto` (privados) de `movimentacoes.py` e a exceção de `pagamentos_funcionarios.py`; sem ciclo, mas frágil (mover para módulo comum numa etapa de limpeza). Não coberto por teste: conta aberta depois de outra com cheque pendente (a janela já é limitada à abertura em `avaliar_contas`, testada nas outras operações).
- Depois dos ajustes: `tests/test_rc04_saldo_inicial.py` 19 passam (eram 15); vizinhos (interface, tela, cadastros, extrato, movimentações, histórico, esquema, protegidos): **908 passam, 2 puladas**; mutação isolada `--rc04` **21 de 21 mortos** (K19 a K21 novos; K5 e K6 reescritos para a linha única `confirmado`) e `--rc04-tela` 14 de 14, original intacto.
- Não executado: regressão completa, homologação em janela real (a tela foi testada com página simulada), oráculo V1.

### Verificação da FIN-06A, passo 1: migrador de produção (06/12/2026, risco alto; sem processo concorrente)

- Mudança: `persistencia/migracao_candidata.py` (`migrar_candidata`): a partir da `CopiaV1Parcial` (cópia do backup verificado), uma transação `BEGIN IMMEDIATE` com a migração 2 literal de `esquema.py`, o evento `migracao_esquema` e o elo de auditoria; conferência contra F0 antes e depois do COMMIT, verificador B3.1 na transação e de novo em leitura, renomeia `candidata.sqlite.parcial` para `candidata.sqlite`. Devolve `CandidataV2` com `promovivel` sempre falso e o marco que a testemunha deverá receber. Não toca origem nem backup, não obtém B4, não grava testemunha, não troca banco. Falha antes do COMMIT: ROLLBACK, parcial preservado; depois do COMMIT: `EstadoIncerto` (refazer de cópia nova). Núcleo protegido e esquema intactos. Desenho e decisões: `docs/FIN06A_ATUALIZACAO.md`, D15.
- Testes: `tests/test_fin06a_migrador_candidata.py` (34, vazio e histórico) passam; com os vizinhos (FIN-06A, protegidos e drift, esquema, backup, restauração, histórico, repositório, guardas arquiteturais) **978 passam, 3 puladas**. O código foi escrito junto com os testes; a prova de que eles falham sem o código é a mutação.
- Mutação em snapshot isolado, original INTACTO: `--fin06a-migrador` **15 de 15 mortos** (G7 e G12 sobreviveram na primeira passada, viraram testes e morreram). Não incluídos, por equivalentes dado o `sha256` da cópia conferido antes: versão inicial, `journal_mode`, `foreign_keys` e a recusa de histórico alterado.
- Revisão independente (subagente somente leitura, sem acesso às conclusões do implementador): **APROVADO COM RESSALVAS, sem bloqueadores**. Tratadas: (1) `candidata.sqlite` podia existir com nome definitivo sem ter sido conferida; agora a verificação em leitura e o `sha256` rodam sobre o parcial ANTES do rename, e o nome final só existe para candidata conferida (testes: falha da verificação final, do rename e depois do COMMIT não deixam o nome final); (2) lacunas de teste: ramos de `_verificar_conexao` (WAL, foreign keys, outro banco anexado, transação, não conexão), adulteração do histórico e da estrutura dentro da migração (reverte), e um teste que compara o banco gerado pela produção com o do protótipo em memória (`iterdump` idêntico), contra divergência silenciosa; (3) mutantes: G15 reescrito, G16 a G22 novos, cobrindo os quatro "equivalentes" que declarei (conexão, `journal_mode`, `foreign_keys`, histórico alterado), a remoção do rename e `promovivel`. Registradas, não tratadas: o `fsync` do arquivo não é observável por teste e o do diretório fica no limite de `docs/GARANTIAS.md`; em sistemas que não sejam Windows o `rename` sobrescreve (o alvo do projeto é Windows); acoplamento a funções privadas `v1._cadeia`, `v1._conferir_operacoes`, `v1._inseridos`, `_acrescentar_auditoria` e `_sha256` (sem ciclo; mover para API pública é limpeza futura). A duplicação com `tests/apoio/migracao_sintetica.py` agora tem o teste de equivalência; remover o protótipo só depois do passo 2.
- Depois dos ajustes: `test_fin06a_migrador_candidata.py` 43 passam; com os vizinhos (FIN-06A, protegidos e drift, esquema, backup, restauração, histórico, repositório, guardas): **987 passam, 3 puladas**; `--fin06a-migrador` **22 de 22 mortos**, original intacto.
- Não executado: revisão independente (exigida no risco alto), regressão completa, promoção, integração na abertura, backups v1 e downgrade (passos 2 a 5), homologação.

### Verificação da FIN-06A, passo 2: promoção atômica (06/12/2026, risco alto; sem processo concorrente)

- Mudança: `persistencia/migracao_promocao.py` (`promover_candidata`). Sob L1 e L2 (`CoordenacaoB4`): revalida F0 (origem e backup iguais ao verificado), prepara uma cópia verificada da candidata ao lado do banco (`financeiro.sqlite3.candidata-v2`), confere sha256 e marco, preserva em `anteriores/` uma cópia verificada do banco antigo e da testemunha dele, faz a única troca de arquivo, grava a testemunha da candidata e abre o resultado para conferir. Falha antes da troca: banco intacto (`PromocaoRecusada`). Falha depois: reversão a partir da cópia preservada, banco novo e auxiliares guardados em `anteriores/`, `PromocaoRevertida`; se a reversão não se confirma, `PromocaoIncerta` com o caminho do antigo. Nada é apagado exceto o próprio arquivo de preparo temporário. Reaproveita `_copiar_verificado`, `_substituir` e `_preservar_auxiliares` de `backup.py` e `CoordenacaoB4`. Não decide quando atualizar (D15.1: passo 3). Núcleo protegido intacto.
- Testes: `tests/test_fin06a_promocao.py` (41 mais 1 pulado, vazio e histórico) passam; com os vizinhos (FIN-06A, protegidos e drift, esquema, backup, restauração, histórico, repositório, guardas) **1028 passam, 4 puladas**. O código foi escrito junto com os testes; a prova é a mutação.
- Mutação em snapshot isolado, original INTACTO: `--fin06a-promocao` **17 de 17 mortos**.
- Observação: a abertura da candidata pelo repositório coloca o banco em WAL (estado normal da V2); a promoção em si não deixa `-wal` nem `-shm`.
- Não executado: revisão independente (exigida no risco alto), integração na abertura e tela (passo 3), backups v1 (4), downgrade (5), regressão completa, homologação em janela real, queda de energia durante a troca (limite de `docs/GARANTIAS.md`).

**Requisitos do cliente (`docs/REQUISITOS.md`, RC-01 a RC-05):** RC-01 a RC-03 existem (fora da `main`); RC-05 commitado (`2ed5882`); RC-04 com serviço pronto e sem tela, aguardando revisão independente.

**Roadmap já decidido, sujeito ao corte do release** (`docs/FIN05_GERENCIAMENTO_RETROATIVO.md` §9):
- FIN-06A: integrar a migração ao fluxo real de atualização, compatibilidade de backups v1 e downgrade assistido (a 1.0.2 recusa banco v2).
- FIN-06B: exclusões cadastrais (D04, D05), configurações financeiras, retificação de pagamento de funcionário para data anterior.
- FIN-06C: homologação estrutural (migração, backups, atualização, downgrade).

**Entrega do MVP (independente do código):** aceite do cliente; confirmar o backup externo no ambiente operacional; ressalvas de licenciamento e distribuição; publicação privada autorizada; homologar remotamente o CI; limpar resíduos locais.

**Dívidas conhecidas:**
- Sete grupos de mutação desatualizados no harness (`--b2` M5 e M24, `--c2-ajustes` A12, `--d4` D4_5, D4_6 e D4_13, `--d5` D5_7, `--m1` M1_7).
- Histórico por funcionário sem a natureza de anulação ou retificação; tela de funcionários só recarrega ao ser aberta; custo da consulta de vínculos sem medição com volume.
- Cheques fora do escopo operacional; oráculo V1 não executado nas etapas recentes.

## Baseline de testes

Última regressão completa **[V]**, 06/12/2026, pelo validador (`scripts/validar.py --modo completo`), HEAD `68a60d6`: **3188 aprovados e 5 pulados**, saída 0, 386 s, núcleo protegido e estado final PASS. Pulados: 4 do oráculo V1 (`CDL_ENGINE_ROOT` ausente) e 1 de `test_fin06a_s44c_b31.py:86` ("fixture vazia sem operação anterior"; hipótese: já existia na FIN-06A, não verificado se é novo). Baseline anterior: 2340 aprovados e 4 pulados em `cd67d0f`; a diferença de 848 aprovados é dos testes das etapas FIN-05B a RC-04 (não reconciliada teste a teste). Durante a execução editei só `docs/REQUISITOS.md`, que nenhum teste lê.

## Próxima ação

Ordem aprovada (D12), cada passo com a verificação do seu risco:

1. **RC-04 (D11):** `ServicoContasFinanceiras.corrigir_saldo_inicial` com prévia selada do impacto (`avaliar_contas` desde a abertura), motivo, confirmação de saldo negativo, auditoria com valor anterior e novo, sem mover `data_abertura`. Risco alto: direcionados, mutação isolada, hashes e drift, revisão independente. Viabilidade validada por leitura: o domínio só confere o formato do valor, a tabela `conta` não é imutável e `renomear_conta` já usa o mesmo caminho de atualização; pendente confirmar em teste que nenhuma verificação compara o saldo com a operação de abertura.
2. **E6 decidido (D14, opção A):** release 1.1 com RC-01 a RC-05 e as correções já prontas; R13 (exclusão de cadastros) fica para a 1.2. Regressão completa feita em `68a60d6`.
3. **FIN-06A completa:** ligar a migração v1 para v2 ao fluxo real de atualização (backup verificado, migração do candidato antes da troca, compatibilidade de backups v1, downgrade assistido, testemunha), risco alto.
4. **FIN-06C:** homologação estrutural (migração, backups, atualização, downgrade) e revisão independente do conjunto fora da `main`; depois, as pendências de entrega do MVP.

## Resíduos locais (não versionados)

Dezenas de pastas `.tmp_*` e `Tempcasa-d2-pytest/` (bloqueadas pelo Windows para o Git), `debug.log`, `entrega/`, `evidence/` e `tmp/` na raiz. A limpeza é do responsável, antes do empacotamento. Evidências detalhadas ficam fora do repositório, em `C:\Projetos\Casa-do-Leite-V2-evidencias\`.
