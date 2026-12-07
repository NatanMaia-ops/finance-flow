# Casa do Leite 1.1.0: manual do operador

Para quem usa o sistema no dia a dia. A instalação está em `LEIA-ME_INSTALACAO.md`. Este manual cobre o que a 1.1.0 acrescenta à 1.0.2 e o cuidado que a atualização exige. Esta versão ainda não foi homologada pelo cliente.

## 1. Antes de atualizar da 1.0.x (importante)

A 1.1.0 muda o formato do banco. **Depois da atualização, a 1.0.2 não abre mais o banco.** Por isso:

1. Na versão que está instalada (1.0.2), abra **Sistema** e crie um **backup**. Anote a data e a hora.
2. Guarde uma cópia desse backup **fora deste computador** (pendrive, outro computador ou serviço que você já use). O sistema não faz essa cópia sozinho.
3. Feche o sistema por **Encerrar aplicação** e confirme que não há outra janela do Casa do Leite aberta.
4. Instale a 1.1.0 conforme `LEIA-ME_INSTALACAO.md`.
5. Ao abrir, aparece **Atualização necessária**. Os dados **não abrem** enquanto a atualização não for feita.
   - Se aparecer a orientação de criar backup: volte à 1.0.2, crie o backup (passo 1) e use **Verificar de novo**. O backup precisa ser do estado **atual** do banco: qualquer lançamento feito depois dele pede um backup novo.
   - Se aparecer o backup encontrado e a caixa de confirmação: leia, marque a caixa e use **Atualizar agora**. Um clique só; **não feche a janela** enquanto aguarda.
6. Ao terminar, aparece **Atualização concluída**. Use **Abrir o sistema** e confira saldos e histórico.

O banco anterior continua guardado, sem alteração, em `dados\anteriores`. Nada é apagado.

Se algo falhar (mensagem de recusa ou de incerteza), **não tente de novo à força**: feche o sistema, não apague nada e chame o responsável.

## 2. O que há de novo

- **Corrigir o saldo inicial de uma conta** (Cadastros, Contas financeiras, **Editar**): informe o novo saldo e o motivo, use **Ver impacto da correção**, leia o efeito no saldo e confirme. A data de abertura da conta não muda. A correção fica registrada.
- **Extrato da conta** (Cadastros, Contas financeiras, **Extrato**): mostra o saldo de abertura, cada movimento com o saldo acumulado e permite filtrar por período. É só consulta.
- **Corrigir um lançamento pelo extrato**: cada linha que ainda vale (entrada, pagamento ou transferência) tem **Corrigir**, que abre em Movimentações a correção desse lançamento. Você preenche os dados novos e o motivo, usa **Ver prévia**, confere o efeito e confirma.
- **Corrigir uma entrada**: a entrada original é preservada e estornada por inteiro, e uma nova entrada a substitui. O extrato passa a mostrar a entrada original, o **Estorno de entrada** e a nova entrada. **Nada é apagado.**
- **Estornos, anulações e transferências entre contas** continuam em Movimentações.

## 3. Backup e restauração

- Crie backups pela área **Sistema**, com frequência, e guarde uma cópia **fora deste computador**.
- Restaurar um backup é procedimento técnico, feito por quem conhece o sistema, **com o aplicativo fechado**. Depois da restauração, confira saldos e histórico.
- **A 1.1.0 não restaura backup feito pela 1.0.x.** Ela reconhece a cópia da versão anterior, avisa e não mexe em nada. Para esse tipo de cópia, procure o responsável.

## 4. Voltar para a 1.0.2

Não há botão para voltar. É um procedimento manual de suporte, feito pelo responsável, que guarda o banco da 1.1.0 e devolve o banco que a atualização preservou.

**Atenção: tudo o que foi lançado na 1.1.0 depois da atualização (entradas, pagamentos, estornos, correções, cadastros) não existe no banco devolvido.** Esses lançamentos continuam guardados no banco da 1.1.0, mas a 1.0.2 não consegue abri-lo, e será preciso lançá-los de novo à mão. Por isso, só volte se for realmente necessário, e o quanto antes.

## 5. Se algo parecer errado

Não force, não apague arquivos e não copie o banco para outro lugar. Anote a mensagem exibida, feche o sistema por **Encerrar aplicação** e fale com o responsável. Os dados financeiros ficam em `%LOCALAPPDATA%\Casa do Leite` (ou onde a instalação indicou); não apague essa pasta.
