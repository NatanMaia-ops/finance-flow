# Funcionários (DEV-01B1)

Cadastro e manutenção de funcionários sobre o SQLite. Código: `src/casa_v2/aplicacao/funcionarios.py`
(`ServicoFuncionarios`). Testes: `tests/test_funcionarios_cadastro.py` e `tests/test_funcionarios_robustez.py`.
Só dados sintéticos. Sem interface.

## 1. Casos de uso

| Caso de uso | Método | Escreve |
|---|---|---|
| Listar | `listar_funcionarios(incluir_inativos=True)` | não |
| Cadastrar | `cadastrar_funcionario(operation_id, nome)` | sim |
| Renomear | `renomear_funcionario(operation_id, funcionario_id, nome, esperado_revisao, esperado_cabeca)` | sim |
| Ativar ou inativar | `alterar_situacao_funcionario(operation_id, funcionario_id, ativo, esperado_revisao, esperado_cabeca)` | sim |

`listar_funcionarios` devolve `ListaFuncionarios(revisao, cabeca, funcionarios)`. A `revisao` e a `cabeca` (cabeça da cadeia
de auditoria) são as do mesmo instantâneo da lista e são os valores a passar, juntos, como `esperado_revisao` e
`esperado_cabeca` ao renomear ou mudar a situação. Cada item traz `id`, `nome`, `ativo` e `rotulo`.

Cada escrita é uma operação do repositório: uma transação (`BEGIN IMMEDIATE`), `validate_ledger` antes do COMMIT, uma
linha em `operacao_registrada`, um elo na cadeia de auditoria e a revisão avança de 1.

## 2. Regras de cadastro e manutenção

- O nome é validado pelo domínio (`domain.Funcionario`): texto obrigatório, aparado, não vazio. A mensagem de erro não
  ecoa o nome.
- O `id` do funcionário é derivado do `operation_id` (`uuid5(operation_id, "funcionario")`): reproduzível e estável
  entre bancos.
- Homônimos são permitidos (cadastro e renomeação). Têm ids distintos e rótulos distintos: `Ana · Ativo (1)`,
  `Ana · Ativo (2)`. A numeração só aparece quando o rótulo se repete.
- Renomear preserva `id`, posição na lista e situação. A lista segue a ordem do cadastro (a do Ledger), nunca por nome
  nem por situação.
- Inativar e reativar preservam o histórico financeiro (obrigações, pagamentos, operações, estornos). Renomear também.
- Não existe exclusão física. O repositório recusa remover funcionário (`MapeamentoError`).
- Pedir a situação que o funcionário já tem é recusado (`ValidationError`), sem escrever. Equivale à "prévia obsoleta"
  da V1.

## 3. Limites e validações

- `nome`: `str`; no máximo 200 caracteres **sobre o texto recebido, antes de aparar** (contrato da V1). `"x"*200 + " "`
  é recusado; `"x"*200` é aceito.
- `operation_id`: UUID canônico (`domain.validate_id`). Valor fora disso levanta `ValidationError` em qualquer das três
  escritas, sem escrever.
- `funcionario_id`: UUID canônico e existente. Inexistente levanta `ValidationError`.
- `ativo`: exige `bool` (`1`, `0`, `"sim"`, `None` são recusados).
- `esperado_revisao`: `int` não negativo; `bool`, `float`, `str` e `None` são recusados.
- `esperado_cabeca`: `str` com 64 hexadecimais minúsculos; qualquer outro valor (inclusive `None`, maiúsculas e
  tamanho diferente) é recusado com `ValidationError`, sem escrever. Os dois valores vêm sempre juntos.
- Toda recusa de validação ocorre sem escrever e sem consumir o `operation_id`: o mesmo id ainda vale depois.

## 4. Renomear para o mesmo nome

Permitido, como na V1. A operação:

- gera um commit válido, uma linha em `operacao_registrada` e um elo de auditoria (`renomear_funcionario`);
- avança a revisão em 1 e a cabeça da cadeia;
- não altera o Ledger (o `digest_ledger` é o mesmo); o detalhe da auditoria registra zero inseridos e zero atualizados;
- vale também quando o nome difere só por espaços nas pontas (`"  Ana "` para quem já é `Ana`).

Repetir o mesmo `operation_id` com o mesmo pedido devolve o resultado anterior sem nova escrita (seção 5).

## 5. Idempotência

- Chave: `operation_id`. Pedido: `request_hash` de `{tipo, campos}`:
  - cadastro: `nome` já aparado (`"Ana"` e `"  Ana "` são o mesmo pedido);
  - renomeação: `funcionario_id` e `nome` aparado;
  - situação: `funcionario_id` e `ativo`.
- Mesmo `operation_id` e mesmo pedido: `Resultado.replay = True`, mesmos `dados` e mesma `revisao`; nenhuma escrita, nem
  linha de auditoria.
- Mesmo `operation_id` com outro pedido (outro nome, outro funcionário, outra situação ou outro tipo de operação):
  `IdempotenciaConflito`.
- Um `operation_id` confirmado num banco que uma restauração descartou não pode ser reutilizado (`OperacaoDescartada`,
  mesmo com outro pedido), a menos que o backup restaurado também o contenha (aí é replay). Durante uma pendência de história
  indeterminada, o cadastro, a renomeação e a mudança de situação **continuam permitidos** (são operações cadastrais);
  só as financeiras ficam bloqueadas (`docs/GARANTIAS.md`, seção 5).
- Ordem das conferências de uma renomeação ou mudança de situação:
  1. O formato e o pareamento da precondição (`esperado_revisao` e `esperado_cabeca`, sempre juntos) são validados
     **antes** de qualquer consulta. Precondição incompleta ou malformada é recusada, inclusive numa repetição
     (`ValidationError` no serviço; `RepositorioError` se chegar ao repositório), sem escrever.
  2. Depois vem a consulta de repetição. Uma operação já confirmada, com precondição válida mas obsoleta, devolve o
     replay em vez de `RevisaoDesatualizada`.
  3. Só para operação nova, a revisão e a cabeça são comparadas com as atuais, dentro da transação.
- Resultado incerto (falha depois do COMMIT): a operação vale. Repetir o mesmo pedido, na mesma conexão ou depois de
  reabrir o banco, devolve replay.

## 6. Revisão obsoleta

Renomear e mudar a situação exigem o estado que a pessoa viu: a `revisao` e a `cabeca` da cadeia de auditoria, conferidas
juntas dentro da transação. Se o banco avançou (nesta ou em outra conexão), a operação levanta `RevisaoDesatualizada` e
não escreve; o `operation_id` não é consumido. Depois de reler a lista, a mesma operação com a prévia nova passa.
`esperado_revisao` e `esperado_cabeca` são pré-condição e **não** entram no `request_hash`. O cadastro não exige prévia.

A revisão sozinha não identifica um estado: depois de restaurar um backup, a revisão volta a um número já usado, com
outro conteúdo (a restauração faz `revisao = revisao do backup + 1`). A cabeça é o hash do histórico inteiro e muda, então
uma prévia anterior à restauração é recusada mesmo quando a revisão coincide
(`tests/test_restauracao_identidade.py`).

## 7. Compatibilidade e diferenças intencionais em relação à V1

Mantido da V1 (comportamento fixado nos testes e nos comentários do código): validação de nome do domínio (cópia literal);
limite de 200 caracteres sobre o texto recebido; homônimos permitidos, com rótulo numerado; renomear para o mesmo nome
permitido; ordem da lista é a do cadastro; situação igual à atual recusada.

Diferenças intencionais:

- Id do funcionário derivado do `operation_id`, para repetição segura (a V1 não tem `operation_id`).
- `esperado_revisao` explícito, no lugar da prévia obsoleta da V1.
- Sem exclusão física.
- Idempotência e auditoria encadeada do repositório SQLite, inexistentes na V1.

Esta lista foi montada a partir do código da V2 e dos testes; não houve nova comparação linha a linha com o código da V1.

## 8. Limitações

- Pagamentos de funcionários estão implementados no DEV-01B2 (`docs/PAGAMENTOS_FUNCIONARIOS.md`); estornos e histórico por
  funcionário, no DEV-01B3 (`docs/ESTORNOS_FUNCIONARIOS.md`). Correção de pagamento e interface **não** estão implementados
  (a interface é do DEV-01B4).
- Não há política de acesso, de lote nem de importação.
- A interrupção real dos testes usa `os._exit`: não prova perda de energia nem falha de disco (ver `docs/GARANTIAS.md`).

## Provas

- Falha antes do COMMIT (em todos os ganchos), falha depois do COMMIT e interrupção real do processo em cada um dos 72
  pontos de 4 escritas (cadastro, renomeação, situação, renomeação para o mesmo nome), com auditoria conferida:
  `tests/test_funcionarios_robustez.py`.
- Prova por mutação das regras novas: `python -B tests\medidas\mutacao.py --funcionarios` (10 mutantes, preserva os bytes
  originais do arquivo e confere a restauração).
- Precondição por revisão e cabeça, geração monotônica e nomes de backup (DEV-01B0.1):
  `tests/test_restauracao_identidade.py` e `python -B tests\medidas\mutacao.py --b01` (12 mutantes).
