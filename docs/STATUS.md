# Status e roadmap

Único lugar do estado atual. Atualize ao fim de cada etapa (data, HEAD, baseline, pendências). Regras: `CLAUDE.md`. Decisões: `docs/DECISOES.md`. Requisitos do cliente: `docs/REQUISITOS.md`. Histórico anterior: `docs/HISTORICO.md`. **[V]** = verificado no git em 06/12/2026; **[R]** = registrado em documento, não reexecutado.

## Situação (06/12/2026)

- Branch `feature/fin06b-entradas`, a partir de `e2591f4`, vários commits locais à frente da `main` (`c9d3385`, 04/12/2026); HEAD por `git log`. Sem tags. Sem push. Working tree com o RC-05 ainda **não commitado** (`consultas_financeiras.py`, `interface/consultas.py`, `navegacao.py`, `tela_cadastros.py`, `tela_extrato.py`, `tela_financeiro.py`, `tests/medidas/mutacao.py`, novo `tests/test_rc05_extrato_corrigir.py`, e estes documentos); conferir com `git status`.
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
| RC-05, Corrigir pelo extrato | linha viva do extrato abre a retificação existente (entrada, pagamento, transferência) | working tree, sem commit **[V]** | este documento |
| Correção e retificação de entrada (FIN-06B.2) | serviço, tela, 14 mutantes `--fin06b-correcao` | commitada (ver `git log`), revisão independente aprovada com ressalvas **[V]** | `docs/FIN06B_ENTRADAS.md` |

## Pendências

**Concluídas:** FIN-06B.2 (correção e retificação de entrada), com a verificação abaixo, e RC-05 (verificação no fim desta seção; aguarda commit). Próxima: RC-04.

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

**Requisitos do cliente (`docs/REQUISITOS.md`, RC-01 a RC-05):** RC-01 a RC-03 existem (fora da `main`); RC-05 implementado, aguardando commit; RC-04 aprovado (D11), não implementado.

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

Última regressão completa registrada **[R]**: 2340 aprovados e 4 pulados (oráculo V1, `CDL_ENGINE_ROOT` ausente), HEAD `cd67d0f`, pelo validador. Não repetida depois (FIN-05B em diante só tiveram testes direcionados). O número do `README.md` (1977) é anterior e não vale como atual. Refaça a regressão completa antes do merge ou do release e registre aqui comando, data e total.

## Próxima ação

Ordem aprovada (D12), cada passo com a verificação do seu risco:

1. **RC-04 (D11):** `ServicoContasFinanceiras.corrigir_saldo_inicial` com prévia selada do impacto (`avaliar_contas` desde a abertura), motivo, confirmação de saldo negativo, auditoria com valor anterior e novo, sem mover `data_abertura`. Risco alto: direcionados, mutação isolada, hashes e drift, revisão independente. Viabilidade validada por leitura: o domínio só confere o formato do valor, a tabela `conta` não é imutável e `renomear_conta` já usa o mesmo caminho de atualização; pendente confirmar em teste que nenhuma verificação compara o saldo com a operação de abertura.
2. Definir o ponto de corte do release (E6), com regressão completa antes de qualquer merge.

## Resíduos locais (não versionados)

Dezenas de pastas `.tmp_*` e `Tempcasa-d2-pytest/` (bloqueadas pelo Windows para o Git), `debug.log`, `entrega/`, `evidence/` e `tmp/` na raiz. A limpeza é do responsável, antes do empacotamento. Evidências detalhadas ficam fora do repositório, em `C:\Projetos\Casa-do-Leite-V2-evidencias\`.
