# Biblioteca de skills — Casa do Leite V2

Skills próprias têm fonte única em .agents/skills/<nome>/SKILL.md. Neste ambiente, .claude/skills é uma junção NTFS para .agents/skills; não há sincronização física, e mudanças na fonte ficam visíveis pela junção. Não crie, remova ou substitua a junção sem autorização aplicável. Claude Code utiliza o caminho .claude/skills na configuração local atual; Antigravity utiliza .agents/skills. A junção não é versionada no Git. Um clone em outra máquina precisa configurar explicitamente o acesso das ferramentas às skills e verificar a configuração real; não presuma que a junção exista.

Regras do projeto prevalecem: CLAUDE.md, docs/PROTOCOLO_AGENTES.md e docs/MUTACAO.md. A presença de arquivos ou sua aparição no catálogo de uma sessão não prova que um agente os leu ou aplicou. Registre no relatório os nomes e caminhos das skills efetivamente consultadas. Se a descoberta não estiver demonstrada, forneça o caminho no pedido.

## Roteamento e verificação

casa-mvp-delivery registra escopo, dependências, invariantes e risco pelo efeito efetivo do diff. casa-test-optimization seleciona testes por risco; casa-testes-regressao preserva segurança e evidências. increment-review revisa o diff e decisões aprovadas, classificando bloqueadores, ressalvas e melhorias opcionais. casa-integridade-financeira e casa-data-lifecycle tratam suas invariantes e contratos específicos.

Confirme a junção com Get-Item -LiteralPath .claude/skills -Force e suas propriedades LinkType e Target; confira os arquivos relativos e hashes pelos dois caminhos. Essa verificação confirma acesso e identidade no ambiente examinado, não invocação automática das skills.

## Matriz de ativação (local + global)

| Tarefa | Skills |
|---|---|
| Entender o projeto ou o estado | `casa-contexto-arquitetura` |
| Planejar, fatiar, decidir se terminou | `casa-mvp-delivery` (+ `grill-me` se o Rodrigo quiser ser interrogado) |
| Escrever serviço ou regra | `casa-python-implementation`, `casa-integridade-financeira`, `test-driven-development` (com a ressalva abaixo) |
| Persistência, SQLite, recuperação | `sqlite-integrity-review`, `casa-data-lifecycle` |
| Decidir quanto testar, mutação, tempo | `casa-test-optimization`, `casa-testes-regressao` |
| Rodar suíte com protegidos e relatório, diagnóstico de arquitetura, Web isolada, CI | `docs/FERRAMENTAS_ENGENHARIA.md` (escolha pela política de risco e impacto de `casa-test-optimization`) |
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
