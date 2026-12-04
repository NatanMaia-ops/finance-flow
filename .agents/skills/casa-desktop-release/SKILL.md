---
name: casa-desktop-release
description: Orientar o empacotamento, a instalação limpa, a atualização e a distribuição do Casa do Leite V2 no Windows. Usar só quando a tarefa for preparar entrega; nada aqui autoriza gerar executável.
---

# Entrega desktop Windows — Casa do Leite V2

Estado: a distribuição oficial vigente é a **Web local** (`web_local/instalar.py`, `web_local/montar_pacote.py`, `web_local/iniciar_web.py`; `CLAUDE.md`, seção Estado vigente). O restante desta skill é o checklist de planejamento originalmente escrito para um executável desktop; use-o como lista de verificação e ajuste ao pacote Web. O `CLAUDE.md` proíbe gerar executáveis, instalar dependências e criar ambiente virtual sem autorização. Peça autorização expressa antes de qualquer empacotamento ou atualização no cliente.

## Pontos a decidir com o Rodrigo (antes de empacotar)

- Forma de entrega (instalador, pasta portátil) e ferramenta de empacotamento. Há `flet-cli` 1.1.2 no `.venv`, mas `requirements-ui.txt` não o lista; qualquer ferramenta de build entra com versão e hash fixados e fora do `requirements-dev.txt`.
- Onde ficam os dados do usuário em produção (hoje o código não define esse local) e quem escolhe a pasta de backup.
- Assinatura do executável; sem ela o Windows pode avisar o usuário. Impacto a avaliar.

## Checklist de uma entrega

1. Congelar dependências com hash (`requirements-ui.txt`, Python 3.14.7) e registrar a versão do app e do esquema.
2. Construir a partir de uma árvore limpa e commitada, com a suíte completa e os hashes protegidos conferidos antes.
3. **Instalação limpa:** testar em máquina ou usuário Windows sem o ambiente de desenvolvimento, com banco **sintético**. Abrir, navegar, registrar um fluxo, fechar, reabrir.
4. **Atualização:** a versão nova abre o banco da anterior (migração numerada, esquema desconhecido falha fechado) e **nunca** substitui nem apaga a pasta de dados. Backup antes de atualizar (`casa-data-lifecycle`).
5. Desinstalar não apaga dados do usuário sem pedido explícito.
6. Distribuição: registrar quem recebe, de onde baixa e como confere o arquivo (SHA-256). Nenhum dado real em pacote, log ou artefato.

Dados reais e a pasta `%LOCALAPPDATA%\Casa do Leite` não são tocados por agentes em nenhuma etapa; o teste de instalação usa dados sintéticos.
