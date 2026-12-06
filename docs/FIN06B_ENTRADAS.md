# FIN-06B: cancelamento, correção e retificação de entradas

Serviço: `ServicoMovimentacoes` (`src/casa_v2/aplicacao/movimentacoes.py`). Interface: Movimentações, Histórico, ação por entrada (`tela_financeiro.py`). Estado e evidências: `docs/STATUS.md`. Decisões: D01 e D06 em `docs/DECISOES.md`. Sem mudança de `calculations.py` nem de `esquema.py`; `domain.py` evoluiu na FIN-06B.1 (estorno de entrada e `corrige_id`; pinos em `docs/INVENTARIO.md`).

## Operações

| Operação | Efeito | Data do estorno | Data da nova entrada |
|---|---|---|---|
| Cancelar (06B.1) | estorno integral da entrada | a escolhida, entre a data da entrada e hoje | não há |
| Corrigir (06B.2, `corrigir_entrada`) | estorno integral + nova entrada com `corrige_id`, uma transação | a do pedido | a do pedido |
| Retificar (06B.2, `retificar_entrada`) | idem | a data da entrada original | a do pedido (anterior, igual ou posterior à original) |

## Regras

- Estorno sempre integral e no máximo um por entrada (`entrada: ja estornada`). Nada é apagado.
- Motivo obrigatório. Data futura recusada. Nova entrada só em conta ativa, com meio válido e não anterior à abertura da conta.
- Pedido sem alteração real (mesma conta, meio, valor, descrição e observação, e na retificação a mesma data) é recusado.
- Prévia selada: a confirmação reconstrói o efeito e exige igualdade total com a prévia; revisão ou cabeça da auditoria diferentes, ou outro dia, recusam (`RevisaoDesatualizada`).
- Saldo negativo avaliado em toda data relevante entre o início da janela e hoje, em todas as contas afetadas (`_saldos_temporais.avaliar_contas`). Na retificação a janela começa na data da entrada original. Se algum saldo ficar negativo, exige token de confirmação explícita (checkbox na tela).
- Idempotência por `operation_id` + `request_hash`; ids derivados do `operation_id`. Tipos de auditoria próprios: `cancelar_entrada`, `corrigir_entrada`, `retificar_entrada`.
- No histórico a entrada original aparece como `ESTORNADA`, o estorno como `ESTORNO`, e a sucessora traz `corrige_id`.

## Verificação (risco alto)

Ver `docs/STATUS.md` (seção Verificação da FIN-06B.2). Limites: Flet testado com página simulada, sem homologação em janela real; regressão completa não repetida; oráculo V1 não executado.
