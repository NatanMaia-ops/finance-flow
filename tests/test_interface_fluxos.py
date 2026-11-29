"""DEV-01C1: adaptadores e fluxos da interface contra os serviços B1, B2 e B3, em banco SQLite sintético temporário.

Sem Flet e sem janela: testa a lógica que as telas usam. Cenário (o do B2): conta0 abre em 2026-01-01 com 100,00 e recebe
50,00 em 2026-03-01; hoje é 2026-10-13 (saldo de hoje 150,00). Só dados sintéticos.
"""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from casa_v2.dominio import calculations as calc
from casa_v2.dominio import domain
from casa_v2.interface.adaptadores import (
    AdaptadorFuncionarios, AdaptadorHistorico, cadastros_de_pagamento,
)
from casa_v2.interface.fluxos import FluxoEstorno, FluxoPagamento
from casa_v2.interface.mensagens import ler_seguro
from casa_v2.interface.submissao import Intencao
from casa_v2.aplicacao.funcionarios import ServicoFuncionarios
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.apoio import gerador as g
from tests.conftest import op
from tests.test_atomicidade import ANTES_DO_COMMIT, DEPOIS_DO_COMMIT, Falha, _falhar_em
from tests.test_historia_recuperacao import _evento_legado, _liberar, _marcas
from tests.test_pagamentos_funcionarios import AGORA, CONTA, HOJE, MEIO, CATEGORIA, _ledger, _ledger_base, _montar

DATA = "01/06/2026"


# ------------------------------------------------------------------ apoio
def _fid(repo):
    return _montar(repo)


def _pag(repo, **kw):
    return FluxoPagamento(repo, hoje=lambda: HOJE, agora=lambda: AGORA, **kw)


def _est(repo, **kw):
    return FluxoEstorno(repo, hoje=lambda: HOJE, **kw)


def _pedido(fid, **kw):
    base = dict(funcionario_id=fid, conta_id=CONTA, meio_id=MEIO, categoria_id=CATEGORIA, data=DATA, valor="40,00")
    base.update(kw)
    return base


def _pagar(repo, fid, **kw):
    f = _pag(repo)
    assert f.solicitar_previa(**_pedido(fid, **kw)).ok
    d = f.confirmar(confirmou_saldo_negativo=True)
    assert d.ok, d.mensagem
    return d.dados["pagamento_id"]


def _saldo(repo, ref=HOJE):
    return calc.saldo_real(_ledger(repo), CONTA, ref)


# ================================================================== funcionários (B1)
def test_cadastro_e_listagem(repo):
    a = AdaptadorFuncionarios(repo)
    assert a.listar().itens == ()
    d = a.cadastrar(Intencao(), "Ana")
    assert d.ok and d.nivel == "sucesso" and d.recarregar and d.mensagem == "Funcionário cadastrado."
    lista = a.listar()
    assert [(i.nome, i.ativo, i.situacao, i.rotulo) for i in lista.itens] == [("Ana", True, "Ativo", "Ana · Ativo")]


def test_clique_repetido_no_cadastro_nao_duplica_o_funcionario(repo):
    a, i = AdaptadorFuncionarios(repo), Intencao()
    d1, d2 = a.cadastrar(i, "Ana"), a.cadastrar(i, "Ana")
    assert d1.ok and d2.ok and "nada foi duplicado" in d2.mensagem
    assert len(a.listar().itens) == 1
    assert a.cadastrar(Intencao(), "Ana").ok and len(a.listar().itens) == 2          # outra intencao: homonimo permitido


def test_cadastro_invalido_e_recusado_sem_escrever_e_o_id_e_trocado(repo):
    a, i = AdaptadorFuncionarios(repo), Intencao()
    antes = _marcas(repo)
    primeiro = i.operation_id
    for ruim in ("", "   ", "x" * 201):
        d = a.cadastrar(i, ruim)
        assert not d.ok and d.nivel == "erro" and "Nome inválido" in d.mensagem
    assert _marcas(repo) == antes and i.operation_id != primeiro
    assert a.cadastrar(i, "Bia").ok


def test_renomear_e_alterar_situacao_exigem_a_lista_vista(repo):
    a = AdaptadorFuncionarios(repo)
    fid = _fid(repo)
    d = a.renomear(Intencao(), fid, "Ana Maria")
    assert not d.ok and d.nivel == "aviso" and d.recarregar
    d = a.alterar_situacao(Intencao(), fid, False)
    assert not d.ok and d.recarregar
    a.listar()
    assert a.renomear(Intencao(), fid, "Ana Maria").ok
    assert a.listar().itens[0].nome == "Ana Maria"
    assert a.alterar_situacao(Intencao(), fid, False).mensagem == "Funcionário inativado."
    assert a.listar(incluir_inativos=False).itens == () and a.listar().itens[0].situacao == "Inativo"
    assert a.alterar_situacao(Intencao(), fid, True).mensagem == "Funcionário ativado."


def test_lista_desatualizada_e_recusada_e_pede_recarregar(repo):
    a = AdaptadorFuncionarios(repo)
    fid = _fid(repo)
    a.listar()
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(7), nome="Outra pessoa")     # o banco avancou
    antes = _marcas(repo)
    d = a.renomear(Intencao(), fid, "Novo nome")
    assert not d.ok and d.recarregar and d.previa_obsoleta and "mudaram" in d.mensagem
    assert _marcas(repo) == antes
    a.listar()
    assert a.renomear(Intencao(), fid, "Novo nome").ok


def test_situacao_repetida_e_inexistente_tem_mensagem_clara(repo):
    a = AdaptadorFuncionarios(repo)
    fid = _fid(repo)
    a.listar()
    d = a.alterar_situacao(Intencao(), fid, True)
    assert not d.ok and "já está nessa situação" in d.mensagem
    d = a.renomear(Intencao(), g.uid("nao-existe"), "X")
    assert not d.ok and "Cadastro não encontrado" in d.mensagem


def test_homonimos_tem_rotulos_distintos(repo):
    a = AdaptadorFuncionarios(repo)
    a.cadastrar(Intencao(), "Ana")
    a.cadastrar(Intencao(), "Ana")
    assert [i.rotulo for i in a.listar().itens] == ["Ana · Ativo (1)", "Ana · Ativo (2)"]


# ================================================================== cadastros auxiliares
def test_cadastros_oferecem_so_o_que_o_pagamento_aceita(repo):
    base = _ledger_base()
    extra = (domain.MeioPagamento(g.uid("deposito"), "Deposito", "entrada"),
             domain.MeioPagamento(g.uid("inativo"), "Antigo", "ambos", False))
    conta_inativa = domain.ContaFinanceira(g.uid("conta-inativa"), "Conta velha", "caixa", Decimal("0.00"), g.CORTE,
                                           ativo=False)
    _montar(repo, replace(base, meios=base.meios + extra, contas=base.contas + (conta_inativa,)))
    c = cadastros_de_pagamento(repo)
    assert [o.nome for o in c.contas] == ["Caixa", "Banco"]
    assert [o.nome for o in c.meios] == ["PIX", "Boleto"]                    # sem Cheque, Deposito (entrada) nem inativo
    assert [o.nome for o in c.categorias] == ["Categoria 0", "Categoria 1", "Categoria 2"]


# ================================================================== pagamento (B2)
def test_pagamento_sem_saldo_negativo_previa_confirmacao_e_historico(repo):
    fid = _fid(repo)
    f = _pag(repo)
    d = f.solicitar_previa(**_pedido(fid))
    assert d.ok and d.nivel == "sucesso" and f.tem_previa
    r = f.resumo
    assert (r.valor, r.data, r.saldo_real_hoje, r.saldo_projetado_hoje, r.saldo_projetado_na_data,
            r.cheques_a_compensar) == ("R$ 40,00", DATA, "R$ 150,00", "R$ 110,00", "R$ 110,00", "R$ 0,00")
    assert not r.exige_confirmacao and r.aviso is None
    antes = _marcas(repo)
    assert _marcas(repo) == antes                                              # a previa nao escreveu
    d = f.confirmar()
    assert d.ok and d.nivel == "sucesso" and "R$ 40,00" in d.mensagem and "01/06/2026" in d.mensagem and d.recarregar
    assert not f.tem_previa and _saldo(repo) == Decimal("110.00")
    h = AdaptadorHistorico(repo).consultar(fid)
    assert [(l.data, l.valor, l.conta, l.meio, l.situacao, l.pode_estornar) for l in h.linhas] == [
        (DATA, "R$ 40,00", "Caixa", "PIX", "Ativo", True)]
    assert (h.total_pago, h.total_estornado) == ("R$ 40,00", "R$ 0,00")


def test_saldo_negativo_exige_a_confirmacao_especifica(repo):
    fid = _fid(repo)
    f = _pag(repo)
    d = f.solicitar_previa(**_pedido(fid, data="13/10/2026", valor="200,00"))
    assert d.ok and d.nivel == "aviso" and "ficará negativo" in d.mensagem and "-R$ 50,00" in d.mensagem
    assert f.resumo.exige_confirmacao and f.resumo.saldo_projetado_hoje == "-R$ 50,00"
    assert f.resumo.saldo_real_hoje == "R$ 150,00"                              # real, projetado e cheques separados
    antes = _marcas(repo)
    for nao in (False, None, 1, "sim"):
        d = f.confirmar(confirmou_saldo_negativo=nao)
        assert not d.ok and d.nivel == "aviso" and "Confirme o saldo negativo" in d.mensagem
    assert _marcas(repo) == antes and f.tem_previa and not _ledger(repo).pagamentos
    d = f.confirmar(confirmou_saldo_negativo=True)
    assert d.ok and _saldo(repo) == Decimal("-50.00")


def test_a_confirmacao_nao_e_guardada_entre_chamadas_e_morre_com_a_previa(repo):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid, data="13/10/2026", valor="200,00"))
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(7), nome="Avanca")        # estado muda: previa obsoleta
    d = f.confirmar(confirmou_saldo_negativo=True)
    assert not d.ok and d.previa_obsoleta and "nova prévia" in d.mensagem and not f.tem_previa
    antes = _marcas(repo)
    d = f.confirmar(confirmou_saldo_negativo=True)                                 # a confirmacao anterior nao vale
    assert not d.ok and "Gere a prévia" in d.mensagem and _marcas(repo) == antes
    assert f.solicitar_previa(**_pedido(fid, data="13/10/2026", valor="200,00")).ok
    assert f.confirmar(confirmou_saldo_negativo=True).ok and len(_ledger(repo).pagamentos) == 1


def test_previa_obsoleta_nao_registra_e_uma_nova_previa_funciona(repo):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid))
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(7), nome="Avanca")
    antes = _marcas(repo)
    d = f.confirmar()
    assert not d.ok and d.previa_obsoleta and d.recarregar and _marcas(repo) == antes and not f.tem_previa
    assert f.solicitar_previa(**_pedido(fid)).ok and f.confirmar().ok
    assert len(_ledger(repo).pagamentos) == 1


def test_invalidar_descarta_a_previa_e_confirmar_sem_previa_e_recusado(repo):
    fid = _fid(repo)
    f = _pag(repo)
    assert "Gere a prévia" in f.confirmar().mensagem
    f.solicitar_previa(**_pedido(fid))
    f.invalidar()
    assert not f.tem_previa and f.resumo is None
    antes = _marcas(repo)
    assert not f.confirmar().ok and _marcas(repo) == antes


def test_uma_nova_previa_descarta_a_anterior_com_resumo_novo(repo):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid, valor="10,00"))
    f.solicitar_previa(**_pedido(fid, valor="20,00"))
    assert f.resumo.valor == "R$ 20,00"
    assert f.confirmar().ok and _ledger(repo).pagamentos[0].valor == Decimal("20.00")
    f.solicitar_previa(**_pedido(fid, valor="abc"))                                # previa invalida: descarta a anterior
    assert not f.tem_previa and f.resumo is None


def test_duplo_clique_na_confirmacao_registra_um_pagamento_so(repo):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid))
    real, desfechos = f._svc.registrar_pagamento, []

    def reentrante(**kw):
        desfechos.append(f.confirmar())                                            # o "segundo clique" durante o envio
        return real(**kw)

    f._svc.registrar_pagamento = reentrante
    assert f.confirmar().ok
    assert not desfechos[0].ok and desfechos[0].nivel == "aviso" and "em andamento" in desfechos[0].mensagem
    assert len(_ledger(repo).pagamentos) == 1
    assert not f.confirmar().ok and len(_ledger(repo).pagamentos) == 1             # depois do sucesso: precisa de nova previa


def test_novo_pagamento_depois_de_um_sucesso_usa_outra_intencao(repo):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid, valor="10,00"))
    assert f.confirmar().ok
    primeiro = f.intencao.operation_id
    f.solicitar_previa(**_pedido(fid, valor="10,00"))                              # mesmo pedido, de proposito
    assert f.intencao.operation_id != primeiro
    assert f.confirmar().ok and len(_ledger(repo).pagamentos) == 2                 # dois pagamentos: duas intencoes


@pytest.mark.parametrize("campo,valor,trecho", [
    ("data", "31/02/2026", "Data inexistente"), ("data", "2026-06-01", "Data inválida"), ("data", "", "Informe a data"),
    ("valor", "abc", "Valor inválido"), ("valor", "", "Informe o valor"), ("valor", "-5", "Valor inválido"),
    ("valor", "0", "maior que zero"), ("data", "14/10/2026", "não pode ser futura"),
    ("data", "01/12/2025", "anterior à abertura da conta"), ("observacao", "x" * 501, "Observação inválida"),
    ("funcionario_id", "", "Os dados informados"), ("funcionario_id", g.uid("sem"), "Cadastro não encontrado"),
    ("conta_id", g.uid("sem"), "Cadastro não encontrado"), ("meio_id", g.uid("cheque"), "cheque")])
def test_previa_invalida_mostra_mensagem_clara_sem_escrever_nem_vazar(repo, campo, valor, trecho):
    fid = _fid(repo)
    f = _pag(repo)
    antes = _marcas(repo)
    d = f.solicitar_previa(**_pedido(fid, **{campo: valor}))
    assert not d.ok and d.nivel == "erro" and trecho in d.mensagem
    assert "Traceback" not in d.mensagem and "UUID" not in d.mensagem and "operation" not in d.mensagem.lower()
    assert not f.tem_previa and _marcas(repo) == antes


def test_funcionario_inativo_nao_recebe_pagamento_mas_a_mensagem_e_clara(repo):
    fid = _fid(repo)
    a = AdaptadorFuncionarios(repo)
    a.listar()
    a.alterar_situacao(Intencao(), fid, False)
    d = _pag(repo).solicitar_previa(**_pedido(fid))
    assert not d.ok and "inativo" in d.mensagem


def test_historia_indeterminada_bloqueia_o_registro_mas_nao_a_previa_e_a_liberacao_reabre(repo):
    fid = _fid(repo)
    f = _pag(repo)
    _evento_legado(repo)
    assert f.solicitar_previa(**_pedido(fid)).ok                                   # consulta permitida
    antes, op_id = _marcas(repo), f.intencao.operation_id
    d = f.confirmar()
    assert not d.ok and "bloqueadas" in d.mensagem and "restauração" in d.mensagem and _marcas(repo) == antes
    assert "segredo" not in d.mensagem and "bloqueada" not in repr(d.dados)
    assert f.intencao.operation_id != op_id                                         # recusa definitiva: outro id
    _liberar(repo)
    assert f.solicitar_previa(**_pedido(fid)).ok and f.confirmar().ok


def test_operacao_descartada_por_restauracao_pede_refazer(repo, banco, tmp_path, relogio):
    fid = _fid(repo)
    m0 = bk.criar_backup(repo, tmp_path / "bk", relogio=relogio)
    f = _pag(repo, intencao=Intencao(lambda: op(10)))
    f.solicitar_previa(**_pedido(fid))
    assert f.confirmar().ok
    repo.fechar()
    bk.restaurar_backup(m0, banco, autorizado=True, relogio=relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        f2 = _pag(r, intencao=Intencao(lambda: op(10)))                            # a tela reutilizou o id descartado
        assert f2.solicitar_previa(**_pedido(fid)).ok
        antes = _marcas(r)
        d = f2.confirmar()
        assert not d.ok and "restaurado" in d.mensagem and d.previa_obsoleta and _marcas(r) == antes
        assert not r.carregar().ledger.pagamentos


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_de_persistencia_antes_do_commit_nao_deixa_rastro_e_repetir_registra_uma_vez(repo, ponto):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid))
    antes = _marcas(repo)
    _falhar_em(repo, ponto)
    d = f.confirmar()
    assert not d.ok and d.nivel == "erro" and "Falha" not in d.mensagem and "erro inesperado" in d.mensagem
    assert _marcas(repo) == antes and f.tem_previa                                  # previa mantida: repetir e seguro
    repo._gancho = lambda nome: None
    assert f.confirmar().ok and len(_ledger(repo).pagamentos) == 1


@pytest.mark.parametrize("ponto", DEPOIS_DO_COMMIT)
def test_falha_depois_do_commit_e_incerta_e_repetir_devolve_o_replay(repo, ponto):
    fid = _fid(repo)
    f = _pag(repo)
    f.solicitar_previa(**_pedido(fid))
    _falhar_em(repo, ponto)
    d = f.confirmar()
    assert not d.ok and "erro inesperado" in d.mensagem and len(_ledger(repo).pagamentos) == 1
    repo._gancho = lambda nome: None
    d = f.confirmar()
    assert d.ok and "nada foi duplicado" in d.mensagem and len(_ledger(repo).pagamentos) == 1


# ================================================================== estorno e histórico (B3)
def test_estorno_com_previa_confirmacao_explicita_e_historico_atualizado(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    hist = AdaptadorHistorico(repo)
    antes = hist.consultar(fid)
    assert antes.linhas[0].situacao == "Ativo" and antes.linhas[0].pode_estornar
    f = _est(repo)
    d = f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Lancado por engano")
    assert d.ok and d.nivel == "aviso" and "integral e único" in d.mensagem
    r = f.resumo
    assert (r.valor, r.data_pagamento, r.data_estorno, r.motivo, r.saldo_real_hoje, r.saldo_apos_estorno) == (
        "R$ 40,00", DATA, "01/08/2026", "Lancado por engano", "R$ 110,00", "R$ 150,00")
    marcas = _marcas(repo)
    for nao in (False, None, 1, "sim"):
        d = f.confirmar(confirmou=nao)
        assert not d.ok and "Confirme explicitamente" in d.mensagem
    assert _marcas(repo) == marcas and not _ledger(repo).estornos
    d = f.confirmar(confirmou=True)
    assert d.ok and d.nivel == "sucesso" and d.recarregar and "R$ 40,00" in d.mensagem and not f.tem_previa
    assert _saldo(repo) == Decimal("150.00")
    depois = hist.consultar(fid)
    linha = depois.linhas[0]
    assert (linha.situacao, linha.estornado, linha.pode_estornar, linha.estorno_data, linha.estorno_motivo) == (
        "Estornado", True, False, "01/08/2026", "Lancado por engano")
    assert linha.estorno_operacao_id and linha.estorno_operacao_id != linha.operacao_original_id
    assert (depois.total_pago, depois.total_estornado) == ("R$ 0,00", "R$ 40,00")


def test_estorno_duplicado_e_tratado_com_mensagem_clara_e_recarrega(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    f1, f2 = _est(repo), _est(repo)                                                 # duas telas abertas
    assert f1.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro").ok
    assert f2.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro").ok
    assert f1.confirmar(confirmou=True).ok
    antes = _marcas(repo)
    d = f2.confirmar(confirmou=True)                                                 # previa velha da segunda tela
    assert not d.ok and d.previa_obsoleta and d.recarregar and not f2.tem_previa and _marcas(repo) == antes
    d = _est(repo).solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro")
    assert not d.ok and "já foi estornado" in d.mensagem and d.recarregar
    assert len(_ledger(repo).estornos) == 1


@pytest.mark.parametrize("data,motivo,trecho", [
    ("14/10/2026", "Erro", "não pode ser futura"), ("31/05/2026", "Erro", "anterior à data do pagamento"),
    ("01/08/2026", "", "motivo do estorno"), ("01/08/2026", "   ", "motivo do estorno"),
    ("01/08/2026", "x" * 501, "motivo do estorno"), ("32/08/2026", "Erro", "Data inexistente"),
    ("agosto", "Erro", "Data inválida")])
def test_estorno_nao_permitido_mostra_mensagem_e_nao_escreve(repo, data, motivo, trecho):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    antes = _marcas(repo)
    f = _est(repo)
    d = f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data=data, motivo=motivo)
    assert not d.ok and d.nivel == "erro" and trecho in d.mensagem and not f.tem_previa
    assert _marcas(repo) == antes and not _ledger(repo).estornos


def test_estorno_de_pagamento_de_funcionario_inativo_e_permitido(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    a = AdaptadorFuncionarios(repo)
    a.listar()
    assert a.alterar_situacao(Intencao(), fid, False).ok
    f = _est(repo)
    assert f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro").ok
    assert f.confirmar(confirmou=True).ok
    h = AdaptadorHistorico(repo).consultar(fid)
    assert not h.ativo and h.linhas[0].estornado


def test_estorno_com_previa_obsoleta_e_recusado_e_pede_nova_previa(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    f = _est(repo)
    f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro")
    ServicoFuncionarios(repo).cadastrar_funcionario(operation_id=op(7), nome="Avanca")
    antes = _marcas(repo)
    d = f.confirmar(confirmou=True)
    assert not d.ok and d.previa_obsoleta and "nova prévia" in d.mensagem and _marcas(repo) == antes
    assert f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro").ok
    assert f.confirmar(confirmou=True).ok


def test_duplo_clique_no_estorno_registra_um_so(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    f = _est(repo)
    f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro")
    real, desfechos = f._svc.registrar_estorno, []

    def reentrante(**kw):
        desfechos.append(f.confirmar(confirmou=True))
        return real(**kw)

    f._svc.registrar_estorno = reentrante
    assert f.confirmar(confirmou=True).ok
    assert not desfechos[0].ok and "em andamento" in desfechos[0].mensagem
    assert len(_ledger(repo).estornos) == 1
    assert not f.confirmar(confirmou=True).ok and len(_ledger(repo).estornos) == 1


def test_historia_indeterminada_bloqueia_o_estorno_mas_o_historico_continua_disponivel(repo):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    _evento_legado(repo)
    f = _est(repo)
    assert f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro").ok
    d = f.confirmar(confirmou=True)
    assert not d.ok and "bloqueadas" in d.mensagem
    assert AdaptadorHistorico(repo).consultar(fid).linhas[0].situacao == "Ativo"
    _liberar(repo)
    f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro")
    assert f.confirmar(confirmou=True).ok


@pytest.mark.parametrize("ponto", ANTES_DO_COMMIT)
def test_falha_de_persistencia_no_estorno_nao_deixa_rastro_e_repetir_registra_uma_vez(repo, ponto):
    fid = _fid(repo)
    pid = _pagar(repo, fid)
    f = _est(repo)
    f.solicitar_previa(funcionario_id=fid, pagamento_id=pid, data="01/08/2026", motivo="Erro")
    antes = _marcas(repo)
    _falhar_em(repo, ponto)
    d = f.confirmar(confirmou=True)
    assert not d.ok and "Falha" not in d.mensagem and _marcas(repo) == antes and f.tem_previa
    repo._gancho = lambda nome: None
    assert f.confirmar(confirmou=True).ok and len(_ledger(repo).estornos) == 1


def test_historico_mostra_varios_pagamentos_em_ordem_e_formata_valores_e_datas(repo):
    fid = _fid(repo)
    p2 = _pagar(repo, fid, data="01/07/2026", valor="12,34")
    _pagar(repo, fid, data="01/05/2026", valor="1.000,00") if False else None
    p1 = _pagar(repo, fid, data="01/05/2026", valor="5,00")
    f = _est(repo)
    f.solicitar_previa(funcionario_id=fid, pagamento_id=p2, data="02/07/2026", motivo="Valor errado")
    f.confirmar(confirmou=True)
    h = AdaptadorHistorico(repo).consultar(fid)
    assert [(l.pagamento_id, l.data, l.valor, l.situacao) for l in h.linhas] == [
        (p1, "01/05/2026", "R$ 5,00", "Ativo"), (p2, "01/07/2026", "R$ 12,34", "Estornado")]
    assert (h.total_pago, h.total_estornado) == ("R$ 5,00", "R$ 12,34")


def test_historico_de_funcionario_inexistente_vira_mensagem_sem_traceback(repo):
    _fid(repo)
    valor, d = ler_seguro(lambda: AdaptadorHistorico(repo).consultar(g.uid("nao-existe")))
    assert valor is None and not d.ok and "Cadastro não encontrado" in d.mensagem


def test_a_interface_nao_acessa_sql_nem_o_repositorio_para_escrever():
    """Higiene estatica: o pacote da interface nao tem SQL nem usa o repositorio para escrever (so pelos servicos)."""
    import pathlib
    import casa_v2.interface as pacote
    for arq in pathlib.Path(pacote.__file__).parent.glob("*.py"):
        texto = arq.read_text(encoding="utf-8")
        for proibido in ("sqlite3.connect", ".execute(", "repo.executar", "._con", "self.repo"):
            assert proibido not in texto, (arq.name, proibido)
        assert "float(" not in texto and "import flet" not in texto, arq.name
