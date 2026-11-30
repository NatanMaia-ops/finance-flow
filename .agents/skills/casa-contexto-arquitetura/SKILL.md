---
name: casa-contexto-arquitetura
description: Investigar arquitetura, contratos e estado atual do Casa do Leite V2 para orientar uma alteração ou explicar o projeto.
---

# Contexto e arquitetura — Casa do Leite V2

Confirme as instruções locais, a branch, o HEAD e o estado Git antes de uma mudança; preserve arquivos existentes, inclusive não rastreados. Leia o README, os documentos pertinentes e os arquivos efetivamente envolvidos; compare documentação histórica com a implementação atual e assinale divergências.

Siga o fluxo da interface para adaptadores, serviços, domínio e persistência apenas na medida necessária à tarefa. O domínio concentra as regras financeiras; a interface apresenta e orquestra, sem SQL direto. Identifique dependências, contratos, pontos de integração e limites antes de propor alterações. Não presuma que uma regra documentada está implementada.

Consulte projetos legados somente quando a tarefa e as instruções locais permitirem; não acesse dados operacionais ou o diretório protegido do aplicativo. Relate evidências, hipóteses e lacunas sem transformar uma investigação em autorização de escrita.

Consulte seletivamente os arquivos relevantes, evitando leituras desnecessárias de todo o repositório. Priorize a reutilização de contratos, componentes e serviços existentes; evite refatorações gerais quando uma alteração delimitada resolver a tarefa.

O estado do projeto vem do `CLAUDE.md` e dos `docs/` do módulo (`M1_FUNDACAO_OPERACIONAL.md`, `MOVIMENTACOES.md`, `CONSULTAS_FINANCEIRAS.md`, `GARANTIAS.md`); a convivência entre agentes está em `PROTOCOLO_AGENTES.md`. Para decidir escopo e encerramento use `casa-mvp-delivery`; para escrever serviços, `casa-python-implementation`.
