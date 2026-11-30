# CLAUDE.md da V2 (Casa do Leite Financeiro)

## Papel

Você é o autor do código do Casa do Leite Financeiro V2 (empresa real, laticínio). Arquitetura: Python + SQLite + Flet Desktop (interface de Funcionários no DEV-01C1 e navegação/consultas financeiras no DEV-01C2; dependências de UI em `requirements-ui.txt`). Trabalha só nesta pasta. O domínio (`src/casa_v2/dominio`) é a fonte única das regras de dinheiro; a interface só exibe. Idioma: português. Direto, sem emojis, sem listas desnecessárias.

Estado: POC SQLite validada (`docs/RELATORIO-POC.md`), não pronta para produção.

## Projetos legados (somente leitura)

`Casa-do-Leite-Excel`, `Casa-do-Leite-Flet-POC` e `Casa-do-Leite-CicloA` são referências. Nunca altere, mova, apague nem rode escrita neles. O oráculo da V1 só roda por `CDL_ENGINE_ROOT`, em processo separado (`-I -B`), sem escrever na raiz antiga. Não leia `data\`, `backups\`, `outputs\`, planilhas, zips nem `...\Casa do Leite Ponte\copias\`. O pacote de preservação em `C:\Projetos\Casa-do-Leite-Preservacao` também é somente leitura.

## Repositório e branches

- Nunca `git push`. Remoto só por decisão do Rodrigo.
- Vários agentes no mesmo repositório: um único escritor por vez, revisores somente leitura, mutação só isolada. Regras completas em `docs/PROTOCOLO_AGENTES.md`.
- Branch base: `main`. Cada tarefa em branch própria.
- Você nunca faz merge, tag, push, `reset`, `clean`, `rebase`, `gc`, `update-ref`, `branch -d/-D`, `tag -d`, `worktree remove`, `stash drop/clear`, `git rm`, nem apaga arquivos. Merge e tag são do Rodrigo.
- Commit só quando o Rodrigo pedir. Commits pequenos, um por intenção, mensagem em português.
- Antes de começar, confira `git branch --show-current` e `git status`. Branch errada: pare e diga.

## Dados e segurança

- NUNCA tocar `%LOCALAPPDATA%\Casa do Leite`, nem listar.
- Só dados sintéticos. Nenhum valor real em arquivo, log, git, relatório ou chat.
- Bancos `*.sqlite*`, testemunhas, backups e `anteriores/` ficam fora do Git e fora de pastas compartilhadas.
- Falhar fechado: dúvida, versão de esquema desconhecida ou entrada fora do contrato vira erro, nunca valor assumido.
- Não instale dependências, não gere executáveis e não crie ambiente virtual sem autorização.

## Dinheiro e domínio

- `domain.py` e `calculations.py` são cópias literais do motor V1 com SHA-256 fixado em `tests/test_dominio_reaproveitado.py`, e `.gitattributes` impede o Git de converter seus fins de linha. Mudar um deles é decisão deliberada: atualize o pino e `docs/INVENTARIO.md` no mesmo passo.
- Dinheiro em `Decimal` no código e em centavos inteiros no banco. Nunca `float`. Não reimplemente arredondamento.
- Validação de entrada: dígitos com `re.ASCII`; nada de `\d` solto.
- Mensagens de erro não ecoam entrada sem limite (truncar a 40) nem valores reais.

## Persistência

- Uma transação por operação (`BEGIN IMMEDIATE`), `validate_ledger` antes do COMMIT, `operation_id` + `request_hash` para idempotência.
- Mudança de esquema só por migração numerada, com `docs/ESQUEMA.md` regenerado do código. O teste de drift tem de passar.
- SQLite só em disco local. Nunca em pasta de rede.
- O que o SQLite não garante está em `docs/GARANTIAS.md`. Não prometa além disso (rollback coordenado, queda de energia, clonagem).

## Testes

- Ambiente: `.venv` própria da V2 (Python 3.14.7, `pytest==8.4.2` fixado com hash em `requirements-dev.txt`). Comando: `.\.venv\Scripts\python.exe -B -m pytest -q tests`. O oráculo é opcional e só leitura: defina `CDL_ENGINE_ROOT` com a raiz do Excel.
- Linha de base da M2 (30/11/2026, Python 3.14.7, pytest 8.4.2, working tree sobre o HEAD `1c5bba5`, **sem commit**): sem `CDL_ENGINE_ROOT`, 1247 passam e 4 são puladas em 141,32 s, saída 0 (as mesmas 4 puladas da M1, todas por `CDL_ENGINE_ROOT` não definido). Mutação em snapshot isolado: `--m2` 30 de 30 mortos, mais os grupos afetados pelas mudanças em `repositorio.py` e `consultas_financeiras.py` (`--m1` 12, `--c2` 19, `--b2` 29, `--b3` 30, `--b03` 50), 170 de 170 mortos, com a origem idêntica por SHA-256 depois de cada grupo. Os demais grupos (básico, `--b01`, `--b02`, `--c1`, `--c2-ajustes`, `--funcionarios`) não foram reexecutados na M2. O oráculo V1 **não foi executado**. Detalhes em `docs/MOVIMENTACOES.md`. Validação final da M2 (30/11/2026, execução distinta da histórica de 141,32 s, sobre o mesmo HEAD `1c5bba5` e a working tree anterior ao commit): 1247 passam e 4 são puladas (todas por `CDL_ENGINE_ROOT` não definido) em 145,90 s, saída 0, sem oráculo; manifesto SHA-256 de 116 arquivos idêntico antes e depois da execução; hashes protegidos conferidos; auditoria independente da M2 aprovada, sem bloqueantes. Os 170 mutantes mortos acima são evidência histórica, sem manifesto recuperável, e a mutação não foi reexecutada na validação final. O oráculo V1 não foi executado.
- Linha de base da M1 (30/11/2026, M1-R1.4, Python 3.14.7, pytest 8.4.2, working tree da branch `feature/dev-01c2-consultas-financeiras` sobre o HEAD `d73f125`, depois commitada em `1c5bba5`): sem `CDL_ENGINE_ROOT`, 1201 passam e 4 são puladas em 146,12 s, saída 0 (2 puladas em `tests/test_dominio_reaproveitado.py` e 2 em `tests/test_oraculo_golden.py`, todas por `CDL_ENGINE_ROOT` não definido). Mutação em snapshot isolado: 236 de 236 mutantes mortos nos 11 grupos, sem sobrevivente nem execução inválida, com a origem idêntica por SHA-256 depois de cada grupo. O oráculo V1 **não foi executado**. Detalhes em `docs/M1_FUNDACAO_OPERACIONAL.md`. Os números abaixo são históricos, anteriores à M1 e à contaminação da working tree por mutação in-place, e não valem como resultado atual.
- Linha de base histórica (30/11/2026, Python 3.14.7, pytest 8.4.2): com o DEV-01C2 Consultas Financeiras e Navegação após a rodada final de correções, sem `CDL_ENGINE_ROOT`, 1136 passam e 4 são puladas (2 dependentes de `CDL_ENGINE_ROOT`/oráculo legado e 2 de cópia idêntica), fechando a conta com os 1132 aprovados e 4 ignoradas da rodada anterior do C2 mais 4 testes adicionados em `tests/test_c2_ajustes_interface.py`. O oráculo (`CDL_ENGINE_ROOT`) não foi executado após o C2 (1136 antes desta rodada e 1140 após ela são apenas expectativas ainda não verificadas). No DEV-01C1 Interface de Funcionários (`5354af3`): 1097 com oráculo e 1093 (mais 4 puladas) sem ele (+188 testes sobre o B3). No DEV-01B3 Estornos e Histórico (`80c2b23`, 28/11/2026): 909 com oráculo e 905 (mais 4 puladas) sem ele. Antes do B3 (B2 commitado): 826 e 822; com o DEV-01B1 Funcionários: 401 e 397 (28/11/2026); antes dele: 197 e 193 (27/11/2026).
- Estado dos módulos: B0, B1, B2, B3 e C1 concluídos e commitados; C2 (consultas financeiras centralizadas e navegação compartilhada) commitado em `d73f125`; M1 (fundação operacional: início da operação, fornecedores, categorias, oito meios padrão, contas financeiras e helper monetário, `docs/M1_FUNDACAO_OPERACIONAL.md`) commitada em `1c5bba5`; M2 (entradas, obrigações e pagamentos de fornecedor parciais e totais com prévia e confirmação de saldo negativo, e `historico_entradas`; `src/casa_v2/aplicacao/movimentacoes.py`, `docs/MOVIMENTACOES.md`) implementada na working tree da branch atual, **não commitada**, com a linha de base da M2 acima. A interface definitiva deve usar `ServicoMovimentacoes`, não o `ServicoFinanceiro` experimental. Cadastro, renomeação e situação (`src/casa_v2/aplicacao/funcionarios.py`, `docs/FUNCIONARIOS.md`); pagamentos (`docs/PAGAMENTOS_FUNCIONARIOS.md`); estornos e histórico por funcionário (`docs/ESTORNOS_FUNCIONARIOS.md`); interface Flet de funcionários (`src/casa_v2/tela_funcionarios.py`, `docs/INTERFACE_FUNCIONARIOS.md`); consultas centralizadas e navegação (`src/casa_v2/aplicacao/consultas_financeiras.py`, `src/casa_v2/navegacao.py`, `src/casa_v2/tela_financeiro.py`, `docs/CONSULTAS_FINANCEIRAS.md`). Correção de pagamento, estorno parcial, cheques e estorno ou cancelamento de obrigação e de pagamento de fornecedor não existem. Prova por mutação: `tests/medidas/mutacao.py` com `--funcionarios`, `--b01`, `--b02`, `--b03`, `--b2`, `--b3`, `--c1`, `--c2`, `--c2-ajustes`, `--m1` e `--m2`, com `--filtro PREFIXO` para um mutante só. A mutação roda **só em snapshot isolado** (`docs/MUTACAO.md`); nunca rode versão antiga do harness in-place.
- Nenhum código de teste dentro de `src/`.
- Toda correção vem com teste que FALHA antes e PASSA depois. Prove por mutação (`tests/medidas/mutacao.py`).
- Contas dos testes fecham com a linha de base ou a diferença é explicada.

## Entrega (formato do relatório)

1. Primeira linha: ferramenta e modelo.
2. Comandos que pediram aprovação (ou "nenhum pediu aprovação") e o modo de permissão.
3. Branch, HEAD e `git diff --stat`.
4. Para todo número e toda afirmação de causa: comando e saída colados. Sem prova, diga "hipótese".
5. Contas de testes que fecham com a linha de base.
6. O que NÃO foi testado.
7. Pendências novas. Não aprove merge nem comece outra etapa: aguarde a revisão independente e a confirmação do Rodrigo.
