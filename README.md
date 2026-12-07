# Casa do Leite V2

Sistema de gestão financeira rural desenvolvido para operação local, com foco em simplicidade, integridade financeira e segurança operacional.

**Versão do repositório:** 1.1.0 (`main`, candidata validada; sem tag e ainda não entregue ao cliente; ver [docs/RELEASE_1_1.md](docs/RELEASE_1_1.md)).
**Versão instalada no cliente:** 1.0.2. A atualização para a 1.1.0 ainda não foi feita e depende de backup verificado e fora do computador.
**Estado:** MVP instalado no ambiente do cliente, em validação operacional. O estado atual, o roadmap e as pendências estão em [docs/STATUS.md](docs/STATUS.md).
**Distribuição:** privada.

## Funcionalidades da versão 1.0.2

A versão 1.1.0 acrescenta, sobre a lista abaixo: extrato por conta, saldo inicial e movimentações, correção do saldo inicial e das movimentações pelo extrato, estornos, correções e retificações, transferências entre contas e atualização do banco do esquema 1 para o 2 com backup verificado (retorno à 1.0.2 só manual, `docs/RETORNO_MANUAL_1_0_2.md`). Estado e pendências: [docs/STATUS.md](docs/STATUS.md). Requisitos do cliente: [docs/REQUISITOS.md](docs/REQUISITOS.md).

- Painel de posição financeira.
- Controle de caixas e contas bancárias.
- Registro de entradas financeiras.
- Registro de obrigações e pagamentos de fornecedores.
- Controle de pagamentos e estornos de funcionários.
- Histórico financeiro unificado.
- Cadastro de funcionários, fornecedores, categorias e meios de pagamento.
- Backup operacional com testemunha de integridade.
- Interface Rural Premium.

## Stack tecnológica

| Tecnologia | Finalidade |
|---|---|
| Python 3.14.7 | Linguagem principal |
| SQLite 3.50.4 | Persistência local |
| Flet 1.1.2 | Interface gráfica |
| Flet Web | Interface executada no navegador |
| FastAPI / Uvicorn | Infraestrutura Web local |
| Pytest | Testes automatizados |
| PowerShell | Automação e manutenção no Windows |
| Git | Controle de versão |

## Arquitetura

A aplicação utiliza uma arquitetura modular, separando domínio, persistência, serviços de aplicação e interface.

```mermaid
flowchart TD
    A[Navegador local] <-->|HTTP e WebSocket| B[Guarda ASGI]
    B <--> C[Flet Web / Uvicorn]
    C <--> D[Interface]
    D <--> E[Servicos de aplicacao]
    E <--> F[Dominio financeiro]
    E <--> G[Persistencia]
    G <--> H[(SQLite)]
    G --> I[Testemunha de integridade]
    G --> J[Backups]
```

A versão distribuída utiliza um servidor Web local vinculado ao loopback. Não depende de um servidor remoto para realizar operações financeiras.

## Segurança e integridade

- Controle de acesso por token inicial de uso único.
- Sessão autorizada com cookie protegido.
- Validação de Host e Origin.
- Proteção contra múltiplas instâncias.
- Supervisão do ciclo de vida das conexões WebSocket.
- Encerramento coordenado de operações e backups.
- Dependências com versões e hashes fixados.
- Manifesto SHA-256 para verificação dos pacotes.
- Separação entre arquivos da aplicação e dados financeiros.
- Ledger, auditoria e testemunha de integridade.

## Estrutura do projeto

```text
scripts/              Ferramentas de engenharia (validador, diagnóstico, supervisor Web)
.github/workflows/    Integração contínua
.agents/skills/       Skills dos agentes de desenvolvimento
src/casa_v2/
    dominio/          Regras e cálculos financeiros
    persistencia/     SQLite, repositórios e integridade
    aplicacao/        Serviços e casos de uso
    interface/        Adaptadores e fluxos de interface

web_local/            Lançador, segurança e instalação Web
    licencas/         Avisos e licenças de terceiros

tests/                Testes automatizados
    apoio/            Infraestrutura de testes
    oraculo/          Comparação com o motor legado
    medidas/          Desempenho e testes de mutação

docs/                 Documentação técnica
evidence/             Evidências selecionadas de engenharia
```

## Ambiente de desenvolvimento

Requisitos:

- Python 3.14.7 de 64 bits.
- SQLite 3.37 ou superior.
- Windows como plataforma de distribuição homologada.

```powershell
py -3.14 -m venv .venv

.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.txt

.\.venv\Scripts\python.exe -m pip install --require-hashes -r web_local\requirements-web.txt

.\.venv\Scripts\python.exe -m pip check
```

## Executar em desenvolvimento

Utilize exclusivamente um diretório de dados descartável para testes.

```powershell
$dados = Join-Path $env:TEMP ("CasaLeite-Dev-" + [guid]::NewGuid().ToString("N"))

.\.venv\Scripts\python.exe -B web_local\iniciar_web.py --dados $dados
```

## Testes

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests
```

Validação completa com verificação dos arquivos protegidos e relatórios (ferramenta central; local e CI):

```powershell
.\.venv\Scripts\python.exe -B scripts\validar.py --modo completo
```

Outras ferramentas (detalhes, argumentos e códigos de saída em [docs/FERRAMENTAS_ENGENHARIA.md](docs/FERRAMENTAS_ENGENHARIA.md)):

```powershell
.\.venv\Scripts\python.exe -B scripts\validar.py --modo integridade
.\.venv\Scripts\python.exe -B scripts\diagnostico.py --falhar-violacoes
.\.venv\Scripts\python.exe -B scripts\executar_web.py
```

Testes direcionados ao ciclo de vida Web:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_web_local_ciclo_vida.py tests/test_web_local_guarda.py
```

### Evidências de qualidade

A baseline vigente (comando, data e total), as validações da 1.0.2 e as limitações conhecidas ficam em [docs/STATUS.md](docs/STATUS.md); os números de etapas antigas, em [docs/HISTORICO.md](docs/HISTORICO.md). Os 4 testes ignorados dependem do motor legado (`CDL_ENGINE_ROOT`), que o validador remove do ambiente: o oráculo V1 não é executado nessa baseline. A integração do CI (`.github/workflows/ci.yml`) ainda não foi homologada remotamente.

## Instalação e distribuição

A distribuição utiliza um pacote verificado por SHA-256, com instalação em ambiente Python dedicado.

Consulte [web_local/LEIA-ME_INSTALACAO.md](web_local/LEIA-ME_INSTALACAO.md).

Diretórios operacionais no Windows:

- Aplicação: `%LOCALAPPDATA%\Programs\CasaDoLeiteWeb`
- Dados financeiros: `%LOCALAPPDATA%\Casa do Leite`

Os dados financeiros não devem ser incluídos no controle de versão.

## Documentação técnica

Fonte do projeto (leia nesta ordem): [CLAUDE.md](CLAUDE.md) (regras permanentes), [docs/STATUS.md](docs/STATUS.md) (estado e roadmap), [docs/DECISOES.md](docs/DECISOES.md), [docs/REQUISITOS.md](docs/REQUISITOS.md) e [docs/HISTORICO.md](docs/HISTORICO.md) (registro anterior a 06/12/2026).

Por tema:

- [Garantias de integridade](docs/GARANTIAS.md)
- [Esquema de persistência](docs/ESQUEMA.md)
- [Fundação operacional](docs/M1_FUNDACAO_OPERACIONAL.md)
- [Movimentações financeiras](docs/MOVIMENTACOES.md)
- [Consultas financeiras](docs/CONSULTAS_FINANCEIRAS.md)
- [Design System](docs/DESIGN_SYSTEM.md)
- [Backup operacional](docs/BACKUP_OPERACIONAL.md)
- [Ferramentas de engenharia e CI](docs/FERRAMENTAS_ENGENHARIA.md)
- [Protocolo entre agentes](docs/PROTOCOLO_AGENTES.md)
- [Testes de mutação](docs/MUTACAO.md)
- [Desempenho do histórico](docs/A2_DESEMPENHO_HISTORICO.md)

## Limitações e manutenção

- Operação local e individual.
- Sem sincronização entre computadores.
- Sem integração bancária.
- Cheques fora do escopo atual do MVP.
- Restauração de backups mediante manutenção assistida.
- Dependência de estruturas internas do Flet 1.1.2 para supervisão do ciclo de vida Web.
- Atualizações do Flet exigem revalidação dos mecanismos de encerramento e segurança.
- Ferramentas de engenharia: homologadas só em Windows; pendências conhecidas em [docs/FERRAMENTAS_ENGENHARIA.md](docs/FERRAMENTAS_ENGENHARIA.md#6-pendências-e-riscos-conhecidos-não-resolvidos).

## Licenciamento

Software proprietário, licenciado ao cliente para uso interno, de forma perpétua, não exclusiva e intransferível, nos termos de [LICENSE](LICENSE) e do contrato com o cliente. A disponibilização do código-fonte não implica autorização de modificação nem de redistribuição.

Os avisos e licenças das dependências de terceiros estão disponíveis em [web_local/licencas/](web_local/licencas/).
