# Encerramento do processo desktop (M4.2-E2.1 e E3.1)

Nota técnica sobre o achado A1 e sobre `src/casa_v2/encerramento.py`. Não é homologação do cliente nem validação do executável empacotado: tudo abaixo foi medido com o aplicativo iniciado por `python -B -m casa_v2 --dados <pasta sintética>`, com bancos sintéticos fora do repositório.

## 1. Contexto

Achado A1: depois de fechar a janela de forma normal (pelo mesmo caminho do botão de fechar da janela), o processo Python do aplicativo podia continuar vivo e ocioso, sem uso de CPU. Antes da correção, com um banco sintético de 3000 entradas, o processo permaneceu vivo em 5 de 5 execuções (pelo menos 25 s e, na execução sem instrumentação, pelo menos 90 s). Com banco pequeno encerrava em cerca de 0,5 s; na E2 um banco de 300 entradas ficou vivo 31,9 s em uma de quatro tentativas.

É preciso distinguir **desaparecimento da janela** de **saída do processo**: a janela sumia em cerca de 0,25 s em todos os casos; o cliente Flet (`flet.exe`) também saía; o que permanecia era o `python.exe` da aplicação. A medição correta é o código de saída e o instante em que o processo termina, não o sumiço da janela.

## 2. Causa demonstrada

No CPython 3.14.7, `_ProactorBasePipeTransport._call_connection_lost` chama, num bloco `finally` e nesta ordem, `sock.shutdown()`, `sock.close()`, `server._detach()` e marca o transporte como encerrado. Quando o cliente reinicia a conexão local, o `shutdown()` levanta `ConnectionResetError` (WinError 10054); `close()` e `_detach()` são pulados e o transporte continua em `Server._clients`. O Flet, ao sair, aguarda `Server.wait_closed()` (`flet_socket_server.py`, em `close()`), que só termina quando não há clientes ligados; ele não termina, e o processo fica vivo.

Provas na aplicação real (evidências da E2.1): pilha e tarefas mostram a tarefa principal suspensa em `wait_closed`, com o laço ocioso e `fechar_banco` já concluído; o rastreio registrou o `ConnectionResetError`, com o servidor ainda ligado e o soquete ainda aberto, e 1 cliente ligado; um contrafactual externo, tolerando esse erro só no processo de diagnóstico, fez `conn.close()` terminar em 1 ms e o processo encerrar em 1,75 s com código 0.

**O que não foi demonstrado:** por que o volume de registros influencia a ocorrência natural do reset. A hipótese de que a árvore grande de controles causaria o A1 foi descartada (ela explica o A2, outro assunto). O reset natural do cliente **não foi reproduzido em isolamento**.

## 3. Implementação atual (`encerramento.py`)

- `proteger_encerramento_asyncio()` é chamada em `main.executar` antes de `ft.run`. Só atua no Windows; em outros sistemas devolve `False`.
- Depende de **API privada** do CPython (`asyncio.proactor_events._ProactorBasePipeTransport._call_connection_lost`) e tem **alcance global**: afeta todos os transportes Proactor do processo, não só os do Flet.
- Não captura nada em volta do método original. Durante a chamada, `transporte._sock` é trocado por `_SoqueteProtegido`, cujo `shutdown()` tolera somente `ConnectionError`; `fileno`, `close` e o resto são delegados ao soquete real.
- A limpeza (`close`, `_detach`, marcação) e a execução única do callback `protocol.connection_lost` são feitas pelo código original da stdlib. Erros do callback, inclusive `ConnectionError`, se propagam normalmente.
- Se a chamada original termina com erro sem concluir a limpeza (por exemplo, `shutdown()` falha com erro que não é `ConnectionError`), o soquete real é devolvido ao transporte e o erro se propaga, como na stdlib.
- Transporte já encerrado, ou sem soquete, é repassado ao original sem envoltório.
- Idempotente: a função instalada leva uma marca; repetir a aplicação devolve `False`, sem aviso e sem trocar o método.
- Não usa `os._exit`, encerramento forçado, espera fixa, tempo limite nem cancelamento de operações.

## 4. Falhas simultâneas

| Callback | `shutdown()` | Resultado |
|---|---|---|
| erro | `ConnectionError` (tolerado) | o erro do callback é propagado; limpeza completa; callback uma vez |
| sem erro | `ConnectionError` | descartado; limpeza completa |
| sem erro | erro que não é `ConnectionError` | propagado; soquete real restaurado; limpeza não feita (semântica da stdlib) |

Na stdlib sem a proteção, o erro do `shutdown()` sobrepõe o do callback; o teste de controle documenta isso. **Limitação registrada:** a combinação "callback com erro e `shutdown()` com erro **não** tolerado" não foi exercitada especificamente pelos testes de falha simultânea (eles usam `shutdown()` com `ConnectionResetError`). Pelo desenho (o original continua responsável por tudo) não há razão para comportamento diferente do da stdlib, mas isso não está demonstrado por teste e **não é uma regressão comprovada**.

## 5. Compatibilidade

Runtime validado: Windows x64, CPython 3.14.7, Flet 1.1.2, Flet Desktop 1.1.2.

A proteção só é aplicada se o `__code__.co_names` do método original contiver os nomes esperados (`_called_connection_lost`, `_protocol`, `connection_lost`, `_sock`, `shutdown`, `close`, `_server`, `_detach`). Esse detector é **estrutural**, não uma assinatura integral da implementação: uma versão com a mesma lista de nomes e lógica diferente seria aceita. Padrão incompatível, ou transporte ausente no Windows, gera `RuntimeWarning` e a proteção não é aplicada. Não há compatibilidade universal afirmada; outra versão do Python ou do Flet exige reconferir o método original e repetir os testes e a validação desktop.

## 6. Teste de controle e remoção futura

`tests/test_encerramento_asyncio.py::test_H_controle_sem_a_protecao_o_wait_closed_trava` roda o cenário **sem** a proteção e espera que o `wait_closed` trave. Se esse teste passar a falhar, a stdlib em uso corrigiu o defeito. A cada mudança de runtime (Python, Flet, Flet Desktop ou empacotador):

1. conferir a implementação original de `_call_connection_lost` na versão nova;
2. executar o teste de controle sem a proteção;
3. verificar se o defeito foi corrigido;
4. reavaliar ou remover o patch conforme a evidência;
5. revalidar o fechamento no executável efetivo.

A proteção não deve ficar indefinidamente sem necessidade.

## 7. Evidências (externas ao repositório)

Pasta `C:\Projetos\Casa-do-Leite-V2-evidencias\M4-2E-VALIDACAO-INTEGRADA\`, subpastas `E2-1-CICLO-DE-VIDA`, `E3-1-RESSALVAS-AUDITORIA` e `E4-CONSOLIDACAO`:

- testes sobre transporte Proactor real, com falha injetada no `shutdown()` e/ou no callback (o reset natural não foi reproduzido em isolamento);
- reprodução natural do defeito na aplicação e contrafactual (E2.1);
- mutação localizada: 9 de 9 na E2.1 e 13 de 13 na E3.1 (um sobrevivente inicial, E31_6, corrigido por reforço do teste e morto na reexecução); D4_14 morto isoladamente;
- encerramento desktop e fechamento durante backup ativo, com reabertura e integridade;
- regressão completa da E3.1: 1550 passed, 4 skipped em 151,57 s, saída 0;
- parecer da auditoria independente (E3) e da revisão complementar, favorável.

Resultados da E3.1 (tempos desde o pedido de fechamento): banco pequeno 0,25 s; 3000 entradas 1,75 s; 8000 entradas 2,74 s; após backup concluído 1,5 s (3000) e 2,72 s (8000); com backup ativo no fechamento 2,77 s (3000) e 4,76 s (8000); reabertura posterior sem problema.

## 8. Limites operacionais

Alvo adotado para validação: encerrar em até 10 s com a tela estabilizada e em até 10 s depois de concluída uma operação crítica ativa (backup). Esses limites são critério de validação, não requisito histórico do produto.

(Atualização A2.1/A2.2: o histórico passou a ser carregado sob demanda e paginado em 50 registros; nas execuções em janela real com 300, 3000 e 8000 entradas o encerramento levou 0,4 a 0,5 s, código 0, ver `docs/A2_DESEMPENHO_HISTORICO.md`; a confirmação no executável candidato continua pendente.) O A2 é uma ressalva de desempenho distinta, no estado anterior à A2.1/A2.2: se a janela é fechada enquanto o Flet ainda processa o diff de uma tela com milhares de linhas (Movimentações com 8000 entradas), o pedido de fechamento só é atendido depois (18,6 s numa execução; 34,6 s numa execução instrumentada). Esse limite **não** é declarado atendido durante processamento ativo de grandes diffs. Ver `docs/ESTRUTURA_INTERFACE.md`, seção 6.

Não testados: queda de energia, encerramento forçado do processo, janela em outro DPI ou com mais de um monitor, e o executável empacotado.
