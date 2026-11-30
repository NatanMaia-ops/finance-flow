---
name: casa-testes-regressao
description: Planejar e executar testes e regressões proporcionais para alterações do Casa do Leite V2.
---

# Testes e regressão — Casa do Leite V2

Leia as instruções atuais e selecione testes que exercitem o comportamento alterado, recusas e riscos de regressão. Para pagamentos e estornos inclua, quando pertinentes, idempotência, falhas, revisão obsoleta e preservação do histórico. Confirme a linha de base no `CLAUDE.md`, mas relate apenas resultados efetivamente executados.

Use a `.venv` da V2, dados sintéticos e diretórios temporários isolados; não instale dependências nem use bancos operacionais. O oráculo V1 é opcional e somente leitura, por `CDL_ENGINE_ROOT`, conforme as instruções do projeto. Não execute testes se o usuário tiver limitado a tarefa a leitura.

Para mutações, inspecione antes os alvos e a classificação: erro de coleta, ambiente ou interrupção não prova detecção. Preserve bytes originais e evite modificar arquivos protegidos ou trabalho alheio; use cópia isolada quando necessário e autorizado. Registre comandos, resultados, skips, falhas e limitações; nunca apresente números antigos como execução atual.

Quando pertinente ao escopo, confira os hashes protegidos e o drift do schema. Distinga os resultados com e sem o oráculo V1 e execute as duas modalidades quando exigidas pelo escopo. Não declare executada nenhuma verificação que não tenha sido realizada.

Mutação: siga `docs/MUTACAO.md` (somente snapshot isolado; nunca versão antiga do harness in-place; hashes antes e depois) e `docs/PROTOCOLO_AGENTES.md` (um escritor por vez, conferir processos concorrentes antes de validar, alteração externa inesperada invalida a execução).
