"""Painel de backup e segurança (M4.1), mostrado na área Sistema desde a M4.2-D1: criar backup agora e ver a última cópia válida.
Sem restauração. O painel é uma instância única, montada uma vez; trocar de área só o esconde, sem recriar, reconferir nem interromper.

A criação e a conferência rodam fora da thread da tela (``asyncio.to_thread``): usam só ``repo.caminho`` e a pasta de backups,
nunca a conexão SQLite da sessão. Um controle só: durante a operação o botão fica desabilitado e um segundo clique é ignorado.
O sucesso só aparece depois da verificação da cópia; uma tentativa que falha nunca substitui a última cópia válida mostrada.
A conferência de todas as cópias roda ao abrir e depois de cada tentativa, não a cada atualização de tela nem a cada navegação.

Se a janela for fechada com a operação em andamento, a atualização da página que falhar é descartada (``_atualizar_pagina``) e a
página fica marcada como indisponível; a criação e a verificação da cópia seguem o mesmo caminho e uma falha delas continua visível
no resultado. Isso protege só a atualização visual: não prova que toda interrupção abrupta do processo seja segura.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Callable

import flet as ft

from .interface import tema, tokens
from .interface.backup import (
    ORIENTACAO_COPIA_EXTERNA,
    ItemBackup,
    ResumoBackups,
    criar_backup_verificado,
    listar_backups,
)
from .componentes import PESO_MEDIO, estilo_primario, painel, titulo_pagina
from .persistencia.backup import MENSAGEM_BACKUP_VERSAO_ANTERIOR
from .persistencia.repositorio import agora_utc


def _abrir_pasta_padrao(pasta: Path) -> None:
    os.startfile(str(pasta))                       # Windows: abre o Explorador na pasta de backups da sessão


class PainelBackup:
    def __init__(self, page, repo, pasta, *, relogio: Callable[[], str] = agora_utc,
                 abrir_pasta: Callable[[Path], None] = _abrir_pasta_padrao):
        self.page, self.repo, self.pasta = page, repo, Path(pasta)
        self._relogio, self._abrir_pasta = relogio, abrir_pasta
        self._em_andamento = False
        self.pagina_indisponivel = False                 # a página não aceitou mais atualização (janela encerrada)
        self.erro_pagina: str | None = None              # tipo da exceção da última atualização recusada, para diagnóstico
        self._ultima: ItemBackup | None = None          # última cópia válida conhecida (só muda por uma conferência aprovada)
        self.estado_ultima = ft.Text("Conferindo as cópias de segurança…", color=tema.TEXTO, weight=PESO_MEDIO, expand=True)
        self.icone_estado = ft.Icon(ft.Icons.HOURGLASS_EMPTY, color=tema.SECUNDARIO, size=tokens.ICONE_NAVEGACAO)
        # O estado da última cópia ganha cor de superfície além do texto: verde (há cópia válida) ou âmbar (não há, ou leitura antiga).
        self.bloco_estado = ft.Container(content=ft.Row([self.icone_estado, self.estado_ultima], spacing=tokens.ESPACO_M),
                                         padding=tokens.ESPACO_M, bgcolor=tema.HOVER, border_radius=tokens.RAIO_CONTROLE)
        self.aviso = ft.Text("", color=tema.ALERTA, visible=False)
        self.status = ft.Text("", color=tema.SECUNDARIO, visible=False)
        self.btn_criar = ft.Button("Criar backup agora", on_click=self.criar, style=estilo_primario())
        self.btn_pasta = ft.OutlinedButton("Abrir pasta de backups", on_click=self.abrir)
        self.orientacao = ft.Text(ORIENTACAO_COPIA_EXTERNA, size=tokens.TAM_TEXTO, color=tema.SECUNDARIO)
        self.painel_principal = painel("Backup e segurança", [
            self.bloco_estado, self.aviso, self.status,
            ft.Row([self.btn_criar, self.btn_pasta], wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
        ], "Cópia de segurança do banco, verificada ao ser criada. Não altera seus lançamentos.")
        self.painel_orientacao = painel("Cópia externa e recuperação", [self.orientacao])
        self.conteudo = ft.Column([self.painel_principal, self.painel_orientacao], spacing=tokens.ESPACO_L,
                                  horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def construir_area(self) -> ft.Column:
        """Área Sistema: título, subtítulo e o painel (a mesma instância, nunca duplicada)."""
        return ft.Column([titulo_pagina("Sistema"),
                          ft.Text("Proteção dos dados da empresa: cópias de segurança do banco.", color=tema.SECUNDARIO),
                          self.conteudo], spacing=tokens.ESPACO_L, expand=True, scroll=ft.ScrollMode.AUTO,
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    # ---------------------------------------------------------------- estado
    @property
    def em_andamento(self) -> bool:
        return self._em_andamento

    @property
    def ultima_valida(self) -> ItemBackup | None:
        return self._ultima

    def _texto_da_ultima(self) -> str:
        u = self._ultima
        if u is None:
            return "Nenhuma cópia válida encontrada. Crie a primeira agora."
        return f"Última cópia válida: {u.quando} · revisão {u.revisao} · arquivo {u.arquivo}"

    def _aplicar(self, resumo: ResumoBackups) -> None:
        if resumo.erro is None:
            self._ultima = resumo.ultima_valida
            self.estado_ultima.value = self._texto_da_ultima()
            partes = []
            if resumo.invalidas:
                partes.append(f"{len(resumo.invalidas)} arquivo(s) de cópia INVÁLIDO(S) na pasta (não use): "
                              + ", ".join(resumo.invalidas[:3]) + ("…" if len(resumo.invalidas) > 3 else ""))
            if resumo.versao_anterior:
                partes.append(f"{len(resumo.versao_anterior)} cópia(s) da versão anterior do sistema na pasta. "
                              + MENSAGEM_BACKUP_VERSAO_ANTERIOR)
            self.aviso.value, self.aviso.visible = " ".join(partes), bool(partes)
            self._pintar_estado(antigo=False)
        else:                                            # não conseguiu ler: mantém o que se sabia, dizendo que é antigo
            self.estado_ultima.value = self._texto_da_ultima() + (" (última leitura bem-sucedida)" if self._ultima else "")
            self.aviso.value, self.aviso.visible = resumo.erro, True
            self._pintar_estado(antigo=True)

    def _pintar_estado(self, *, antigo: bool) -> None:
        if self._ultima is not None and not antigo:
            self.bloco_estado.bgcolor, self.icone_estado.icon, self.icone_estado.color = tema.SUPERFICIE_SUCESSO, ft.Icons.CHECK_CIRCLE, tema.SUCESSO
        else:
            self.bloco_estado.bgcolor, self.icone_estado.icon, self.icone_estado.color = tema.SUPERFICIE_ATENCAO, ft.Icons.WARNING_AMBER, tema.ATENCAO

    def _mostrar(self, mensagem: str, nivel: str) -> None:
        self.status.value = mensagem
        self.status.color = {"sucesso": tema.SUCESSO, "erro": tema.ALERTA}.get(nivel, tema.SECUNDARIO)
        self.status.visible = bool(mensagem)

    def _atualizar_pagina(self) -> None:
        """Atualiza a página; se ela já foi encerrada, descarta SÓ essa atualização. Nunca envolve a criação nem a verificação."""
        if self.pagina_indisponivel:
            return
        try:
            self.page.update()
        except Exception as exc:                         # janela fechada durante o backup: nada visual a fazer, nada a mascarar
            self.pagina_indisponivel, self.erro_pagina = True, type(exc).__name__

    # ---------------------------------------------------------------- ações
    async def conferir(self) -> None:
        """Confere as cópias da pasta (fora da thread da tela). Usada ao abrir o aplicativo."""
        self._aplicar(await asyncio.to_thread(listar_backups, self.pasta))
        self._atualizar_pagina()

    async def criar(self, e=None) -> None:
        if self._em_andamento:                           # um disparo por vez: clique repetido não cria outra cópia
            return
        self._em_andamento = True
        self.btn_criar.disabled = True
        self._mostrar("Criando e verificando a cópia… não feche o aplicativo até terminar.", "aviso")
        self._atualizar_pagina()
        try:
            resultado = await asyncio.to_thread(criar_backup_verificado, self.repo, self.pasta, relogio=self._relogio)
            resumo = await asyncio.to_thread(listar_backups, self.pasta)
            self._aplicar(resumo)
            self._mostrar(resultado.mensagem, resultado.nivel)   # o resultado DESTA tentativa, separado da última cópia válida
        except Exception:                                # nunca silencioso: o operador vê que a tentativa falhou
            self._mostrar("Não foi possível concluir a operação. Seus dados não foram alterados. Tente de novo.", "erro")
        finally:
            self._em_andamento = False
            self.btn_criar.disabled = False
            self._atualizar_pagina()

    async def abrir(self, e=None) -> None:
        if not self.pasta.is_dir():
            self._mostrar("A pasta de backups ainda não existe: crie a primeira cópia.", "aviso")
        else:
            try:
                self._abrir_pasta(self.pasta)
            except Exception:
                self._mostrar("Não foi possível abrir a pasta. Ela fica em: " + self.pasta.name + " (dentro da pasta de dados).", "erro")
        self._atualizar_pagina()
