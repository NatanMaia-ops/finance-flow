---
name: increment-review
description: Fazer revisao independente de incrementos do Casa do Leite V2 (qualquer etapa: DEV-01, M1, M2...) antes de testes, commits ou passagem de etapa. Use para avaliar diffs, criterios de aceite e prontidao para aprovacao.
---

# Revisão de incremento — Casa do Leite V2

## Objetivo
Revisar um incremento com parecer verificável, estritamente limitado ao escopo, separando defeitos bloqueantes de melhorias opcionais. **Por padrão, análise somente leitura.**

## Entrada esperada
Escopo autorizado, HEAD esperado, código/arquivos afetados, critérios de aceite, testes e relatório de execução se houver. Se algum item não estiver disponível, assinalar lacuna em vez de inventá-lo.

## Ordem e proporcionalidade

Comece pelo contrato do incremento, depois inspecione o diff completo e os arquivos novos, dependências efetivamente afetadas, invariantes pertinentes e testes e evidências. Preserve decisões aprovadas; reabra somente com fatos novos ou mudança de premissas. Na revisão de correções, comece pelo delta e efeitos adjacentes; não repita auditoria integral sem justificativa técnica.
## Procedimento
1. Confirmar workspace `C:\Projetos\Casa-do-Leite-V2`, branch, HEAD e `git status`. Se estiver na janela do Excel ou houver divergência relevante, interromper operações de escrita.
2. Ler `CLAUDE.md` e `AGENTS.md` se existentes. Nenhuma skill substitui instruções locais ou autorizações expressas.
3. Inventariar diffs rastreados, arquivos não rastreados e eventuais mudanças existentes antes da tarefa. **Nunca apagar, substituir, resetar ou limpar arquivos alheios ao incremento.**
4. Inspecionar interfaces e fluxo dos arquivos envolvidos; verificar critérios de aceite reais contra código e testes (não apenas nomes de testes).
5. Identificar possíveis regressões, entrada inválida, idempotência, tratamento de falhas, consultas SQLite, atomicidade, documentação e compatibilidade quando relevantes. Chamar `financial-regression-review` ou `sqlite-integrity-review` conceitualmente se a tarefa exigir, mas não delegar nem executar automaticamente.
6. Classificar achados: BLOQUEADOR (impede aceite), RESSALVA (limite ou risco que pode ser aceito) e MELHORIA OPCIONAL (pode ser adiada). Cada bloqueador deve identificar arquivo ou componente, cenário reproduzível ou demonstrado, impacto, evidência e correção mínima. Não promover hipótese sem evidência a bloqueador.
7. Não executar testes nem editar arquivos se a tarefa for só inspeção. Se testes forem autorizados, rodar os específicos e depois a suíte aplicável, sem instalar dependências e usando apenas ambientes e dados sintéticos autorizados.
8. Verificar que domínio e schema protegidos não mudaram, ou que toda mudança necessária tem aprovação específica. Não usar métricas de teste antigas como resultado atual.
9. Nunca realizar commit/push/merge/rebase/tag, configurar remoto nem apagar evidências sem permissão específica. Nunca acessar, abrir, listar, inspecionar, modificar ou realizar qualquer operação em `%LOCALAPPDATA%\Casa do Leite`. Essa restrição é absoluta no escopo deste projeto.

## Formato do parecer
1. **Decisão:** APROVADO / APROVADO COM RESSALVAS / NÃO APROVADO / NÃO VERIFICÁVEL.
2. **Escopo realmente inspecionado** e evidências com localização.
3. **Tabela de critérios:** requisito, cobertura, resultado, lacuna.
4. **Problemas:** prioridade, impacto, localização, correção mínima.
5. **Testes:** executados versus não executados, números e falhas, sem inferir resultados.
6. **Integridade:** hashes, banco, estado Git, legado preservado.
7. **Próxima ação delimitada:** o menor passo seguro e o que necessita de autorização.

## Atenção
Não confundir aprovação técnica em relatório com permissão para executar uma mudança. Ao avaliar algo ainda não testado, dizer "inspeção estática favorável" e solicitar validação antes de recomendar commit.

Concorrência: antes de validar, confira processos concorrentes e o estado Git conforme `docs/PROTOCOLO_AGENTES.md`; revisor trabalha em modo somente leitura e não aceita resultado de execução com alteração externa inesperada. Mutação, quando autorizada, só no harness isolado (`docs/MUTACAO.md`).

Mudanças em `scripts/` ou `.github/workflows/`: confira contra `docs/FERRAMENTAS_ENGENHARIA.md` e distinga teste simulado, teste real, homologação local e homologação remota (`docs/PROTOCOLO_AGENTES.md`); análise estática não é homologação do CI.

Proporção (MVP, `casa-mvp-delivery`): revise contra os critérios de aceite da etapa e só levante o que é problema concreto de integridade, regressão ou escopo. Imperfeição arquitetural sem impacto é MELHORIA OPCIONAL e vai para o registro de dívidas, não reprova. Não abra novo ciclo de auditoria sem um problema concreto. Para afirmar sucesso, use a disciplina de `verification-before-completion` (evidência fresca ou evidência reutilizada declarada, conforme `casa-test-optimization`).
