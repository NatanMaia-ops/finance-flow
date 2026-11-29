# CLAUDE.md da V2 (Casa do Leite Financeiro)

## Papel

Você é o autor do código do Casa do Leite Financeiro V2 (empresa real, laticínio). Arquitetura: Python + SQLite + Flet Desktop (a interface ainda não existe). Trabalha só nesta pasta. O domínio (`src/casa_v2/dominio`) é a fonte única das regras de dinheiro; a interface só exibe. Idioma: português. Direto, sem emojis, sem listas desnecessárias.

Estado: POC SQLite validada (`docs/RELATORIO-POC.md`), não pronta para produção.

## Projetos legados (somente leitura)

`Casa-do-Leite-Excel`, `Casa-do-Leite-Flet-POC` e `Casa-do-Leite-CicloA` são referências. Nunca altere, mova, apague nem rode escrita neles. O oráculo da V1 só roda por `CDL_ENGINE_ROOT`, em processo separado (`-I -B`), sem escrever na raiz antiga. Não leia `data\`, `backups\`, `outputs\`, planilhas, zips nem `...\Casa do Leite Ponte\copias\`. O pacote de preservação em `C:\Projetos\Casa-do-Leite-Preservacao` também é somente leitura.

## Repositório e branches

- Nunca `git push`. Remoto só por decisão do Rodrigo.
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
- Linha de base (28/11/2026, Python 3.14.7, pytest 8.4.2, com o DEV-01B3 Estornos e Histórico, concluído e versionado): com `CDL_ENGINE_ROOT`, 909 passam, 0 falham, 0 puladas. Sem ela, 905 passam e 4 são puladas (2 do oráculo e 2 de cópia idêntica). Antes do B3 (B2 commitado): 826 com oráculo e 822 (mais 4 puladas) sem ele, por diferença com os 83 testes do B3 (não reexecutada). Com o DEV-01B1 Funcionários: 401 e 397 (28/11/2026); antes dele: 197 e 193 (27/11/2026).
- Estado do módulo de Funcionários: B0, B1 e B2 concluídos (commitados); B3 concluído, versionado no commit que o introduz. Cadastro, renomeação e situação (`src/casa_v2/aplicacao/funcionarios.py`, `docs/FUNCIONARIOS.md`); pagamentos (`docs/PAGAMENTOS_FUNCIONARIOS.md`); estornos e histórico por funcionário (`docs/ESTORNOS_FUNCIONARIOS.md`). Interface, correção de pagamento e estorno parcial não existem. Prova por mutação: `tests/medidas/mutacao.py` com `--funcionarios`, `--b01`, `--b02`, `--b03`, `--b2` e `--b3`.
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
