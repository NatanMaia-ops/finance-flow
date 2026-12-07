# Release 1.1.0: preparação do pacote (candidata)

Estado (07/12/2026): candidato final `f952a35` validado (seção 11); preparação documental concluída; instalação limpa e atualização ensaiadas a partir do pacote montado em ambiente isolado desta máquina (seção 9) **e em máquina Windows limpa descartável, o Windows Sandbox (seção 10)**. Nenhum executável gerado; nada instalado no computador do cliente. Corte: D14 (opção A, simplificada em 07/12/2026). Regras: `CLAUDE.md`. Estado do código e das verificações: `docs/STATUS.md`. Skill de apoio: `.agents/skills/casa-desktop-release`.

## 1. Versão

- **Proposta: 1.1.0** (versão do aplicativo; esquema do banco 2). Decisão do responsável; se outra, trocar nos três lugares abaixo.
- Não existe constante de versão no código: o número vive em texto. Já atualizado nesta preparação: `web_local/LEIA-ME_INSTALACAO.md` (título) e `web_local/licencas/AVISO-LICENCAS-CLIENTE.md` (linha do software). **Falta, no merge:** `README.md` ("Versão instalada" e "Funcionalidades da versão") e o nome da pasta/arquivo de entrega.
- Esquema 2 é o que `persistencia/esquema.py` já define; a 1.0.x grava o esquema 1.

## 2. Conteúdo da 1.1.0 (D14)

RC-01 a RC-05 (extrato da conta, saldo inicial, movimentações, corrigir saldo inicial, corrigir lançamentos pelo extrato), correção e retificação de entrada, estornos, transferências, atualização do banco do esquema 1 para o 2 com backup verificado, recusa de backup do esquema 1 na restauração, retorno à 1.0.2 **só manual**. Fora: R13 (exclusão de cadastros, 1.2) e R14.

## 3. Documentos do pacote

| Documento | Onde | Situação |
|---|---|---|
| Instalação assistida | `web_local/LEIA-ME_INSTALACAO.md` (copiado para a raiz do pacote) | atualizado para 1.1.0, com a atualização do banco e o aviso de retorno |
| Manual do operador | `web_local/MANUAL_OPERADOR_1_1.md` | novo; vai no pacote porque `montar_pacote.py` copia `web_local` |
| Aviso de licenças | `web_local/licencas/` | versão do software atualizada; ver seção 5 |
| Roteiro de máquina limpa | `docs/ROTEIRO_MAQUINA_LIMPA_1_1.md` | novo; instalação, atalho, RC-01 a RC-05, backup e restauração V2 e atualização; executado no Windows Sandbox em 07/12/2026 (seção 10); **não** em computador físico |
| Retorno manual à 1.0.2 | `docs/RETORNO_MANUAL_1_0_2.md` | **suporte, fora do pacote** (não montado pelo `montar_pacote.py`); entregar ao responsável que dará o suporte |

## 4. Dependências

`web_local/requirements-web.txt` e `requirements-ui.txt` **não mudaram desde a 1.0.2** (comparação com o commit `5b73f11`: mesmas versões; 28 pacotes com hash, conferido por `test_requirements_web_fixa_versao_e_hash_em_todos_os_pacotes`). O Python segue 3.14.7 de 64 bits.

## 5. Licenças: decisão que motivou o Flet Web local e conformidade do pacote candidato

**Decisão e origem (recuperada em 07/12/2026).** O que está escrito: P1 em `docs/DECISOES.md` (origem R, sem data: distribuição oficial Web local; Desktop só referência) e a mudança de `CLAUDE.md` e `README.md` em `2ca1afb` (03/12/2026), que acrescenta "Registrar as ressalvas de licenciamento e distribuição" (`docs/HISTORICO.md` e `docs/STATUS.md`). **O motivo não está registrado em uma decisão própria**; a reconstrução abaixo é inferência das evidências em `C:\Projetos\Casa-do-Leite-V2-evidencias\` e **precisa de confirmação do responsável**:

- O caminho Desktop empacotado (M4.3 e M4.4: executável candidato e instalador Inno Setup 7.1.1) deixou obrigações abertas: o parecer `M4-4A-INSTALADOR\PARECER-M44A.md` registra que "completude e obrigações dos componentes nativos (inclusive OpenSSL e SQLite) precisam de revisão antes da distribuição", que "não há autorização para distribuição comercial", que a licença do Inno exige licença comercial para quem se enquadre na definição do fornecedor, e que o instalador não era assinado.
- O `flet-desktop` traria a libmpv (componente LGPL) e redistribuiria o runtime nativo (Flutter, OpenSSL, SQLite); a distribuição Web local não instala o `flet-desktop`, não redistribui Python, OpenSSL nem SQLite (o cliente instala o Python oficial; as dependências vêm do PyPI no ato da instalação) e dispensa instalador e assinatura. O achado da libmpv está em `web_local/licencas/LEIA-ME.md`.

**Conformidade do pacote candidato (verificada em 07/12/2026 na instalação de laboratório, não é parecer jurídico):**

| Obrigação | Verificação | Resultado |
|---|---|---|
| Texto de licença e aviso de cada pacote distribuído | 28 de 28 pacotes de `requirements-web.txt` com pasta de licença não vazia em `licencas/pacotes`; `INVENTARIO.md` com a versão de cada um | atende |
| Versões do inventário = versões instaladas | `pip list` da instalação x `requirements-web.txt`: 28 iguais, nenhum a mais | atende |
| NOTICES do cliente Web do Flet | `pacotes/flet-web-1.1.2/NOTICES` presente no pacote | atende |
| MPL-2.0 (certifi, Pyodide, micropip, pacotes Dart): texto e indicação das fontes | `mpl-2.0/MPL-2.0.txt`, `FONTES-MPL.md`, `pyodide-314.0.7/ORIGEM.md` presentes; componentes não modificados (declaração do inventário, comparação por SHA-256 do Pyodide registrada lá; não reauditada) | atende, com a ressalva de não reauditoria |
| Sem LGPL, GPL ou AGPL | `flet_desktop` não importável na instalação; nenhum arquivo `*mpv*` nem `ffmpeg*` no ambiente virtual | atende |
| Redistribuição de Python, OpenSSL, SQLite | o pacote leva só `src/casa_v2`, `web_local` e licenças; o Python é o oficial do cliente | não se aplica |
| Aviso ao cliente com o fornecedor e a versão | `AVISO-LICENCAS-CLIENTE.md` com a versão 1.1.0 | atende |

**Conclusão:** nas obrigações documentadas e verificáveis tecnicamente, o pacote candidato atende. Conferência adicional de 07/12/2026: os 29 arquivos de licença e NOTICE que os wheels instalados trazem estão todos em `licencas/pacotes` (presença, não conteúdo).

**Decisões do responsável em 07/12/2026 (D17, D18):** Web local confirmado como distribuição oficial; código próprio **proprietário**, sujeito ao contrato com o cliente; licenças de terceiros preservadas; distribuição **comercial** desde já. O texto final do aviso (licença própria e componentes de terceiros) está em `web_local/licencas/AVISO-LICENCAS-CLIENTE.md`, **proposto, a aprovar**.

### Obrigações e pendências para a distribuição comercial

| # | Item | Situação | Quem |
|---|---|---|---|
| 1 | Contrato com o cliente (licença de uso, garantia e limitação de responsabilidade, suporte, titularidade dos dados do cliente, tratamento de dados pessoais de funcionários, aceite do retorno manual e dos limites de `docs/GARANTIAS.md`) | condições comerciais **acordadas com o cliente** (informação do responsável, 07/12/2026); **o documento contratual não está no repositório** e não foi verificado; o aviso e o `LICENSE` remetem a ele; garantia, responsabilidade, foro e aceite do retorno manual ficam nele | responsável |
| 2 | Titular do copyright e contato: o aviso usa "Natan Alencar Maia" e um e-mail pessoal | titular: o desenvolvedor, pessoa física, e contato natanmaia2005@gmail.com, conforme as condições acordadas (informação do responsável); atende | responsável |
| 3 | Licença do código próprio no pacote | texto final em `LICENSE` (raiz; o `montar_pacote.py` a copia para o pacote) e resumo no aviso; o `instalar.py` recusa pacote sem `LICENSE` íntegro e o copia para a pasta instalada (verificado em ensaio isolado, `docs/STATUS.md`); texto conforme as condições acordadas; **revisão jurídica não realizada**; sem foro e sem teto de responsabilidade (remetidos ao contrato) | responsável |
| 4 | Revisão do NOTICES do cliente Web (Flutter, fontes, pacotes Dart) para uso comercial | **não reauditado** quanto ao conteúdo; só a presença e a lista | responsável ou assessoria jurídica |
| 5 | MPL-2.0: fontes por endereço público (certifi, Pyodide, micropip, pacotes Dart) | atende hoje; **frágil** se os endereços mudarem; recomenda-se arquivar uma cópia das fontes (sdist do certifi e tag do Pyodide) junto da entrega | responsável autoriza e o agente prepara |
| 6 | Apache-2.0 (NOTICE), MIT, BSD, PSF: manter avisos de direitos autorais | **atende** (29 arquivos conferidos) | feito |
| 7 | Python, OpenSSL, SQLite: não redistribuídos | não se aplica; **se um dia o Python for empacotado junto**, nasce a obrigação da licença PSF e dos componentes nativos | n/a |
| 8 | `COMPLEMENTO-LICENCAS-DART-FLET-1.1.2.md` citava o pacote 1.0.0 | **corrigido** (esta etapa) | feito |
| 9 | Nomes e marcas de terceiros (Flet, Flutter, Python) em material comercial | só como referência de origem, sem uso como marca; revisar se houver material de venda | responsável |
| 10 | Assinatura de executável e licença do Inno Setup | **não se aplica** (sem instalador; D17) | n/a |

## 6. Checklist de montagem (exige autorização; nada abaixo foi executado)

1. Mesclar a branch no `main` e criar a tag da versão (**decisão do responsável**; o agente não faz merge nem tag).
2. Árvore limpa e commitada; regressão completa (`scripts/validar.py --modo completo`) e hashes protegidos no commit final.
3. `python web_local\montar_pacote.py --saida <pasta nova fora do repositório>` (monta uma pasta, não um instalador; falha se achar banco, backup ou caminho da máquina de desenvolvimento).
4. Conferir `MANIFESTO.sha256` e registrar o SHA-256 do arquivo entregue; registrar quem recebe, de onde baixa e como confere.
5. Garantir que o pacote não leva dado real, banco, backup, `.venv` nem pasta de evidências.

## 7. Roteiro de instalação limpa (máquina ou usuário Windows de teste, dados sintéticos)

Pré-requisito: autorização expressa para instalar em máquina de teste; nunca no computador do cliente nem em `%LOCALAPPDATA%\Casa do Leite` real.

1. Máquina sem o ambiente de desenvolvimento, Windows 11 x64, Python 3.14.7 de 64 bits.
2. `python web_local\instalar.py --somente-verificar` (confere pacote, Python e destino sem instalar). Depois a instalação assistida, com destino de teste (`--destino`).
3. `--dados` e `CASA_DO_LEITE_DADOS` apontando para uma pasta de teste. Abrir pelo atalho, criar banco novo, registrar uma entrada, corrigir o saldo inicial e a entrada pelo extrato, criar backup, **Encerrar aplicação**, reabrir.
4. Validação offline manual do `LEIA-ME_INSTALACAO.md` (`--verificar`).
5. **Atualização:** semear um banco 1.0.2 sintético com backup, instalar a 1.1.0 por cima, percorrer "Atualização necessária" até "Abrir o sistema" e conferir `dados\anteriores`. Repetir o caminho "sem backup".
6. Registrar o resultado (data, máquina, comandos, saída) em `docs/STATUS.md`.

Evidência equivalente já existente (código-fonte em laboratório isolado, dados sintéticos, **não** instalação a partir do pacote): homologação Web e Desktop da atualização e de RC-01 a RC-05 em `docs/STATUS.md`.

## 8. Pendências antes de entregar ao cliente

- Decisão da versão e do texto de licenças (responsável).
- Merge, tag e montagem do pacote (responsável).
- Instalação limpa e atualização a partir do **pacote**: feitas em ambiente isolado (seção 9) e no Windows Sandbox, máquina sem o ambiente de desenvolvimento, com atalho (seção 10). **Falta** a homologação em computador físico, com as políticas e o antivírus do cliente, e a instalação por cima de uma 1.0.2 real.
- CI remota **não homologada**; backup externo confirmado no ambiente do cliente; aceite do cliente.
- Antes de atualizar o cliente: backup verificado e fora do computador; só com autorização expressa do responsável (`CLAUDE.md`: atualização no cliente exige backup verificado e encerramento completo).
- Resíduos locais na raiz do repositório (`.tmp_*`, `debug.log`, `entrega/`, `evidence/`, `tmp/`): limpeza só pelo responsável; `montar_pacote.py` não os copia.

## 9. Ensaio da instalação limpa e da atualização a partir do pacote (07/12/2026, homologação local, dados sintéticos)

- **Ambiente:** esta máquina de desenvolvimento (Windows 11, Python oficial 3.14.7 de 64 bits), **não** uma máquina limpa. Isolado: pacote montado em pasta temporária fora do repositório, `LOCALAPPDATA` redirecionado para o laboratório, `--dados` explícito, `--sem-atalho`. A pasta real de dados e a área de trabalho não foram tocadas. Pasta do laboratório: `%TEMP%\CDL-instal-*` (não removida).
- **Montagem [V]:** `python web_local\montar_pacote.py --saida <pasta>` sobre o commit `e484157`: 137 arquivos, SHA-256 do manifesto `1fd3f3d7a75ca35322f4d3d4bbcad1f36685a90f7dbc7b11e0d1cf7198767196`. Conferência do manifesto: 137 conferem, 0 problema.
- **Instalação [V]:** `instalar.py --somente-verificar` e depois a instalação (dependências do PyPI com `--require-hashes`, internet só nessa etapa): saída 0, `pip check` sem problema, autoverificação offline `Verificação: OK`; `iniciar_web.py --verificar` do app instalado também OK.
- **Instalação limpa [V]:** app instalado pergunta "Criar um banco novo?"; ao criar, abre o sistema; "Encerrar aplicação" termina com código 0; reabrir não pergunta de novo e termina com código 0. Banco: esquema 2, `integrity_check` ok.
- **Atualização [V]:** banco 1.0.x sintético (WAL, revisão 7) com backup e testemunha; o app instalado mostra "Atualização necessária", o botão começa desabilitado e habilita com a caixa; "Atualizar agora", "Atualização concluída", "Abrir o sistema", encerramento com código 0. Banco: esquema 2, `integrity_check` ok; o banco anterior ficou em `dadosnteriores` e o backup foi preservado.
- **Evidências:** `relatorio-instalacao-limpa.json`, `relatorio-instalacao-atualiza.json`, capturas `inst-*.png` e `SHA256SUMS.txt` em `C:\Projetos\Casa-do-Leite-V2-evidencias\FIN-06A-HOMOLOGACAO\` (fora do Git).
- **Não verificado:** máquina sem o ambiente de desenvolvimento; atalho da área de trabalho (`--sem-atalho`); caminho "sem backup" e interrupção a partir do pacote (já homologados no código-fonte); instalação sobre uma 1.0.2 já instalada (reinstalar por cima); uso por mais de uma abertura no mesmo ciclo; aparência das capturas (não inspecionadas); homologação pelo cliente.

## 10. Roteiro em máquina Windows limpa: Windows Sandbox (07/12/2026, homologação local, dados sintéticos)

- **Ambiente [V]:** Windows Sandbox (Windows 11 build 26100, conta `WDAGUtilityAccount`, sem Git e sem repositório de desenvolvimento), Python oficial 3.14.7 de 64 bits instalado no próprio Sandbox (assinatura da Python Software Foundation válida, SHA-256 do instalador `9D9EB270...E9649`), pacote 1.1.0 montado do commit `29a7086` (manifesto `f3746410...4ccc`, 137 arquivos, conferido contra o valor informado). Ferramentas de teste (Playwright com o Edge do Windows e Pillow) em ambiente virtual separado, fora do app. **Limites do ambiente:** é uma máquina virtual descartável, com conta administradora, rede ligada o tempo todo (não foi desligada para o passo offline) e sem as políticas e o antivírus de um computador de cliente; os dados de entrada da 1.0.x foram gerados pelos fixtures sintéticos do projeto (banco em WAL, backup e testemunha), **não** por uma 1.0.2 instalada.
- **Resultado [V]:** **56 de 57 etapas OK** (`sandbox/out/execucao-1-roteiro/relatorio-sandbox.json`, `roteiro.log`, 16 capturas, `SHA256SUMS.txt`). A etapa que falhou, `2.x` (`iniciar_web --verificar`), é defeito do meu teste (a saída "Verificação: OK" voltou com o acento em outra codificação e a comparação de texto falhou); a verificação em si deu OK. A fase final do script (resumo) terminou com erro de script (`etapa()` recebeu o argumento `ok` duas vezes) depois de todas as etapas; não afeta os resultados.
- **Cobertura:** instalação (`--somente-verificar` e instalação completa, saída 0, `pip check` e autoverificação OK); atalho na área de trabalho com as propriedades esperadas (`pythonw.exe`, `iniciar_web.py --aviso-grafico`, pasta da aplicação); duplo clique abre o programa e o Edge na tela "Criar um banco novo?" sem janela de console; expiração da URL em 60 s encerra com código 3 e a mensagem prevista; criação do banco pela interface e encerramento com código 0; RC-01 a RC-05 pela interface (extrato final com "Entrada R$ 550,00", "Estorno de entrada" e saldo R$ 2.000,00; banco íntegro, consolidado R$ 7.000,00); backup pela tela (par .json/.sqlite, repetição sem alteração não cria nem sobrescreve), cópia externa com o mesmo hash; **restauração pelo comando do roteiro em destino novo e abertura do banco restaurado pela interface Web** (não pede criar banco nem atualizar; consolidado R$ 7.000,00; extrato abre com o estorno; igual à origem em integridade, saldos e consolidado); cópia de backup da versão anterior listada com orientação e **recusada** (`BackupVersaoAnterior`, sem criar nem alterar nada); cópia adulterada recusada (`BackupInvalido`); atualização completa (caixa, botão, "Atualização concluída", banco antigo e testemunha em `dados/anteriores` com o mesmo hash, backup intacto, banco íntegro) e o caminho sem backup (orienta, sem "Atualizar agora", banco intacto).
- **Achado de usabilidade, segundo clique no atalho (sonda, Sandbox novo, 07/12/2026) [V parcial]:** a sonda (`sandbox/out/sonda.json`, `sonda-3s.png`, `sonda-10s.png`) listou janelas e processos a cada segundo depois do segundo clique. **[V]** menos de 1 s depois surge uma janela "Casa do Leite" da classe `#32770` (caixa de mensagem do Windows), de um novo `pythonw`, que permanece cerca de 23 s e some; a sessão original (primeiro `pythonw` e o navegador) não foi afetada. **[V]** nas capturas de 3 s e 10 s **a caixa não aparece na tela**: só há um botão extra na barra de tarefas, e na primeira rodada (sem ninguém mexendo) a captura de 15 s também só mostra o navegador. **[Hipótese]** a caixa abre **atrás da janela em primeiro plano** (o navegador), porque o Windows impede que um processo em segundo plano tome o foco e `avisar()` em `web_local/iniciar_web.py` usa `MessageBoxW` só com `MB_ICONINFORMATION` (0x40), sem `MB_SETFOREGROUND` nem `MB_TOPMOST`; o operador clicaria no atalho e veria só o navegador, sem a mensagem. Ressalvas: durante a sonda alguém abriu o Gerenciador de Tarefas dentro do Sandbox, e a posição e a ordem das janelas não foram medidas (a captura mostra, não prova). **Correção aplicada (autorizada em 07/12/2026) e confirmada [V]:** `avisar()` passou a usar `0x40 | 0x10000 | 0x40000` (`MB_SETFOREGROUND` e `MB_TOPMOST`), com o teste `test_aviso_grafico_pede_primeiro_plano_para_nao_abrir_atras_do_navegador` (falhava antes, passa depois; 257 passam e 2 pulados nos testes do `web_local`, `devtools_executar_web` e hashes protegidos). Pacote remontado com a correção: manifesto `60f385f154c5e3dcc068431f2f1b320836c1a1fd45e3793f060e630a6f3dedf4`, 137 arquivos, sobre o working tree em cima de `7938ece` (o manifesto do pacote da seção 10 acima, `f3746410...`, é anterior à correção). **Sonda repetida no Sandbox** (`sandbox/out/sonda.json`, `sonda-2s.png`): menos de 1 s depois do segundo clique a caixa "O Casa do Leite já está aberto neste computador." aparece **na frente do navegador e é a janela em primeiro plano**, e fica até alguém clicar em OK; a sessão original não é afetada. Ressalvas: o Sandbox já tinha o app da rodada anterior (reinstalação por cima, não instalação limpa) e, antes da sonda, alguém criou uma conta de teste pelo navegador no diretório de dados padrão dele (a captura mostra "conta teste"); isso não interfere na medida. A sonda anterior, sem a correção, está em `sandbox/out/execucao-2-sonda-antes-da-correcao`.
- **Não verificado:** desligar a rede no passo offline; o encerramento gracioso pelo botão a partir do atalho (a fase do atalho encerra à força; o gracioso foi verificado nas fases com Playwright); instalação por cima de uma 1.0.2 real; computador de cliente com antivírus e políticas; aparência das capturas (só as do atalho foram vistas).

## 11. Candidato final f952a35: pacote e homologação direcionada da licença (07/12/2026, homologação local, dados sintéticos)

- **Candidato [V]:** commit `f952a35` (branch `release/1.1-preparacao`, árvore limpa). Regressão completa: 3393 aprovados, 6 pulados, 0 falhas, saída 0, `PROTECTED_FILES_INTEGRITY` PASS (`docs/STATUS.md`).
- **Pacote [V]:** `montar_pacote.py` sobre o `f952a35`: 138 arquivos, SHA-256 do manifesto `1207f7eb1d7c33d0f8a020c9899b8c488bb768d73d0f2ccec3732b0c54173118`, 138 conferem e 0 problema. O `LICENSE` do pacote é idêntico ao da raiz; as `licencas/` são idênticas às do repositório (inclui `MPL-2.0.txt` e `FONTES-MPL.md`).
- **Windows Sandbox [V]:** Windows build 26100, Python 3.14.7 de 64 bits, **16 de 16** etapas OK (`sandbox/out-licenca/relatorio-licenca.json`, `licenca.log`, `SHA256SUMS.txt`, fora do Git): manifesto igual ao informado; recusa de pacote com `LICENSE` ausente, adulterado ou fora do manifesto, sem criar o destino; instalação limpa com atalho; `LICENSE` instalado idêntico ao do pacote; verificação offline OK; avisos de terceiros e fontes MPL presentes e idênticos no pacote e na pasta instalada (50 arquivos); atualização por cima restaura um `LICENSE` instalado adulterado; reinstalação com pacote sem `LICENSE` recusada com o `LICENSE` instalado intacto.
- **Não verificado:** computador físico com políticas e antivírus do cliente; instalação sobre uma 1.0.2 real; desligar a rede no passo offline; revisão jurídica do `LICENSE`; o contrato assinado (condições acordadas por informação do responsável). O Sandbox desta rodada cobriu só a licença e a instalação, não repetiu RC-01 a RC-05 (homologados na seção 10 com o pacote anterior; o código funcional não mudou desde então).
