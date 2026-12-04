"""Supervisor Web para desenvolvimento com dados isolados.

Ferramenta de desenvolvimento: sobe o launcher de producao (sem modifica-lo) em um
laboratorio temporario, com dados e LOCALAPPDATA proprios, e espera a prontidao real
do servidor. Nao toca dados operacionais, nao contorna o mutex nem a autenticacao.
O laboratorio ocupa o mutex de producao enquanto estiver aberto.

Prontidao: o launcher abre o socket de escuta antes de o servidor ASGI atender, entao
conexao TCP nao prova prontidao. A sondagem e um GET / sem cookie, que a guarda
responde 403 "Acesso negado" sem consumir o token nem contar falha de autenticacao
(somente /autorizar mexe no token).

Encerramento, em ordem (cada degrau so ocorre se o anterior nao terminou o processo):
  1. saida espontanea (o app fecha pelo menu ou por desconexao do navegador), com
     prazo finito `espera_espontanea`;
  2. pedido por sinal (CTRL_BREAK_EVENT no Windows). Com o launcher real isso termina
     com codigo 3 sem rodar os blocos `finally` do launcher: NAO e fechamento
     gracioso e nao prova fechamento financeiro correto. O sinal falhar (sem console,
     por exemplo) nao e erro: vai-se direto ao proximo degrau;
  3. encerramento forcado so do processo deste laboratorio (taskkill /T /F no
     Windows), com confirmacao de termino.
O modo registrado (espontaneo, sinal, forcado, nao_concluido, nao_criado) e o codigo
bruto de saida sao campos separados. "nao_criado" significa que o processo nunca
existiu (falha antes ou durante o Popen): nao ha codigo de saida, nao ha termino a
confirmar e `saida_limpa` e falso. `saida_limpa` significa apenas "saiu sozinho com
codigo 0".

Prazos (segundos), todos calculados por metodos da sessao:
  - iniciar(timeout) respeita `timeout` (<= 30) nas fases de URL e prontidao; em falha
    ainda ha a recuperacao imediata. Total maximo: `prazo_maximo_iniciar(timeout)` =
    timeout + prazo_maximo_encerramento(imediato=True).
  - encerrar(timeout) leva no maximo `prazo_maximo_encerramento(timeout)` =
    timeout + espera_sinal + 3 * ESPERA_FORCADO + ESPERA_LEITOR. `timeout` e a espera
    espontanea desta chamada (padrao: a da sessao, 15); com `imediato=True` essa parcela
    e zero. Com os padroes: 15 + 5 + 15 + 2 = 37. Com timeout no limite aceito (60):
    60 + 5 + 15 + 2 = 82. Se o sinal nao puder ser entregue, a parcela do sinal nao e
    esperada (o prazo real fica abaixo do maximo).
  - Somente o modo manual (`aguardar()` sem timeout, usado por `principal`) espera sem
    limite.

Contrato para o Playwright: fechar o navegador e chamar `aguardar(timeout)` ou
`encerrar(espera_espontanea)` antes do fallback. Nao habilitar traces, HAR ou video
durante a autorizacao inicial: a URL de autorizacao carrega o token descartavel.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser

from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "web_local" / "iniciar_web.py"

TIMEOUT_INICIO_MAX = 30.0
TIMEOUT_ENCERRAMENTO_MAX = 60.0
TIMEOUT_SONDAGEM = 0.5
ESPERA_ESPONTANEA_PADRAO = 15.0
ESPERA_SINAL_PADRAO = 5.0
ESPERA_FORCADO = 5.0
ESPERA_LEITOR = 2.0
VERSAO_RELATORIO = 3

_TOKEN_URL = re.compile(r"[A-Za-z0-9_-]{16,128}", re.ASCII)

# Codigo de saida do launcher antes de qualquer intervencao nossa: so 2 tem
# significado fixo (instancia unica). O 3 depende da fase e da intervencao
# (expiracao do token, mas tambem o encerramento por sinal), entao nao e traduzido.
_SAIDA_CONFLITO = 2

MODOS_ENCERRAMENTO = (
    "espontaneo", "sinal", "forcado", "nao_concluido", "nao_criado",
)


class FalhaSupervisor(RuntimeError):
    """Falha controlada da supervisao Web.

    A mensagem e sempre constante: nunca ecoa URL, token, cookie ou saida do launcher.
    """

    def __init__(self, mensagem: str, codigo: str = "falha"):
        super().__init__(mensagem)
        self.codigo = codigo


def porta_da_url(url: str) -> int:
    try:
        partes = urlsplit(url)

        if (
            partes.scheme != "http"
            or partes.hostname != "127.0.0.1"
            or partes.path != "/autorizar"
            or partes.username is not None
            or partes.password is not None
            or partes.fragment
            or partes.port is None
            or partes.port == 0
            or not _TOKEN_URL.fullmatch(partes.query)
        ):
            raise ValueError

        return partes.port

    except ValueError:
        raise FalhaSupervisor(
            "URL de autorizacao invalida.",
            "url_invalida",
        ) from None


def ambiente_isolado(lab: Path) -> dict[str, str]:
    env = os.environ.copy()

    dados = lab / "ambiente"
    local = lab / "localappdata"

    dados.mkdir()
    local.mkdir()

    env["CASA_DO_LEITE_DADOS"] = str(dados)
    env["LOCALAPPDATA"] = str(local)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    env.pop("CDL_ENGINE_ROOT", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)

    return env


def sondar_http(porta: int, timeout: float = TIMEOUT_SONDAGEM) -> bool:
    """True so se a guarda ASGI respondeu. Nao toca /autorizar nem envia credencial."""
    conexao = None

    try:
        conexao = http.client.HTTPConnection(
            "127.0.0.1", porta, timeout=timeout
        )
        conexao.request(
            "GET",
            "/",
            headers={"Host": f"127.0.0.1:{porta}"},
        )
        resposta = conexao.getresponse()
        corpo = resposta.read(64)

        return (
            resposta.status == 403
            and corpo == b"Acesso negado"
            and resposta.getheader("cache-control") == "no-store"
        )

    except (OSError, http.client.HTTPException):
        return False

    finally:
        if conexao is not None:
            try:
                conexao.close()
            except OSError:
                pass


def _validar_timeout(valor, maximo: float, nome: str = "Timeout") -> float:
    if (
        isinstance(valor, bool)
        or not isinstance(valor, (int, float))
        or not math.isfinite(valor)
        or not 0 < valor <= maximo
    ):
        raise ValueError(f"{nome} invalido.")

    return float(valor)


def _validar_interprete(valor) -> str:
    """Interprete Python informado explicitamente: caminho absoluto de um arquivo existente.

    Nunca ecoa o valor recebido na mensagem de erro.
    """
    if (
        isinstance(valor, bool)
        or not isinstance(valor, (str, os.PathLike))
    ):
        raise ValueError("Interprete invalido.")

    try:
        caminho = os.fspath(valor)
    except TypeError:
        raise ValueError("Interprete invalido.") from None

    if (
        not isinstance(caminho, str)
        or not caminho.strip()
        or "\0" in caminho
        or not os.path.isabs(caminho)
        or not os.path.isfile(caminho)
    ):
        raise ValueError("Interprete invalido.")

    return caminho


class SessaoWeb:
    """Uma unica execucao do launcher em laboratorio isolado. Nao reutilizavel.

    `interprete` (opcional) escolhe o Python que executa o launcher, util quando a
    sessao e conduzida a partir de outro ambiente virtual (por exemplo, um driver de
    navegador sem as dependencias do aplicativo). O launcher nunca e executado por shell.
    """

    def __init__(
        self,
        espera_espontanea: float = ESPERA_ESPONTANEA_PADRAO,
        espera_sinal: float = ESPERA_SINAL_PADRAO,
        interprete=None,
    ):
        # `interprete`: caminho absoluto do Python que executa o launcher. Padrao
        # (None): o interprete deste processo (`sys.executable`). Validado antes de
        # criar o laboratorio, para nao deixar pasta temporaria em caso de erro.
        self._interprete = (
            None if interprete is None else _validar_interprete(interprete)
        )

        self._espera_espontanea = _validar_timeout(
            espera_espontanea, TIMEOUT_ENCERRAMENTO_MAX, "Espera espontanea"
        )
        self._espera_sinal = _validar_timeout(
            espera_sinal, TIMEOUT_ENCERRAMENTO_MAX, "Espera do sinal"
        )

        self.lab = Path(
            tempfile.mkdtemp(prefix="CDL-web-lab-")
        ).resolve()

        self.dados = self.lab / "ambiente"
        self.relatorio_caminho = self.lab / "relatorio.json"

        self.processo = None
        self.porta = None
        self.sinal_enviado = False
        self.encerramento_forcado = False
        self.avisos_limpeza: list[str] = []

        self._url = None
        self._leitor = None
        self._mensagens = queue.Queue()
        self._url_vista = False
        self._iniciada = False
        self._termino_confirmado = False
        self._tentativas = 0
        self._codigo_saida = None
        self._falha = None
        self._falha_encerramento = None
        self._duracoes: dict[str, float] = {}

    def __repr__(self) -> str:
        # Nunca inclui a URL.
        return (
            f"SessaoWeb(porta={self.porta}, iniciada={self._iniciada}, "
            f"modo={self.modo_encerramento})"
        )

    # ------------------------------------------------------------ estado

    @property
    def banco(self) -> Path:
        return (
            self.dados
            / "dados"
            / "financeiro.sqlite3"
        )

    @property
    def url(self) -> str:
        if self._url is None:
            raise FalhaSupervisor(
                "Autorizacao indisponivel.",
                "autorizacao_indisponivel",
            )

        return self._url

    @property
    def termino_confirmado(self) -> bool:
        return self._termino_confirmado

    @property
    def modo_encerramento(self):
        """None antes de qualquer tentativa de encerramento.

        "nao_criado": o processo nunca existiu; nao e saida espontanea.
        """
        if self.processo is None:
            return "nao_criado" if self._tentativas else None

        if self._tentativas == 0 and not self._termino_confirmado:
            return None

        if not self._termino_confirmado:
            return "nao_concluido"

        if self.encerramento_forcado:
            return "forcado"

        if self.sinal_enviado:
            return "sinal"

        return "espontaneo"

    @property
    def saida_limpa(self) -> bool:
        """Saiu sozinho com codigo 0. NAO prova fechamento financeiro correto."""
        return (
            self.modo_encerramento == "espontaneo"
            and self._codigo_saida == 0
        )

    def prazo_maximo_encerramento(
        self, timeout=None, imediato: bool = False
    ) -> float:
        """Maximo de `encerrar(timeout, imediato=imediato)`, com a mesma validacao."""
        if timeout is None:
            timeout = self._espera_espontanea

        timeout = _validar_timeout(timeout, TIMEOUT_ENCERRAMENTO_MAX)

        return (
            (0.0 if imediato else timeout)
            + self._espera_sinal
            + 3 * ESPERA_FORCADO
            + ESPERA_LEITOR
        )

    def prazo_maximo_iniciar(self, timeout: float = 20) -> float:
        """Maximo de `iniciar(timeout)` ate a falha, incluindo a recuperacao imediata."""
        timeout = _validar_timeout(timeout, TIMEOUT_INICIO_MAX)

        return timeout + self.prazo_maximo_encerramento(imediato=True)

    # ------------------------------------------------------------ leitura

    def _ler_saida(self):
        processo = self.processo

        try:
            for linha in processo.stdout:
                # Drena sempre (o pipe nao pode encher), mas guarda no maximo
                # a primeira URL. Nao persistir nem reproduzir o restante.
                if not self._url_vista and linha.strip().startswith(
                    "http://"
                ):
                    self._url_vista = True
                    self._mensagens.put(linha.strip())

        except (OSError, ValueError):
            pass

        finally:
            self._mensagens.put(None)

    def _falha_de_saida(self, contexto: str) -> FalhaSupervisor:
        codigo = self.processo.returncode

        if codigo == _SAIDA_CONFLITO:
            return FalhaSupervisor(
                "Instancia unica ja aberta neste computador.",
                "conflito_instancia",
            )

        return FalhaSupervisor(
            f"Launcher encerrou {contexto}: codigo {codigo}.",
            "launcher_encerrou",
        )

    # ------------------------------------------------------------ fases

    def _aguardar_url(self, limite: float):
        while time.monotonic() < limite:

            if self.processo.poll() is not None:
                raise self._falha_de_saida("antes da autorizacao")

            try:
                mensagem = self._mensagens.get(timeout=0.1)
            except queue.Empty:
                continue

            if mensagem is None:
                # O EOF pode chegar antes de o sistema reportar a saida do
                # processo; a espera auxiliar nunca passa do prazo restante.
                restante = limite - time.monotonic()

                if restante > 0:
                    try:
                        self.processo.wait(timeout=min(1.0, restante))
                    except subprocess.TimeoutExpired:
                        pass

                if self.processo.poll() is None:
                    # Saida fechada com o processo vivo: nao ha como autorizar.
                    raise FalhaSupervisor(
                        "Saida do launcher encerrada.",
                        "saida_encerrada",
                    )
                raise self._falha_de_saida("antes da autorizacao")

            self.porta = porta_da_url(mensagem)
            self._url = mensagem
            return

        raise FalhaSupervisor(
            "Tempo limite aguardando autorizacao.",
            "timeout_autorizacao",
        )

    def _aguardar_prontidao(self, limite: float):
        while True:
            restante = limite - time.monotonic()

            if restante <= 0:
                break

            if self.processo.poll() is not None:
                raise self._falha_de_saida("durante a inicializacao")

            if sondar_http(
                self.porta, min(TIMEOUT_SONDAGEM, restante)
            ):
                return

            time.sleep(min(0.1, max(0.0, limite - time.monotonic())))

        raise FalhaSupervisor(
            "Servidor local indisponivel.",
            "timeout_prontidao",
        )

    # ------------------------------------------------------------ ciclo

    def iniciar(self, timeout: float = 20):
        if self._iniciada:
            raise FalhaSupervisor(
                "Sessao nao pode ser reutilizada.",
                "reutilizacao",
            )

        timeout = _validar_timeout(timeout, TIMEOUT_INICIO_MAX)

        # A partir daqui a sessao e de uso unico, tenha ou nao o processo
        # terminado: a reutilizacao nao depende da confirmacao de termino.
        self._iniciada = True

        comando = [
            self._interprete or sys.executable,
            "-B",
            str(LAUNCHER),
            "--dados",
            str(self.dados),
            "--sem-navegador",
            "--mostrar-url-para-validacao",
        ]

        opcoes = {}

        if sys.platform == "win32":
            opcoes["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP
            )

        inicio = time.monotonic()
        limite = inicio + timeout

        try:
            env = ambiente_isolado(self.lab)

            self.processo = subprocess.Popen(
                comando,
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                **opcoes,
            )

            self._leitor = threading.Thread(
                target=self._ler_saida,
                daemon=True,
            )

            self._leitor.start()

            self._aguardar_url(limite)
            self._duracoes["autorizacao"] = round(
                time.monotonic() - inicio, 3
            )

            self._aguardar_prontidao(limite)
            self._duracoes["prontidao"] = round(
                time.monotonic() - inicio, 3
            )

            return self

        except BaseException as exc:
            self._falha = (
                exc.codigo
                if isinstance(exc, FalhaSupervisor)
                else f"excecao:{type(exc).__name__}"
            )

            try:
                # Falha de startup: nao ha sessao financeira autenticada a
                # proteger, entao o sinal pode ser imediato.
                self.encerrar(timeout=2, imediato=True)
            except Exception:
                # A limpeza nunca oculta a falha original.
                self._aviso("limpeza_falhou_na_inicializacao")

            raise

    def aguardar(self, timeout=None) -> int:
        """Espera a saida espontanea. Sem timeout, espera sem limite (modo manual)."""
        if self.processo is None:
            raise FalhaSupervisor(
                "Processo nao iniciado.",
                "nao_iniciado",
            )

        return self.processo.wait(timeout=timeout)

    # ------------------------------------------------------------ encerramento

    def _aviso(self, slug: str):
        if slug not in self.avisos_limpeza:
            self.avisos_limpeza.append(slug)

    def _solicitar_encerramento(self, processo) -> bool:
        """Pedido por sinal. True so se o sinal foi entregue ao sistema.

        Falhar (sem console, grupo inexistente) nao e erro: o chamador segue
        para o encerramento forcado sem esperar o sinal.
        """
        try:
            import signal

            if sys.platform == "win32":
                processo.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                processo.send_signal(signal.SIGINT)

        except (OSError, ValueError):
            self._aviso("pedido_cooperativo_falhou")
            return False

        self.sinal_enviado = True
        return True

    @staticmethod
    def _esperar(processo, prazo: float) -> bool:
        try:
            processo.wait(timeout=prazo)
            return True
        except subprocess.TimeoutExpired:
            return False

    def _forcar(self, processo):
        """Somente o subprocesso deste laboratorio (e seus descendentes no Windows)."""
        if sys.platform == "win32":
            # taskkill /T alcanca descendentes enquanto o pai existe; por isso
            # vem antes de qualquer kill.
            try:
                subprocess.run(
                    [
                        "taskkill",
                        "/PID",
                        str(processo.pid),
                        "/T",
                        "/F",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=ESPERA_FORCADO,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                self._aviso("arvore_nao_encerrada")

            if self._esperar(processo, ESPERA_FORCADO):
                return

        else:
            processo.terminate()

            if self._esperar(processo, ESPERA_FORCADO):
                return

        processo.kill()

        if not self._esperar(processo, ESPERA_FORCADO):
            raise FalhaSupervisor(
                "Processo do laboratorio nao encerrou.",
                "processo_nao_encerrou",
            )

    def _liberar(self, processo):
        if processo.poll() is None:
            self._aviso("processo_vivo_na_liberacao")
            return

        leitor = self._leitor

        if leitor is not None:
            leitor.join(timeout=ESPERA_LEITOR)

        if leitor is not None and leitor.is_alive():
            # Descendente ainda segura o pipe: nao fechar sob a thread.
            self._aviso("leitor_ativo")
            return

        if processo.stdout is not None:
            try:
                processo.stdout.close()
            except (OSError, ValueError):
                self._aviso("fechamento_stdout_falhou")

    def encerrar(self, timeout=None, *, imediato: bool = False):
        """Encerra o subprocesso e confirma o termino. Devolve o codigo bruto.

        `timeout` e a espera pela saida espontanea (padrao da sessao); `imediato`
        pula essa espera. Se o processo nao terminar, levanta e a sessao fica como
        "nao_concluido": uma nova chamada tenta de novo. Depois de confirmado, e
        idempotente.
        """
        if timeout is None:
            timeout = self._espera_espontanea

        timeout = _validar_timeout(timeout, TIMEOUT_ENCERRAMENTO_MAX)

        processo = self.processo

        self._url = None

        if processo is None:
            # Processo nunca criado: nao ha o que encerrar nem codigo de saida.
            self._tentativas = max(self._tentativas, 1)
            self._escrever_relatorio_seguro()
            return None

        if self._termino_confirmado:
            return self._codigo_saida

        self._tentativas += 1

        try:
            if processo.poll() is None and not imediato:
                self._esperar(processo, timeout)

            if processo.poll() is None:
                if self._solicitar_encerramento(processo):
                    self._esperar(processo, self._espera_sinal)

            if processo.poll() is None:
                self.encerramento_forcado = True
                self._forcar(processo)

        finally:
            self._codigo_saida = processo.returncode
            self._termino_confirmado = processo.poll() is not None

            if self._termino_confirmado:
                self._falha_encerramento = None
            else:
                self._falha_encerramento = "processo_nao_encerrou"

            try:
                self._liberar(processo)
            except Exception:
                self._aviso("liberacao_falhou")

            self._escrever_relatorio_seguro()

        return self._codigo_saida

    # ------------------------------------------------------------ relatorio

    def relatorio(self) -> dict:
        """Somente campos de uma lista fixa; nenhum texto livre, URL, token ou caminho."""
        return {
            "versao": VERSAO_RELATORIO,
            "laboratorio": self.lab.name,
            "porta": self.porta,
            "pid": self.processo.pid if self.processo else None,
            "processo_criado": self.processo is not None,
            "iniciada": self._iniciada,
            "modo_encerramento": self.modo_encerramento,
            "codigo_saida": self._codigo_saida,
            "sinal_enviado": self.sinal_enviado,
            "encerramento_forcado": self.encerramento_forcado,
            "termino_confirmado": self._termino_confirmado,
            "saida_limpa": self.saida_limpa,
            "tentativas_encerramento": self._tentativas,
            "falha": self._falha,
            "falha_encerramento": self._falha_encerramento,
            "avisos_limpeza": list(self.avisos_limpeza),
            "duracoes_s": dict(self._duracoes),
        }

    def escrever_relatorio(self) -> Path:
        texto = json.dumps(
            self.relatorio(), indent=2, sort_keys=True
        )

        # Defesa em profundidade: o relatorio nunca pode carregar URL de autorizacao.
        if "://" in texto or "autorizar" in texto:
            raise FalhaSupervisor(
                "Relatorio rejeitado por conter dado sensivel.",
                "relatorio_sensivel",
            )

        temporario = self.relatorio_caminho.with_suffix(".tmp")
        temporario.write_text(texto, encoding="utf-8", newline="\n")
        os.replace(temporario, self.relatorio_caminho)

        return self.relatorio_caminho

    def _escrever_relatorio_seguro(self):
        try:
            self.escrever_relatorio()
        except Exception:
            self._aviso("relatorio_nao_gravado")

    # ------------------------------------------------------------ contexto

    def __enter__(self):
        return self.iniciar()

    def __exit__(self, tipo, valor, traceback):
        # Saida normal do bloco: o chamador ja fechou o navegador, entao concede
        # a espera espontanea. Excecao no bloco: encerra de imediato.
        if tipo is None:
            self.encerrar()
            return

        try:
            self.encerrar(imediato=True)
        except Exception:
            # Excecao do bloco prevalece sobre falha de limpeza.
            self._aviso("limpeza_falhou_no_contexto")


def principal(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "--timeout",
        type=float,
        default=20,
        help="limite de inicializacao em segundos (maximo 30)",
    )

    args = parser.parse_args(argv)

    try:
        _validar_timeout(args.timeout, TIMEOUT_INICIO_MAX)
    except ValueError:
        parser.error("--timeout deve estar entre 0 e 30.")

    sessao = SessaoWeb()

    codigo = 1
    saiu_sozinho = False

    print(f"LAB_PATH: {sessao.lab}", flush=True)
    print(f"DATA_PATH: {sessao.dados}", flush=True)

    try:
        sessao.iniciar(timeout=args.timeout)

        print("WEB_STARTUP: PASS", flush=True)
        print(f"PID: {sessao.processo.pid}", flush=True)
        print(f"PORTA: {sessao.porta}", flush=True)

        if not webbrowser.open(sessao.url):
            raise FalhaSupervisor(
                "Nao foi possivel abrir o navegador.",
                "navegador_indisponivel",
            )

        print(
            "Encerre a aplicacao pelo menu ou "
            "feche a aba do laboratorio.",
            flush=True,
        )

        # Modo manual: espera sem limite pela decisao do operador.
        codigo = sessao.aguardar()
        saiu_sozinho = True

    except KeyboardInterrupt:
        codigo = 130

    except FalhaSupervisor as exc:
        print(f"SUPERVISOR_ERROR: {exc}")

    except Exception as exc:
        print(
            "SUPERVISOR_ERROR:",
            type(exc).__name__,
        )

    finally:
        try:
            # Se o app saiu sozinho nao ha o que esperar; nos demais casos
            # (Ctrl+C, falha) nao ha motivo para conceder prazo.
            sessao.encerrar(imediato=not saiu_sozinho)
        except Exception as exc:
            print(
                "SUPERVISOR_CLEANUP_ERROR:",
                type(exc).__name__,
            )
            codigo = 1

        modo = sessao.modo_encerramento

        print(f"ENCERRAMENTO_MODO: {modo}")
        print(
            "ENCERRAMENTO_FORCADO: "
            + ("SIM" if sessao.encerramento_forcado else "NAO")
        )
        print(f"SAIDA_LIMPA: {'SIM' if sessao.saida_limpa else 'NAO'}")

        if sessao.encerramento_forcado or modo == "nao_concluido":
            codigo = 1
        elif modo == "sinal" and codigo == 0:
            # Codigo zero depois de sinal nao e fechamento gracioso comprovado.
            codigo = 1

    print(f"RELATORIO: {sessao.relatorio_caminho}")
    print(f"WEB_EXIT_CODE: {codigo}")

    return codigo


if __name__ == "__main__":
    sys.exit(principal())
