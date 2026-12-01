---
name: casa-flet-ui
description: Implementar, modificar ou revisar telas Flet do Casa do Leite V2, incluindo identidade visual e comportamento dos fluxos.
---

# Interface Flet — Casa do Leite V2

Inspecione a tela e o tema existentes, os contratos dos adaptadores e os fluxos afetados antes de editar. Aplique a identidade aprovada na tarefa; na identidade atual, `#563A2C` é o marrom principal. Consulte `src/casa_v2/interface/tema.py` e a referência visual disponível em vez de espalhar cores ou inventar uma marca. Se o mockup não estiver acessível, declare a limitação.

Organize navegação, formulários, estados vazios, mensagens e confirmações de modo legível também em janela reduzida. Use texto além de cor para comunicar situação e risco. Mantenha os controles de prévia, confirmação, estado obsoleto e prevenção de cliques repetidos coerentes com os serviços.

Não calcule saldos nem acesse SQL diretamente na tela; use os serviços e adaptadores existentes. Não use `float` para dinheiro nem altere regras financeiras para acomodar a interface. Valide os fluxos afetados com dados sintéticos; diferencie execução automatizada da janela e inspeção visual efetiva. A validação visual desktop detalhada pertence à skill `casa-homologacao-desktop` quando disponível.

Aplique estas orientações ao desenvolvimento Flet Desktop para Windows. Reutilize `src/casa_v2/interface/tema.py` e a identidade visual marrom, bege e dourado aprovada pelo cliente. Mantenha a interface separada das regras financeiras.

Estrutura e fluxo de uso (cinco áreas: as quatro operacionais Início, Movimentações, Pendências e Cadastros, mais Sistema, administrativa; menos cliques; mensagens) estão em `casa-ux-workflow`. As telas novas usam `ServicoMovimentacoes` (centavos inteiros), não o `ServicoFinanceiro` experimental, e toda exceção nova de serviço ganha tradução em `interface/mensagens.py`. A skill global `frontend-design` é de web: use só princípios de hierarquia e tipografia, sem trocar a identidade; `web-design-guidelines` é checklist de HTML/ARIA, aplicável por analogia. Testes com a janela: `casa-desktop-interactive-testing`.
