---
name: sqlite-integrity-review
description: Revisar schema SQLite, entidades, relacionamentos, transacoes, idempotencia, auditoria e restauracao do Casa do Leite V2. Use quando houver mudanca de persistencia, modelagem, pagamento, estorno, backup ou recuperacao.
---

# Revisão de integridade SQLite — Casa do Leite V2

## Objetivo
Avaliar uma proposta ou alteração da V2 com foco em integridade de dados e menor complexidade suficiente. **Revisão por padrão; não implementar sem autorização explícita.**

## Contexto e fronteiras
- Projeto alvo esperado: `C:\Projetos\Casa-do-Leite-V2` (Windows), execução local em um computador, Python + SQLite.
- Ler as instruções reais do projeto (`CLAUDE.md`, `AGENTS.md` se existir), documentos de schema/garantias e o código pertinente; não presumir que caminhos e contratos relatados continuam iguais.
- Não acessar nem listar `%LOCALAPPDATA%\Casa do Leite`.
- Projetos Excel, Flet POC e Ciclo A são apenas referências de leitura quando a tarefa permitir. Não ler dados operacionais nem usar dados reais.
- Não mudar schema, persistência, domínio protegido, arquivos ou configuração por iniciativa própria. Não fazer commit/push/tag/rebase/merge, apagar ou limpar sem autorização específica.

## Fluxo de revisão
1. Confirmar diretório, branch, HEAD, `git status` e escopo autorizado; reportar desvios antes de atuar. Preservar arquivos rastreados e não rastreados, mesmo quando não fazem parte da tarefa.
2. Inventariar apenas as tabelas, entidades e operações relacionadas ao incremento. Registrar atributos, tipos, PK/FK, cardinalidades, unicidade, `CHECK`, triggers e comportamento `STRICT` efetivamente existentes.
3. Seguir cada operação do serviço até a transação SQLite: validações, consulta, gravações, COMMIT, auditoria e tratamento de exceções. Verificar atomicidade e ausência de gravação em recusas.
4. Examinar idempotência por `operation_id`: replay do mesmo pedido, conflito com payload divergente, falhas antes/depois do COMMIT, reapertura do banco. Distinguir hash do pedido, identificador da operação e IDs dos fatos.
5. Para pagamentos/estornos, comparar os fatos gerados com os invariantes do domínio financeiro, sem recomendar float para valores monetários.
6. Para backup/restauração, examinar testemunha de rollback, perda de histórico externo, restaurações sucessivas e reutilização de IDs descartados. Não afirmar proteção total em caso de perda simultânea de banco e evidência externa.
7. Avaliar soluções por segurança, integridade, confiabilidade, manutenção, escalabilidade proporcional a um computador, compatibilidade e custo de complexidade. Propor a menor alteração que resolve um risco demonstrado.
8. Planejar testes com bancos e IDs sintéticos; usar suítes existentes, inclusive falhas injetadas e morte de processo quando relevante. Não executar testes destrutivos ou alterar banco operacional.

## Saída obrigatória
- **Escopo examinado e evidências:** caminhos, funções, schema e testes efetivamente inspecionados.
- **Modelo observado:** tabelas/campos/relações relevantes; marcar como hipótese o que não foi verificado.
- **Achados:** bloqueante, relevante, opcional; explicar cenário de falha e consequência.
- **Alteração mínima proposta:** arquivos, migração necessária ou não, riscos de compatibilidade.
- **Matriz de testes e critérios de aceite.**
- **Limitações:** o que não foi verificado; status final do Git se acessível.

## Regras de parada
- Se tarefa exigir escrita não autorizada, expor dados reais ou modificar legado, não executar; relatar necessidade de autorização.
- Se uma migração for indispensável, preparar proposta e rollback, mas aguardar aprovação.
- Toda alteração de schema depende de, cumulativamente: migração numerada; `docs/ESQUEMA.md` atualizado a partir do código; teste de drift aprovado; autorização específica. Sem os quatro, não propor como pronta e não criar a migração (ver `CLAUDE.md`, seção Persistência).
