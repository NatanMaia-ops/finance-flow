# Inventário: reaproveitado, adaptado, usado como oráculo e descartado

Origem: `C:\Projetos\Casa-do-Leite-Excel`, HEAD `28677ca`, branch `test/x02-caracterizacao-regressao`. Os dois arquivos copiados
não tinham modificação local (`git status` não os lista) e foram conferidos por SHA-256.

## Copiado do motor V1 (2 arquivos): `calculations.py` sem alteração, `domain.py` com alteração controlada

Pinos **históricos** (SHA-256 dos arquivos do motor V1; o teste do oráculo, `test_copia_identica_ao_motor_antigo`, os confere com
`CDL_ENGINE_ROOT` e continua valendo) e pinos do **domínio evoluído** (arquivos vivos, em `PINOS` de
`tests/test_dominio_reaproveitado.py`), decisão DA-9. Cada mudança de `domain.py` é deliberada e atualiza os dois lugares.

| Arquivo na V2 | Origem | Linhas | SHA-256 histórico (motor V1) | SHA-256 do domínio evoluído (vivo) |
|---|---|---|---|---|
| `src/casa_v2/dominio/domain.py` | `src/v11/domain.py` | 736 (V1), 769 (vivo) | `5c3d1c2c03f0e6b66be87843bea7c281559c75fdb4dbd86dff25e5fc566f1698` | `14293ab5b076b8d065201fbbd9aa52ac6c2713c3c2a70c66ab06e6799d0233ba` |
| `src/casa_v2/dominio/calculations.py` | `src/v11/calculations.py` | 548 | `f3d21477888b3028ec46f9a14608e223f677f1ca2101f44515ed3fc1de84812f` | igual ao histórico (sem alteração) |

Alteração controlada de `domain.py` (FIN-06A S4.3, esquema 2, só aditiva): dataclasses `EstornoEntrada` e `RemocaoCadastral`;
`Entrada.corrige_id` opcional; `Ledger.estornos_entrada` e `Ledger.remocoes` (padrão vazio, no fim); os dois grupos entram na
verificação de ids únicos; e guardas em `validate_ledger` que recusam dado nos grupos novos e `corrige_id` não nulo
("ainda nao suportado") até a FIN-06B. Nenhuma regra de dinheiro mudou; um Ledger válido do esquema 1 continua válido.

Motivo: só importam a biblioteca padrão (verificado por AST em `test_dominio_so_importa_biblioteca_padrao_e_ele_mesmo`), concentram as
regras de dinheiro (`validate_ledger`, saldos, pendências, cheque, estorno, transferência) e não mexem em arredondamento. Nenhuma
linha existente foi reescrita. Qualquer mudança futura nesses arquivos deve ser feita no motor da V2 e o pino atualizado de propósito.

## Adaptado (reescrito, mesma intenção)

| V2 | Origem da ideia | O que mudou |
|---|---|---|
| `aplicacao/servicos.py` (`criar_obrigacao`, `registrar_pagamento`) | `OperationalService.create_obrigacao` e `register_pagamento` | Em vez de `_apply` com `WorkbookRepository`, usa `RepositorioSqlite.executar`; ids derivam do `operation_id` |
| `ServicoFinanceiro.posicao` | `calculations.*` chamadas pela ponte (`posicao.montar`) | Só saldos por conta e pendências, via `calculations` |
| `persistencia/repositorio.py` (idempotência, revisão, auditoria) | `lineage.py` (`operation_status`, `request_hash`, `operation_id`) e `commit` | Transação do SQLite no lugar do protocolo de publicação de arquivo; conserva `operation_id` + `request_hash` e a cadeia de elos por hash |
| `persistencia/backup.py` | `BackupManager` | `VACUUM INTO` + verificação; restauração com banco descartado preservado |
| `persistencia/testemunha.py` | `activation.py` (registro externo) | Só o marco de (geração, revisão, cabeça); sem ativação nem adoção |

## Usado como oráculo, sem copiar nem importar na V2 (somente leitura)

- `tests/golden_equivalencia.json` (204 SHA-256: 200 sementes + 4 livros de 1.000 e 5.000 compromissos).
- `tests/sintetica_rica.py` e `tests/test_equivalencia_desempenho.py` (gerador e função `impressao`, que chama `posicao.montar` e
  `pagar.listar` do motor antigo). Rodam num processo separado (`-I -B`) a partir de `CDL_ENGINE_ROOT`. Nada é escrito na raiz antiga.

## Descartado (não copiado)

| Antigo | Linhas | Por quê |
|---|---|---|
| `workbook_repository`, `workbook_builder`, `product_repository`, `src/sheets/*`, `build_workbook`, `staging`, `serializers` | ~1.900 | Específico do XLSX |
| `lineage` (894), `migration_journal` (217), `versioned_migration` (371), `migracao_131`, `legacy_schema_*`, `schema_131` | ~1.800 | Protocolo de publicação de arquivo e migrações xlsx -> xlsx; a atomicidade vem do SQLite. A necessidade de migrar esquema ainda existirá e **não** foi resolvida |
| `activation` (414) | 414 | Ativação de instalação: não tem equivalente na POC; a testemunha cobre só rollback do arquivo |
| `locking.FileWriteLock`, detecção de Excel aberto | ~100 | O SQLite serializa escritores |
| `ui/*`, `ctk_app`, `app`, `dashboard/*`, `ui_model`, `theme` | ~6.800 | Interface CustomTkinter |
| `ponte/*` | ~2.250 | Ponte JSON para o painel Ribdim; fora do escopo (sem API) |
| `funcionario_payments`, `supplier_payments`, `comandos/*`, `aplicacao/*` (X1-A..X2-F) | ~1.700 | Fora do escopo da POC (funcionários, lote de fornecedores). `aplicacao/coordenador` e `sessao` são candidatos a adaptação em uma V2 |
| Testes de Excel/COM, empacotamento, `.exe` | | Não se aplicam |

Pendências desta classificação: `audit.py`, `reconciliation.py` e `payment_queries.py` não foram inspecionados a fundo; entram na avaliação de uma V2 definitiva.
