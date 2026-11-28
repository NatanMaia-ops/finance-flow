# Garantias da POC: o que o SQLite dá, o que a POC acrescenta e o que NÃO existe

Esta POC não está pronta para produção. Tudo abaixo vale para dados sintéticos.

## 1. O que o SQLite fornece sozinho (documentado pelo SQLite; a POC apenas usa)

- Transação ACID: `BEGIN IMMEDIATE` ... `COMMIT`. Uma operação grava todas as tabelas ou nenhuma.
- Recuperação de processo morto: no WAL, quadros não confirmados são ignorados na próxima abertura.
- Um único escritor por vez (`BEGIN IMMEDIATE` + `busy_timeout`).
- `UNIQUE`, `CHECK`, `NOT NULL`, tipagem `STRICT` e chaves estrangeiras (aqui `DEFERRABLE INITIALLY DEFERRED`, conferidas no COMMIT).

## 2. O que a POC acrescenta por cima (código e teste próprios)

| Garantia | Mecanismo | Prova |
|---|---|---|
| Regras de dinheiro idênticas às do motor antigo | `domain.py` e `calculations.py` copiados sem alteração, SHA-256 fixado; `validate_ledger` roda no Ledger inteiro antes de cada COMMIT | `test_dominio_reaproveitado`, `test_oraculo_golden` |
| Dinheiro sem float | centavos `INTEGER` em tabela `STRICT`; mapeamento recusa `float`, 3 casas, `NaN`, `datetime` | `test_roundtrip`, `test_esquema` |
| Ordem e identidade determinísticas | coluna `seq` preserva a posição no Ledger; ids derivados do `operation_id` (UUID v5) | `test_roundtrip`, `test_servicos` |
| Idempotência | `operation_id` UNIQUE + `request_hash`; repetição devolve o resultado guardado; mesmo id com pedido diferente é conflito; recusa de domínio não consome o id | `test_idempotencia` |
| Fatos imutáveis | triggers abortam UPDATE/DELETE em pagamento, estorno, entrada, transferência, cheque_evento, operacao, auditoria e operacao_registrada | `test_esquema` |
| Trilha de auditoria encadeada | cada operação acrescenta um elo `hash = SHA256(anterior, revisão, ...)`; `verificar_cadeia` recalcula tudo | `test_backup_restauracao` |
| Backup verificado | `VACUUM INTO`, arquivo único, `integrity_check`, `foreign_key_check`, cadeia, `validate_ledger`, digest do Ledger, SHA-256 e manifesto selado; manifesto por último | `test_backup_restauracao` |
| Restauração sem perda silenciosa | nunca apaga: copia o banco substituído para `anteriores/` com tamanho e SHA-256 conferidos e só então troca; os auxiliares dele (-wal, -shm, -journal) vão para lá; o candidato é montado e validado por completo antes da troca; estado diferente do conhecido exige `autorizado=True`; a auditoria registra o estado descartado; a geração nunca repete nem regride (maior valor confiável entre backup, destino lido e testemunha, mais um); o nome do backup inclui a cabeça da cadeia, então estados divergentes não colidem | `test_backup_restauracao`, `test_restauracao_identidade`, `test_restauracao_robustez` |
| Detecção de rollback (parcial) | testemunha externa (`<banco>.testemunha.json`) com instalação, geração, revisão e cabeça da cadeia, conferida na abertura | `test_backup_restauracao` |

## 3. Garantias que o SQLite NÃO fornece e que a POC NÃO resolve

1. **Rollback do arquivo.** O SQLite não sabe que o banco foi trocado por uma cópia mais antiga. A testemunha detecta a troca
   do banco isolado, mas **não** detecta a reversão coordenada do banco e da testemunha (teste
   `test_LIMITE_rollback_coordenado_...` documenta que passa em silêncio). A testemunha tem o mesmo nível de confiança do banco:
   vive no mesmo perfil, não autentica operador e não é uma autoridade externa. Fechar essa lacuna exige custódia externa
   (por exemplo, marco de revisão guardado fora da máquina), que não existe nesta POC.
2. **Clonagem.** Copiar banco e testemunha para outro computador gera duas ramificações válidas. Não há autoridade global. O SQLite não ajuda.
3. **Autenticidade.** Hash e selo detectam corrupção e adulteração desajeitada, não adulteração por quem recalcula tudo (não há
   chave nem assinatura). Quem tem acesso de escrita ao arquivo pode reescrever o banco inteiro, inclusive a cadeia.
4. **Durabilidade sob queda de energia ou falha de disco.** Configurado `synchronous=FULL` + WAL, que é o ajuste correto, mas os
   testes de interrupção usam `os._exit` (morte do processo), que **não** descarta o cache do sistema operacional.
   Queda de energia no Windows não foi testada.
5. **Pasta de rede.** SQLite em WAL não funciona de forma confiável em compartilhamento de rede; a POC assume disco local e um
   único computador. Vários operadores em máquinas diferentes exigem outra arquitetura (um serviço escritor).
6. **Contenção.** `busy_timeout` de 5 s; se estourar, o erro de `sqlite3.OperationalError` sobe como está (não há tratamento de domínio).
   Antivírus ou indexador segurando o arquivo no Windows não foi exercitado.
7. **Janela do COMMIT para a testemunha.** Entre o COMMIT e a gravação da testemunha o banco fica um passo à frente; a abertura
   aceita (verifica que o marco da testemunha está na cadeia). Entre `os.replace` da restauração e a gravação da nova testemunha,
   a abertura aceita se a auditoria registrou o estado descartado igual ao da testemunha. As interrupções da restauração estão enumeradas na seção 4.
8. **Criptografia em repouso:** nenhuma.
9. **Regras de negócio não portadas.** Só o que `validate_ledger` e `calculations` impõem. Ficam de fora: recusa de data futura
   (`DATA_FUTURA`), limites de lote, cheque, estorno, transferência (as tabelas existem e o Ledger as persiste, mas não há caso de uso), tokens de prévia.
10. **Migração de esquema:** só existe a versão 1; versão diferente é recusada. O mecanismo de migração numerada não foi exercitado.
11. **Dados reais:** nenhum foi usado nem importado. O importador xlsx -> SQLite não existe.
12. **Interface, concorrência real entre processos de escrita e carga de produção:** não testadas.

## 4. Restauração: sequência, estados de recuperação e limites (DEV-01B0.2)

Sequência de `restaurar_backup`: (1) verifica o backup; (2) confere o destino: só abre com o SQLite um arquivo que tem a
assinatura do formato; antes de qualquer escrita roda um `integrity_check` somente leitura; só um banco íntegro recebe o
checkpoint do WAL (`TRUNCATE`), e a restauração recusa com `DestinoEmUso`, `WalPendente` ou `DestinoNaoVerificavel`
quando não consegue verificar ou consolidar (um banco reprovado é ilegível e **não** passa pelo checkpoint);
(3) exige autorização, como antes; (4) copia o banco anterior para `anteriores/` (arquivo parcial, `fsync`, tamanho e
SHA-256 conferidos, nunca sobrescreve); (5) monta o candidato ao lado do destino, depois de remover as sobras de uma
tentativa anterior, e o valida por completo (`integrity_check`, chave estrangeira, cadeia, `validate_ledger`, estado
montado); (6) confere que o destino não mudou desde a cópia; (7) move os auxiliares do destino para `anteriores/` e faz um
único `os.replace` (poucas retentativas se o arquivo estiver preso; se falhar, os auxiliares voltam ao lugar); (8) grava a
testemunha; (9) reabre.

| Estado após uma interrupção | Como é reconhecido | Segurança |
|---|---|---|
| A: antes da troca | destino e testemunha antigos íntegros; sobras: `.restauracao.tmp` e auxiliares dele, cópia em `anteriores/` | seguro; repetir a restauração limpa as sobras |
| C: troca feita, testemunha antiga | a abertura reconhece pelo evento `restauracao` (a geração é monotônica) e regrava a testemunha | seguro |
| D: concluída | normal | concluído |
| E: destino ausente, ilegível ou auxiliar órfão | ilegível = sem a assinatura, reprovado no `integrity_check` somente leitura, ou erro SQLite `NOTADB`/`CORRUPT`; exige `autorizado=True`; o arquivo principal e o `-wal` vão byte a byte para `anteriores/`, sem checkpoint (o `-shm` é um índice volátil do WAL: vai para lá, mas a leitura pode regravá-lo) | falha fechado; não é tratado como banco íntegro |
| erro que não é corrupção (I/O, permissão, `CANTOPEN`, `READONLY`, erro sem código confiável, arquivo que não abre) | `DestinoNaoVerificavel`, com a causa original encadeada; vale mesmo com `autorizado=True` | recusa; nada muda; o banco **não** é presumido ilegível |

Provado com morte real do processo (`os._exit`, processo filho) em cada um dos 8 pontos de falha de
`tests/test_restauracao_robustez.py`: o destino ou é o original ou existe uma cópia idêntica em `anteriores/`, a abertura
seguinte funciona e repetir a restauração conclui.

Classificação dos erros do SQLite: só `SQLITE_NOTADB` e `SQLITE_CORRUPT` (código primário, isto é, os 8 bits baixos do
código estendido) contam como banco ilegível; `BUSY` e `LOCKED` são destino em uso; qualquer outro código, ou ausência de
código inteiro confiável, é `DestinoNaoVerificavel`. A mensagem leva só o tipo e o código, nunca o texto do SQLite. A
leitura do estado (`_ler_destino`) só trata como "não é um banco da V2" erros de conteúdo (esquema ausente, dado
inválido, corrupção); erro de ambiente ou desconhecido não é engolido.

Medido nesta máquina (Windows, SQLite do Python 3.14):
- um `-wal` válido de outro banco, ao lado de um banco novo, substitui o esquema dele. Por isso os auxiliares do destino
  são movidos para `anteriores/` antes da troca e as sobras do candidato são removidas antes de cada tentativa;
- abrir com o SQLite um arquivo que não é banco apaga o `-wal` e o `-shm` dele. Por isso a assinatura é conferida antes;
- num banco com assinatura válida, páginas internas corrompidas e WAL válido, o checkpoint **reescreveu o arquivo
  principal e removeu o `-wal` e o `-shm`**, até quando a restauração seria recusada por falta de autorização. Por isso o
  checkpoint só roda depois do `integrity_check` somente leitura, que não altera o principal nem o `-wal`.

Para um banco **legível** o checkpoint consolida o WAL no arquivo principal: os bytes do principal mudam, o `-wal` e o
`-shm` são removidos pelo SQLite, e o conteúdo inteiro fica na cópia anterior. O par bruto anterior ao checkpoint não é
preservado separadamente, porque o banco é íntegro e nada se perde.

Se a troca falha depois de mover auxiliares, eles voltam ao lugar. Se a devolução também falha, a restauração levanta
`AuxiliaresNaoRestaurados` (com a falha original encadeada e a lista dos arquivos preservados em `anteriores/`): a
reversão incompleta nunca é reportada como bem-sucedida.

Observação de política, não alterada aqui (pertence ao DEV-01B0.3): com o destino ilegível e a testemunha igual ao estado do
backup, a restauração não exige autorização, e um commit posterior à testemunha (por exemplo, só no WAL) é preservado em
`anteriores/` mas não é reconhecido como descartado.

O que continua sem garantia: o `os.replace` no NTFS não tem atomicidade documentada pelo Windows (o desenho tolera uma
troca não atômica porque o candidato validado e a cópia anterior existem em qualquer ponto); queda de energia e falha de
disco não foram testadas (`os._exit` não descarta o cache do sistema operacional); antivírus e indexador segurando o
arquivo não foram exercitados além do arquivo preso simulado; um destino que o SQLite considera aberto por outro processo
só é detectado quando o checkpoint ou o `BEGIN EXCLUSIVE` falham ou quando a troca é recusada (uma conexão ociosa e o WAL
vazio não são vistos antes disso, e a recusa vem na troca, com a cópia já feita). Ids de operações descartadas, pendência
de história indeterminada e bloqueio financeiro pertencem ao DEV-01B0.3.

Prova por mutação: `python -B tests\medidas\mutacao.py --b02` (28 mutantes sobre a restauração).
