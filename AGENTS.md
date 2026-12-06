# AGENTS.md

Ponto de entrada para agentes de código no Casa do Leite V2 (empresa real; Python, SQLite e Flet). Este arquivo só indica o que ler; as regras ficam nos documentos abaixo e não são repetidas aqui.

## Leia antes de agir

1. `docs/STATUS.md`: estado atual, branch, working tree, baseline, pendências e próxima ação. É a fonte do estado; não confie em conversas ou relatórios externos.
2. `CLAUDE.md`: regras permanentes (dinheiro, dados, persistência, Git, testes proporcionais ao risco, relatório). Vale para qualquer agente, não só para o Claude.
3. `docs/PROTOCOLO_AGENTES.md`: concorrência, fluxo de trabalho, níveis de evidência.
4. Conforme a tarefa: `docs/DECISOES.md` (decisões vigentes), `docs/REQUISITOS.md` (o que o cliente precisa), `docs/FERRAMENTAS_ENGENHARIA.md` (validador, diagnóstico, Web isolada, CI) e `.agents/skills/README.md` (use só as skills pertinentes, nunca todas). `docs/HISTORICO.md` é registro anterior a 06/12/2026: consulte, não obedeça.

## Regras que não podem ser esquecidas

- Respeite o escopo pedido; não comece outra etapa por conta própria.
- Não altere `domain.py`, `calculations.py` nem `esquema.py` (arquivos protegidos).
- Preserve alterações não commitadas que você não fez; nada de `restore`, `reset`, `clean` ou `checkout` sem pedido.
- Um único agente escritor por vez; revisão é somente leitura e feita por quem não implementou. Sem testes ou mutações concorrentes e sem mutação in-place.
- Só dados sintéticos; nunca acesse dados operacionais.
- Commit, push, merge e tag só com autorização do responsável pelo projeto.
- Verificação proporcional ao risco (baixo, médio, alto, tabela no `CLAUDE.md`); relate só o que foi executado, com comando e saída, e distinga teste simulado, teste real, homologação local e remota.
- Ao fim da etapa, atualize `docs/STATUS.md` (e `docs/DECISOES.md`, se houve decisão).

## Observação

Se houver conflito entre este arquivo e o `CLAUDE.md`, vale o `CLAUDE.md`. A descoberta automática deste arquivo e das skills por cada agente não foi homologada por execução; em dúvida, aponte os caminhos acima no pedido.
