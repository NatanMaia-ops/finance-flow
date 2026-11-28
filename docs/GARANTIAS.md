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
| Restauração sem perda silenciosa | nunca apaga: o banco substituído vai para `anteriores/`; estado diferente do conhecido exige `autorizado=True`; a auditoria registra o estado descartado; a geração nunca repete nem regride (maior valor confiável entre backup, destino lido e testemunha, mais um); o nome do backup inclui a cabeça da cadeia, então estados divergentes não colidem | `test_backup_restauracao` |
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
   a abertura aceita se a auditoria registrou o estado descartado igual ao da testemunha. Outras interrupções na restauração não foram enumeradas.
8. **Criptografia em repouso:** nenhuma.
9. **Regras de negócio não portadas.** Só o que `validate_ledger` e `calculations` impõem. Ficam de fora: recusa de data futura
   (`DATA_FUTURA`), limites de lote, cheque, estorno, transferência (as tabelas existem e o Ledger as persiste, mas não há caso de uso), tokens de prévia.
10. **Migração de esquema:** só existe a versão 1; versão diferente é recusada. O mecanismo de migração numerada não foi exercitado.
11. **Dados reais:** nenhum foi usado nem importado. O importador xlsx -> SQLite não existe.
12. **Interface, concorrência real entre processos de escrita e carga de produção:** não testadas.
