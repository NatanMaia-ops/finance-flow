# Design System Rural Premium v1 (M4.2-D1)

Estado (M4.2-E4): D1 a D5 concluídas e **commitadas** na branch `feature/m4-preparacao-entrega`; a interface Rural Premium está **congelada**. As seções 1 a 8 descrevem a fundação da D1, escritas quando as telas ainda não tinham sido remodeladas (a remodelagem de cada área está nas seções 9 a 12, e o fechamento na seção 13). Não é homologação visual: o cliente ainda não avaliou.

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

## 10. D3 — Movimentações e Pendências

Candidata ao aceite técnico e visual; sem homologação do cliente. Nenhum contrato financeiro, serviço, persistência ou regra mudou: a camada visual só apresenta o que os adaptadores de consulta e de movimentação devolvem.

Componentes novos em `componentes.py` (os que duas áreas usam): `selo(texto, icone, cor, fundo)`, marca de estado ou de tipo com ícone e TEXTO (a cor só reforça, nunca é o único sinal); `rotulo_valor(rotulo, valor, destaque, col)`, par rótulo pequeno e valor; `PainelFiltros`, painel recolhível. Seguem os tokens existentes (raio 8 e 12, espaços 4 a 32, cores de `tema.py`).

**Filtros recolhíveis.** Nascem recolhidos. Recolhido, o painel mostra o resumo do que está aplicado ("Filtros aplicados: Situação: Pagamento parcial · Vencimento: de 01/10/2026 até 31/10/2026", ou "Nenhum filtro aplicado: …"), com os rótulos que o operador vê e nunca os identificadores. O resumo é o instantâneo da última consulta bem-sucedida: os campos de data editados e ainda não aplicados acendem um aviso próprio ("Há valores editados que ainda não foram aplicados"), e uma consulta recusada (período invertido, por exemplo) não vira filtro aplicado. Os dropdowns continuam aplicando ao escolher e os botões Aplicar e Limpar continuam os mesmos. Recolher e expandir só trocam a visibilidade do corpo: não consultam, não limpam campos e não mudam resultados (teste com contagem de consultas).

**Histórico (Movimentações).** As sub-abas passaram a "Histórico, Registrar entrada, Registrar obrigação", com o Histórico como visão principal. Pagamentos e entradas continuam em duas listas (as consultas são duas, e intercalá-las exigiria uma regra de ordenação nova na interface). Cada linha é um cartão: selo de tipo (Pagamento com seta para cima, Entrada com seta para baixo), data, beneficiário ou descrição, conta e meio à esquerda; valor e situação à direita, alinhados. O valor é o texto do serviço, sem sinal calculado.

**Formulários de entrada e de obrigação.** Os mesmos campos, na mesma ordem de foco, em grupos com título curto e divisor: entrada em "Identificação da movimentação", "Valor e data", "Conta e meio de recebimento" e "Informações complementares"; obrigação em "Identificação da obrigação" (fornecedor, categoria, descrição), "Valor e condição de pagamento" e "Datas". Duas colunas a partir de 992 px de largura da janela (o breakpoint `lg` que os formulários já usavam) e uma abaixo disso.

**Pendências.** Ordem: cabeçalho compacto (título; a descrição só existe no Histórico, onde explica a data), referência, resumo (o total em aberto de fornecedores, já fornecido pelo serviço, ganha o cartão escuro de destaque; o corpo do valor desce de 36 para 28, 24 ou 20 px conforme o comprimento do texto, para que um valor extenso não quebre no meio do número), ação Nova obrigação, filtros e a lista. Nova obrigação só navega para o formulário de Movimentações (não há formulário duplicado). Cada obrigação é um cartão com o selo de estado (rótulo do serviço; "Vencida" com ícone de atenção quando vencida e em aberto), vencimento e janela, quadro de valores (original, pago líquido, cheques pendentes e saldo em aberto em destaque) e o botão Pagar só onde o estado permite. Quitada e cancelada ficam em fundo recuado e título discreto.

**Pagamento e prévia.** O painel abre logo abaixo da obrigação escolhida, em blocos: "Obrigação selecionada" (identificação, vencimento, valor original, pago e em aberto), "Dados do pagamento", "Prévia financeira" (painel próprio com a frase da prévia e o quadro de valores do serviço: valor original, já pago, em aberto, saldo da conta hoje, saldo projetado hoje e, só quando difere, o saldo projetado na data) e "Confirmação". Com saldo negativo o painel da prévia muda para a superfície e a borda de alerta, o aviso vem com ícone e texto, e a caixa "Confirmo o saldo negativo" continua obrigatória. Qualquer edição invalida a prévia e esconde o quadro. Token de confirmação, prévia obsoleta e idempotência continuam inteiramente no serviço.

**Descoberta da validação desktop.** Uma coluna com `expand` dentro de `Row(wrap=True)` renderizou um retângulo cinza sem conteúdo no aplicativo real (os testes de unidade não veem isso). O cabeçalho de `PainelFiltros` usa `ResponsiveRow`.

**Limites.** As capturas são a 96 DPI, em um monitor, sem leitor de tela e sem aprovação do cliente. Não há paginação, busca textual nem exportação (não existem nos contratos).

## 11. D4 — Cadastros

Mesma fundação (cores, tokens, Segoe UI, controles nativos); nada de novo na paleta. Dois acréscimos compartilhados em `componentes.py`: `linha_cadastro` e o parâmetro opcional `icone` de `aba`.

**Faixa de sub-abas.** Cinco botões nativos com ícone discreto e texto (Funcionários, Fornecedores, Categorias, Contas financeiras, Meios de pagamento); o texto continua sendo o rótulo do botão (o nome na UIA não muda). A selecionada fica em dourado. Em largura estreita a faixa quebra em duas linhas sem sobreposição (medido: 900 e 640).

**Linha de listagem (`linha_cadastro`).** Cartão interno com borda `BORDA`: identificação principal (16 px, semibold), detalhe secundário quando já existia (tipo, saldo inicial e data da conta; natureza e tipo do meio) e a situação por selo com ícone e TEXTO. Ativo: verde discreto (`SUCESSO` sobre `SUPERFICIE_SUCESSO`). Inativo: neutro (`SECUNDARIO` sobre `HOVER`, título em `SECUNDARIO`), legível. O item escolhido no seletor ganha o selo "Selecionado" (dourado) e fundo `HOVER`; a cor nunca é o único sinal. A partir de `md` identificação e selos ficam lado a lado; abaixo, empilhados. Nomes extensos quebram em linhas; homônimos continuam numerados `(n)` (em Funcionários, o número vem do rótulo do serviço e a situação sai do título, pois o selo já a mostra: `titulo_funcionario`).

**Listagem vazia.** O mesmo convite de antes, em cartão discreto.

**Formulários.** Painéis lado a lado (Cadastrar e Gerenciar) a partir de `md`; Abrir conta em duas colunas (Nome e Tipo; Saldo e Data), empilhados abaixo de `md`, na ordem de foco do formulário. Comportamento, campos, validações, mensagens e confirmações são os da M3 (inclusive DT-01: `value` do dropdown editável só vale se o texto exibido é o rótulo da opção).

**Funcionários.** O título interno passou de "Funcionários" para "Cadastro de funcionários" (não repete a sub-aba); as abas Cadastro, Pagamento e Histórico e estorno ganharam ícone. Os painéis, as prévias e as confirmações financeiros não foram tocados.

**Pendências que a D4 deixou para a D5 (tratadas na seção 12, exceto a seleção por clique na linha, que não mudou para não alterar contrato):** concordância "Categorias cadastrados" (herdada da M3); título e descrição internos de Funcionários ainda formam uma segunda camada sob a faixa principal; painel "Cadastrar" mais baixo que "Gerenciar" deixa vazio ao lado; a lista só mostra o item escolhido pelo seletor (não há seleção por clique na linha, pois isso mudaria o contrato); espaçamentos entre painéis e a lista.

## 12. D5 — Acabamento visual

Sem mudança de paleta, fonte, escala ou tokens. Padrões consolidados:

**Sub-abas (`aba`).** Um só desenho para Movimentações, Cadastros e Funcionários: dourado e texto escuro quando selecionada, **mais borda marrom de 2 px** (o destino atual não depende só da cor), ícone discreto, rótulo completo como texto do botão. `secundaria=True` (abas dentro de uma aba, caso de Funcionários) mantém o desenho e reduz a altura. Quebra em duas linhas é aceita.

**Painéis.** `painel(..., acao=)` põe uma ação na linha do título (Nova obrigação, em Pendências). `PainelFiltros` recolhido ocupa título, resumo aplicado, aviso de "valores editados ainda não aplicados" e nota à esquerda e o controle de expansão à direita, na mesma altura; recolher e expandir só trocam a visibilidade do corpo.

**Espaço antes do primeiro registro.** Mensagens vazias não ocupam linha (`status` visível só com texto); o aviso de escopo de Pendências e Movimentações ("Ainda não existem: ...") continua com o mesmo texto, agora depois do conteúdo; espaçamentos de listas e painéis pelos tokens (`ESPACO_S`, `ESPACO_M`, `ESPACO_L`).

**Pendências.** Indicadores: a partir de 1100 px os três lado a lado; abaixo, o total em linha própria e os outros dois em duas colunas (uma coluna abaixo de 576 px). O identificador da obrigação, completo, fica no rodapé do cartão em texto auxiliar (texto simples: o Flet 1.1.2 não expõe `selectable` como texto na UIA).

**Cadastros.** Mensagens de validação e de resultado aparecem dentro do painel que as originou (cadastro, gerenciamento ou lista): é um único controle `status` que muda de painel, nunca duplicado. Cadastrar e Gerenciar (Fornecedores e Categorias) ficam lado a lado com a mesma altura a partir de 900 px de janela (`ParDePaineis`, sem altura fixa) e empilhados abaixo; a ordem de foco é a mesma. Concordância: "Categorias cadastradas". Em Funcionários, a aba Cadastro não repete título e descrição (Pagamento e Histórico e estorno os mantêm).

**Início e erro de abertura.** Etapas da configuração com selo de texto (Concluído/Pendente), borda de atenção nas pendentes e barra de progresso derivada dos mesmos passos do serviço. Tela de erro de abertura: mensagem principal e garantia de preservação à vista; local do banco e trecho técnico em "detalhes técnicos", recolhidos por padrão e completos.

**Limites.** 96 DPI, um monitor, sem leitor de tela, sem homologação do cliente. A seleção de item continua pelo seletor (não por clique na linha). "Cadastrar" e "Gerenciar" em Funcionários seguem em `ResponsiveRow` (alturas podem diferir); em Funcionários a mensagem continua no cabeçalho fixo (contrato estrutural), não no painel.

## 13. Fechamento da M4.2: interface congelada

D3, D4 e D5 estão concluídas e a interface Rural Premium não recebe novos refinamentos nesta fase. Dos 14 refinamentos de acabamento tratados na D5, 11 foram implementados integralmente; UX-06 (aproveitamento vertical), UX-07 e UX-14 foram implementados em parte e **aceitos assim** (evidência: relatório da D5, nas evidências externas do projeto). Nenhum item novo de acabamento foi aberto. Tokens, paleta e especificações aprovadas das seções 2 a 6 não mudaram.

Alterações visuais posteriores à D5, na E2.1, limitam-se ao texto "Selecionado: ..." de Cadastros e de Funcionários, que agora preserva a numeração `(n)` de homônimos (mesmo rótulo já mostrado no seletor e na lista; o identificador escolhido e o DT-01 não mudaram). Não há homologação do cliente: a aprovação visual continua pendente.
