"""Área Cadastros da M3.3: funcionários (C1, integral), fornecedores, categorias, contas financeiras e meios de pagamento.
Remodelada na D4 (Rural Premium): faixa de sub-abas com ícone, linhas de listagem com selo de situação e formulário de conta em
duas colunas; contratos, campos, validações e ações são os da M3.

Sem SQL, sem cálculo e sem regra de negócio: tudo passa por ``interface/cadastros.py`` e, por ele, pelos serviços da M1, que
recusam de novo o que a tela deixar passar. Os itens são escolhidos pelo ``id`` real (o nome é só rótulo). Depois de uma
alteração bem-sucedida, ``ao_alterar`` faz a aplicação reler as opções dos formulários financeiros. Não há exclusão (o repositório
não remove registros; ver ``docs/FIN02_CADASTROS.md``) nem cheque.

FIN-02: cada seção é uma lista de registros com ações por linha (Editar, Inativar/Reativar e, nas contas, Extrato), busca simples e
botão "Novo"; os formulários de cadastro e de edição ficam recolhidos até serem pedidos (um de cada vez). Os controles e os
serviços são os de antes; só a apresentação mudou.
"""
from __future__ import annotations

from datetime import date
from typing import Callable

import flet as ft

from .interface import tema, tokens
from .interface.cadastros import (
    AdaptadorCatalogo,
    AdaptadorContas,
    AdaptadorMeios,
    FluxoAberturaConta,
    FluxoCorrecaoSaldoInicial,
    data_de_abertura_sugerida,
)
from .interface.mensagens import Desfecho, ler_seguro
from .interface.submissao import Intencao, SubmissaoEmAndamento
from .componentes import aba, cartao_interno, estilo_secundario, linha_cadastro, marcar_aba, titulo_pagina
from .navegacao import estilo_primario, painel
from .tela_extrato import PainelExtrato
from .tela_financeiro import COL_INTEIRA, _campo_largo

SECOES_CADASTROS = ("Funcionários", "Fornecedores", "Categorias", "Contas financeiras", "Meios de pagamento")
ICONES_CADASTROS = (ft.Icons.BADGE, ft.Icons.LOCAL_SHIPPING, ft.Icons.LABEL, ft.Icons.ACCOUNT_BALANCE, ft.Icons.PAYMENTS)
COL_DUAS = {"xs": 12, "md": 6}                      # um campo por linha em largura estreita, dois lado a lado a partir de "md"


MENSAGEM_FALHA_DE_LEITURA = "Não foi possível carregar os dados. Nada foi alterado. Atualize a tela e tente de novo."


def _renovar(intencao: Intencao) -> None:
    try:
        intencao.nova()
    except SubmissaoEmAndamento:
        pass


def _informar(texto: ft.Text, d: Desfecho) -> None:
    texto.value = d.mensagem
    texto.color = tema.SUCESSO if d.ok else tema.ALERTA


def _largura_valida(largura) -> bool:
    return isinstance(largura, (int, float)) and not isinstance(largura, bool) and largura > 0


LARGURA_PAR_DE_PAINEIS = 900          # janela: a partir daqui Cadastrar e Gerenciar ficam lado a lado, com a mesma altura


class ParDePaineis:
    """Dois painéis irmãos (Cadastrar e Gerenciar). Com largura suficiente (ou sem largura conhecida) ficam lado a lado e esticados
    até a altura do maior, sem altura fixa (nada é cortado e o painel menor não deixa um vazio solto ao lado). Abaixo de
    ``LARGURA_PAR_DE_PAINEIS`` ficam empilhados. A ordem (esquerdo, direito) é a ordem de foco em qualquer largura."""

    def __init__(self, esquerdo: ft.Container, direito: ft.Container, largura=None):
        self.esquerdo, self.direito = esquerdo, direito
        self.controle = ft.Container()
        self.lado_a_lado = True
        self.ajustar(largura)

    def ajustar(self, largura) -> None:
        self.lado_a_lado = not _largura_valida(largura) or largura >= LARGURA_PAR_DE_PAINEIS
        if self.lado_a_lado:
            for p in (self.esquerdo, self.direito):
                p.expand = 1
            self.controle.content = ft.Row([self.esquerdo, self.direito], spacing=tokens.ESPACO_L,
                                           vertical_alignment=ft.CrossAxisAlignment.STRETCH, intrinsic_height=True)
        else:
            for p in (self.esquerdo, self.direito):
                p.expand = False
            self.controle.content = ft.Column([self.esquerdo, self.direito], spacing=tokens.ESPACO_L,
                                              horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


def _valor_confirmado(dd: ft.Dropdown) -> str | None:
    """O ``value`` de um Dropdown editável só vale se o texto exibido ainda é o rótulo da opção escolhida.

    No Flet 1.1.2 o ``value`` não muda quando o operador edita o texto (``on_text_change`` traz só o texto): sem esta conferência,
    uma escolha anterior continuaria valendo para um texto que já é outro. A conferência é feita no momento do uso, por ``text``, e
    não depende da ordem dos eventos nem altera o controle durante a digitação (alterar ``value`` ali faz o cliente apagar o campo
    e perder a primeira letra). O texto nunca é convertido em identificador. ``text`` ausente = valor definido por código.
    """
    if dd.value is None:
        return None
    if dd.text is None:
        return dd.value
    rotulo = next((o.text for o in dd.options if o.key == dd.value), None)
    return dd.value if dd.text == rotulo else None


def _vazio(texto: str) -> ft.Container:
    """Listagem vazia: o convite à primeira ação, em cartão discreto (o mesmo texto de antes)."""
    return cartao_interno(ft.Text(texto, color=tema.SECUNDARIO), borda=ft.Border.all(1, tema.BORDA))


class _SecaoBase:
    def __init__(self, page, repo, *, ao_alterar: Callable[[], None]):
        self.page, self.repo, self.ao_alterar = page, repo, ao_alterar
        self.status = ft.Text(color=tema.SECUNDARIO, visible=False)
        # D5 (UX-14): uma só mensagem, mas ela aparece dentro do painel que a originou (cadastro, gerenciamento ou lista), e só nele.
        self.slots = {nome: ft.Column(spacing=0, visible=False) for nome in ("cadastro", "gerenciar", "lista")}
        self.selecao = ft.Dropdown(label="", options=[], on_select=self.selecionou)
        self.selecionado = ft.Text("Nenhum item selecionado", weight=ft.FontWeight.W_600, color=tema.TEXTO)
        self.novo_nome = ft.TextField(label="Novo nome")
        self.btn_ativar = ft.OutlinedButton("Ativar", on_click=self.ativar, visible=False)
        self.btn_inativar = ft.OutlinedButton("Inativar", on_click=self.inativar, visible=False)
        self.lista = ft.Column(spacing=tokens.ESPACO_S)
        self.itens: tuple = ()
        self.nome_id, self.situacao_id = Intencao(), Intencao()
        self.busca = ft.TextField(label="Buscar", on_change=self.buscou, col={"xs": 12, "md": 6})
        self.btn_novo = ft.Button("Novo", icon=ft.Icons.ADD, on_click=self.novo, style=estilo_primario())
        self.btn_fechar_novo = ft.OutlinedButton("Fechar", on_click=self.fechar_painel, style=estilo_secundario())
        self.btn_fechar_editar = ft.OutlinedButton("Fechar", on_click=self.fechar_painel, style=estilo_secundario())
        self.modo: str | None = None                 # None (só a lista), "novo" ou "editar": um formulário aberto por vez
        self.painel_novo: ft.Container | None = None
        self.painel_editar: ft.Container | None = None
        self.par: ParDePaineis | None = None

    # --- ganchos das subclasses
    def carregar(self) -> None: ...
    def carregar_lista_visual(self) -> None: ...
    def _renomear(self): ...
    def _alterar_situacao(self, ativo: bool): ...

    def _selecao_id(self) -> str | None:
        return self.selecao.value

    def _item_selecionado(self):
        return next((i for i in self.itens if i.id == self._selecao_id()), None)

    def _atualizar_selecao(self) -> None:
        item = self._item_selecionado()
        self.selecionado.value = f"Selecionado: {item.titulo} · {item.situacao}" if item else "Nenhum item selecionado"
        self.btn_ativar.visible = bool(item and not item.ativo)
        self.btn_inativar.visible = bool(item and item.ativo)

    def _mostrar_status(self, onde: str) -> None:
        """Põe a mensagem (o mesmo controle ``status``) no painel ``onde`` e a tira dos outros; sem texto, ela some."""
        self.status.visible = bool(self.status.value)
        for nome, slot in self.slots.items():
            slot.controls = [self.status] if nome == onde else []
            slot.visible = nome == onde and self.status.visible      # slot vazio some: não deixa espaço entre os blocos

    def _depois(self, d: Desfecho, intencao: Intencao, *limpar: ft.TextField, onde: str = "gerenciar") -> None:
        """O sucesso só é mostrado depois da confirmação do serviço; em erro os campos ficam como estavam."""
        _informar(self.status, d)
        self._mostrar_status(onde)
        if d.ok:
            _renovar(intencao)
            for campo in limpar:
                campo.value = ""
            self.carregar()
            self.ao_alterar()
        elif d.recarregar:
            self.carregar()
        self.page.update()

    # --- FIN-02: lista com ações por registro, busca e formulários recolhidos
    def _aplicar_modo(self) -> None:
        if self.painel_novo is not None:
            self.painel_novo.visible = self.modo == "novo"
        if self.painel_editar is not None:
            self.painel_editar.visible = self.modo == "editar"
        if self.par is not None:
            self.par.controle.visible = self.modo is not None

    def _invalidar_lista(self, erro: Desfecho) -> None:
        """A leitura falhou: a lista antiga não pode continuar na tela como se estivesse atualizada. Some tudo o que dependia dela
        (itens, seleção, formulário de edição, a prévia de visão do adaptador); a mensagem fica e uma nova leitura recupera."""
        self.itens = ()
        self.adaptador._visao = None                       # edições e mudanças de situação voltam a pedir a lista
        self.selecao.options = []
        self.selecao.value = None
        self.novo_nome.value = ""
        self.modo = None
        self._aplicar_modo()
        self._atualizar_selecao()
        self.lista.controls = [_vazio("Não foi possível carregar esta lista. Atualize a tela e tente de novo.")]
        self.status.value, self.status.color = MENSAGEM_FALHA_DE_LEITURA, tema.ALERTA       # é leitura: nada foi gravado
        self._mostrar_status("lista")

    def _limpar_status(self) -> None:
        """Abrir ou fechar um formulário encerra a mensagem da ação anterior (ela não vale para o que vem a seguir)."""
        self.status.value = ""
        self._mostrar_status("lista")

    def _filtrar(self, itens) -> list:
        termo = (self.busca.value or "").strip().casefold()
        return [i for i in itens if termo in self._texto_de_busca(i)]

    @staticmethod
    def _texto_de_busca(item) -> str:
        return item.titulo.casefold()

    def _escolher_item(self, item) -> None:
        self.selecao.value = item.id
        self._atualizar_selecao()
        self.carregar_lista_visual()

    def _acoes(self, item, *extras) -> list:
        async def editar(e) -> None:
            self._escolher_item(item)
            self._limpar_status()
            self.novo_nome.value = item.nome
            self.modo = "editar"
            self._aplicar_modo()
            self.page.update()

        async def alternar(e) -> None:
            self._escolher_item(item)
            self._depois(self._alterar_situacao(not item.ativo), self.situacao_id, onde="lista")

        return [ft.OutlinedButton("Editar", icon=ft.Icons.EDIT, on_click=editar, tooltip=f"Editar {item.titulo}",
                                  style=estilo_secundario()),
                ft.OutlinedButton("Reativar" if not item.ativo else "Inativar", on_click=alternar,
                                  icon=ft.Icons.PLAY_CIRCLE if not item.ativo else ft.Icons.PAUSE_CIRCLE,
                                  tooltip=f"{'Reativar' if not item.ativo else 'Inativar'} {item.titulo}",
                                  style=estilo_secundario()), *extras]

    def _linhas(self, detalhe=None, extras=None, vazio: str = "Nenhum registro.") -> list:
        itens = self._filtrar(self.itens)
        if not itens:
            return [_vazio("Nenhum resultado para a busca." if self.itens else vazio)]
        return [linha_cadastro(i.titulo, i.situacao, i.ativo, detalhe=detalhe(i) if detalhe else "",
                               selecionado=i.id == self._selecao_id(),
                               acoes=self._acoes(i, *(extras(i) if extras else ()))) for i in itens]

    async def novo(self, e) -> None:
        self._limpar_status()
        self.modo = "novo"
        self._aplicar_modo()
        self.page.update()

    async def fechar_painel(self, e) -> None:
        self._limpar_status()
        self.modo = None
        self._aplicar_modo()
        self.page.update()

    async def buscou(self, e) -> None:
        self.carregar_lista_visual()
        self.page.update()

    async def selecionou(self, e) -> None:
        self._atualizar_selecao()
        self.carregar_lista_visual()
        self.page.update()

    async def renomear(self, e) -> None:
        self._depois(self._renomear(), self.nome_id, self.novo_nome)

    async def ativar(self, e) -> None:
        self._depois(self._alterar_situacao(True), self.situacao_id)

    async def inativar(self, e) -> None:
        self._depois(self._alterar_situacao(False), self.situacao_id)


class SecaoCatalogo(_SecaoBase):
    """Fornecedores e categorias: o mesmo contrato, só mudam os textos."""

    def __init__(self, page, repo, entidade: str, *, ao_alterar):
        super().__init__(page, repo, ao_alterar=ao_alterar)
        self.entidade = entidade
        self.adaptador = AdaptadorCatalogo(repo, entidade)
        self.plural, self.singular = ("Fornecedores", "fornecedor") if entidade == "fornecedor" else ("Categorias", "categoria")
        self.cadastrados = "cadastrados" if entidade == "fornecedor" else "cadastradas"      # concordância (D5, UX-10)
        self.btn_novo.content = f"Novo {self.singular}"
        self.selecao.label = self.singular.capitalize()
        self.nome = ft.TextField(label=f"Nome do {self.singular}" if entidade == "fornecedor" else "Nome da categoria")
        self.cad_id = Intencao()
        self.btn_cadastrar = ft.Button(f"Cadastrar {self.singular}", on_click=self.cadastrar, style=estilo_primario())
        self.btn_salvar = ft.Button("Salvar novo nome", on_click=self.renomear, style=estilo_primario())

    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            self._invalidar_lista(erro)
            return
        self.itens = lista.itens
        self.selecao.options = [ft.dropdown.Option(key=i.id, text=i.rotulo) for i in lista.itens]
        if self.selecao.value not in {i.id for i in lista.itens}:
            self.selecao.value = None
        self._atualizar_selecao()
        self.carregar_lista_visual()

    def carregar_lista_visual(self) -> None:
        self.lista.controls = self._linhas(vazio=f"Nenhum {self.singular} cadastrado. Use \"{self.btn_novo.content}\" para cadastrar o primeiro.")

    def _renomear(self):
        return self.adaptador.renomear(self.nome_id, self.selecao.value, self.novo_nome.value or "")

    def _alterar_situacao(self, ativo: bool):
        return self.adaptador.alterar_situacao(self.situacao_id, self.selecao.value, ativo)

    async def cadastrar(self, e) -> None:
        self._depois(self.adaptador.cadastrar(self.cad_id, self.nome.value or ""), self.cad_id, self.nome, onde="cadastro")

    def construir(self) -> ft.Column:
        self.carregar()
        explicacao = ("Fornecedores inativos não aparecem para novas obrigações; o histórico continua com o nome."
                      if self.entidade == "fornecedor"
                      else "Categorias inativas não aparecem para novas operações; o histórico continua com o nome.")
        self.painel_novo = painel(f"Cadastrar {self.singular}", [
            self.nome, ft.Row([self.btn_cadastrar, self.btn_fechar_novo], wrap=True, spacing=tokens.ESPACO_S), self.slots["cadastro"]],
            "Informe o nome. Nomes iguais são aceitos e aparecem numerados na lista.")
        self.painel_editar = painel(f"Editar {self.singular}", [
            _campo_largo(self.selecao, COL_INTEIRA), self.selecionado, self.novo_nome,
            ft.Row([self.btn_salvar, self.btn_ativar, self.btn_inativar, self.btn_fechar_editar], wrap=True,
                   spacing=tokens.ESPACO_S), self.slots["gerenciar"]], explicacao)
        self.par = ParDePaineis(self.painel_novo, self.painel_editar, getattr(self.page, "width", None))
        self._aplicar_modo()
        return ft.Column([
            ft.ResponsiveRow([self.busca, ft.Row([self.btn_novo], col={"xs": 12, "md": 6}, alignment=ft.MainAxisAlignment.END)],
                             spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.END),
            self.par.controle,
            painel(f"{self.plural} {self.cadastrados}", [self.slots["lista"], self.lista]),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class SecaoContas(_SecaoBase):
    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_alterar, ao_corrigir_lancamento=None):
        super().__init__(page, repo, ao_alterar=ao_alterar)
        self._hoje = hoje
        self.adaptador = AdaptadorContas(repo, hoje=hoje)
        self.fluxo = FluxoAberturaConta(repo, hoje=hoje)
        self.selecao.label = "Conta"
        self.btn_novo.content = "Nova conta"
        self.nome = ft.TextField(label="Nome da conta", on_change=self.mudou, col=COL_DUAS)
        # editable + enable_filter: o Dropdown comum do Flet não recebe foco por Tab; o editável recebe e filtra ao digitar.
        self.tipo = ft.Dropdown(label="Tipo da conta", options=[ft.dropdown.Option(key="caixa", text="Caixa"),
                                                              ft.dropdown.Option(key="banco", text="Banco")],
                                on_select=self.mudou, on_text_change=self.tipo_texto_mudou, editable=True, enable_filter=True)
        self.selecao.editable, self.selecao.enable_filter = True, True
        self.selecao.on_text_change = self.selecao_texto_mudou
        self.saldo = ft.TextField(label="Saldo inicial (R$)", on_change=self.mudou, col=COL_DUAS)
        self.data = ft.TextField(label="Data de abertura (dd/mm/aaaa)", on_change=self.mudou, col=COL_DUAS)
        self.previa = ft.Text(color=tema.TEXTO)
        self.btn_previa = ft.Button("Ver prévia da abertura", on_click=self.gerar_previa, style=estilo_primario())
        self.btn_confirmar = ft.Button("Confirmar abertura", on_click=self.confirmar, style=estilo_primario(), disabled=True)
        self.btn_salvar = ft.Button("Salvar novo nome", on_click=self.renomear, style=estilo_primario())
        self.fluxo_correcao = FluxoCorrecaoSaldoInicial(repo, hoje=hoje)
        self.saldo_novo = ft.TextField(label="Novo saldo inicial (R$)", on_change=self.correcao_mudou, col=COL_DUAS)
        self.motivo = ft.TextField(label="Motivo da correção", on_change=self.correcao_mudou, col=COL_DUAS)
        self.previa_correcao = ft.Text(color=tema.TEXTO)
        self.chk_negativo = ft.Checkbox(label="Reconheço o risco de saldo negativo", value=False, visible=False,
                                        on_change=self.correcao_reconhecida)
        self.btn_previa_correcao = ft.OutlinedButton("Ver impacto da correção", on_click=self.gerar_previa_correcao,
                                                     style=estilo_secundario())
        self.btn_confirmar_correcao = ft.Button("Confirmar correção do saldo inicial", on_click=self.confirmar_correcao,
                                                style=estilo_primario(), disabled=True)
        self._conta_da_previa: str | None = None
        self.extrato = PainelExtrato(page, repo, hoje=hoje, ao_corrigir=ao_corrigir_lancamento)
        self.btn_extrato = ft.OutlinedButton("Ver extrato", on_click=self.ver_extrato, visible=False)

    def _limpar_previa(self) -> None:
        self.fluxo.invalidar()
        self.previa.value = "Preencha os dados e veja a prévia antes de confirmar."
        self.btn_confirmar.disabled = True

    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            self._invalidar_lista(erro)
            return
        self.itens = lista.itens
        self.selecao.options = [ft.dropdown.Option(key=i.id, text=i.rotulo) for i in lista.itens]
        if self.selecao.value not in {i.id for i in lista.itens}:
            self.selecao.value = None
        elif self.selecao.text is not None:
            # a escolha sobrevive a renomear: o texto exibido acompanha o novo rótulo (senão a escolha deixaria de valer)
            self.selecao.text = next(o.text for o in self.selecao.options if o.key == self.selecao.value)
        if not (self.data.value or "").strip():
            sugerida, erro = ler_seguro(lambda: data_de_abertura_sugerida(self.repo, self._hoje))
            self.data.value = sugerida or ""
        self._atualizar_selecao()
        self.carregar_lista_visual()
        self.extrato.atualizar()

    def _atualizar_selecao(self) -> None:
        super()._atualizar_selecao()
        self.btn_extrato.visible = self._item_selecionado() is not None
        if self.fluxo_correcao.tem_previa and self._selecao_id() != self._conta_da_previa:
            self._limpar_correcao()                        # a prévia era de outra conta: não vale para esta

    def _limpar_correcao(self) -> None:
        self.fluxo_correcao.invalidar()
        self._conta_da_previa = None
        self.previa_correcao.value = "Informe o novo saldo e o motivo e veja o impacto antes de confirmar."
        self.chk_negativo.value, self.chk_negativo.visible = False, False
        self.btn_confirmar_correcao.disabled = True

    @staticmethod
    def _texto_de_busca(item) -> str:
        return f"{item.titulo} {item.tipo}".casefold()

    def _escolher_item(self, item) -> None:
        self.selecao.value = item.id
        if self.selecao.text is not None:
            self.selecao.text = item.rotulo            # o texto exibido acompanha a escolha (ver _valor_confirmado)
        self._atualizar_selecao()
        self.carregar_lista_visual()

    def _extrato_da_linha(self, item) -> list:
        async def abrir(e) -> None:
            self._escolher_item(item)
            await self.ver_extrato(None)
        return [ft.OutlinedButton("Extrato", icon=ft.Icons.RECEIPT_LONG, on_click=abrir, tooltip=f"Ver extrato de {item.titulo}",
                                  style=estilo_secundario())]

    async def ver_extrato(self, e) -> None:
        item = self._item_selecionado()
        if item is None:
            self.page.update()
            return
        self.modo = None                                # o extrato fica no alto: formulários não relacionados se recolhem
        self._aplicar_modo()
        await self.extrato.abrir(item.id)

    def _selecao_id(self) -> str | None:
        return _valor_confirmado(self.selecao)

    def carregar_lista_visual(self) -> None:
        self.lista.controls = self._linhas(
            detalhe=lambda i: f"{i.tipo} · saldo inicial {i.saldo_inicial} · aberta em {i.data_abertura}",
            extras=self._extrato_da_linha, vazio='Nenhuma conta aberta. Use "Nova conta" para abrir a primeira.')

    def _renomear(self):
        return self.adaptador.renomear(self.nome_id, self._selecao_id(), self.novo_nome.value or "")

    def _alterar_situacao(self, ativo: bool):
        return self.adaptador.alterar_situacao(self.situacao_id, self._selecao_id(), ativo)

    async def correcao_mudou(self, e) -> None:
        self._limpar_correcao()
        self.page.update()

    async def correcao_reconhecida(self, e) -> None:
        self.btn_confirmar_correcao.disabled = not self.fluxo_correcao.tem_previa or not self.chk_negativo.value
        self.page.update()

    async def gerar_previa_correcao(self, e) -> None:
        conta_id = self._selecao_id()
        d = self.fluxo_correcao.solicitar_previa(conta_id=conta_id, saldo=self.saldo_novo.value or "",
                                                 motivo=self.motivo.value or "")
        r = self.fluxo_correcao.resumo
        if d.ok and r is not None:
            self.status.value = ""
            self._conta_da_previa = conta_id
            self.previa_correcao.value = r.aviso
            self.chk_negativo.value, self.chk_negativo.visible = False, r.exige_confirmacao
            self.btn_confirmar_correcao.disabled = r.exige_confirmacao        # com saldo negativo, só depois do aceite
        else:
            _informar(self.status, d)
            self._limpar_correcao()
        self._mostrar_status("gerenciar")
        self.page.update()

    async def confirmar_correcao(self, e) -> None:
        d = self.fluxo_correcao.confirmar(confirmou_saldo_negativo=bool(self.chk_negativo.value))
        _informar(self.status, d)
        self._mostrar_status("gerenciar")
        if d.ok:
            self.saldo_novo.value = self.motivo.value = ""
            self._limpar_correcao()
            self.carregar()
            self.ao_alterar()
        elif d.previa_obsoleta:
            self._limpar_correcao()
            self.carregar()
        self.page.update()

    async def mudou(self, e) -> None:
        self._limpar_previa()
        self.page.update()

    async def tipo_texto_mudou(self, e) -> None:
        """Texto do tipo editado: a prévia deixa de valer (o ``value`` do controle não é tocado durante a digitação)."""
        self._limpar_previa()
        self.page.update()

    async def selecao_texto_mudou(self, e) -> None:
        """Texto da conta editado: a seleção mostrada e os botões acompanham a escolha que ainda vale."""
        self._atualizar_selecao()
        self.carregar_lista_visual()
        self.page.update()

    async def gerar_previa(self, e) -> None:
        d = self.fluxo.solicitar_previa(nome=self.nome.value or "", tipo=_valor_confirmado(self.tipo), saldo=self.saldo.value or "",
                                        data=self.data.value or "")
        r = self.fluxo.resumo
        if d.ok and r is not None:
            self.status.value = ""
            self.previa.value = r.aviso
            self.btn_confirmar.disabled = False
        else:
            _informar(self.status, d)
            self._limpar_previa()
        self._mostrar_status("cadastro")
        self.page.update()

    async def confirmar(self, e) -> None:
        d = self.fluxo.confirmar()
        _informar(self.status, d)
        self._mostrar_status("cadastro")
        if d.ok:
            self.nome.value = self.saldo.value = ""
            self.tipo.value = None
            self.tipo.text = ""
            self._limpar_previa()
            self.carregar()
            self.ao_alterar()
        elif d.previa_obsoleta:
            self._limpar_previa()
            self.carregar()
        self.page.update()

    def construir(self) -> ft.Column:
        self._limpar_previa()
        self._limpar_correcao()
        self.carregar()
        # Os dois painéis ficam empilhados (e não lado a lado): o Flutter percorre o foco por posição, e em duas colunas a ordem
        # de Tab alternava entre abrir e gerenciar conta. Empilhados, o foco segue a ordem do formulário, em qualquer largura.
        self.painel_novo = painel("Abrir conta", [
            ft.ResponsiveRow([self.nome, _campo_largo(self.tipo, COL_DUAS), self.saldo, self.data],
                             spacing=12, run_spacing=12),
            ft.Row([self.btn_previa, self.btn_confirmar, self.btn_fechar_novo], wrap=True, spacing=tokens.ESPACO_S), self.previa,
            self.slots["cadastro"]],
            "O saldo inicial entra no saldo da conta. A data de abertura não muda depois; o saldo inicial só pode ser corrigido "
            "pelo painel \"Editar conta\", com motivo e registro.")
        self.painel_editar = painel("Editar conta", [
            _campo_largo(self.selecao, COL_INTEIRA), self.selecionado, self.novo_nome,
            ft.Row([self.btn_salvar, self.btn_ativar, self.btn_inativar, self.btn_extrato, self.btn_fechar_editar], wrap=True,
                   spacing=tokens.ESPACO_S),
            ft.Text("Corrigir saldo inicial", weight=ft.FontWeight.W_600, color=tema.TEXTO),
            ft.ResponsiveRow([self.saldo_novo, self.motivo], spacing=12, run_spacing=12),
            ft.Row([self.btn_previa_correcao, self.btn_confirmar_correcao], wrap=True, spacing=tokens.ESPACO_S),
            self.previa_correcao, self.chk_negativo, self.slots["gerenciar"]],
            "O nome e o saldo inicial podem ser corrigidos; a data de abertura não muda. A correção do saldo inicial pede motivo, "
            "mostra o impacto no saldo e fica registrada. Conta inativa não aparece para novas "
            "entradas e pagamentos; o histórico continua com o nome. \"Ver extrato\" mostra as movimentações e o saldo da conta.")
        self._aplicar_modo()
        return ft.Column([
            ft.ResponsiveRow([self.busca, ft.Row([self.btn_novo], col={"xs": 12, "md": 6}, alignment=ft.MainAxisAlignment.END)],
                             spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.END),
            self.painel_novo,
            self.painel_editar,
            self.extrato.construir(),
            painel("Contas financeiras", [self.slots["lista"], self.lista]),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


NATUREZAS_OPCOES = (("ambos", "Recebe e paga"), ("saida", "Só paga"), ("entrada", "Só recebe"))


class SecaoMeios:
    """Meios de pagamento (FIN-02): lista com Editar e Inativar/Reativar por linha, "Novo meio" e busca. Só o meio comum e sem
    marca de cheque é editável; cheque continua sem fluxo. A natureza só muda enquanto o meio não foi usado."""

    def __init__(self, page, repo, *, ao_alterar: Callable[[], None]):
        self.page, self.ao_alterar = page, ao_alterar
        self.adaptador = AdaptadorMeios(repo)
        self.intencao, self.novo_id, self.nome_id, self.natureza_id, self.situacao_id = (Intencao() for _ in range(5))
        self.status = ft.Text(color=tema.SECUNDARIO, visible=False)
        self.faltam = ft.Text(color=tema.SECUNDARIO)
        self.lista = ft.Column(spacing=tokens.ESPACO_S)
        self.btn = ft.Button("Incluir os meios padrão que faltam", on_click=self.inicializar, style=estilo_primario())
        self.itens: tuple = ()
        self.sel_id: str | None = None
        self.modo: str | None = None
        self.busca = ft.TextField(label="Buscar", on_change=self.buscou, col={"xs": 12, "md": 6})
        self.btn_novo = ft.Button("Novo meio", icon=ft.Icons.ADD, on_click=self.novo, style=estilo_primario())
        self.btn_recarregar = ft.OutlinedButton("Tentar novamente", on_click=self.recarregar, visible=False, style=estilo_secundario())
        self.valido = True                           # False enquanto a última leitura falhou: nenhuma escrita parte da lista
        self.nome = ft.TextField(label="Nome do meio de pagamento")
        self.natureza = ft.Dropdown(label="O que o meio faz", value="ambos", options=[
            ft.dropdown.Option(key=k, text=t) for k, t in NATUREZAS_OPCOES])
        self.btn_cadastrar = ft.Button("Cadastrar meio", on_click=self.cadastrar, style=estilo_primario())
        self.btn_fechar_novo = ft.OutlinedButton("Fechar", on_click=self.fechar_painel, style=estilo_secundario())
        self.selecionado = ft.Text("", weight=ft.FontWeight.W_600, color=tema.TEXTO)
        self.novo_nome = ft.TextField(label="Novo nome")
        self.nova_natureza = ft.Dropdown(label="O que o meio faz", options=[ft.dropdown.Option(key=k, text=t) for k, t in NATUREZAS_OPCOES])
        self.aviso_natureza = ft.Text(color=tema.SECUNDARIO, visible=False)
        self.btn_salvar_nome = ft.Button("Salvar novo nome", on_click=self.renomear, style=estilo_primario())
        self.btn_salvar_natureza = ft.Button("Salvar", on_click=self.alterar_natureza, style=estilo_primario())
        self.btn_fechar_editar = ft.OutlinedButton("Fechar", on_click=self.fechar_painel, style=estilo_secundario())
        self.painel_novo: ft.Container | None = None
        self.painel_editar: ft.Container | None = None

    # ------------------------------------------------------------------ leitura e desenho
    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            self._invalidar(erro)
            return
        self.valido = True
        for b in (self.btn_novo, self.btn_cadastrar, self.btn_salvar_nome):
            b.disabled = False
        self.btn_recarregar.visible = False
        self.itens = lista.itens
        if self.sel_id not in {m.id for m in self.itens}:
            self.sel_id = None
            if self.modo == "editar":
                self.modo = None
        self.btn.disabled = not lista.faltantes
        self.faltam.value = (f"Faltam no catálogo padrão: {', '.join(lista.faltantes)}." if lista.faltantes
                             else "Todos os meios padrão já existem.")
        self._atualizar_edicao()
        self.carregar_lista_visual()
        self._aplicar_modo()

    def _invalidar(self, erro: Desfecho) -> None:
        """Falha de leitura: nada da lista antiga fica na tela nem pode ser usado para escrever; "Tentar novamente" recupera."""
        self.valido = False
        self.itens, self.sel_id, self.modo = (), None, None
        self.adaptador._visao = None
        for campo in (self.nome, self.novo_nome):
            campo.value = ""
        self.nova_natureza.value = None
        self.selecionado.value = "Nenhum meio selecionado"
        self.faltam.value = ""
        for b in (self.btn, self.btn_novo, self.btn_cadastrar, self.btn_salvar_nome, self.btn_salvar_natureza):
            b.disabled = True
        self.btn_recarregar.visible = True
        self.lista.controls = [_vazio("Não foi possível carregar os meios de pagamento. Use \"Tentar novamente\".")]
        self._aplicar_modo()
        self.status.value, self.status.color, self.status.visible = MENSAGEM_FALHA_DE_LEITURA, tema.ALERTA, True

    async def recarregar(self, e) -> None:
        self.carregar()
        self.page.update()

    def _item(self):
        return next((m for m in self.itens if m.id == self.sel_id), None)

    def _atualizar_edicao(self) -> None:
        m = self._item()
        self.selecionado.value = f"Selecionado: {m.nome} · {m.situacao}" if m else "Nenhum meio selecionado"
        self.nova_natureza.value = m.natureza_chave if m else None
        self.nova_natureza.disabled = not (m and m.natureza_editavel)
        self.btn_salvar_natureza.disabled = self.nova_natureza.disabled
        self.aviso_natureza.value = ("" if not m or m.natureza_editavel else
                                     "O meio já foi usado em movimentações: só o nome pode mudar." if m.editavel
                                     else "Este meio não pode ser editado.")
        self.aviso_natureza.visible = bool(self.aviso_natureza.value)

    def _acoes(self, m) -> list:
        async def editar(e) -> None:
            self.sel_id = m.id
            self._limpar_status()
            self.novo_nome.value = m.nome
            self._atualizar_edicao()
            self.modo = "editar"
            self.carregar_lista_visual()
            self._aplicar_modo()
            self.page.update()

        async def alternar(e) -> None:
            self.sel_id = m.id
            d = self.adaptador.alterar_situacao(self.situacao_id, m.id, not m.ativo)
            self._depois(d, self.situacao_id)

        acoes = []
        if m.editavel:
            acoes.append(ft.OutlinedButton("Editar", icon=ft.Icons.EDIT, on_click=editar, tooltip=f"Editar {m.nome}",
                                           style=estilo_secundario()))
        acoes.append(ft.OutlinedButton("Reativar" if not m.ativo else "Inativar", on_click=alternar,
                                       icon=ft.Icons.PLAY_CIRCLE if not m.ativo else ft.Icons.PAUSE_CIRCLE,
                                       tooltip=f"{'Reativar' if not m.ativo else 'Inativar'} {m.nome}", style=estilo_secundario()))
        return acoes

    def carregar_lista_visual(self) -> None:
        termo = (self.busca.value or "").strip().casefold()
        itens = [m for m in self.itens if termo in f"{m.nome} {m.natureza} {m.tipo}".casefold()]
        if not itens:
            self.lista.controls = [_vazio("Nenhum resultado para a busca." if self.itens else "Nenhum meio de pagamento cadastrado.")]
            return
        self.lista.controls = [linha_cadastro(
            m.nome, m.situacao, m.ativo, selecionado=m.id == self.sel_id and self.modo == "editar", acoes=self._acoes(m),
            detalhe=f"{m.natureza} · {m.tipo}" + (f" · {m.observacao}" if m.observacao else "")) for m in itens]

    def _aplicar_modo(self) -> None:
        if self.painel_novo is not None:
            self.painel_novo.visible = self.modo == "novo"
        if self.painel_editar is not None:
            self.painel_editar.visible = self.modo == "editar"

    def _depois(self, d: Desfecho, intencao: Intencao, *limpar: ft.TextField) -> None:
        _informar(self.status, d)
        self.status.visible = bool(self.status.value)
        if d.ok:
            _renovar(intencao)
            for campo in limpar:
                campo.value = ""
            self.carregar()
            self.ao_alterar()
        elif d.recarregar:
            self.carregar()
        self.page.update()

    # ------------------------------------------------------------------ ações
    def _limpar_status(self) -> None:
        self.status.value, self.status.visible = "", False

    async def novo(self, e) -> None:
        if not self.valido:
            return
        self._limpar_status()
        self.modo = "novo"
        self._aplicar_modo()
        self.page.update()

    async def fechar_painel(self, e) -> None:
        self._limpar_status()
        self.modo = None
        self.carregar_lista_visual()
        self._aplicar_modo()
        self.page.update()

    async def buscou(self, e) -> None:
        self.carregar_lista_visual()
        self.page.update()

    async def cadastrar(self, e) -> None:
        if not self.valido:
            return
        self._depois(self.adaptador.cadastrar(self.novo_id, self.nome.value or "", self.natureza.value), self.novo_id, self.nome)

    async def renomear(self, e) -> None:
        if not self.valido:
            return
        self._depois(self.adaptador.renomear(self.nome_id, self.sel_id, self.novo_nome.value or ""), self.nome_id)

    async def alterar_natureza(self, e) -> None:
        if not self.valido:
            return
        self._depois(self.adaptador.alterar_natureza(self.natureza_id, self.sel_id, self.nova_natureza.value), self.natureza_id)

    async def inicializar(self, e) -> None:
        if not self.valido:
            return
        d = self.adaptador.inicializar_padrao(self.intencao)
        _informar(self.status, d)
        self.status.visible = bool(self.status.value)
        if d.ok:
            _renovar(self.intencao)
            self.carregar()
            self.ao_alterar()
        self.page.update()

    def construir(self) -> ft.Column:
        self.carregar()
        self.painel_novo = painel("Cadastrar meio de pagamento", [
            self.nome, _campo_largo(self.natureza, COL_INTEIRA),
            ft.Row([self.btn_cadastrar, self.btn_fechar_novo], wrap=True, spacing=tokens.ESPACO_S)],
            "O meio novo é sempre comum. Nomes repetidos e o nome \"Cheque\" não são aceitos.")
        self.painel_editar = painel("Editar meio de pagamento", [
            self.selecionado, self.novo_nome, ft.Row([self.btn_salvar_nome], wrap=True),
            _campo_largo(self.nova_natureza, COL_INTEIRA), self.aviso_natureza,
            ft.Row([self.btn_salvar_natureza, self.btn_fechar_editar], wrap=True, spacing=tokens.ESPACO_S)],
            "O tipo (comum ou cheque) nunca muda. A natureza só muda enquanto o meio não foi usado em pagamentos nem entradas.")
        self._aplicar_modo()
        return ft.Column([
            ft.ResponsiveRow([self.busca, ft.Row([self.btn_recarregar, self.btn_novo], col={"xs": 12, "md": 6}, alignment=ft.MainAxisAlignment.END,
                                                  wrap=True)],
                             spacing=tokens.ESPACO_M, run_spacing=tokens.ESPACO_S, vertical_alignment=ft.CrossAxisAlignment.END),
            self.status,
            self.painel_novo,
            self.painel_editar,
            painel("Meios cadastrados", [self.lista], "Inativar impede novos lançamentos com o meio; o histórico não muda. "
                                                      "Cheque ainda não tem fluxo nesta versão."),
            painel("Catálogo padrão", [self.faltam, ft.Row([self.btn], wrap=True)],
                   "Inclui só os meios padrão que faltam; os existentes não são alterados nem reclassificados."),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class AreaCadastros:
    """Cinco seções em sub-abas, sem repetir a navegação principal. Funcionários é a tela da C1, sem alteração."""

    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_alterar: Callable[[], None], ao_corrigir_lancamento=None):
        self.page = page
        self.fornecedores = SecaoCatalogo(page, repo, "fornecedor", ao_alterar=ao_alterar)
        self.categorias = SecaoCatalogo(page, repo, "categoria", ao_alterar=ao_alterar)
        self.contas = SecaoContas(page, repo, hoje=hoje, ao_alterar=ao_alterar, ao_corrigir_lancamento=ao_corrigir_lancamento)
        self.meios = SecaoMeios(page, repo, ao_alterar=ao_alterar)
        self.indice = 0
        self.botoes: list[ft.Button] = []
        self.secoes: list[ft.Control] = []

    def carregar(self) -> None:
        for secao in (self.fornecedores, self.categorias, self.contas, self.meios):
            secao.carregar()

    def ajustar_largura(self, largura=None) -> None:
        """Chamado pela estrutura de navegação a cada mudança de largura da janela (D5): reposiciona os pares de painéis."""
        for secao in (self.fornecedores, self.categorias):
            if secao.par is not None:
                secao.par.ajustar(largura if _largura_valida(largura) else getattr(self.page, "width", None))

    def mostrar(self, indice: int) -> None:
        self.indice = indice
        for n, secao in enumerate(self.secoes):
            secao.visible = n == indice
        for n, botao in enumerate(self.botoes):
            marcar_aba(botao, n == indice)

    def _escolher(self, indice: int):
        async def escolher(e):
            self.mostrar(indice)
            if indice > 0:
                (None, self.fornecedores, self.categorias, self.contas, self.meios)[indice].carregar()
            self.page.update()
        return escolher

    def construir(self, conteudo_funcionarios: ft.Control) -> ft.Column:
        self.secoes = [conteudo_funcionarios, self.fornecedores.construir(), self.categorias.construir(),
                       self.contas.construir(), self.meios.construir()]
        self.botoes = [aba(t, self._escolher(i), icone=ICONES_CADASTROS[i]) for i, t in enumerate(SECOES_CADASTROS)]
        self.mostrar(0)
        return ft.Column([
            titulo_pagina("Cadastros"),
            ft.Text("Pessoas, contas e itens usados nos lançamentos.", color=tema.SECUNDARIO),
            ft.Row(self.botoes, wrap=True, spacing=tokens.ESPACO_S, run_spacing=tokens.ESPACO_S),
            *self.secoes,
        ], spacing=tokens.ESPACO_M, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
