# Release 1.1.0: preparação do pacote (candidata)

Estado (07/12/2026): **preparação documental concluída; nenhum pacote foi montado, nenhum executável gerado, nada instalado.** Corte: D14 (opção A, simplificada em 07/12/2026). Regras: `CLAUDE.md`. Estado do código e das verificações: `docs/STATUS.md`. Skill de apoio: `.agents/skills/casa-desktop-release`.

## 1. Versão

- **Proposta: 1.1.0** (versão do aplicativo; esquema do banco 2). Decisão do responsável; se outra, trocar nos três lugares abaixo.
- Não existe constante de versão no código: o número vive em texto. Já atualizado nesta preparação: `web_local/LEIA-ME_INSTALACAO.md` (título) e `web_local/licencas/AVISO-LICENCAS-CLIENTE.md` (linha do software). **Falta, no merge:** `README.md` ("Versão instalada" e "Funcionalidades da versão") e o nome da pasta/arquivo de entrega.
- Esquema 2 é o que `persistencia/esquema.py` já define; a 1.0.x grava o esquema 1.

## 2. Conteúdo da 1.1.0 (D14)

RC-01 a RC-05 (extrato da conta, saldo inicial, movimentações, corrigir saldo inicial, corrigir lançamentos pelo extrato), correção e retificação de entrada, estornos, transferências, atualização do banco do esquema 1 para o 2 com backup verificado, recusa de backup do esquema 1 na restauração, retorno à 1.0.2 **só manual**. Fora: R13 (exclusão de cadastros, 1.2) e R14.

## 3. Documentos do pacote

| Documento | Onde | Situação |
|---|---|---|
| Instalação assistida | `web_local/LEIA-ME_INSTALACAO.md` (copiado para a raiz do pacote) | atualizado para 1.1.0, com a atualização do banco e o aviso de retorno |
| Manual do operador | `web_local/MANUAL_OPERADOR_1_1.md` | novo; vai no pacote porque `montar_pacote.py` copia `web_local` |
| Aviso de licenças | `web_local/licencas/` | versão do software atualizada; ver seção 5 |
| Retorno manual à 1.0.2 | `docs/RETORNO_MANUAL_1_0_2.md` | **suporte, fora do pacote** (não montado pelo `montar_pacote.py`); entregar ao responsável que dará o suporte |

## 4. Dependências

`web_local/requirements-web.txt` e `requirements-ui.txt` **não mudaram desde a 1.0.2** (comparação com o commit `5b73f11`: mesmas versões; 28 pacotes com hash, conferido por `test_requirements_web_fixa_versao_e_hash_em_todos_os_pacotes`). O Python segue 3.14.7 de 64 bits.

## 5. Licenças

- O inventário de `web_local/licencas/INVENTARIO.md` vale para a 1.1.0 porque as dependências são as mesmas (seção 4). Mudou só o número do software no aviso.
- Continua válido: sem componente LGPL, GPL ou AGPL na instalação Web; MPL-2.0 só em certifi, Pyodide e componentes citados, com fontes indicadas.
- **Pendente (responsável):** o texto final ao cliente e a oferta de fontes MPL são decisão do responsável; o inventário é técnico, não parecer jurídico (`web_local/licencas/LEIA-ME.md`). A licença do próprio Casa do Leite não está definida no repositório.

## 6. Checklist de montagem (exige autorização; nada abaixo foi executado)

1. Mesclar a branch no `main` e criar a tag da versão (**decisão do responsável**; o agente não faz merge nem tag).
2. Árvore limpa e commitada; regressão completa (`scripts/validar.py --modo completo`) e hashes protegidos no commit final.
3. `python web_local\montar_pacote.py --saida <pasta nova fora do repositório>` (monta uma pasta, não um instalador; falha se achar banco, backup ou caminho da máquina de desenvolvimento).
4. Conferir `MANIFESTO.sha256` e registrar o SHA-256 do arquivo entregue; registrar quem recebe, de onde baixa e como confere.
5. Garantir que o pacote não leva dado real, banco, backup, `.venv` nem pasta de evidências.

## 7. Roteiro de instalação limpa (máquina ou usuário Windows de teste, dados sintéticos)

Pré-requisito: autorização expressa para instalar em máquina de teste; nunca no computador do cliente nem em `%LOCALAPPDATA%\Casa do Leite` real.

1. Máquina sem o ambiente de desenvolvimento, Windows 11 x64, Python 3.14.7 de 64 bits.
2. `python web_local\instalar.py --somente-verificar` (confere pacote, Python e destino sem instalar). Depois a instalação assistida, com destino de teste (`--destino`).
3. `--dados` e `CASA_DO_LEITE_DADOS` apontando para uma pasta de teste. Abrir pelo atalho, criar banco novo, registrar uma entrada, corrigir o saldo inicial e a entrada pelo extrato, criar backup, **Encerrar aplicação**, reabrir.
4. Validação offline manual do `LEIA-ME_INSTALACAO.md` (`--verificar`).
5. **Atualização:** semear um banco 1.0.2 sintético com backup, instalar a 1.1.0 por cima, percorrer "Atualização necessária" até "Abrir o sistema" e conferir `dados\anteriores`. Repetir o caminho "sem backup".
6. Registrar o resultado (data, máquina, comandos, saída) em `docs/STATUS.md`.

Evidência equivalente já existente (código-fonte em laboratório isolado, dados sintéticos, **não** instalação a partir do pacote): homologação Web e Desktop da atualização e de RC-01 a RC-05 em `docs/STATUS.md`.

## 8. Pendências antes de entregar ao cliente

- Decisão da versão e do texto de licenças (responsável).
- Merge, tag e montagem do pacote (responsável).
- Instalação limpa e atualização a partir do **pacote**, em máquina de teste (seção 7): **não feita**.
- CI remota **não homologada**; backup externo confirmado no ambiente do cliente; aceite do cliente.
- Antes de atualizar o cliente: backup verificado e fora do computador; só com autorização expressa do responsável (`CLAUDE.md`: atualização no cliente exige backup verificado e encerramento completo).
- Resíduos locais na raiz do repositório (`.tmp_*`, `debug.log`, `entrega/`, `evidence/`, `tmp/`): limpeza só pelo responsável; `montar_pacote.py` não os copia.
