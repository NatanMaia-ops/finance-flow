# Casa do Leite V2 — MVP em preparação (SQLite + Flet Desktop)

Código-fonte do MVP da V2, nascido de uma POC SQLite validada (`docs/RELATORIO-POC.md`). **Ainda não é produto distribuível**: não há empacotamento, o oráculo V1 não foi executado e a homologação do cliente está pendente. Não usa dados reais; os testes e as validações usam só dados sintéticos. Estado vigente, baseline e requisitos da próxima etapa (M4.3): `CLAUDE.md`.
Sem API, sem rede, sem exportação Excel. O núcleo usa Python + `sqlite3` da biblioteca padrão; a interface Flet Desktop opcional (`requirements-ui.txt`) cobre Funcionários (DEV-01C1) e Consultas Financeiras / Navegação (DEV-01C2).

Documentos: `docs/RELATORIO-POC.md` (resultado e recomendação), `docs/INVENTARIO.md`, `docs/ESQUEMA.md` (gerado do código),
`docs/GARANTIAS.md` (o que o SQLite não dá), `docs/COMPARACAO.md`, `docs/FUNCIONARIOS.md` (cadastro de funcionários, DEV-01B1),
`docs/INTERFACE_FUNCIONARIOS.md` (DEV-01C1), `docs/CONSULTAS_FINANCEIRAS.md` (DEV-01C2), `docs/M1_FUNDACAO_OPERACIONAL.md` (M1), `docs/MOVIMENTACOES.md` (M2), `docs/ESTRUTURA_INTERFACE.md` e `docs/DESIGN_SYSTEM.md` (interface Rural Premium), `docs/BACKUP_OPERACIONAL.md` (M4.1), `docs/ENCERRAMENTO_DESKTOP.md` (ciclo de vida do processo), `docs/A2_DESEMPENHO_HISTORICO.md` (carregamento seletivo e paginação do histórico),
`docs/MUTACAO.md` (prova por mutação isolada), `docs/PROTOCOLO_AGENTES.md` (convivência entre agentes), `evidence/`.

## Preparar o ambiente (uma vez)

Requer Python 3.14.7 e SQLite 3.37 ou superior (tabelas `STRICT`; o 3.14.7 traz 3.50.4). O núcleo usa só a biblioteca padrão; o `pytest` é a única dependência, e só para testes.

```powershell
cd C:\Projetos\Casa-do-Leite-V2
py -3.14 -m venv .venv      # ou o caminho de qualquer Python 3.14.7, por exemplo:
# & 'C:\Users\<usuario>\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m venv .venv   (exemplo local; ajuste)
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.txt
```

## Rodar

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests                      # baseline da A2 (A2.1 + A2.2): 1587 passam, 4 puladas (CDL_ENGINE_ROOT não definido), sem oráculo; números de etapas anteriores são históricos
$env:CDL_ENGINE_ROOT = 'C:\Projetos\Casa-do-Leite-Excel'              # exemplo: raiz do motor antigo na sua máquina, usada só para leitura
.\.venv\Scripts\python.exe -B -m pytest -q tests -rs                  # com o oráculo golden: o oráculo V1 não foi executado na M4.2
.\.venv\Scripts\python.exe -B tests\medidas\medir.py                  # medidas de desempenho -> evidence\medidas.json
```

O oráculo roda em processo separado, com o mesmo interpretador da `.venv`, e só lê a raiz antiga.

## Mapa

```
src/casa_v2/dominio/       domain.py e calculations.py: cópia literal do motor antigo (SHA-256 fixado)
src/casa_v2/persistencia/  esquema (DDL gerado de uma especificação), mapeamento, repositorio, backup, testemunha
src/casa_v2/aplicacao/     servicos.py: criar obrigação, registrar pagamento, consultar posição;
                           funcionarios.py, pagamentos_funcionarios.py, estornos_funcionarios.py, historico_funcionarios.py;
                           consultas_financeiras.py: posição, pendências, histórico unificado e cadastros (DEV-01C2);
                           M1: configuracao.py, cadastros.py, contas_financeiras.py, _valores.py;
                           M2: movimentacoes.py (entradas, obrigações e pagamentos de fornecedor)
src/casa_v2/interface/     adaptadores, fluxos, consultas, formatação, mensagens, submissão e tema (sem Flet e sem SQL)
src/casa_v2/               interface Flet (navegacao, telas, componentes), main.py (python -m casa_v2 [--dados PASTA]) e
                           encerramento.py (proteção do encerramento do processo; ver docs/ENCERRAMENTO_DESKTOP.md)
tests/                     testes; apoio/ (gerador, processo filho), oraculo/ (motor antigo, somente leitura),
                           medidas/ (medir.py: desempenho; mutacao.py: prova por mutação em snapshot isolado)
evidence/                  saídas pequenas da POC (texto e JSON)
CLAUDE.md                  regras permanentes do projeto
requirements-dev.txt       dependências de teste com hash; pytest.ini: configuração do pytest
```
