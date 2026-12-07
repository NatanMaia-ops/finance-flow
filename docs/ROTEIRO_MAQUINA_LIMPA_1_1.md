# Roteiro mínimo: instalação e homologação da 1.1.0 em máquina Windows limpa

Para quem executa o ensaio (responsável ou técnico). Modalidade de distribuição: **Flet Web local** (D P1). Contexto, versão e licenças: `docs/RELEASE_1_1.md`. Executado em 07/12/2026 no Windows Sandbox (versão automatizada; resultado na seção 10 de `docs/RELEASE_1_1.md`). Ainda não foi executado por uma pessoa em computador físico com as políticas e o antivírus do cliente.

## 0. Regras

- Só dados sintéticos. Nunca em computador de cliente, nunca com a pasta `%LOCALAPPDATA%\Casa do Leite` real.
- Uma máquina (ou usuário Windows) sem Python de desenvolvimento, sem Git e sem o repositório: Windows 11 x64, conta de usuário comum, sem alterar políticas de segurança do Windows (sem `ExecutionPolicy`, sem `Unblock-File`). Se o Windows ou o antivírus bloquear algo, **registre o bloqueio e pare**; não contorne.
- Anote em cada passo: resultado (passou, falhou, não aplicável), data, e o que foi visto. Capture a tela nos passos marcados com (foto). Nada de dado real nas capturas.
- Em dúvida ou falha inesperada: pare, não apague nada, guarde as pastas `dados`, `backups` e `logs` do teste.

## 1. Material

1. Pasta do pacote 1.1.0 (gerada por `python web_local\montar_pacote.py --saida <pasta>`) e o **SHA-256 de `MANIFESTO.sha256`** informado pelo responsável. Conferir o valor na máquina de teste.
2. Instalador oficial do **Python 3.14.7 de 64 bits** (https://www.python.org/downloads/release/python-3147/).
3. Internet **só** durante a instalação (dependências do PyPI com hash fixado); depois, desligar a rede para o passo 4.
4. Para o passo 6 (atualização): o pacote da **1.0.2** real e um banco da 1.0.2 **criado nessa máquina com dados sintéticos** (instale a 1.0.2 antes, crie o banco, registre 2 contas e 2 entradas, crie um backup pela área Sistema).

## 2. Instalação e atalho

1. Instalar o Python 3.14.7 (64 bits) com o instalador oficial. Conferir `python --version` e que é 64 bits.
2. `python web_local\instalar.py --somente-verificar` na pasta do pacote: esperado "137 arquivo(s) conferem, 0 problema(s)" (o número vale para o pacote montado em 07/12/2026; pode mudar) e "nada foi instalado".
3. `python web_local\instalar.py` (sem `--sem-atalho`). Esperado: saída 0, "Instalação concluída", `pip check` sem problema, "Verificação: OK" e **"Atalho: ...\Casa do Leite.lnk"** na área de trabalho. Se aparecer o aviso de atalho não criado, crie à mão com o texto impresso e registre o aviso.
4. **Atalho (foto das propriedades):** destino `...\CasaDoLeiteWeb\.venv\Scripts\pythonw.exe`, argumentos `"...\web_local\iniciar_web.py" --aviso-grafico`, "Iniciar em" a pasta da aplicação. Duplo clique: abre o navegador padrão na tela "Criar um banco novo?" **sem janela de console**.
5. Com o sistema aberto, dar um segundo duplo clique no atalho: esperado aviso de que já está aberto, sem afetar a primeira sessão (código de saída 2 no lançador).
6. "Encerrar aplicação" e confirmar: o navegador perde a conexão e **nenhum processo** `pythonw.exe` do Casa do Leite permanece no Gerenciador de Tarefas.
7. Abrir o atalho e **não** abrir a URL em 60 segundos: o programa deve encerrar sozinho com aviso (a URL vale uma vez e por 60 s).

## 3. Requisitos do cliente (RC-01 a RC-05) com dados sintéticos

Abrir pelo atalho, "Criar banco novo", e preparar: início da operação 01/11/2026 (Início), meios de pagamento padrão, duas contas (Caixa Interno, saldo inicial R$ 1.000,00; Conta Cooperativa, R$ 5.000,00), duas entradas no Caixa Interno (R$ 500,00 em 05/11/2026 e R$ 250,00 em 10/11/2026).

| Passo | Ação | Esperado |
|---|---|---|
| RC-01 | Cadastros, Contas financeiras, **Extrato** do Caixa Interno | "Extrato da conta" abre para a conta escolhida |
| RC-02 | Ler o cabeçalho | saldo de abertura R$ 1.000,00 e "aberta em 01/11/2026" |
| RC-03 | Ler as linhas | duas entradas, com saldo acumulado R$ 1.500,00 e R$ 1.750,00; filtro por período funciona |
| RC-04 | **Editar** a conta, novo saldo R$ 1.200,00, motivo, "Ver impacto da correção", confirmar | impacto mostrado antes; extrato com saldo de abertura R$ 1.200,00 e saldo final R$ 1.950,00; data de abertura não muda |
| RC-05 | No extrato, **Corrigir** na entrada de R$ 500,00: valor R$ 550,00, data 05/11/2026, motivo, "Ver prévia", "Confirmar correção" | prévia com o estorno da original e a nova entrada; extrato com "Entrada R$ 550,00", **"Estorno de entrada"** e saldo final R$ 2.000,00; nada some |

Conferir também que a posição consolidada no Início fecha: R$ 7.000,00 (Caixa Interno R$ 2.000,00 + Conta Cooperativa R$ 5.000,00).

## 4. Offline e reabertura

Desligar a rede. `.\.venv\Scripts\python.exe -B .\web_local\iniciar_web.py --verificar` na pasta da aplicação: esperado `Verificação: OK`. Abrir pelo atalho: o sistema abre e funciona sem internet. Encerrar e reabrir: os dados do passo 3 continuam.

## 5. Backup e restauração V2

1. **Criar:** área **Sistema**, criar backup. Esperado: confirmação, par `backup-*.json` e `.sqlite` em `backups\`; repetir sem alterar nada não cria nem sobrescreve nada. Fazer uma alteração e criar de novo: nasce um segundo par.
2. **Cópia externa:** copiar o par para um pendrive ou outra pasta fora do computador e conferir o tamanho.
3. **Restaurar (procedimento técnico, aplicativo fechado):** na pasta da aplicação, com uma pasta de destino **nova e já existente** (por exemplo `C:\Temp\restaurado-teste\dados`):

       .\.venv\Scripts\python.exe -I -c "import sys; sys.path.insert(0, r'<APLICACAO>\src'); from casa_v2.persistencia import backup as bk; bk.verificar_backup(r'<MANIFESTO>.json'); bk.restaurar_backup(r'<MANIFESTO>.json', r'C:\Temp\restaurado-teste\dados\financeiro.sqlite3')"

   Esperado: sem erro, `financeiro.sqlite3` e `financeiro.sqlite3.testemunha.json` no destino. Abrir o sistema com `iniciar_web.py --dados C:\Temp\restaurado-teste` (pelo mesmo `.venv`) e conferir saldos e histórico iguais aos do momento do backup.
4. **Recusa de backup antigo:** com um backup criado pela **1.0.2** (passo 1.4), a 1.1.0 deve listá-lo como "versão anterior" na área Sistema e **recusar** restaurá-lo, sem alterar nenhum arquivo.
5. **Cópia adulterada:** alterar um byte de uma **cópia** do `.sqlite` do backup e verificar: esperado recusa. Nunca no original.
6. **Nunca** copiar um `.sqlite` de backup por cima do banco vivo. Restaurar sobre um banco existente exige `autorizado=True` e só com decisão do responsável (`docs/BACKUP_OPERACIONAL.md`, seção 6).

## 6. Atualização a partir da 1.0.2

1. Com a 1.0.2 instalada e o banco sintético com backup (material 1.4), **encerrar** a 1.0.2 por completo.
2. Instalar a 1.1.0 por cima (mesmo destino): `python web_local\instalar.py` do pacote novo. Dados não são tocados pelo instalador.
3. Abrir pelo atalho: "Atualização necessária", botão "Atualizar agora" **desabilitado** até marcar a caixa; depois da caixa, um clique; **não fechar a janela**; "Atualização concluída"; "Abrir o sistema". (foto)
4. Conferir: saldos e histórico iguais aos de antes; `dados\anteriores\*-migracao-v1-*` existe (banco antigo e testemunha); o backup continua intacto.
5. **Sem backup:** repetir com um banco da 1.0.2 **sem** backup recente (ou com lançamento depois do backup): a tela deve orientar a criar o backup na versão anterior e **não** oferecer "Atualizar agora".
6. **Retorno (opcional, só com o responsável):** seguir `docs/RETORNO_MANUAL_1_0_2.md` e confirmar que a 1.0.2 abre o banco devolvido. Lembrar: lançamentos posteriores à atualização ficam fora do banco devolvido.

## 7. Encerramento do ensaio

- Registrar a lista de passos com resultado, as fotos, a versão do Windows, do Python e do pacote (SHA-256 do manifesto) e os bloqueios encontrados.
- Desinstalar não é automático: para remover, apagar o atalho e a pasta da aplicação. **Não** apagar `%LOCALAPPDATA%\Casa do Leite` do ensaio sem registrar antes o que há nela.
- Resultado: **aprovado** só se todos os passos 2 a 6 passarem sem contornar nenhum bloqueio do Windows; qualquer falha em atalho, atualização ou restauração é **reprovação** da candidata até correção.

## 8. O que este roteiro não cobre

Assinatura e reputação do instalador (não há instalador: a entrega é a pasta do pacote e `instalar.py`), queda de energia durante a atualização, banco volumoso, uso prolongado, acessibilidade e a homologação pelo cliente.
