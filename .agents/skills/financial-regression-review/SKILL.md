---
name: financial-regression-review
description: Revisar regressao financeira e criterios de teste do Casa do Leite V2. Use em mudancas de dominio, calculos, pagamentos, estornos, saldos, relatorios ou quando for necessario comprovar equivalencia com a V1.
---

# Revisão de regressão financeira — Casa do Leite V2

## Objetivo
Garantir que mudanças autorizadas preservem resultados financeiros e invariantes, distinguindo divergências de negócio aprovadas de regressões. **Não alterar o código automaticamente por encontrar um problema.**

## Referências verificáveis
- Conferir o estado real da V2 e documentos/testes presentes, não usar a descrição histórica como garantia de estado atual.
- Pinos de `domain.py` e `calculations.py`: a fonte única é `PINOS` em `tests/test_dominio_reaproveitado.py`. Ler o valor ali, calcular o SHA-256 do arquivo e do blob em HEAD e comparar. Não copiar os hashes para esta skill.
- Linha de base de testes: a fonte é a seção "Testes" do `CLAUDE.md`. Esses números são **referência**, não substituem a execução atual e mudam conforme entram funcionalidades; confirmar sempre contra o `CLAUDE.md` vigente.
- Oráculo da V1 é somente leitura. Nunca acessar ou listar `%LOCALAPPDATA%\Casa do Leite`; não abrir planilhas operacionais nem dados reais.

## Procedimento
1. Confirmar escopo, branch, HEAD, arquivos modificados e não rastreados; preservar tudo. Separar mudança de comportamento aprovada, risco financeiro e alteração apenas documental.
2. Listar invariantes relevantes: centavos inteiros ou `Decimal` com duas casas, sem float para dinheiro; integridade dos vínculos `Operacao`/obrigação/pagamento/estorno; saldos e datas; cheque; identidade e idempotência.
3. Para Funcionários usar como critérios as regras **aprovadas** registradas em `docs/REGRAS_FUNCIONARIOS.md`, verificando a implementação real. Aquele documento separa regra aprovada de funcionalidade implementada; não presumir implementado o que ele lista como não implementado. Além das regras de negócio:
   - Falhas/recusas não produzem escrita parcial nem consomem indevidamente a identidade; replay correto após COMMIT.
   - B0 de recuperação é pré-requisito antes de habilitar pagamentos.
4. Verificar hashes dos arquivos protegidos em worktree e, quando relevante, nos blobs HEAD; qualquer divergência requer explicação/autorização, não atualizar os pinos silenciosamente.
5. Selecionar testes existentes proporcionais ao incremento: positivos, recusas de fronteira, repetição/conflito, revisão obsoleta, reabertura, audit trail, falhas injetadas, morte de processo e mutação. NÃO criar suíte paralela extensa sem necessidade.
6. Se **expressamente autorizado a executar testes**, usar o `.venv` da V2, dados sintéticos e a variável `CDL_ENGINE_ROOT` apenas para oráculo V1 em leitura. Não instalar dependências. Sem autorização, só propor comandos e casos.
7. Comparar com vetores dourados da V1 quando disponíveis; registrar intencionalmente diferenças aprovadas (saldo negativo com confirmação, data futura bloqueada). Não exigir igualdade onde a regra mudou.

## Saída obrigatória
- Arquivos e regras examinados; versão/HEAD; alterações de comportamento deliberadas.
- Matriz regra -> teste -> resultado (PASS/FAIL/NÃO EXECUTADO).
- Hashes de domínio/cálculos conferidos ou explicitamente não conferidos.
- Achados classificados por criticidade, com impacto financeiro e correção mínima proposta.
- Status dos testes e do Git; pendências antes de autorizar commit ou entrega.

## Restrições
Não modificar código financeiro, schema, persistência, dados reais ou legado sem autorização. Nunca fazer commit, push, tag, merge, rebase, reset ou `git clean` por iniciativa própria.
