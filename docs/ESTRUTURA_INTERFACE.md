# Estrutura visual e navegação (M3.1)

Estado (M4.2-E4): consolidada e **commitada** na branch `feature/m4-preparacao-entrega` (cinco áreas, D1 a D5; ver o fechamento na seção 6). A descrição abaixo nasceu na M3 e foi atualizada nas etapas seguintes. Estrutura e navegação (M3.1), movimentações (M3.2), cadastros (M3.3) e início da operação com tela Início (M3.4): nenhuma regra financeira, serviço novo ou indicador novo. A validação com a janela é automatizada e parcial (ver seção 4); não é homologação do produto.

## 1. Cinco áreas (`src/casa_v2/navegacao.py`; Sistema entrou na M4.2-D1, ver `docs/DESIGN_SYSTEM.md`)

| Área | O que mostra hoje | Tela reaproveitada |
|---|---|---|
| Início | preparo de primeiro acesso (início da operação, meios, primeira conta), atalhos, posição consolidada e por conta | `TelaFinanceiro`, seção Posição Financeira, e `tela_inicio.py` |
| Movimentações | histórico de pagamentos e de entradas; registrar entrada; registrar obrigação | `TelaFinanceiro` (seções Histórico, Registrar entrada e Registrar obrigação) e `tela_movimentacoes.py` |
| Pendências | obrigações de fornecedores, com filtros, e a ação Pagar (parcial ou total) | `TelaFinanceiro`, seção Pendências, e `PainelPagamentoFornecedor` |
| Cadastros | funcionários (C1 integral), fornecedores, categorias, contas financeiras e meios de pagamento, em sub-abas | `TelaFuncionarios` e `tela_cadastros.py` |
| Sistema (M4.2-D1) | exclusivamente backup e segurança: última cópia válida, criar backup agora, abrir pasta de backups, avisos e orientação de cópia externa. Fica no rodapé do menu lateral, separada da operação; o painel saiu do Início | `PainelBackup` (`tela_backup.py`), instância única |

A aplicação abre em Início. Em Sistema o painel de backup não é recriado nem reconferido ao navegar (a conferência roda ao abrir e depois de cada tentativa), e uma criação em andamento continua se o operador trocar de área. Sem a pasta de backups da sessão (demonstrações), Sistema só informa que não há pasta. As abas internas da `TelaFinanceiro` ficam escondidas dentro da aplicação (`definir_abas_visiveis(False)`); isoladas, a tela continua só de consulta, com as três abas e sem formulários nem Pagar.

## 1.1 Movimentações e pagamento (M3.2)

Toda escrita passa por `interface/movimentacoes.py` (sem Flet), que converte o texto (reais e datas, sem `float`), chama `ServicoMovimentacoes` e traduz as recusas em `interface/mensagens.py`; o serviço decide e recusa de novo. Registrar entrada e registrar obrigação são sub-abas de Movimentações (a área abre no Histórico). O pagamento abre em Pendências, logo abaixo da obrigação escolhida: valor inicial igual ao saldo em aberto, "Pagar o saldo total", prévia do serviço, confirmação explícita do saldo negativo e descarte da prévia obsoleta (`FluxoPagamentoFornecedor`, no padrão de `FluxoPagamento`). Depois de gravar, Início, Pendências e Histórico releem o banco. As entradas usam o período e a conta do histórico; com filtro de beneficiário elas não se aplicam. Sem opção elegível, o formulário explica e não grava. Não existem cancelamento nem estorno de obrigação ou de pagamento de fornecedor, nem cheque.

## 1.1.1 Movimentações e Pendências na D3 (M4.2-D3)

As sub-abas de Movimentações são "Histórico, Registrar entrada, Registrar obrigação" (o Histórico abre primeiro). Em Movimentações e em Pendências os filtros ficam em painel recolhível, recolhido por padrão, com o resumo dos filtros aplicados e um aviso quando há campos editados e não aplicados (`componentes.PainelFiltros`; `tela_financeiro.resumo_de_filtros`). A Pendências ganhou o botão Nova obrigação, que apenas navega ao formulário de Movimentações (`ir_para("obrigacao")`). `TelaFinanceiro.definir_movimentacoes` recebe o parâmetro opcional `ao_nova_obrigacao`; sem ele (tela isolada, só consulta) o botão fica oculto. O painel de pagamento é composto em blocos (obrigação, dados, prévia financeira, confirmação) sem alterar os atributos que os testes e o fluxo usam (`previa`, `aviso_saldo`, `saldo_negativo`, `btn_confirmar`). Detalhes visuais em `docs/DESIGN_SYSTEM.md`, seção 10.

## 1.2 Cadastros (M3.3)

Usa os serviços da M1 por `interface/cadastros.py` (sem Flet) e `tela_cadastros.py`; os itens são escolhidos pelo `id`, o nome é só rótulo e nomes repetidos aparecem numerados `(n)` (A03 mantido, sem unicidade nova). Fornecedores e categorias: cadastrar, consultar (ativos e inativos), renomear e ativar/inativar; não há exclusão. Contas: abrir em duas etapas (prévia com saldo inicial, data e o aviso de que ambos não poderão ser alterados; depois confirmação), renomear e ativar/inativar; a interface não altera saldo. Meios: lista com natureza e tipo, e "Incluir os meios padrão que faltam" (`inicializar_meios_padrao`, idempotente por nome; o botão só vale quando falta algum). Os meios existentes não são alterados nem reclassificados (A01); cheque aparece como cheque, sem fluxo; não há meio personalizado. Depois de qualquer alteração cadastral a aplicação relê a lista de cada seção, as opções dos formulários de Movimentações, o painel de pagamento, as consultas e o pagamento de funcionários; o serviço continua recusando o cadastro inativo.

Abrir conta exige o início da operação (ver 1.3) e, havendo data de corte, a data de abertura igual a ela. A mensagem de início ausente aponta para a tela Início.

Largura: abaixo de `LARGURA_COMPACTA` (800) o menu lateral (250 px de largura) vira uma faixa de botões no topo.

**D4 (remodelagem).** `tela_cadastros.py` e `tela_funcionarios.py` usam `aba` com ícone e `linha_cadastro` (selo de situação com texto, "Selecionado" no item escolhido, detalhe secundário). Contratos, campos, ações e ordem de foco são os da M3; Abrir conta passa a duas colunas a partir de `md`. Detalhes em `docs/DESIGN_SYSTEM.md` (seção 11). Sem homologação do cliente.

**D5 (acabamento).** Consolidação visual sem mudança de contrato: sub-abas padronizadas, filtros recolhidos compactos, indicadores de Pendências por largura, ID da obrigação no rodapé, mensagens de Cadastros dentro do painel de origem, par Cadastrar/Gerenciar equilibrado, tela de erro de abertura com detalhes recolhíveis e etapas da configuração com selo e progresso. Detalhes em `docs/DESIGN_SYSTEM.md` (seção 12). Sem homologação do cliente.

## 1.3 Início da operação e tela Início (M3.4)

Contratos (sem serviço novo): `ServicoConfiguracaoOperacao` (início único, imutável, não pode ser futuro, uma só operação auditada; replay com o mesmo `operation_id`; outro `operation_id` com a configuração existente é recusado), `ServicoContasFinanceiras` e `AdaptadorMeios`. **Início da operação e data de corte são conceitos distintos**: o corte (`meta.data_corte`, dia 1, opcional) é definido na criação do banco e não tem tela; o início é uma operação do livro. A abertura de conta exige `início <= data de abertura <= hoje` e, havendo corte, `data de abertura == corte`. Consequência: com corte, um início posterior a ele impediria para sempre abrir qualquer conta; `interface/inicio.py` recusa essa data antes de gravar (proteção de interface; o serviço continua decidindo o resto). Nenhuma data é presumida: o campo começa vazio.

`interface/inicio.py` (sem Flet) lê o estado pelos serviços (`consultar_estado_operacao`: início, corte, contas ativas, meios faltantes, passos pendentes) e oferece `FluxoInicioOperacao` (prévia com a consequência da data, cancelamento sem gravar, confirmação por `Intencao`). `tela_inicio.py` mostra, na área Início, o bloco "Preparar a operação" enquanto faltar algo (passos com atalho para Meios e Contas; o início tem o formulário no próprio bloco) e, sempre, os atalhos Registrar entrada, Registrar obrigação, Ver pendências e Abrir Cadastros. Configurado, o início aparece só para leitura. Nada obriga a cadastrar funcionários, fornecedores ou categorias antes.

Navegação: `AplicacaoCasaDoLeite.ir_para(destino)` abre o formulário (`entrada`, `obrigacao`), a área (`inicio`, `pendencias`) ou a seção de Cadastros (`cadastros`, `funcionarios`, `fornecedores`, `categorias`, `contas`, `meios`). Os estados vazios dos formulários de Movimentações têm o botão "Ir para Cadastros" para a seção que resolve a falta. Depois de uma alteração, `atualizar_apos_cadastro` e `atualizar_consultas` releem o bloco de Início, as seções, os formulários e as consultas; voltar a Início sempre relê o banco. Sem conta aberta a posição não é exibida (zero seria um valor inventado): aparece "Posição ainda não apurada".

**Painel de contas (M3.5-A; apresentação M4.2-D2).** Não há conta principal, classificação especial nem preferência de seleção. O Início mostra um cartão por conta financeira (nome, tipo, saldo real do serviço, situação), inclusive as inativas, que continuam aparecendo com o saldo e a marca "Conta inativa" e fundo distinto. Saldo negativo aparece em texto ("Saldo real (negativo)") e com borda de alerta, além da cor; saldo zero aparece normal. O saldo consolidado ocupa uma linha própria na posição consolidada. A interface não calcula saldos: os valores vêm de `consultar_posicao`. A grade usa até três cartões por linha, dois em larguras intermediárias e um em larguras reduzidas, sem altura fixa.

Na D2, a referência e as contas vêm antes do consolidado e dos atalhos; o preparo apresenta três etapas com seus estados reais. A faixa compacta reúne os cinco destinos em uma linha, com ícones acima dos nomes completos e estado atual no nome acessível. O menu lateral agrupa Operação e Administração e mantém Sistema no rodapé.

**Data de corte e início (M3.5-A).** Bancos novos do MVP são criados com `data_corte=None` (o cliente começa a controlar na data em que passar a usar o sistema; não há importação de histórico). O suporte a bancos que já têm corte permanece. `ServicoConfiguracaoOperacao.configurar_inicio_operacao` recusa, dentro da transação e antes de gravar, um início posterior ao corte (`inicio_operacao: posterior ao corte`), sem consumir o `operation_id`; o replay continua idempotente. O formulário de início apresenta a data de hoje só como sugestão (botão "Usar a data de hoje", que apenas preenche o campo): gravar exige prévia e confirmação. O ponto de entrada operacional (`python -m casa_v2 [--dados PASTA]`) cria bancos novos com `data_corte=None`, só com confirmação explícita; ver `docs/INICIALIZACAO.md`.

Para validar com a janela, `tests/apoio/demo_inicio.py` cria só o esquema de um banco novo e vazio, sem semear nem configurar nada (pasta temporária `casa-m34-demo-*`, informada por `CASA_M34_PASTA` para fechar e reabrir o mesmo banco).

## 2. Acessibilidade e automação (Flet 1.1.2, Windows, UIA)

Verificado numa sonda e na aplicação:

- `key` e `ft.Semantics(identifier=...)` **não** chegam como `AutomationId`: a automação usa seletor composto (tipo e nome, dentro da janela do processo iniciado pelo teste).
- Os itens do menu lateral são `TextButton`: entram na ordem de foco (`Tab` percorre Início, Movimentações, Pendências e Cadastros e, por posição, só depois dos controles da tela, Sistema; `Enter` ativa) e o `Invoke` do UIA funciona. O nome do botão leva o sufixo " (atual)" na área ativa (como na faixa compacta), então o seletor aceita o sufixo.
- Correção de uma conclusão da M3.1: um invólucro `ft.Semantics(label=..., button=True, selected=..., exclude_semantics=True)` dava nome estável e bit de seleção no LegacyIAccessible, mas o `Invoke` desse botão **não fazia nada** (nem com `on_tap`). Foi removido.
- Um botão `disabled` do Flet continua com `IsEnabled` verdadeiro no UIA: a checagem de "desabilitado" deve ser pelo efeito (nada é gravado), e `estilo_primario()` agora diferencia visualmente o desabilitado.
- O foco por teclado dos itens do menu não é nomeado pelo UIA; campos de texto e botões dos formulários são (o `Tab` entre eles foi verificado).

## 3. Captura segura da janela

`capture_as_image()` do pywinauto captura o retângulo inteiro da janela, com bordas e sombras que mostram pixels de outras janelas. A rotina usada na M3.1 (fora do repositório) captura só a área cliente, com DPI por monitor, e antes e depois da captura confere, em grade, que cada ponto pertence à janela alvo (`WindowFromPoint` e `GetAncestor`); se um ponto for de outra janela, não grava a imagem.

## 4. Limites

Validado por automação em três tamanhos (cliente 1280x760, 900x700 e 640x640, a 96 DPI) com dados sintéticos; o roteiro financeiro da M3.2 rodou no tamanho grande e os formulários foram conferidos nos três. Não verificado: outros DPI, mais de um monitor, leitor de tela real, contraste medido, o desktop isolado para capturas (a checagem por grade é mitigação, não prova).

## 5. Teclado e dívidas técnicas conhecidas (ajustes finais da M3)

- **Foco por Tab em Cadastros › Contas financeiras:** o Flutter percorre o foco por posição, então dois painéis lado a lado alternavam entre si. Os painéis "Abrir conta" e "Gerenciar conta" ficam empilhados e a ordem segue o formulário (Tipo da conta, Saldo inicial, Data, Ver prévia, Conta, Novo nome, Salvar), nas três larguras. O `Dropdown` comum do Flet 1.1.2 não recebe foco por Tab; com `editable=True` e `enable_filter=True` recebe, e o operador digita para filtrar e escolhe com as setas e Enter. Medido com UIA.
- **Dívida:** os demais `Dropdown` (Movimentações, filtros de Pendências, Fornecedores, Categorias e Funcionários) continuam sem foco por Tab, e o Flet 1.1.2 não tem grupo de travessia de foco. O Tab também intercala os itens do menu lateral por posição.
- **DT-01 (resolvido):** nos dropdowns editáveis de Cadastros › Contas ("Tipo da conta" e "Conta"), o Flet 1.1.2 mantém o `value` quando o operador edita o texto. Agora o `value` só vale se o texto exibido ainda é o rótulo da opção escolhida (`_valor_confirmado`, conferido no uso); texto arbitrário nunca vira identificador, e os rótulos de homônimos (com `(n)`) continuam distinguíveis. O evento de texto só atualiza a tela (prévia e botões): alterar o `value` dentro dele faz o cliente apagar o campo e perder a primeira letra (medido em `M3-VALIDACAO-DEFINITIVA/exp_dd_eventos_*.jsonl`). Depois de abrir uma conta, texto e valor do tipo ficam limpos. Os demais dropdowns do app não são editáveis e não têm esse risco.
- **Funcionários:** o cabeçalho (título, descrição, abas Cadastro/Pagamento/Histórico e mensagem) fica fixo; só o conteúdo rola.
- **Pendências:** a obrigação quitada ou cancelada tem fundo recuado e título discreto; continua listada e consultável.
- **Encerramento (`main.py`):** se a janela não fechar pelo botão Sair ou Fechar, a tela mostra o aviso com o tipo do erro em vez de engolir a exceção. O antigo "encerramento lento isolado" (mais de 10 s, em 1 de 5 execuções) **foi diagnosticado** na M4.2-E2.1: ver a seção 6 e `docs/ENCERRAMENTO_DESKTOP.md`.
- **Pré-requisito de distribuição (backup):** oferecer ao operador a criação de backup com o mecanismo existente (`persistencia/backup.py`), verificar a integridade da cópia, definir a recuperação assistida (restaurar exige `autorizado=True` e registra a perda) e orientar uma cópia externa. A criação e a verificação pela interface existem desde a M4.1 (`docs/BACKUP_OPERACIONAL.md`); a recuperação assistida continua sendo um procedimento técnico, sem tela de restauração, e a cópia externa é orientação ao operador.

## 6. Fechamento da M4.2 (E4): contratos consolidados e ciclo de vida

**Áreas e destinos.** Cinco áreas: Início, Movimentações (Histórico, Registrar entrada, Registrar obrigação), Pendências, Cadastros (Funcionários, Fornecedores, Categorias, Contas financeiras, Meios de pagamento) e Sistema (backup), conforme a seção 1. Quatro são operacionais; Sistema é administrativa e fica no rodapé do menu.

**Configuração inicial.** O Início mostra o preparo em três etapas (início da operação, meios de pagamento, primeira conta) com o estado real de cada uma, enquanto faltar algo; o início da operação é único e imutável e não se confunde com a data de corte (seção 1.3).

**Homônimos e DT-01.** Nomes repetidos são aceitos e aparecem numerados `(n)` no seletor, na listagem e, desde a E2.1, também no texto "Selecionado: ..." (Cadastros e Funcionários), reaproveitando o rótulo já confirmado. O que identifica o item é sempre o `id`; nos dropdowns editáveis de Contas o `value` só vale se o texto exibido ainda é o rótulo da opção escolhida (DT-01, mantido).

**Filtros e prévias.** Filtros recolhíveis em Movimentações e Pendências, com o resumo da última consulta bem-sucedida e aviso de valores editados e não aplicados; o pagamento de fornecedor tem prévia obrigatória e, com saldo negativo, confirmação explícita (`docs/DESIGN_SYSTEM.md`, seções 10 a 12). Nada disso altera contratos financeiros.

**Ciclo de vida do processo desktop (E2.1/E3.1).** É preciso distinguir o desaparecimento da janela da saída do processo. O achado A1 (processo Python vivo e ocioso depois de a janela fechar, reproduzido com bancos sintéticos de 3000 entradas e também em um de 300) foi atribuído a uma limpeza interrompida de um transporte Proactor do CPython 3.14.7 e é tratado por `src/casa_v2/encerramento.py`, aplicado em `main.executar` antes de `ft.run`. Nos cenários executados (banco pequeno, 300, 3000 e 8000 entradas; sem backup, após backup, durante backup ativo e na reabertura) o processo encerrou com código 0 em até 5,7 s. Causa, limites e como remover o patch: `docs/ENCERRAMENTO_DESKTOP.md`. Não se declara resolvido todo problema de desempenho ou de encerramento.

**Limitação de desempenho A2 (dívida técnica aceita).** A interface renderiza todas as linhas das listagens, sem paginação, e o Flet calcula o diff da árvore de controles no mesmo laço de eventos. Com cerca de 8000 entradas a abertura levou cerca de 16 s e, ao fechar a janela enquanto o diff de Movimentações ainda estava em curso, o processo levou 18,6 s (34,6 s numa execução instrumentada), porque o pedido de fechamento só é atendido depois; com a tela estabilizada o fechamento voltou a 1,75 s (3000) e 3,74 s (8000). Paginação ou virtualização ficou fora do MVP; é preciso medir no executável final com volume representativo.
