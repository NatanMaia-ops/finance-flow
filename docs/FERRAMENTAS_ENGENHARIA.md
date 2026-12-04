# Ferramentas de engenharia

Manual das ferramentas de desenvolvimento e de integração contínua do Casa do Leite V2. Tudo aqui foi conferido com `--help` e com o código de `scripts/` e do workflow em `544ad17`. As ferramentas não tocam o núcleo financeiro, não usam dados operacionais e não substituem as garantias de `docs/GARANTIAS.md`.

Quando usar cada uma:

| Preciso de... | Ferramenta |
|---|---|
| Rodar a suíte com verificação dos arquivos protegidos e relatório | `scripts/validar.py` |
| Saber se a arquitetura em camadas foi violada | `scripts/diagnostico.py` |
| Abrir a aplicação Web com dados isolados (manual ou teste de navegador) | `scripts/executar_web.py` |
| Testes direcionados durante o desenvolvimento | `pytest` direto (ver `.agents/skills/casa-test-optimization`) |

Os identificadores `EME-xx` são nomes de etapas do projeto e podem ser citados; SHAs, refs e pastas de checkpoints internos dos agentes não (`docs/PROTOCOLO_AGENTES.md`).

Todos os comandos abaixo usam a `.venv` da V2 e rodam na raiz do repositório.

## 1. Validador centralizado (`scripts/validar.py`)

```powershell
.\.venv\Scripts\python.exe -B scripts\validar.py --modo completo
.\.venv\Scripts\python.exe -B scripts\validar.py --modo integridade
.\.venv\Scripts\python.exe -B scripts\validar.py --modo completo --ci --relatorios C:\Temp\cdl-rel-001 --commit-esperado <sha de 40 hex>
```

### Modos (`--modo`, padrão `completo`)

| Modo | O que roda |
|---|---|
| `completo` | Baseline, `pytest tests -q -ra --durations=30` com JUnit, verificações finais |
| `rapido` | Igual ao completo, com `-m "not lento"` |
| `integridade` | Só a baseline e as verificações finais; não roda pytest |
| `coleta` | `pytest --collect-only`; sem JUnit |

### Argumentos

- `--ci`: exige working tree limpa antes e depois e HEAD estável.
- `--relatorios DIR`: grava `resultado.json` e `junit.xml` em `DIR`. O caminho precisa ser absoluto, novo ou vazio, e fora do repositório, do laboratório e de qualquer pasta de dados (`CASA_DO_LEITE_DADOS`, `%LOCALAPPDATA%\Casa do Leite`). Links simbólicos e junctions são resolvidos antes da comparação. Sem a opção, os relatórios ficam no laboratório temporário.
- `--commit-esperado SHA`: reprova se o HEAD for diferente; exige 40 hexadecimais minúsculos.

### O que é verificado

Para `domain.py`, `calculations.py` e `esquema.py`, antes da execução e de novo depois (inclusive depois de falha do pytest, de exceção ou de Ctrl+C):

1. o blob em `HEAD` bate com o blob fixado em `PROTEGIDOS` (`scripts/validar.py`);
2. o blob no índice (estágio 0; ausência ou conflito é erro) bate com o fixado;
3. o conteúdo da working tree, normalizado pelo Git conforme `.gitattributes` (`git hash-object --path`), bate com o blob. Assim CRLF de checkout no Windows não conta como alteração, e `domain.py` e `calculations.py` (`-text`) são comparados byte a byte;
4. o SHA-256 físico do arquivo é o mesmo antes e depois;
5. o HEAD não mudou durante a execução e a baseline continua válida.

Em modo local, alterações de desenvolvimento na working tree são permitidas e avisadas (`AVISO: validacao inclui alteracoes locais.`), mas um protegido alterado reprova. Em modo CI, working tree suja antes ou depois reprova, e o pytest não roda se a sujeira for anterior.

### Isolamento

O pytest roda com `LOCALAPPDATA` e `CASA_DO_LEITE_DADOS` apontando para um laboratório novo em `%TEMP%\CDL-validacao-*`, `PYTHONUTF8=1` e `PYTHONDONTWRITEBYTECODE=1`. `CDL_ENGINE_ROOT`, `PYTEST_ADDOPTS` e `PYTEST_PLUGINS` são removidos do ambiente do pytest. O laboratório não é apagado pelo validador.

### Saída e códigos

`resultado.json` traz: `modo`, `ci`, `relatorios_externos`, `inicio_utc`, `commit`, `working_tree_limpa`, `baseline`, `integridade`, `verificacao_final` (`PASS`, `FAIL` ou `PENDENTE`), `pytest_exit_code`, `erro*` quando houver, `exit_code` e `duracao_segundos`. O console imprime `PROTECTED_BASELINE`, `PROTECTED_FILES_INTEGRITY`, `FINAL_STATE` (cada um `PASS` quando ok), `RELATORIO` e `VALIDACAO_EXIT_CODE`.

| Código | Significado |
|---|---|
| código do pytest | O pytest rodou e este foi o resultado (0 passou; 1 falhas; 5 nada coletado; etc.) |
| 1 | Falha de verificação (baseline, integridade, HEAD, árvore, commit esperado), erro inesperado ou falha ao gravar `resultado.json` |
| 2 | Argumento inválido ou diretório de relatórios recusado; nada rodou |
| 130 | Interrupção (Ctrl+C) |

Uma verificação que falha torna o código 1 mesmo com o pytest verde. Se o `resultado.json` não puder ser gravado, um resultado 0 vira 1.

### Interpretação e baseline

Primeiro leia `baseline`, `integridade` e `verificacao_final` em `resultado.json`; só depois o `pytest_exit_code`. Falha de integridade não é falha de teste: o estado do repositório ficou diferente do esperado e o resultado do pytest não vale.

A baseline completa homologada informada para a EME-03E é de **1977 aprovados e 4 ignorados**, sem falhas nem warnings. Os 4 ignorados são os do oráculo V1 (2 em `tests/test_dominio_reaproveitado.py` e 2 em `tests/test_oraculo_golden.py`), pulados porque o validador remove `CDL_ENGINE_ROOT`. O oráculo V1 **não é executado** por esta ferramenta. Qualquer número só vale como execução atual se for medido na própria tarefa.

### Limitações

- Não executa mutação nem oráculo (`docs/MUTACAO.md`).
- Cancelamento ou timeout abrupto do runner não executa o bloco de verificação final: o job fica vermelho, mas sem relatório.
- O validador não detecta alteração **commitada** do próprio `validar.py` (inclusive dos pins); isso é papel da revisão de código.
- `--relatorios` rejeita caminhos relativos; o único teste real em subprocesso cobre o modo `integridade`.

## 2. Diagnóstico arquitetural (`scripts/diagnostico.py`)

```powershell
.\.venv\Scripts\python.exe -B scripts\diagnostico.py
.\.venv\Scripts\python.exe -B scripts\diagnostico.py --falhar-violacoes --relatorios C:\Temp\cdl-diag-001
```

Análise estática dos arquivos Python **versionados** (`git ls-files`). Não executa pytest nem o produto.

- `--relatorios DIR`: mesma regra do validador (absoluto, novo ou vazio, fora do repositório e dos dados). Grava `diagnostico.json`. Sem a opção, grava em `%TEMP%\CDL-diagnostico-*`.
- `--falhar-violacoes`: o código de saída passa a ser 1 se houver violações de independência do domínio.

Conteúdo do `diagnostico.json`: `commit`, `branch`, `working_tree_limpa`, `totais` (arquivos, linhas, classes, funções, módulos, dependências internas), `arquivos_por_grupo`, `linhas_por_grupo`, `dependencias_entre_camadas`, `componentes_circulares`, `violacoes_dominio`, `grafo` (imports internos de `src/casa_v2`) e `inventario` por arquivo. O console imprime o resumo sem `grafo` nem `inventario`.

- **Componentes circulares:** componentes fortemente conexos do grafo de imports com mais de um módulo. Os ciclos conhecidos da interface são apenas relatados.
- **Violação do domínio:** módulo da camada `dominio` que importa módulo de outra camada (`regra: dominio_independente`). É o único critério que reprova.

| Código | Significado |
|---|---|
| 0 | Relatório gerado (com violações, só sem `--falhar-violacoes`) |
| 1 | Violação do domínio com `--falhar-violacoes`, ou erro na análise (nesse caso nenhum JSON é gravado) |
| 2 | Diretório de relatórios recusado; nada foi analisado |

Limitações: análise só de imports estáticos (importação dinâmica não aparece); resolve apenas módulos de `src/casa_v2`; usa o conteúdo da working tree dos arquivos versionados, então alterações locais entram na análise; não mede complexidade, cobertura nem estilo.

## 3. Supervisor Web (`scripts/executar_web.py`)

Sobe o launcher de produção (`web_local/iniciar_web.py`, sem modificá-lo) em um laboratório temporário com dados e `LOCALAPPDATA` próprios e espera a prontidão real. É ferramenta de desenvolvimento: não toca dados operacionais e **não contorna o mutex nem a autenticação**. Enquanto o laboratório está aberto, ele ocupa o mutex de produção; não rode dois ao mesmo tempo nem com o aplicativo real aberto.

### Execução manual

```powershell
.\.venv\Scripts\python.exe -B scripts\executar_web.py --timeout 20
```

`--timeout` é o limite de inicialização (padrão 20, máximo 30). Imprime `LAB_PATH`, `DATA_PATH`, `WEB_STARTUP: PASS`, `PID`, `PORTA`, abre o navegador na URL autorizada e espera **sem limite** (modo manual) até o app fechar pelo menu ou a aba ser fechada. No fim imprime `ENCERRAMENTO_MODO`, `ENCERRAMENTO_FORCADO`, `SAIDA_LIMPA`, `RELATORIO` e `WEB_EXIT_CODE`. Saída 0 só se o app saiu sozinho com código 0; 1 em falha, encerramento forçado, `nao_concluido` ou encerramento por sinal; 130 em Ctrl+C; 2 para argumento inválido.

### API reutilizável

`SessaoWeb(espera_espontanea=15, espera_sinal=5, interprete=None)` é de uso único e funciona como gerenciador de contexto:

```python
from scripts.executar_web import SessaoWeb  # com pythonpath da raiz, como em pytest.ini

with SessaoWeb() as sessao:
    url = sessao.url        # URL autorizada: carrega o token descartável
    ...                     # feche o navegador antes de sair do bloco
```

Principais membros: `iniciar(timeout)`, `aguardar(timeout=None)`, `encerrar(timeout=None, imediato=False)`, `url`, `porta`, `banco`, `lab`, `modo_encerramento`, `saida_limpa`, `termino_confirmado`, `relatorio()`, `escrever_relatorio()`, `prazo_maximo_iniciar()` e `prazo_maximo_encerramento()`. Saída normal do bloco concede a espera espontânea; exceção no bloco encerra de imediato e a exceção do bloco prevalece sobre falha de limpeza. `repr` nunca inclui a URL.

`interprete` (opcional, EME-04B) escolhe o Python que executa o launcher; o padrão (`None`) é `sys.executable`, de modo que os consumidores existentes não mudam. Aceita só `str` ou `os.PathLike` com caminho absoluto de um arquivo existente; qualquer outro valor (relativo, diretório, vazio, byte nulo, número, booleano, bytes, lista) levanta `ValueError("Interprete invalido.")` sem ecoar o valor e antes de criar o laboratório. O comando continua uma lista de argumentos, sem shell, e o valor não entra no ambiente nem no relatório. Serve para conduzir a sessão a partir de outro ambiente virtual (por exemplo, o ambiente auxiliar do Playwright) mantendo o launcher no Python da V2.

### Laboratório, prontidão e autorização

- Laboratório: `%TEMP%\CDL-web-lab-*`, com dados em `ambiente\`, banco em `ambiente\dados\financeiro.sqlite3` e `localappdata\`. O ambiente do processo remove `CDL_ENGINE_ROOT`, `PYTHONPATH` e `PYTHONHOME`. O supervisor não apaga o laboratório.
- Autorização descartável: a URL contém um token de uso único; ela só existe na memória da sessão.
- Prontidão: o socket de escuta abre antes de o servidor atender, então conexão TCP não prova nada. A sondagem é um `GET /` sem cookie, que a guarda responde 403 sem consumir o token.

### Encerramento e prazos

Em ordem, cada degrau só ocorre se o anterior não terminou o processo: (1) saída espontânea, com prazo finito; (2) sinal (`CTRL_BREAK_EVENT` no Windows); (3) encerramento forçado só do processo do laboratório (`taskkill /T /F`), com confirmação de término. Modos registrados: `espontaneo`, `sinal`, `forcado`, `nao_concluido`, `nao_criado`; o modo e o código bruto de saída são campos separados. `saida_limpa` significa apenas "saiu sozinho com código 0".

Máximo de `encerrar()` com os padrões: 15 + 5 + 3 x 5 + 2 = 37 s; com a espera espontânea no limite aceito (60), 82 s. `iniciar(timeout)` tem total máximo de `timeout` mais o encerramento imediato.

### Relatório versão 3

`relatorio.json` no laboratório, com lista fixa de campos: `versao`, `laboratorio`, `porta`, `pid`, `processo_criado`, `iniciada`, `modo_encerramento`, `codigo_saida`, `sinal_enviado`, `encerramento_forcado`, `termino_confirmado`, `saida_limpa`, `tentativas_encerramento`, `falha`, `falha_encerramento`, `avisos_limpeza`, `duracoes_s`. Sem texto livre, URL, token ou caminho completo; o supervisor recusa gravar relatório que contenha `://` ou `autorizar`.

### Proteção das credenciais e Playwright

A URL de autorização e o cookie de sessão não são persistidos em arquivo, relatório nem mensagem de erro. Para futuros testes de navegador: não habilitar trace, HAR, vídeo nem captura de rede durante a autorização inicial; não registrar a URL no log do teste; fechar o navegador e chamar `aguardar(timeout)` ou `encerrar(espera_espontanea)` antes do encerramento forçado. Situação do Playwright, verificada por leitura em 04/12/2026 (nada foi instalado nem executado): o ambiente auxiliar `C:\Projetos\Casa-do-Leite-V2-ui-tools` (Python 3.14.7, separado da `.venv` da V2) contém `playwright` 1.65.2, `pywinauto` 0.6.9, `pyautogui` 0.9.54 e `pillow` 13.0.0, e o cache do usuário em `%LOCALAPPDATA%\ms-playwright` tem Chromium, Chromium headless shell, ffmpeg e winldd. Já a `.venv` da V2 **não** depende de Playwright: ele não consta de `requirements-dev.txt` nem de `web_local/requirements-web.txt`. Estar instalado não é autorização: o uso exige autorização expressa do responsável pelo projeto e segue a skill `casa-desktop-interactive-testing`. O resultado da prova de conceito (EME-04) está na subseção seguinte.

### Playwright: prova de conceito (EME-04)

**Decisão: ferramenta auxiliar de diagnóstico e verificação assistida. Não está homologada para execução permanente nem como suíte E2E obrigatória; a suíte fica adiada (EME-05) e não bloqueia a FIN-01.** Quem precisar usá-lo segue a skill `casa-desktop-interactive-testing` e a autorização expressa do responsável pelo projeto.

- **Ambiente:** auxiliar, separado da `.venv` da V2 (Python 3.14.7, Playwright 1.65.2, Chromium 159.0.8154.6 headless, Pillow). A sessão Web é conduzida com `SessaoWeb(interprete=<python da .venv>)`; o driver roda no ambiente auxiliar e importa o supervisor (só biblioteca padrão). O Flet verificado foi o 1.1.2. Rede do navegador restrita ao loopback (`--host-resolver-rules`), sem trace, HAR nem vídeo, token só em memória.
- **Viabilidade (EME-04A a C):** o Flutter Web desenha em canvas; a árvore semântica só existe depois da ativação programática do `flt-semantics-placeholder` (foco por script e Enter). Isso é recurso de diagnóstico e **não prova acessibilidade para um usuário real**. Com ela, `get_by_role` e `fill()` funcionam nos campos de texto, e foi demonstrado um fluxo completo pela interface (início da operação, conta com saldo zero, entrada de R$ 123,45, histórico e saldo consolidado, encerramento pelo botão), com verificação posterior da persistência (integridade, testemunha, 12345 centavos) feita sobre cópias do banco.
- **Reprodutibilidade (EME-04D e D.2): reprovada.** Duas séries de três execuções, com driver congelado: 4 sucessos em 6 execuções definitivas; as duas falhas ocorreram na confirmação da conta (a segunda, na geração da prévia). **Causa raiz não estabelecida** (hipótese não provada: o valor aparece na árvore, mas o estado interno do campo no Flutter não foi atualizado). O controle negativo do verificador funcionou e o verificador passou a classificar bancos incompletos sem exceção.
- **Fragilidades:** as listas de conta e meio são botões sem nome acessível, localizados por posição (`nth`), e a seleção não aparece na árvore; o preenchimento de campos às vezes exigiu nova tentativa. Dar nomes acessíveis à interface não foi feito (EME-05).
- **BUG-002 segue aberto:** o `rive_native.js` do CDN é bloqueado offline, sem efeito observável nos fluxos exercitados.
- **Evidências:** diretório externo `C:\Projetos\Casa-do-Leite-V2-evidencias\EME-04\` (subpastas EME-04B, C, D e D2, com relatórios sintéticos, scripts dos drivers e `SHA256SUMS.txt`). Os drivers são descartáveis, ficam fora do repositório e da suíte convencional.
- A baseline completa não foi atualizada por esta etapa; o valor de 1991 testes só vale depois de confirmado em execução.

### Limitações

- O encerramento por sinal com o launcher real termina com código 3 e **não roda os blocos `finally` do launcher**: não é fechamento gracioso e não prova fechamento financeiro correto. Um relatório de supervisor não prova integridade financeira.
- O sinal depende de console; sem console o degrau é pulado.
- O encerramento forçado cobre o processo e a árvore do laboratório; o comportamento com descendentes que já saíram da árvore não foi homologado.
- O modo manual espera sem limite.
- Compatibilidade POSIX não homologada (Windows apenas).

## 4. Integração contínua (`.github/workflows/ci.yml`)

> **A integração das ferramentas ao CI ainda não foi homologada remotamente.** O workflow foi validado por leitura e por testes locais; nenhuma execução real no GitHub Actions confirmou o comportamento descrito abaixo.

- Gatilhos: `push` e `pull_request` na `main`, e `workflow_dispatch`. Permissão `contents: read`; concorrência por workflow e ref, cancelando a anterior.
- Job "Regressao Windows": `windows-2025`, `pwsh`, timeout de 15 min, Python 3.14.7 x64 (`actions/setup-python` e `actions/checkout` fixados por SHA, `persist-credentials: false`).
- Dependências: `requirements-dev.txt` e `web_local/requirements-web.txt` com `--require-hashes --only-binary=:all:` e `pip check`.
- Validação: um único passo, `scripts/validar.py --modo completo --ci --commit-esperado $GITHUB_SHA --relatorios $RUNNER_TEMP\cdl-relatorios\validador`. A suíte roda uma vez, dentro dele.
- Diagnóstico: `scripts/diagnostico.py --falhar-violacoes --relatorios $RUNNER_TEMP\cdl-relatorios\diagnostico`, executado mesmo se a validação falhou (só não se o job for cancelado ou o venv não existir).
- Artefato `relatorios-engenharia-windows`: upload **nominal** de três arquivos em `cdl-relatorios` (`validador/resultado.json`, `validador/junit.xml`, `diagnostico/diagnostico.json`), publicado sempre (`if: always()`), retenção de 7 dias, `if-no-files-found: warn`. Qualquer outro arquivo na pasta não é publicado.
- Política de falha: o passo que falha deixa o job vermelho; nada é transformado em sucesso. O `CDL_ENGINE_ROOT` não é definido.
- Custo: GitHub Free, repositório privado, sem serviços adicionais. A estimativa de impacto na duração é de poucos segundos, não medida remotamente.

## 5. Laboratórios e evidências

| Onde | O que guarda |
|---|---|
| Repositório | Código e documentação |
| Diretório externo de evidências (fora do repositório; hoje `C:\Projetos\Casa-do-Leite-V2-evidencias\`) | Relatórios relevantes de homologação, com SHA-256 |
| Diretório externo de build | Artefatos de distribuição (nada é versionado) |
| Pastas temporárias exclusivas (`%TEMP%\CDL-*`) | Laboratórios sintéticos |

Regras:

- Não criar laboratórios temporários na raiz do repositório e não guardar bancos operacionais nele.
- Não persistir credenciais de sessão (URL de autorização, cookie, token).
- Não excluir evidências relevantes sem autorização.
- Em limpezas, não seguir junctions ou links simbólicos sem avaliação, e não tratar diretório inacessível como vazio.
- Não executar `git clean` indiscriminadamente e não alterar ACLs sem autorização.
- A higienização dos laboratórios antigos pertence à EME-03F e **não foi feita**.

## 6. Pendências e riscos conhecidos (não resolvidos)

- **BUG-002:** dependência externa do Rive (CDN) na interface Flet Web; fora do escopo das ferramentas.
- **Playwright (EME-04):** auxiliar apenas; reprodutibilidade reprovada (4 de 6), causa raiz não estabelecida, seletores posicionais frágeis; suíte E2E adiada (EME-05).
- **Homologação remota do CI:** pendente (seção 4).
- **JUnit, console e credenciais (mitigado, não eliminado):** foram inspecionados 19 relatórios históricos (JUnit, `resultado.json`, `diagnostico.json` e `relatorio.json` do supervisor); nenhuma credencial operacional foi identificada na amostra. Só apareceu um token sintético fixo de fixture nos nomes de 13 testes, por parametrização. Uma reprodução com marcador artificial confirmou que o JUnit e o console do pytest podem expor valores por introspecção de `assert`, mensagens de exceção, `repr` de objetos, mensagens explícitas e parametrizações; `print`, stderr e `logging` capturados não entram no JUnit, mas aparecem no console. Mitigações: ids neutros nas parametrizações do supervisor que usavam o token sintético (o valor deixou de aparecer nos nomes dos testes) e upload nominal dos três relatórios. **Risco residual:** valores em mensagens de falha continuam possíveis, e não existe sanitização geral dos relatórios nem do log do job. Hoje os valores envolvidos são sintéticos ou efêmeros (os testes do guarda usam tokens e cookies de formato real, gerados em processo e descartados ao fim do teste). Não coloque credenciais reais em testes; mantenha o repositório privado e a retenção curta.
- **Dependência de console** nos testes de sinal do supervisor.
- **Encerramento por sinal não gracioso** (código 3, sem `finally`) e limitação sobre **descendentes** de processos encerrados.
- **Espera sem limite** no modo manual do supervisor e em operações e backups ativos durante o encerramento do launcher (`docs/BACKUP_OPERACIONAL.md`, `docs/ENCERRAMENTO_DESKTOP.md`).
- **Higienização** dos laboratórios antigos (EME-03F).
- **Compatibilidade POSIX** não homologada.
- Diagnóstico sem relatório quando a própria análise falha; mensagens de erro do validador podem incluir a linha de comando do `git`.
