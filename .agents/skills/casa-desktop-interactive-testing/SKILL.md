---
name: casa-desktop-interactive-testing
description: Definir e executar testes interativos da interface Flet Desktop do Casa do Leite V2 (Flet integration test, pywinauto, Playwright em Flet Web isolado, PyAutoGUI) com banco temporário sintético e evidências.
---

# Testes interativos de desktop — Casa do Leite V2

Esta skill define o método. Ela **ainda não foi exercitada neste projeto**: os comandos abaixo precisam ser conferidos (`--help`) na primeira execução e a prova de conceito deve registrar o que funcionou.

## Ambiente (já instalado; não reinstalar, não atualizar o Flet)

- App e `flet`/`flet test` (1.1.2): `.venv` da V2. Ferramentas de automação (pywinauto 0.6.9, PyAutoGUI, Pillow, Playwright + Chromium): `C:\Projetos\Casa-do-Leite-V2-ui-tools` (Python 3.14.7). O alvo roda no `.venv`; o script de automação roda no ambiente auxiliar. Sem `pip install` de nada novo.
- Banco **sempre temporário e sintético**, criado pelo teste (como `tests/apoio/demo_*.py`). Nunca `%LOCALAPPDATA%\Casa do Leite` nem qualquer banco operacional.

## Ordem de preferência

1. **Flet Integration Testing (`flet test`):** primeiro recurso, por ser o mecanismo do próprio Flet. O comando está disponível (confirmado pelo responsável, não executado aqui): confira `flet test --help` e a documentação instalada antes de escrever o primeiro teste.
2. **pywinauto (UI Automation):** janela do app já aberto. A árvore de controles de um app Flutter pode ser pobre; se `print_control_identifiers()` não expõe os controles, registre isso e passe adiante. Skill global `pywinauto` como referência, respeitando as regras abaixo.
3. **Playwright em Flet Web isolado:** servidor local só em `localhost`, porta própria, banco temporário. Para subir o Web com dados isolados use o supervisor `scripts/executar_web.py` (`SessaoWeb`; `docs/FERRAMENTAS_ENGENHARIA.md`, seção 3): sem trace, HAR nem vídeo na autorização inicial (a URL carrega o token descartável) e feche o navegador antes de encerrar a sessão. Serve para fluxo e captura. `webapp-testing/scripts/with_server.py` usa `shell=True`: passe só comandos escritos por você. Não prova o comportamento da janela desktop.
4. **PyAutoGUI:** último recurso, para captura ou clique por imagem quando o resto falha.

## Regras de segurança

- Identifique a janela pelo **processo que o teste iniciou** (PID) e pelo título; só interaja com ela. Nunca com janelas alheias, nem com a do editor ou do navegador do usuário.
- PyAutoGUI: mantenha `FAILSAFE = True` (mouse no canto superior esquerdo aborta) e uma `PAUSE` não nula; não desligue.
- Capture só a janela do teste (captura do controle ou da página), nunca a tela inteira.
- Não digite senhas nem acione "Excluir" sem querer: use dados sintéticos, localize por rótulo ou chave, confira o controle antes de clicar.
- Um escritor por vez na working tree (`docs/PROTOCOLO_AGENTES.md`); o teste interativo não altera código nem usa a suíte financeira.

## Evidência exigida

Comando e versão, PID e título da janela, banco temporário usado, ação por ação (controle, valor digitado), captura de tela por etapa em pasta fora do repositório, resultado verificado no serviço ou no banco temporário (ex.: o pagamento aparece no histórico e o saldo muda), código de saída. Não vale "a janela abriu".

## Separar sempre (no relatório)

Inspeção visual (alguém olhou a captura), automação executada (o script clicou e conferiu), teste automatizado (pytest/flet test) e homologação manual (o cliente). Um não substitui o outro. Sem captura ou sem interação real, diga "não verificado" e dê o passo manual.
