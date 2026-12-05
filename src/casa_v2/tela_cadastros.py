"""Área Cadastros da M3.3: funcionários (C1, integral), fornecedores, categorias, contas financeiras e meios de pagamento.
Remodelada na D4 (Rural Premium): faixa de sub-abas com ícone, linhas de listagem com selo de situação e formulário de conta em
duas colunas; contratos, campos, validações e ações são os da M3.

Sem SQL, sem cálculo e sem regra de negócio: tudo passa por ``interface/cadastros.py`` e, por ele, pelos serviços da M1, que
recusam de novo o que a tela deixar passar. Os itens são escolhidos pelo ``id`` real (o nome é só rótulo). Depois de uma
alteração bem-sucedida, ``ao_alterar`` faz a aplicação reler as opções dos formulários financeiros. Não há exclusão, cheque nem
criação de meio personalizado.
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
    data_de_abertura_sugerida,
)
from .interface.mensagens import Desfecho, ler_seguro
from .interface.submissao import Intencao, SubmissaoEmAndamento
from .componentes import aba, cartao_interno, linha_cadastro, marcar_aba, titulo_pagina
from .navegacao import estilo_primario, painel
from .tela_extrato import PainelExtrato
from .tela_financeiro import COL_INTEIRA, _campo_largo

SECOES_CADASTROS = ("Funcionários", "Fornecedores", "Categorias", "Contas financeiras", "Meios de pagamento")
ICONES_CADASTROS = (ft.Icons.BADGE, ft.Icons.LOCAL_SHIPPING, ft.Icons.LABEL, ft.Icons.ACCOUNT_BALANCE, ft.Icons.PAYMENTS)
COL_DUAS = {"xs": 12, "md": 6}                      # um campo por linha em largura estreita, dois lado a lado a partir de "md"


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
        self.par: ParDePaineis | None = None
        self.selecao.label = self.singular.capitalize()
        self.nome = ft.TextField(label=f"Nome do {self.singular}" if entidade == "fornecedor" else "Nome da categoria")
        self.cad_id = Intencao()
        self.btn_cadastrar = ft.Button(f"Cadastrar {self.singular}", on_click=self.cadastrar, style=estilo_primario())
        self.btn_salvar = ft.Button("Salvar novo nome", on_click=self.renomear, style=estilo_primario())

    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            _informar(self.status, erro)
            self._mostrar_status("lista")
            return
        self.itens = lista.itens
        self.selecao.options = [ft.dropdown.Option(key=i.id, text=i.rotulo) for i in lista.itens]
        if self.selecao.value not in {i.id for i in lista.itens}:
            self.selecao.value = None
        self._atualizar_selecao()
        self.carregar_lista_visual()

    def carregar_lista_visual(self) -> None:
        self.lista.controls = [linha_cadastro(i.titulo, i.situacao, i.ativo,
                                              selecionado=i.id == self.selecao.value) for i in self.itens] or [
            _vazio(f"Nenhum {self.singular} cadastrado. Cadastre o primeiro acima.")]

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
        self.par = ParDePaineis(
            painel(f"Cadastrar {self.singular}", [self.nome, ft.Row([self.btn_cadastrar], wrap=True), self.slots["cadastro"]],
                   "Informe o nome. Nomes iguais são aceitos e aparecem numerados na lista."),
            painel(f"Gerenciar {self.singular}", [_campo_largo(self.selecao, COL_INTEIRA), self.selecionado, self.novo_nome,
                                                  ft.Row([self.btn_salvar, self.btn_ativar, self.btn_inativar], wrap=True,
                                                         spacing=tokens.ESPACO_S), self.slots["gerenciar"]],
                   explicacao),
            getattr(self.page, "width", None))
        return ft.Column([
            self.par.controle,
            painel(f"{self.plural} {self.cadastrados}", [self.slots["lista"], self.lista]),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class SecaoContas(_SecaoBase):
    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_alterar):
        super().__init__(page, repo, ao_alterar=ao_alterar)
        self._hoje = hoje
        self.adaptador = AdaptadorContas(repo, hoje=hoje)
        self.fluxo = FluxoAberturaConta(repo, hoje=hoje)
        self.selecao.label = "Conta"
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
        self.extrato = PainelExtrato(page, repo, hoje=hoje)
        self.btn_extrato = ft.OutlinedButton("Ver extrato", on_click=self.ver_extrato, visible=False)

    def _limpar_previa(self) -> None:
        self.fluxo.invalidar()
        self.previa.value = "Preencha os dados e veja a prévia antes de confirmar."
        self.btn_confirmar.disabled = True

    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            _informar(self.status, erro)
            self._mostrar_status("lista")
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

    async def ver_extrato(self, e) -> None:
        item = self._item_selecionado()
        if item is None:
            self.page.update()
            return
        await self.extrato.abrir(item.id)

    def _selecao_id(self) -> str | None:
        return _valor_confirmado(self.selecao)

    def carregar_lista_visual(self) -> None:
        self.lista.controls = [linha_cadastro(i.titulo, i.situacao, i.ativo,
                                              detalhe=f"{i.tipo} · saldo inicial {i.saldo_inicial} · aberta em {i.data_abertura}",
                                              selecionado=i.id == self._selecao_id()) for i in self.itens] or [
            _vazio("Nenhuma conta aberta. Abra a primeira acima.")]

    def _renomear(self):
        return self.adaptador.renomear(self.nome_id, self._selecao_id(), self.novo_nome.value or "")

    def _alterar_situacao(self, ativo: bool):
        return self.adaptador.alterar_situacao(self.situacao_id, self._selecao_id(), ativo)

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
        self.carregar()
        # Os dois painéis ficam empilhados (e não lado a lado): o Flutter percorre o foco por posição, e em duas colunas a ordem
        # de Tab alternava entre abrir e gerenciar conta. Empilhados, o foco segue a ordem do formulário, em qualquer largura.
        return ft.Column([
            painel("Abrir conta", [
                ft.ResponsiveRow([self.nome, _campo_largo(self.tipo, COL_DUAS), self.saldo, self.data],
                                 spacing=12, run_spacing=12),
                ft.Row([self.btn_previa, self.btn_confirmar], wrap=True, spacing=tokens.ESPACO_S), self.previa,
                self.slots["cadastro"]],
                "O saldo inicial entra no saldo da conta e, com a data de abertura, não pode ser alterado depois. "
                "Depois disso o saldo só muda por entradas e pagamentos."),
            painel("Gerenciar conta", [_campo_largo(self.selecao, COL_INTEIRA), self.selecionado, self.novo_nome,
                                       ft.Row([self.btn_salvar, self.btn_ativar, self.btn_inativar, self.btn_extrato], wrap=True, spacing=tokens.ESPACO_S),
                                       self.slots["gerenciar"]],
                   "Conta inativa não aparece para novas entradas e pagamentos; o histórico continua com o nome. "
                   "\"Ver extrato\" mostra as movimentações e o saldo da conta escolhida."),
            self.extrato.construir(),
            painel("Contas financeiras", [self.slots["lista"], self.lista]),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class SecaoMeios:
    def __init__(self, page, repo, *, ao_alterar: Callable[[], None]):
        self.page, self.ao_alterar = page, ao_alterar
        self.adaptador = AdaptadorMeios(repo)
        self.intencao = Intencao()
        self.status = ft.Text(color=tema.SECUNDARIO)
        self.faltam = ft.Text(color=tema.SECUNDARIO)
        self.lista = ft.Column(spacing=tokens.ESPACO_S)
        self.btn = ft.Button("Incluir os meios padrão que faltam", on_click=self.inicializar, style=estilo_primario())

    def carregar(self) -> None:
        lista, erro = ler_seguro(self.adaptador.listar)
        if erro:
            _informar(self.status, erro)
            return
        self.lista.controls = [linha_cadastro(m.nome, m.situacao, m.ativo,
                                              detalhe=f"{m.natureza} · {m.tipo}" + (f" · {m.observacao}" if m.observacao else ""))
                               for m in lista.itens] or [_vazio("Nenhum meio de pagamento cadastrado.")]
        self.btn.disabled = not lista.faltantes
        self.faltam.value = (f"Faltam no catálogo padrão: {', '.join(lista.faltantes)}." if lista.faltantes
                             else "Todos os meios padrão já existem.")

    async def inicializar(self, e) -> None:
        d = self.adaptador.inicializar_padrao(self.intencao)
        _informar(self.status, d)
        if d.ok:
            _renovar(self.intencao)
            self.carregar()
            self.ao_alterar()
        self.page.update()

    def construir(self) -> ft.Column:
        self.carregar()
        return ft.Column([
            painel("Meios de pagamento", [self.faltam, ft.Row([self.btn], wrap=True), self.status],
                   "Os meios existentes não são alterados nem reclassificados. Cheque ainda não tem fluxo nesta versão; "
                   "meios personalizados não podem ser criados."),
            painel("Meios cadastrados", [self.lista]),
        ], spacing=tokens.ESPACO_L, scroll=ft.ScrollMode.AUTO, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)


class AreaCadastros:
    """Cinco seções em sub-abas, sem repetir a navegação principal. Funcionários é a tela da C1, sem alteração."""

    def __init__(self, page, repo, *, hoje: Callable[[], date], ao_alterar: Callable[[], None]):
        self.page = page
        self.fornecedores = SecaoCatalogo(page, repo, "fornecedor", ao_alterar=ao_alterar)
        self.categorias = SecaoCatalogo(page, repo, "categoria", ao_alterar=ao_alterar)
        self.contas = SecaoContas(page, repo, hoje=hoje, ao_alterar=ao_alterar)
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
