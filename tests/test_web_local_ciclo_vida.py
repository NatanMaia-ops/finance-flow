import asyncio
import sqlite3
import uuid
from datetime import date

from casa_v2.aplicacao.configuracao import ServicoConfiguracaoOperacao
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.inicializacao import abrir_banco, criar_banco_novo, resolver_caminhos
from casa_v2.persistencia import testemunha
from web_local.ciclo_vida import EncerramentoSessao, OperacoesAtivas, SupervisorConexoes, SupervisorEncerrando


class Servidor:
    should_exit = False


class Inicializador:
    def __init__(self):
        self.fechamentos = 0

    def fechar_banco(self):
        self.fechamentos += 1


class PaginaDesconectada:
    controls = ()

    def add(self, *_):
        raise RuntimeError("URL com token=nao-deve-ser-registrado")

    def update(self):
        raise RuntimeError("saldo confidencial nao deve ser registrado")


def test_falha_de_atualizacao_visual_nao_impede_fechar_banco_e_servidor(tmp_path):
    servidor, inicializador = Servidor(), Inicializador()
    erros = []
    encerrar = EncerramentoSessao(
        servidor,
        inicializador.fechar_banco,
        lambda: False,
        tmp_path / "logs" / "web_local.log",
        registrar=erros.append,
    )

    asyncio.run(encerrar.encerrar(PaginaDesconectada(), atualizar_tela=True))

    assert inicializador.fechamentos == 1
    assert servidor.should_exit is True
    assert len(erros) == 1 and "RuntimeError" in erros[0]
    log = (tmp_path / "logs" / "web_local.log").read_text(encoding="utf-8")
    assert "RuntimeError" in log
    assert "token" not in log.lower()
    assert "saldo confidencial" not in log.lower()


def test_encerramentos_concorrentes_fecham_recursos_uma_vez(tmp_path):
    async def executar():
        servidor, inicializador = Servidor(), Inicializador()
        encerrar = EncerramentoSessao(
            servidor, inicializador.fechar_banco, lambda: False,
            tmp_path / "web_local.log",
        )
        await asyncio.gather(encerrar.encerrar(), encerrar.encerrar())
        return servidor, inicializador

    servidor, inicializador = asyncio.run(executar())
    assert inicializador.fechamentos == 1
    assert servidor.should_exit is True


def test_espera_backup_ativo_antes_de_fechar_banco(tmp_path):
    async def executar():
        servidor, inicializador = Servidor(), Inicializador()
        backup = {"ativo": True}
        encerrar = EncerramentoSessao(
            servidor, inicializador.fechar_banco, lambda: backup["ativo"],
            tmp_path / "web_local.log", intervalo_espera=0.01,
        )
        tarefa = asyncio.create_task(encerrar.encerrar())
        await asyncio.sleep(0.04)
        antes = (inicializador.fechamentos, servidor.should_exit)
        backup["ativo"] = False
        await tarefa
        return antes, inicializador, servidor

    antes, inicializador, servidor = asyncio.run(executar())
    assert antes == (0, False)
    assert inicializador.fechamentos == 1
    assert servidor.should_exit is True


def test_sessao_ociosa_nao_inicia_tempo_de_encerramento():
    async def executar():
        encerramentos = []
        supervisor = SupervisorConexoes(lambda: encerramentos.append(True), tolerancia=0.05)
        conexao = await supervisor.conectar()
        await asyncio.sleep(0.08)
        estado = (supervisor.conexoes_ativas, supervisor.encerrando, list(encerramentos))
        await supervisor.desconectar(conexao, "normal")
        await asyncio.sleep(0.07)
        return supervisor, estado, encerramentos

    supervisor, estado, encerramentos = asyncio.run(executar())
    assert estado == (1, False, [])
    assert supervisor.conexoes_ativas == 0
    assert encerramentos == [True]


def test_reconexao_dentro_da_tolerancia_cancela_encerramento_e_contagem_e_idempotente():
    async def executar():
        encerramentos = []
        supervisor = SupervisorConexoes(lambda: encerramentos.append(True), tolerancia=0.08)
        primeira = await supervisor.conectar()
        await supervisor.registrar(primeira)
        await supervisor.desconectar(primeira, "normal")
        await supervisor.desconectar(primeira, "duplicada")
        await asyncio.sleep(0.03)
        segunda = await supervisor.conectar()
        await supervisor.registrar(segunda)
        await asyncio.sleep(0.08)
        durante_sessao = list(encerramentos)
        await supervisor.desconectar(segunda, "normal")
        await asyncio.sleep(0.10)
        return supervisor, durante_sessao, encerramentos

    supervisor, durante, encerramentos = asyncio.run(executar())
    assert durante == []
    assert encerramentos == [True]
    assert supervisor.conexoes_ativas == 0


def test_desconexao_pre_registro_e_registro_contabilizados_uma_vez():
    async def executar():
        eventos = []
        supervisor = SupervisorConexoes(lambda: None, tolerancia=0.05, registrar=eventos.append)
        antes = await supervisor.conectar()
        depois = await supervisor.conectar()
        await supervisor.registrar(depois)
        await supervisor.desconectar(antes, "antes")
        await supervisor.desconectar(depois, "depois")
        await asyncio.sleep(0.07)
        return supervisor, eventos

    supervisor, eventos = asyncio.run(executar())
    assert supervisor.conexoes_ativas == 0
    assert eventos.count("websocket_desconectado_pre_registro") == 1
    assert eventos.count("websocket_desconectado_registrado") == 1
    assert eventos.count("supervisor_sem_conexoes") == 1


def test_coordenador_aguarda_handlers_ativos_antes_de_fechar_banco(tmp_path):
    async def executar():
        servidor, inicializador = Servidor(), Inicializador()
        estado = {"ativos": 1}
        encerrar = EncerramentoSessao(
            servidor, inicializador.fechar_banco, lambda: False,
            tmp_path / "web_local.log", operacoes_ativas=lambda: estado["ativos"],
            intervalo_espera=0.01,
        )
        tarefa = asyncio.create_task(encerrar.encerrar())
        await asyncio.sleep(0.04)
        antes = (inicializador.fechamentos, servidor.should_exit)
        estado["ativos"] = 0
        await tarefa
        return antes, inicializador, servidor

    antes, inicializador, servidor = asyncio.run(executar())
    assert antes == (0, False)
    assert inicializador.fechamentos == 1
    assert servidor.should_exit


def test_limite_uvicorn_so_e_aplicado_apos_drenar_trabalho(tmp_path):
    async def executar():
        servidor, inicializador = Servidor(), Inicializador()
        servidor.force_exit = False
        estado = {"ativos": 1}
        ordem = []
        async def esperar(_):
            ordem.append((inicializador.fechamentos, estado["ativos"]))
            await asyncio.Event().wait()
        encerrar = EncerramentoSessao(
            servidor, inicializador.fechar_banco, lambda: False,
            tmp_path / "web_local.log", operacoes_ativas=lambda: estado["ativos"],
            aguardar_servidor=esperar, limite_shutdown=0.03, intervalo_espera=0.005,
        )
        tarefa = asyncio.create_task(encerrar.encerrar())
        await asyncio.sleep(0.02)
        estado["ativos"] = 0
        await tarefa
        return servidor, inicializador, ordem

    servidor, inicializador, ordem = asyncio.run(executar())
    assert inicializador.fechamentos == 1
    assert ordem == [(1, 0)]
    assert servidor.should_exit and servidor.force_exit


def test_instrumentacao_contabiliza_dispatch_ate_finalmente():
    class Sessao:
        async def dispatch_event(self, *args):
            await asyncio.sleep(0.02)
            return args

    class Pagina:
        def __init__(self, sessao):
            self._Page__session = lambda: sessao

    async def executar():
        operacoes = OperacoesAtivas()
        sessao = Sessao()
        operacoes.instrumentar(Pagina(sessao))
        tarefa = asyncio.create_task(sessao.dispatch_event(1, "click", None))
        await asyncio.sleep(0)
        no_meio = operacoes.quantidade
        resultado = await tarefa
        return operacoes, no_meio, resultado

    operacoes, no_meio, resultado = asyncio.run(executar())
    assert no_meio == 1
    assert resultado == (1, "click", None)
    assert operacoes.quantidade == 0


def test_fechamento_preserva_banco_sintetico_existente_e_permite_reabertura(tmp_path):
    hoje = date(2026, 12, 3)
    caminhos = resolver_caminhos(base=tmp_path / "dados")
    repo = criar_banco_novo(caminhos, confirmado=True)
    config = ServicoConfiguracaoOperacao(repo, hoje=lambda: hoje)
    config.configurar_inicio_operacao(
        operation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "bug001-inicio-sintetico")), data_inicio=hoje,
    )
    contas = ServicoContasFinanceiras(repo, hoje=lambda: hoje)
    previa = contas.previa_abertura_conta(
        nome="Conta sintética", tipo="caixa", saldo_abertura_centavos=123456, data_abertura=hoje,
    )
    contas.abrir_conta(
        operation_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "bug001-conta-sintetica")), previa=previa,
    )
    estado_antes = repo.carregar()
    servidor = Servidor()
    ciclo = EncerramentoSessao(servidor, repo.fechar, lambda: False, caminhos.logs / "web_local.log")

    asyncio.run(ciclo.encerrar())

    with sqlite3.connect(caminhos.banco) as con:
        assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    reaberto = abrir_banco(caminhos)
    try:
        estado_depois = reaberto.carregar()
        conta = ServicoContasFinanceiras(reaberto, hoje=lambda: hoje).listar_contas().itens[0]
        integridade = reaberto.verificar_integridade()
        marco = testemunha.ler(caminhos.banco)
        assert estado_depois.revisao == estado_antes.revisao
        assert estado_depois.cabeca == estado_antes.cabeca
        assert conta.saldo_abertura_centavos == 123456
        assert integridade["integrity_check"] == ["ok"]
        assert integridade["foreign_key_violacoes"] == 0
        assert integridade["elos"] == estado_depois.revisao + 1
        assert marco is not None and marco.revisao == estado_depois.revisao
        assert marco.cabeca == estado_depois.cabeca
        assert servidor.should_exit is True
    finally:
        reaberto.fechar()
