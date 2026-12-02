"""Tela Flet de funcionários. O repositório é fornecido pelo chamador."""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .componentes import aba, cartao_interno, linha_cadastro, marcar_aba, titulo_pagina
from .interface.adaptadores import AdaptadorFuncionarios, AdaptadorHistorico, cadastros_de_pagamento
from .interface.fluxos import FluxoPagamento, FluxoEstorno
from .interface.mensagens import ler_seguro
from .interface.submissao import Intencao
from .interface import tema, tokens
from .navegacao import (
    EstruturaNavegacao,
    ItemNavegacao,
    MODULO_FUNCIONARIOS,
    configurar_pagina,
    estilo_primario,
    painel,
)


def titulo_funcionario(item) -> str:
    """Título da linha: o nome e, só se houver homônimos, o número que o serviço acrescenta ao rótulo. O rótulo do serviço traz
    também a situação ("Maria Souza · Ativo (2)"), que a linha já mostra no selo; fora desse formato, mostra o rótulo inteiro."""
    prefixo = f"{item.nome} · {item.situacao}"
    return item.nome + item.rotulo[len(prefixo):] if item.rotulo.startswith(prefixo) else item.rotulo


class TelaFuncionarios:
    def __init__(self, page, repo, *, hoje: Callable[[], date] = date.today):
        self.page, self.repo = page, repo
        self.funcionarios = AdaptadorFuncionarios(repo)
        self.historico = AdaptadorHistorico(repo)
        self.pagamento = FluxoPagamento(repo, hoje=hoje)
        self.estorno = FluxoEstorno(repo, hoje=hoje)
        self.cadastro_id, self.nome_id, self.situacao_id = Intencao(), Intencao(), Intencao()
        self.situacao_pedido = None
        self._mensagem_de_pagamento_registrado = False
        self.itens = ()
        self.linhas_historico = ()
        self.status = ft.Text(color=tema.SECUNDARIO, visible=False)      # D5: sem mensagem, não ocupa linha
        self.selecionado = ft.Text("Nenhum funcionário selecionado", size=15, weight=ft.FontWeight.BOLD)
        self.nome_atual = ft.Text("Selecione um funcionário para editar.", color=tema.SECUNDARIO)
        self.selecao = ft.Dropdown(label="Funcionário", options=[], on_select=self.selecionar)
        self.nome = ft.TextField(label="Nome", on_change=self.alterar_nome)
        self.novo_nome = ft.TextField(label="Novo nome", on_change=self.alterar_renomeacao)
        self.lista = ft.Column(spacing=tokens.ESPACO_S)
        self.conta = ft.Dropdown(label="Conta", options=[], on_select=self.mudar_pagamento)
        self.meio = ft.Dropdown(label="Meio de pagamento", options=[], on_select=self.mudar_pagamento)
        self.categoria = ft.Dropdown(label="Categoria", options=[], on_select=self.mudar_pagamento)
        self.data_pag = ft.TextField(label="Data do pagamento (dd/mm/aaaa)", on_change=self.mudar_pagamento)
        self.valor = ft.TextField(label="Valor (R$)", on_change=self.mudar_pagamento)
        self.obs = ft.TextField(label="Observação", on_change=self.mudar_pagamento)
        self.previa_pag = ft.Text()
        self.aviso_saldo = ft.Text(color=tema.ALERTA, weight=ft.FontWeight.BOLD, visible=False)
        self.saldo_negativo = ft.Checkbox(label="Confirmo o saldo negativo", value=False, visible=False)
        self.historico_lista = ft.Column(
            [ft.Text("Selecione um funcionário para consultar os pagamentos.")],
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        )
        self.pagamento_selecionado = ft.Dropdown(label="Pagamento para estornar", options=[], on_select=self.mudar_estorno)
        self.data_est = ft.TextField(label="Data do estorno (dd/mm/aaaa)", on_change=self.mudar_estorno)
        self.motivo = ft.TextField(label="Motivo", on_change=self.mudar_estorno)
        self.previa_est = ft.Text()
        self.confirmacao_est = ft.Checkbox(label="Confirmo o estorno integral", value=False, visible=False,
                                           on_change=self.mudar_confirmacao_estorno)
        self.saldo_negativo.on_change = self.mudar_confirmacao_pagamento
        self.resumo_selecao_pagamento = ft.Text("Selecione um pagamento no histórico para solicitar o estorno.",
                                               color=tema.SECUNDARIO)
        self.btn_confirmar_pagamento = ft.Button("Confirmar pagamento", on_click=self.confirmar_pagamento, disabled=True)
        self.btn_previa_estorno = ft.Button("Gerar prévia do estorno", on_click=self.gerar_estorno, disabled=True)
        self.btn_confirmar_estorno = ft.Button("Confirmar estorno", on_click=self.confirmar_estorno, disabled=True)
        self.btn_ativar = ft.OutlinedButton("Ativar", on_click=self.ativar, visible=False)
        self.btn_inativar = ft.OutlinedButton("Inativar", on_click=self.inativar, visible=False)

    def atualizar_selecionado(self):
        item = next((i for i in self.itens if i.id == self.selecao.value), None)
        self.selecionado.value = f"Selecionado: {titulo_funcionario(item)} · {item.situacao}" if item else "Nenhum funcionário selecionado"
        self.nome_atual.value = f"Nome atual: {item.nome}" if item else "Selecione um funcionário para editar."
        self.btn_ativar.visible = bool(item and not item.ativo)
        self.btn_inativar.visible = bool(item and item.ativo)

    def limpar_previa_pagamento(self):
        self.previa_pag.value = "Preencha os dados do pagamento e gere uma prévia para conferir os valores."
        self.aviso_saldo.value = ""
        self.aviso_saldo.visible = False
        self.saldo_negativo.value = False
        self.saldo_negativo.visible = False
        self.btn_confirmar_pagamento.disabled = True

    def limpar_formulario_pagamento(self):
        """Depois de um pagamento registrado: nada do que foi digitado pode servir a um novo lançamento sem querer."""
        self.conta.value = self.meio.value = self.categoria.value = None
        self.data_pag.value = self.valor.value = self.obs.value = ""

    def encerrar_mensagem_de_pagamento_registrado(self):
        if self._mensagem_de_pagamento_registrado:
            self._mensagem_de_pagamento_registrado = False
            self.status.value = ""
            self.status.color = tema.SECUNDARIO
            self.status.visible = False

    def atualizar_confirmacao_pagamento(self):
        r = self.pagamento.resumo
        self.btn_confirmar_pagamento.disabled = not (self.pagamento.tem_previa and
            (not r.exige_confirmacao or self.saldo_negativo.value is True))

    async def mudar_confirmacao_pagamento(self, e):
        self.atualizar_confirmacao_pagamento()
        self.page.update()

    def atualizar_confirmacao_estorno(self):
        self.btn_confirmar_estorno.disabled = not (self.estorno.tem_previa and self.confirmacao_est.value is True)

    async def mudar_confirmacao_estorno(self, e):
        self.atualizar_confirmacao_estorno()
        self.page.update()

    def atualizar_selecao_pagamento(self):
        item = next((i for i in self.linhas_historico if i.pagamento_id == self.pagamento_selecionado.value and i.pode_estornar), None)
        self.resumo_selecao_pagamento.value = (f"Pagamento: {item.data} · {item.valor} · {item.situacao}" if item else
            "Selecione um pagamento no histórico para solicitar o estorno.")
        self.data_est.disabled = self.motivo.disabled = item is None
        self.btn_previa_estorno.disabled = item is None

    def informar(self, desfecho):
        self._mensagem_de_pagamento_registrado = False
        self.status.value = desfecho.mensagem
        self.status.color = tema.SUCESSO if desfecho.ok else tema.ALERTA
        self.status.visible = bool(desfecho.mensagem)

    def atualizar_lista(self):
        # o número dos homônimos vem do rótulo desambiguado pelo serviço (o mesmo do seletor); a situação fica só no selo.
        self.lista.controls = [linha_cadastro(titulo_funcionario(i), i.situacao, i.ativo, selecionado=i.id == self.selecao.value)
                               for i in self.itens] or [
            cartao_interno(ft.Text("Cadastre o primeiro funcionário para começar.", color=tema.SECUNDARIO),
                           borda=ft.Border.all(1, tema.BORDA))]

    def carregar(self):
        lista, erro = ler_seguro(self.funcionarios.listar)
        if erro:
            self.informar(erro)
            return
        self.itens = lista.itens
        self.selecao.options = [ft.dropdown.Option(key=i.id, text=i.rotulo) for i in self.itens]
        if self.selecao.value not in {i.id for i in self.itens}:
            self.selecao.value = None
        self.atualizar_selecionado()
        self.atualizar_lista()
        cadastros, erro = ler_seguro(lambda: cadastros_de_pagamento(self.repo))
        if erro:
            self.informar(erro)
            return
        for campo, itens in ((self.conta, cadastros.contas), (self.meio, cadastros.meios),
                             (self.categoria, cadastros.categorias)):
            campo.options = [ft.dropdown.Option(key=i.id, text=i.nome) for i in itens]
            if campo.value not in {i.id for i in itens}:
                campo.value = None

    def atualizar_historico(self):
        self.historico_lista.controls = []
        self.linhas_historico = ()
        self.pagamento_selecionado.options = []
        self.pagamento_selecionado.value = None
        if not self.selecao.value:
            self.historico_lista.controls = [ft.Text("Selecione um funcionário para consultar os pagamentos.")]
            self.atualizar_selecao_pagamento()
            return
        h, erro = ler_seguro(lambda: self.historico.consultar(self.selecao.value))
        if erro:
            self.informar(erro)
            self.atualizar_selecao_pagamento()
            return
        self.linhas_historico = h.linhas
        self.historico_lista.controls = [ft.Container(content=ft.Column([
            ft.Row(
                [
                    ft.Text(i.data, no_wrap=True),
                    ft.Text(i.valor, weight=ft.FontWeight.BOLD, no_wrap=True),
                    ft.Text(i.situacao, color=tema.ALERTA if i.estornado else tema.SUCESSO, no_wrap=True),
                ],
                wrap=True,
                spacing=12,
                run_spacing=4,
            ),
            ft.Text(f"{i.conta} · {i.meio}"),
            *([ft.Text(f"Estorno em {i.estorno_data}: {i.estorno_motivo}")] if i.estornado else []),
        ], spacing=4), padding=12, bgcolor=tema.HOVER, border_radius=8) for i in h.linhas] or [ft.Text("Este funcionário ainda não possui pagamentos registrados.")]
        self.historico_lista.controls += [ft.Text(f"Pago: {h.total_pago}    Estornado: {h.total_estornado}")]
        self.pagamento_selecionado.options = [ft.dropdown.Option(key=i.pagamento_id, text=f"{i.data} · {i.valor}")
                                              for i in h.linhas if i.pode_estornar]
        self.atualizar_selecao_pagamento()

    async def alterar_nome(self, e):
        if self.cadastro_id.concluida:
            self.cadastro_id.nova()

    async def alterar_renomeacao(self, e):
        if self.nome_id.concluida:
            self.nome_id.nova()

    async def selecionar(self, e):
        self.encerrar_mensagem_de_pagamento_registrado()
        self.pagamento.invalidar()
        self.estorno.invalidar()
        self.limpar_previa_pagamento()
        self.previa_est.value = ""
        self.confirmacao_est.value = False
        self.confirmacao_est.visible = False
        self.btn_confirmar_estorno.disabled = True
        self.atualizar_selecionado()
        self.atualizar_lista()
        if self.nome_id.concluida:
            self.nome_id.nova()
        if self.situacao_id.concluida:
            self.situacao_id.nova()
        self.atualizar_historico()
        self.page.update()

    async def mudar_pagamento(self, e):
        self.encerrar_mensagem_de_pagamento_registrado()
        self.pagamento.invalidar()
        self.limpar_previa_pagamento()
        self.page.update()

    async def mudar_estorno(self, e):
        self.estorno.invalidar()
        self.previa_est.value = ""
        self.confirmacao_est.value = False
        self.confirmacao_est.visible = False
        self.btn_confirmar_estorno.disabled = True
        self.atualizar_selecao_pagamento()
        self.page.update()

    async def cadastrar(self, e):
        self.informar(self.funcionarios.cadastrar(self.cadastro_id, self.nome.value or ""))
        self.carregar()
        self.page.update()

    async def renomear(self, e):
        self.informar(self.funcionarios.renomear(self.nome_id, self.selecao.value, self.novo_nome.value or ""))
        self.carregar()
        self.page.update()

    async def alterar_situacao(self, ativo):
        item = next((i for i in self.itens if i.id == self.selecao.value), None)
        if item is None:
            self.status.value = "Selecione um funcionário."
            self.status.visible = True
        else:
            pedido = (item.id, ativo)
            if self.situacao_id.concluida and pedido != self.situacao_pedido:
                self.situacao_id.nova()
            self.situacao_pedido = pedido
            self.informar(self.funcionarios.alterar_situacao(self.situacao_id, item.id, ativo))
            self.carregar()
        self.page.update()

    async def ativar(self, e):
        await self.alterar_situacao(True)

    async def inativar(self, e):
        await self.alterar_situacao(False)

    async def gerar_pagamento(self, e):
        d = self.pagamento.solicitar_previa(funcionario_id=self.selecao.value, conta_id=self.conta.value,
            meio_id=self.meio.value, categoria_id=self.categoria.value, data=self.data_pag.value or "",
            valor=self.valor.value or "", observacao=self.obs.value or "")
        self.informar(d)
        r = self.pagamento.resumo
        self.previa_pag.value = (f"Valor: {r.valor} · Data: {r.data}\nSaldo atual: {r.saldo_real_hoje}\n"
            f"Saldo projetado hoje: {r.saldo_projetado_hoje}\nSaldo projetado na data: {r.saldo_projetado_na_data}\n"
            f"Cheques a compensar: {r.cheques_a_compensar}") if r else "Preencha os dados do pagamento e gere uma prévia para conferir os valores."
        self.saldo_negativo.value = False
        self.saldo_negativo.visible = bool(r and r.exige_confirmacao)
        self.aviso_saldo.value = r.aviso if r and r.aviso else ""
        self.aviso_saldo.visible = bool(r and r.aviso)
        self.atualizar_confirmacao_pagamento()
        self.page.update()

    async def confirmar_pagamento(self, e):
        d = self.pagamento.confirmar(confirmou_saldo_negativo=self.saldo_negativo.value is True)
        self.informar(d)
        if d.ok or d.previa_obsoleta:
            self.limpar_previa_pagamento()
            if d.ok:
                self.limpar_formulario_pagamento()
            self.carregar()
            self.atualizar_historico()
            if d.ok:
                self._mensagem_de_pagamento_registrado = True
        self.page.update()

    async def gerar_estorno(self, e):
        d = self.estorno.solicitar_previa(funcionario_id=self.selecao.value,
            pagamento_id=self.pagamento_selecionado.value, data=self.data_est.value or "", motivo=self.motivo.value or "")
        self.informar(d)
        r = self.estorno.resumo
        self.previa_est.value = (f"{r.valor} · Pagamento: {r.data_pagamento} · Estorno: {r.data_estorno} · "
            f"Motivo: {r.motivo} · Saldo atual: {r.saldo_real_hoje} · Após estorno: {r.saldo_apos_estorno}. {r.aviso}") if r else ""
        self.confirmacao_est.value = False
        self.confirmacao_est.visible = bool(r)
        self.atualizar_confirmacao_estorno()
        self.page.update()

    async def confirmar_estorno(self, e):
        d = self.estorno.confirmar(confirmou=self.confirmacao_est.value is True)
        self.informar(d)
        if d.ok or d.previa_obsoleta:
            self.previa_est.value = ""
            self.confirmacao_est.value = False
            self.confirmacao_est.visible = False
            self.btn_confirmar_estorno.disabled = True
            self.carregar()
            self.atualizar_historico()
        self.page.update()

    def navegar(self, indice):
        async def escolher(e):
            for n, secao in enumerate(self.secoes):
                secao.visible = n == indice
            # D5 (UX-11): na aba Cadastro o título e a descrição só repetiriam a sub-aba e o painel; Pagamento e Histórico os mantêm.
            self.titulo_secao.visible = self.descricao_secao.visible = indice != 0
            self.titulo_secao.value, self.descricao_secao.value = (
                ("Cadastro de funcionários", "Cadastre e gerencie os funcionários do negócio."),
                ("Pagamentos", "Informe o pagamento e confira a prévia antes de confirmar."),
                ("Histórico e estornos", "Consulte pagamentos e solicite estornos integrais."),
            )[indice]
            for n, botao in enumerate(self.navegacao):
                marcar_aba(botao, n == indice)
            self.page.update()
        return escolher

    def construir_conteudo(self):
        self.carregar()
        self.limpar_previa_pagamento()
        self.atualizar_selecao_pagamento()
        self.titulo_secao = titulo_pagina("Cadastro de funcionários")
        self.descricao_secao = ft.Text("Cadastre e gerencie os funcionários do negócio.", color=tema.SECUNDARIO)
        self.titulo_secao.visible = self.descricao_secao.visible = False          # aba Cadastro (ver ``navegar``)
        primario = estilo_primario()
        for botao in (self.btn_confirmar_pagamento, self.btn_previa_estorno, self.btn_confirmar_estorno):
            botao.style = primario

        cadastro = painel("Cadastrar funcionário", [self.nome, ft.Button("Cadastrar funcionário", on_click=self.cadastrar, style=primario)],
                          "Informe o nome para cadastrar.", {"xs": 12, "md": 6})
        edicao = painel("Gerenciar funcionário selecionado", [self.nome_atual, self.novo_nome, ft.Row([
            ft.Button("Salvar nome", on_click=self.renomear, style=primario), self.btn_ativar,
            self.btn_inativar], wrap=True)], col={"xs": 12, "md": 6})
        lancamento = painel("1. Dados do pagamento", [self.conta, self.meio, self.categoria, self.data_pag,
            self.valor, self.obs, ft.Button("Gerar prévia", on_click=self.gerar_pagamento, style=primario)], col={"xs": 12, "md": 6})
        previa_pag = painel("2. Prévia financeira", [self.previa_pag, self.aviso_saldo, self.saldo_negativo,
            self.btn_confirmar_pagamento], col={"xs": 12, "md": 6})
        historico = painel("Histórico de pagamentos", [self.historico_lista,
                           ft.TextButton("Ir para pagamentos", on_click=self.navegar(1))],
                           "Valores e situação dos pagamentos do funcionário.", {"xs": 12, "md": 6})
        estorno = painel("Estornar pagamento", [self.resumo_selecao_pagamento, self.pagamento_selecionado, self.data_est, self.motivo,
            self.btn_previa_estorno, self.previa_est, self.confirmacao_est, self.btn_confirmar_estorno],
            "Confira a prévia antes de confirmar o estorno integral.", {"xs": 12, "md": 6})
        self.secoes = [
            ft.Column([ft.ResponsiveRow([cadastro, edicao], spacing=tokens.ESPACO_L, run_spacing=tokens.ESPACO_L),
                       painel("Funcionários cadastrados", [self.lista])], spacing=tokens.ESPACO_L),
            ft.Column([ft.ResponsiveRow([lancamento, previa_pag], spacing=16, run_spacing=16)], visible=False),
            ft.Column([ft.ResponsiveRow([historico, estorno], spacing=16, run_spacing=16)], visible=False),
        ]
        self.navegacao = [aba(texto, self.navegar(i), i == 0, icone=icone, secundaria=True)
                          for i, (texto, icone) in enumerate((("Cadastro", ft.Icons.PERSON_ADD), ("Pagamento", ft.Icons.PAYMENTS),
                                                              ("Histórico e estorno", ft.Icons.HISTORY)))]
        return ft.Column([self.titulo_secao, self.descricao_secao, ft.Row(self.navegacao, wrap=True, spacing=8),
            self.status, ft.Container(content=ft.ResponsiveRow([
                ft.Container(content=self.selecionado, col={"xs": 12, "sm": 5}),
                ft.Container(content=self.selecao, col={"xs": 12, "sm": 7})], spacing=12),
                padding=14, bgcolor=tema.BRANCO, border_radius=10), *self.secoes],
            spacing=16, scroll=ft.ScrollMode.AUTO, expand=True)

    def montar(self):
        configurar_pagina(self.page, "Casa do Leite · Funcionários")
        conteudo = self.construir_conteudo()
        estrutura = EstruturaNavegacao(
            self.page,
            itens=(ItemNavegacao(MODULO_FUNCIONARIOS, "Funcionários", ft.Icons.PEOPLE),),
            ativo_inicial=MODULO_FUNCIONARIOS,
        )
        self.page.add(estrutura.montar(conteudo))
