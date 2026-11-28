"""DEV-01B1: cadastro e manutenção de funcionários sobre o SQLite."""
from dataclasses import replace
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid5

import pytest

from casa_v2.aplicacao.funcionarios import MAX_NOME, ServicoFuncionarios
from casa_v2.dominio import domain
from casa_v2.persistencia.canonico import digest_ledger
from casa_v2.persistencia.mapeamento import MapeamentoError
from casa_v2.persistencia.repositorio import (
    IdempotenciaConflito, RepositorioSqlite, RevisaoDesatualizada,
)
from tests.apoio import gerador as g
from tests.conftest import op, semear


@pytest.fixture
def svc(repo):
    return ServicoFuncionarios(repo)


def _instantaneo(repo):
    e = repo.carregar()
    return e.revisao, e.cabeca, digest_ledger(e.ledger)


def _nomes(svc, **kw):
    return [f.nome for f in svc.listar_funcionarios(**kw).funcionarios]


# ------------------------------------------------------------------ cadastro

def test_cadastro_valido_apara_o_nome_deriva_o_id_e_persiste_apos_reabrir(svc, repo, banco):
    r = svc.cadastrar_funcionario(operation_id=op(1), nome="  Ana Silva  ")
    assert not r.replay and r.dados == {"funcionario_id": str(uuid5(UUID(op(1)), "funcionario"))}
    lista = svc.listar_funcionarios()
    assert [(f.id, f.nome, f.ativo) for f in lista.funcionarios] == [(r.dados["funcionario_id"], "Ana Silva", True)]
    assert lista.revisao == r.revisao == repo.carregar().revisao
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:
        assert [f.nome for f in ServicoFuncionarios(r2).listar_funcionarios().funcionarios] == ["Ana Silva"]


@pytest.mark.parametrize("nome", ["", "   ", "\t\n ", "x" * (MAX_NOME + 1), "x" * MAX_NOME + " ", 123, None, b"Ana"])
def test_cadastro_invalido_e_recusado_sem_escrever_e_sem_consumir_o_id(svc, repo, nome):
    antes = _instantaneo(repo)
    with pytest.raises(domain.ValidationError):
        svc.cadastrar_funcionario(operation_id=op(1), nome=nome)
    assert _instantaneo(repo) == antes
    assert not svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").replay   # o mesmo ID ainda vale


def test_limite_de_200_caracteres_e_sobre_o_texto_recebido_como_na_v1(svc):
    svc.cadastrar_funcionario(operation_id=op(1), nome="x" * MAX_NOME)          # 200: aceita
    assert _nomes(svc) == ["x" * MAX_NOME]
    with pytest.raises(domain.ValidationError):                                  # 200 + espaço = 201 recebidos: recusa
        svc.cadastrar_funcionario(operation_id=op(2), nome="y" * MAX_NOME + " ")


def test_mensagens_de_erro_nao_ecoam_o_nome(svc):
    segredo = "NOME-SENSIVEL-" + "x" * 300
    with pytest.raises(domain.ValidationError) as exc:
        svc.cadastrar_funcionario(operation_id=op(1), nome=segredo)
    assert "SENSIVEL" not in str(exc.value)


def test_homonimos_sao_permitidos_com_identidades_e_rotulos_distintos(svc):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    b = svc.cadastrar_funcionario(operation_id=op(2), nome="Ana").dados["funcionario_id"]
    assert a != b
    lista = svc.listar_funcionarios().funcionarios
    assert [f.id for f in lista] == [a, b]
    assert [f.rotulo for f in lista] == ["Ana · Ativo (1)", "Ana · Ativo (2)"]


def test_id_deriva_do_operation_id_e_e_reproduzivel_em_outro_banco(svc, tmp_path, relogio):
    a = svc.cadastrar_funcionario(operation_id=op(7), nome="Ana").dados["funcionario_id"]
    with RepositorioSqlite.criar(tmp_path / "outro.sqlite", data_corte=g.CORTE, relogio=relogio) as outro:
        b = ServicoFuncionarios(outro).cadastrar_funcionario(operation_id=op(7), nome="Ana").dados["funcionario_id"]
    assert a == b == str(uuid5(UUID(op(7)), "funcionario"))


# ------------------------------------------------------------------ listagem

def test_listagem_vazia_e_com_revisao(svc, repo):
    lista = svc.listar_funcionarios()
    assert lista.funcionarios == () and lista.revisao == repo.carregar().revisao


def test_listagem_mantem_a_ordem_do_cadastro_apos_renomear_e_inativar(svc):
    ids = [svc.cadastrar_funcionario(operation_id=op(i), nome=n).dados["funcionario_id"]
           for i, n in ((1, "Zeca"), (2, "Ana"), (3, "Maria"))]
    rev = svc.listar_funcionarios().revisao
    svc.renomear_funcionario(operation_id=op(10), funcionario_id=ids[0], nome="Zeca Silva", esperado_revisao=rev)
    rev = svc.listar_funcionarios().revisao
    svc.alterar_situacao_funcionario(operation_id=op(11), funcionario_id=ids[1], ativo=False, esperado_revisao=rev)
    todos = svc.listar_funcionarios().funcionarios
    assert [f.id for f in todos] == ids                          # nem por nome nem por situação: ordem do cadastro
    assert [f.nome for f in todos] == ["Zeca Silva", "Ana", "Maria"]
    assert [f.rotulo for f in todos] == ["Zeca Silva · Ativo", "Ana · Inativo", "Maria · Ativo"]


def test_listagem_sem_inativos(svc):
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    b = svc.cadastrar_funcionario(operation_id=op(2), nome="Bia").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=b, ativo=False, esperado_revisao=rev)
    assert _nomes(svc, incluir_inativos=False) == ["Ana"]
    assert _nomes(svc, incluir_inativos=True) == ["Ana", "Bia"]
    assert _nomes(svc) == ["Ana", "Bia"]


# ------------------------------------------------------------------ renomear e situação

def test_renomear_preserva_id_posicao_e_situacao(svc):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana Silva").dados["funcionario_id"]
    svc.cadastrar_funcionario(operation_id=op(2), nome="Bia")
    rev = svc.listar_funcionarios().revisao
    r = svc.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="  Ana Souza ", esperado_revisao=rev)
    assert r.dados == {"funcionario_id": fid, "nome": "Ana Souza"} and r.revisao == rev + 1
    lista = svc.listar_funcionarios().funcionarios
    assert [(f.id, f.nome, f.ativo) for f in lista][0] == (fid, "Ana Souza", True)
    assert len(lista) == 2


@pytest.mark.parametrize("nome", ["", "  ", "x" * (MAX_NOME + 1), 5])
def test_renomear_para_nome_invalido_e_recusado_sem_escrever(svc, repo, nome):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    antes, rev = _instantaneo(repo), repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome=nome, esperado_revisao=rev)
    assert _instantaneo(repo) == antes


def test_renomear_ou_alterar_funcionario_inexistente_ou_id_invalido_e_recusado(svc, repo):
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    antes, rev = _instantaneo(repo), repo.carregar().revisao
    for fid in (g.uid("nao-existe"), "nao-e-uuid", "", None):
        with pytest.raises(domain.ValidationError):
            svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="X", esperado_revisao=rev)
        with pytest.raises(domain.ValidationError):
            svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False,
                                             esperado_revisao=rev)
    assert _instantaneo(repo) == antes


def test_inativar_e_reativar(svc):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    r = svc.alterar_situacao_funcionario(operation_id=op(2), funcionario_id=fid, ativo=False,
                                         esperado_revisao=svc.listar_funcionarios().revisao)
    assert r.dados == {"funcionario_id": fid, "ativo": False}
    assert svc.listar_funcionarios().funcionarios[0].ativo is False
    svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=True,
                                     esperado_revisao=svc.listar_funcionarios().revisao)
    assert svc.listar_funcionarios().funcionarios[0].ativo is True


def test_situacao_igual_a_atual_e_recusada_sem_escrever_como_previa_obsoleta_da_v1(svc, repo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    antes, rev = _instantaneo(repo), repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_funcionario(operation_id=op(2), funcionario_id=fid, ativo=True, esperado_revisao=rev)
    assert _instantaneo(repo) == antes


@pytest.mark.parametrize("ativo", [1, 0, "sim", None])
def test_situacao_exige_booleano(svc, repo, ativo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    antes, rev = _instantaneo(repo), repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_funcionario(operation_id=op(2), funcionario_id=fid, ativo=ativo, esperado_revisao=rev)
    assert _instantaneo(repo) == antes


# ------------------------------------------------------------------ revisão esperada (prévia obsoleta)

def test_revisao_obsoleta_e_recusada_sem_escrever_e_a_nova_leitura_funciona(svc, repo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    vista = svc.listar_funcionarios().revisao
    svc.cadastrar_funcionario(operation_id=op(2), nome="Bia")                 # o banco avança depois da prévia
    antes = _instantaneo(repo)
    with pytest.raises(RevisaoDesatualizada):
        svc.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Ana Nova", esperado_revisao=vista)
    with pytest.raises(RevisaoDesatualizada):
        svc.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=fid, ativo=False, esperado_revisao=vista)
    assert _instantaneo(repo) == antes and _nomes(svc) == ["Ana", "Bia"]
    nova = svc.listar_funcionarios().revisao
    svc.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Ana Nova", esperado_revisao=nova)  # id não foi consumido
    assert _nomes(svc) == ["Ana Nova", "Bia"]


@pytest.mark.parametrize("valor", [-1, True, False, "1", 1.0, None])
def test_revisao_esperada_invalida_e_recusada(svc, repo, valor):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    antes = _instantaneo(repo)
    with pytest.raises(domain.ValidationError):
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="X", esperado_revisao=valor)
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False, esperado_revisao=valor)
    assert _instantaneo(repo) == antes


# ------------------------------------------------------------------ idempotência e conflito

def test_repetir_o_cadastro_devolve_o_resultado_anterior_sem_novo_efeito(svc, repo):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    antes = _instantaneo(repo)
    b = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    assert b.replay and b.dados == a.dados and b.revisao == a.revisao
    assert _instantaneo(repo) == antes and _nomes(svc) == ["Ana"]


def test_o_pedido_e_comparado_aparado_e_o_conflito_e_explicito(svc):
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    assert svc.cadastrar_funcionario(operation_id=op(1), nome="  Ana ").replay       # mesmo pedido depois de aparar
    with pytest.raises(IdempotenciaConflito):
        svc.cadastrar_funcionario(operation_id=op(1), nome="Ana Maria")
    assert _nomes(svc) == ["Ana"]


def test_renomear_e_situacao_repetem_sem_efeito_mesmo_com_a_revisao_ja_avancada(svc, repo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    a = svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana B", esperado_revisao=rev)
    c = svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False,
                                         esperado_revisao=svc.listar_funcionarios().revisao)
    antes = _instantaneo(repo)
    b = svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana B", esperado_revisao=rev)   # revisão velha
    d = svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False, esperado_revisao=0)
    assert b.replay and b.dados == a.dados and d.replay and d.dados == c.dados
    assert _instantaneo(repo) == antes


def test_reutilizar_o_id_com_pedido_divergente_e_conflito_em_cada_operacao(svc):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    b = svc.cadastrar_funcionario(operation_id=op(2), nome="Bia").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    svc.renomear_funcionario(operation_id=op(3), funcionario_id=a, nome="Ana B", esperado_revisao=rev)
    rev = svc.listar_funcionarios().revisao
    svc.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=a, ativo=False, esperado_revisao=rev)
    rev = svc.listar_funcionarios().revisao
    with pytest.raises(IdempotenciaConflito):                                    # outro nome
        svc.renomear_funcionario(operation_id=op(3), funcionario_id=a, nome="Outro", esperado_revisao=rev)
    with pytest.raises(IdempotenciaConflito):                                    # outro funcionário, mesmo nome
        svc.renomear_funcionario(operation_id=op(3), funcionario_id=b, nome="Ana B", esperado_revisao=rev)
    with pytest.raises(IdempotenciaConflito):                                    # outra situação
        svc.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=a, ativo=True, esperado_revisao=rev)
    with pytest.raises(IdempotenciaConflito):                                    # operação de outro tipo
        svc.renomear_funcionario(operation_id=op(4), funcionario_id=a, nome="Ana B", esperado_revisao=rev)
    assert _nomes(svc) == ["Ana B", "Bia"]


def test_repeticao_depois_de_reabrir_o_banco(svc, repo, banco):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:
        b = ServicoFuncionarios(r2).cadastrar_funcionario(operation_id=op(1), nome="Ana")
        assert b.replay and b.dados == a.dados and len(r2.carregar().ledger.funcionarios) == 1


# ------------------------------------------------------------------ histórico financeiro e exclusão

def _ledger_com_pagamento_de_funcionario(fid):
    base = g.base()
    ob = domain.Obrigacao(g.uid("obf"), date(2026, 3, 1), None, g.uid("cat0"), "Pagamento avulso de funcionario",
                          Decimal("100.00"), date(2026, 3, 1), "A vista", natureza="pagamento_avulso_funcionario",
                          funcionario_id=fid)
    pg = domain.Pagamento(g.uid("pgf"), ob.id, date(2026, 3, 1), g.uid("conta0"), g.uid("pix"), Decimal("100.00"),
                          operacao_id=g.uid("opf"))
    opn = domain.Operacao(g.uid("opf"), "pagamento_avulso_funcionario", 1, "a" * 64, ob.id, pg.id,
                          "2026-03-01T12:00:00+00:00")
    return replace(base, funcionarios=(domain.Funcionario(fid, "Ana"),), obrigacoes=(ob,), pagamentos=(pg,),
                   operacoes=(opn,))


def test_renomear_e_inativar_preservam_o_historico_financeiro(svc, repo):
    fid = g.uid("func-historico")
    semear(repo, _ledger_com_pagamento_de_funcionario(fid))
    antes = repo.carregar().ledger
    rev = svc.listar_funcionarios().revisao
    svc.renomear_funcionario(operation_id=op(1), funcionario_id=fid, nome="Ana Souza", esperado_revisao=rev)
    svc.alterar_situacao_funcionario(operation_id=op(2), funcionario_id=fid, ativo=False,
                                     esperado_revisao=svc.listar_funcionarios().revisao)
    depois = repo.carregar().ledger
    for grupo in ("obrigacoes", "pagamentos", "operacoes", "estornos", "entradas", "contas", "meios", "categorias"):
        assert getattr(depois, grupo) == getattr(antes, grupo), grupo
    assert [(f.id, f.nome, f.ativo) for f in depois.funcionarios] == [(fid, "Ana Souza", False)]
    domain.validate_ledger(depois)


def test_nao_ha_exclusao_fisica_de_funcionario(svc, repo):
    publicos = {n for n in dir(svc) if not n.startswith("_")}
    assert not {n for n in publicos if any(p in n for p in ("excluir", "remover", "apagar", "delete", "remove"))}
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")
    antes = _instantaneo(repo)
    with pytest.raises(MapeamentoError):                       # nem por transformação direta: o repositório recusa remoção
        repo.executar(operation_id=op(2), tipo="remover", request_hash="b" * 64,
                      transformar=lambda ledger: (replace(ledger, funcionarios=()), {}))
    assert _instantaneo(repo) == antes


# ------------------------------------------------------------------ DEV-01B1: complementos

def _auditoria(repo):
    return repo._con.execute("SELECT revisao, tipo, operation_id, request_hash FROM auditoria ORDER BY seq").fetchall()


def _integro(repo):
    rel = repo.verificar_integridade()
    assert rel["integrity_check"] == ["ok"] and rel["foreign_key_violacoes"] == 0
    assert rel["elos"] == rel["revisao"] + 1
    return rel


@pytest.mark.parametrize("nome", ["Ana", "  Ana  "])
def test_renomear_para_o_mesmo_nome_e_permitido_audita_e_avanca_a_revisao(svc, repo, nome):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    antes, cabeca, historico = repo.carregar(), repo.carregar().cabeca, _auditoria(repo)
    r = svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome=nome, esperado_revisao=rev)
    assert not r.replay and r.revisao == rev + 1 and r.dados == {"funcionario_id": fid, "nome": "Ana"}
    depois = repo.carregar()
    assert depois.revisao == rev + 1 and depois.cabeca != cabeca                       # commit válido, cadeia avançou
    assert digest_ledger(depois.ledger) == digest_ledger(antes.ledger)                 # o Ledger não muda
    novo = _auditoria(repo)
    assert novo[:len(historico)] == historico and len(novo) == len(historico) + 1
    assert novo[-1][:3] == (rev + 1, "renomear_funcionario", op(2))
    _integro(repo)


def test_repetir_o_renomear_para_o_mesmo_nome_nao_escreve_de_novo(svc, repo):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    rev = svc.listar_funcionarios().revisao
    a = svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana", esperado_revisao=rev)
    antes, historico = _instantaneo(repo), _auditoria(repo)
    for esperado in (rev, a.revisao):                                  # revisão velha ou atual: tanto faz no replay
        b = svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana", esperado_revisao=esperado)
        assert b.replay and b.dados == a.dados and b.revisao == a.revisao
    assert _instantaneo(repo) == antes and _auditoria(repo) == historico
    with pytest.raises(IdempotenciaConflito):                          # o mesmo id com outro pedido continua conflito
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana B", esperado_revisao=a.revisao)


def test_renomear_e_situacao_persistem_apos_reabrir(svc, repo, banco):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana Souza",
                             esperado_revisao=svc.listar_funcionarios().revisao)
    svc.alterar_situacao_funcionario(operation_id=op(3), funcionario_id=fid, ativo=False,
                                     esperado_revisao=svc.listar_funcionarios().revisao)
    esperado = _instantaneo(repo)
    repo.fechar()
    with RepositorioSqlite.abrir(banco) as r2:
        assert _instantaneo(r2) == esperado
        assert [(f.id, f.nome, f.ativo) for f in ServicoFuncionarios(r2).listar_funcionarios().funcionarios] == [
            (fid, "Ana Souza", False)]
        _integro(r2)


@pytest.mark.parametrize("operation_id", ["", "nao-e-uuid", "x" * 500, None, 5, b"abc"])
def test_operation_id_invalido_e_recusado_nas_tres_escritas_sem_escrever(svc, repo, operation_id):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    antes, historico, rev = _instantaneo(repo), _auditoria(repo), repo.carregar().revisao
    with pytest.raises(domain.ValidationError):
        svc.cadastrar_funcionario(operation_id=operation_id, nome="Bia")
    with pytest.raises(domain.ValidationError):
        svc.renomear_funcionario(operation_id=operation_id, funcionario_id=fid, nome="Bia", esperado_revisao=rev)
    with pytest.raises(domain.ValidationError):
        svc.alterar_situacao_funcionario(operation_id=operation_id, funcionario_id=fid, ativo=False,
                                         esperado_revisao=rev)
    assert _instantaneo(repo) == antes and _auditoria(repo) == historico


def test_renomear_para_nome_de_outro_funcionario_e_permitido_como_na_v1(svc, repo):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    b = svc.cadastrar_funcionario(operation_id=op(2), nome="Bia").dados["funcionario_id"]
    svc.renomear_funcionario(operation_id=op(3), funcionario_id=b, nome=" ana ",
                             esperado_revisao=svc.listar_funcionarios().revisao)    # o nome só é aparado, não unificado
    svc.renomear_funcionario(operation_id=op(4), funcionario_id=b, nome="Ana",
                             esperado_revisao=svc.listar_funcionarios().revisao)
    lista = svc.listar_funcionarios().funcionarios
    assert [(f.id, f.nome) for f in lista] == [(a, "Ana"), (b, "Ana")]
    assert [f.rotulo for f in lista] == ["Ana · Ativo (1)", "Ana · Ativo (2)"]       # homônimos distinguíveis, ids intactos
    _integro(repo)


def test_revisao_obsoleta_em_outra_conexao_e_recusada_sem_escrever(svc, repo, banco):
    fid = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    with RepositorioSqlite.abrir(banco) as outra:
        svc2 = ServicoFuncionarios(outra)
        vista = svc2.listar_funcionarios().revisao                   # a outra conexão leu...
        svc.renomear_funcionario(operation_id=op(2), funcionario_id=fid, nome="Ana Souza",
                                 esperado_revisao=svc.listar_funcionarios().revisao)   # ...e esta escreveu depois
        antes, historico = _instantaneo(repo), _auditoria(repo)
        with pytest.raises(RevisaoDesatualizada):
            svc2.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Outro", esperado_revisao=vista)
        with pytest.raises(RevisaoDesatualizada):
            svc2.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=fid, ativo=False,
                                              esperado_revisao=vista)
        assert _instantaneo(repo) == antes and _auditoria(repo) == historico and _nomes(svc) == ["Ana Souza"]
        svc2.renomear_funcionario(operation_id=op(3), funcionario_id=fid, nome="Outro",   # relido: passa
                                  esperado_revisao=svc2.listar_funcionarios().revisao)
    assert _nomes(svc) == ["Outro"]
    _integro(repo)


def test_integridade_depois_de_uma_sequencia_das_tres_escritas(svc, repo):
    a = svc.cadastrar_funcionario(operation_id=op(1), nome="Ana").dados["funcionario_id"]
    svc.cadastrar_funcionario(operation_id=op(2), nome="Bia")
    svc.renomear_funcionario(operation_id=op(3), funcionario_id=a, nome="Ana B",
                             esperado_revisao=svc.listar_funcionarios().revisao)
    svc.alterar_situacao_funcionario(operation_id=op(4), funcionario_id=a, ativo=False,
                                     esperado_revisao=svc.listar_funcionarios().revisao)
    svc.cadastrar_funcionario(operation_id=op(1), nome="Ana")                                 # replay
    rel = _integro(repo)
    assert rel["revisao"] == 4
    assert [(t, o) for _, t, o, _ in _auditoria(repo)[1:]] == [
        ("cadastrar_funcionario", op(1)), ("cadastrar_funcionario", op(2)),
        ("renomear_funcionario", op(3)), ("alterar_situacao_funcionario", op(4))]
