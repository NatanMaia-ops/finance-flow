---
name: casa-test-optimization
description: Planejar validação progressiva e proporcional do Casa do Leite V2 (testes específicos, regressão direcionada, suíte completa no fim, mutação seletiva, profiling), sem reduzir garantias financeiras.
---

# Validação progressiva — Casa do Leite V2

Python da V2: `.\.venv\Scripts\python.exe -B -m pytest -q ...`. Sem `CDL_ENGINE_ROOT` o oráculo é pulado (4 testes). Regras de segurança, hashes e mutação estão em `casa-testes-regressao`; esta skill só decide quanto rodar e quando.

## Escada de validação

1. **Durante a implementação:** só os arquivos de teste do que está mudando (segundos). Ciclo vermelho, verde: o teste novo precisa falhar antes e passar depois.
2. **Depois de uma funcionalidade:** regressão direcionada, isto é, os testes dos módulos que importam o código alterado (por exemplo, mudou `repositorio.py`: recuperação, pagamentos, estornos, cadastros, contas, movimentações).
3. **No encerramento da etapa:** a suíte completa, uma vez (cerca de 2,5 minutos na última medição), mais hashes protegidos, drift do esquema (`tests/test_esquema.py`), `compileall` e `git diff --check`. Prefira `scripts/validar.py --modo completo`, que verifica os protegidos antes e depois e gera o relatório (`docs/FERRAMENTAS_ENGENHARIA.md`); só rode quando a etapa autorizar a regressão completa. `--modo integridade` confere só os protegidos; `scripts/diagnostico.py` só quando a tarefa toca fronteiras entre camadas.
4. **Mutação seletiva** (harness isolado, `docs/MUTACAO.md`): o grupo novo da etapa e os grupos cujos arquivos-alvo mudaram. Confirme o alvo no próprio `tests/medidas/mutacao.py` (a tabela do grupo tem o arquivo mutado). Guia de partida: `repositorio.py` toca `--b03`, `--b2`, `--b3`, `--m1` e `--m2`; `consultas_financeiras.py` toca `--c2`; `pagamentos_funcionarios.py` toca `--b2`; `estornos_funcionarios.py` toca `--b3`; `recuperacao.py` toca `--b03`; cadastros, contas e configuração tocam `--m1`; `movimentacoes.py` toca `--m2`; interface e telas tocam `--c1` e `--c2-ajustes`. Não rode os 236 históricos por hábito.

Todo trecho de mutante tem de existir exatamente uma vez (o harness barra antes de mutar). Código novo pode repetir um trecho de mutante antigo: ajuste o código ou o mutante antes de rodar.

## Medir antes de otimizar

`pytest -q --durations=15 tests` mostra os testes mais lentos. Só proponha cortar tempo com dado medido (paralelizar, marcar `lento`, reduzir fixtures). **Nunca** apague teste legítimo, afrouxe asserção ou baixe critério para ganhar tempo.

## Reaproveitar evidência

Evidência de execução anterior só vale se os arquivos relevantes têm o mesmo SHA-256 de quando rodou. Guarde manifesto de hashes (`src`, `tests`, `docs`, `pytest.ini`) junto dos resultados e compare. No relatório, marque como "evidência reutilizada" e cite a execução original; não escreva "executado agora". Qualquer alteração externa inesperada invalida a execução (`docs/PROTOCOLO_AGENTES.md`).
