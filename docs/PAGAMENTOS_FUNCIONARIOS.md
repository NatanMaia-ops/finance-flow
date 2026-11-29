# Pagamentos de funcionários (DEV-01B2)

Implementação das regras P1 a P6 de `docs/REGRAS_FUNCIONARIOS.md`. Código: `src/casa_v2/aplicacao/pagamentos_funcionarios.py`
(`ServicoPagamentosFuncionarios`). Testes: `tests/test_pagamentos_funcionarios.py`. Prova por mutação:
`python -B tests\medidas\mutacao.py --b2` (29 mutantes). Só dados sintéticos. Estorno (E1 a E5) e histórico existem desde o
DEV-01B3 (`docs/ESTORNOS_FUNCIONARIOS.md`); a interface não existe (B4).

## 1. Fluxo

1. `previa_pagamento(funcionario_id, conta_id, meio_id, categoria_id, data, valor_centavos, observacao="")` não escreve.
   Valida, calcula e devolve `PreviaPagamento`.
2. `registrar_pagamento(operation_id, previa, confirmacao=None)` escreve de forma atômica, uma única vez por `operation_id`.

O "hoje" vem de um relógio local injetável (`hoje=`, padrão `date.today`); o carimbo da `Operacao` vem de `agora=` (ISO 8601
com fuso, padrão UTC). O relógio tem de devolver `date`.

## 2. O que a prévia traz

Todos os valores monetários da interface são **centavos inteiros** (`int`); nunca `float`. O cálculo usa `Decimal` do domínio
e `calculations.saldo_real` / `cheques_a_compensar`, sem reimplementar regra.

| Campo | Significado | Regra |
|---|---|---|
| `saldo_real_hoje_centavos` | saldo real da conta hoje, antes do pagamento | |
| `saldo_projetado_hoje_centavos` | saldo real de hoje menos o valor | P2: referência principal |
| `saldo_projetado_na_data_centavos` | saldo real na data do pagamento menos o valor | P3: informação adicional |
| `cheques_a_compensar_hoje_centavos` | cheques emitidos e ainda não compensados | P6: separados |
| `exige_confirmacao` | saldo projetado de hoje **menor que zero** | P1: zero não exige |
| `token_confirmacao` | SHA-256 que amarra a confirmação; `None` se não exige | |
| `referencia`, `revisao`, `cabeca` | "hoje" usado e o estado (revisão e cabeça da auditoria) do mesmo instantâneo | |

Cheques a compensar não entram no saldo real, não entram na projeção e não disparam o aviso. O saldo na data só informa:
um retroativo que fica negativo na data, mas positivo hoje, não exige confirmação.

## 3. Regras recusadas (sempre sem escrever)

- Data futura (P5). Data anterior à abertura da conta (P4). Retroativo desde a abertura até hoje é permitido.
- Valor que não é `int` positivo de até 99.999.999.999.999 centavos (999999999999,99, o limite do domínio). `bool`, `float` e
  texto são recusados.
- Ids que não são UUID canônico; funcionário, conta, meio ou categoria inexistentes; `data` que não é `date`
  (`datetime` é recusado); observação que não é texto de até 500 caracteres (limite técnico).
- Meio de cheque (`domain.meios_com_indicio_de_cheque`) e meio exclusivo de entrada.
- **Decisão conservadora, fora das regras aprovadas:** funcionário, conta, meio ou categoria **inativos** são recusados. As
  regras aprovadas só dizem que funcionário inativo pode ter pagamento estornado (E5); não tratam de pagar a inativo. Falha
  fechado até o responsável pela validação de negócio decidir. Se a decisão for outra, é uma linha em `_analisar`.

## 4. Confirmação de saldo negativo

**Política de saldo (provisória, depende de validação de negócio).** O "saldo" das regras P1 a P3 é interpretado como o saldo
real projetado **da conta selecionada** (`calculations.saldo_real` da conta), não o consolidado. A confirmação é determinada por
esse saldo: o saldo consolidado das outras contas **não** elimina a necessidade de confirmação (há teste: a conta escolhida fica
negativa e o consolidado continua positivo). As regras aprovadas dizem só "saldo"; esta é uma leitura, não uma regra aprovada.

O token é `SHA-256` de `{pedido, referencia, saldo_projetado_hoje, revisao, cabeca}`: amarra o pedido (funcionário, conta,
meio, categoria, data, valor, observação), a conta, a data de referência, a projeção e o estado consultado. **Amarra; não
autentica**: não há chave, e quem conhece o pedido e o estado calcula o mesmo valor. A confirmação é o ato de a interface
repassar o token da prévia depois de o operador ver o aviso.

Na execução, dentro da transação de `executar`:
1. a precondição (revisão e cabeça da prévia) é conferida; se o estado mudou, `RevisaoDesatualizada` e nada é gravado;
2. o dia é conferido: se `hoje` mudou desde a prévia, `RevisaoDesatualizada`;
3. **tudo é recalculado do Ledger** (entidades, datas, saldos e se exige confirmação). Os campos `exige_confirmacao`,
   `saldo_*` e `token_confirmacao` da prévia recebida **não são confiados**: uma prévia forjada dizendo "não exige" não engana;
4. se exige, o token recebido tem de ser igual ao recomputado, senão `ConfirmacaoDeSaldoNegativoInvalida`. Um booleano, texto
   fora do formato ou token de outra prévia (outro valor, data ou conta) é recusado;
5. se não exige, um token recebido é ignorado.

## 5. O que é gravado e como

Um pagamento avulso de funcionário, na estrutura que o domínio já valida: uma `Obrigacao` técnica
(`natureza="pagamento_avulso_funcionario"`, sem fornecedor, valor, data de origem e vencimento iguais aos do pagamento), o
`Pagamento` (com `operacao_id`) e a `Operacao` (tipo, versão 1, `requisicao_hash`, vínculos e `criado_em`). Os ids vêm do
`operation_id` por `uuid5`: reproduzíveis. Nenhuma tabela ou campo novo foi necessário; domínio e schema não mudaram. As decisões provisórias do serviço
(seções 3, 4 e 7) são regras de serviço ainda não validadas pelo negócio, não mudanças de domínio.

## 6. Integração com o B0

- Idempotência por `operation_id` e `request_hash`: replay devolve o resultado persistido e não duplica o pagamento. O
  `request_hash` cobre o pedido, **não** a prévia nem a confirmação. O replay vem antes de tudo: devolve o resultado mesmo com
  a prévia obsoleta e sem confirmação.
- Mesmo `operation_id` com outro pedido: `IdempotenciaConflito`.
- Id descartado por restauração: `OperacaoDescartada`. Prévia anterior a uma restauração é recusada mesmo com a revisão
  coincidente (a cabeça é outra).
- Tipo `registrar_pagamento_funcionario` classificado em `TIPOS_FINANCEIROS`: bloqueado durante a pendência de história
  indeterminada (`HistoriaPendente`). A **prévia** continua disponível (é consulta). A guarda do B0 contra alteração financeira
  sob tipo cadastral segue intacta (testada com a estrutura completa de um pagamento de funcionário).
- Atomicidade: falha em qualquer ponto antes do COMMIT não deixa rastro e o `operation_id` volta a valer; falha depois do COMMIT
  vale e a repetição é replay (testado nos 18 pontos de `executar`).

## 7. Limitações e pendências

- **Não há deduplicação semântica:** dois pagamentos iguais com `operation_id` diferentes são dois pagamentos. A identidade é o
  `operation_id`.
- O token não autentica ninguém; a liberação de história indeterminada também não (`docs/GARANTIAS.md`, seção 5).
- O saldo só é avaliado hoje e na data do pagamento, como aprovado; saldos de datas intermediárias não são verificados.
- Funcionário, conta, meio e categoria inativos são recusados por decisão conservadora (seção 3), a confirmar.
- Saldo por conta, não consolidado (seção 4), a confirmar com o negócio.
- Limite técnico de 500 caracteres na observação e invalidação da prévia quando o dia muda: decisões provisórias.
- Se o dia muda entre a prévia e a confirmação, a prévia é obsoleta (mesmo sem saldo negativo): é preciso gerar outra.
- Correção de pagamento (`correcao_pagamento_funcionario` existe no domínio, sem caso de uso), listagens e interface não
  existem. Estorno e histórico por funcionário são do B3 (`docs/ESTORNOS_FUNCIONARIOS.md`); a interface é do B4.
- O custo de cada escrita inclui a leitura de recuperação do B0 (`docs/GARANTIAS.md`, seção 5) e o recálculo de saldo com o
  Ledger inteiro; nenhum dos dois foi medido para o volume do B2.
