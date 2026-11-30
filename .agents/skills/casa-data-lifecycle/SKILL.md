---
name: casa-data-lifecycle
description: Orientar backup, recuperação, armazenamento persistente e preservação dos dados do Casa do Leite V2 em atualizações, dentro dos limites documentados do SQLite.
---

# Ciclo de vida dos dados — Casa do Leite V2

Fonte das garantias e dos limites: `docs/GARANTIAS.md`. Não prometa além dele (rollback coordenado, queda de energia, clonagem do arquivo).

## Armazenamento

SQLite só em disco local, nunca em pasta de rede nem compartilhada. Banco, testemunha, backups e `anteriores/` ficam fora do Git e fora de pastas compartilhadas. O local de dados em produção ainda não foi definido no código (depende de `casa-desktop-release`); decida com o Rodrigo antes da instalação.

## Backup e recuperação (já implementados em `persistencia/backup.py`)

- `criar_backup` gera cópia consistente com manifesto e hash; `verificar_backup` confere. Faça backup antes de atualizar o aplicativo e antes de qualquer restauração.
- `restaurar_backup` exige `autorizado=True` e, quando a história do destino é indeterminada, `aceita_historia_indeterminada=True`. O aplicativo precisa estar fechado. O banco descartado é preservado em `anteriores/`.
- Depois de uma restauração com história indeterminada, as operações financeiras ficam **bloqueadas** até a liberação (`ServicoRecuperacao.liberar_historia_indeterminada`, com responsável e justificativa); ela registra responsabilidade, não prova reconciliação. Cadastros de funcionários, fornecedores e categorias seguem permitidos.
- A testemunha detecta rollback do arquivo no mesmo computador; não detecta quem reescreve a cadeia inteira nem quem clona o banco.

## Atualizações

Mudança de esquema só por migração numerada e `docs/ESQUEMA.md` regenerado do código (o teste de drift tem de passar). Esquema desconhecido: falhar fechado, sem adivinhar. A atualização nunca apaga a pasta de dados. Ensaie a migração em cópia sintética.

## Nos testes

Use só bancos temporários sintéticos (`tmp_path`) e teste de recuperação por processo filho (`tests/apoio/filho_*.py`). Nunca abra, liste ou copie dados operacionais nem `%LOCALAPPDATA%\Casa do Leite`. Um banco real em teste é um incidente, não uma conveniência.
