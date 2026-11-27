# Relatório da POC SQLite (ARQ-SIM-02)

Esta POC não está pronta para produção. Dados sintéticos, sem interface, sem rede, sem exportação Excel.

## Resultado

| Item | Resultado | Evidência |
|---|---|---|
| Criar obrigação, pagar, consultar saldos e pendências | funciona; recusa excesso, data anterior à origem, conta/meio inexistente, valor ≤ 0 ou com 3 casas, cheque | `test_servicos` |
| Fechar e reabrir | Ledger idêntico campo a campo, na mesma ordem, com o mesmo digest | `test_roundtrip` |
| Equivalência com o golden do motor antigo | 204 livros (200 sementes + 1.000 e 5.000 compromissos, com cheque, estorno, transferência) atravessam o SQLite e o motor antigo reproduz os 204 SHA-256 do `golden_equivalencia.json`; controle sem SQLite também bate | `test_oraculo_golden`, `evidence/oraculo_run1.txt` |
| Atomicidade | falha injetada em cada um dos 16 pontos antes do COMMIT não deixa rastro; falha depois do COMMIT preserva a operação | `test_atomicidade` |
| Interrupção real | processo filho morto (`os._exit`) em cada um dos 108 pontos de 6 operações: o banco reabre íntegro, contém exatamente um prefixo das operações, e refazer tudo converge ao estado final | `test_interrupcao_processo` |
| Idempotência | repetição devolve o resultado guardado sem escrever; mesmo id com pedido diferente é conflito; recusa de domínio não consome o id; vale após reabrir | `test_idempotencia` |
| Backup e restauração verificados | backup consistente com o banco em uso; adulteração (byte, truncamento, manifesto, ausência) recusada; restauração antiga exige autorização e preserva o banco descartado | `test_backup_restauracao` |
| Detecção de rollback | troca por cópia antiga detectada; reversão coordenada de banco e testemunha **não** detectada (limite documentado em teste) | `test_backup_restauracao`, `GARANTIAS.md` |
| Suíte completa | **197 passam, 0 falham, 0 puladas** (com `CDL_ENGINE_ROOT`) | `evidence/suite_final.txt` |
| Prova por mutação | 9 de 9 mutantes mortos, e cada arquivo restaurado voltou a passar | `evidence/mutacao_stdout.txt` |
| Desempenho | N=5.000: pagamento p50 110 ms, p95 121 ms; abrir 62 ms; posição 181 ms; backup 0,24 s. N=1.000: p95 28 ms | `evidence/medidas.json` |

Um bug real foi achado pelos testes durante a construção: o `CHECK (data = date(data))` aceitava texto inválido, porque `date()` devolve NULL e
CHECK com NULL passa. Corrigido para `date(data) IS data` (mutante M9 prova que o teste pega a regressão).

## Complexidade

Ver `COMPARACAO.md`. Persistência: 1.006 linhas (V2) contra 3.608 (V1, `persistence/`) ou 5.873 contando a construção da planilha. A V2 faz
menos (sem ativação, adoção, migração de esquema, casos de uso de funcionários), então a razão final é incerta.

## Riscos e limitações (resumo; completo em `GARANTIAS.md`)

1. Rollback coordenado do banco e da testemunha passa em silêncio; sem custódia externa não há como fechar isso.
2. Durabilidade em queda de energia não foi testada (os testes matam o processo, não o sistema).
3. Só disco local e um computador; pasta de rede e vários escritores em máquinas diferentes não são suportados.
4. Cada operação recarrega e valida o Ledger inteiro: custo cresce com N (5 ms, 24 ms, 111 ms para 100, 1.000, 5.000). Para ordens de grandeza maiores é preciso validação incremental (hipótese).
5. Regras da ponte antiga não portadas (data futura, lote, cheque, estorno, transferência como casos de uso).
6. Sem importador xlsx -> SQLite e sem dado real: o risco central da migração da V1 (adoção da planilha real, hoje bloqueada na V1) continua aberto.
7. Medições de uma máquina, 30 repetições, sem aquecimento descartado; a comparação com a V1 usa números relatados, não medidos por mim, de caminhos diferentes.
8. Sem criptografia, sem autenticação de operador, sem assinatura de backup.

## Recomendação

**Promover a POC a base do projeto V2, com condições**, pelos critérios definidos na ARQ-SIM-01:

- Atendidos: equivalência 100% com o golden através do SQLite; 0 corrupção e 0 duplicata em 108 mortes de processo; todo rollback do arquivo isolado
  detectado; desempenho muito abaixo do limite de 1 s a N=5.000; persistência com cerca de um quarto das linhas (com a ressalva de escopo).
- Não atendidos ou não avaliados (bloqueiam promover sem mais): importador e reconciliação com dados da V1 (sem isso a migração não está provada),
  decisão do cliente sobre edição no Excel, número de computadores/operadores, e requisito de anticópia (o SQLite não resolve; hoje a V1 também só detecta cópia acidental).

Próximos passos sugeridos, cada um dependendo de autorização nova: (1) decidir com o cliente os três requisitos acima; (2) especificar o importador
com relatório de reconciliação, testado só em sintético; (3) só então portar os casos de uso restantes e a interface Flet.
Nenhuma migração funcional foi iniciada.
