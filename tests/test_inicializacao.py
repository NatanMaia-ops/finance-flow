"""M3.5-A: ponto de entrada operacional, caminho dos dados e inicialização segura do banco.

Todos os testes usam um diretório temporário injetado: nenhum acessa ou cria %LOCALAPPDATA%\\Casa do Leite nem dados reais.
Falha fechada: o arquivo existente nunca é recriado, sobrescrito, movido nem apagado.
"""
import asyncio
import hashlib
import os
import sqlite3
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from casa_v2.aplicacao.configuracao import ServicoConfiguracaoOperacao
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.inicializacao import (
    AUSENTE,
    ERRO,
    EXISTE,
    CriacaoNaoConfirmada,
    FalhaInicializacao,
    abrir_banco,
    avaliar_banco,
    caminhos_em,
    criar_banco_novo,
    resolver_caminhos,
)
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.main import Inicializador, ler_argumentos, executar
from casa_v2.persistencia import testemunha
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.conftest import op
from tests.test_c2_ajustes_interface import _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 11, 30)


def _sha(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _arvore(base: Path) -> list[str]:
    return sorted(str(p.relative_to(base)) for p in base.rglob("*")) if base.exists() else []


# ------------------------------------------------------------------------------------------------ caminho dos dados
def test_caminho_padrao_e_localappdata_casa_do_leite_dados_financeiro_e_nao_toca_o_disco(tmp_path, monkeypatch):
    def proibido(*a, **k):
        raise AssertionError("a resolução do caminho não pode acessar o disco")

    with monkeypatch.context() as m:                   # os patches valem só durante a chamada testada
        m.setattr(Path, "mkdir", proibido)
        m.setattr(Path, "exists", proibido)
        m.setattr(os, "makedirs", proibido)
        c = resolver_caminhos(ambiente={"LOCALAPPDATA": str(tmp_path / "Local")})
    base = tmp_path / "Local" / "Casa do Leite"
    assert c.base == base and c.dados == base / "dados" and c.banco == base / "dados" / "financeiro.sqlite3"
    assert c.backups == base / "backups" and c.logs == base / "logs"


def test_caminho_injetado_tem_precedencia_e_a_variavel_vem_depois_do_argumento(tmp_path):
    arg, var = tmp_path / "arg", tmp_path / "var"
    env = {"LOCALAPPDATA": str(tmp_path / "Local"), "CASA_DO_LEITE_DADOS": str(var)}
    assert resolver_caminhos(base=arg, ambiente=env) == caminhos_em(arg)
    assert resolver_caminhos(ambiente=env) == caminhos_em(var)
    assert resolver_caminhos(base="   ", ambiente={"LOCALAPPDATA": str(tmp_path)}).base == tmp_path / "Casa do Leite"


def test_sem_localappdata_nem_caminho_injetado_a_mensagem_manda_usar_dados():
    with pytest.raises(FalhaInicializacao, match="--dados"):
        resolver_caminhos(ambiente={})


def test_executar_sem_pasta_resolvivel_sai_com_codigo_2_sem_abrir_janela(monkeypatch, capsys):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("CASA_DO_LEITE_DADOS", raising=False)
    assert executar([]) == 2
    assert "--dados" in capsys.readouterr().err
    assert ler_argumentos(["--dados", "x"]).dados == "x" and ler_argumentos([]).dados is None


# ------------------------------------------------------------------------------------------------ banco inexistente e criação explícita
def test_banco_inexistente_nao_e_criado_sem_confirmacao(tmp_path):
    c = caminhos_em(tmp_path / "dados_do_teste")
    assert avaliar_banco(c).estado == AUSENTE
    for valor in (False, None, "sim", 1):
        with pytest.raises(CriacaoNaoConfirmada):
            criar_banco_novo(c, confirmado=valor)
    assert not c.base.exists()                                   # nem pastas nem arquivo


def test_criacao_explicita_cria_banco_novo_vazio_sem_corte_e_a_estrutura_de_pastas(tmp_path):
    c = caminhos_em(tmp_path / "dados_do_teste")
    with criar_banco_novo(c, confirmado=True) as repo:
        led = repo.carregar().ledger
        assert led.data_corte is None                            # MVP: sem data de corte
        assert not (led.fornecedores or led.categorias or led.contas or led.meios or led.funcionarios
                    or led.entradas or led.obrigacoes or led.pagamentos)       # nada sintético, nada importado
        assert ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).obter_inicio_operacao() is None
        assert repo.verificar_integridade()["integrity_check"] == ["ok"]
    assert c.dados.is_dir() and c.backups.is_dir() and c.logs.is_dir() and c.banco.is_file()
    assert testemunha.caminho_de(c.banco).exists()
    assert avaliar_banco(c).estado == EXISTE


def test_criar_com_banco_existente_nunca_sobrescreve(tmp_path):
    c = caminhos_em(tmp_path / "d")
    criar_banco_novo(c, confirmado=True).fechar()
    antes, arvore = _sha(c.banco), _arvore(c.base)
    with pytest.raises(FalhaInicializacao, match="Já existe um banco"):
        criar_banco_novo(c, confirmado=True)
    assert _sha(c.banco) == antes and _arvore(c.base) == arvore


# ------------------------------------------------------------------------------------------------ abrir, persistência e bancos com corte
def test_reabrir_preserva_configuracao_saldos_e_nao_duplica(tmp_path):
    c = caminhos_em(tmp_path / "d")
    with criar_banco_novo(c, confirmado=True) as repo:
        ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(operation_id=op(1), data_inicio=HOJE)
        svc = ServicoContasFinanceiras(repo, hoje=lambda: HOJE)
        previa = svc.previa_abertura_conta(nome="Caixa", tipo="caixa", saldo_abertura_centavos=12_345, data_abertura=HOJE)
        svc.abrir_conta(operation_id=op(2), previa=previa)
        marcas = _marcas(repo)
    with abrir_banco(c) as repo2:
        assert ServicoConfiguracaoOperacao(repo2, hoje=lambda: HOJE).exigir_inicio_operacao().data == HOJE
        pos = AdaptadorConsultasFinanceiras(repo2, hoje=lambda: HOJE).consultar_posicao()
        assert [(x.nome, x.saldo_real_centavos) for x in pos.contas] == [("Caixa", 12_345)]
        assert _marcas(repo2) == marcas and repo2.carregar().ledger.data_corte is None
        n = repo2._con.execute("SELECT COUNT(*) FROM operacao_registrada WHERE tipo = 'configurar_inicio_operacao'").fetchone()[0]
        assert n == 1 and repo2.verificar_integridade()["integrity_check"] == ["ok"]


def test_banco_existente_com_corte_continua_abrindo_e_o_corte_e_preservado(tmp_path):
    c = caminhos_em(tmp_path / "d")
    c.dados.mkdir(parents=True)
    RepositorioSqlite.criar(c.banco, data_corte=date(2026, 1, 1)).fechar()
    assert avaliar_banco(c).estado == EXISTE
    with abrir_banco(c) as repo:
        assert repo.carregar().ledger.data_corte == date(2026, 1, 1)


# ------------------------------------------------------------------------------------------------ banco inválido e falhas de acesso
def test_arquivo_que_nao_e_banco_nao_e_recriado_nem_alterado(tmp_path):
    c = caminhos_em(tmp_path / "d")
    c.dados.mkdir(parents=True)
    c.banco.write_bytes(b"isto nao e um banco sqlite " * 40)
    antes, arvore = _sha(c.banco), _arvore(c.base)
    assert avaliar_banco(c).estado == EXISTE                     # existe: só a abertura prova que é inválido
    with pytest.raises(FalhaInicializacao, match="preservado"):
        abrir_banco(c)
    with pytest.raises(FalhaInicializacao):
        criar_banco_novo(c, confirmado=True)                      # confirmar não autoriza substituir
    assert _sha(c.banco) == antes and _arvore(c.base) == arvore


def test_sqlite_alheio_ao_casa_do_leite_e_recusado_sem_alteracao(tmp_path):
    c = caminhos_em(tmp_path / "d")
    c.dados.mkdir(parents=True)
    con = sqlite3.connect(c.banco)
    con.execute("CREATE TABLE outra (x INTEGER)")
    con.commit()
    con.close()
    antes = _sha(c.banco)
    with pytest.raises(FalhaInicializacao, match="não é um banco do Casa do Leite|não pôde ser lido|inconsistente"):
        abrir_banco(c)
    assert _sha(c.banco) == antes


def test_pasta_no_lugar_do_banco_ou_dados_que_e_arquivo_viram_erro_e_nada_e_criado(tmp_path):
    c = caminhos_em(tmp_path / "d")
    c.banco.mkdir(parents=True)                                   # uma pasta onde deveria haver o arquivo
    assert avaliar_banco(c).estado == ERRO
    with pytest.raises(FalhaInicializacao):
        criar_banco_novo(c, confirmado=True)
    assert c.banco.is_dir() and not (c.base / "backups").exists()
    c2 = caminhos_em(tmp_path / "e")
    c2.base.mkdir()
    c2.dados.write_text("sou um arquivo")                        # "dados" é um arquivo
    assert avaliar_banco(c2).estado == ERRO
    with pytest.raises(FalhaInicializacao):
        criar_banco_novo(c2, confirmado=True)
    assert c2.dados.read_text() == "sou um arquivo"


def test_testemunha_sem_banco_nao_e_tratada_como_banco_inexistente(tmp_path):
    c = caminhos_em(tmp_path / "d")
    criar_banco_novo(c, confirmado=True).fechar()
    c.banco.unlink()                                              # o teste simula o sumiço; o código nunca apaga
    sit = avaliar_banco(c)
    assert sit.estado == ERRO and "testemunha" in sit.mensagem
    with pytest.raises(FalhaInicializacao):
        criar_banco_novo(c, confirmado=True)
    assert not c.banco.exists() and testemunha.caminho_de(c.banco).exists()


@pytest.mark.parametrize("erro, trecho", [(sqlite3.OperationalError("unable to open database file"), "acessar"),
                                          (PermissionError("negado"), "acessar")])
def test_falha_de_acesso_na_abertura_vira_mensagem_e_preserva_o_arquivo(tmp_path, monkeypatch, erro, trecho):
    c = caminhos_em(tmp_path / "d")
    criar_banco_novo(c, confirmado=True).fechar()
    antes = _sha(c.banco)

    def falha(*a, **k):
        raise erro

    monkeypatch.setattr(RepositorioSqlite, "abrir", classmethod(lambda cls, *a, **k: falha()))
    with pytest.raises(FalhaInicializacao, match=trecho):
        abrir_banco(c)
    assert _sha(c.banco) == antes


def test_falha_de_acesso_ao_criar_pastas_nao_cria_banco(tmp_path, monkeypatch):
    c = caminhos_em(tmp_path / "d")

    def nega(self, *a, **k):
        raise PermissionError("negado")

    monkeypatch.setattr(Path, "mkdir", nega)
    with pytest.raises(FalhaInicializacao, match="acessar"):
        criar_banco_novo(c, confirmado=True)
    monkeypatch.undo()
    assert not c.banco.exists()


# ------------------------------------------------------------------------------------------------ janela (Inicializador)
def _pagina():
    p = Pagina(width=1280)
    fechada = []

    async def fechar():
        fechada.append(True)

    p.window = SimpleNamespace(close=fechar)
    p.fechada = fechada
    return p


def test_janela_sem_banco_pede_confirmacao_e_so_cria_depois_do_clique_unico(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        textos = _textos_visiveis(pagina.controls[0])
        assert "Criar um banco novo?" in textos and any(str(c.banco) in t for t in textos)
        assert ini.app is None and not c.base.exists()            # nada foi criado até confirmar
        await ini.criar(None)
        repo_criado = ini.repo
        await ini.criar(None)                                      # segundo clique: inerte (nada de erro nem de segunda criação)
        assert ini.repo is repo_criado and ini.app is not None and c.banco.is_file()
        todos = " ".join(t for ctl in pagina.controls for t in _textos_visiveis(ctl))
        assert "Não foi possível abrir o banco" not in todos and "Preparar a operação" in todos
        assert ini.app.painel_inicio.painel_preparo.visible        # banco novo: preparo de primeiro acesso
        assert ini.app.repo.carregar().ledger.data_corte is None
        n = ini.repo._con.execute("SELECT COUNT(*) FROM auditoria WHERE tipo = 'criacao'").fetchone()[0]
        assert n == 1
        await pagina.on_close(None)
        assert ini.repo is None

    asyncio.run(fluxo())


def test_janela_sair_sem_criar_fecha_sem_gravar_nada(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        await ini.sair(None)
        assert pagina.fechada == [True] and not c.base.exists()

    asyncio.run(fluxo())


def test_janela_abre_banco_existente_direto_e_preserva_os_dados(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        with criar_banco_novo(c, confirmado=True) as repo:
            ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(operation_id=op(1), data_inicio=HOJE)
        antes = _sha(c.banco)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        assert ini.app is not None and ini.app.painel_inicio.estado.inicio == "30/11/2026"
        assert "Criar um banco novo?" not in _textos_visiveis(pagina.controls[0])
        ini.fechar_banco()

    asyncio.run(fluxo())


def test_janela_com_banco_invalido_mostra_erro_compreensivel_sem_acao_destrutiva(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        c.dados.mkdir(parents=True)
        c.banco.write_bytes(b"lixo" * 100)
        antes = _sha(c.banco)
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        textos = " ".join(_textos_visiveis(pagina.controls[0]))
        assert "Não foi possível abrir o banco" in textos and "preservado" in textos and "Traceback" not in textos
        assert ini.app is None and ini.btn_criar is None          # não oferece recriar
        assert _sha(c.banco) == antes
        await ini.sair(None)
        assert pagina.fechada == [True]

    asyncio.run(fluxo())


def test_b3_falha_ao_fechar_a_janela_nao_e_silenciosa_e_o_banco_ja_foi_fechado(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        with criar_banco_novo(c, confirmado=True):
            pass
        pagina = _pagina()

        async def falha():
            raise RuntimeError("janela nao respondeu")

        pagina.window = SimpleNamespace(close=falha)
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()                                              # banco existente: abre o aplicativo
        assert ini.repo is not None
        await ini.sair(None)
        assert ini.repo is None                                    # o banco é fechado antes de tentar fechar a janela
        assert ini.aviso_saida.visible and "Não foi possível fechar a janela" in ini.aviso_saida.value
        assert "RuntimeError" in ini.aviso_saida.value and "barra de título" in ini.aviso_saida.value

    asyncio.run(fluxo())


def test_b3_fechamento_normal_nao_mostra_aviso_e_sem_janela_o_erro_tambem_aparece(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "d")
        pagina = _pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()                                              # sem banco: pede confirmação
        await ini.sair(None)
        assert pagina.fechada == [True] and not ini.aviso_saida.visible
        pagina2 = _pagina()
        del pagina2.window                                         # ambiente sem janela: AttributeError não é engolido
        ini2 = Inicializador(pagina2, c, hoje=lambda: HOJE)
        ini2.iniciar()
        await ini2.sair(None)
        assert ini2.aviso_saida.visible and "AttributeError" in ini2.aviso_saida.value
        assert not c.base.exists()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ arquitetura
def test_entrada_operacional_nao_usa_demo_nem_dados_sinteticos_nem_sql_nem_apaga_arquivos():
    import ast
    import casa_v2
    raiz = Path(casa_v2.__file__).parent
    for nome in ("main.py", "inicializacao.py", "__main__.py"):
        arvore = ast.parse((raiz / nome).read_text(encoding="utf-8"))
        modulos = {n.module or "" for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
        modulos |= {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
        assert not any(m.split(".")[0] in {"tests", "apoio"} or "demo" in m or "gerador" in m for m in modulos), (nome, modulos)
        usados = {n.attr for n in ast.walk(arvore) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(arvore) if isinstance(n, ast.Name)}
        assert not usados & {"unlink", "rmtree", "remove", "execute", "connect", "float", "ServicoFinanceiro", "replace", "rename"}, nome
    assert "data_corte=None" in (raiz / "inicializacao.py").read_text(encoding="utf-8")
