# FIN-06A: atualização segura do banco (esquema 1 para 2)

Estado (07/12/2026): desenho aprovado (D15); passos 1 e 2 commitados e revisados; passo 3 implementado, aguardando revisão independente. Regras gerais: `CLAUDE.md`. Limites do SQLite: `docs/GARANTIAS.md`.

## Decisões do responsável (D15)

1. A atualização **nunca é automática**: só com confirmação explícita do operador, depois de backup verificado e com o aplicativo encerrado por completo.
2. **Downgrade com perda é bloqueado.** Voltar à 1.0.2 só é possível quando o banco não tem dado exclusivo do esquema 2 (estorno de entrada, entrada com `corrige_id`, remoção cadastral). Com esse dado, a tela recusa e explica.
3. **Restauração excepcional** do backup anterior à migração é permitida, com autorização expressa e preservação do banco atual em `anteriores/` (mecanismo do `restaurar_backup`). É exceção, não downgrade.
4. **Homologação pelo agente é exclusivamente sintética.** Cópia do banco real do cliente só por decisão e ato do responsável.
5. **O núcleo protegido não muda** nesta etapa (`domain.py`, `calculations.py`, `persistencia/esquema.py`). A migração 2 já existe em `esquema.py` e é reaproveitada. Se algum passo exigir mudá-los, para-se e pede-se decisão.

## O que já existe (isolado, fora do aplicativo)

Detecção de versão (`identificacao.py`), leitores e verificação do esquema 1 (`legado_v1/`), origem verificada e cópia isolada (`migracao_origem.py`), coordenação de exclusividade B4 (`migracao_coordenacao.py`), evento e verificador da migração (`migracao_evento.py`, `verificacao_migracao.py`), projeção do esquema 2 para o 1 (`migracao_projecao.py`). O único transformador era o protótipo em memória `tests/apoio/migracao_sintetica.py`, que não produz artefato promovível.

## Passos (cada um: teste que falha antes e passa depois, mutação em snapshot isolado, revisão independente)

1. **Migrador de produção** sobre o arquivo candidato (cópia do backup verificado), em uma transação, com a mesma conferência do protótipo e verificação independente depois do COMMIT. Produz `candidata.sqlite` verificada e **não promovida**. Não toca na origem nem no backup.
2. **Promoção atômica**: sob L1 e L2, revalida F0, troca o banco, preserva o original em `anteriores/`, grava a testemunha, abre e confere. Recupera falha no meio da troca.
3. **Integração na abertura** (implementado; `src/casa_v2/atualizacao.py` e `Inicializador` em `main.py`): banco do esquema 1 não abre mais com erro cru. `avaliar_atualizacao` só lê: sem backup F1 verificado e IGUAL ao estado atual (estado, digest, hash por tabela e testemunha conferidos por `verificar_origem`, até 30 manifestos `backup-*.json`, escolhe o de `criado_em` mais recente) a tela só orienta (criar backup na versão anterior) e oferece "Verificar de novo"; com `-wal`, `-shm` ou `-journal` ao lado de um banco do esquema 1 bloqueia com orientação. Com backup pareado, a tela "Atualização necessária" mostra o backup e exige marcar a caixa de confirmação antes de habilitar "Atualizar agora" (um clique, trabalho fora da thread da tela). `executar_atualizacao` exige `confirmado=True`, reavalia tudo e localiza o backup por conta própria, copia o par (`atualizacao/<ns>/`), migra e promove sob B4; devolve concluída, recusada, revertida ou incerta com mensagem fixa. Depois da conclusão o sistema só abre no botão "Abrir o sistema". O lançador Web já detém L1 no processo: `CoordenacaoB4(..., l1_do_processo=True)` não readquire nem libera L1 (só `web_local/iniciar_web.py` passa `True`); L2 continua adquirida. A pasta `atualizacao/<ns>/` (cópia de trabalho da candidata) não é apagada pelo sistema.
4. **Backups do esquema 1**: listar e restaurar, migrando depois ou recusando com explicação.
5. **Downgrade assistido (D15.2, D15.3)**: projeção quando o banco não tem dado exclusivo do esquema 2; senão, bloqueio e orientação de restauração excepcional.
6. **FIN-06C**: ensaio completo sintético (migração, backups, atualização, bloqueio de downgrade) e revisão do conjunto.

## Invariantes

Nada é apagado nem sobrescrito sem cópia preservada. Origem e backup nunca são alterados pelo migrador. Candidato com qualquer divergência não é promovível. Falha fechada: esquema desconhecido, assinatura divergente, evento de migração preexistente ou história pendente recusam. Dinheiro em centavos, nunca `float`.

## Limites conhecidos

O que o SQLite não garante (queda de energia na troca, clonagem) continua em `docs/GARANTIAS.md`; este desenho não promete além disso. O passo 1 não resolve atualização no cliente por si só: sem os passos 2 e 3 a migração não chega ao aplicativo.
