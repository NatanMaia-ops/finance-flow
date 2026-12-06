"""Assinatura estrutural canônica e versionada de um banco SQLite (FIN-06A, doc 08, decisão D9).

``extrair`` é somente leitura: só consulta ``sqlite_master`` e PRAGMAs de metadados, nunca linhas de dados. A estrutura
combina duas fontes, porque nenhuma basta sozinha (doc 08, seção 3):

* PRAGMAs (``table_list``, ``table_xinfo``, ``foreign_key_list``, ``index_list``, ``index_xinfo``): o que o SQLite de fato
  montou (STRICT, WITHOUT ROWID, tipo declarado, nulabilidade, chave primária, colunas geradas, ações de FK, unicidade,
  índices parciais, colação dos índices);
* itens SQL normalizados em N1: o que nenhum PRAGMA expõe (CHECK, DEFERRABLE, colação e DEFAULT como escritos, corpo e
  condição dos gatilhos, texto do RAISE).

Camadas, todas no hash: cabeçalho (``application_id``, ``user_version``, ``encoding``); objetos de ``sqlite_master``
como conjunto ``(tipo, nome, tabela)`` sem os ``sqlite_autoindex_*``; por tabela, o conjunto ordenado dos itens do corpo
do ``CREATE TABLE`` (ordem das colunas não conta) e os PRAGMAs; gatilhos, índices explícitos e visões pelo SQL
normalizado. Nomes de objetos e de colunas são comparados sem caixa (só ASCII), como o SQLite os resolve.

Normalização N1 (versão 2 da assinatura): a equivalência textual só é aceita quando é segura para a semântica. Espaço,
comentário e caixa de palavra nua não contam; um identificador delimitado só se funde com o nome nu em posição que só
admite nome (por exemplo ``CREATE TABLE "conta"``, ``REFERENCES [conta]("id")``); em expressão (CHECK, DEFAULT, WHEN,
corpo de gatilho, WHERE de índice) ele é mantido exatamente como escrito, porque ``"NULL"`` não é ``NULL`` e ``"Abc"``
pode ser uma string. Na dúvida, a forma mais estrita: diferença de texto vira divergência (falha fechado). A versão 1
fundia esses casos e foi substituída (FIN-06A-S4.2-R1).

A comparação (``comparar``) distingue: ``valida``; ``versao_nao_suportada`` (``user_version`` diferente);
``estrutura_inesperada`` (objeto que a referência não tem, ``application_id`` ou codificação diferentes); e
``estrutura_adulterada`` (objeto ausente, ou presente com conteúdo diferente). Item que o extrator não consegue
classificar levanta ``AssinaturaIndeterminada``: falha fechado, nunca é ignorado.

Não é parser SQL: tokeniza com as fronteiras de token do SQLite e classifica posições pelo tipo do comando. A assinatura não prova dados, só estrutura.
Mudar o extrator ou a serialização exige subir ``VERSAO_ASSINATURA`` e regravar os valores dourados.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass

from .repositorio import RepositorioError

VERSAO_ASSINATURA = 2
VERSAO_MINIMA_SQLITE = (3, 37, 0)

VALIDA = "valida"
VERSAO_NAO_SUPORTADA = "versao_nao_suportada"
ESTRUTURA_INESPERADA = "estrutura_inesperada"
ESTRUTURA_ADULTERADA = "estrutura_adulterada"

_LIMITE_NOME = 40


class AssinaturaIndeterminada(RepositorioError):
    """O extrator não consegue montar a assinatura (SQLite antigo, SQL fora do dialeto, erro do SQLite). Falha fechado."""

    def __init__(self, motivo: str):
        super().__init__(f"assinatura estrutural indeterminada: {motivo}")
        self.motivo = motivo


# ------------------------------------------------------------------ normalização N1
# Lexer com as fronteiras de token do SQLite (tokenize.c): como espaço e comentário são descartados, dois textos só
# podem virar a mesma sequência se o SQLite também os separar nos mesmos tokens. Por isso número com expoente ou
# hexadecimal (``1e5``, ``0x1F``) e blob (``x'AB'``) são um token só (``1 e5`` é número com apelido), operadores de dois
# caracteres também, e bytes não ASCII fazem parte de identificadores, como no SQLite. Espaço é só o do SQLite.
_TOKEN = re.compile(r"""
    (?P<literal>'(?:[^']|'')*')
  | (?P<blob>[xX]'[^']*')
  | (?P<ident>"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])
  | (?P<comentario>--[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<espaco>[ \t\n\f\r]+)
  | (?P<numero>0[xX][0-9A-Fa-f_]+|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9][0-9_]*)(?:[eE][+-]?[0-9_]+)?)
  | (?P<palavra>[A-Za-z_\u0080-\U0010FFFF][A-Za-z0-9_$\u0080-\U0010FFFF]*)
  | (?P<operador>\|\||->>|->|<<|>>|<=|>=|==|!=|<>)
  | (?P<simbolo>.)
""", re.VERBOSE | re.DOTALL)
#: O SQLite ignora a caixa de identificadores só em ASCII; ``str.lower`` fundiria nomes não ASCII que ele distingue.
_MINUSCULAS_ASCII = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")

# Palavras-chave dos cabeçalhos de CREATE (fora delas, palavra no cabeçalho é nome). Uma palavra-chave esquecida aqui
# só torna a comparação mais estrita (vira nome e deixa de casar com a palavra nua da outra versão), nunca mais frouxa.
_CHAVES_TABELA = frozenset({"create", "temp", "temporary", "table", "if", "not", "exists"})
_CHAVES_GATILHO = frozenset({"create", "temp", "temporary", "trigger", "if", "not", "exists", "before", "after",
                             "instead", "of", "delete", "insert", "update", "on", "for", "each", "row"})
_CHAVES_INDICE = frozenset({"create", "unique", "index", "if", "not", "exists", "on"})
_CHAVES_VISAO = frozenset({"create", "temp", "temporary", "view", "if", "not", "exists"})
_INICIO_DE_RESTRICAO = frozenset({"constraint", "primary", "unique", "check", "foreign"})
_ABRE, _FECHA, _VIRGULA = ("simbolo", "("), ("simbolo", ")"), ("simbolo", ",")


def _minusculas(texto: str) -> str:
    return texto.translate(_MINUSCULAS_ASCII)


def _lexemas(sql: str) -> list[tuple[str, str]]:
    """``(categoria, texto)`` de cada token, sem espaço nem comentário."""
    return [(m.lastgroup, m.group()) for m in _TOKEN.finditer(sql) if m.lastgroup not in ("espaco", "comentario")]


def _palavra(lex: tuple[str, str]) -> str | None:
    return _minusculas(lex[1]) if lex[0] == "palavra" else None


def _bruto(categoria: str, texto: str) -> str:
    """Forma canônica fora de posição de nome (expressões, corpos, tipos). Palavra nua: sem caixa (palavra-chave,
    função e nome nu são insensíveis à caixa). Delimitado: o texto exato com o prefixo ``q:``, porque ali ele pode ser
    nome OU string (aspas duplas sem coluna correspondente viram literal no SQLite) e seu conteúdo pode ser uma
    palavra-chave (``"NULL"`` não é ``NULL``); nunca casa com a palavra nua nem muda de caixa. Literal e operador:
    intactos. Número e blob: sem caixa (dígitos hexadecimais e expoente)."""
    if categoria in ("palavra", "numero", "blob"):
        return _minusculas(texto)
    if categoria == "ident":
        return "q:" + texto
    return texto


def _como_nome(categoria: str, texto: str) -> str:
    """Forma canônica em posição que só admite nome (nome de tabela, de coluna na definição, de gatilho, de índice,
    tabela e colunas de FK, colunas de PRIMARY KEY/UNIQUE de tabela, colação, nome de restrição). Ali palavra nua e
    qualquer delimitador designam o mesmo identificador, sem caixa ASCII; a forma ``"..."`` é exclusiva desta posição."""
    if categoria == "palavra":
        conteudo = texto
    elif categoria == "ident":
        conteudo = texto[1:-1]
        if texto[0] == '"':
            conteudo = conteudo.replace('""', '"')
        elif texto[0] == "`":
            conteudo = conteudo.replace("``", "`")
    else:
        return _bruto(categoria, texto)
    return '"' + _minusculas(conteudo).replace('"', '""') + '"'


def _lista_de_nomes(lex: list[tuple[str, str]], abre: int) -> set[int]:
    """Posições de nome numa lista ``( a [COLLATE c] [ASC|DESC], ... )`` que começa em ``abre``. Elemento com parênteses
    (expressão) não é classificado como nome: fica na forma bruta."""
    nomes, nivel, inicio = set(), 0, True
    for i in range(abre + 1, len(lex)):
        if lex[i] == _ABRE:
            nivel += 1
            inicio = False
        elif lex[i] == _FECHA:
            if nivel == 0:
                break
            nivel -= 1
        elif lex[i] == _VIRGULA and nivel == 0:
            inicio = True
        elif inicio and nivel == 0:
            nomes.add(i)
            inicio = False
    return nomes


def _item_de_tabela(lex: list[tuple[str, str]]) -> list[str]:
    """Um item do corpo do CREATE TABLE: definição de coluna ou restrição de tabela."""
    if not lex:
        return []
    restricao = _palavra(lex[0]) in _INICIO_DE_RESTRICAO
    nomes = set() if restricao else {0}
    nivel = 0
    for j, x in enumerate(lex):
        w = _palavra(x)
        if x == _ABRE:
            nivel += 1
        elif x == _FECHA:
            nivel -= 1
        elif w == "collate" and j + 1 < len(lex):
            nomes.add(j + 1)
        elif nivel == 0 and w == "constraint" and j + 1 < len(lex):
            nomes.add(j + 1)
        elif nivel == 0 and w == "references" and j + 1 < len(lex):
            nomes.add(j + 1)
            if j + 2 < len(lex) and lex[j + 2] == _ABRE:
                nomes |= _lista_de_nomes(lex, j + 2)
        elif nivel == 0 and restricao and j + 1 < len(lex) and lex[j + 1] == _ABRE and (
                w == "unique" or (w == "key" and j > 0 and _palavra(lex[j - 1]) in ("primary", "foreign"))):
            nomes |= _lista_de_nomes(lex, j + 1)
    return [_como_nome(*x) if j in nomes else _bruto(*x) for j, x in enumerate(lex)]


def _cabecalho(lex, chaves, para_em) -> tuple[list[str], int]:
    """Cabeçalho de CREATE até o primeiro lexema que satisfaz ``para_em``: palavra-chave de ``chaves`` fica nua;
    outra palavra ou delimitado é nome; símbolo fica como está."""
    saida = []
    for i, x in enumerate(lex):
        if para_em(x):
            return saida, i
        if x[0] == "ident" or (x[0] == "palavra" and _palavra(x) not in chaves):
            saida.append(_como_nome(*x))
        else:
            saida.append(_bruto(*x))
    return saida, len(lex)


def _tabela_n1(lex) -> list[str]:
    saida, i = _cabecalho(lex, _CHAVES_TABELA, lambda x: x == _ABRE)
    if i >= len(lex):
        return saida
    saida.append("(")
    item, nivel, i = [], 0, i + 1
    while i < len(lex):
        x = lex[i]
        if x == _ABRE:
            nivel += 1
        elif x == _FECHA:
            if nivel == 0:
                return saida + _item_de_tabela(item) + [")"] + [_bruto(*y) for y in lex[i + 1:]]
            nivel -= 1
        if x == _VIRGULA and nivel == 0:
            saida += _item_de_tabela(item) + [","]
            item = []
        else:
            item.append(x)
        i += 1
    return saida + _item_de_tabela(item)                # desbalanceado: _partes_da_tabela reprova


def tokens(sql: str) -> list[str]:
    """Tokens N1 com a distinção que importa para a semântica: palavra nua (sem caixa), nome em posição só de nome
    (``"..."``, sem caixa, qualquer delimitador), delimitado em expressão (``q:`` + texto exato), literal intacto.
    Espaço e comentário são descartados. O tipo do comando (CREATE TABLE, TRIGGER, INDEX, VIEW) decide quais posições
    são só de nome; em qualquer outro texto (expressão de DEFAULT, SQL desconhecido) nenhuma é."""
    lex = _lexemas(sql)
    cabeca = [w for w in (_palavra(x) for x in lex[:4]) if w]
    if cabeca[:1] == ["create"] and "virtual" not in cabeca:
        if "table" in cabeca:
            return _tabela_n1(lex)
        if "trigger" in cabeca:
            saida, i = _cabecalho(lex, _CHAVES_GATILHO, lambda x: _palavra(x) in ("when", "begin"))
            return saida + [_bruto(*x) for x in lex[i:]]
        if "index" in cabeca:
            saida, i = _cabecalho(lex, _CHAVES_INDICE, lambda x: x == _ABRE)
            return saida + [_bruto(*x) for x in lex[i:]]
        if "view" in cabeca:
            saida, i = _cabecalho(lex, _CHAVES_VISAO, lambda x: _palavra(x) == "as")
            return saida + [_bruto(*x) for x in lex[i:]]
    return [_bruto(*x) for x in lex]


def normalizar_sql(sql: str) -> str:
    """Texto N1, só para leitura humana: os tokens unidos por um espaço. A assinatura usa as listas de tokens."""
    return " ".join(tokens(sql))


def _partes_da_tabela(sql: str) -> tuple[list[str], list[list[str]], list[str]]:
    """Divide um ``CREATE TABLE`` em prefixo, itens do corpo (separados por vírgula de nível 0) e sufixo."""
    toks = tokens(sql)
    try:
        abre = toks.index("(")
    except ValueError:
        raise AssinaturaIndeterminada("tabela sem corpo reconhecivel") from None
    itens, atual, nivel = [], [], 0
    for i in range(abre + 1, len(toks)):
        t = toks[i]
        if t == "(":
            nivel += 1
        elif t == ")":
            if nivel == 0:
                if not atual:
                    raise AssinaturaIndeterminada("tabela com item vazio")
                itens.append(atual)
                return toks[:abre], sorted(itens), toks[i + 1:]
            nivel -= 1
        if t == "," and nivel == 0:
            if not atual:
                raise AssinaturaIndeterminada("tabela com item vazio")
            itens.append(atual)
            atual = []
        else:
            atual.append(t)
    raise AssinaturaIndeterminada("tabela com parenteses desbalanceados")


# ------------------------------------------------------------------ extração
@dataclass(frozen=True)
class Assinatura:
    """Estrutura canônica (JSON com chaves ordenadas, ASCII, sem espaços) e seu SHA-256."""
    canonico: str
    sha256: str

    @property
    def estrutura(self) -> dict:
        return json.loads(self.canonico)

    def sem_cabecalho(self) -> str:
        """SHA-256 só das camadas estruturais (sem ``application_id``, ``user_version`` e ``encoding``)."""
        e = self.estrutura
        del e["cabecalho"]
        return hashlib.sha256(_serializar(e).encode("ascii")).hexdigest()


def _serializar(estrutura: dict) -> str:
    return json.dumps(estrutura, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _baixa(v):
    return _minusculas(v) if isinstance(v, str) else v


def _tabela(con: sqlite3.Connection, nome: str, sql: str, lista: dict) -> dict:
    prefixo, itens, sufixo = _partes_da_tabela(sql)
    colunas = sorted(
        [_baixa(n), _baixa(t), nn, None if d is None else tokens(d), pk, hid]
        for n, t, nn, d, pk, hid in con.execute(
            "SELECT name, type, \"notnull\", dflt_value, pk, hidden FROM pragma_table_xinfo(?)", (nome,)))
    fks: dict[int, dict] = {}
    for fid, seq, alvo, de, para, upd, dele, match in con.execute(
            'SELECT id, seq, "table", "from", "to", on_update, on_delete, match FROM pragma_foreign_key_list(?)',
            (nome,)):
        fk = fks.setdefault(fid, {"tabela": _baixa(alvo), "ao_atualizar": upd, "ao_apagar": dele, "match": match,
                                  "colunas": []})
        fk["colunas"].append([seq, _baixa(de), _baixa(para)])
    chaves = sorted(fks.values(), key=_serializar)
    indices = []
    for inome, unico, origem, parcial in con.execute(
            'SELECT name, "unique", origin, partial FROM pragma_index_list(?)', (nome,)):
        cols = []
        for seqno, cid, cnome, desc, coll, chave in con.execute(
                'SELECT seqno, cid, name, "desc", coll, "key" FROM pragma_index_xinfo(?)', (inome,)):
            marca = "rowid" if cid == -1 else "expressao" if cid == -2 else "coluna"
            cols.append([seqno, marca, _baixa(cnome), desc, _baixa(coll), chave])
        # Auto-índice (UNIQUE / PRIMARY KEY) entra só pelas colunas; índice explícito, também pelo nome.
        indices.append({"nome": _baixa(inome) if origem == "c" else None, "unico": unico, "origem": origem,
                        "parcial": parcial, "colunas": cols})
    return {"lista": lista, "prefixo": prefixo, "itens": itens, "sufixo": sufixo, "colunas": colunas,
            "chaves_estrangeiras": chaves, "indices": sorted(indices, key=_serializar)}


def extrair(con: sqlite3.Connection) -> Assinatura:
    """Assinatura estrutural do banco ``main`` de ``con``. Somente leitura. Levanta ``AssinaturaIndeterminada``."""
    if sqlite3.sqlite_version_info < VERSAO_MINIMA_SQLITE:
        raise AssinaturaIndeterminada("versao do sqlite insuficiente")
    try:
        cabecalho = {
            "application_id": con.execute("PRAGMA application_id").fetchone()[0],
            "user_version": con.execute("PRAGMA user_version").fetchone()[0],
            "encoding": con.execute("PRAGMA encoding").fetchone()[0],
        }
        listas = {_baixa(n): {"tipo": t, "ncol": nc, "wr": wr, "strict": st} for n, t, nc, wr, st in con.execute(
            "SELECT name, type, ncol, wr, strict FROM pragma_table_list WHERE schema = 'main' "
            "AND name NOT IN ('sqlite_schema', 'sqlite_master')")}
        objetos, tabelas, gatilhos, indices, visoes = [], {}, {}, {}, {}
        mestre = con.execute("SELECT type, name, tbl_name, sql FROM main.sqlite_master").fetchall()
        for tipo, nome, tabela, sql in mestre:
            if type(nome) is not str or type(tabela) is not str or type(tipo) is not str:
                raise AssinaturaIndeterminada("objeto com nome fora do formato")
            if tipo == "index" and sql is None and nome.startswith("sqlite_autoindex_"):
                continue
            chave = _minusculas(nome)
            objetos.append([tipo, chave, _minusculas(tabela)])
            if type(sql) is not str:
                raise AssinaturaIndeterminada("objeto sem sql reconhecivel")
            if tipo == "table":
                if chave not in listas:
                    raise AssinaturaIndeterminada("tabela ausente de pragma_table_list")
                tabelas[chave] = _tabela(con, nome, sql, listas[chave])
            elif tipo == "trigger":
                gatilhos[chave] = {"tabela": _minusculas(tabela), "sql": tokens(sql)}
            elif tipo == "index":
                indices[chave] = {"tabela": _minusculas(tabela), "sql": tokens(sql)}
            elif tipo == "view":
                visoes[chave] = {"sql": tokens(sql)}
            else:
                raise AssinaturaIndeterminada("tipo de objeto desconhecido")
    except sqlite3.Error as exc:
        raise AssinaturaIndeterminada(f"erro do sqlite ({type(exc).__name__})") from exc
    if len({o[1] for o in objetos}) != len(objetos):
        raise AssinaturaIndeterminada("nomes de objeto repetidos")
    estrutura = {"assinatura_versao": VERSAO_ASSINATURA, "cabecalho": cabecalho, "objetos": sorted(objetos),
                 "tabelas": tabelas, "gatilhos": gatilhos, "indices": indices, "visoes": visoes}
    canonico = _serializar(estrutura)
    return Assinatura(canonico, hashlib.sha256(canonico.encode("ascii")).hexdigest())


# ------------------------------------------------------------------ comparação
@dataclass(frozen=True)
class Comparacao:
    """Resultado da comparação com uma referência. ``diferencas`` traz só nomes de objetos e camadas (truncados), nunca
    valores de dados."""
    categoria: str
    diferencas: tuple[str, ...]

    @property
    def valida(self) -> bool:
        return self.categoria == VALIDA


def _nome(n: str) -> str:
    return n if len(n) <= _LIMITE_NOME else n[:_LIMITE_NOME] + "..."


def comparar(atual: Assinatura, referencia: Assinatura, *, com_cabecalho: bool = True) -> Comparacao:
    """Classifica ``atual`` contra ``referencia``. Ordem de precedência: versão não suportada, estrutura inesperada,
    estrutura adulterada. Nunca devolve ``valida`` sem os hashes iguais."""
    a, r = atual.estrutura, referencia.estrutura
    if a.get("assinatura_versao") != r.get("assinatura_versao"):
        raise AssinaturaIndeterminada("versoes de assinatura diferentes")
    versao, inesperada, adulterada = [], [], []
    if com_cabecalho:
        for campo in ("application_id", "encoding"):
            if a["cabecalho"][campo] != r["cabecalho"][campo]:
                inesperada.append(f"cabecalho: {campo}")
        if a["cabecalho"]["user_version"] != r["cabecalho"]["user_version"]:
            versao.append("cabecalho: user_version")
    obj_a = {(t, n): tb for t, n, tb in a["objetos"]}
    obj_r = {(t, n): tb for t, n, tb in r["objetos"]}
    inesperada += [f"objeto inesperado: {t} {_nome(n)}" for t, n in sorted(obj_a.keys() - obj_r.keys())]
    adulterada += [f"objeto ausente: {t} {_nome(n)}" for t, n in sorted(obj_r.keys() - obj_a.keys())]
    adulterada += [f"objeto em outra tabela: {t} {_nome(n)}" for t, n in sorted(obj_a.keys() & obj_r.keys())
                   if obj_a[(t, n)] != obj_r[(t, n)]]
    for secao in ("tabelas", "gatilhos", "indices", "visoes"):
        for nome in sorted(set(a[secao]) & set(r[secao])):
            for camada in sorted(set(a[secao][nome]) | set(r[secao][nome])):
                if a[secao][nome].get(camada) != r[secao][nome].get(camada):
                    adulterada.append(f"{secao} {_nome(nome)}: {camada}")
    diferencas = tuple(versao + inesperada + adulterada)
    if versao:
        categoria = VERSAO_NAO_SUPORTADA
    elif inesperada:
        categoria = ESTRUTURA_INESPERADA
    elif adulterada:
        categoria = ESTRUTURA_ADULTERADA
    else:
        iguais = atual.sha256 == referencia.sha256 if com_cabecalho else \
            atual.sem_cabecalho() == referencia.sem_cabecalho()
        if not iguais:                                 # defensivo: nenhuma camada apontou, mas o hash diverge
            return Comparacao(ESTRUTURA_ADULTERADA, ("assinatura: hash diverge",))
        categoria = VALIDA
    return Comparacao(categoria, diferencas)
