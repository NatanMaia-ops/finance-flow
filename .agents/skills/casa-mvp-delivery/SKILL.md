---
name: casa-mvp-delivery
description: Conduzir o Casa do Leite V2 para a entrega do MVP, limitando escopo, reaproveitando o que existe e fixando condições objetivas de encerramento. Usar ao planejar, fatiar ou decidir se uma etapa terminou.
---

# Entrega do MVP — Casa do Leite V2

O objetivo é a rotina financeira do cliente funcionando, não um ERP. A interface definitiva tem cinco áreas: quatro operacionais (Início, Movimentações, Pendências e Cadastros) e uma administrativa (Sistema, com o backup). O estado atual vem do `CLAUDE.md` e dos `docs/` do módulo; não repita números de teste de memória.

## Como decidir o escopo

1. Escreva os critérios de aceite antes de codar, em frases verificáveis (entrada, recusa, resultado). Se não der para verificar, não é critério.
2. Procure o que já existe (serviço, consulta, adaptador, teste) antes de criar. Um módulo ou tela novos só com necessidade demonstrada.
3. Fatie em partes pequenas que se validam sozinhas; valide cada parte com testes específicos (`casa-test-optimization`).
4. Regra de negócio não contemplada: pergunte só sobre ela, com uma recomendação, e continue o resto. Não decida por conta própria.
5. Dívida técnica fora do critério de aceite é registrada (decisão, motivo, quando reavaliar) e adiada. Não refatore em geral nem abra uma auditoria nova sem um problema concreto.

## Análise de impacto

Antes de implementar, registre o escopo e os critérios de aceite. Examine o diff e os arquivos novos ou modificados, seus consumidores e dependências efetivamente atingidos, as invariantes financeiras e de dados e as skills necessárias. Classifique pelo comportamento, não pelo nome do arquivo:

- **Baixo:** apresentação, mensagens e alterações sem efeito financeiro.
- **Médio:** serviços, consultas, cadastros e fluxos de aplicação.
- **Alto:** efeitos sobre saldos, Ledger, auditoria, esquema, migração, backup ou recuperação.

Uma alteração na interface que mude valores, confirmação ou ações financeiras não é automaticamente de baixo risco. Registre a justificativa e reclassifique quando o escopo ou as dependências mudarem. Use casa-test-optimization para selecionar validações e increment-review para revisão independente quando exigida pelo risco ou pela etapa.

## Condição de encerramento

A etapa termina quando os critérios de aceite têm evidência adequada, os gates aplicáveis estão satisfeitos e o relatório registra testes, skips e limitações. Selecione testes e mutação por impacto conforme casa-test-optimization; execute regressão completa nos checkpoints obrigatórios ou quando o impacto cruzado exigir, respeitando a autorização da etapa. Preserve hashes protegidos, drift e demais gates financeiros quando aplicáveis. A revisão independente segue o protocolo e os critérios da etapa; não comece outra etapa nem faça commit sem pedido.

## O que nunca é cortado por prazo

Integridade financeira (domínio protegido, centavos inteiros, atomicidade, idempotência, auditoria), dados sintéticos, protocolo de um único escritor e mutação somente no harness isolado. Simplificar é cortar funcionalidade, não garantia.

Ordem natural: domínio e serviço, depois adaptadores puros, depois a tela (`casa-ux-workflow`, `casa-flet-ui`). A tela só chama serviços que já têm teste.
