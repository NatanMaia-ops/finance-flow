# Prova por mutação e harness isolado

`tests/medidas/mutacao.py` quebra de propósito uma linha do código da V2, roda os testes que deveriam falhar e confere que o mutante morre e que o código volta ao original. Não é um teste: é uma medida. Regras de convivência entre agentes e de segurança da execução estão em `docs/PROTOCOLO_AGENTES.md` (fonte principal).

## 1. Isolamento (obrigatório)

As mutações **nunca** são aplicadas na working tree. Ao ser chamado, o script:

1. lê os SHA-256 de `src`, `tests`, `docs` e `pytest.ini` (o conteúdo atual, incluindo arquivos modificados e não rastreados);
2. copia esses bytes para uma pasta temporária `cdl-mutacao-*` fora do projeto, excluindo `.venv`, `.git`, caches, bancos, testemunhas, backups, planilhas e arquivos de segredo (`PADROES_IGNORADOS`);
3. grava na copia uma marca (`.cdl-mutacao-snapshot.json`) com um token aleatório, a origem e o manifesto de hashes, e se reexecuta lá dentro sem `PYTHONPATH`;
4. o filho só aceita mutar se a marca existe, o token confere, a raiz não é a origem e todos os hashes batem com o manifesto. Ter o prefixo `cdl-mutacao-` não basta;
5. o filho prova que `casa_v2` é importado da própria raiz (`test_casa_v2_vem_da_raiz_atual`) antes de mutar;
6. no fim, o pai relê os hashes da origem e imprime `original INTACTO` ou `ALTERADO` (saída 3), e remove a pasta temporária, mesmo com interrupção, recusando qualquer caminho que toque a origem.

## 2. Verificações antes de mutar

Cada trecho original (`de`) tem de existir exatamente uma vez no arquivo alvo da copia; se não, nada é mutado. A presença do trecho substituto não é critério de contaminação (ele pode existir legitimamente). A suíte dos alvos tem de passar sem mutação antes da primeira mutante.

## 3. Uso

```powershell
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py                                  # grupo básico
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --b03                            # um grupo
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --b03 --filtro L6                # só os mutantes cujo nome começa por L6
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --m1 saida.txt                   # M1; saída resolvida contra o diretório atual
```

Grupos: `--funcionarios`, `--b01`, `--b02`, `--b03`, `--b2`, `--b3`, `--c1`, `--c2`, `--c2-ajustes`, `--m1`, `--m2`. Grupos posteriores: `--fin01b` (extrato) e `--fin02` (meios e lista de Cadastros; 27 mutantes) e `--fin02r2` (identidade dos meios padrão e falha de leitura; 14 mutantes, 14 mortos) e `--fin03` (estorno, correção, edição e cancelamento de pagamentos e obrigações; 22 mutantes, 22 mortos) e `--fin03r2` (integridade da prévia, avisos históricos da edição, data do cancelamento e obrigações migradas; 14 mutantes, 14 mortos) e `--fin05b` (anulação e retificação retroativas, janela pela menor data afetada e vínculos; 20 mutantes, 20 mortos; os trechos de I5, F15, F21, F32 e G1 a G4 foram atualizados para o código compartilhado e reexecutados, ver `docs/FIN05_GERENCIAMENTO_RETROATIVO.md`; na FIN-05B-R2 o trecho do V19 foi atualizado e o V18 passou a equivalente por redundância com a procedência) e `--fin05br2` (integridade do conteúdo da prévia e correspondência bidirecional auditoria x operações com procedência dos estornos; 16 mutantes, 16 mortos, 11 na primeira passada e 5 depois de testes novos) e `--fin04br2` (id provisório do pagamento projetado sem colisão; 6 mutantes, 6 mortos) e `--fin04b` (consistência temporal compartilhada nos pagamentos de fornecedor e de funcionário, nas correções e nos avisos da interface; 23 mutantes: 19 mortos e 4 equivalentes justificados em `docs/FIN04B_CONSISTENCIA_TEMPORAL.md` (a contagem inicial de 24 e 20 estava errada); os mutantes F18 e F21 a F32 do `--fin04` passaram a mirar `_saldos_temporais.py`) e `--fin04` (transferências entre contas: após a FIN-04-R2, 51 mutantes (financeiros, estruturais e de apresentação), 51 de 51 mortos; na entrega original eram 38, com 4 sobreviventes que viraram testes; ver `docs/FIN04_TRANSFERENCIAS.md`). O `--m2` (30 mutantes sobre as movimentações da M2) foi executado na M2: 30 de 30 mortos; o primeiro mutante a sobreviver (N23, data do pagamento anterior à origem da obrigação) levou a um teste da prévia, e depois dele morreu. O `--m1` (12 mutantes sobre início da operação, cadastros e contas) foi executado no harness isolado na M1-R1.4: 12 de 12 mortos. Os 11 grupos somam 236 mutantes, todos mortos na M1-R1.4 (30/11/2026), sem sobrevivente, execução inválida, timeout ou falha de infraestrutura, e com a origem idêntica por SHA-256 depois de cada grupo (detalhes em `docs/M1_FUNDACAO_OPERACIONAL.md`, seção 6). O arquivo de saída recebe uma linha por mutante com o veredito, os hashes antes e depois e o resultado da suíte restaurada.

## 4. Vereditos

MORTO só com saída 1 do pytest, ao menos um teste dos alvos falhando e nenhum erro de coleta ou ambiente. Saída 0 é SOBREVIVEU. Qualquer outra saída é INVALIDO e não conta como morto. O script sai com 1 se algum mutante não estiver MORTO.

## 5. Limites

- Um encerramento forçado do processo filho não deixa mutante na working tree, porque ela nunca é tocada; a pasta temporária pode sobrar em `%TEMP%`.
- Testes que criem subprocessos próprios com outro `sys.path` não foram auditados quanto ao import da copia.
- As evidências são a execução dos 11 grupos na M1-R1.4 (236 de 236 mortos) e os testes de isolamento (`tests/test_mutacao_isolamento.py`, 14 testes). Elas valem para o conteúdo da árvore naquele momento; qualquer mudança em código ou testes exige nova execução dos grupos afetados.
- **Nunca** rodar uma versão antiga do harness (sem isolamento): ela mutava arquivos na working tree e deixou o resíduo do mutante L6 em `recuperacao.py`.
