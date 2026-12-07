# Fundação operacional (M1)

Estado: implementada na working tree da branch `feature/dev-01c2-consultas-financeiras`, **ainda não commitada**. Linha de base e provas por mutação registradas na seção 6 (M1-R1.4, 30/11/2026). Não é produto nem está pronta para produção. Só dados sintéticos.

A M1 cria os cadastros e as configurações que as operações financeiras seguintes (M2 em diante) vão exigir. Ela não registra pagamento, não corrige pagamento, não faz estorno parcial e não cria fluxo de escrita de fornecedores ou cheques. Nenhum arquivo protegido (`domain.py`, `calculations.py`, `esquema.py`) foi alterado e não há mudança de esquema SQLite: tudo é gravado em tabelas que já existiam (`operacao_registrada`, `auditoria` e as tabelas do Ledger).

## 1. O que foi implementado

| Capacidade | Módulo | Operações |
|---|---|---|
| Início da operação (data única e imutável) | `aplicacao/configuracao.py`, `ServicoConfiguracaoOperacao` | `configurar_inicio_operacao`, `obter_inicio_operacao`, `exigir_inicio_operacao` |
| Fornecedores | `aplicacao/cadastros.py`, `ServicoFornecedores` | listar, cadastrar, renomear, alterar situação |
| Categorias | `aplicacao/cadastros.py`, `ServicoCategorias` | listar, cadastrar, renomear, alterar situação |
| Oito meios de pagamento padrão | `aplicacao/cadastros.py`, `ServicoMeiosPagamento` | `listar_meios`, `inicializar_meios_padrao` |
| Contas financeiras | `aplicacao/contas_financeiras.py`, `ServicoContasFinanceiras` | `listar_contas`, `previa_abertura_conta`, `abrir_conta`, `renomear_conta`, `alterar_situacao_conta` |
| Helper monetário compartilhado | `aplicacao/_valores.py` | `centavos_de_decimal`, `decimal_de_centavos`, `MAX_CENTAVOS` |

**Início da operação.** Grava uma única operação auditada com `data_inicio_operacao`, sem alterar o Ledger, sem tabela nova e sem tocar `meta.data_corte`. A data não pode ser futura (relógio injetável). Uma segunda configuração com outro `operation_id` é recusada (`inicio_operacao: ja configurada`); repetir o mesmo `operation_id` e pedido devolve o replay. `obter_inicio_operacao` lê a operação conferindo a cadeia de auditoria, o formato canônico da data e a correspondência do `request_hash`; divergência levanta `CadeiaInvalida`.

**Fornecedores e categorias.** O nome é aparado, obrigatório e limitado a 200 caracteres (o limite olha o texto como veio, antes de aparar). O `id` deriva do `operation_id` (`uuid5`). Renomear e alterar situação exigem `esperado_revisao` e `esperado_cabeca` (a visão que o chamador viu). Alterar para a situação que o item já tem é recusado.

**Meios de pagamento padrão.** Oito meios com classificação explícita, nunca `indeterminado`: PIX, Dinheiro, Cartão de débito e Cartão de crédito (natureza `ambos`, tipo `comum`); Boleto, Transferência e Outro (`saida`, `comum`); Cheque (`saida`, `cheque`). A inicialização é idempotente por **nome** (sem distinguir maiúsculas): um nome que já existe é pulado e listado em `ja_existentes`, sem reclassificar (ver A01).

**Contas financeiras.** A abertura é em duas etapas: `previa_abertura_conta` valida e devolve revisão, cabeça e a data de referência; `abrir_conta` grava com essa precondição. Exige início da operação configurado. Tipo `caixa` ou `banco` (maiúsculas e espaços normalizados); saldo inicial em centavos inteiros, não negativo e até `MAX_CENTAVOS`; data de abertura nem futura nem anterior ao início da operação e, havendo `data_corte`, igual a ela. Se o dia mudou entre a prévia e a gravação, a operação é recusada (`RevisaoDesatualizada`). A data de abertura **não muda** depois. O saldo inicial só muda por `corrigir_saldo_inicial` (RC-04, com prévia de impacto, motivo e auditoria; ver `docs/STATUS.md`). Renomear e alterar situação seguem o mesmo padrão cadastral, com precondição de revisão e cabeça.

**Helper monetário.** `_valores.py` concentra a conversão entre `Decimal` (domínio) e centavos inteiros (aplicação e interface). `centavos_de_decimal` recusa o que não é `Decimal`, o não finito e o que não tem exatidão de centavos. `pagamentos_funcionarios.py` passou a importá-lo, mantendo os nomes `_centavos`, `_decimal` e `MAX_CENTAVOS`, de modo que C1 e C2 continuam importando o mesmo que antes.

## 2. Classificação das operações e bloqueio na pendência

Definida em `persistencia/repositorio.py` (`TIPOS_CADASTRAIS`, `TIPOS_FINANCEIROS`, `TABELAS_CADASTRAIS`).

Cadastrais (permitidas durante a história indeterminada): os de funcionário, `cadastrar`, `renomear` e `alterar_situacao` de **fornecedor** e de **categoria**, e a liberação. Durante a pendência, uma operação cadastral só pode alterar as tabelas `funcionario`, `fornecedor` e `categoria` (`TABELAS_CADASTRAIS`); tocar qualquer outra recusa com `HistoriaPendente`, sem gravar nada.

Financeiras (**bloqueadas** durante a pendência): as anteriores, mais `configurar_inicio_operacao`, `inicializar_meios_padrao`, `abrir_conta_financeira`, `renomear_conta_financeira` e `alterar_situacao_conta_financeira`. Conta e meio ficam bloqueados porque o saldo e a interpretação de cheque afetam o dinheiro; fornecedor e categoria não. O teste `test_todo_tipo_de_operacao_da_aplicacao_esta_classificado` exige que todo tipo literal da camada de aplicação esteja em um dos dois conjuntos, e que eles não se sobreponham.

## 3. Idempotência, replay, revisão e cabeça

Toda escrita passa por `RepositorioSqlite.executar`, em uma transação `BEGIN IMMEDIATE`. A ordem é: replay do mesmo `operation_id` (com `IdempotenciaConflito` se o pedido mudou), id descartado, bloqueio por pendência, precondição de revisão e cabeça, trava do início da operação (uma vez só), `validate_ledger` e só então a gravação do Ledger, da auditoria e da revisão. A recusa em qualquer ponto antes da gravação não grava nada e **não consome o `operation_id`**: o mesmo id serve depois, com um pedido válido. O início da operação não pode alterar o Ledger (`RepositorioError` se alterar).

## 4. Invariantes preservadas

Dinheiro em `Decimal` no código e em centavos inteiros no banco, sem `float`. A regra do corte (`conta.data_abertura == data_corte`) e as demais regras de integridade ficam no domínio (`validate_ledger`), sem duplicação na aplicação além das prévias, que existem só para recusar mais cedo e com mensagem melhor. O teste `test_previa_forjada_com_data_fora_do_corte_e_recusada_na_gravacao_sem_deixar_rastro` (`tests/test_contas_financeiras.py`) mostra que contornar a prévia não passa pelo commit: nada muda em revisão, cabeça, contas, `operacao_registrada` e auditoria, e o `operation_id` continua utilizável.

## 4.1 Decisões e dívidas da auditoria M1-R1.2A

| Achado | Decisão | Quando reavaliar |
|---|---|---|
| A01: meio pré-existente com nome padrão e tipo divergente (por exemplo "Cheque" `comum`) não é reclassificado | Adiado. Só nasce fora dos serviços públicos (não há serviço público que o crie divergente). Não reclassificar meio com histórico | Antes dos pagamentos da M2, revisar a consistência dos meios e os caminhos de importação e restauração |
| A02: operação sem efeito (segunda `inicializar_meios_padrao` com outro id) grava operação e auditoria e avança a revisão | Aceito: é decisão de auditoria. O contrato do repositório não muda | Sem prazo |
| A03: nomes duplicados em fornecedor e categoria são permitidos; a interface desambigua com `(n)` | Mantido nesta etapa. Considerar um aviso de possível duplicidade no futuro; a unicidade exige decisão de produto | Quando houver decisão de produto |
| A04: o corte só é checado na prévia, e no commit pelo domínio | Garantia confirmada no commit; teste permanente de regressão adicionado | Concluído |
| A05: `from .servicos import hash_pedido` no fim de `cadastros.py` | Sem ciclo (`servicos.py` não importa `cadastros`); ajuste cosmético adiado | Qualquer refatoração futura do módulo |
| A06: `Decimal` astronômico (por exemplo `1E+30`) em `centavos_de_decimal` levanta `InvalidOperation`, não `ValidationError`; `domain._money` também | Dívida técnica preexistente. Os serviços da M1 recebem inteiros em centavos e aplicam `MAX_CENTAVOS` antes de gravar, então nenhuma escrita é parcial | Antes de expor novas entradas monetárias com `Decimal` |
| A07: esquema | Nenhuma alteração estrutural. `esquema.py` e `docs/ESQUEMA.md` não mudaram e o teste de drift passa | Só se algum incremento alterar o esquema |

Limitações da investigação M1-R1.2A que **não** foram verificadas: se algum fluxo de importação ou restauração de banco legado pode produzir meio inconsistente; a cobertura dos rótulos duplicados nas consultas (A03); e o comportamento de C1 e C2 diante de meios divergentes.

## 5. O que não existe

Cadastro, edição ou reclassificação de meio de pagamento individual (só a inicialização do catálogo padrão); alteração do saldo inicial ou da data de abertura de uma conta; regra de unicidade de nome; fluxos de escrita de fornecedores e cheques; correção de pagamento; estorno parcial. Nada disso é prometido por esta etapa.

## 6. Evidências (M1-R1.4, 30/11/2026)

Execução sobre a working tree da branch, HEAD `d73f125f80c36ddbf6c0a7b5c26b27fb72d9628a`, **sem commit**, depois do encerramento da execução concorrente (ver `docs/PROTOCOLO_AGENTES.md`). Estado Git inicial e final iguais: 11 arquivos modificados e 12 não rastreados (23 entradas), staging vazio. O SHA-256 de 104 arquivos de `src`, `tests`, `docs`, `.agents`, `pytest.ini`, `CLAUDE.md`, `README.md` e `requirements-*.txt` ficou idêntico entre o início e o fim da validação (antes desta atualização documental).

**Suíte completa, sem `CDL_ENGINE_ROOT`:** 1201 passaram, 4 puladas, 0 falhas, sem xfail nem xpass, 146,12 s, saída 0. Puladas: 2 em `tests/test_dominio_reaproveitado.py:44` e 2 em `tests/test_oraculo_golden.py:70` e `:80`, todas por `CDL_ENGINE_ROOT` não definido (o oráculo V1 **não foi executado**; não há resultado com oráculo). O teste de drift do esquema está na suíte e passou. Em relação à linha de base histórica do C2 (1136 passam e 4 puladas), a diferença é de 65 testes aprovados; não decompus essa diferença por arquivo.

**Mutação, harness isolado, um grupo por vez:** 236 mutantes registrados em 11 grupos, todos MORTOS, nenhum sobrevivente, inválido, timeout ou erro de infraestrutura. Em cada um o SHA-256 do arquivo alvo ficou igual antes e depois e a suíte restaurada voltou a passar.

| Grupo (flag) | Mutantes | Mortos |
|---|---|---|
| `--m1` | 12 | 12 |
| `--b03` | 50 | 50 |
| `--b2` | 29 | 29 |
| `--b3` | 30 | 30 |
| `--c1` | 22 | 22 |
| `--c2` | 19 | 19 |
| (básico, sem flag) | 9 | 9 |
| `--b01` | 12 | 12 |
| `--b02` | 28 | 28 |
| `--c2-ajustes` | 15 | 15 |
| `--funcionarios` | 10 | 10 |
| **Total** | **236** | **236** |

**Isolamento:** cada grupo imprimiu `original INTACTO` (92 arquivos conferidos pelo harness) e `copia temporaria removida: True`; depois de cada grupo o manifesto SHA-256 da árvore foi idêntico ao inicial e não restou pasta `cdl-mutacao-*`. Nenhuma busca por `if False:` em `src/` retornou resíduo.

**Hashes protegidos:** `domain.py` `5c3d1c2c…1698` e `calculations.py` `f3d21477…812f`, iguais aos pinos; `esquema.py` `da1cc2f6…4cb8`, sem diff contra o HEAD. `compileall` e `git diff --check` sem erro.

**Limites:** o oráculo não foi executado; a M1 segue sem commit; os relatórios por grupo ficaram fora do repositório (diretório de trabalho da sessão); o resultado vale para o conteúdo da árvore naquele momento.

Resultados históricos anteriores à contaminação da working tree (por exemplo os do C2 no `CLAUDE.md`) não valem como resultado atual.

## 7. Provas

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_inicio_operacao.py tests\test_cadastros_base.py tests\test_contas_financeiras.py tests\test_recuperacao_limites.py
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --m1
```

O grupo `--m1` (12 mutantes) foi executado no harness isolado na M1-R1.4: 12 de 12 mortos (seção 6). Ver `docs/MUTACAO.md`.
