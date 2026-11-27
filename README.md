# Casa do Leite V2 — POC SQLite (experimental)

POC isolada para validar a viabilidade de uma futura V2. **Não é produto, não está pronta para produção** e não usa dados reais.
Sem interface, sem API, sem rede, sem exportação Excel. Python + `sqlite3` da biblioteca padrão.

Documentos: `docs/RELATORIO-POC.md` (resultado e recomendação), `docs/INVENTARIO.md`, `docs/ESQUEMA.md` (gerado do código),
`docs/GARANTIAS.md` (o que o SQLite não dá), `docs/COMPARACAO.md`, `evidence/`.

## Rodar

Não há dependências a instalar. Os testes usam o `pytest` já presente no ambiente do projeto antigo (somente como interpretador):

```powershell
$py = 'C:\Projetos\Casa-do-Leite-Excel\.venv\Scripts\python.exe'
& $py -B -m pytest -q tests                                   # suíte da POC (o oráculo é pulado sem CDL_ENGINE_ROOT)
$env:CDL_ENGINE_ROOT = 'C:\Projetos\Casa-do-Leite-Excel'      # raiz do motor antigo, usada só para leitura
& $py -B -m pytest -q tests -rs                               # inclui o oráculo golden (leva alguns minutos)
& $py -B tests\medidas\medir.py                               # medidas de desempenho -> evidence\medidas.json
```

## Mapa

```
src/casa_v2/dominio/       domain.py e calculations.py: cópia literal do motor antigo (SHA-256 fixado)
src/casa_v2/persistencia/  esquema (DDL gerado de uma especificação), mapeamento, repositorio, backup, testemunha
src/casa_v2/aplicacao/     servicos.py: criar obrigação, registrar pagamento, consultar posição
tests/                     testes; apoio/ (gerador, processo filho), oraculo/ (motor antigo, somente leitura), medidas/
```
