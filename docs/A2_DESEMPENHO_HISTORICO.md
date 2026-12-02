# A2 — desempenho do histórico financeiro (A2.1 e A2.2)

Estado: **A2 encerrada no código-fonte, sujeita à confirmação no executável candidato** (M4.3-C). Parecer: A2.1 e A2.2 aprovadas com ressalvas. Homologação do cliente pendente.

## O que mudou

**A2.1, carregamento seletivo e cache.** O histórico (pagamentos e entradas) só é montado quando Movimentações é aberta ou quando uma ação a exige. Início carrega a posição; Pendências carrega as pendências; Cadastros e Sistema não tocam o histórico. Os atalhos para formulários (`ir_para`) não materializam o histórico. O histórico já montado é reaproveitado enquanto a chave `(revisão, cabeça da auditoria, filtros)` não muda. Falha ao ler o estado ou ao consultar zera a chave: o resultado anterior nunca é apresentado como atual, e o próximo acesso tenta de novo.

**A2.2, paginação de 50 registros** (`src/casa_v2/paginacao.py`, `TAMANHO_PAGINA = 50`), em Pagamentos registrados e em Entradas registradas, cada lista com seu paginador (barra acima e abaixo, Anterior, Próxima, "Página x de y", "Exibindo a–b de N"; Anterior desabilitado na primeira página e Próxima na última). A paginação é de apresentação: as consultas continuam devolvendo o conjunto completo, com os filtros e a ordem existentes aplicados antes; a tela guarda os itens como dados leves e cria só os cartões da página atual. Sem paginação SQL e sem mudança de contrato de persistência.

Regras mantidas: totais e resumos vêm do conjunto completo, nunca da página; filtro novo volta à página 1 e os mesmos filtros preservam a página; mudar de página refatia sem reconsultar; a página é ajustada se uma alteração reduz os registros; renomeações cadastrais e qualquer gravação (revisão e cabeça mudam) invalidam o cache; falha de consulta preserva a página e se recupera; se só as entradas falham, os pagamentos continuam visíveis.

Não paginadas (decisão deliberada, volume pequeno por natureza): Pendências, listas de Cadastros e histórico por funcionário. Risco residual: centenas de obrigações em aberto (não medido; estimativa de cerca de 0,2 ms por controle em `Page.update`).

## Resultados comparativos (base sintética de 3000 entradas, mesmo instrumento)

| | HEAD 7ed9a70 | A2.1 | A2.2 |
|---|---|---|---|
| Janela utilizável | 12,5 s | 5,8 s | 5,9 s |
| 1ª abertura de Movimentações (handler) | 9,8 s | 7,3 s | 0,52 s |
| Navegação depois de abrir Movimentações | 8,7 a 10 s | 1,4 a 1,9 s | até 0,52 s |
| Filtrar histórico | não medido | 11,9 s | 0,62 s |
| Encerramento normal | 4,7 s | 5,0 s | 0,40 s |
| Memória privada do Flet Desktop | 876 MB | 925 MB (1,58 GB após filtros) | 268 MB |

## Homologação da A2.2 com 300, 3000 e 8000 entradas (janela Flet real, código-fonte)

Tempos de handler no backend, máximo por ação, em ms (metas entre parênteses):

| | 300 | 3000 | 8000 |
|---|---|---|---|
| 1ª abertura de Movimentações (2000) | 241 | 521 | 1062 |
| Navegação entre áreas (1000) | ≤148 | ≤523 | ≤756 |
| Mudança de página (1000) | 209 | 278 | 255 |
| Aplicar e limpar filtros (2000) | 230 | 621 | 870 |
| Encerramento normal (10000), código 0 | 450 | 400 | 450 |

`Page.update` de 110 a 235 ms; primeira resposta visual ao clique de 55 a 82 ms (meta 200); memória do Flet em cerca de 265 MB depois de ciclos repetidos nas três bases. Método: a ação só é concluída depois do fim do handler no backend mais 0,8 s de pixels estáveis (UIA e mouse real, 3000 entradas), corrigido em relação à primeira tentativa da A2.1, que dava a janela por estável antes de o conteúdo chegar.

## Testes e baseline

Nova baseline: **1587 passam e 4 são puladas** (`CDL_ENGINE_ROOT` não definido; oráculo V1 não executado), 202,72 s, saída 0, sem `CDL_ENGINE_ROOT`, com `--basetemp` externo. Conta: 1550 (E3.1) + 9 (A2.1) + 28 (A2.2, `tests/test_a22_paginacao_historico.py`). Mutação em memória da A2.2: **8 de 8 mortos**; mutante da chave sem revisão da A2.1 também morto.

## Limitações expressas

- Bases sintéticas têm 2 pagamentos; só as entradas escalam. A lista de pagamentos com volume só foi exercitada por testes (8000 visões sintéticas), não em janela real.
- A mudança de página fica abaixo da dobra da janela e não é capturável por pixels: valem os tempos de handler e de `Page.update`.
- Amostragem de pixels é proxy; UIA e mouse sintéticos; uma máquina, um monitor, 96 DPI; sem avaliação do cliente.
- Pendências volumosas não medidas e não paginadas.
- Valores obtidos a partir do código-fonte; o executável candidato precisa repetir a verificação (M4.3-C/D).
- O patch A1 de encerramento não foi alterado.
