---
name: casa-homologacao-desktop
description: Validar visualmente e funcionalmente telas Flet Desktop do Casa do Leite V2 com dados sintéticos.
---

# Homologação visual desktop — Casa do Leite V2

O método de automação (Flet integration test, pywinauto, Playwright em Flet Web isolado, PyAutoGUI), as regras de segurança e a evidência exigida estão em `casa-desktop-interactive-testing`; esta skill cobre a inspeção visual e funcional. Inspecione a referência disponível, os fluxos autorizados e os recursos de automação antes de abrir a demonstração sintética. Use somente banco temporário criado para o teste e o cliente Flet autorizado; não baixe executáveis ou instale dependências sem autorização. Não use dados reais nem acesse `%LOCALAPPDATA%\Casa do Leite`.

Quando houver acesso real à janela, verifique navegação, estados vazios, formulários, mensagens, foco, contraste, responsividade e os fluxos financeiros pertinentes, inclusive prévia, confirmação, obsolescência e histórico. Observe janelas grande, média e reduzida quando relevante. Capture somente a janela sintética se possível, sem expor dados de outras aplicações.

Relate separadamente o que foi observado visualmente, interagido por automação, exercitado por testes e não verificado. Uma conexão da janela ou chamada direta de handlers não comprova aparência ou usabilidade. Se não houver captura ou observação, explique a limitação e forneça instruções concretas para validação manual; não declare homologação visual.

Verifique a rolagem, identifique campos ou botões cortados e confira estados habilitados e desabilitados em tamanhos diferentes de janela. Distinga execução automatizada de inspeção visual real.
