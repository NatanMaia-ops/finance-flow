# Consultas financeiras centralizadas e navegação (DEV-01C2)

Implementação somente leitura das consultas financeiras centralizadas, dos adaptadores puros correspondentes e da
estrutura compartilhada de navegação Flet Desktop. Nenhum arquivo protegido (`domain.py`, `calculations.py`,
`esquema.py`) foi alterado e nenhum novo tipo de operação de escrita financeira foi criado.

## 1. Serviços e contratos (`src/casa_v2/aplicacao/consultas_financeiras.py`)

`ServicoConsultasFinanceiras(repo, hoje=date.today)` carrega um instantâneo consistente (`repo.carregar()`), valida o
`Ledger` inteiro (`domain.validate_ledger`), constrói o índice (`calculations.construir_indice`) uma única vez por
consulta e devolve valores monetários exclusivamente em centavos inteiros (`int`, nunca `float`). Nenhuma chamada grava
no banco ou altera `revisao`, `cabeca`, `operacao_registrada`, `auditoria` ou `testemunha`, permanecendo disponível
inclusive durante `HistoriaPendente`.

### 1.1 Posição financeira (`posicao_financeira(referencia=None) -> PosicaoFinanceira`)
- **Por conta (`PosicaoConta`):** `conta_id`, `nome`, `natureza_conta`, `ativo`, `saldo_real_centavos`
  (`calculations.saldo_real`), `cheques_a_compensar_centavos` (`calculations.cheques_a_compensar`) e
  `saldo_apos_cheques_centavos` (`saldo_real - cheques_a_compensar`). Contas com `data_abertura > referencia` não entram
  na posição até sua abertura, reproduzindo a regra de `saldo_real_consolidado`.
- **Consolidado (`PosicaoFinanceira`):** `saldo_real_consolidado_centavos` (`calculations.saldo_real_consolidado`),
  `cheques_a_compensar_total_centavos` (`calculations.cheques_a_compensar_total`),
  `total_pendencias_fornecedores_centavos` (`calculations.total_pendencias_fornecedores`) e
  `disponivel_operacional_centavos` (`calculations.disponivel_operacional`).
- O disponível operacional consolidado nunca é exposto como campo de uma conta individual.

### 1.2 Consulta centralizada de pendências (`consultar_pendencias(...) -> ConsultaPendencias`)
- Filtra obrigações estritamente por `calculations.obrigacao_de_fornecedor(o)` e `o.data_origem <= referencia`.
- **Regra crítica:** obrigações técnicas (`natureza="pagamento_avulso_funcionario"`), inclusive quando o pagamento do
  funcionário foi estornado, nunca entram na listagem nem têm `saldo_aberto` avaliado como pendência de fornecedor.
- Determina se a obrigação está em aberto a partir de `calculations.obrigacoes_pendentes` e calcula valores e estados
  por `total_pago_liquido`, `cheques_pendentes_obrigacao`, `saldo_aberto`, `estado_obrigacao` e `janela_vencimento`.
- Apenas obrigações efetivamente em aberto (`PENDENTE` e `PARCIAL`) recebem janela de vencimento ativa (`vencida`,
  `hoje`, `proximos_7`, `proximos_30`); obrigações `EM_COMPENSACAO`, `QUITADA` e `CANCELADA` aparecem em `janela="todas"`,
  mas não entram indevidamente nos filtros de atraso ou vencimento próximo.
- Filtros suportados (falhando fechado com `ValidationError` em entradas fora do contrato): `referencia`,
  `fornecedor_id`, `vencimento_inicio`, `vencimento_fim`, `janela` e `situacao`.

### 1.3 Histórico unificado de pagamentos (`historico_pagamentos(...) -> HistoricoPagamentos`)
- Reúne em ordem cronológica (`data` e ordem do `Ledger`) os pagamentos de fornecedores e os pagamentos avulsos de
  funcionários.
- Para fornecedores, expõe a obrigação vinculada (`obrigacao_id`, `obrigacao_descricao`, `obrigacao_vencimento`); para
  funcionários, esses campos permanecem `None` para não confundir obrigação técnica com dívida de fornecedor.
- Situação derivada do `Ledger`: `ATIVO` ou `ESTORNADO` (meios comuns, com data e motivo do estorno) e `CHEQUE_EMITIDO`,
  `CHEQUE_COMPENSADO`, `CHEQUE_DEVOLVIDO` ou `CHEQUE_CANCELADO` (via `domain.estado_cheque_em_eventos`, com número do
  cheque, data `bom_para` e lista ordenada de eventos).
- **Recorte temporal do histórico:** os filtros `data_inicio` e `data_fim` filtram exclusivamente a **data do pagamento**
  (`Pagamento.data`). A situação e os detalhes exibidos representam sempre o **estado atual acumulado no livro
  financeiro**, incluindo estornos e eventos posteriores de cheques. A data de referência selecionada nas abas de
  Posição Financeira e Pendências não transforma o histórico em uma consulta retrospectiva do estado naquela data.
- Filtros suportados: `data_inicio`, `data_fim`, `tipo_beneficiario` (`todos`, `fornecedor`, `funcionario`), `conta_id`
  e `beneficiario_id`.

### 1.5 Extrato individual da conta (FIN-01B) — `extrato_conta(conta_id, *, data_inicio=None, data_fim=None, referencia=None) -> ExtratoConta`

Somente leitura, sobre um único snapshot do Ledger (`revisao` e `cabeca` no resultado). Aberto na tela por Cadastros >
Contas financeiras > "Ver extrato" (`tela_extrato.py`, `AdaptadorConsultasFinanceiras.consultar_extrato`); sem item novo no menu.

- **Quatro saldos distintos:** `saldo_abertura` (fixo), `saldo_anterior` (fim do dia anterior ao início do período; é a abertura
  quando o período a inclui), `saldo_final` (fim do período) e `saldo_atual` (na referência, "hoje"). O saldo final de um período
  histórico nunca é comparado com o saldo de hoje.
- **Datas efetivas, as mesmas de `calc.saldo_real`:** entrada em `data`; pagamento comum em `data` e seu estorno em `estorno.data`;
  transferência em `data` (origem sai, destino entra) e, se estornada, o estorno desfaz em `estorno.data`; cheque só sai no
  evento que o leva a COMPENSADO e volta no que o tira de COMPENSADO (a transição vem de `domain.estado_cheque_em_eventos`).
  Emissão de cheque, cancelamento e devolução sem compensação são linhas informativas, sem efeito no saldo; os cheques emitidos e
  não compensados aparecem à parte (`cheques_a_compensar_centavos`). Eventos posteriores à referência ficam de fora e um período
  que a ultrapassa é cortado nela; um início anterior à abertura começa na abertura.
- **Ordem determinística:** data, depois créditos antes de débitos (informativas por último), depois tipo e posição do registro no
  Ledger. A ordem nunca depende do id.
- **Consistência:** cada saldo acumulado (atual, anterior e final) é conferido contra `calc.saldo_real` na mesma data e no mesmo
  snapshot; qualquer diferença levanta `ValidationError` ("extrato: divergencia ...") sem valores, e a tela mostra só uma
  mensagem controlada. Nenhum protegido foi alterado.
- **Tela:** resumo (saldo de abertura ou anterior, entradas, saídas, saldo final, saldo atual), filtro por período (`dd/mm/aaaa`),
  linhas paginadas de 50 (trocar de página não relê o Ledger), estado vazio e erros traduzidos. O sentido é dito em texto
  ("Entrada"/"Saída"). Sem edição, exclusão, exportação nem impressão.
- Testes: `tests/test_extrato_conta.py` e `tests/test_extrato_interface.py`; mutação seletiva: `mutacao.py --fin01b`.

### 1.4 Cadastros auxiliares e lacuna de inicialização

> Atualização da M1 (working tree, ainda não commitada; ver `docs/M1_FUNDACAO_OPERACIONAL.md`): a lacuna descrita abaixo
> foi tratada pela M1, que criou os serviços de cadastro de fornecedores e categorias, a inicialização dos oito meios padrão
> e a abertura de contas. O texto abaixo é o diagnóstico original do C2 e fica como registro.

- `listar_cadastros(incluir_inativos=True)` lista fornecedores, categorias, contas, meios e funcionários existentes no
  `Ledger` para alimentar os filtros de consulta.
- **Fato diagnosticado sobre a inicialização do banco:** `RepositorioSqlite.criar()` cria o banco vazio (`revisao=0`),
  sem registros iniciais em `fornecedor`, `categoria`, `conta` ou `meio`. No domínio existe `catalogo_inicial_meios()`,
  mas não há serviço de semeadura de produção nem serviços de cadastro de fornecedores, categorias, contas ou meios.
- **Proposta objetiva para os incrementos de escrita:**
  1. Criar operação explícita e idempotente de inicialização do catálogo de meios (classificando explicitamente
     `TipoInstrumento.COMUM` e `TipoInstrumento.CHEQUE`, evitando deixar novos meios como `INDETERMINADO`).
  2. Implementar serviços dedicados e auditados (`operation_id`) para cadastro/ativação de `Fornecedor` e `Categoria`, e
     operação financeira específica para abertura de `ContaFinanceira` (tratada em `TIPOS_FINANCEIROS`, pois
     `saldo_abertura` afeta diretamente `saldo_real` e não deve ser alterada durante `HistoriaPendente`).

## 2. Adaptadores puros, navegação compartilhada e tela Flet

- `src/casa_v2/interface/consultas.py` (`AdaptadorConsultasFinanceiras`): converte datas `dd/mm/aaaa`, formata valores em
  reais, desambigua homônimos nos filtros e produz textos explícitos de situação além de cor. Sem Flet, sem SQL e sem
  `float`.
- `src/casa_v2/navegacao.py` (`EstruturaNavegacao`, `AplicacaoCasaDoLeite`, `painel`, `configurar_pagina`): extrai a
  identidade visual aprovada no C1 (`tema.py`), prioriza **Pendências e Pagamentos** como tela inicial, preserva o
  acesso integral a **Funcionários** (`TelaFuncionarios`) e recolhe automaticamente a barra lateral em barra superior
  compacta quando a largura da janela é inferior a `760px`.
- `src/casa_v2/tela_financeiro.py` (`TelaFinanceiro`): oferece navegação interna para **Pendências**, **Posição
  Financeira** e **Histórico**, sem botões falsos de pagamento, cancelamento ou estorno.

### 2.1 Ajustes de interface após a homologação visual (29/11/2026)

Somente interface; nenhuma regra financeira, cálculo, persistência ou esquema mudou.

- **Filtros e campos legíveis.** O `Dropdown` do Flet dimensiona o campo pelo texto do menu, em fonte menor, e corta o valor
  selecionado a 16 px (visto com o beneficiário mais longo a 760 px úteis). Cada dropdown de filtro fica dentro de um `Row`
  com `expand`, que o faz ocupar a coluna inteira (`_campo_largo`). `expanded_insets` não tem efeito no cliente 1.1.2
  (experimento isolado). Abaixo de 992 px os filtros ficam um por linha; a partir daí, dois por linha, com Fornecedor e
  Beneficiário em linha própria.
- **Erro de seção uma única vez.** O erro de Pendências, Posição ou Histórico aparece somente no cartão da própria seção
  (com a largura dela). O texto geral do topo (`status`) fica reservado a erros gerais, como a falha de carga dos filtros. O
  erro de uma seção continua sem contaminar as outras (`erros_secao`).
- **Cartões de resumo com altura uniforme.** Pendências (3 cartões) e Posição (4) ficam em `Row(intrinsic_height=True)`
  com os cartões esticados ao mais alto; nunca há altura fixa. Janela útil de 1100 px ou mais: uma linha; de 576 a 1099 px:
  três por linha (Pendências) ou pares (Posição); abaixo disso: um por linha. `EstruturaNavegacao` avisa a tela
  financeira a cada redimensionamento (`ouvintes_largura`).
- **Faixa compacta com a largura inteira.** A coluna raiz usa `horizontal_alignment=STRETCH`.
- **Funcionários.** Depois de um pagamento registrado, os campos do formulário são limpos, a prévia e a confirmação de
  saldo negativo são reiniciadas e a mensagem de sucesso permanece até a próxima edição do formulário ou outra operação.
  Falha (inclusive prévia obsoleta) nunca apaga o que foi digitado.
- **Navegação.** Ao voltar de Funcionários, o Financeiro recarrega os dados e preserva a aba e os filtros do Histórico.

## 3. Demonstração sintética e testes

Para abrir a demonstração com banco temporário e dados sintéticos (nunca acessa banco existente):

```powershell
.\.venv\Scripts\python.exe -B tests\apoio\demo_consultas_financeiras.py
```

Assim como em `docs/INTERFACE_FUNCIONARIOS.md`, caso utilize um cliente Windows local do Flet, defina `FLET_VIEW_PATH`
apenas na sessão de demonstração apontando para a pasta verificada que contém `flet.exe`.

Testes automatizados e prova por mutação:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_consultas_financeiras.py tests\test_interface_consultas.py tests\test_tela_financeiro.py tests\test_c2_ajustes_interface.py
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --c2
.\.venv\Scripts\python.exe -B tests\medidas\mutacao.py --c2-ajustes
```
