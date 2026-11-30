---
name: casa-python-implementation
description: Implementar serviços, contratos, exceções e APIs monetárias em centavos do Casa do Leite V2 reaproveitando o domínio protegido e os padrões de aplicação existentes.
---

# Implementação Python — Casa do Leite V2

Modelos: `aplicacao/movimentacoes.py` (prévia e confirmação), `aplicacao/cadastros.py` e `aplicacao/contas_financeiras.py` (cadastros), `aplicacao/pagamentos_funcionarios.py` (token de saldo negativo). Leia o mais próximo antes de escrever.

## Contrato de um serviço de escrita

- API pública em **centavos inteiros** (`type(x) is int`, nunca `bool`, `float` nem `Decimal` livre) com `MAX_CENTAVOS` de `_valores.py`. `Decimal` só dentro do domínio. Não reimplemente arredondamento nem cálculo: use `calculations` e `validate_ledger`.
- Valide o pedido sem consultar o banco, depois decida tudo de novo dentro de `transformar` (cadastro ativo, datas, saldos). A prévia não é confiada.
- Escreva por `RepositorioSqlite.executar` (`BEGIN IMMEDIATE`, replay, `operation_id` com `request_hash`, auditoria, `validate_ledger` antes de gravar). Use `esperado_revisao` e `esperado_cabeca` quando a decisão depende do estado visto. Ids derivados de `uuid5(operation_id, nome)`; `hash_pedido` para o hash.
- Todo `tipo=` novo entra em `TIPOS_CADASTRAIS` (só tabelas cadastrais) ou `TIPOS_FINANCEIROS` em `persistencia/repositorio.py`; um teste exige a classificação.
- Recusa antes da gravação não deixa rastro e não consome o `operation_id`. Cubra isso em teste (revisão, cabeça, registros, auditoria).
- Exceções: `domain.ValidationError` e subclasses; mensagens sem eco de entrada além de 40 caracteres e sem valores reais. Dígitos com `re.ASCII`.
- Datas com `type(d) is date`; relógio injetável (`hoje=`) para testar.

## Estilo e limites

`from __future__ import annotations`, `@dataclass(frozen=True)`, funções curtas, nomes em português como no restante. Sem abstração genérica, sem camada nova, sem refatoração geral. Não altere `domain.py`, `calculations.py` nem `esquema.py` (hashes pinados); mudança de esquema só por migração numerada com `docs/ESQUEMA.md` regenerado.

## Teste primeiro

Escreva o teste que falha antes do código (a skill global `test-driven-development` vale como ciclo). Em conflito com ela, prevalece a regra local: **não apague** código existente nem arquivo de outro agente; se o código já existe, escreva o teste e prove que ele detecta com um mutante no harness isolado.
