"""DEV-01C2: testes dos adaptadores puros de consulta da interface (formatação, textos explícitos, erros e higiene)."""
from dataclasses import replace
from datetime import date
from decimal import Decimal
import pathlib
import re

import pytest

import casa_v2
import casa_v2.interface as pacote_interface
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.dominio import domain as d
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras, CHAVE_TODOS
from casa_v2.interface.formatacao import EntradaInvalida
from casa_v2.interface.mensagens import ler_seguro
from tests.apoio import demo_consultas_financeiras as demo
from tests.apoio import gerador as g
from tests.conftest import op, semear
from tests.test_historia_recuperacao import _marcas

HOJE = date(2026, 10, 13)


@pytest.fixture
def repo_rico(tmp_path):
    r = demo.preparar_repositorio_demo(tmp_path)
    yield r
    r.fechar()


def test_adaptador_posicao_formata_moeda_data_e_situacoes_textuais(repo_rico):
    ad = AdaptadorConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    pos = ad.consultar_posicao()
    assert pos.referencia == "13/10/2026"
    assert pos.saldo_real_consolidado == "R$ 22.230,00"
    assert pos.cheques_a_compensar_total == "R$ 2.600,00"
    assert pos.total_pendencias_fornecedores == "R$ 8.600,00"
    assert pos.disponivel_operacional == "R$ 11.030,00"
    assert not pos.disponivel_negativo and "suficiente" in pos.situacao_disponivel

    caixa, coop = pos.contas
    assert (caixa.saldo_real, caixa.cheques_a_compensar, caixa.saldo_apos_cheques) == (
        "R$ 1.130,00", "R$ 0,00", "R$ 1.130,00"
    )
    assert not caixa.alerta and "Sem cheques pendentes" in caixa.observacao_saldo
    assert (coop.saldo_real, coop.cheques_a_compensar, coop.saldo_apos_cheques) == (
        "R$ 21.100,00", "R$ 2.600,00", "R$ 18.500,00"
    )
    assert not coop.alerta and "pendentes de compensação" in coop.observacao_saldo


def test_adaptador_posicao_sinaliza_saldo_negativo_e_disponivel_negativo_com_texto_explicito(repo):
    led = d.Ledger(
        data_corte=g.CORTE,
        fornecedores=(d.Fornecedor(g.uid("forn0"), "Fornecedor A"),),
        categorias=(d.Categoria(g.uid("cat0"), "Insumos"),),
        contas=(
            d.ContaFinanceira(g.uid("c_neg"), "Conta Descoberta", "banco", Decimal("-50.00"), g.CORTE),
            d.ContaFinanceira(g.uid("c_ch"), "Conta Cheques", "banco", Decimal("100.00"), g.CORTE, ativo=False),
        ),
        meios=(d.MeioPagamento(g.uid("cheque"), "Cheque", "saida", True, "cheque"),),
        obrigacoes=(
            d.Obrigacao(g.uid("ob1"), date(2026, 5, 1), g.uid("forn0"), g.uid("cat0"), "Compra", Decimal("300.00"),
                        date(2026, 5, 20), "30d"),
        ),
        pagamentos=(
            d.Pagamento(g.uid("pg1"), g.uid("ob1"), date(2026, 5, 2), g.uid("c_ch"), g.uid("cheque"),
                        Decimal("250.00"), cheque_numero="12"),
        ),
    )
    semear(repo, led)
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    c_neg, c_ch = pos.contas
    assert c_neg.alerta and "real negativo" in c_neg.observacao_saldo and c_neg.saldo_real == "-R$ 50,00"
    assert c_ch.alerta and "após cheques emitidos" in c_ch.observacao_saldo and c_ch.situacao_cadastro == "Inativa"
    assert c_ch.saldo_apos_cheques == "-R$ 150,00"
    assert pos.disponivel_negativo and "negativo" in pos.situacao_disponivel


def test_adaptador_pendencias_e_janelas_incluindo_acima_de_30_dias(repo_rico):
    ad = AdaptadorConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    visao = ad.consultar_pendencias()
    assert visao.quantidade == 8
    assert visao.total_pendencias_fornecedores == "R$ 8.600,00"
    por_id = {i.obrigacao_id: i for i in visao.itens}

    assert por_id[g.uid("ob_vencida")].janela_rotulo == "Vencida" and por_id[g.uid("ob_vencida")].vencida
    assert por_id[g.uid("ob_hoje")].janela_rotulo == "Vence hoje"
    assert por_id[g.uid("ob_parcial_7d")].janela_rotulo == "Próximos 7 dias"
    assert por_id[g.uid("ob_30d")].janela_rotulo == "Próximos 30 dias"
    assert por_id[g.uid("ob_cheque_pend")].janela_rotulo == "Sem saldo pendente"
    assert por_id[g.uid("ob_cancelada")].detalhe_cancelamento == "Cancelada em 12/09/2026: Serviço não realizado"

    # Em 01/09/2026, uma obrigação que vence em 15/10/2026 (>30d) recebe rótulo explícito "Acima de 30 dias"
    em_setembro = ad.consultar_pendencias(referencia="18/09/2026")
    por_id_set = {i.obrigacao_id: i for i in em_setembro.itens}
    assert por_id_set[g.uid("ob_reaberta")].janela_rotulo == "Acima de 30 dias"


def test_adaptador_historico_e_desambiguacao_de_filtros(repo):
    led = replace(
        g.base(),
        fornecedores=(
            d.Fornecedor(g.uid("f1"), "Laticínio Alfa"),
            d.Fornecedor(g.uid("f2"), "Laticínio Alfa"),
            d.Fornecedor(g.uid("f3"), "Fornecedor Antigo", ativo=False),
        ),
    )
    semear(repo, led)
    svc_f = ServicoFuncionarios(repo)
    svc_f.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    svc_f.cadastrar_funcionario(operation_id=op(2), nome="Ana")

    ad = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
    filtros = ad.carregar_filtros()
    assert [o.rotulo for o in filtros.fornecedores] == [
        "Laticínio Alfa (1)", "Laticínio Alfa (2)", "Fornecedor Antigo · Inativo"
    ]
    assert [o.rotulo for o in filtros.beneficiarios if o.tipo_beneficiario == "funcionario"] == [
        "Funcionário: Ana (1)", "Funcionário: Ana (2)"
    ]
    assert ad.consultar_pendencias(fornecedor_id=CHAVE_TODOS).quantidade == 0
    assert ad.consultar_historico(conta_id=CHAVE_TODOS, beneficiario_id=CHAVE_TODOS).quantidade == 0


def test_adaptador_historico_formata_eventos_de_cheque_estornos_e_beneficiarios(repo_rico):
    ad = AdaptadorConsultasFinanceiras(repo_rico, hoje=lambda: HOJE)
    hist = ad.consultar_historico()
    assert hist.quantidade == 7
    por_id = {i.pagamento_id: i for i in hist.itens}

    ch_pend = por_id[g.uid("pg_ch_emitido")]
    assert ch_pend.pendente_compensacao and not ch_pend.inativo_financeiro
    assert "Cheque nº 000412" in ch_pend.detalhe_eventos and "Bom para 25/10/2026" in ch_pend.detalhe_eventos

    ch_canc = por_id[g.uid("pg_ch_canc")]
    assert ch_canc.inativo_financeiro and "Cancelamento em 23/09/2026 (Folha rasurada antes da entrega)" in ch_canc.detalhe_eventos

    est_forn = por_id[g.uid("pg_forn_est")]
    assert est_forn.inativo_financeiro and est_forn.detalhe_eventos == "Estornado em 21/09/2026: Estorno sintético por erro de código"
    assert "Obrigação " in est_forn.obrigacao_resumo

    de_func = [i for i in hist.itens if i.tipo_beneficiario_codigo == "funcionario"]
    assert all(i.obrigacao_resumo == "Pagamento avulso de funcionário (sem dívida de fornecedor)" for i in de_func)


def test_adaptador_estados_vazios_e_erros_traduzidos_sem_escrever(repo):
    antes = _marcas(repo)
    ad = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE)
    assert ad.consultar_posicao().contas == ()
    assert ad.consultar_pendencias().itens == ()
    assert ad.consultar_historico().itens == ()

    with pytest.raises(EntradaInvalida):
        ad.consultar_posicao(referencia="31/02/2026")

    _, d1 = ler_seguro(lambda: ad.consultar_posicao(referencia="31/12/2025"))
    assert not d1.ok and "data de corte" in d1.mensagem

    _, d2 = ler_seguro(lambda: ad.consultar_pendencias(vencimento_inicio="20/10/2026", vencimento_fim="10/10/2026"))
    assert not d2.ok and "data inicial não pode ser posterior" in d2.mensagem
    assert _marcas(repo) == antes


# Atributo privado da conexão do repositório (``RepositorioSqlite._con``). Fronteira de palavra: ``self._confirmar_*`` não é a conexão.
CONEXAO_PRIVADA = r"\._con\b"


def test_telas_flet_e_interface_pura_respeitam_separacao_arquitetural():
    for arq in pathlib.Path(pacote_interface.__file__).parent.glob("*.py"):
        texto = arq.read_text(encoding="utf-8")
        for proibido in ("sqlite3.connect", ".execute(", "repo.executar", "self.repo", "float(", "import flet", "Decimal("):
            assert proibido not in texto, (arq.name, proibido)
        assert not re.search(CONEXAO_PRIVADA, texto), (arq.name, "._con")

    raiz_pkg = pathlib.Path(casa_v2.__file__).parent
    for nome in ("navegacao.py", "tela_financeiro.py", "tela_funcionarios.py"):
        texto = (raiz_pkg / nome).read_text(encoding="utf-8")
        for proibido in ("sqlite3.connect", ".execute(", "repo.executar", "float(", "Decimal(", "calculations"):
            assert proibido not in texto, (nome, proibido)
        assert not re.search(CONEXAO_PRIVADA, texto), (nome, "._con")
