# Biblioteca de skills — Casa do Leite V2

Skills próprias ficam em `.agents/skills/<nome>/SKILL.md` (uma cópia só, versionada). Regras do projeto vencem qualquer skill: `CLAUDE.md`, `docs/PROTOCOLO_AGENTES.md` e `docs/MUTACAO.md`.

## Como os agentes descobrem as skills (verificado nesta sessão)

- **Antigravity:** lê `.agents/skills/*/SKILL.md` do workspace (documentado em `~/.gemini/antigravity/builtin/skills/agy-customizations`). Se um dia as skills forem movidas, `.agents/skills.json` com `{"entries":[{"path":"..."}]}` aponta o diretório. Se ele também lê `~/.agents/skills` não foi verificado.
- **Claude Code:** lê `~/.claude/skills` (as globais são links para `~/.agents/skills`) e `.claude/skills` do projeto. **Não lê `.agents/skills` diretamente.** Neste computador existe uma junção local `.claude\skills` apontando para `.agents\skills`, ignorada pelo Git (`.git/info/exclude`) e por isso não versionada: quem clonar o repositório precisa recriá-la (ou apontar a skill pelo caminho no pedido). Com a junção, as 15 skills locais foram confirmadas na lista de skills de uma sessão do Claude Code. A origem exata da descoberta (a junção do projeto ou outro mecanismo) não foi isolada.

## Matriz de ativação (local + global)

| Tarefa | Skills |
|---|---|
| Entender o projeto ou o estado | `casa-contexto-arquitetura` |
| Planejar, fatiar, decidir se terminou | `casa-mvp-delivery` (+ `grill-me` se o Rodrigo quiser ser interrogado) |
| Escrever serviço ou regra | `casa-python-implementation`, `casa-integridade-financeira`, `test-driven-development` (com a ressalva abaixo) |
| Persistência, SQLite, recuperação | `sqlite-integrity-review`, `casa-data-lifecycle` |
| Decidir quanto testar, mutação, tempo | `casa-test-optimization`, `casa-testes-regressao` |
| Rodar suíte com protegidos e relatório, diagnóstico de arquitetura, Web isolada, CI | `docs/FERRAMENTAS_ENGENHARIA.md` (escolha pela escada de `casa-test-optimization`) |
| Bug ou teste que falha | `systematic-debugging` |
| Revisar incremento ou diff | `increment-review`, `financial-regression-review` |
| Desenhar tela e fluxo | `casa-ux-workflow`, `casa-flet-ui` (`frontend-design`, `web-design-guidelines` só como princípios) |
| Testar a janela | `casa-desktop-interactive-testing`, `casa-homologacao-desktop` (`pywinauto`, `webapp-testing` quando o método pedir) |
| Empacotar, instalar, atualizar | `casa-desktop-release`, `casa-data-lifecycle` |
| Afirmar "pronto" ou "passou" | `verification-before-completion` |
| Achar skill nova | `find-skills` (só buscar) |

## Skills globais: avaliação e conflitos

| Skill | Uso aqui | Conflito ou limite |
|---|---|---|
| `systematic-debugging` | causa raiz antes de corrigir | traz `find-polluter.sh` e exemplo `.ts`: rodar a suíte só quando autorizado; sem dependência externa |
| `test-driven-development` | ciclo vermelho/verde em serviços | manda **apagar** código escrito antes do teste: contradiz "nunca apagar arquivos" e o trabalho de outros agentes. Prevalece a regra local (escrever o teste e provar a detecção, por mutante se preciso). Rigidez total só para regra financeira, não para layout |
| `verification-before-completion` | disciplina de evidência | exige rodar o comando "nesta mensagem"; a evidência reutilizada com hashes iguais é permitida se declarada (`casa-test-optimization`) |
| `grill-me` | entrevista para afinar um plano | só por pedido do usuário (`disable-model-invocation`); delega para uma skill `grilling` que não está instalada: provavelmente não funciona |
| `frontend-design` | hierarquia e tipografia | é de web e incentiva estilo marcante; a identidade (`tema.py`) e o MVP vencem |
| `web-design-guidelines` | checklist de acessibilidade | regras de HTML/ARIA; em Flet aplicam-se por analogia (rótulo, foco, erro, estado vazio) |
| `webapp-testing` | Playwright em Flet Web isolado | `with_server.py` usa `shell=True`; exemplos com `/tmp`; só `localhost`; usar o Python do ambiente auxiliar |
| `pywinauto` | automação da janela | escrita para a versão 0.6.9 (a instalada), com Python 3.5–3.7 listado; só no processo iniciado pelo teste; sem `pip install` |
| `find-skills` | descobrir skills | usa `npx skills add` e rede: instalar skill exige autorização do Rodrigo |

Não há skill própria para Git, segurança ou ferramentas de engenharia: as regras de Git estão em `CLAUDE.md` e `docs/PROTOCOLO_AGENTES.md`, as de segurança em `casa-integridade-financeira`, e o manual das ferramentas em `docs/FERRAMENTAS_ENGENHARIA.md`. Não crie skill nova que repita esses documentos.

Não use mais skills do que a tarefa pede. Em dúvida, comece por `casa-mvp-delivery` e por `casa-contexto-arquitetura`.
