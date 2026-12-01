# Ponto de entrada e inicialização do banco (M3.5-A)

Estado: implementado na branch `feature/m3-interface-definitiva`, **não commitado**. Não é empacotamento nem instalador: não gera executável.

## Uso

`python -m casa_v2 [--dados PASTA]` (código em `src/casa_v2/main.py`, `__main__.py` e `inicializacao.py`; a resolução de caminho e as regras de segurança não usam Flet e são testadas sem janela). Os scripts `tests/apoio/demo_*.py` são só de teste e não são o ponto de entrada.

## Armazenamento (instalação individual no Windows)

Padrão proposto: `%LOCALAPPDATA%\Casa do Leite\` com `dados\financeiro.sqlite3`, `backups\` e `logs\`. A resolução é uma função pura (`resolver_caminhos`): não cria nem consulta o disco. Precedência: `--dados`, depois a variável `CASA_DO_LEITE_DADOS`, depois `LOCALAPPDATA`. Os testes e as validações com a janela usam sempre um diretório temporário injetado; nada foi criado nem lido no caminho operacional. Backup e restauração continuam em `persistencia/backup.py` (não há segundo mecanismo de persistência). `backups\` e `logs\` são criadas junto com o banco; a interface ainda não oferece botão de backup nem grava logs.

## Comportamento na abertura (falha fechada)

| Situação do caminho do banco | O que acontece |
|---|---|
| Arquivo existe e abre | O aplicativo abre direto (com ou sem data de corte). Nada é criado nem alterado. |
| Não existe nada | A janela pede confirmação ("Criar um banco novo?") mostrando o local. Só com o clique em "Criar banco novo" cria as pastas e o banco vazio, **sem data de corte**, sem dados sintéticos e sem importar nada. "Sair sem criar" fecha sem gravar. O botão não repete a criação. |
| Arquivo existe mas não é um banco do Casa do Leite, está inconsistente ou a testemunha não confere | Tela de erro com mensagem compreensível, sem traceback e sem oferecer recriar. O arquivo é preservado byte a byte. |
| Arquivo existe mas não pode ser acessado (permissão, bloqueio, em uso) | Mesma tela de erro, mensagem de acesso. Nada é alterado. |
| Há uma pasta no lugar do arquivo, ou `dados` é um arquivo | Erro. Nada é criado. |
| O arquivo do banco sumiu mas existe o registro de testemunha dele | Erro: não é tratado como "banco inexistente", nenhum banco novo é criado. Procurar o responsável ou restaurar um backup. |
| Falha ao criar as pastas ou o banco | Erro, sem apagar nada que já existisse. |

O código nunca sobrescreve, move, apaga nem recria um banco existente, nunca trata falha de integridade como ausência e nunca substitui o banco por dados sintéticos. `criar_banco_novo` exige `confirmado=True` (qualquer outro valor é recusado) e recusa se já existir banco.

## Configuração inicial

Inalterada: o início da operação é informado e confirmado pelo operador (a data de hoje é só sugestão), depois os meios padrão, as contas e os cadastros conforme a necessidade. Nada é gravado automaticamente e nada é importado.

## Contraste (WCAG 2.x, medido por `tests/test_contraste_tema.py`)

Todos os pares de texto e fundo do tema atingem 4,5:1 ou mais. Texto sobre fundo: TEXTO/FUNDO 12,56; TEXTO/BRANCO 14,23; SECUNDARIO/FUNDO 8,07; SECUNDARIO/BORDA (conta inativa) 6,82; BRANCO/MARROM (menu e botões) 10,31; MARROM/DOURADO (item atual) 5,59; ALERTA/BRANCO 6,32; ALERTA/BORDA 4,72 (o menor); SUCESSO/BRANCO 6,25. Medida por fórmula, não por leitor de tela.

## Limites

Sem leitor de tela real, um monitor, 96 DPI. Textos selecionáveis do Flet não são expostos ao UIA; por isso o caminho e as mensagens de erro não são selecionáveis (a leitura vale mais que copiar e colar). O local definitivo de instalação continua dependendo de decisão do cliente; o padrão acima é uma proposta.
