---
name: casa-ux-workflow
description: Orientar o desenho da interface do Casa do Leite V2 pela rotina do cliente (cinco áreas aprovadas, menos cliques, formulários, mensagens e prevenção de erros). Usar antes de montar ou revisar telas e fluxos.
---

# Fluxo de uso — Casa do Leite V2

Quem usa é o financeiro de um laticínio, no dia a dia: lançar o que entrou, registrar contas a pagar, pagar (inteiro ou em parcelas), conferir o que está pendente e o saldo. A tela deve servir essa rotina, não exibir o sistema.

## Cinco áreas aprovadas: quatro operacionais e uma administrativa (não criar telas redundantes)

- **Início:** posição (saldo por conta, pendências, disponível) e atalhos para o que se faz todo dia.
- **Movimentações:** entradas e pagamentos, com histórico; é onde se registra.
- **Pendências:** obrigações em aberto por vencimento (vencidas, hoje, próximos dias), com o pagamento a partir da linha.
- **Cadastros:** fornecedores, categorias, contas, meios e funcionários.
- **Sistema (administrativa, separada da operação no menu):** backup e segurança dos dados; sem restauração pela tela.

Telas atuais (`tela_financeiro.py`, `tela_funcionarios.py`, `navegacao.py`) migram para essa estrutura sem duplicar fluxo. Funcionalidade nova precisa caber em uma das cinco.

## Princípios

- **Menos cliques:** valores iniciais úteis (data de hoje, conta e meio ativos mais usados), pagar o saldo inteiro em um gesto, abrir o pagamento a partir da pendência, manter filtros ao voltar.
- **Formulário:** campos na ordem em que a pessoa pensa, rótulo visível, valor em reais com `formatar_reais`/`converter_reais` (centavos por baixo), datas `dd/mm/aaaa`, seletores só com opções ativas e válidas (`cadastros_de_pagamento`), foco no primeiro campo com erro.
- **Prevenir erro antes de punir:** desabilitar o que não se aplica, mostrar a prévia com os números que importam (valor em aberto, saldo da conta, saldo depois) e pedir confirmação explícita só quando o serviço exige (saldo negativo). Impedir clique duplo (`submissao.py`).
- **Mensagens:** em português, dizem o que houve e o que fazer; nunca traceback, id ou texto técnico. Toda exceção nova de serviço precisa de tradução em `interface/mensagens.py`; sem ela a tela cai na mensagem genérica.
- **Legibilidade:** uma ação principal por tela, hierarquia clara (valor e situação em destaque), situação por texto e não só por cor, estados vazios que dizem o próximo passo, janela reduzida sem corte.
- Sem dados fictícios na aplicação final; demonstrações usam banco temporário sintético.

## Como aplicar

Parta do serviço e do adaptador que já existem; a tela não calcula saldo nem toca em SQL. Identidade visual em `interface/tema.py` (marrom, bege, dourado). Detalhes de implementação em `casa-flet-ui`; validação com a janela em `casa-desktop-interactive-testing` e `casa-homologacao-desktop`. As skills globais `frontend-design` e `web-design-guidelines` são de web: use só os princípios de hierarquia, rótulos, foco, erro e estado vazio; não como licença para trocar a identidade.
