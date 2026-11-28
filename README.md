# Casa do Leite V2 — POC SQLite (experimental)

POC isolada para validar a viabilidade de uma futura V2. **Não é produto, não está pronta para produção** e não usa dados reais.
Sem interface, sem API, sem rede, sem exportação Excel. Python + `sqlite3` da biblioteca padrão.

Documentos: `docs/RELATORIO-POC.md` (resultado e recomendação), `docs/INVENTARIO.md`, `docs/ESQUEMA.md` (gerado do código),
`docs/GARANTIAS.md` (o que o SQLite não dá), `docs/COMPARACAO.md`, `docs/FUNCIONARIOS.md` (cadastro de funcionários, DEV-01B1), `evidence/`.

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
.\.venv\Scripts\python.exe -B -m pytest -q tests                      # sem o oráculo: 397 passam, 4 puladas
$env:CDL_ENGINE_ROOT = 'C:\Projetos\Casa-do-Leite-Excel'              # exemplo: raiz do motor antigo na sua máquina, usada só para leitura
.\.venv\Scripts\python.exe -B -m pytest -q tests -rs                  # com o oráculo golden: 401 passam (alguns minutos)
.\.venv\Scripts\python.exe -B tests\medidas\medir.py                  # medidas de desempenho -> evidence\medidas.json
```

O oráculo roda em processo separado, com o mesmo interpretador da `.venv`, e só lê a raiz antiga.

## Mapa

```
src/casa_v2/dominio/       domain.py e calculations.py: cópia literal do motor antigo (SHA-256 fixado)
src/casa_v2/persistencia/  esquema (DDL gerado de uma especificação), mapeamento, repositorio, backup, testemunha
src/casa_v2/aplicacao/     servicos.py: criar obrigação, registrar pagamento, consultar posição;
                           funcionarios.py: cadastro e manutenção de funcionários (docs/FUNCIONARIOS.md)
tests/                     testes; apoio/ (gerador, processo filho), oraculo/ (motor antigo, somente leitura),
                           medidas/ (medir.py: desempenho; mutacao.py: prova por mutação)
evidence/                  saídas pequenas da POC (texto e JSON)
CLAUDE.md                  regras permanentes do projeto
requirements-dev.txt       dependências de teste com hash; pytest.ini: configuração do pytest
```
