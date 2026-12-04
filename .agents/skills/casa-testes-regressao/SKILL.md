---
name: casa-testes-regressao
description: Planejar e executar testes e regressões proporcionais para alterações do Casa do Leite V2, com regras de segurança, hashes protegidos e mutação isolada.
---

# Testes e regressão — Casa do Leite V2

Selecione testes que exercitem o comportamento alterado, as recusas e os riscos de regressão. Para pagamentos, estornos e movimentações inclua, quando pertinentes, idempotência, falhas, revisão obsoleta, recusa sem rastro e preservação do histórico. **Quanto rodar e quando** está em `casa-test-optimization`; esta skill guarda as regras que não mudam.

Use a `.venv` da V2, dados sintéticos e diretórios temporários; não instale dependências nem use bancos operacionais. O oráculo V1 é opcional e somente leitura, por `CDL_ENGINE_ROOT`; distinga os resultados com e sem ele e rode as duas modalidades quando o escopo exigir. Não execute testes se o usuário tiver limitado a tarefa a leitura. Confirme a linha de base no `CLAUDE.md`, mas relate apenas resultados efetivamente executados; número antigo não é execução atual.

Quando pertinente, confira os hashes protegidos (`domain.py`, `calculations.py` pinados em `tests/test_dominio_reaproveitado.py`; `esquema.py` sem diff contra o HEAD) e o drift do esquema. `scripts/validar.py --modo integridade` faz a conferência dos protegidos pelo HEAD, índice e working tree.

## Mutação

Toda mutação roda **exclusivamente no harness isolado** (`docs/MUTACAO.md`): snapshot temporário, hashes da origem antes e depois, nunca na working tree e nunca com versão antiga do script. Inspecione antes os alvos e a classificação: erro de coleta, ambiente, timeout ou interrupção não prova detecção (INVALIDO não é MORTO). Um sobrevivente é achado, não ruído: diagnostique, não afrouxe o teste. Convivência entre agentes (um escritor por vez, conferir processos concorrentes, alteração externa invalida a execução): `docs/PROTOCOLO_AGENTES.md`.

Registre comandos, resultados, skips, falhas e limitações. Não declare executada nenhuma verificação que não tenha sido realizada; a skill global `verification-before-completion` vale como disciplina, com a exceção de evidência reutilizada descrita em `casa-test-optimization`.
