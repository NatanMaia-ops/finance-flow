"""M4.1: backup operacional pela interface (criar, verificar e identificar a última cópia válida).

Usa os mecanismos REAIS de ``persistencia/backup.py`` e bancos sintéticos temporários criados pelo mesmo caminho de inicialização
da aplicação. Mocks só onde é preciso provocar uma falha que o disco não provoca com facilidade, e sempre sobre o mecanismo real.
Nenhum teste acessa ou cria %LOCALAPPDATA%\\Casa do Leite.
"""
import asyncio
import hashlib
import json
import threading
from datetime import date
from pathlib import Path

import flet as ft
import pytest

from casa_v2.inicializacao import caminhos_em, criar_banco_novo
from casa_v2.interface import backup as ib
from casa_v2.interface import tema
from casa_v2.interface.cadastros import AdaptadorMeios, FluxoAberturaConta
from casa_v2.interface.consultas import AdaptadorConsultasFinanceiras
from casa_v2.interface.formatacao import formatar_data
from casa_v2.interface.inicio import FluxoInicioOperacao
from casa_v2.interface.movimentacoes import AdaptadorMovimentacoes, cadastros_de_movimentacao
from casa_v2.interface.submissao import Intencao
from casa_v2.main import Inicializador
from casa_v2.navegacao import AplicacaoCasaDoLeite, ITENS_PRINCIPAIS, MODULO_INICIO, MODULO_MOVIMENTACOES, MODULO_SISTEMA
from casa_v2.persistencia import backup as bk
from casa_v2.persistencia.repositorio import RepositorioSqlite
from casa_v2.tela_backup import PainelBackup
from tests.test_c2_ajustes_interface import _percorrer, _textos_visiveis
from tests.test_historia_recuperacao import _marcas
from tests.test_tela_financeiro import Pagina

HOJE = date(2026, 12, 1)
T1, T2, T3 = "2026-12-01T10:00:00+00:00", "2026-12-01T11:00:00+00:00", "2026-12-01T12:00:00+00:00"


def _base(tmp_path):
    """Banco sintético novo (sem corte), início definido, meios e uma conta de R$ 1.000,00."""
    c = caminhos_em(tmp_path / "d")
    repo = criar_banco_novo(c, confirmado=True)
    f = FluxoInicioOperacao(repo, hoje=lambda: HOJE)
    assert f.solicitar_previa(formatar_data(HOJE)).ok and f.confirmar().ok
    assert AdaptadorMeios(repo).inicializar_padrao(Intencao()).ok
    fl = FluxoAberturaConta(repo, hoje=lambda: HOJE)
    assert fl.solicitar_previa(nome="Conta Backup", tipo="banco", saldo="1.000,00", data=formatar_data(HOJE)).ok and fl.confirmar().ok
    return c, repo


def _entrada(repo, valor="50,00", desc="Venda"):
    cad = cadastros_de_movimentacao(repo)
    pix = next(o.id for o in cad.meios_pagamento if o.nome == "PIX")
    d = AdaptadorMovimentacoes(repo, hoje=lambda: HOJE).registrar_entrada(
        Intencao(), conta_id=cad.contas[0].id, meio_id=pix, data=formatar_data(HOJE), valor=valor, descricao=desc)
    assert d.ok


def _estado(repo):
    pos = AdaptadorConsultasFinanceiras(repo, hoje=lambda: HOJE).consultar_posicao()
    return _marcas(repo), {x.nome: x.saldo_real_centavos for x in pos.contas}, pos.saldo_real_consolidado


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _pares(pasta: Path):
    return sorted(p.name for p in pasta.iterdir() if p.name.startswith("backup-"))


def _corromper(arquivo: Path):
    dados = bytearray(arquivo.read_bytes())
    dados[len(dados) // 2] ^= 0xFF
    arquivo.write_bytes(bytes(dados))


# ------------------------------------------------------------------------------------------------ adaptador (mecanismos reais)
def test_sem_backups_pasta_vazia_ou_inexistente(tmp_path):
    c, repo = _base(tmp_path)
    try:
        r = ib.listar_backups(c.backups)                 # a pasta existe (criada com o banco) e está vazia
        assert (r.ultima_valida, r.validas, r.invalidas, r.erro) == (None, 0, (), None)
        r2 = ib.listar_backups(tmp_path / "nao_existe")
        assert (r2.ultima_valida, r2.validas, r2.invalidas, r2.erro) == (None, 0, (), None)
    finally:
        repo.fechar()


def test_criar_verifica_e_nao_altera_o_livro_financeiro(tmp_path):
    c, repo = _base(tmp_path)
    try:
        _entrada(repo)
        antes = _estado(repo)
        res = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        assert res.ok and res.nivel == "sucesso" and res.item is not None and "verificada" in res.mensagem
        assert _estado(repo) == antes                                        # revisão, cabeça, operações, auditoria e saldos
        assert _pares(c.backups) == sorted([res.item.arquivo, res.item.manifesto])        # o par .sqlite + .json
        m = bk.verificar_backup(c.backups / res.item.manifesto)               # verificação independente do mecanismo existente
        assert m.revisao == res.item.revisao and m.criado_em == T1
        resumo = ib.listar_backups(c.backups)
        assert resumo.ultima_valida == res.item and resumo.validas == 1 and resumo.invalidas == ()
        # a cópia tem os mesmos dados do banco vivo (aberta numa cópia de trabalho, nunca o arquivo do backup)
        trabalho = tmp_path / "trabalho.sqlite"
        trabalho.write_bytes((c.backups / res.item.arquivo).read_bytes())
        with RepositorioSqlite.abrir(trabalho, autorizar_testemunha_ausente=True) as r2:
            assert _estado(r2)[1:] == antes[1:] and r2.verificar_integridade()["integrity_check"] == ["ok"]
    finally:
        repo.fechar()


def test_segunda_tentativa_do_mesmo_estado_nao_cria_nem_sobrescreve(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        antes = {n: _sha(c.backups / n) for n in _pares(c.backups)}
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert not b.ok and b.nivel == "aviso" and "mesmo estado" in b.mensagem
        assert {n: _sha(c.backups / n) for n in _pares(c.backups)} == antes       # nada novo, nada alterado
        assert ib.listar_backups(c.backups).ultima_valida == a.item
    finally:
        repo.fechar()


def test_nova_copia_depois_de_mudanca_preserva_a_anterior_e_vira_a_ultima(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        sha_a = {n: _sha(c.backups / n) for n in (a.item.arquivo, a.item.manifesto)}
        _entrada(repo)
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert a.ok and b.ok and a.item.arquivo != b.item.arquivo and b.item.revisao > a.item.revisao
        assert {n: _sha(c.backups / n) for n in sha_a} == sha_a                   # a primeira não foi tocada
        r = ib.listar_backups(c.backups)
        assert r.validas == 2 and r.ultima_valida == b.item
    finally:
        repo.fechar()


def test_ultima_valida_vem_do_criado_em_do_manifesto_e_nao_do_nome_do_arquivo(tmp_path):
    c, repo = _base(tmp_path)
    try:
        tarde = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T3)
        _entrada(repo)
        cedo = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)    # estado mais novo, mas criada "antes"
        assert cedo.item.revisao > tarde.item.revisao
        assert ib.listar_backups(c.backups).ultima_valida == tarde.item            # vale o criado_em real do manifesto
    finally:
        repo.fechar()


def test_copia_mais_recente_invalida_nao_e_promovida_e_manifesto_ruim_nao_vale(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        _entrada(repo)
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        _corromper(c.backups / b.item.arquivo)                                    # a mais recente fica inválida
        r = ib.listar_backups(c.backups)
        assert r.ultima_valida == a.item and r.validas == 1 and r.invalidas == (b.item.manifesto,)
        # manifesto corrompido, par sem manifesto e arquivo com "cara" de backup, mas sem manifesto selado
        (c.backups / a.item.manifesto).write_text("{ nao e json", encoding="utf-8")
        (c.backups / "backup-g999-r99999999-ffffffffffff.sqlite").write_bytes(b"x" * 100)
        (c.backups / "backup-g998-r99999999-eeeeeeeeeeee.json").write_text(json.dumps({"arquivo": "x"}), encoding="utf-8")
        r = ib.listar_backups(c.backups)
        assert r.ultima_valida is None and r.validas == 0
        assert set(r.invalidas) == {a.item.manifesto, b.item.manifesto, "backup-g999-r99999999-ffffffffffff.sqlite",
                                    "backup-g998-r99999999-eeeeeeeeeeee.json"}
    finally:
        repo.fechar()


def test_falha_real_de_criacao_pasta_inacessivel_nao_afeta_dados_nem_copias_anteriores(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        _entrada(repo)
        antes = _estado(repo)
        guardada = c.base / "backups_guardada"
        c.backups.rename(guardada)
        c.backups.write_text("sou um arquivo no lugar da pasta", encoding="utf-8")   # falha real: mkdir impossível
        res = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert not res.ok and res.nivel == "erro" and "pasta de backups" in res.mensagem and "não foram alterados" in res.mensagem
        assert ib.listar_backups(c.backups).erro is not None
        assert _estado(repo) == antes
        c.backups.unlink()
        guardada.rename(c.backups)
        assert ib.listar_backups(c.backups).ultima_valida == a.item                  # a cópia anterior segue válida
    finally:
        repo.fechar()


def test_falha_real_de_verificacao_nao_e_promovida_e_o_arquivo_nao_e_apagado(tmp_path, monkeypatch):
    c, repo = _base(tmp_path)
    try:
        real = bk.criar_backup

        def criar_e_corromper(repo_, pasta, **kw):
            manifesto = real(repo_, pasta, **kw)
            _corromper(manifesto.with_name(bk._ler_manifesto(manifesto).arquivo))    # a cópia sai ruim; o verificador real decide
            return manifesto

        monkeypatch.setattr(bk, "criar_backup", criar_e_corromper)
        antes = _estado(repo)
        res = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        monkeypatch.undo()
        assert not res.ok and res.nivel == "erro" and "NÃO passou na verificação" in res.mensagem and res.item is None
        assert _estado(repo) == antes
        r = ib.listar_backups(c.backups)
        assert r.ultima_valida is None and r.validas == 0 and len(r.invalidas) == 1      # fica na pasta, marcada como inválida
        assert len(_pares(c.backups)) == 2
    finally:
        repo.fechar()


def test_criar_backup_nao_usa_a_conexao_sqlite_da_sessao(tmp_path):
    c, repo = _base(tmp_path)
    try:
        conexao = repo._con
        repo._con = None                                                          # qualquer uso da conexão da sessão quebraria
        try:
            res = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        finally:
            repo._con = conexao
        assert res.ok
    finally:
        repo.fechar()


# ------------------------------------------------------------------------------------------------ painel da tela
def _painel(tmp_path, **kw):
    c, repo = _base(tmp_path)
    return c, repo, Pagina(width=1280), kw


def test_painel_estados_sem_backup_criacao_resultado_e_ultima_copia(tmp_path):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        try:
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
            assert "Conferindo" in p.estado_ultima.value and p.btn_criar.disabled is False
            await p.conferir()
            assert p.estado_ultima.value == "Nenhuma cópia válida encontrada. Crie a primeira agora." and not p.aviso.visible
            antes = _estado(repo)
            await p.criar()
            assert p.status.visible and p.status.color == tema.SUCESSO and "Cópia criada e verificada" in p.status.value
            assert p.estado_ultima.value.startswith("Última cópia válida: ") and p.ultima_valida is not None
            assert p.ultima_valida.arquivo in p.estado_ultima.value and not p.btn_criar.disabled and not p.em_andamento
            assert _estado(repo) == antes and len(_pares(c.backups)) == 2
            # orientação de cópia externa: o par de arquivos e a restauração fora da tela
            assert all(t in p.orientacao.value for t in (".sqlite", ".json", "outro disco", "técnico"))
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_clique_repetido_nao_cria_duas_copias_e_o_botao_fica_desabilitado_durante_a_operacao(tmp_path, monkeypatch):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        try:
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
            await asyncio.gather(p.criar(), p.criar(), p.criar())                 # três cliques quase juntos
            assert len([n for n in _pares(c.backups) if n.endswith(".sqlite")]) == 1
            assert p.status.color == tema.SUCESSO and not p.btn_criar.disabled
            # durante a operação: botão desabilitado e mensagem de andamento; o sucesso só vem depois
            porta, liberada = threading.Event(), threading.Event()
            real = ib.criar_backup_verificado
            chamadas = []

            def lenta(*a, **k):
                chamadas.append(1)
                porta.set()
                liberada.wait(5)
                return real(*a, **k)

            _entrada(repo)
            monkeypatch.setattr("casa_v2.tela_backup.criar_backup_verificado", lenta)
            tarefa = asyncio.create_task(p.criar())
            await asyncio.to_thread(porta.wait, 5)
            assert p.em_andamento and p.btn_criar.disabled and "Criando e verificando" in p.status.value
            assert p.status.color != tema.SUCESSO
            await p.criar()                                                       # outro clique durante a operação: ignorado
            liberada.set()
            await tarefa
            assert len(chamadas) == 1                                             # o mecanismo foi acionado uma única vez
            assert not p.em_andamento and not p.btn_criar.disabled and "Cópia criada e verificada" in p.status.value
            assert len([n for n in _pares(c.backups) if n.endswith(".sqlite")]) == 2
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_tentativa_que_falha_nao_substitui_a_ultima_copia_valida_mostrada(tmp_path):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        try:
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
            await p.criar()
            boa = p.ultima_valida
            assert boa is not None
            _entrada(repo)
            guardada = c.base / "backups_guardada"
            c.backups.rename(guardada)
            c.backups.write_text("arquivo no lugar da pasta", encoding="utf-8")
            await p.criar()
            assert p.status.color == tema.ALERTA and "pasta de backups" in p.status.value        # resultado DESTA tentativa
            assert p.ultima_valida == boa and boa.arquivo in p.estado_ultima.value               # a última válida é preservada
            assert "última leitura bem-sucedida" in p.estado_ultima.value and p.aviso.visible    # e o estado é identificado como antigo
            assert not p.btn_criar.disabled
            c.backups.unlink()
            guardada.rename(c.backups)
            await p.conferir()
            assert p.ultima_valida == boa and "última leitura" not in p.estado_ultima.value and not p.aviso.visible
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_copia_invalida_aparece_como_aviso_e_nao_vira_a_ultima_valida(tmp_path):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        try:
            relogios = iter([T1, T2])
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: next(relogios))
            await p.criar()
            boa = p.ultima_valida
            _entrada(repo)
            await p.criar()
            nova = p.ultima_valida
            assert nova != boa
            _corromper(c.backups / nova.arquivo)
            await p.conferir()
            assert p.ultima_valida == boa and p.aviso.visible and "INVÁLIDO" in p.aviso.value and nova.manifesto in p.aviso.value
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_reabertura_recupera_a_ultima_copia_sem_estado_em_memoria(tmp_path):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
        await p.criar()
        boa = p.ultima_valida
        repo.fechar()
        repo2 = RepositorioSqlite.abrir(c.banco)
        try:
            p2 = PainelBackup(Pagina(), repo2, c.backups)
            assert p2.ultima_valida is None
            await p2.conferir()
            assert p2.ultima_valida == boa and boa.arquivo in p2.estado_ultima.value
        finally:
            repo2.fechar()

    asyncio.run(fluxo())


def test_abrir_pasta_usa_o_mecanismo_injetado_e_trata_pasta_ausente_e_falha(tmp_path):
    async def fluxo():
        c, repo, pagina, _ = _painel(tmp_path)
        try:
            abertas = []
            p = PainelBackup(pagina, repo, c.backups, abrir_pasta=abertas.append)
            await p.abrir()
            assert abertas == [c.backups]
            p2 = PainelBackup(pagina, repo, tmp_path / "nao_existe", abrir_pasta=abertas.append)
            await p2.abrir()
            assert abertas == [c.backups] and "ainda não existe" in p2.status.value

            def quebra(pasta):
                raise OSError("sem explorador")

            p3 = PainelBackup(pagina, repo, c.backups, abrir_pasta=quebra)
            await p3.abrir()
            assert p3.status.color == tema.ALERTA and "Não foi possível abrir a pasta" in p3.status.value
        finally:
            repo.fechar()

    asyncio.run(fluxo())


# ------------------------------------------------------------------------------------------------ integração com a aplicação
def test_sistema_recebe_o_painel_so_com_a_pasta_da_sessao_e_o_inicio_fica_sem_backup(tmp_path, monkeypatch):
    async def fluxo():
        c, repo = _base(tmp_path)
        try:
            sem = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: HOJE)
            sem.montar()
            assert sem.painel_backup is None and len(sem.painel_inicio.conteudo.controls) == 1    # sem a pasta: nada de backup (D2: só o preparo; os atalhos são irmãos)
            assert "Esta sessão não tem pasta de backups configurada." in _textos_visiveis(sem.container_sistema.content)
            chamadas = []
            real = ib.listar_backups
            monkeypatch.setattr("casa_v2.tela_backup.listar_backups", lambda p: chamadas.append(p) or real(p))
            app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: HOJE, pasta_backups=c.backups)
            app.montar()
            assert app.painel_backup.pasta == c.backups
            assert [i.titulo for i in app.estrutura.itens] == ["Início", "Movimentações", "Pendências", "Cadastros", "Sistema"]
            assert len(ITENS_PRINCIPAIS) == 5
            # o painel saiu do Início por inteiro e existe uma instância só, em Sistema
            assert len(app.painel_inicio.conteudo.controls) == 1 and app.painel_inicio.atalhos not in app.painel_inicio.conteudo.controls
            assert app.painel_backup.conteudo not in list(_percorrer(app.painel_inicio.conteudo))
            assert "Backup e segurança" not in _textos_visiveis(app.painel_inicio.conteudo)
            assert not [x for x in _percorrer(app.painel_inicio.conteudo) if getattr(x, "content", None) == "Criar backup agora"]
            assert list(_percorrer(app.container_sistema.content)).count(app.painel_backup.conteudo) == 1
            assert "Backup e segurança" in _textos_visiveis(app.container_sistema.content)
            await app.selecionar_modulo(MODULO_SISTEMA)
            assert app.container_sistema.visible and not app.container_financeiro.visible and not app.container_funcionarios.visible
            assert app.page.title == "Casa do Leite · Sistema"
            instancia = app.painel_backup
            await app.painel_backup.conferir()
            n = len(chamadas)
            for modulo in (MODULO_INICIO, MODULO_SISTEMA, MODULO_MOVIMENTACOES, MODULO_SISTEMA, MODULO_INICIO):   # navegar não reconfere
                await app.selecionar_modulo(modulo)
                app.atualizar_consultas()
            assert len(chamadas) == n == 1 and app.painel_backup is instancia
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_navegar_durante_o_backup_nao_cancela_nem_dispara_de_novo_e_o_resultado_aparece_ao_voltar(tmp_path, monkeypatch):
    async def fluxo():
        c, repo = _base(tmp_path)
        try:
            app = AplicacaoCasaDoLeite(Pagina(), repo, hoje=lambda: HOJE, pasta_backups=c.backups)
            app.montar()
            p = app.painel_backup
            await p.conferir()
            porta, liberada, chamadas = threading.Event(), threading.Event(), []
            real = ib.criar_backup_verificado

            def lenta(*a, **k):
                chamadas.append(1)
                porta.set()
                liberada.wait(5)
                return real(*a, **k)

            monkeypatch.setattr("casa_v2.tela_backup.criar_backup_verificado", lenta)
            await app.selecionar_modulo(MODULO_SISTEMA)
            tarefa = asyncio.create_task(p.criar())
            await asyncio.to_thread(porta.wait, 5)
            for modulo in (MODULO_INICIO, MODULO_MOVIMENTACOES, MODULO_SISTEMA, MODULO_INICIO):  # o operador sai e volta no meio
                await app.selecionar_modulo(modulo)
                assert p.em_andamento and p.btn_criar.disabled and not tarefa.done()
            await app.selecionar_modulo(MODULO_SISTEMA)
            await p.criar()                                                         # clique ao voltar: ignorado
            liberada.set()
            await tarefa
            assert len(chamadas) == 1 and not p.em_andamento and not p.btn_criar.disabled
            assert p.ultima_valida is not None and "Cópia criada e verificada" in p.status.value
            assert len([n for n in _pares(c.backups) if n.endswith(".sqlite")]) == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_a_sessao_usa_a_pasta_de_backups_do_caminho_injetado(tmp_path):
    async def fluxo():
        c = caminhos_em(tmp_path / "injetado")
        pagina = Pagina()
        ini = Inicializador(pagina, c, hoje=lambda: HOJE)
        ini.iniciar()
        await ini.criar(None)                                                    # cria o banco novo no caminho injetado
        assert ini.app is not None and ini.app.painel_backup.pasta == c.backups == tmp_path / "injetado" / "backups"
        await ini.app.painel_backup.criar()
        assert ini.app.painel_backup.ultima_valida is not None
        assert [p.parent for p in c.backups.iterdir()] == [c.backups] * 2 and len(_pares(c.backups)) == 2
        ini.fechar_banco()

    asyncio.run(fluxo())


def test_modulos_nao_restauram_nem_apagam_nem_copiam_o_banco_vivo():
    import casa_v2
    raiz = Path(casa_v2.__file__).parent
    for nome in ("interface/backup.py", "tela_backup.py"):
        texto = (raiz / nome).read_text(encoding="utf-8")
        for proibido in ("sqlite3", "restaurar_backup", "unlink", "rmtree", "shutil", "copyfile", "os.remove", "float(",
                         "ServicoFinanceiro", "execute(", "VACUUM"):
            assert proibido not in texto, (nome, proibido)
    painel = (raiz / "tela_backup.py").read_text(encoding="utf-8")
    assert "Restaur" not in painel.replace("restauração é feita", "")           # não há botão nem fluxo de restauração na tela


# ------------------------------------------------------------------------------------------------ checkpoint M4: duplicidade e janela encerrada
def _par(pasta: Path, resultado):
    return pasta / resultado.item.arquivo, pasta / resultado.item.manifesto


def test_arquivo_existente_sem_manifesto_nao_e_tratado_como_copia_valida_nem_sobrescrito(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        arq, man = _par(c.backups, a)
        man.unlink()                                          # situação real: o arquivo ficou, o manifesto não foi gravado
        antes = {n: _sha(c.backups / n) for n in _pares(c.backups)}
        marcas = _estado(repo)
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert not b.ok and b.nivel == "erro" and b.item is None
        assert "incompleto" in b.mensagem and "suporte técnico" in b.mensagem and "Nenhuma cópia foi sobrescrita" in b.mensagem
        assert "Já existe uma cópia deste mesmo estado" not in b.mensagem
        assert {n: _sha(c.backups / n) for n in _pares(c.backups)} == antes and not man.exists()   # nada criado, reparado ou apagado
        resumo = ib.listar_backups(c.backups)
        assert resumo.ultima_valida is None and resumo.validas == 0 and resumo.invalidas == (arq.name,)
        assert _estado(repo) == marcas
    finally:
        repo.fechar()


def test_arquivo_existente_corrompido_com_manifesto_tambem_e_invalido_e_nao_e_promovido(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        arq, man = _par(c.backups, a)
        _corromper(arq)
        antes = {n: _sha(c.backups / n) for n in _pares(c.backups)}
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert not b.ok and b.nivel == "erro" and "suporte técnico" in b.mensagem
        assert {n: _sha(c.backups / n) for n in _pares(c.backups)} == antes
        assert ib.listar_backups(c.backups).ultima_valida is None
    finally:
        repo.fechar()


def test_copia_valida_de_outro_estado_nao_faz_a_duplicidade_invalida_parecer_valida(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        _entrada(repo)
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        _par(c.backups, b)[1].unlink()                        # a cópia do estado ATUAL ficou sem manifesto
        r = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T3)
        assert not r.ok and r.nivel == "erro" and "suporte técnico" in r.mensagem      # a cópia válida A é de outro estado
        assert ib.listar_backups(c.backups).ultima_valida == a.item
    finally:
        repo.fechar()


def test_copia_valida_do_estado_atual_segue_como_aviso_de_duplicidade_mesmo_com_outro_arquivo_invalido(tmp_path):
    c, repo = _base(tmp_path)
    try:
        a = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T1)
        (c.backups / "backup-g001-r00000001-aaaaaaaaaaaa.sqlite").write_bytes(b"lixo")     # um arquivo estranho, sem manifesto
        b = ib.criar_backup_verificado(repo, c.backups, relogio=lambda: T2)
        assert not b.ok and b.nivel == "aviso" and "mesmo estado" in b.mensagem
        assert ib.listar_backups(c.backups).ultima_valida == a.item
    finally:
        repo.fechar()


class _PaginaEncerravel(Pagina):
    """Página que recusa atualizações depois de encerrada, como uma janela fechada."""
    def __init__(self):
        super().__init__(width=1280)
        self.encerrada, self.recusadas = False, 0

    def update(self):
        if self.encerrada:
            self.recusadas += 1
            raise RuntimeError("sessão encerrada")


def test_janela_fechada_durante_o_backup_conclui_a_copia_sem_excecao_e_preserva_tudo(tmp_path, monkeypatch):
    async def fluxo():
        c, repo = _base(tmp_path)
        pagina = _PaginaEncerravel()
        try:
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
            porta, liberada = threading.Event(), threading.Event()
            real = ib.criar_backup_verificado

            def lenta(*a, **k):
                porta.set()
                liberada.wait(5)
                return real(*a, **k)

            monkeypatch.setattr("casa_v2.tela_backup.criar_backup_verificado", lenta)
            marcas = _estado(repo)
            tarefa = asyncio.create_task(p.criar())
            await asyncio.to_thread(porta.wait, 5)
            assert p.em_andamento and p.btn_criar.disabled
            pagina.encerrada = True                                              # a janela é fechada com a operação ativa
            await p.criar()                                                      # e um clique tardio continua ignorado
            liberada.set()
            await tarefa                                                         # nenhuma exceção chega à tarefa
            assert p.pagina_indisponivel and p.erro_pagina == "RuntimeError" and pagina.recusadas == 1
            assert not p.em_andamento and not p.btn_criar.disabled
            resumo = ib.listar_backups(c.backups)                                # a cópia foi concluída e verificada
            assert resumo.validas == 1 and resumo.ultima_valida is not None and p.ultima_valida == resumo.ultima_valida
            assert _estado(repo) == marcas
            await p.conferir()                                                   # depois de encerrada: nada mais é enviado
            assert pagina.recusadas == 1
        finally:
            repo.fechar()

    asyncio.run(fluxo())


def test_janela_fechada_nao_esconde_falha_real_do_backup(tmp_path):
    async def fluxo():
        c, repo = _base(tmp_path)
        pagina = _PaginaEncerravel()
        try:
            p = PainelBackup(pagina, repo, c.backups, relogio=lambda: T1)
            c.backups.rmdir()
            c.backups.write_text("arquivo no lugar da pasta", encoding="utf-8")   # falha real: a cópia não pode ser criada
            pagina.encerrada = True
            await p.criar()
            assert p.status.color == tema.ALERTA and "pasta de backups" in p.status.value   # a falha continua registrada
            assert p.ultima_valida is None and p.pagina_indisponivel and not p.em_andamento
        finally:
            repo.fechar()

    asyncio.run(fluxo())
