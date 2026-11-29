"""DEV-01C1: formatação, conversão, tradução de erros e controle de submissão (camada sem Flet). Só dados sintéticos."""
import sqlite3
import threading
from datetime import date, datetime

import pytest

from casa_v2.aplicacao.pagamentos_funcionarios import MAX_CENTAVOS, ConfirmacaoDeSaldoNegativoInvalida
from casa_v2.dominio import domain
from casa_v2.interface.formatacao import (
    EntradaInvalida, converter_data, converter_reais, formatar_data, formatar_reais,
)
from casa_v2.interface.mensagens import Desfecho, desfecho_de_erro, ler_seguro, traduzir
from casa_v2.interface.submissao import Intencao, SubmissaoEmAndamento, rodar
from casa_v2.persistencia import repositorio as rp


# ------------------------------------------------------------------ dinheiro
@pytest.mark.parametrize("centavos,texto", [
    (0, "R$ 0,00"), (5, "R$ 0,05"), (99, "R$ 0,99"), (100, "R$ 1,00"), (123456, "R$ 1.234,56"),
    (100_000_000, "R$ 1.000.000,00"), (-5000, "-R$ 50,00"), (-1, "-R$ 0,01"),
    (MAX_CENTAVOS, "R$ 999.999.999.999,99")])
def test_formatar_reais(centavos, texto):
    assert formatar_reais(centavos) == texto


@pytest.mark.parametrize("ruim", [True, False, 1.5, "100", None, 1e2])
def test_formatar_reais_recusa_o_que_nao_e_inteiro(ruim):
    with pytest.raises(TypeError):
        formatar_reais(ruim)


@pytest.mark.parametrize("texto,centavos", [
    ("0", 0), ("0,05", 5), ("1.234,56", 123456), ("R$ 10", 1000), ("R$10,5", 1050), (" 7,00 ", 700),
    ("007", 700), ("1000", 100_000), ("1.000", 100_000), ("999999999999,99", MAX_CENTAVOS),
    ("R$ 1.000.000,00", 100_000_000)])
def test_converter_reais_aceita_o_formato_brasileiro(texto, centavos):
    r = converter_reais(texto)
    assert r == centavos and type(r) is int


@pytest.mark.parametrize("ruim", [
    "", "   ", None, 10, 1.5, "-5", "+5", "1.23", "1,234", "1,2,3", "1e3", "abc", "10.5", "1.2345,00", "R$", ",50",
    "1.000,5.0", "١٢٣", "1 000", "1000000000000,00", "R$ -5", "10,", "NaN", "0x10", "1_000"])
def test_converter_reais_recusa_o_invalido_ou_ambiguo(ruim):
    with pytest.raises(EntradaInvalida):
        converter_reais(ruim)


def test_ida_e_volta_do_dinheiro_e_sem_float():
    for centavos in (0, 1, 99, 100, 101, 123456, 99_999_999, MAX_CENTAVOS):
        assert converter_reais(formatar_reais(centavos)) == centavos


def test_mensagem_de_entrada_invalida_nao_repete_o_texto_digitado():
    for texto in ("SEGREDO-1,2,3", "x" * 300):
        with pytest.raises(EntradaInvalida) as exc:
            converter_reais(texto)
        assert "SEGREDO" not in str(exc.value) and "xxx" not in str(exc.value)


# ------------------------------------------------------------------ datas
def test_formatar_e_converter_data():
    assert formatar_data(date(2026, 6, 1)) == "01/06/2026"
    assert converter_data("01/06/2026") == date(2026, 6, 1) == converter_data(" 01/06/2026 ")
    assert converter_data(formatar_data(date(2028, 2, 29))) == date(2028, 2, 29)


@pytest.mark.parametrize("ruim", [
    "", " ", None, 20260601, "1/6/2026", "01/06/26", "2026-06-01", "31/02/2026", "29/02/2027", "00/01/2026", "01/13/2026",
    "01/00/2026", "٠١/٠٦/٢٠٢٦", "01-06-2026", "01/06/2026 10:00", "01/06/0000"])
def test_converter_data_recusa_o_invalido(ruim):
    with pytest.raises(EntradaInvalida):
        converter_data(ruim)


@pytest.mark.parametrize("ruim", [datetime(2026, 6, 1), "01/06/2026", None])
def test_formatar_data_recusa_o_que_nao_e_date(ruim):
    with pytest.raises(TypeError):
        formatar_data(ruim)


# ------------------------------------------------------------------ tradução de erros
def test_cada_excecao_de_servico_vira_uma_mensagem_fixa_sem_o_texto_tecnico():
    casos = [
        (ConfirmacaoDeSaldoNegativoInvalida("segredo-A"), "confirmação do saldo negativo", True, True),
        (rp.RevisaoDesatualizada("segredo-B"), "mudaram", True, True),
        (rp.IdempotenciaConflito("segredo-C"), "dados diferentes", True, True),
        (rp.OperacaoDescartada("segredo-D"), "restaurado", True, True),
        (rp.HistoriaPendente("segredo-E"), "bloqueadas", True, False),
        (rp.CadeiaInvalida("segredo-F"), "não está em um estado confiável", True, False),
        (rp.RollbackSuspeito("segredo-G"), "não está em um estado confiável", True, False),
        (rp.EsquemaInvalido("segredo-H"), "não está em um estado confiável", True, False),
    ]
    for exc, trecho, definitivo, _ in casos:
        t = traduzir(exc)
        assert trecho in t.mensagem and t.definitivo is definitivo
        assert "segredo" not in t.mensagem
    assert traduzir(rp.RevisaoDesatualizada("x")).previa_obsoleta and traduzir(rp.RevisaoDesatualizada("x")).recarregar


@pytest.mark.parametrize("tecnica,esperado", [
    ("estorno funcionario: data futura (E1)", "estorno não pode ser futura"),
    ("estorno funcionario: anterior a data do pagamento (E4)", "não pode ser anterior à data do pagamento"),
    ("estorno funcionario: pagamento ja estornado (E2)", "já foi estornado"),
    ("estorno funcionario: pagamento nao pertence a este funcionario", "não pertence ao funcionário"),
    ("estorno funcionario: pagamento inexistente", "Pagamento não encontrado"),
    ("motivo: obrigatorio (E3)", "motivo do estorno"),
    ("pagamento funcionario: data futura", "pagamento não pode ser futura"),
    ("pagamento funcionario: anterior a abertura da conta", "anterior à abertura da conta"),
    ("pagamento funcionario: funcionario, conta, meio ou categoria inativo", "inativo"),
    ("pagamento funcionario: cheque proibido", "cheque"),
    ("pagamento funcionario: meio exclusivo de entrada", "só vale para entradas"),
    ("pagamento funcionario: funcionario, conta, meio ou categoria inexistente", "Cadastro não encontrado"),
    ("valor_centavos: inteiro positivo, em centavos, dentro do limite", "Valor inválido"),
    ("observacao: texto de ate 500 caracteres", "Observação inválida"),
    ("funcionario: situacao ja e a solicitada", "já está nessa situação"),
    ("funcionario.nome: obrigatório", "Nome inválido"),
    ("alguma coisa nova e desconhecida", "Os dados informados não puderam ser aceitos")])
def test_validation_error_conhecido_vira_mensagem_clara_e_o_desconhecido_vira_a_generica(tecnica, esperado):
    t = traduzir(domain.ValidationError(tecnica))
    assert esperado in t.mensagem and t.definitivo is True
    assert tecnica not in t.mensagem


def test_historico_desatualizado_pede_recarregar():
    for tecnica in ("estorno funcionario: pagamento ja estornado (E2)", "estorno funcionario: pagamento inexistente",
                    "estorno funcionario: pagamento nao pertence a este funcionario"):
        assert traduzir(domain.ValidationError(tecnica)).recarregar is True
    assert traduzir(domain.ValidationError("estorno funcionario: data futura (E1)")).recarregar is False


def test_falha_de_banco_ou_erro_inesperado_e_incerta_e_nao_mostra_o_erro():
    for exc in (sqlite3.OperationalError("database is locked segredo"), OSError("disco segredo"),
                rp.RepositorioError("segredo"), RuntimeError("segredo"), KeyError("segredo")):
        t = traduzir(exc)
        assert t.definitivo is False and t.recarregar and "segredo" not in t.mensagem
        assert "Traceback" not in t.mensagem and "Error" not in t.mensagem


def test_entrada_invalida_e_definitiva_e_ler_seguro_nao_propaga():
    assert traduzir(EntradaInvalida("Informe o valor.")).mensagem == "Informe o valor."

    def quebra():
        raise sqlite3.DatabaseError("segredo")
    valor, d = ler_seguro(quebra)
    assert valor is None and isinstance(d, Desfecho) and not d.ok and "segredo" not in d.mensagem
    assert ler_seguro(lambda: 7) == (7, None)
    assert desfecho_de_erro(RuntimeError("x")).nivel == "erro"


# ------------------------------------------------------------------ controle de submissão
class _R:
    def __init__(self, replay=False):
        self.replay, self.dados = replay, {"k": 1}


def _ids():
    n = iter(range(1, 100))
    return lambda: f"id-{next(n)}"


def test_o_operation_id_e_estavel_na_intencao_e_novo_depois_de_nova():
    i = Intencao(_ids())
    assert i.operation_id == i.operation_id == "id-1"
    i.nova()
    assert i.operation_id == "id-2" and not i.concluida


def test_sucesso_mantem_o_id_e_marca_concluida():
    i = Intencao(_ids())
    assert i.executar(lambda op: op) == "id-1" and i.concluida
    assert i.executar(lambda op: op) == "id-1"                       # repetir usa o mesmo id: replay no servico


def test_recusa_definitiva_troca_o_id_e_falha_incerta_mantem():
    i = Intencao(_ids())
    primeiro = i.operation_id
    with pytest.raises(domain.ValidationError):
        i.executar(lambda op: (_ for _ in ()).throw(domain.ValidationError("x")))
    assert i.operation_id != primeiro                                 # certamente nao gravada: outro id
    mantido = i.operation_id
    for exc in (sqlite3.OperationalError("x"), OSError("x"), RuntimeError("x")):
        with pytest.raises(type(exc)):
            i.executar(lambda op, e=exc: (_ for _ in ()).throw(e))
        assert i.operation_id == mantido                              # incerta: repetir com o mesmo id
    assert not i.concluida


def test_clique_repetido_durante_o_envio_e_ignorado_sem_enfileirar():
    i = Intencao(_ids())
    chamadas, internos = [], []

    def operacao(op):
        chamadas.append(op)
        with pytest.raises(SubmissaoEmAndamento):                    # reentrada: o "segundo clique"
            i.executar(lambda o: chamadas.append("NAO DEVIA RODAR"))
        with pytest.raises(SubmissaoEmAndamento):
            i.nova()                                                  # nem trocar de intencao no meio do envio
        internos.append(rodar(i, lambda o: chamadas.append("NAO"), lambda r: "x")[0])
        return _R()

    i.executar(operacao)
    assert chamadas == ["id-1"]
    d = internos[0]
    assert not d.ok and d.nivel == "aviso" and "em andamento" in d.mensagem


def test_a_trava_funciona_entre_threads_e_e_liberada_ao_final():
    i = Intencao(_ids())
    dentro, soltar, resultados = threading.Event(), threading.Event(), []

    def lento(op):
        dentro.set()
        soltar.wait(5)
        return _R()

    t = threading.Thread(target=lambda: resultados.append(i.executar(lento)))
    t.start()
    assert dentro.wait(5)
    with pytest.raises(SubmissaoEmAndamento):
        i.executar(lambda op: _R())
    soltar.set()
    t.join(5)
    assert len(resultados) == 1
    assert i.executar(lambda op: _R()) is not None                    # trava liberada


def test_trava_e_liberada_mesmo_com_excecao():
    i = Intencao(_ids())
    with pytest.raises(RuntimeError):
        i.executar(lambda op: (_ for _ in ()).throw(RuntimeError("x")))
    assert i.executar(lambda op: _R())


def test_rodar_devolve_desfecho_de_sucesso_replay_e_erro_sem_propagar():
    i = Intencao(_ids())
    d, r = rodar(i, lambda op: _R(), lambda res: "Feito.")
    assert d.ok and d.nivel == "sucesso" and d.mensagem == "Feito." and d.recarregar and d.dados == {"k": 1}
    d2, _ = rodar(i, lambda op: _R(replay=True), lambda res: "Feito.")
    assert d2.ok and "já tinha sido registrada" in d2.mensagem and "nada foi duplicado" in d2.mensagem
    d3, r3 = rodar(i, lambda op: (_ for _ in ()).throw(rp.RevisaoDesatualizada("x")), lambda res: "")
    assert not d3.ok and d3.previa_obsoleta and r3 is None
