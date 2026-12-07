# Decisões

Registro único das decisões do projeto. Só acrescenta: uma decisão revista ganha nova linha que substitui a anterior (a anterior fica marcada como substituída). Decisão do cliente que vira requisito também entra em `docs/REQUISITOS.md`. Estado e pendências: `docs/STATUS.md`.

Coluna Origem: **R** = responsável pelo projeto; **E** = decisão de engenharia registrada nos documentos citados (não consta aprovação do cliente). Datas só onde o documento de origem as traz; sem data, a decisão está registrada em documento, não datada.

## Produto e escopo

| ID | Decisão | Origem | Fonte |
|---|---|---|---|
| P1 | Distribuição oficial: Web local (loopback, sem servidor remoto); a interface Desktop Flet é só referência de desenvolvimento | R | `CLAUDE.md` (histórico), `README.md`, `web_local/LEIA-ME_INSTALACAO.md` |
| P2 | Operação local e individual: sem sincronização entre computadores e sem integração bancária | R | `README.md` |
| P3 | Interface em cinco áreas: Início, Movimentações, Pendências, Cadastros (operacionais) e Sistema (administrativa); funcionalidade nova precisa caber em uma delas | R | `docs/ESTRUTURA_INTERFACE.md`, `.agents/skills/casa-ux-workflow` |
| P4 | Sistema contém só backup e segurança; sem restauração pela tela (recuperação assistida) | R | `docs/BACKUP_OPERACIONAL.md` |
| P5 | Interface "Rural Premium" congelada (D1 a D5) | R | `docs/DESIGN_SYSTEM.md` |
| P6 | Cheques fora do escopo operacional | R | `README.md`, `docs/FIN05_GERENCIAMENTO_RETROATIVO.md` (D10) |
| P7 | Paginação de apresentação de 50 registros em Entradas e Pagamentos; sem paginação SQL | E | `docs/A2_DESEMPENHO_HISTORICO.md` |

## Gerenciamento retroativo (aprovadas pelo responsável na FIN-05)

| ID | Decisão | Onde vale |
|---|---|---|
| D01 | Permitir anulação retroativa de lançamentos incorretos na data original | pagamentos e transferências (FIN-05B); entradas (FIN-06B) |
| D02 | Permitir alterações auditadas nos totais de períodos históricos | FIN-05B |
| D03 | Permitir correção de data e valor, inclusive de pagamentos de funcionários | funcionário: só data igual ou posterior na FIN-05B; data anterior na FIN-06B |
| D04 | Exclusão cadastral híbrida: definitiva quando segura, lógica quando houver histórico | FIN-06B, não implementada |
| D05 | Bloquear exclusão de contas com saldo diferente de zero ou dependências impeditivas | FIN-06B, não implementada |
| D06 | Exigir motivo e preservar a relação entre original e substituto | FIN-05B (`corrige_id`, vínculos) |
| D07 | Sem prazo arbitrário para retificação; respeitar corte, abertura, origem e demais invariantes | FIN-05B |
| D08 | Concentrar mudanças nos arquivos protegidos na FIN-06 | FIN-06A |
| D09 | Migração controlada, backup verificável e downgrade assistido, sem descarte silencioso | FIN-06A; homologação na FIN-06C |
| D10 | Escopo enxuto: sem cheques, permissões multiusuário ou infraestrutura desnecessária | todas |

Origem: R. Texto completo e contexto em `docs/FIN05_GERENCIAMENTO_RETROATIVO.md` §1 (a aprovação não antecipa a FIN-06).

## Requisitos do cliente: gerenciamento de contas (06/12/2026)

| ID | Decisão | Origem |
|---|---|---|
| D11 | Aprovada a correção do saldo inicial da conta (RC-04) com prévia de impacto, motivo obrigatório, auditoria e **preservação da data de abertura** (`data_abertura` e `data_corte` não mudam). Viabilidade técnica validada por leitura em 06/12/2026 (ver `docs/STATUS.md`); implementação só depois da FIN-06B.2 e da ação no extrato | R |
| D12 | Ordem de implementação aprovada: FIN-06B.2 (correção e retificação de entrada), depois ação "Corrigir" nas linhas do extrato (RC-05, reaproveitando os fluxos existentes), depois RC-04, e só então o ponto de corte do release (E6) | R |
| D13 | Foco exclusivo nos requisitos confirmados do cliente (`docs/REQUISITOS.md`, seção 1). O responsável é acionado só para decisão de negócio, risco relevante ou impedimento técnico | R |
| D14 | Ponto de corte do release (E6), opção A: release 1.1 com RC-01 a RC-05 e as correções e anulações já prontas (FIN-03 a FIN-06B.2, RC-04, RC-05), precedido da FIN-06A completa (atualização segura do banco) e da FIN-06C (homologação estrutural). A exclusão de cadastros (R13, D04, D05) fica para uma 1.2. Regressão completa de 06/12/2026 (3188 aprovados, 5 pulados, HEAD `68a60d6`) é o ponto de partida **Corte simplificado aprovado em 07/12/2026:** o passo 4 da FIN-06A fica só na identificação e recusa segura de backup do esquema 1 na restauração; o passo 5 (downgrade automatizado) sai do 1.1 e vira procedimento manual documentado (`docs/RETORNO_MANUAL_1_0_2.md`); a FIN-06C segue por risco, com a homologação funcional de RC-01 a RC-05 em prioridade | R |
| D15 | FIN-06A, atualização do esquema 1 para o 2: nunca automática (confirmação explícita); downgrade com perda bloqueado; restauração excepcional do backup anterior permitida com autorização e preservação do banco atual; homologação do agente exclusivamente sintética; núcleo protegido não muda nesta etapa. Desenho em `docs/FIN06A_ATUALIZACAO.md` **Emenda de 07/12/2026:** o downgrade com perda deixa de ser um fluxo da aplicação. A volta à 1.0.2 é procedimento manual de suporte, que preserva o banco v2 e declara a perda dos lançamentos posteriores à atualização; backup do esquema 1 é identificado e recusado na restauração da 1.1, com orientação | R |
| D16 | Banco do esquema 1 com o modo WAL gravado no cabeçalho, sem `-wal`/`-shm` ao lado, **é aceito como origem da atualização** (a 1.0.x grava `journal_mode = WAL` de forma persistente, então todo banco real fica assim). A decisão anterior de recusar esse cabeçalho foi revertida porque impedia a atualização de qualquer banco real; a inspeção usa abertura imutável (nada é escrito nem criado) e continua recusando qualquer auxiliar. Achado pelo ensaio com a 1.0.2 real (FIN-06C) | R |
| D17 | **Flet Web local confirmado como modalidade oficial de distribuição do Casa do Leite 1.1.0** (confirma P1, sem substituí-la); o Desktop fica exclusivamente como referência de desenvolvimento e de testes auxiliares, sem retomar o empacotamento Desktop. **Evidência histórica:** P1 e a mudança de `CLAUDE.md` e `README.md` em `2ca1afb` (03/12/2026), que acrescenta "Registrar as ressalvas de licenciamento e distribuição"; o parecer `M4-4A-INSTALADOR/PARECER-M44A.md` (evidências M4.3 e M4.4) registra, para o instalador Desktop preliminar, obrigações dos componentes nativos (inclusive OpenSSL e SQLite) ainda sem revisão, ausência de autorização para distribuição comercial, condições comerciais da licença do Inno Setup e instalador não assinado; `web_local/licencas/LEIA-ME.md` registra que o `flet-desktop` traria a libmpv (LGPL) e que a instalação Web não o instala. **Inferência (a motivação não está escrita como decisão própria):** o Web local evita essas obrigações, porque não redistribui o runtime nativo (Python, OpenSSL, SQLite vêm do Python oficial instalado pelo cliente; as dependências vêm do PyPI na instalação) e dispensa instalador e assinatura. A confirmação do responsável em 07/12/2026 adota essa leitura. **Conferência técnica do pacote candidato:** `docs/RELEASE_1_1.md`, seção 5 | R | 07/12/2026, `docs/RELEASE_1_1.md` |
| D18 | **Licenciamento do Casa do Leite:** o código próprio é **proprietário**, sujeito às condições contratuais com o cliente; as licenças das dependências de terceiros são **preservadas integralmente** e continuam as de seus autores. **A distribuição é tratada, desde já, como comercial.** Isto é decisão de negócio do responsável, não parecer jurídico; o texto contratual e a titularidade (pessoa física ou jurídica) ficam com o responsável. As obrigações ainda não atendidas estão em `docs/RELEASE_1_1.md`, seção 5. **Emenda (condições comerciais acordadas com o cliente, informadas pelo responsável em 07/12/2026; o contrato assinado não está no repositório):** licença de uso perpétua, não exclusiva e intransferível, para uso interno do cliente, sem limite de computadores enquanto R16 estiver pendente; titular: o desenvolvedor, pessoa física; manutenção mensal e novas funcionalidades contratadas à parte; o fim da manutenção não interrompe o sistema; sem DRM, ativação, telemetria nem validação remota; texto em `LICENSE` (raiz), copiado para o pacote pelo `montar_pacote.py` | R | 07/12/2026, `docs/RELEASE_1_1.md` |

## Engenharia

| ID | Decisão | Origem | Fonte |
|---|---|---|---|
| E1 | Domínio reaproveitado da V1 (`domain.py`, `calculations.py`) com SHA-256 fixado; mudança deliberada atualiza o pino e o inventário (DA-9: pinos históricos V1 e do domínio evoluído coexistem) | R | `docs/INVENTARIO.md`, `tests/test_dominio_reaproveitado.py` |
| E2 | Dinheiro em `Decimal` e centavos inteiros; transação única por operação com `validate_ledger`, idempotência por `operation_id` + `request_hash` | R | `CLAUDE.md`, `docs/GARANTIAS.md` |
| E3 | Mutação só em snapshot isolado; um escritor por vez; revisão independente separada da implementação | R | `docs/PROTOCOLO_AGENTES.md`, `docs/MUTACAO.md` |
| E4 | Verificação proporcional ao risco (baixo, médio, alto); regressão completa só antes de merge ou release; relatório conciso | R | `CLAUDE.md` (06/12/2026) |
| E5 | O repositório é a fonte única do estado: `docs/STATUS.md` (estado e roadmap), `docs/DECISOES.md`, `docs/REQUISITOS.md`; o histórico anterior fica em `docs/HISTORICO.md` | R | 06/12/2026 |
| E6 | Ponto de corte do próximo release: **em aberto**. Primeiro confrontar `docs/REQUISITOS.md` com as funcionalidades implementadas | R | 06/12/2026 |
| E7 | No extrato da conta, "Corrigir" abre a **retificação** do lançamento (dado errado substitui desde a data original), por ser a forma que preserva a rastreabilidade e atende "corrigir informação incorreta"; o extrato só despacha para os fluxos existentes e nenhuma regra de correção é duplicada. Linhas já estornadas, estornos e cheques não oferecem a ação | R (recomendação aprovada em 06/12/2026) | `docs/STATUS.md` |
