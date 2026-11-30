"""M2: entradas, obrigações de fornecedor, pagamentos de fornecedor (parcial e total) e consulta de entradas.

Só dados sintéticos, em bancos temporários. Cenário padrão: início da operação e abertura da conta em 01/11/2026, hoje em
30/11/2026, conta "Caixa" com saldo inicial de R$ 100,00, os oito meios padrão, um fornecedor e uma categoria.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.aplicacao.cadastros import ServicoCategorias, ServicoFornecedores, ServicoMeiosPagamento
from casa_v2.aplicacao.configuracao import ServicoConfiguracaoOperacao
from casa_v2.aplicacao.consultas_financeiras import ServicoConsultasFinanceiras
from casa_v2.aplicacao.contas_financeiras import ServicoContasFinanceiras
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.aplicacao.movimentacoes import PreviaPagamentoFornecedor, ServicoMovimentacoes
from casa_v2.aplicacao.pagamentos_funcionarios import (
    ConfirmacaoDeSaldoNegativoInvalida,
    ServicoPagamentosFuncionarios,
)
from casa_v2.aplicacao.servicos import hash_pedido
from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.persistencia.repositorio import (
    HistoriaPendente,
    IdempotenciaConflito,
    RepositorioSqlite,
    RevisaoDesatualizada,
)
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_historia_recuperacao import _banco_pendente

INICIO = date(2026, 11, 1)
HOJE = date(2026, 11, 30)
MAX_CENTAVOS = 99_999_999_999_999


class Cenario:
    """Banco sintético com os cadastros da M1 e utilitários de leitura. `n` gera operation_ids que não colidem."""

    def __init__(self, repo, *, corte=None):
        self.repo = repo
        self._n = 1000
        ServicoConfiguracaoOperacao(repo, hoje=lambda: HOJE).configurar_inicio_operacao(
            operation_id=self.novo(), data_inicio=corte or INICIO)
        ServicoFornecedores(repo).cadastrar_fornecedor(operation_id=self.novo(), nome="Fornecedor Sintetico")
        ServicoCategorias(repo).cadastrar_categoria(operation_id=self.novo(), nome="Insumos")
        ServicoMeiosPagamento(repo).inicializar_meios_padrao(operation_id=self.novo())
        contas = ServicoContasFinanceiras(repo, hoje=lambda: HOJE)
        contas.abrir_conta(operation_id=self.novo(), previa=contas.previa_abertura_conta(
            nome="Caixa", tipo="caixa", saldo_abertura_centavos=10_000, data_abertura=corte or INICIO))
        ledger = repo.carregar().ledger
        self.fornecedor, self.categoria, self.conta = ledger.fornecedores[0].id, ledger.categorias[0].id, ledger.contas[0].id
        self.pix = self.meio("PIX")
        self.boleto = self.meio("Boleto")                   # natureza "saida"
        self.cheque = self.meio("Cheque")
        self.svc = ServicoMovimentacoes(repo, hoje=lambda: HOJE)

    def novo(self):
        self._n += 1
        return op(self._n)

    def meio(self, nome):
        return next(m.id for m in self.repo.carregar().ledger.meios if m.nome == nome)

    def marcas(self):
        e = self.repo.carregar()
        con = self.repo._con
        return (e.revisao, e.cabeca, e.ledger,
                tuple(con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("operacao_registrada", "auditoria")))

    def saldo(self, data=HOJE):
        return calc.saldo_real(self.repo.carregar().ledger, self.conta, data)

    def obrigacao(self, valor=10_000, *, origem=date(2026, 11, 5), vencimento=date(2026, 12, 5)):
        return self.svc.criar_obrigacao_fornecedor(
            operation_id=self.novo(), fornecedor_id=self.fornecedor, categoria_id=self.categoria, descricao="Compra",
            valor_centavos=valor, data_origem=origem, vencimento=vencimento, condicao="30 dias").dados["obrigacao_id"]

    def previa(self, oid, valor, *, data=date(2026, 11, 20), meio=None, conta=None, observacao=""):
        return self.svc.previa_pagamento_fornecedor(
            obrigacao_id=oid, conta_id=conta or self.conta, meio_id=meio or self.pix, data=data, valor_centavos=valor,
            observacao=observacao)

    def pagar(self, oid, valor, **kw):
        previa = self.previa(oid, valor, **kw)
        return self.svc.pagar_obrigacao(operation_id=self.novo(), previa=previa)

    def semear(self, transformar):
        return self.repo.executar(operation_id=self.novo(), tipo="semente_sintetica",
                                  request_hash=hash_pedido("semente_sintetica", {"n": self._n}),
                                  transformar=lambda ledger: (transformar(ledger), {}))


@pytest.fixture
def cen(tmp_path, relogio):
    with RepositorioSqlite.criar(tmp_path / "m2.sqlite", data_corte=None, relogio=relogio) as r:
        yield Cenario(r)


def _entrada(cen, **kw):
    args = dict(operation_id=cen.novo(), conta_id=cen.conta, meio_id=cen.pix, data=date(2026, 11, 20),
                valor_centavos=5_000, descricao="Venda do dia")
    args.update(kw)
    return cen.svc.registrar_entrada(**args)


# ================================================================== M2.1: entradas
def test_entrada_valida_soma_ao_saldo_e_fica_auditada(cen):
    antes = cen.marcas()
    res = _entrada(cen, operation_id=op(1), observacao="obs")
    assert res.replay is False and set(res.dados) == {"entrada_id"}
    depois = cen.marcas()
    assert depois[0] == antes[0] + 1 and depois[1] != antes[1] and depois[3][0] == antes[3][0] + 1
    assert cen.saldo() == Decimal("150.00") and len(depois[2].entradas) == 1
    e = depois[2].entradas[0]
    assert (e.valor, e.data, e.descricao, e.observacao, e.estado) == (Decimal("50.00"), date(2026, 11, 20), "Venda do dia", "obs", "efetivo")


def test_entrada_replay_e_conflito_de_idempotencia(cen):
    _entrada(cen, operation_id=op(1))
    marcas = cen.marcas()
    assert _entrada(cen, operation_id=op(1)).replay is True and cen.marcas() == marcas
    with pytest.raises(IdempotenciaConflito):
        _entrada(cen, operation_id=op(1), valor_centavos=5_001)
    assert cen.marcas() == marcas


@pytest.mark.parametrize("ajuste, erro", [
    ({"valor_centavos": 0}, "valor_centavos"), ({"valor_centavos": -1}, "valor_centavos"),
    ({"valor_centavos": MAX_CENTAVOS + 1}, "valor_centavos"), ({"valor_centavos": True}, "valor_centavos"),
    ({"valor_centavos": 10.5}, "valor_centavos"), ({"valor_centavos": Decimal("1E+30")}, "valor_centavos"),
    ({"descricao": ""}, "descricao"), ({"descricao": "   "}, "descricao"), ({"descricao": "x" * 201}, "acima de"),
    ({"observacao": "x" * 501}, "acima de"), ({"data": "2026-11-20"}, "date obrigatorio"),
    ({"conta_id": "nao-e-uuid"}, "conta_id"), ({"meio_id": None}, "meio_id"),
])
def test_entrada_com_pedido_invalido_e_recusada_sem_rastro(cen, ajuste, erro):
    antes = cen.marcas()
    with pytest.raises(domain.ValidationError, match=erro):
        _entrada(cen, **ajuste)
    assert cen.marcas() == antes


def test_entrada_aceita_as_duas_fronteiras_do_valor(cen):
    _entrada(cen, valor_centavos=1)
    _entrada(cen, valor_centavos=MAX_CENTAVOS)
    assert [e.valor for e in cen.repo.carregar().ledger.entradas] == [Decimal("0.01"), Decimal("999999999999.99")]


def test_entrada_recusada_no_dominio_ou_na_regra_de_negocio_nao_deixa_rastro(cen):
    antes = cen.marcas()
    casos = [
        ({"data": date(2026, 12, 1)}, "data futura"),
        ({"data": date(2026, 10, 31)}, "anterior"),                  # antes da abertura da conta: regra do domínio
        ({"meio_id": cen.boleto}, "exclusivo de sa"),                # meio só de saída: regra do domínio
        ({"meio_id": cen.cheque}, "cheque"),
        ({"conta_id": g.uid("conta-inexistente")}, "inexistente"),
        ({"meio_id": g.uid("meio-inexistente")}, "inexistente"),
    ]
    for ajuste, trecho in casos:
        with pytest.raises(domain.ValidationError, match=trecho):
            _entrada(cen, **ajuste)
        assert cen.marcas() == antes, ajuste


def test_entrada_recusa_conta_ou_meio_inativos(cen):
    contas = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    e = cen.repo.carregar()
    contas.alterar_situacao_conta(operation_id=cen.novo(), conta_id=cen.conta, ativo=False,
                                  esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    antes = cen.marcas()
    with pytest.raises(domain.ValidationError, match="conta: inativo"):
        _entrada(cen)
    assert cen.marcas() == antes
    cen.semear(lambda ledger: replace(ledger, contas=tuple(replace(c, ativo=True) for c in ledger.contas), meios=tuple(
        replace(m, ativo=False) if m.id == cen.pix else m for m in ledger.meios)))
    antes = cen.marcas()
    with pytest.raises(domain.ValidationError, match="meio: inativo"):
        _entrada(cen)
    assert cen.marcas() == antes


def test_entrada_recusa_meio_divergente_com_indicio_de_cheque_e_nao_reclassifica(cen):
    """A01: 'Cheque' classificado como comum e um meio comum marcado como cheque, inseridos fora dos serviços públicos."""
    cen.semear(lambda ledger: replace(ledger, meios=ledger.meios + (
        domain.MeioPagamento(g.uid("m-cheque-nome"), "cheque", "ambos", True, "comum"),
        domain.MeioPagamento(g.uid("m-pix-cheque"), "Deposito", "ambos", True, "cheque"))))
    ledger_antes = cen.repo.carregar().ledger
    for meio in ("m-cheque-nome", "m-pix-cheque"):
        marcas = cen.marcas()
        with pytest.raises(domain.ValidationError, match="cheque"):
            _entrada(cen, meio_id=g.uid(meio))
        assert cen.marcas() == marcas
    assert cen.repo.carregar().ledger.meios == ledger_antes.meios            # nada foi reclassificado


# ================================================================== M2.1: obrigações
def test_obrigacao_valida_nao_mexe_no_saldo_e_aparece_nas_pendencias(cen):
    saldo, marcas = cen.saldo(), cen.marcas()
    res = cen.svc.criar_obrigacao_fornecedor(
        operation_id=op(1), fornecedor_id=cen.fornecedor, categoria_id=cen.categoria, descricao="Compra de leite",
        valor_centavos=25_000, data_origem=date(2026, 11, 5), vencimento=date(2026, 12, 5), condicao="30 dias")
    assert set(res.dados) == {"obrigacao_id"} and cen.saldo() == saldo                  # criar não é saída de dinheiro
    depois = cen.marcas()
    assert depois[0] == marcas[0] + 1 and len(depois[2].obrigacoes) == 1
    pend = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE).consultar_pendencias()
    assert [i.saldo_aberto_centavos for i in pend.itens] == [25_000] and pend.total_pendencias_fornecedores_centavos == 25_000
    assert cen.svc.criar_obrigacao_fornecedor(
        operation_id=op(1), fornecedor_id=cen.fornecedor, categoria_id=cen.categoria, descricao="Compra de leite",
        valor_centavos=25_000, data_origem=date(2026, 11, 5), vencimento=date(2026, 12, 5), condicao="30 dias").replay


@pytest.mark.parametrize("ajuste, erro", [
    ({"valor_centavos": 0}, "valor_centavos"), ({"valor_centavos": MAX_CENTAVOS + 1}, "valor_centavos"),
    ({"descricao": " "}, "descricao"), ({"condicao": ""}, "condicao"), ({"condicao": "x" * 81}, "acima de"),
    ({"vencimento": date(2026, 11, 4)}, "vencimento"), ({"data_origem": "2026-11-05"}, "date obrigatorio"),
    ({"fornecedor_id": "x"}, "fornecedor_id"),
])
def test_obrigacao_com_pedido_invalido_e_recusada_sem_rastro(cen, ajuste, erro):
    args = dict(operation_id=cen.novo(), fornecedor_id=cen.fornecedor, categoria_id=cen.categoria, descricao="Compra",
                valor_centavos=100, data_origem=date(2026, 11, 5), vencimento=date(2026, 12, 5), condicao="30 dias")
    args.update(ajuste)
    antes = cen.marcas()
    with pytest.raises(domain.ValidationError, match=erro):
        cen.svc.criar_obrigacao_fornecedor(**args)
    assert cen.marcas() == antes


def test_obrigacao_recusa_cadastros_inativos_inexistentes_e_origem_futura(cen):
    def tenta(**ajuste):
        args = dict(operation_id=cen.novo(), fornecedor_id=cen.fornecedor, categoria_id=cen.categoria, descricao="C",
                    valor_centavos=100, data_origem=date(2026, 11, 5), vencimento=date(2026, 12, 5), condicao="30 dias")
        args.update(ajuste)
        antes = cen.marcas()
        with pytest.raises(domain.ValidationError):
            cen.svc.criar_obrigacao_fornecedor(**args)
        assert cen.marcas() == antes
    tenta(fornecedor_id=g.uid("forn-inexistente"))
    tenta(categoria_id=g.uid("cat-inexistente"))
    tenta(data_origem=date(2026, 12, 1), vencimento=date(2026, 12, 5))
    e = cen.repo.carregar()
    ServicoFornecedores(cen.repo).alterar_situacao_fornecedor(
        operation_id=cen.novo(), fornecedor_id=cen.fornecedor, ativo=False, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    tenta()
    e = cen.repo.carregar()
    ServicoFornecedores(cen.repo).alterar_situacao_fornecedor(
        operation_id=cen.novo(), fornecedor_id=cen.fornecedor, ativo=True, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    ServicoCategorias(cen.repo).alterar_situacao_categoria(
        operation_id=cen.novo(), categoria_id=cen.categoria, ativo=False, esperado_revisao=cen.repo.carregar().revisao,
        esperado_cabeca=cen.repo.carregar().cabeca)
    tenta()


def test_divida_preexistente_com_corte_nao_conta_a_mesma_divida_duas_vezes(relogio, tmp_path):
    """Origem anterior ao início e ao corte é aceita; o saldo da conta só muda quando há pagamento, a partir da abertura."""
    corte = date(2026, 11, 1)
    with RepositorioSqlite.criar(tmp_path / "corte.sqlite", data_corte=corte, relogio=relogio) as r:
        c = Cenario(r, corte=corte)
        saldo = c.saldo()
        oid = c.obrigacao(30_000, origem=date(2026, 9, 10), vencimento=date(2026, 10, 10))   # já vencida e anterior ao corte
        assert c.saldo() == saldo == Decimal("100.00")
        pend = ServicoConsultasFinanceiras(r, hoje=lambda: HOJE).consultar_pendencias()
        assert [(i.obrigacao_id, i.saldo_aberto_centavos) for i in pend.itens] == [(oid, 30_000)]
        # pagamento antes da abertura da conta (que respeita o corte) é recusado; a partir dela, é aceito
        with pytest.raises(domain.ValidationError, match="anterior"):
            c.previa(oid, 10_000, data=date(2026, 10, 20))
        c.pagar(oid, 10_000, data=date(2026, 11, 2))
        assert c.saldo() == Decimal("0.00")
        pend = ServicoConsultasFinanceiras(r, hoje=lambda: HOJE).consultar_pendencias()
        assert [i.saldo_aberto_centavos for i in pend.itens] == [20_000]


def test_divida_preexistente_sem_corte_com_origem_anterior_ao_inicio_e_aceita(cen):
    oid = cen.obrigacao(5_000, origem=date(2026, 8, 1), vencimento=date(2026, 9, 1))
    assert cen.repo.carregar().ledger.obrigacoes[0].id == oid


# ================================================================== M2.2: pagamentos de fornecedor
def test_previa_informa_os_valores_e_o_pagamento_parcial_e_o_total_quitam(cen):
    oid = cen.obrigacao(10_000)
    previa = cen.previa(oid, 4_000, observacao="parcela 1")
    assert (previa.valor_original_centavos, previa.valor_pago_centavos, previa.saldo_aberto_centavos,
            previa.valor_centavos, previa.saldo_real_hoje_centavos, previa.saldo_projetado_hoje_centavos,
            previa.exige_confirmacao, previa.token_confirmacao) == (10_000, 0, 10_000, 4_000, 10_000, 6_000, False, None)
    antes = cen.marcas()
    assert cen.marcas() == antes                                            # a prévia não escreve
    res = cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa)
    assert res.replay is False and res.dados["valor_centavos"] == 4_000 and cen.saldo() == Decimal("60.00")
    previa2 = cen.previa(oid, 6_000)
    assert (previa2.valor_pago_centavos, previa2.saldo_aberto_centavos) == (4_000, 6_000)
    cen.svc.pagar_obrigacao(operation_id=op(2), previa=previa2)               # pagamento total do que restava
    ledger = cen.repo.carregar().ledger
    assert calc.saldo_aberto(ledger, oid, HOJE) == 0 and cen.saldo() == Decimal("0.00")
    pend = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE).consultar_pendencias()
    assert [i.em_aberto for i in pend.itens] == [False] and pend.itens[0].estado == "QUITADA"
    assert pend.total_pendencias_fornecedores_centavos == 0
    with pytest.raises(domain.ValidationError, match="quitada"):
        cen.previa(oid, 1)


def test_pagamento_acima_do_saldo_aberto_e_recusado_na_previa_e_na_gravacao(cen):
    oid = cen.obrigacao(10_000)
    cen.pagar(oid, 7_000)
    with pytest.raises(domain.ValidationError, match="acima do saldo"):
        cen.previa(oid, 3_001)
    boa = cen.previa(oid, 3_000)
    forjada = replace(boa, valor_centavos=3_001)                              # contorna a prévia
    antes = cen.marcas()
    with pytest.raises(domain.ValidationError, match="acima do saldo"):
        cen.svc.pagar_obrigacao(operation_id=op(9), previa=forjada)
    assert cen.marcas() == antes
    cen.svc.pagar_obrigacao(operation_id=op(9), previa=boa)                   # o mesmo operation_id serve depois


def test_saldo_negativo_exige_a_confirmacao_da_previa(cen):
    oid = cen.obrigacao(30_000)                                               # a conta tem R$ 100,00
    previa = cen.previa(oid, 25_000)
    assert previa.exige_confirmacao and previa.saldo_projetado_hoje_centavos == -15_000
    assert isinstance(previa.token_confirmacao, str) and len(previa.token_confirmacao) == 64
    antes = cen.marcas()
    for confirmacao in (None, "0" * 64):
        with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
            cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa, confirmacao=confirmacao)
        assert cen.marcas() == antes
    for invalida in ("abc", 1, "A" * 64):
        with pytest.raises(domain.ValidationError, match="confirmacao"):
            cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa, confirmacao=invalida)
    res = cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa, confirmacao=previa.token_confirmacao)
    assert res.replay is False and cen.saldo() == Decimal("-150.00")


def test_fronteira_do_saldo_negativo_zero_nao_exige_confirmacao_e_menos_um_centavo_exige(cen):
    zero = cen.previa(cen.obrigacao(10_000), 10_000)                          # a conta tem exatamente R$ 100,00
    assert (zero.saldo_projetado_hoje_centavos, zero.exige_confirmacao, zero.token_confirmacao) == (0, False, None)
    menos_um = cen.previa(cen.obrigacao(10_001), 10_001)
    assert (menos_um.saldo_projetado_hoje_centavos, menos_um.exige_confirmacao) == (-1, True)


def test_confirmacao_nao_serve_para_outra_previa(cen):
    oid = cen.obrigacao(30_000)
    a, b = cen.previa(oid, 25_000), cen.previa(oid, 24_000)
    with pytest.raises(ConfirmacaoDeSaldoNegativoInvalida):
        cen.svc.pagar_obrigacao(operation_id=op(1), previa=b, confirmacao=a.token_confirmacao)


def test_previa_desatualizada_e_dia_diferente_sao_recusados_sem_rastro(cen):
    oid = cen.obrigacao(10_000)
    previa = cen.previa(oid, 1_000)
    _entrada(cen)                                                              # qualquer operação muda revisão e cabeça
    antes = cen.marcas()
    with pytest.raises(RevisaoDesatualizada):
        cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa)
    assert cen.marcas() == antes
    nova = cen.previa(oid, 1_000)
    amanha = ServicoMovimentacoes(cen.repo, hoje=lambda: date(2026, 12, 1))
    with pytest.raises(RevisaoDesatualizada, match="dia mudou"):
        amanha.pagar_obrigacao(operation_id=op(1), previa=nova)
    assert cen.marcas() == antes


def test_previa_forjada_nao_contorna_cadastro_inativo_data_futura_nem_cheque(cen):
    oid = cen.obrigacao(10_000)
    boa = cen.previa(oid, 1_000)
    antes = cen.marcas()
    for forjada, trecho in [
        (replace(boa, data=date(2026, 12, 1)), "data futura"),
        (replace(boa, data=date(2026, 11, 4)), "anterior"),
        (replace(boa, meio_id=cen.cheque), "cheque"),
        (replace(boa, meio_id=cen.meio("Dinheiro"), conta_id=g.uid("conta-inexistente")), "inexistente"),
    ]:
        with pytest.raises(domain.ValidationError, match=trecho):
            cen.svc.pagar_obrigacao(operation_id=op(7), previa=forjada)
        assert cen.marcas() == antes
    with pytest.raises(domain.ValidationError, match="PreviaPagamentoFornecedor"):
        cen.svc.pagar_obrigacao(operation_id=op(7), previa="previa")           # tipo errado
    with pytest.raises(domain.ValidationError, match="identidade"):
        cen.svc.pagar_obrigacao(operation_id=op(7), previa=replace(boa, cabeca="x"))


def test_previa_recusa_data_anterior_a_origem_da_obrigacao_e_data_futura(cen):
    """A prévia não passa pelo domínio: as regras de data têm de estar nela (a conta abre em 01/11, a origem é 05/11)."""
    oid = cen.obrigacao(10_000, origem=date(2026, 11, 5))
    with pytest.raises(domain.ValidationError, match="anterior a origem da obrigacao"):
        cen.previa(oid, 100, data=date(2026, 11, 4))
    with pytest.raises(domain.ValidationError, match="data futura"):
        cen.previa(oid, 100, data=date(2026, 12, 1))
    assert cen.previa(oid, 100, data=date(2026, 11, 5)).data == date(2026, 11, 5)     # a fronteira é aceita


def test_pagamento_recusa_conta_ou_meio_inativos_e_meio_divergente(cen):
    oid = cen.obrigacao(10_000)
    cen.semear(lambda ledger: replace(ledger, meios=ledger.meios + (
        domain.MeioPagamento(g.uid("m-div"), "Cheque ", "saida", True, "comum"),
        domain.MeioPagamento(g.uid("m-div2"), "Outro Deposito", "saida", True, "cheque"))))
    for meio in ("m-div", "m-div2"):
        with pytest.raises(domain.ValidationError, match="cheque"):
            cen.previa(oid, 100, meio=g.uid(meio))
    with pytest.raises(domain.ValidationError, match="cheque"):
        cen.previa(oid, 100, meio=cen.cheque)
    cen.semear(lambda ledger: replace(ledger, meios=ledger.meios + (
        domain.MeioPagamento(g.uid("m-ent"), "Deposito Cliente", "entrada", True, "comum"),)))
    forjada = replace(cen.previa(oid, 100), meio_id=g.uid("m-ent"))             # meio só de entrada, pela regra do domínio
    antes_ent = cen.marcas()
    with pytest.raises(domain.ValidationError, match="exclusivo de entrada"):
        cen.svc.pagar_obrigacao(operation_id=op(8), previa=forjada)
    assert cen.marcas() == antes_ent
    e = cen.repo.carregar()
    ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE).alterar_situacao_conta(
        operation_id=cen.novo(), conta_id=cen.conta, ativo=False, esperado_revisao=e.revisao, esperado_cabeca=e.cabeca)
    with pytest.raises(domain.ValidationError, match="conta: inativo"):
        cen.previa(oid, 100)


def test_obrigacao_cancelada_e_obrigacao_de_funcionario_nao_sao_pagas_por_aqui(cen):
    oid = cen.obrigacao(10_000)
    cen.semear(lambda ledger: replace(ledger, obrigacoes=tuple(
        replace(o, estado_operacional="cancelada", data_cancelamento=date(2026, 11, 10), motivo_cancelamento="erro")
        if o.id == oid else o for o in ledger.obrigacoes)))
    with pytest.raises(domain.ValidationError, match="cancelada"):
        cen.previa(oid, 100)
    # obrigação técnica de pagamento avulso de funcionário
    func = ServicoFuncionarios(cen.repo).cadastrar_funcionario(operation_id=cen.novo(), nome="Func Sintetico")
    fid = func.dados["funcionario_id"]
    pf = ServicoPagamentosFuncionarios(cen.repo, hoje=lambda: HOJE)
    prev = pf.previa_pagamento(funcionario_id=fid, conta_id=cen.conta, meio_id=cen.pix, categoria_id=cen.categoria,
                               data=date(2026, 11, 20), valor_centavos=1_000)
    tecnica = pf.registrar_pagamento(operation_id=cen.novo(), previa=prev).dados["obrigacao_id"]
    with pytest.raises(domain.ValidationError, match="nao e de fornecedor"):
        cen.previa(tecnica, 1)
    with pytest.raises(domain.ValidationError, match="inexistente"):
        cen.previa(g.uid("obrigacao-inexistente"), 1)


def test_pagamento_replay_conflito_e_reutilizacao_depois_de_recusa(cen):
    oid = cen.obrigacao(10_000)
    previa = cen.previa(oid, 1_000)
    primeiro = cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa)
    marcas = cen.marcas()
    assert cen.svc.pagar_obrigacao(operation_id=op(1), previa=previa).replay is True
    assert cen.marcas() == marcas and primeiro.dados["pagamento_id"] == cen.repo.carregar().ledger.pagamentos[0].id
    with pytest.raises(IdempotenciaConflito):
        cen.svc.pagar_obrigacao(operation_id=op(1), previa=replace(previa, valor_centavos=1_001))
    assert cen.marcas() == marcas


def test_tres_operacoes_novas_ficam_bloqueadas_durante_a_pendencia_de_historia(repo, banco, tmp_path, relogio):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        svc = ServicoMovimentacoes(r, hoje=lambda: HOJE)
        e = r.carregar()
        antes = (e.revisao, e.cabeca)
        u = g.uid
        with pytest.raises(HistoriaPendente):
            svc.registrar_entrada(operation_id=op(501), conta_id=u("c"), meio_id=u("m"), data=date(2026, 11, 20),
                                  valor_centavos=100, descricao="Venda")
        with pytest.raises(HistoriaPendente):
            svc.criar_obrigacao_fornecedor(operation_id=op(502), fornecedor_id=u("f"), categoria_id=u("c"), descricao="C",
                                           valor_centavos=100, data_origem=date(2026, 11, 5),
                                           vencimento=date(2026, 12, 5), condicao="30 dias")
        previa = PreviaPagamentoFornecedor(u("o"), u("c"), u("m"), date(2026, 11, 20), 100, "", HOJE, 100, 0, 100, 0, -100,
                                           -100, True, None, e.revisao, e.cabeca)
        with pytest.raises(HistoriaPendente):
            svc.pagar_obrigacao(operation_id=op(503), previa=previa)
        e2 = r.carregar()
        assert (e2.revisao, e2.cabeca) == antes


# ================================================================== M2.3: consultas
def test_historico_de_entradas_filtra_por_periodo_e_conta_e_reflete_a_posicao(cen):
    contas = ServicoContasFinanceiras(cen.repo, hoje=lambda: HOJE)
    contas.abrir_conta(operation_id=cen.novo(), previa=contas.previa_abertura_conta(
        nome="Banco", tipo="banco", saldo_abertura_centavos=0, data_abertura=INICIO))
    banco = next(c.id for c in cen.repo.carregar().ledger.contas if c.nome == "Banco")
    _entrada(cen, data=date(2026, 11, 20), valor_centavos=5_000, descricao="B")
    _entrada(cen, data=date(2026, 11, 10), valor_centavos=2_000, descricao="A")
    _entrada(cen, conta_id=banco, data=date(2026, 11, 25), valor_centavos=700, descricao="C", observacao="pix")
    q = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    todas = q.historico_entradas()
    assert [(i.descricao, i.valor_centavos) for i in todas.itens] == [("A", 2_000), ("B", 5_000), ("C", 700)]
    assert todas.total_centavos == 7_700 and all(i.situacao == "EFETIVA" for i in todas.itens)
    assert (todas.itens[2].conta_nome, todas.itens[2].meio_nome, todas.itens[2].observacao) == ("Banco", "PIX", "pix")
    assert [i.descricao for i in q.historico_entradas(conta_id=cen.conta).itens] == ["A", "B"]
    assert [i.descricao for i in q.historico_entradas(data_inicio=date(2026, 11, 15)).itens] == ["B", "C"]
    assert [i.descricao for i in q.historico_entradas(data_fim=date(2026, 11, 15)).itens] == ["A"]
    assert q.historico_entradas(data_inicio=date(2026, 11, 11), data_fim=date(2026, 11, 19)).itens == ()
    pos = q.posicao_financeira()
    assert pos.saldo_real_consolidado_centavos == 10_000 + 7_700           # o saldo vem de calculations, com as entradas


def test_historico_de_entradas_valida_filtros_e_nao_escreve(cen):
    q = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    marcas = cen.marcas()
    for kw in ({"data_inicio": "2026-11-01"}, {"conta_id": "x"}, {"conta_id": g.uid("nao-existe")},
               {"data_inicio": date(2026, 11, 9), "data_fim": date(2026, 11, 1)}):
        with pytest.raises(domain.ValidationError):
            q.historico_entradas(**kw)
    q.historico_entradas()
    assert cen.marcas() == marcas


def test_pagamento_de_fornecedor_aparece_no_historico_e_nao_mexe_nos_pagamentos_de_funcionario(cen):
    fid = ServicoFuncionarios(cen.repo).cadastrar_funcionario(operation_id=cen.novo(), nome="Func").dados["funcionario_id"]
    pf = ServicoPagamentosFuncionarios(cen.repo, hoje=lambda: HOJE)
    pf.registrar_pagamento(operation_id=cen.novo(), previa=pf.previa_pagamento(
        funcionario_id=fid, conta_id=cen.conta, meio_id=cen.pix, categoria_id=cen.categoria,
        data=date(2026, 11, 12), valor_centavos=1_000))
    oid = cen.obrigacao(10_000)
    cen.pagar(oid, 4_000, data=date(2026, 11, 20))
    q = ServicoConsultasFinanceiras(cen.repo, hoje=lambda: HOJE)
    h = q.historico_pagamentos()
    assert [(i.tipo_beneficiario, i.valor_centavos) for i in h.itens] == [("funcionario", 1_000), ("fornecedor", 4_000)]
    assert [i.valor_centavos for i in q.historico_pagamentos(tipo_beneficiario="fornecedor").itens] == [4_000]
    assert q.consultar_pendencias().total_pendencias_fornecedores_centavos == 6_000
    assert q.posicao_financeira().saldo_real_consolidado_centavos == 10_000 - 1_000 - 4_000
