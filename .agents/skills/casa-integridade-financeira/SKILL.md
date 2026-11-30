---
name: casa-integridade-financeira
description: Preservar integridade financeira e segurança ao implementar ou analisar operações do Casa do Leite V2.
---

# Integridade financeira — Casa do Leite V2

Antes de alterar um fluxo financeiro autorizado, identifique suas regras aprovadas, invariantes e testes nos documentos e serviços relevantes. Use `Decimal` ou centavos inteiros conforme o contrato; não use `float`, não replique arredondamento e não mova regras do domínio para a interface.

Verifique prévias e confirmação explícita quando aplicáveis, revisão obsoleta, `operation_id` e hash do pedido, replay, conflito, falha antes e depois do commit e preservação da auditoria. Não afirme garantias de SQLite além das documentadas em `docs/GARANTIAS.md`. Para revisão financeira ou de persistência, consulte as skills existentes `financial-regression-review` e `sqlite-integrity-review` quando pertinentes.

Respeite as instruções vigentes do projeto sobre domínio, cálculos e schema protegidos; qualquer alteração deve ter autorização aplicável e atualização de evidências exigidas. Use somente dados sintéticos e não acesse `%LOCALAPPDATA%\Casa do Leite`. Uma skill não autoriza operações externas, migrações, commits ou acesso a dados reais.

Verifique a atomicidade das operações e seus efeitos sobre saldos históricos, além da recuperação financeira e da história indeterminada. Preserve idempotência, replay e auditoria. Não modifique domínio, cálculos ou schema protegidos sem autorização específica.

Classificação das operações (cadastrais e financeiras), bloqueios na pendência de histórico e decisões adiadas da M1 (A01 a A07) estão em `docs/M1_FUNDACAO_OPERACIONAL.md`; o protocolo entre agentes, em `docs/PROTOCOLO_AGENTES.md`.
