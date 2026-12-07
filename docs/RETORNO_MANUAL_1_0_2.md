# Retorno manual da 1.1 para a 1.0.2

Procedimento de suporte, **não automatizado** (D14 e D15, emenda de 07/12/2026). A 1.1 não tem botão de downgrade: a 1.0.2 recusa um banco do esquema 2, então voltar exige devolver ao lugar o banco do esquema 1 que a atualização preservou.

## Antes de decidir voltar

O retorno mexe só nos dados. O `LICENSE` da pasta da aplicação não é alterado nem removido por ele nem pelo instalador (que só o sobrescreve numa nova instalação da 1.1).

**Voltar perde os lançamentos feitos depois da atualização.** O banco devolvido é exatamente o de antes da atualização. Tudo o que foi registrado na 1.1 depois dela (entradas, pagamentos, estornos, correções, cadastros) não existe nele. Esses lançamentos continuam no banco do esquema 2, que o procedimento preserva, mas a 1.0.2 não consegue abri-lo e não há importação do esquema 2 para o 1: se for preciso, eles são lançados de novo à mão.

Dados que só existem no esquema 2 (estorno e correção de entrada, remoção cadastral) também ficam só no banco preservado.

Nada deste procedimento apaga arquivo. Em caso de dúvida em qualquer passo, pare e procure o responsável pelo projeto.

## O que a atualização deixou

- `dados\financeiro.sqlite3` e `dados\financeiro.sqlite3.testemunha.json`: o banco atual (esquema 2) e a sua testemunha.
- `dados\anteriores\<número>-migracao-v1-g<G>-r<R>-financeiro.sqlite3` e `...-financeiro.sqlite3.testemunha.json`: o banco do esquema 1 de antes da atualização, byte a byte, com a testemunha dele.
- `backups\backup-*.json` e `.sqlite`: o backup verificado em que a atualização se apoiou. Não é alterado.
- `atualizacao\<número>\candidata.sqlite`: sobra de trabalho; não é usada no retorno.

## Passos

1. **Fechar a 1.1 por completo** pelo botão "Encerrar aplicação" e conferir que não há janela nem processo do Casa do Leite. Se existir `financeiro.sqlite3-wal`, `-shm` ou `-journal` na pasta `dados`, pare: o aplicativo não foi encerrado.
2. **Preservar o banco atual.** Crie uma pasta fora de `dados` (por exemplo `retorno-AAAAMMDD` ao lado de `dados`) e **copie** para ela `financeiro.sqlite3` e `financeiro.sqlite3.testemunha.json`. Guarde essa pasta; é a única cópia dos lançamentos posteriores à atualização.
3. **Escolher o par de volta.** Em `dados\anteriores\`, localize o par com `-migracao-v1-` no nome (o banco e a testemunha dele). Se houver mais de um par, use o de número maior que corresponda à atualização que se quer desfazer, e anote qual.
4. **Retirar o banco atual de `dados`**: mova `financeiro.sqlite3` e `financeiro.sqlite3.testemunha.json` de `dados` para a pasta do passo 2 (as cópias já estão lá; aqui só se libera o nome).
5. **Devolver o par.** Copie (não mova) o banco do esquema 1 de `anteriores` para `dados\financeiro.sqlite3` e a testemunha dele para `dados\financeiro.sqlite3.testemunha.json`. Os nomes têm de ser exatamente esses.
6. **Abrir a 1.0.2.** Ela deve abrir normalmente e mostrar o estado de antes da atualização. Se recusar por testemunha ou por banco, pare, não force nada e recolha as pastas `dados` e `retorno-...`.
7. **Criar um backup na 1.0.2** e guardar uma cópia fora deste computador.

Se mais tarde se atualizar de novo para a 1.1, a tela de atualização exige um backup verificado do estado que estiver então; o par antigo de `anteriores` e a pasta do passo 2 continuam intocados.

## Alternativa: restaurar o backup

Em vez do par de `anteriores`, pode-se restaurar o backup F1 da pasta `backups` pelo procedimento de restauração da 1.0.2 (feito por um técnico, com o aplicativo fechado). O resultado é o estado do backup, que pode ser anterior ao de `anteriores`. A 1.1 **não** restaura esse tipo de backup: ela o identifica, recusa e mostra esta orientação.

## O que está verificado

- `tests/test_fin06c_ensaio_retorno.py` repete o essencial dos passos 2 a 6 (preservar o banco atual, devolver o par de `anteriores`, abrir na 1.0.2; a liberação do nome é feita com `unlink`, e o passo 7 e a alternativa por backup F1 não são ensaiados) com dados sintéticos e com o código real da 1.0.2 (pacote em `entrega/`, rodado em subprocesso e conferido por SHA-256): o banco gerado pela 1.0.2 é atualizado, a 1.0.2 recusa o banco do esquema 2 sem alterá-lo, e depois do retorno a 1.0.2 abre o banco com o mesmo resumo (`digest`) de antes e `integrity_check` ok. O banco do esquema 2 preservado continua abrindo na 1.1 com o lançamento posterior. Sem o pacote, o ensaio é pulado.
- Não foi ensaiado em janela real da 1.0.2 nem em instalação de cliente. Queda de energia e cópia do banco para outra máquina seguem nos limites de `docs/GARANTIAS.md`.
