# Design System Rural Premium v1 (M4.2-D1)

Estado: implementado na branch `feature/m4-preparacao-entrega`, **não commitado**. Esta é a fundação visual e a nova navegação; as telas Início, Movimentações, Pendências e Cadastros **não foram remodeladas individualmente** (isso é a D2). Não é homologação visual definitiva: o cliente ainda não avaliou.

## 1. Onde fica

| Arquivo | Conteúdo |
|---|---|
| `src/casa_v2/interface/tema.py` | todas as cores (única fonte; nenhuma tela usa HEX) |
| `src/casa_v2/interface/tokens.py` | espaçamentos, raios, tamanhos de texto e de ícone, largura do menu e do conteúdo. Sem Flet (`interface/` é puro) |
| `src/casa_v2/componentes.py` | painel, cartão interno, botões primário e secundário, abas, título de página, tema da página e os pesos de fonte (usa Flet, por isso fora de `interface/`) |
| `src/casa_v2/navegacao.py` | menu lateral, faixa compacta, as cinco áreas; reexporta `painel` e `estilo_primario` para as telas que já os importavam |

## 2. Cores

Preservadas: `MARROM #563A2C`, `DOURADO #D5BC8A`, `FUNDO #F5F0EA`, `BRANCO #FFFFFF`, `SUPERFICIE #FFFDFB`, `BORDA #E7DDD2`, `TEXTO #352820`, `SECUNDARIO #51463F`, `HOVER #EFE6DC`, `SUCESSO #376B48`, `ALERTA #A33F37`.

Novas na D1: `ATENCAO #80591E`, `SUPERFICIE_SUCESSO #E7F0E9`, `SUPERFICIE_ALERTA #F9ECE9`, `SUPERFICIE_ATENCAO #F5E9CF` (as quatro candidatas aprovadas, adotadas sem ajuste) e `BORDA_CONTROLE #8C7B6E`.

`BORDA_CONTROLE` não estava na lista aprovada. Foi acrescentada porque a especificação pede tratar de modo distinto a borda decorativa e a borda essencial de um controle: `BORDA` (1,34:1 sobre branco) continua só decorativa, e a borda de campos e de botões de contorno precisa de 3:1 (WCAG 1.4.11). Valor escolhido: 4,06:1 sobre branco, 3,58:1 sobre `FUNDO`, 4,00:1 sobre `SUPERFICIE`. É a única cor fora da lista; a decisão de mantê-la é do Rodrigo.

Contrastes dos pares novos (cálculo WCAG, cobertos por `tests/test_navegacao_cinco_areas.py`): ATENCAO sobre BRANCO 6,24; sobre SUPERFICIE 6,15; sobre FUNDO 5,51; sobre SUPERFICIE_ATENCAO 5,18. SUCESSO sobre SUPERFICIE_SUCESSO 5,37; ALERTA sobre SUPERFICIE_ALERTA 5,48. TEXTO sobre as três superfícies: 12,22 (sucesso), 12,33 (alerta), 11,82 (atenção). SECUNDARIO sobre as três: 7,59 a 7,92. Nenhum par exigiu ajuste. `DOURADO` sobre BRANCO é 1,84:1: o dourado só aparece como fundo com texto escuro (TEXTO sobre DOURADO 7,72) ou como divisor decorativo, nunca como cor de texto.

## 3. Tokens

- Espaçamento: 4, 8, 12, 16, 24, 32 (`ESPACO_XS` a `ESPACO_XXL`).
- Raios: controle 8, cartão 12.
- Ícone de navegação: 20. Conteúdo: padding 24 (14 na faixa compacta, como na M3) e largura máxima 1200.
- Menu lateral: **240** (a referência era 232; ver seção 7). Item do menu: 240 − 2×16 = 208.
- Tipografia: saldo consolidado 36, título de página 28, saldo individual 28, título de seção 20, título de componente 16, texto 14, auxiliar 12. Pesos: semibold (W600), médio (W500), normal.
- Alturas de referência (botão 44, campo 48): constantes de projeto, **não aplicadas como altura fixa**, para nada ser cortado.

Os tamanhos 36, 28 de saldo, 16 e 14 estão definidos mas ainda não aplicados por todas as telas: dependem da remodelagem individual (D2). Na D1 os tokens aplicados são os de painel (título 20 semibold, raio 12, padding 16), título de página (28 semibold), menu, abas, botões e campos.

## 4. Fonte

Inter **não foi adotada**: não há arquivo de fonte no projeto, nenhum recurso licenciado foi autorizado e nada pode ser baixado. O tema configura `font_family="Segoe UI"`, a fonte do Windows, que o Flutter também usa por padrão no Windows. Não foi possível confirmar por programa qual família a janela efetivamente desenhou; a conferência é só visual (as capturas da D1 mostram uma sans-serif humanista compatível com a Segoe UI). Se a fonte faltar, o Flutter usa a fonte de reserva do sistema, sem erro.

## 5. Componentes compartilhados (`componentes.py`)

- `tema_da_pagina()`: semente `MARROM`, `font_family`, tema do botão de contorno (`estilo_secundario`) e borda dos campos (`BORDA_CONTROLE`, raio 8). Aplicado em `configurar_pagina`.
- `painel(titulo, controles, subtitulo, col)`: cartão de primeiro nível (fundo branco, raio 12, padding 16, título 20 semibold). Mesma assinatura de antes.
- `cartao_interno(...)`: cartão dentro de um painel (raio 12, padding 14, fundo `SUPERFICIE`). Disponível; as telas que escrevem esse cartão à mão continuam como estavam até a D2.
- `estilo_primario()`: fundo `MARROM`, texto branco, desabilitado em `BORDA` com texto `SECUNDARIO`, raio 8. `estilo_secundario()`: contorno `BORDA_CONTROLE`, texto `MARROM`, raio 8.
- `aba(texto, ao_clicar, selecionada)` e `marcar_aba(botao, selecionada)`: sub-abas de Cadastros, de Movimentações e de Funcionários; selecionada em `DOURADO` com texto `TEXTO`. Substituem as quatro cópias das cores nas telas.
- `titulo_pagina(texto)`: 28 semibold (usado em Cadastros, em Funcionários, no título das seções da tela financeira e em Sistema).

Efeito colateral deliberado e previsto: como o tema, `painel`, `estilo_primario` e as abas são compartilhados, os botões, campos, painéis e títulos das telas existentes mudaram de aparência (raio 8 nos botões, borda mais visível nos campos, título de painel 20 semibold, padding de painel 16). Os layouts de cada tela não foram alterados.

## 6. Navegação em cinco áreas

Início, Movimentações, Pendências, Cadastros e Sistema (`ITENS_PRINCIPAIS`).

- **Menu lateral (≥ 800 px):** fundo `MARROM`, marca Casa do Leite, divisor dourado, os quatro destinos operacionais agrupados (12 px entre eles), um espaço flexível e, no rodapé, outro divisor e **Sistema**. Itens `TextButton` nativos de 208 px, ícone Material de 20 px (início `HOME`, movimentações `SWAP_HORIZ`, pendências `PENDING_ACTIONS`, cadastros `FOLDER_SHARED`, sistema `SETTINGS`). Selecionado: fundo `DOURADO`, ícone e texto `TEXTO`, semibold, sufixo " (atual)" no nome. Sistema fica na parte inferior da janela, separado da operação por 372 px a 1280×760.
- **Faixa compacta (< 800 px):** marca e uma linha de botões com ícone e rótulo completo, com quebra de linha (`wrap`). A 640 px os quatro primeiros ocupam a primeira linha e Sistema desce para a segunda; nada fica fora da janela e nenhum destino some. O rótulo curto "Movimentos" **não foi usado**: a quebra de linha resolve sem trocar o nome acessível, e o nome acessível da faixa continua igual ao do menu lateral.
- Roteamento e atalhos (`ir_para`: entrada, obrigação, pendências, cadastros, funcionários, fornecedores, categorias, contas, meios) não mudaram.
- Teclado: todos os destinos são botões nativos (Tab, Enter, `Invoke` do UIA). O Flutter percorre o foco por posição e o Flet 1.1.2 não tem grupo de travessia de foco; por isso o Tab segue Início, Movimentações, Pendências, Cadastros, os controles da tela e só depois Sistema (medido: 11 Tabs a partir de Início no Início com o banco de demonstração). Enter em Sistema abre a área. Limitação conhecida, já registrada na M3, agora também para Sistema.

## 7. Divergências em relação ao prompt e ao que foi aprovado

| Item | Referência | Adotado | Motivo |
|---|---|---|---|
| Largura do menu | 232 | 240 | "Movimentações (atual)" em semibold precisa caber em uma linha; o ajuste pontual foi autorizado |
| Rótulo compacto | "Movimentos" permitido | "Movimentações" completo, com quebra de linha | preserva o nome acessível e os testes; a quebra de linha cabe a 640 px |
| Padding de painel | não definido | 16 | 24 ou 18 estreitariam os campos já calibrados nos testes de largura; 16 está na escala |
| Cartão interno | raio 12 | `cartao_interno` criado, telas existentes mantidas | não remodelar telas na D1 |
| Fonte | Inter preferencial | Segoe UI | Inter indisponível localmente e sem autorização para adicionar fonte |
| Alturas 44 e 48 | referência | só constantes | evitar corte de conteúdo |
| Cor `BORDA_CONTROLE` | fora da lista | acrescentada | borda essencial de controle precisa de 3:1 |

O protótipo conceitual da M4.2-C não estava acessível a esta etapa; as comparações acima são com a especificação escrita da D1.

## 8. Limitações

Validação visual a 96 DPI, um monitor, sem leitor de tela e sem aprovação do cliente. Os saldos grandes (36 e 28) e a escala completa dependem da D2. O destaque de hover do menu usa a cor dourada com transparência derivada, não uma cor nova da paleta. A ordem do Tab põe Sistema depois dos controles da tela.

## 9. D2 — Início, navegação e abertura

A referência e as contas precedem a posição consolidada e os atalhos. O saldo consolidado tem linha própria, fundo marrom, rótulo dourado e valor branco de 36 px. As outras métricas mantêm os valores dos serviços. Os cartões individuais usam o componente compartilhado, ícone conforme o tipo, situação textual, saldo de 28 px e borda; negativo e inativo têm identificação textual. Não há altura fixa nos cartões.

O menu lateral mantém 240 px e agrupa Operação e Administração, com Sistema no rodapé. Os itens usam altura de 44 px. Na faixa compacta, cinco botões nativos ocupam uma linha, com ícones sobre os nomes completos; o sufixo `(atual)` foi preservado para identificar o estado no UIA. A configuração mostra três etapas com estados obtidos dos serviços. O primeiro acesso e os erros usam composição centralizada e exibem o caminho efetivo.

As capturas inspecionadas são evidência técnica, não homologação do cliente. A aprovação visual pertence ao cliente.
