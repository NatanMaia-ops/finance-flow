# Comparação de complexidade: motor Excel (V1) × POC SQLite (V2)

Contagens de linhas por `wc -l` em 27/11/2026. Números de tempo da V1 vêm de `docs/pendencias.md` do repositório antigo e **não foram
medidos por mim**; os da V2 vêm de `evidence/medidas.json` (esta máquina, disco local, dados sintéticos).

## Código de persistência

| | V1 (Excel) | V2 (POC) |
|---|---|---|
| Arquivos de persistência e publicação | 19 em `src/v11/persistence` | 6 em `src/casa_v2/persistencia` |
| Linhas em `persistence/` | 3.608 | 1.006 (esquema 239, repositório 310, backup 248, mapeamento 107, testemunha 66, canônico 36) |
| Linhas incluindo construção da planilha e abas (`sheets/*` 1.196, `build_workbook`, `workbook_builder`, `staging`, `backup.py`) | 5.873 | não há equivalente |
| Domínio e cálculos | 1.284 | 1.284 (cópia literal) |

**Ressalva obrigatória:** a V2 faz menos. Não tem ativação de instalação, adoção de planilha, migração de esquema (só a versão 1),
trava de instância, nem os casos de uso de funcionários, lote e estorno. Uma V2 completa cresceria; quanto, **não foi estimado
nem medido**. A comparação de linhas mostra a ordem de grandeza do mecanismo de atomicidade e recuperação, não a razão final.

## Peças móveis em disco

| V1 | V2 |
|---|---|
| `.xlsx`, `.lineage.jsonl`, `.lineage.claim`, recibos `publish-*.json` e preflight, journal de migração, registro de ativação, `.lock`, marcador `~$` do Excel, pasta de backups | `.sqlite` (+ `-wal`/`-shm` enquanto aberto), `.testemunha.json`, pasta de backups com manifesto, `anteriores/` |

## Comportamento medido

| Operação | V1 (relatado em `pendencias.md`) | V2 (medido aqui, 30 repetições) |
|---|---|---|
| Gravar um pagamento, N=1.000 | cerca de 5 s (processo real, ponte) | p50 23,7 ms, p95 27,7 ms |
| Gravar um pagamento, N=5.000 | cerca de 27 s (processo real, ponte) | p50 110,5 ms, p95 120,9 ms |
| Abrir e ler tudo, N=5.000 | não informado | 62 ms (abrir) e 53 ms (Ledger) |
| Repetir operação já aplicada | barrado por regras do estado | 0,1 ms (replay, sem escrita) |

As duas colunas **não medem o mesmo caminho**: a V1 inclui processo novo, reconstrução do XLSX, backup e linhagem; a V2 mede o serviço em
processo, já com o Ledger carregado a cada operação e `validate_ledger` completo. O ganho de ordem de grandeza é grande demais para
vir só dessa diferença, mas o fator exato não está provado.

Na V2 o custo cresce com N (cada operação recarrega e valida o Ledger inteiro): 5 ms (N=100), 24 ms (1.000), 111 ms (5.000).
Para volumes bem maiores, seria preciso validação incremental; isso é hipótese, não foi implementado.

## O que cada lado exige de quem mantém

- V1: entender o protocolo de publicação (intenção, recibo, tentativa, reconciliação), a linhagem, a ativação e os limites admitidos
  nos documentos `M2-C1-PROTOCOLO.md` e `M2-D-ATIVACAO.md`.
- V2: entender o esquema (gerado de uma especificação), a transação única por operação e os três mecanismos próprios (cadeia de auditoria,
  testemunha, restauração). O que o SQLite não garante está em `GARANTIAS.md`.
