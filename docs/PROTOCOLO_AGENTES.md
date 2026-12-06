# Protocolo de concorrência entre agentes

Fonte principal. As skills e o `CLAUDE.md` apontam para este documento e não repetem as regras.

Origem: durante a M1, um agente executou a versão antiga do harness de mutação (que aplicava mutantes direto na working tree) enquanto outro agente editava e rodava testes no mesmo repositório. O resultado foi um mutante residual (L6 em `recuperacao.py`) e resultados de teste que não podiam ser atribuídos a um estado conhecido da árvore (uma execução de validação falhou na suíte base e o harness acusou o original alterado durante a execução; a causa provável é que um arquivo estava mutado pelo outro agente naquele momento, o que não foi confirmado teste a teste).

## Regras

1. **Um único agente escritor** na working tree principal por vez. Os demais agentes trabalham em modo somente leitura.
2. **A transferência da escrita é explícita**: quem escreve diz que parou e quem recebe confirma. Sem confirmação, quem não tem a escrita não escreve.
3. **Testes de mutação só em snapshot isolado** (`docs/MUTACAO.md`). É proibido rodar versões antigas do harness in-place.
4. **Antes de uma validação crítica** (testes específicos, hashes, mutação, linha de base), conferir a ausência de processos concorrentes (`mutacao.py`, `pytest`) e que o estado Git é o esperado.
5. **Hashes antes e depois** de qualquer teste de mutação. O harness isolado imprime `original INTACTO` ou `ALTERADO`.
6. **Alteração externa inesperada invalida a execução**: se um arquivo mudou durante a validação, o resultado não vale; descartar, investigar e repetir com a árvore estável. Não corrigir, restaurar nem sobrescrever o que outro agente mexeu.
7. **Não encerrar processo de outro agente à força**: pode deixar mutante residual. Interromper de modo cooperativo, ou pedir que o responsável o faça.
8. **Commit, merge, tag e publicação só com autorização do responsável pelo projeto.** Nada de `git add`, `restore`, `reset`, `clean` ou `checkout` de arquivos sem pedido.
9. **Sem testes nem mutações concorrentes**: uma execução de suíte ou de mutação por vez na máquina. Mutação in-place é proibida.
10. **Implementação e revisão são separadas**: quem implementa não faz a revisão independente da própria entrega; o revisor trabalha em modo somente leitura.
11. **Arquivos protegidos** (`domain.py`, `calculations.py`, `esquema.py`) não mudam sem decisão deliberada do responsável pelo projeto (`CLAUDE.md`).

## Identificadores de etapas

Identificadores como `EME-03D` ou `M4.2` são nomes de etapas do projeto e podem aparecer na documentação. Referências internas dos checkpoints dos agentes (SHAs, refs, pastas ou rótulos de snapshots de trabalho que não fazem parte do histórico do repositório) não são publicadas em documentos. Commits do repositório podem ser citados.

## Fluxo de trabalho

1. Ler as instruções pertinentes: `CLAUDE.md`, este protocolo e as skills da tarefa (`.agents/skills/README.md`).
2. Escolher a ferramenta adequada (`docs/FERRAMENTAS_ENGENHARIA.md`); nem toda tarefa exige todas.
3. Antes de implementar, conferir branch, HEAD e `git status` e, se a tarefa mexer em código, a baseline (`scripts/validar.py --modo integridade`, ou o teste direcionado correspondente).
4. Durante o desenvolvimento, só testes direcionados.
5. Regressão completa (`scripts/validar.py --modo completo`) só quando autorizada ou prevista na etapa.
6. Relatório técnico com comando e saída para cada número (formato conciso em `CLAUDE.md`, seção Relatório de entrega; estado em `docs/STATUS.md`).

## Níveis de evidência (declare qual vale)

| Nível | O que prova | O que não prova |
|---|---|---|
| Teste simulado (mocks, git ou pytest falsos, páginas simuladas) | A lógica de orquestração | Integração real |
| Teste real local (Git temporário, subprocesso, banco sintético) | O comportamento no ambiente testado | Outro ambiente ou o CI |
| Homologação local (execução ponta a ponta nesta máquina, janela ou navegador reais) | Funcionamento nesta máquina | CI remoto, cliente |
| Homologação remota (execução real no GitHub Actions) | O workflow no runner | Aceite do cliente |

Análise estática e leitura de código não são homologação.

## Como conferir (leitura)

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'mutacao\.py|pytest' }
git branch --show-current; git rev-parse HEAD; git status --short; git diff --cached --name-only
```
