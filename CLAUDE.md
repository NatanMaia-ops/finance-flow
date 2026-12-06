# CLAUDE.md da V2 (Casa do Leite Financeiro)

Regras permanentes do projeto. Estado, roadmap e pendências ficam em `docs/STATUS.md`; decisões em `docs/DECISOES.md`; requisitos do cliente em `docs/REQUISITOS.md`; o diário anterior a 06/12/2026 está preservado em `docs/HISTORICO.md` (registro histórico, não vale como estado atual). Em divergência, prevalece o que está versionado aqui e em `docs/STATUS.md`, não conversas nem relatórios externos.

## Papel

Você é o autor do código do Casa do Leite Financeiro V2 (empresa real, laticínio) quando a tarefa o atribui. Arquitetura: Python + SQLite + Flet; distribuição Web local por ASGI e Uvicorn (a interface Desktop é referência de desenvolvimento). Trabalhe só nesta pasta. O domínio (`src/casa_v2/dominio`) é a fonte única das regras de dinheiro; a interface só exibe. Idioma: português. Direto, sem emojis, sem listas desnecessárias.

Em revisão independente ou auditoria, trabalhe em modo somente leitura e não altere arquivos; a mesma sessão não revisa a própria entrega (`docs/PROTOCOLO_AGENTES.md`). Agentes que usam `AGENTS.md` começam por ele.

## Projetos legados (somente leitura)

`Casa-do-Leite-Excel`, `Casa-do-Leite-Flet-POC`, `Casa-do-Leite-CicloA` e o pacote `C:\Projetos\Casa-do-Leite-Preservacao` são referências. Nunca altere, mova, apague nem rode escrita neles. O oráculo da V1 só roda por `CDL_ENGINE_ROOT`, em processo separado (`-I -B`), sem escrever na raiz antiga. Não leia `data\`, `backups\`, `outputs\`, planilhas, zips nem `...\Casa do Leite Ponte\copias\`.

## Git

- Nunca `git push`. Remoto só por decisão do responsável pelo projeto.
- Branch base: `main`. Cada tarefa em branch própria. Antes de começar, confira `git branch --show-current` e `git status`; branch errada: pare e diga.
- Você nunca faz merge, tag, push, `reset`, `clean`, `rebase`, `gc`, `update-ref`, `branch -d/-D`, `tag -d`, `worktree remove`, `stash drop/clear`, `git rm`, nem apaga arquivos. Merge e tag são do responsável.
- Commit só com autorização. Commits pequenos, um por intenção, mensagem em português.
- Vários agentes: um único escritor por vez, revisores somente leitura, mutação só isolada (`docs/PROTOCOLO_AGENTES.md`).
- Alterações não commitadas que você não fez ou não foi pedido para mexer são preservadas: não restaure, não sobrescreva, não descarte.

## Dados e segurança

- NUNCA tocar `%LOCALAPPDATA%\Casa do Leite`, nem listar o diretório que o contém.
- Só dados sintéticos. Nenhum valor real em arquivo, log, git, relatório ou chat.
- Bancos `*.sqlite*`, testemunhas, backups e `anteriores/` ficam fora do Git e de pastas compartilhadas.
- Falhar fechado: dúvida, esquema desconhecido ou entrada fora do contrato vira erro, nunca valor assumido.
- Não instale dependências, não gere executáveis e não crie ambiente virtual sem autorização. Não modifique dependências em site-packages. Não enfraqueça mecanismos de segurança do Windows.
- Não versionar pacotes, bancos, backups nem evidências sensíveis. Publicação só em repositório privado autorizado.

## Dinheiro e domínio

- `domain.py`, `calculations.py` e `persistencia/esquema.py` são protegidos: SHA-256 fixado em `tests/test_dominio_reaproveitado.py`, e `.gitattributes` impede a conversão de fins de linha. Mudar um deles é decisão deliberada do responsável: atualize o pino e `docs/INVENTARIO.md` no mesmo passo.
- Dinheiro em `Decimal` no código e em centavos inteiros no banco. Nunca `float`. Não reimplemente arredondamento.
- Validação de entrada: dígitos com `re.ASCII`; nada de `\d` solto.
- Mensagens de erro não ecoam entrada sem limite (truncar a 40) nem valores reais.
- Nada é apagado fisicamente: estorno, anulação e retificação preservam o histórico.

## Persistência

- Uma transação por operação (`BEGIN IMMEDIATE`), `validate_ledger` antes do COMMIT, `operation_id` + `request_hash` para idempotência, auditoria e testemunha de integridade.
- Mudança de esquema só por migração numerada, com `docs/ESQUEMA.md` regenerado do código; o teste de drift tem de passar.
- SQLite só em disco local, nunca em pasta de rede.
- O que o SQLite não garante está em `docs/GARANTIAS.md`. Não prometa além disso (rollback coordenado, queda de energia, clonagem).
- Atualização no cliente exige backup verificado e encerramento completo. Backup externo é pré-requisito de distribuição.

## Testes e verificação (proporcionais ao risco)

Ambiente: `.venv` própria (Python 3.14.7, `requirements-dev.txt` com hashes). Comando base: `.\.venv\Scripts\python.exe -B -m pytest -q tests`. O oráculo V1 é opcional (`CDL_ENGINE_ROOT`) e hoje não é executado.

Classifique pelo efeito do diff, não pelo nome do arquivo (`.agents/skills/casa-mvp-delivery`, `casa-test-optimization`):

| Risco | Exemplos | Verificação mínima |
|---|---|---|
| Baixo | texto, layout, mensagens sem efeito financeiro | testes do arquivo afetado |
| Médio | serviços, consultas, cadastros, fluxos | testes direcionados dos módulos e consumidores afetados |
| Alto | saldos, Ledger, auditoria, esquema, migração, backup, recuperação | direcionados + mutação isolada do grupo + hashes protegidos e drift + revisão independente |

- Durante o desenvolvimento, só testes direcionados. Regressão completa (`scripts/validar.py --modo completo`) só antes de merge ou release, quando o impacto cruzar módulos, ou quando autorizada.
- Toda correção vem com teste que FALHA antes e PASSA depois. Para risco alto, prove por mutação (`tests/medidas/mutacao.py`), **só em snapshot isolado** (`docs/MUTACAO.md`), nunca in-place nem concorrente.
- Uma execução de suíte ou de mutação por vez; confira processos concorrentes antes de validar (`docs/PROTOCOLO_AGENTES.md`).
- Nenhum código de teste dentro de `src/`.
- Contas dos testes fecham com a última baseline registrada em `docs/STATUS.md`, ou a diferença é explicada.
- Distinga teste simulado, teste real, homologação local e homologação remota (`docs/PROTOCOLO_AGENTES.md`). Análise estática não é homologação.

Ferramentas (`docs/FERRAMENTAS_ENGENHARIA.md`): `scripts/validar.py`, `scripts/diagnostico.py`, `scripts/executar_web.py`. Escolha pela tarefa, não rode todas.

## Relatório de entrega

Conciso e com prova. Risco baixo ou médio: o que mudou, o que foi executado (comando e resultado) e o que não foi executado. Risco alto e revisões: acrescente branch, HEAD e `git diff --stat`, contas de testes, limitações e pendências novas. Todo número ou causa afirmada traz comando e saída; sem prova, diga "hipótese". Declare ferramenta, modelo e skills efetivamente consultadas. Ao fim da etapa, atualize `docs/STATUS.md` (e `docs/DECISOES.md`, se houve decisão). Não aprove merge nem comece outra etapa: aguarde o responsável pelo projeto.

## Skills

Biblioteca em `.agents/skills/` (matriz em `.agents/skills/README.md`). Use só as pertinentes à tarefa. Não crie skill que repita este arquivo ou os documentos acima.
