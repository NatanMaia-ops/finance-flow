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
8. **Commit, merge, tag e publicação só com autorização do Rodrigo.** Nada de `git add`, `restore`, `reset`, `clean` ou `checkout` de arquivos sem pedido.

## Como conferir (leitura)

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'mutacao\.py|pytest' }
git branch --show-current; git rev-parse HEAD; git status --short; git diff --cached --name-only
```
