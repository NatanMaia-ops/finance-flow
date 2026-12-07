"""Lançador da versão Web local do Casa do Leite. Uso: python web_local/iniciar_web.py [--dados PASTA] [--sem-navegador]
[--mostrar-url-para-validacao] [--verificar] [--aviso-grafico]

Servidor só em 127.0.0.1, porta efêmera, uma única sessão financeira, sem CDN (recursos do flet-web locais). O banco é aberto
ou criado pelo Inicializador da V2 (criação só com confirmação do operador, na tela). Nenhum caminho da máquina de
desenvolvimento: a raiz é a pasta acima deste arquivo; os dados ficam onde ``resolver_caminhos`` indicar (--dados, a variável
CASA_DO_LEITE_DADOS ou %LOCALAPPDATA%\\Casa do Leite), separados dos arquivos da aplicação.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from datetime import datetime, timezone

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ))

REQUERIDOS = {"flet": "1.1.2", "flet-web": "1.1.2"}


def ler_argumentos(argv=None):
    p = argparse.ArgumentParser(prog="iniciar_web", description="Casa do Leite Financeiro (Web local)")
    p.add_argument("--dados", metavar="PASTA", default=None, help="pasta dos dados financeiros (padrão da V2 se omitida)")
    p.add_argument("--sem-navegador", action="store_true", help="não abre o navegador (use com --mostrar-url-para-validacao)")
    p.add_argument("--mostrar-url-para-validacao", action="store_true",
                   help="imprime a URL de autorização (contém o token descartável); só para validação manual")
    p.add_argument("--verificar", action="store_true", help="confere versões e recursos locais e sai, sem abrir servidor")
    p.add_argument("--aviso-grafico", action="store_true",
                   help="mostra uma janela de aviso quando o programa não abre (usado pelo atalho, que não tem console)")
    return p.parse_args(argv)


def mensagem_para_codigo(codigo: int) -> str | None:
    """Texto para o operador conforme o código de saída; None quando terminou normalmente."""
    if codigo == 0:
        return None
    if codigo == 2:
        return "O Casa do Leite já está aberto neste computador."
    if codigo == 3:
        return "O navegador não abriu a tempo. Abra o atalho do Casa do Leite novamente."
    return f"O Casa do Leite encerrou com erro (código {codigo}). Procure o suporte."


def avisar(texto: str) -> None:
    """Janela de aviso do Windows (sem console). Em outros sistemas, escreve no terminal."""
    if sys.platform == "win32":
        import ctypes
        # 0x40 ícone de informação; 0x10000 MB_SETFOREGROUND e 0x40000 MB_TOPMOST: sem eles o Windows abre a caixa atrás do navegador.
        ctypes.windll.user32.MessageBoxW(None, texto, "Casa do Leite", 0x40 | 0x10000 | 0x40000)
    else:
        print(texto)


def verificar() -> int:
    """Autoverificação offline: versões fixadas e recursos estáticos locais. Não abre porta nem toca em dados."""
    from importlib import metadata
    problemas = []
    for nome, versao in REQUERIDOS.items():
        try:
            achada = metadata.version(nome)
        except metadata.PackageNotFoundError:
            achada = None
        if achada != versao:
            problemas.append(f"{nome}: esperado {versao}, encontrado {achada}")
    if sys.version_info[:3] != (3, 14, 7):
        problemas.append(f"Python: esperado 3.14.7, encontrado {sys.version.split()[0]}")
    try:
        import flet_web
        web = Path(flet_web.__file__).parent / "web"
        for rel in ("index.html", "main.dart.js", "flutter.js", "assets/NOTICES"):
            if not (web / rel).is_file():
                problemas.append(f"recurso local ausente: {rel}")
    except Exception as e:  # noqa: BLE001
        problemas.append(f"flet_web não importa: {type(e).__name__}")
    if not (RAIZ / "src" / "casa_v2").is_dir():
        problemas.append("pasta src/casa_v2 ausente")
    for p in problemas:
        print("PROBLEMA:", p)
    print("Verificação:", "FALHOU" if problemas else "OK")
    return 1 if problemas else 0


def executar(args) -> int:
    import asyncio
    import socket
    import threading
    import webbrowser

    import flet as ft
    import uvicorn
    from flet_web.fastapi import app as flet_app

    from casa_v2.inicializacao import resolver_caminhos
    from casa_v2.main import Inicializador
    from casa_v2.persistencia.migracao_coordenacao import (CoordenacaoRecusada, adquirir_l1_do_processo,
                                                           liberar_l1_do_processo)
    from web_local.ciclo_vida import EncerramentoSessao, OperacoesAtivas, SupervisorConexoes
    from web_local.guarda import GuardaLocal

    if sys.platform == "win32":
        try:
            adquirir_l1_do_processo()                 # cria L1 e registra a posse, que a atualização confere
        except CoordenacaoRecusada:
            print("O Casa do Leite já está aberto neste computador (ou o bloqueio de instância única falhou).")
            return 2

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    porta = sock.getsockname()[1]
    origem = f"http://127.0.0.1:{porta}"
    estado = {"claimed": False, "initializer": None, "server": None, "shutdown_task": None, "expirou": False}
    caminhos = resolver_caminhos(base=args.dados)
    operacoes = OperacoesAtivas()
    servidor_terminou = asyncio.Event()

    def backup_ativo():
        ini = estado["initializer"]
        painel = getattr(getattr(ini, "app", None), "painel_backup", None)
        return painel is not None and painel.em_andamento

    def fechar_banco():
        ini = estado["initializer"]
        if ini is not None:
            ini.fechar_banco()

    def agendar(page=None, *, atualizar_tela=False):
        t = estado["shutdown_task"]
        if t is None or t.done():
            tarefa = asyncio.create_task(ciclo.encerrar(page if atualizar_tela else None,
                                                         atualizar_tela=atualizar_tela))
            estado["shutdown_task"] = tarefa
            def observar(tarefa):
                try:
                    tarefa.result()
                except Exception as exc:
                    ciclo.registrar_erro_tarefa(exc)
            tarefa.add_done_callback(observar)

    class WebInicializador(Inicializador):
        async def sair(self, e=None):
            encerrar_pela_interface(self.page)

        async def encerrar_aplicacao(self):      # botão do menu: a mesma rotina única de encerramento seguro
            encerrar_pela_interface(self.page)

    async def main(page):
        if ciclo.encerrando:
            page.add(ft.Text("Esta instalação está encerrando. Abra o atalho novamente."))
            return
        try:
            operacoes.instrumentar(page)
        except Exception as exc:
            ciclo.registrar_erro_tarefa(exc)
            agendar()
            raise
        if estado["claimed"]:
            # O Flet 1.1.2 pode criar uma Session nova no F5 enquanto a anterior
            # ainda expira. Só substituir se restar exatamente o socket novo.
            limite = time.monotonic() + 2.5
            while supervisor.conexoes_ativas > 1 and time.monotonic() < limite:
                await asyncio.sleep(0.05)
            if supervisor.conexoes_ativas != 1:
                page.add(ft.Text("Esta instalação já possui uma sessão ativa."))
                return
            while backup_ativo() or operacoes.quantidade > 0:
                await asyncio.sleep(0.05)
            anterior = estado["initializer"]
            if anterior is not None:
                anterior.fechar_banco()
            ciclo.registrar_evento("flet_session_replaced_after_disconnect")
        ini = WebInicializador(page, caminhos, l1_do_processo=sys.platform == "win32")   # este lançador criou o mutex L1
        estado["claimed"] = True
        estado["initializer"] = ini
        ini.iniciar()
        # O supervisor ASGI é a fonte de encerramento; eventos Flet ficam apenas registrados.
        page.on_close = lambda e: ciclo.registrar_evento("flet_session_close")
        page.on_disconnect = lambda e: ciclo.registrar_evento("flet_session_disconnect")

    interna = flet_app(main, no_cdn=True, session_timeout_seconds=3)
    ciclo = EncerramentoSessao(None, fechar_banco, backup_ativo, caminhos.logs / "web_local.log",
                               operacoes_ativas=lambda: operacoes.quantidade,
                               aguardar_servidor=lambda limite: servidor_terminou.wait(),
                               limite_shutdown=3.0)
    supervisor = SupervisorConexoes(lambda: agendar(), tolerancia=2.0, registrar=ciclo.registrar_evento)
    guarda = GuardaLocal(interna, porta=porta, encerrando=lambda: ciclo.encerrando, supervisor=supervisor)
    url = f"{origem}/autorizar?{guarda.token_inicial_para_url()}"
    config = uvicorn.Config(guarda, host="127.0.0.1", port=porta, log_level="warning", access_log=False,
                            use_colors=False, timeout_graceful_shutdown=3)
    servidor = uvicorn.Server(config)
    estado["server"] = servidor
    ciclo.servidor = servidor

    def encerrar_pela_interface(page):
        # A tarefa de encerramento vive fora do dispatcher da sessão Flet.
        agendar(page, atualizar_tela=True)

    if args.mostrar_url_para_validacao:
        print(url, flush=True)

    def abrir():
        if not args.sem_navegador:
            webbrowser.open(url)

    threading.Timer(1.0, abrir).start()

    async def vigia():
        """Se o token expirar sem ninguém se autorizar, nada mais abre a aplicação: encerra o servidor."""
        while not servidor.should_exit:
            await asyncio.sleep(1)
            if guarda.expirou_sem_uso():
                print("Tempo para abrir o Casa do Leite esgotado. Abra o atalho novamente.")
                estado["expirou"] = True
                servidor.should_exit = True

    original = servidor.serve

    async def servir(sockets=None):
        t = asyncio.create_task(vigia())
        try:
            await original(sockets)
        finally:
            t.cancel()
            await guarda.cancelar_handlers(timeout=0.25)
            servidor_terminou.set()

    servidor.serve = servir
    try:
        servidor.run(sockets=[sock])
    finally:
        try:
            if estado["initializer"] is not None and not ciclo.banco_fechado:
                estado["initializer"].fechar_banco()
        finally:
            sock.close()
            if sys.platform == "win32":
                liberar_l1_do_processo()
    return 3 if estado["expirou"] else 0


def principal(argv=None) -> int:
    # Sob pythonw (atalho) não há console: sys.stdout/sys.stderr são None e o logging do uvicorn falharia.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    args = ler_argumentos(argv)
    if args.verificar:
        return verificar()
    try:
        codigo = executar(args)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001  nunca silencioso: o tipo vai para o aviso, sem dados nem valores
        print(f"Falha ao iniciar: {type(e).__name__}")
        _registrar_erro_local(args, "falha_execucao", e)
        codigo = 1
    if args.aviso_grafico:
        texto = mensagem_para_codigo(codigo)
        if texto:
            avisar(texto)
    return codigo


def _registrar_erro_local(args, etapa: str, exc: Exception) -> None:
    """Registra só etapa e tipo; nunca mensagem, traceback, URL, cookie ou dados do banco."""
    try:
        from casa_v2.inicializacao import resolver_caminhos
        caminhos = resolver_caminhos(base=args.dados)
        caminhos.logs.mkdir(parents=True, exist_ok=True)
        with (caminhos.logs / "web_local.log").open("a", encoding="utf-8", newline="\n") as arquivo:
            arquivo.write(f"{datetime.now(timezone.utc).isoformat()} {etapa} {type(exc).__name__}\n")
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(principal())
