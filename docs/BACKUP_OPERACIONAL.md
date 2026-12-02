# Backup operacional (M4.1)

Estado (M4.2-E4): implementado e **commitado** na branch `feature/m4-preparacao-entrega`; as evidências da validação integrada estão na seção 8. Só criação e verificação pela interface; a restauração **não** tem tela e continua sendo um procedimento técnico (seção 6). Não há backup automático, retenção, exclusão nem nuvem.

## 1. O que o operador vê

Na área **Sistema** (M4.2-D1; antes da D1 o painel ficava no Início, que agora não mostra nada de backup), o painel "Backup e segurança" e o bloco "Cópia externa e recuperação": a última cópia válida (data e hora local, revisão e nome do arquivo), o botão "Criar backup agora", o resultado da tentativa atual, o aviso de arquivos de cópia inválidos, "Abrir pasta de backups" e a orientação de cópia externa. O painel só existe quando a aplicação conhece a pasta de backups da sessão (`<pasta de dados>\backups\`, a mesma resolvida em `inicializacao.py`, inclusive com `--dados`).

## 2. Mecanismo reaproveitado (nada novo na persistência)

`interface/backup.py` só chama `persistencia/backup.py`: `criar_backup` (cópia consistente por conexão própria de leitura do banco, `integrity_check`, `foreign_key_check`, cadeia de auditoria, `validate_ledger`, digest do Ledger, SHA-256 e manifesto selado gravado por último) e `verificar_backup` (tamanho, SHA-256, estado e selo do manifesto). O arquivo vivo nunca é copiado por fora desse mecanismo. Nenhuma tabela, esquema ou contrato foi alterado, e o criar não grava no livro (revisão, cabeça da cadeia, operações e auditoria ficam iguais).

## 3. Unidade da cópia (o que levar para fora do disco)

Cada cópia são **dois arquivos de mesmo nome**, em `backups\`: `backup-gNNN-rNNNNNNNN-<12 primeiros hex da cabeça>.sqlite` e o `.json` (manifesto). Os dois devem ser transportados juntos; sem o par a cópia não pode ser verificada nem usada. Nenhum outro arquivo é necessário para a cópia ser válida. Para uma recuperação completa também convém preservar, no computador de origem, a pasta `anteriores\` (criada pela restauração) e nunca apagar backups à mão sem conferir.

## 4. Última cópia válida

Uma cópia só vale depois de `verificar_backup` aprovar o par; nome, data do arquivo ou pasta nunca bastam. Entre as aprovadas, a última é a de `criado_em` mais recente do **manifesto** (desempate por geração e revisão do estado). Fora disso, são sinalizados como inválidos: manifesto ausente ou corrompido, arquivo alterado, par sem manifesto e arquivo com nome de backup sem manifesto selado. A conferência de todas as cópias roda ao abrir o aplicativo (fora da thread da tela) e depois de cada tentativa, não a cada atualização de tela. Nada é gravado para guardar esse estado: ao reabrir, ele é reconstruído dos manifestos.

## 5. Comportamento diante de falhas

| Situação | Resultado |
|---|---|
| Pasta inacessível, disco cheio ou banco ocupado | Mensagem de erro; dados intactos; a última cópia válida continua mostrada, marcada como "última leitura bem-sucedida" |
| Cópia criada que não passa na verificação | Mensagem de erro; o arquivo fica na pasta (nunca é apagado) e aparece como inválido; não vira a última válida |
| Mesmo estado dos dados já copiado por uma cópia **válida** (passou em `verificar_backup`, com a mesma instalação, geração, revisão e cabeça do banco vivo) | Aviso "já existe uma cópia deste mesmo estado"; nada é criado nem sobrescrito |
| Já existe arquivo para este estado, mas **sem manifesto** ou reprovado na verificação (cópia incompleta ou inválida) | Erro: "incompleto ou inválido", nenhuma cópia sobrescrita, apagada ou reparada, e orientação de procurar o suporte técnico; o arquivo não vira a última válida e a tela não cria outra cópia desse estado até haver novo lançamento |
| Cópia mais recente inválida | A anterior válida continua sendo a última |
| Clique repetido ou durante a operação | Ignorado: um disparo por vez, botão desabilitado e mensagem de andamento |
| Aplicativo fechado no meio | O arquivo temporário (`.backup-*.tmp`) fica e é ignorado; a cópia só existe depois do manifesto selado |
| Janela fechada com o backup em andamento | A atualização final da página que a janela recusar é descartada e a página fica marcada como indisponível (`PainelBackup.pagina_indisponivel`); a criação e a verificação seguem normalmente e uma falha real delas não é escondida. Coberto por teste com página que recusa atualização. **Não há prova** de que toda interrupção abrupta do processo (queda de energia, encerramento forçado) seja segura além do que o selo do manifesto já garante |

Execução: a criação e a conferência rodam com `asyncio.to_thread` e usam só `repo.caminho` e a pasta de backups. A conexão SQLite da sessão não é compartilhada com a thread (há teste que anula `repo._con` durante a criação).

## 6. Restauração: o que o futuro procedimento de recuperação assistida deve exigir

Fora do escopo da M4.1 (não há botão de restauração). Registrado a partir de `persistencia/backup.py` e `docs/GARANTIAS.md`:

- **Antes:** fechar o aplicativo (o destino não pode estar aberto nem ter WAL pendente) e verificar o par com `verificar_backup`; recusar se não passar.
- **Autorização:** `restaurar_backup(manifesto, destino, autorizado=True)` quando o destino já existe; `aceita_historia_indeterminada=True` só se a história do destino for indeterminada (destino ilegível, cadeia inválida, testemunha sem banco etc.), e só depois de explicar o risco ao operador.
- **Preservação do banco anterior:** a restauração copia o banco substituído (e seus `-wal` e `-shm`) para `anteriores\`, com tamanho e SHA-256 conferidos, antes de trocar. Essa pasta não pode ser apagada pelo procedimento.
- **Auditoria:** a restauração é um evento auditado (revisão e geração avançam; a cadeia continua válida).
- **Operações descartadas:** os `operation_id` confirmados no destino e ausentes do backup ficam registrados como descartados e nunca podem ser reutilizados; incertezas e pendência de história podem bloquear operações financeiras até a liberação (`liberar_historia_indeterminada`). Consultas, backups e cadastros continuam disponíveis.
- **Depois:** conferir saldos, histórico e integridade; a testemunha é regravada pela restauração.
- **Nunca:** copiar um `.sqlite` de backup por cima do banco vivo, restaurar sobre banco real sem as proteções acima, ou apagar `anteriores\`.

## 7. Limites

Sem leitor de tela nem aprovação do cliente. "Abrir pasta de backups" usa o Explorador do Windows (`os.startfile`) e não foi acionado nas validações automáticas, para não abrir uma janela fora do aplicativo. A cópia externa é responsabilidade do operador (orientação na tela); não há sincronização nem serviço de nuvem.

## 8. Evidências da validação integrada (M4.2-E2/E2.1/E3.1)

Todas com **bancos sintéticos** e o aplicativo real iniciado com `--dados` explícito, fora do repositório. Não substituem a validação do executável empacotado nem a homologação do cliente.

- **Criar e verificar:** cópias criadas pela tela; pares SQLite mais manifesto verificados por `verificar_backup`; o criar não alterou o livro (revisão, saldos e auditoria iguais).
- **Duplicidade de estado:** repetir o backup do mesmo estado não cria nem sobrescreve nada (preservação byte a byte); um novo par só nasce depois de uma nova alteração.
- **Cópia inválida ou incompleta:** cópia adulterada ou sem manifesto nunca foi promovida a última válida; a tela avisou, e uma nova tentativa recebeu "incompleto ou inválido" sem sobrescrever, apagar ou criar arquivos.
- **Preservação da última cópia válida:** a cópia anterior ficou idêntica, byte a byte, em todos os cenários de fechamento.
- **Recuperação assistida (procedimento técnico):** duas cópias válidas foram restauradas com `restaurar_backup` em destinos novos e independentes; saldos restaurados iguais aos do momento de cada cópia, integridade ok, revisão avançada em um (evento de restauração auditado); banco de origem e cópias inalterados. Foi demonstrado o procedimento técnico, não uma operação com o operador, e isso não é promessa de recuperação automática.
- **Fechamento normal durante backup ativo (E3.1):** com o temporário `.backup-*.tmp` presente e nenhum manifesto novo no instante do pedido de fechamento, a janela sumiu em cerca de 0,5 s, o backup terminou e foi selado (novo par), a cópia nova passou a ser a última válida e o processo saiu com código 0 em **2,77 s (3000 entradas)** e **4,76 s (8000 entradas)** contados do pedido de fechamento. Nenhum temporário restou.
- **Integridade e reabertura:** `integrity_check`, `foreign_key_check`, Ledger, cadeia de auditoria, revisão e saldos iguais antes e depois; o banco reabriu e fechou normalmente nos dois volumes.

**Não demonstrado:** queda de energia; encerramento forçado do processo (proibido nas validações); interface de restauração (não existe); cópia em outro computador; volume real de produção.
