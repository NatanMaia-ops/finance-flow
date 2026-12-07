# Casa do Leite 1.1.0 (versão Web local): instalação assistida no Windows 11

O que é: o mesmo sistema financeiro, aberto no navegador deste computador. O servidor escuta só em 127.0.0.1 (nada fica visível na rede), aceita uma única sessão e não usa internet para funcionar. Este pacote **não traz dados**; o banco só é criado depois que o operador confirma, na primeira abertura.

Nenhum passo deste procedimento usa `ExecutionPolicy`, `Unblock-File` ou qualquer alteração nas políticas de segurança do Windows. Tudo roda pelo próprio Python. Nenhum arquivo `.ps1` é usado.

## Requisitos
- Windows 11 x64, conta de usuário comum (não precisa de administrador).
- Python **3.14.7 de 64 bits**, instalador oficial de https://www.python.org/downloads/release/python-3147/. O instalador confere a versão, os 64 bits e a assinatura da Python Software Foundation.
- Internet **só durante a instalação**, para baixar as dependências do PyPI com versões e SHA-256 fixados (`web_local\requirements-web.txt`). Sem internet: prepare antes uma pasta de wheels (`python -m pip download --only-binary=:all: -r web_local\requirements-web.txt -d PASTA`, que exige os mesmos hashes) e use `--wheelhouse PASTA`.
- Não copie um `.venv` de outro computador: o ambiente é sempre criado no destino.

## Instalar
Abra um terminal (Prompt de Comando ou PowerShell) na pasta do pacote e rode, com o Python oficial:

    "C:\Caminho\do\Python314\python.exe" web_local\instalar.py

(com o inicializador `py`: `py -3.14 web_local\instalar.py`). O programa: (1) confere o `MANIFESTO.sha256` do pacote; (2) confere o Python; (3) copia a aplicação para `%LOCALAPPDATA%\Programs\CasaDoLeiteWeb` (mude com `--destino`); (4) cria o ambiente virtual dedicado e instala as dependências com `--require-hashes --only-binary=:all:`; (5) roda `pip check` e a autoverificação offline; (6) cria o atalho **Casa do Leite** na área de trabalho. `--somente-verificar` confere só o pacote, o Python e o destino, sem instalar nada.

Se o Windows bloquear o comando inline do PowerShell usado só para ler a assinatura do Python e criar o atalho, o instalador avisa e continua; o atalho então se cria à mão, com o texto que o próprio programa imprime (destino `...\.venv\Scripts\pythonw.exe`, argumentos `"...\web_local\iniciar_web.py" --aviso-grafico`). Se uma política do computador impedir até o `python.exe`, não há o que contornar: informe ao responsável.

Os **dados financeiros** ficam em `%LOCALAPPDATA%\Casa do Leite` (ou onde `--dados`/`CASA_DO_LEITE_DADOS` indicar), em pasta separada da aplicação. O instalador nunca cria, abre, copia nem apaga essa pasta, e recusa um destino dentro dela. Reinstalar ou atualizar a aplicação não mexe nos dados.

## Primeira abertura
Abra o atalho. O navegador abre na URL de autorização, que vale **uma vez e por 60 segundos**; depois disso o sistema só funciona nesse navegador, enquanto o programa estiver aberto. Se não existir banco, a tela pergunta "Criar um banco novo?" e só cria se o operador confirmar. Se o navegador não abrir a tempo, o programa encerra sozinho e mostra um aviso: abra o atalho de novo.

## Encerrar e reconectar
Para sair, use **Encerrar aplicação** e confirme. Aguarde a conclusão de qualquer backup antes de encerrar; não finalize o processo à força. Fechar o navegador encerra o servidor depois de uma janela curta de até 2 segundos para reconexão. Uma aba já conectada e ociosa não encerra o sistema por inatividade.

O F5 recarrega a página e reconecta à sessão durante essa janela. Esse fluxo foi validado na 1.0.2 e não foi reavaliado na 1.1.0 em instalação de cliente. Se a página não voltar à tela do sistema, abra novamente o atalho. Uma segunda sessão financeira simultânea é recusada.

## Validação offline manual, direto pelo Python do ambiente virtual
Desligue a rede (modo avião ou desabilite o adaptador). Na pasta da aplicação instalada (`%LOCALAPPDATA%\Programs\CasaDoLeiteWeb`, ou o destino escolhido):

    .\.venv\Scripts\python.exe -B .\web_local\iniciar_web.py --verificar
    .\.venv\Scripts\python.exe -B .\web_local\iniciar_web.py --dados C:\Temp\validacao-casa --sem-navegador --mostrar-url-para-validacao

O primeiro comando deve terminar em `Verificação: OK`. O segundo imprime uma URL `http://127.0.0.1:<porta>/autorizar?<token>`: cole-a no navegador **dentro de 60 segundos**. Esperado: abre a tela "Criar um banco novo?" apontando para `C:\Temp\validacao-casa`, sem internet. Clique em **Sair sem criar** (ou em **Encerrar aplicação**); o comando termina com código 0 (`echo %ERRORLEVEL%` no Prompt de Comando; `$LASTEXITCODE` no PowerShell). Se o navegador não for usado em 60 segundos, o comando termina sozinho com código 3. Apague `C:\Temp\validacao-casa` ao final. A URL contém a chave de entrada daquela abertura: não a compartilhe.

## Atualizar, recuperar e remover
- Atualizar o programa: rode `instalar.py` de um pacote novo (mesmo destino). Faça antes um backup pelo sistema (área Sistema), **na versão que está instalada**.
- **Atualizar da 1.0.x para a 1.1.0 muda o banco (esquema 1 para o 2).** Ao abrir a 1.1.0 com o banco antigo, o sistema mostra "Atualização necessária" e **não abre os dados** até a atualização ser feita. Ele só oferece "Atualizar agora" se existir um backup verificado e igual ao estado atual do banco; senão, orienta a criar o backup na versão anterior e a verificar de novo. A atualização exige marcar a caixa de confirmação, não é automática e preserva o banco antigo em `dadosnteriores`. Depois dela, a 1.0.2 não abre mais o banco novo. Procedimento completo em `MANUAL_OPERADOR_1_1.md`.
- **Voltar à 1.0.2 não é automático.** Só por procedimento manual de suporte, com o responsável, e **os lançamentos feitos depois da atualização ficam fora do banco devolvido** (ver o manual).
- Se o ambiente estragar: `instalar.py --recriar-ambiente`.
- Remover: apague o atalho e a pasta da aplicação. **Não** apague `%LOCALAPPDATA%\Casa do Leite` sem a decisão do responsável: ali estão os dados.

## Limites conhecidos
Backup e recuperação seguem `docs\BACKUP_OPERACIONAL.md` da V2 (a cópia externa é obrigação do operador). Esta versão não foi homologada pelo cliente nem instalada em computador de cliente. Licenças de terceiros: `web_local\licencas\AVISO-LICENCAS-CLIENTE.md`.
