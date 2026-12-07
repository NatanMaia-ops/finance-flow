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
   Exceção desde o DEV-01B2: o serviço de pagamentos de funcionários recusa data futura e exige a confirmação de saldo negativo
   (`docs/PAGAMENTOS_FUNCIONARIOS.md`); o domínio em si continua sem a regra de data futura, e os outros fluxos também.
   Desde o DEV-01B3, o serviço de estornos de funcionários também recusa data futura e data anterior ao pagamento
   (`docs/ESTORNOS_FUNCIONARIOS.md`); o estorno de pagamento de fornecedor continua sem caso de uso.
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

Antes do DEV-01B0.3, com o destino ilegível e a testemunha igual ao estado do backup, a restauração não exigia autorização
(medido). Isso foi fechado: ver a seção 5.

O que continua sem garantia: o `os.replace` no NTFS não tem atomicidade documentada pelo Windows (o desenho tolera uma
troca não atômica porque o candidato validado e a cópia anterior existem em qualquer ponto); queda de energia e falha de
disco não foram testadas (`os._exit` não descarta o cache do sistema operacional); antivírus e indexador segurando o
arquivo não foram exercitados além do arquivo preso simulado; um destino que o SQLite considera aberto por outro processo
só é detectado quando o checkpoint ou o `BEGIN EXCLUSIVE` falham ou quando a troca é recusada (uma conexão ociosa e o WAL
vazio não são vistos antes disso, e a recusa vem na troca, com a cópia já feita). Ids de operações descartadas, pendência
de história indeterminada, bloqueio financeiro e liberação estão na seção 5.

Prova por mutação: `python -B tests\medidas\mutacao.py --b02` (28 mutantes sobre a restauração).

## 5. Histórico cumulativo, história indeterminada, bloqueio e liberação (DEV-01B0.3)

Sem tabela nova e sem migração: tudo vive em eventos da cadeia de auditoria (o `detalhe` do evento `restauracao` e um
elo `liberar_historia_indeterminada`). Backups e eventos escritos antes do B0.3 continuam verificando, abrindo e restaurando.

**Operações descartadas.** O evento de restauração grava, em ordem, os `operation_id` que o destino tinha registrado ou já
sabia descartados e que o backup não tem (`descartados`). A lista é cumulativa: restaurações sucessivas carregam o que o
destino legível sabia, mesmo com um backup que não conhece as anteriores. Depois, na transação de cada escrita
(`BEGIN IMMEDIATE`, sem cache), a ordem é: formato da precondição, replay ou conflito, id descartado
(`OperacaoDescartada`, mesmo com outro pedido), pendência (`HistoriaPendente`), comparação de revisão e cabeça, execução.
Recusas não escrevem nem consomem o id. Um id que volta por um backup mais novo é replay, porque o replay vem antes.

**Eventos: uma regra só.** Todos os eventos de restauração são interpretados por uma única função
(`analisar_evento_restauracao`), e a escrita (`executar`), `situacao()` e a restauração a usam sobre **todos** os eventos da
cadeia, não só o último. A cadeia de hashes prova que o texto não mudou; essa função valida o que ele diz. São recusados
com `CadeiaInvalida` (nunca com erro bruto do SQLite): JSON inválido, detalhe que não é objeto, campos do B0.3 parciais,
`descartados` que não é lista ou com item que não é `operation_id` canônico ou repetido, `pendente` ou campos opcionais que
não são booleanos, incertezas fora do formato (chaves, geração, motivo vazio ou acima de 80 caracteres). A mensagem diz a causa,
nunca o conteúdo. Evento **legado** (nenhum campo do B0.3) é incerteza e pendência, e não inventa ids. Um destino com evento
inválido é história indeterminada (`destino_invalido`). Limite: quem recalcula a cadeia inteira, com hashes válidos,
continua sem ser detectado por nenhuma dessas conferências.

**História indeterminada.** A história do que será descartado é indeterminada quando o destino é ilegível, não é um banco
da V2, tem cadeia ou Ledger inválidos (ou um evento de restauração malformado), está atrás da testemunha, tem testemunha de
outra instalação, ou está ausente com testemunha (válida ou corrompida: testemunha corrompida **não** é instalação nova).
Só "sem banco e sem arquivo de testemunha" é instalação nova. Nesses casos a restauração exige `autorizado=True` **e**
`aceita_historia_indeterminada=True`; sem o segundo levanta `HistoriaIndeterminadaNaoAceita` (com os motivos) antes de copiar
ou substituir qualquer coisa. O evento registra motivos (`incertezas`), `historia_completa`, `aceita_historia_indeterminada`,
e `pendente`. A pendência acumula: `pendente = incerteza desta restauração OU pendência do destino OU pendência do backup`,
então restaurar um backup antigo e limpo não apaga uma pendência anterior, e restaurar um backup tirado durante a pendência
a traz de volta.

**Bloqueio.** Com pendência, as operações financeiras (`criar_obrigacao`, `registrar_pagamento`, pagamentos e estornos de
funcionário e, na M1, início da operação, meios padrão e contas) são recusadas. Consultas, backups, replay de operações já
registradas e as operações cadastrais de funcionários, fornecedores e categorias continuam (a classificação completa está em
`docs/M1_FUNDACAO_OPERACIONAL.md`, seção 2). Todo tipo de operação fora de
`TIPOS_CADASTRAIS` é bloqueado por padrão, inclusive os futuros; um teste exige que cada `tipo=` da camada de aplicação esteja
classificado.

**Tipo cadastral não altera dados financeiros.** O tipo é um nome informado por quem chama `executar`. Por isso, durante a
pendência, uma operação de tipo cadastral só pode alterar as tabelas `funcionario`, `fornecedor` e `categoria` (a M1
ampliou o conjunto; antes era só `funcionario`): depois de `diferencas()` (que cobre as 13
tabelas, isto é, todos os grupos do Ledger, e recusa remoção, reordenação, mudança de fato imutável e de `data_corte`) e
antes de qualquer gravação, `executar` confere as tabelas tocadas e recusa com `HistoriaPendente`. A recusa não grava Ledger,
elo, revisão nem consome o `operation_id`: o mesmo id e pedido passa depois da liberação. Testado com obrigação, pagamento,
conta nova, conta alterada e funcionário misturado com pagamento, em todos os tipos cadastrais (`TIPOS_CADASTRAIS`) e na liberação.
Os testes que antes usavam fornecedor como exemplo de dado financeiro passaram a usar conta, porque fornecedor virou
cadastral na M1.
Limites que continuam:
- **Fora da pendência não há conferência de tabelas**: a classificação por tipo vale só como regra do bloqueio (comportamento
  anterior preservado, e há teste que o documenta).
- O teste de classificação só enxerga `tipo="..."` literais em `src/casa_v2/aplicacao/*.py`; não vê constantes, variáveis,
  argumentos posicionais nem outras camadas.
- A exigência de `confirmo`, responsável e justificativa vive em `ServicoRecuperacao`; quem chamar
  `executar(tipo=liberar_historia_indeterminada)` diretamente só precisa da prévia e de uma transformação que não altere o
  Ledger. Não há autorização genérica por desenho.

**Liberação.** `ServicoRecuperacao.liberar_historia_indeterminada` exige `confirmo=True`, responsável e justificativa
(texto, não vazio, até 80 e 500 caracteres) e o estado visto (`situacao()`: revisão e cabeça). É idempotente por
`operation_id`, só vale enquanto há pendência, não altera o Ledger, e fica na cadeia com responsável, justificativa e o
estado visto. Ela **não** elimina ids descartados nem incertezas, e uma restauração posterior reavalia a pendência.
**A liberação registra responsabilidade operacional. Não prova reconciliação e não autentica quem a fez** (não há chave nem
assinatura).

**A história analisada é a do snapshot copiado.** Depois do checkpoint, a restauração toma o SHA-256 do destino e só então lê
a história (ids, cadeia, testemunha). A cópia anterior tem de ter o mesmo SHA-256, senão aborta (`entre a analise da historia e
a copia`), sem substituir nada. Como uma escrita que fica só no WAL não muda o SHA-256 do arquivo principal, o WAL é
reconferido depois da cópia e antes da troca (`WalPendente`). Testado com escrita concorrente que fecha a conexão (muda o
principal), que fica no WAL entre a análise e a cópia, e que fica no WAL entre a validação do candidato e a troca. Limites: o
aplicativo precisa estar fechado (contrato); uma escrita depois da última conferência e antes do `os.replace` ainda tem uma
janela de milissegundos; para destino ilegível não há WAL a reconferir (os auxiliares são preservados por desenho).

Limites que continuam:
- Só o destino **legível** transmite conhecimento. Um destino que volta a ficar ilegível não entrega os ids nem as incertezas
  que só ele sabia: a nova restauração é indeterminada e pendente, e o que ele sabia fica na cópia de `anteriores/`.
- Os ids de operações que nunca chegaram a um banco legível não são conhecidos: nada impede o operador de refazer o mesmo
  pagamento com outro `operation_id` (duplicidade semântica).
- Um evento de restauração de antes do B0.3 é tratado como incerteza e pendência (falha fechado). Em bancos de teste isso
  basta; num banco real exigiria uma liberação.
- Quem reescreve a cadeia inteira, a testemunha junto, ou clona o banco, não é detectado (seção 3).
- Custo: a cada escrita, `executar` seleciona por `tipo` os eventos de restauração e de liberação na auditoria. A coluna
  `tipo` não tem índice, então a seleção percorre as linhas da auditoria: custo proporcional ao **total de operações**.
  Depois cada evento selecionado é lido e validado: custo proporcional ao número e ao tamanho desses eventos, que repetem
  listas cumulativas de ids (cresce com as restaurações e com os ids descartados). Não foi medido com volume real.

Prova por mutação: `python -B tests\medidas\mutacao.py --b03` (50 mutantes sobre o histórico, a validação dos eventos, o bloqueio, a conferência de tabelas, a liberação e o snapshot da restauração).

## 6. Leitura imutável da origem do esquema 1 (D16, 07/12/2026)

A origem do esquema 1 é lida com `mode=ro&immutable=1`, sem criar `-wal` nem `-shm` (a 1.0.2 deixa o cabeçalho em WAL mesmo fechada). `immutable=1` não enxerga alteração feita durante a leitura: se a 1.0.2 abrir a origem entre a checagem de auxiliares e a leitura, a inspeção pode ver o arquivo principal sem o WAL novo. Mitigação: a origem é verificada duas vezes (`migracao_origem.py`) e a segunda recusa auxiliares presentes, e a atualização exige o aplicativo encerrado. Esta garantia não cobre um processo externo que escreva na origem durante a atualização.
