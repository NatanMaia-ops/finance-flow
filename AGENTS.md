# AGENTS.md

Ponto de entrada para agentes de código no Casa do Leite V2 (empresa real; Python, SQLite e Flet). Este arquivo só indica o que ler; as regras ficam nos documentos abaixo e não são repetidas aqui.

## Leia antes de agir

1. `CLAUDE.md`: fonte das regras técnicas do projeto (dinheiro, dados, persistência, testes, Git, restrições vigentes). Vale para qualquer agente, não só para o Claude.
2. `docs/PROTOCOLO_AGENTES.md`: concorrência, fluxo de trabalho, níveis de evidência.
3. `docs/FERRAMENTAS_ENGENHARIA.md`: validador, diagnóstico, supervisor Web e CI. Escolha a ferramenta pela tarefa; nem todas servem a todas as tarefas.
4. `.agents/skills/README.md`: matriz das skills. Use somente as skills pertinentes à tarefa, nunca todas.

## Regras que não podem ser esquecidas

- Respeite o escopo pedido; não comece outra etapa por conta própria.
- Não altere `domain.py`, `calculations.py` nem `esquema.py` (arquivos protegidos).
- Um único agente escritor por vez; revisão é somente leitura e feita por quem não implementou. Sem testes ou mutações concorrentes e sem mutação in-place.
- Só dados sintéticos; nunca acesse dados operacionais.
- Commit, push, merge e tag só com autorização do responsável pelo projeto.
- Relate somente o que foi executado, com comando e saída; distinga teste simulado, teste real, homologação local e homologação remota.

## Observação

Se houver conflito entre este arquivo e o `CLAUDE.md`, vale o `CLAUDE.md`. A descoberta automática deste arquivo e das skills por cada agente não foi homologada por execução; em dúvida, aponte os caminhos acima no pedido.
