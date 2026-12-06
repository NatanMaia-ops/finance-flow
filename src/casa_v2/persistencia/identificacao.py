"""Identificação PRELIMINAR do esquema de um arquivo de banco pelo cabeçalho, sem abrir com o SQLite (FIN-06A, B1).

A identificação NÃO comprova integridade: ela só diz o que os 100 bytes do cabeçalho declaram (assinatura do formato,
``application_id`` e ``user_version``). Um arquivo identificado como esquema 1 ainda pode ter estrutura, cadeia ou dados
adulterados. Só a verificação completa (``legado_v1.verificacao.inspecionar_v1`` para o arquivo e
``verificar_backup_v1`` para o par de backup) diz que um arquivo do esquema 1 é íntegro.

Lê só os 100 bytes do cabeçalho do formato SQLite. Não abre conexão: uma conexão somente leitura a um banco em modo WAL
deixa ``-wal`` e ``-shm`` ao fechar (sondagem FIN-06A-S4-F0, H2-08), e abrir um arquivo que não é banco faz o SQLite
apagar os auxiliares dele (``GARANTIAS.md`` seção 4). Nada é criado, alterado ou apagado.

Com qualquer auxiliar presente o cabeçalho do arquivo principal pode estar desatualizado em relação ao ``-wal``, e a
identificação recusa classificar (``auxiliares_presentes``).

Categorias (``Identificacao.categoria``):

* ``identificado_preliminarmente``: cabeçalho de banco do Casa do Leite no esquema 1, suportado; integridade NÃO verificada;
* ``versao_nao_suportada``: banco do Casa do Leite noutro esquema (2, mais novo ou não reconhecido);
* ``nao_reconhecido``: não é banco SQLite ou é SQLite de outro aplicativo;
* ``ilegivel``: tem a assinatura SQLite, mas o cabeçalho está truncado ou inválido;
* ``indisponivel``: ausente, preso, sem leitura ou com auxiliares ao lado (nada foi concluído sobre o conteúdo).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

APPLICATION_ID_CDL = 0x43444C32
ASSINATURA_SQLITE = b"SQLite format 3\x00"
SUFIXOS_AUXILIARES = ("-wal", "-shm", "-journal")
#: Versões de esquema que esta versão do sistema sabe ler. O esquema 2 ainda não existe neste código.
ESQUEMAS_SUPORTADOS = frozenset({1})

AUSENTE = "ausente"
NAO_CDL = "nao_cdl"
ILEGIVEL = "ilegivel"
EM_USO = "em_uso"
NAO_VERIFICAVEL = "nao_verificavel"
AUXILIARES_PRESENTES = "auxiliares_presentes"
ESQUEMA_1 = "esquema_1"
ESQUEMA_2 = "esquema_2"
ESQUEMA_DESCONHECIDO = "esquema_desconhecido"

_MENSAGENS = {
    AUSENTE: "arquivo do banco ausente",
    NAO_CDL: "o arquivo nao e um banco do Casa do Leite",
    ILEGIVEL: "cabecalho do banco ilegivel",
    EM_USO: "arquivo do banco preso por outro processo",
    NAO_VERIFICAVEL: "nao foi possivel ler o arquivo do banco",
    AUXILIARES_PRESENTES: "ha arquivos auxiliares (-wal, -shm ou -journal) ao lado do banco: identificacao recusada",
    ESQUEMA_1: "cabecalho de banco no esquema 1 (identificacao preliminar: integridade nao verificada)",
    ESQUEMA_2: "banco no esquema 2: ainda nao suportado por esta versao do sistema",
}


@dataclass(frozen=True)
class Cabecalho:
    """Campos do cabeçalho SQLite usados aqui. ``modo_wal`` vem dos bytes 18 e 19 (2 = WAL, 1 = journal de rollback)."""
    application_id: int
    user_version: int
    modo_wal: bool


IDENTIFICADO_PRELIMINARMENTE = "identificado_preliminarmente"
VERSAO_NAO_SUPORTADA = "versao_nao_suportada"
NAO_RECONHECIDO = "nao_reconhecido"
INDISPONIVEL = "indisponivel"
_CATEGORIAS = {ESQUEMA_1: IDENTIFICADO_PRELIMINARMENTE, ESQUEMA_2: VERSAO_NAO_SUPORTADA,
               ESQUEMA_DESCONHECIDO: VERSAO_NAO_SUPORTADA, NAO_CDL: NAO_RECONHECIDO, ILEGIVEL: ILEGIVEL,
               AUSENTE: INDISPONIVEL, EM_USO: INDISPONIVEL, NAO_VERIFICAVEL: INDISPONIVEL,
               AUXILIARES_PRESENTES: INDISPONIVEL}


@dataclass(frozen=True)
class Identificacao:
    """Resultado preliminar, só do cabeçalho. ``verificado`` é sempre falso: a identificação nunca confere estrutura,
    cadeia nem dados."""
    classe: str
    versao: int | None = None
    modo_wal: bool | None = None
    auxiliares: tuple[str, ...] = ()
    mensagem: str = ""

    @property
    def suportado(self) -> bool:
        """A VERSÃO declarada é suportada por esta versão do sistema. Não diz nada sobre integridade."""
        return self.classe == ESQUEMA_1 and self.versao in ESQUEMAS_SUPORTADOS

    @property
    def verificado(self) -> bool:
        return False

    @property
    def categoria(self) -> str:
        return _CATEGORIAS[self.classe]


class CabecalhoInvalido(ValueError):
    """Os 100 bytes não são um cabeçalho SQLite válido."""


def interpretar_cabecalho(bruto: bytes) -> Cabecalho:
    """Interpreta os 100 primeiros bytes de um arquivo SQLite. Levanta ``CabecalhoInvalido``; não tenta reparar."""
    if len(bruto) < 100 or bruto[:16] != ASSINATURA_SQLITE:
        raise CabecalhoInvalido("sem a assinatura do formato SQLite")
    pagina = int.from_bytes(bruto[16:18], "big")
    pagina = 65536 if pagina == 1 else pagina
    if pagina < 512 or pagina > 65536 or pagina & (pagina - 1):
        raise CabecalhoInvalido("tamanho de pagina invalido")
    escrita, leitura = bruto[18], bruto[19]
    if escrita not in (1, 2) or leitura not in (1, 2) or escrita != leitura:
        raise CabecalhoInvalido("versao de formato do arquivo invalida")
    return Cabecalho(application_id=int.from_bytes(bruto[68:72], "big"),
                     user_version=int.from_bytes(bruto[60:64], "big", signed=True),
                     modo_wal=escrita == 2)


def auxiliares_presentes(caminho: Path) -> tuple[str, ...]:
    """Sufixos dos auxiliares que existem ao lado de ``caminho`` (qualquer tamanho, inclusive zero)."""
    return tuple(s for s in SUFIXOS_AUXILIARES if caminho.with_name(caminho.name + s).exists())


def identificar(caminho) -> Identificacao:
    """Classifica o arquivo pelo cabeçalho, sem abrir com o SQLite e sem escrever nada."""
    caminho = Path(caminho)
    try:
        if not caminho.is_file():
            return Identificacao(AUSENTE, mensagem=_MENSAGENS[AUSENTE])
        aux = auxiliares_presentes(caminho)
        if aux:
            return Identificacao(AUXILIARES_PRESENTES, auxiliares=aux, mensagem=_MENSAGENS[AUXILIARES_PRESENTES])
        with open(caminho, "rb") as f:
            bruto = f.read(100)
    except PermissionError:
        return Identificacao(EM_USO, mensagem=_MENSAGENS[EM_USO])
    except OSError:
        return Identificacao(NAO_VERIFICAVEL, mensagem=_MENSAGENS[NAO_VERIFICAVEL])
    if bruto[:16] != ASSINATURA_SQLITE:
        return Identificacao(NAO_CDL, mensagem=_MENSAGENS[NAO_CDL])
    try:
        cab = interpretar_cabecalho(bruto)
    except CabecalhoInvalido:
        return Identificacao(ILEGIVEL, mensagem=_MENSAGENS[ILEGIVEL])
    if cab.application_id != APPLICATION_ID_CDL:
        return Identificacao(NAO_CDL, modo_wal=cab.modo_wal, mensagem=_MENSAGENS[NAO_CDL])
    v = cab.user_version
    if v == 1:
        return Identificacao(ESQUEMA_1, 1, cab.modo_wal, mensagem=_MENSAGENS[ESQUEMA_1])
    if v == 2:
        return Identificacao(ESQUEMA_2, 2, cab.modo_wal, mensagem=_MENSAGENS[ESQUEMA_2])
    if v > 2:
        msg = "banco de uma versao mais nova do sistema: use o aplicativo mais novo"
    else:
        msg = "versao de esquema nao reconhecida"
    return Identificacao(ESQUEMA_DESCONHECIDO, v, cab.modo_wal, mensagem=msg)
