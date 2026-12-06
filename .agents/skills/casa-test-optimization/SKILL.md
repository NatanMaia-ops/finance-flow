---
name: casa-test-optimization
description: Selecionar testes por impacto e gates proporcionais ao risco, com regressão completa nos checkpoints previstos ou autorizados, sem reduzir garantias financeiras.
---

# Validação progressiva — Casa do Leite V2

Selecione testes pelo comportamento do diff, seus consumidores e invariantes; registre risco, justificativa, testes selecionados e limites. O nome do arquivo é pista, não regra automática. As instruções do pedido e os gates do projeto prevalecem. Segurança de execução, hashes e mutação isolada estão em casa-testes-regressao e docs/PROTOCOLO_AGENTES.md.

## Política por risco

- **Baixo:** testes diretamente relevantes; verificação visual quando for critério aplicável. Mutação e regressão completa não são automáticas.
- **Médio:** testes do comportamento, fronteiras e recusas, regressão adjacente e consumidores efetivamente afetados. Mutação seletiva quando houver justificativa ou exigência da etapa.
- **Alto:** testes das invariantes financeiras e de persistência afetadas, histórico, falhas e recusa sem escrita; atomicidade, idempotência, replay, compatibilidade, backup, recuperação e falhas injetadas quando aplicáveis. Execute mutação localizada em regras críticas novas ou alteradas, salvo justificativa registrada e evidência alternativa adequada. Não enfraqueça gates financeiros.
- **Regressão completa:** execute nos checkpoints obrigatórios ou quando o impacto cruzado justificar, somente se autorizada ou prevista na etapa. Use scripts/validar.py conforme docs/FERRAMENTAS_ENGENHARIA.md. Não repita campanhas por hábito.

Quando aplicável e viável, demonstre que um teste novo falha antes da correção e passa depois. Para escolher mutação, consulte o mapeamento de arquivos e grupos em tests/medidas/mutacao.py e docs/MUTACAO.md como referência, sem disparar campanhas apenas pelo nome do arquivo. Cada trecho-alvo deve ser identificado de forma inequívoca, sem correspondências múltiplas ou ambíguas. As regras obrigatórias de CLAUDE.md prevalecem sobre a classificação de risco: a proporcionalidade define o escopo e a frequência adicionais, sem dispensar prova por mutação quando o protocolo a exige.

Confirme hashes protegidos e drift do esquema quando pertinentes e mantenha exigências explícitas da tarefa. Testes e mutação não devem concorrer com outras execuções; mutação só no harness isolado. Não instale dependências nem use dados operacionais.

## Evidência e custos

Resultados anteriores podem ser reutilizados somente se código, testes, configuração, dependências, ferramentas e ambiente relevantes corresponderem à execução registrada. Compare hashes e identifique escopo, comando e resultado original; mudanças capazes de afetar a conclusão exigem nova execução pertinente. Marque como evidência reutilizada, nunca como execução atual. Alteração externa inesperada invalida a execução conforme o protocolo.

Registre falhas e **SKIP** com motivo e impacto; skip nunca é PASS. O oráculo V1 depende de CDL_ENGINE_ROOT e deve ser distinguido de testes sem ele. Meça antes de otimizar tempo; não remova testes legítimos nem enfraqueça asserções.
