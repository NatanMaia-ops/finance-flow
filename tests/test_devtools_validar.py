"""Testes isolados da ferramenta de validacao de engenharia."""

import hashlib
import json
import os
import subprocess
import sys

from pathlib import Path

import pytest

from scripts import validar as v


@pytest.fixture
def nucleo(tmp_path, monkeypatch):
    arquivo = "protegido.py"
    caminho = tmp_path / arquivo
    caminho.write_bytes(b"conteudo original\n")

    blob = "a" * 40

    monkeypatch.setattr(v, "ROOT", tmp_path)
    monkeypatch.setattr(v, "PROTEGIDOS", {arquivo: blob})

    def git_falso(*args):
        if args[0] == "ls-files":
            return f"100644 {blob} 0\t{arquivo}"

        return blob

    monkeypatch.setattr(v, "git", git_falso)

    return arquivo, caminho, blob


def test_sha256(tmp_path):
    arquivo = tmp_path / "teste.txt"
    arquivo.write_bytes(b"abc")

    assert v.sha256(arquivo) == hashlib.sha256(b"abc").hexdigest()


def test_baseline_valida(nucleo):
    arquivo, caminho, _ = nucleo

    assert v.verificar_baseline() == {
        arquivo: v.sha256(caminho)
    }


def test_blob_versionado_incorreto(nucleo, monkeypatch):
    monkeypatch.setattr(
        v,
        "git",
        lambda *args: "b" * 40,
    )

    with pytest.raises(RuntimeError, match="Baseline protegida"):
        v.verificar_baseline()


def test_conteudo_local_incorreto(nucleo, monkeypatch):
    _, _, blob = nucleo

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: (
            f"100644 {blob} 0\tx"
            if args[0] == "ls-files"
            else blob if args[0] == "rev-parse" else "b" * 40
        ),
    )

    with pytest.raises(RuntimeError, match="Conteudo protegido"):
        v.verificar_baseline()


def test_indice_incorreto(nucleo, monkeypatch):
    _, _, blob = nucleo

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: (
            f"100644 {'b' * 40} 0\tx"
            if args[0] == "ls-files"
            else blob
        ),
    )

    with pytest.raises(RuntimeError, match="Indice protegido alterado"):
        v.verificar_baseline()


@pytest.mark.parametrize("saida", [
    "",                                  # ausente do indice
    "100644 " + "a" * 40 + " 1\tx",       # conflito (estagio 1)
    "100644 " + "a" * 40 + " 2\tx",
    "lixo",
    "100644 " + "a" * 40 + " 0\tx\n100644 " + "a" * 40 + " 0\ty",
])
def test_indice_ausente_ou_em_conflito(nucleo, monkeypatch, saida):
    _, _, blob = nucleo

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: saida if args[0] == "ls-files" else blob,
    )

    with pytest.raises(RuntimeError, match="Indice protegido"):
        v.verificar_baseline()


def test_conteudo_normalizado_usa_o_caminho_do_arquivo(nucleo, monkeypatch):
    arquivo, _, blob = nucleo
    chamadas = []

    def git_falso(*args):
        chamadas.append(args)

        if args[0] == "ls-files":
            return f"100644 {blob} 0\t{arquivo}"

        return blob

    monkeypatch.setattr(v, "git", git_falso)

    v.verificar_baseline()

    assert ("hash-object", f"--path={arquivo}", "--", arquivo) in chamadas


def test_integridade_preservada(nucleo):
    hashes = v.verificar_baseline()

    v.verificar_integridade(hashes)


def test_integridade_detecta_alteracao(nucleo):
    _, caminho, _ = nucleo

    hashes = v.verificar_baseline()
    caminho.write_bytes(b"conteudo alterado\n")

    with pytest.raises(RuntimeError, match="Arquivo alterado"):
        v.verificar_integridade(hashes)


def test_ambiente_isolado(tmp_path, monkeypatch):
    monkeypatch.setenv("CASA_DO_LEITE_DADOS", "dados-reais")
    monkeypatch.setenv("LOCALAPPDATA", "pasta-original")
    monkeypatch.setenv("CDL_ENGINE_ROOT", "motor-legado")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
    monkeypatch.setenv("PYTEST_PLUGINS", "plugin_externo")

    env = v.ambiente_isolado(tmp_path)

    assert env["CASA_DO_LEITE_DADOS"] == str(tmp_path / "dados")
    assert env["LOCALAPPDATA"] == str(tmp_path / "localappdata")

    assert (tmp_path / "dados").is_dir()
    assert (tmp_path / "localappdata").is_dir()

    assert "CDL_ENGINE_ROOT" not in env
    assert "PYTEST_ADDOPTS" not in env
    assert "PYTEST_PLUGINS" not in env

    assert os.environ["CASA_DO_LEITE_DADOS"] == "dados-reais"
    assert os.environ["LOCALAPPDATA"] == "pasta-original"


@pytest.mark.parametrize(
    "modo",
    ["completo", "rapido", "coleta"],
)
def test_comando_pytest(modo, tmp_path):
    comando = v.comando_pytest(modo, tmp_path)

    assert comando[:4] == [
        sys.executable, "-B", "-m", "pytest"
    ]

    assert str(tmp_path / "pytest") in comando

    if modo == "coleta":
        assert "--collect-only" in comando
        assert "--junitxml" not in comando
    else:
        assert "--collect-only" not in comando
        assert "--junitxml" in comando
        assert str(tmp_path / "junit.xml") in comando

    if modo == "rapido":
        assert comando[comando.index("-m", 4) + 1] == "not lento"
    else:
        assert "not lento" not in comando


@pytest.fixture
def execucao(tmp_path, monkeypatch):
    lab = tmp_path / "lab"
    lab.mkdir()

    monkeypatch.setattr(
        v.tempfile,
        "mkdtemp",
        lambda **kwargs: str(lab),
    )

    monkeypatch.setattr(
        v,
        "git",
        lambda *args: "commit-sintetico",
    )

    monkeypatch.setattr(
        v,
        "verificar_baseline",
        lambda: {"protegido.py": "hash-sintetico"},
    )

    monkeypatch.setattr(
        v,
        "verificar_integridade",
        lambda hashes: None,
    )

    return lab


def ler_relatorio(lab):
    return json.loads(
        (lab / "resultado.json").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize("codigo", [0, 1, 2, 3, 4, 5])
def test_propagacao_do_pytest(execucao, monkeypatch, codigo):
    def executar(comando, **kwargs):
        assert kwargs["check"] is False

        return subprocess.CompletedProcess(
            comando,
            codigo,
        )

    monkeypatch.setattr(v.subprocess, "run", executar)

    assert v.validar("completo") == codigo

    relatorio = ler_relatorio(execucao)

    assert relatorio["baseline"] == "PASS"
    assert relatorio["integridade"] == "PASS"
    assert relatorio["pytest_exit_code"] == codigo
    assert relatorio["exit_code"] == codigo


def test_modo_integridade_nao_executa_pytest(
    execucao, monkeypatch
):
    def proibido(*args, **kwargs):
        pytest.fail("Pytest nao deveria ser executado")

    monkeypatch.setattr(v.subprocess, "run", proibido)

    assert v.validar("integridade") == 0

    relatorio = ler_relatorio(execucao)

    assert relatorio["pytest_exit_code"] is None


def test_baseline_invalida_impede_execucao(
    execucao, monkeypatch
):
    def falhar():
        raise RuntimeError("Baseline invalida")

    def proibido(*args, **kwargs):
        pytest.fail("Pytest nao deveria ser executado")

    monkeypatch.setattr(v, "verificar_baseline", falhar)
    monkeypatch.setattr(v.subprocess, "run", proibido)

    assert v.validar("completo") == 1

    relatorio = ler_relatorio(execucao)

    assert relatorio["exit_code"] == 1
    assert relatorio["baseline"] != "PASS"
    assert relatorio["pytest_exit_code"] is None


def test_falha_de_integridade_reprova_validacao(
    execucao, monkeypatch
):
    monkeypatch.setattr(
        v.subprocess,
        "run",
        lambda comando, **kwargs:
            subprocess.CompletedProcess(comando, 0),
    )

    def falhar(hashes):
        raise RuntimeError("Integridade comprometida")

    monkeypatch.setattr(v, "verificar_integridade", falhar)

    assert v.validar("completo") == 1

    relatorio = ler_relatorio(execucao)

    assert relatorio["pytest_exit_code"] == 0
    assert relatorio["integridade"] == "FAIL"
    assert relatorio["exit_code"] == 1


def test_interrupcao_registra_relatorio(execucao, monkeypatch):
    def interromper(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        v.subprocess,
        "run",
        interromper,
    )

    assert v.validar("completo") == 130

    relatorio = ler_relatorio(execucao)

    assert relatorio["exit_code"] == 130
    assert relatorio["integridade"] == "PASS"


# =================================================================== repositorio Git real
# Repositorio temporario com o mesmo .gitattributes (text=auto e -text nos literais).


def _git(repo, *args, check=True):
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.fixture
def repo_real(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()

    vazio = tmp_path / "gitconfig-vazio"
    vazio.write_text("", encoding="utf-8")

    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(vazio))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "teste")
    _git(repo, "config", "user.email", "teste@example.invalid")
    _git(repo, "config", "core.autocrlf", "false")

    (repo / ".gitattributes").write_bytes(
        b"* text=auto\nliteral.py -text\n"
    )
    (repo / "literal.py").write_bytes(b"linha 1\r\nlinha 2\r\n")
    (repo / "texto.py").write_bytes(b"linha 1\nlinha 2\n")

    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")

    blobs = {
        arquivo: _git(repo, "rev-parse", f"HEAD:{arquivo}").stdout.strip()
        for arquivo in ("literal.py", "texto.py")
    }

    monkeypatch.setattr(v, "ROOT", repo)
    monkeypatch.setattr(v, "PROTEGIDOS", blobs)

    return repo


def test_git_real_arvore_limpa_e_baseline_valida(repo_real):
    assert v.alteracoes_na_arvore() == []

    hashes = v.verificar_baseline()

    assert set(hashes) == {"literal.py", "texto.py"}

    v.verificar_arvore_limpa("agora")


def test_git_real_arvore_suja_e_detectada(repo_real):
    (repo_real / "novo.txt").write_text("x", encoding="utf-8")

    assert v.alteracoes_na_arvore() == ["?? novo.txt"]

    with pytest.raises(RuntimeError, match="Working tree alterada agora"):
        v.verificar_arvore_limpa("agora")

    (repo_real / "novo.txt").unlink()

    v.verificar_arvore_limpa("agora")


def test_git_real_checkout_com_crlf_do_windows_nao_e_alteracao(repo_real):
    """Simula o checkout do Windows (autocrlf=true): texto vira CRLF, literal fica intacto."""
    _git(repo_real, "config", "core.autocrlf", "true")
    (repo_real / "texto.py").unlink()
    (repo_real / "literal.py").unlink()
    _git(repo_real, "checkout", "--", ".")

    assert (repo_real / "texto.py").read_bytes() == b"linha 1\r\nlinha 2\r\n"
    assert (repo_real / "literal.py").read_bytes() == b"linha 1\r\nlinha 2\r\n"
    assert v.alteracoes_na_arvore() == []

    commit = v.git("rev-parse", "HEAD")
    hashes = v.verificar_baseline()  # normalizado: nao levanta

    # o hash FISICO e o do arquivo em CRLF (e o que ele mede)
    assert hashes["texto.py"] == hashlib.sha256(b"linha 1\r\nlinha 2\r\n").hexdigest()

    v.verificar_final(commit, hashes, ci=True)


def test_git_real_crlf_em_texto_normaliza_para_o_mesmo_blob(repo_real):
    """Mesmo sem autocrlf, text=auto normaliza: o blob calculado e o do HEAD."""
    (repo_real / "texto.py").write_bytes(b"linha 1\r\nlinha 2\r\n")

    v.verificar_baseline()  # nao levanta


def test_git_real_crlf_em_arquivo_literal_e_alteracao(repo_real):
    """-text: nenhuma conversao; LF no lugar de CRLF e mudanca de conteudo."""
    (repo_real / "literal.py").write_bytes(b"linha 1\nlinha 2\n")

    with pytest.raises(RuntimeError, match="Conteudo protegido alterado: literal.py"):
        v.verificar_baseline()


def test_git_real_arquivo_literal_preservado_com_crlf_passa(repo_real):
    # o estado original do literal (CRLF) e o esperado
    hashes = v.verificar_baseline()

    assert hashes["literal.py"] == hashlib.sha256(
        b"linha 1\r\nlinha 2\r\n"
    ).hexdigest()


def test_git_real_alteracao_de_conteudo_na_working_tree(repo_real):
    (repo_real / "texto.py").write_bytes(b"linha 1\nlinha alterada\n")

    with pytest.raises(RuntimeError, match="Conteudo protegido alterado: texto.py"):
        v.verificar_baseline()


def test_git_real_alteracao_no_indice_com_working_tree_restaurada(repo_real):
    """git add da alteracao e restauracao do arquivo: so o indice diverge."""
    arquivo = repo_real / "texto.py"
    original = arquivo.read_bytes()

    arquivo.write_bytes(b"outra\n")
    _git(repo_real, "add", "texto.py")
    arquivo.write_bytes(original)

    with pytest.raises(RuntimeError, match="Indice protegido alterado: texto.py"):
        v.verificar_baseline()


def test_git_real_commit_novo_muda_o_head_e_a_baseline(repo_real):
    (repo_real / "texto.py").write_bytes(b"outra\n")
    _git(repo_real, "commit", "-q", "-am", "altera")

    with pytest.raises(RuntimeError, match="Baseline protegida alterada: texto.py"):
        v.verificar_baseline()


def test_git_real_arquivo_protegido_removido_do_indice(repo_real):
    _git(repo_real, "rm", "-q", "--cached", "texto.py")

    with pytest.raises(RuntimeError, match="Indice protegido ausente"):
        v.verificar_baseline()


def test_git_real_verificacao_final(repo_real):
    commit = v.git("rev-parse", "HEAD")
    hashes = v.verificar_baseline()

    v.verificar_final(commit, hashes, ci=True)  # tudo igual

    (repo_real / "scratch.txt").write_text("x", encoding="utf-8")

    v.verificar_final(commit, hashes, ci=False)  # local: arvore suja permitida

    with pytest.raises(RuntimeError, match="durante a validacao"):
        v.verificar_final(commit, hashes, ci=True)

    (repo_real / "scratch.txt").unlink()

    (repo_real / "novo.txt").write_text("y", encoding="utf-8")
    _git(repo_real, "add", "novo.txt")
    _git(repo_real, "commit", "-q", "-m", "novo")

    with pytest.raises(RuntimeError, match="HEAD alterado"):
        v.verificar_final(commit, hashes, ci=False)


def test_git_real_protegido_alterado_durante_a_execucao(repo_real):
    commit = v.git("rev-parse", "HEAD")
    hashes = v.verificar_baseline()

    (repo_real / "literal.py").write_bytes(b"mudou\r\n")

    with pytest.raises(RuntimeError, match="Conteudo protegido alterado"):
        v.verificar_final(commit, hashes, ci=False)


# =================================================================== diretorio de relatorios


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    lab = tmp_path / "lab"
    repo.mkdir()
    lab.mkdir()

    monkeypatch.setattr(v, "ROOT", repo)
    monkeypatch.delenv("CASA_DO_LEITE_DADOS", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    return tmp_path, repo, lab


def test_relatorios_padrao_usa_o_laboratorio(pastas):
    _, _, lab = pastas

    assert v.preparar_relatorios(None, lab) == lab


def test_relatorios_diretorio_novo_e_criado(pastas):
    base, _, lab = pastas
    destino = base / "saida" / "validador"

    resultado = v.preparar_relatorios(destino, lab)

    assert resultado.is_dir()
    assert resultado == Path(os.path.realpath(destino))


def test_relatorios_diretorio_vazio_e_aceito(pastas):
    base, _, lab = pastas
    (base / "vazio").mkdir()

    assert v.preparar_relatorios(base / "vazio", lab).is_dir()


@pytest.mark.parametrize("conteudo", ["arquivo", "pasta"])
def test_relatorios_diretorio_nao_vazio_e_recusado(pastas, conteudo):
    base, _, lab = pastas
    destino = base / "usado"
    destino.mkdir()

    if conteudo == "arquivo":
        (destino / "a.txt").write_text("x", encoding="utf-8")
    else:
        (destino / "sub").mkdir()

    with pytest.raises(v.ErroRelatorios, match="novo ou vazio"):
        v.preparar_relatorios(destino, lab)


def test_relatorios_caminho_de_arquivo_e_recusado(pastas):
    base, _, lab = pastas
    (base / "arquivo").write_text("x", encoding="utf-8")

    with pytest.raises(v.ErroRelatorios, match="novo ou vazio"):
        v.preparar_relatorios(base / "arquivo", lab)


def test_relatorios_caminho_relativo_e_recusado(pastas):
    _, _, lab = pastas

    with pytest.raises(v.ErroRelatorios, match="absoluto"):
        v.preparar_relatorios("relativo/saida", lab)


@pytest.mark.parametrize("onde", [
    "repo", "repo/sub", "lab", "lab/pytest", "lab/dados", "lab/localappdata",
])
def test_relatorios_em_repositorio_ou_laboratorio_e_recusado(pastas, onde):
    base, _, lab = pastas

    with pytest.raises(v.ErroRelatorios, match="nao permitido"):
        v.preparar_relatorios(base / onde, lab)

    assert not (base / onde).exists() or onde in ("repo", "lab")


def test_relatorios_pai_do_repositorio_e_recusado(pastas):
    base, _, lab = pastas

    with pytest.raises(v.ErroRelatorios, match="nao permitido"):
        v.preparar_relatorios(base, lab)


def test_relatorios_nunca_em_caminhos_de_dados(pastas, monkeypatch):
    base, _, lab = pastas
    dados = base / "dados-do-ambiente"
    local = base / "perfil"

    monkeypatch.setenv("CASA_DO_LEITE_DADOS", str(dados))
    monkeypatch.setenv("LOCALAPPDATA", str(local))

    for destino in (
        dados,
        dados / "relatorios",
        local / "Casa do Leite",
        local / "Casa do Leite" / "relatorios",
    ):
        with pytest.raises(v.ErroRelatorios, match="nao permitido"):
            v.preparar_relatorios(destino, lab)

    # nada foi criado nos caminhos proibidos
    assert not dados.exists() and not local.exists()

    # fora deles, ate dentro do perfil, e aceito
    assert v.preparar_relatorios(local / "outra", lab).is_dir()


def test_relatorios_comparacao_ignora_caixa_no_windows(pastas, monkeypatch):
    base, _, lab = pastas
    monkeypatch.setenv("CASA_DO_LEITE_DADOS", str(base / "Dados"))

    if os.name != "nt":
        pytest.skip("caixa so e ignorada no Windows")

    with pytest.raises(v.ErroRelatorios, match="nao permitido"):
        v.preparar_relatorios(base / "dados" / "x", lab)


def test_relatorios_erro_de_criacao_nao_vaza_caminho(pastas, monkeypatch):
    base, _, lab = pastas

    def negado(self, *a, **k):
        raise PermissionError("segredo-no-caminho")

    monkeypatch.setattr(Path, "mkdir", negado)

    with pytest.raises(v.ErroRelatorios) as exc:
        v.preparar_relatorios(base / "novo", lab)

    assert "PermissionError" in str(exc.value)
    assert "segredo" not in str(exc.value)


def test_comando_pytest_com_relatorios_externos(tmp_path):
    lab = tmp_path / "lab"
    rel = tmp_path / "rel"

    comando = v.comando_pytest("completo", lab, rel)

    assert comando[comando.index("--junitxml") + 1] == str(rel / "junit.xml")
    assert comando[comando.index("--basetemp") + 1] == str(lab / "pytest")


def test_comando_pytest_padrao_local_inalterado(tmp_path):
    comando = v.comando_pytest("completo", tmp_path)

    assert comando[comando.index("--junitxml") + 1] == str(tmp_path / "junit.xml")


# =================================================================== validar() com CI e relatorios


@pytest.fixture
def ci_exec(tmp_path, monkeypatch):
    """Git e verificacoes simulados e controlaveis; pytest nao roda."""
    lab = tmp_path / "lab"
    lab.mkdir()
    rel = tmp_path / "relatorios" / "validador"

    estado = {
        "head": "c" * 40,
        "status": "",
        "pos": {},                 # efeitos aplicados quando o pytest "roda"
        "chamadas": [],
    }

    monkeypatch.setattr(v, "ROOT", tmp_path / "repo")
    monkeypatch.setattr(v.tempfile, "mkdtemp", lambda **kw: str(lab))
    monkeypatch.delenv("CASA_DO_LEITE_DADOS", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    def git_falso(*args):
        if args[:2] == ("rev-parse", "HEAD"):
            return estado["head"]

        if args[:2] == ("status", "--porcelain"):
            return estado["status"]

        raise AssertionError(f"git inesperado: {args}")

    monkeypatch.setattr(v, "git", git_falso)
    monkeypatch.setattr(
        v, "verificar_baseline", lambda: {"p.py": "h"}
    )
    monkeypatch.setattr(v, "verificar_integridade", lambda h: None)
    monkeypatch.setattr(v, "ambiente_isolado", lambda lab: {})

    def pytest_falso(comando, **kw):
        estado["chamadas"].append(comando)

        for chave, valor in estado["pos"].items():
            estado[chave] = valor

        return subprocess.CompletedProcess(comando, estado.get("codigo", 0))

    monkeypatch.setattr(v.subprocess, "run", pytest_falso)

    estado["lab"] = lab
    estado["rel"] = rel

    return estado


def _ler(pasta):
    return json.loads((pasta / "resultado.json").read_text(encoding="utf-8"))


def test_relatorios_externos_recebem_json_e_junit(ci_exec):
    assert v.validar("completo", relatorios=ci_exec["rel"]) == 0

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["relatorios_externos"] is True
    assert relatorio["exit_code"] == 0
    assert not (ci_exec["lab"] / "resultado.json").exists()

    comando = ci_exec["chamadas"][0]

    assert comando[comando.index("--junitxml") + 1] == str(ci_exec["rel"] / "junit.xml")
    assert comando[comando.index("--basetemp") + 1] == str(ci_exec["lab"] / "pytest")


def test_comportamento_local_padrao_preservado(ci_exec):
    ci_exec["status"] = " M arquivo-de-desenvolvimento.py"

    assert v.validar("completo") == 0  # local: arvore suja e permitida

    relatorio = _ler(ci_exec["lab"])

    assert relatorio["ci"] is False
    assert relatorio["relatorios_externos"] is False
    assert relatorio["working_tree_limpa"] is False
    assert relatorio["verificacao_final"] == "PASS"


def test_suite_executa_uma_unica_vez(ci_exec):
    v.validar("completo", ci=True, relatorios=ci_exec["rel"])

    assert len(ci_exec["chamadas"]) == 1


def test_ci_aceita_arvore_limpa(ci_exec):
    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == 0

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["ci"] is True
    assert relatorio["working_tree_limpa"] is True
    assert relatorio["baseline"] == "PASS"
    assert relatorio["integridade"] == "PASS"
    assert relatorio["verificacao_final"] == "PASS"


def test_ci_arvore_suja_no_inicio_nao_executa_a_suite(ci_exec):
    ci_exec["status"] = "?? lixo.txt"

    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == 1

    relatorio = _ler(ci_exec["rel"])

    assert ci_exec["chamadas"] == []
    assert "Working tree alterada antes" in relatorio["erro"]
    assert relatorio["pytest_exit_code"] is None
    assert relatorio["exit_code"] == 1


def test_ci_arvore_suja_depois_da_suite_reprova_mesmo_com_testes_verdes(ci_exec):
    ci_exec["pos"] = {"status": "?? gerado-pelos-testes.txt"}

    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == 1

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["pytest_exit_code"] == 0
    assert relatorio["integridade"] == "PASS"
    assert relatorio["verificacao_final"] == "FAIL"
    assert "Working tree alterada durante" in relatorio["erro_verificacao_final"]
    assert relatorio["exit_code"] == 1


def test_local_arvore_suja_depois_da_suite_nao_reprova(ci_exec):
    ci_exec["pos"] = {"status": "?? gerado.txt"}

    assert v.validar("completo", relatorios=ci_exec["rel"]) == 0


def test_head_alterado_durante_a_suite_reprova(ci_exec):
    ci_exec["pos"] = {"head": "d" * 40}

    assert v.validar("completo", relatorios=ci_exec["rel"]) == 1

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["verificacao_final"] == "FAIL"
    assert "HEAD alterado" in relatorio["erro_verificacao_final"]


def test_commit_esperado_diferente_nao_executa_a_suite(ci_exec):
    assert v.validar(
        "completo", ci=True, relatorios=ci_exec["rel"],
        commit_esperado="e" * 40,
    ) == 1

    assert ci_exec["chamadas"] == []
    assert "commit esperado" in _ler(ci_exec["rel"])["erro"]


def test_commit_esperado_igual_passa(ci_exec):
    assert v.validar(
        "completo", ci=True, relatorios=ci_exec["rel"],
        commit_esperado="c" * 40,
    ) == 0


def test_protegidos_divergentes_no_estado_final_reprovam(ci_exec, monkeypatch):
    chamadas = []

    def baseline():
        chamadas.append(1)
        return {"p.py": "h"} if len(chamadas) == 1 else {"p.py": "outro"}

    monkeypatch.setattr(v, "verificar_baseline", baseline)

    assert v.validar("completo", relatorios=ci_exec["rel"]) == 1

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["baseline"] == "PASS"
    assert relatorio["verificacao_final"] == "FAIL"
    assert len(chamadas) == 2


@pytest.mark.parametrize("codigo", [1, 2, 5])
def test_verificacoes_rodam_mesmo_apos_falha_dos_testes(ci_exec, monkeypatch, codigo):
    ci_exec["codigo"] = codigo
    verificadas = []

    monkeypatch.setattr(v, "verificar_integridade", lambda h: verificadas.append(h))

    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == codigo

    relatorio = _ler(ci_exec["rel"])

    assert verificadas == [{"p.py": "h"}]
    assert relatorio["integridade"] == "PASS"
    assert relatorio["verificacao_final"] == "PASS"
    assert relatorio["pytest_exit_code"] == codigo


def test_falha_parcial_registra_cada_verificacao_separadamente(ci_exec, monkeypatch):
    ci_exec["codigo"] = 3
    ci_exec["pos"] = {"head": "d" * 40}

    def integridade(h):
        raise RuntimeError("fisico alterado")

    monkeypatch.setattr(v, "verificar_integridade", integridade)

    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == 1

    relatorio = _ler(ci_exec["rel"])

    assert relatorio["pytest_exit_code"] == 3
    assert relatorio["integridade"] == "FAIL"
    assert relatorio["verificacao_final"] == "FAIL"
    assert "fisico alterado" in relatorio["erro_integridade"]
    assert "HEAD alterado" in relatorio["erro_verificacao_final"]
    assert relatorio["exit_code"] == 1


def test_diretorio_de_relatorios_invalido_nao_executa_nada(ci_exec, capsys):
    (ci_exec["rel"].parent).mkdir(parents=True)
    ci_exec["rel"].mkdir()
    (ci_exec["rel"] / "antigo.json").write_text("{}", encoding="utf-8")

    assert v.validar("completo", ci=True, relatorios=ci_exec["rel"]) == 2

    saida = capsys.readouterr()

    assert ci_exec["chamadas"] == []
    assert "ERRO_RELATORIOS" in saida.err
    assert "VALIDACAO_EXIT_CODE: 2" in saida.out
    assert not (ci_exec["lab"] / "resultado.json").exists()
    assert (ci_exec["rel"] / "antigo.json").read_text(encoding="utf-8") == "{}"


def test_erro_ao_gravar_o_relatorio_reprova_testes_verdes(ci_exec, monkeypatch, capsys):
    original = Path.write_text

    def negado(self, *a, **k):
        if self.name == "resultado.json":
            raise OSError("disco cheio")

        return original(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", negado)

    assert v.validar("completo", relatorios=ci_exec["rel"]) == 1

    saida = capsys.readouterr()

    assert "ERRO_RELATORIO: OSError" in saida.err
    assert "VALIDACAO_EXIT_CODE: 1" in saida.out
    assert '"exit_code": 1' in saida.out


def test_erro_ao_gravar_o_relatorio_preserva_o_codigo_do_pytest(ci_exec, monkeypatch):
    ci_exec["codigo"] = 4
    original = Path.write_text

    def negado(self, *a, **k):
        if self.name == "resultado.json":
            raise OSError("disco cheio")

        return original(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", negado)

    assert v.validar("completo", relatorios=ci_exec["rel"]) == 4


def test_modo_integridade_com_relatorios_e_ci(ci_exec):
    assert v.validar("integridade", ci=True, relatorios=ci_exec["rel"]) == 0

    assert ci_exec["chamadas"] == []
    assert _ler(ci_exec["rel"])["verificacao_final"] == "PASS"


def test_relatorio_nao_contem_caminhos_de_dados_nem_credenciais(ci_exec):
    v.validar("completo", ci=True, relatorios=ci_exec["rel"])

    texto = (ci_exec["rel"] / "resultado.json").read_text(encoding="utf-8")

    for proibido in ("localappdata", "dados", "token", "cookie", "://"):
        assert proibido not in texto.lower()


# =================================================================== linha de comando


def test_cli_repassa_os_argumentos(monkeypatch):
    recebido = {}

    def falso(modo, **kw):
        recebido.update(kw, modo=modo)
        return 0

    monkeypatch.setattr(v, "validar", falso)

    codigo = v.principal([
        "--modo", "completo", "--ci",
        "--relatorios", "C:/x/rel", "--commit-esperado", "a" * 40,
    ])

    assert codigo == 0
    assert recebido == {
        "modo": "completo", "ci": True,
        "relatorios": "C:/x/rel", "commit_esperado": "a" * 40,
    }


def test_cli_padrao_e_local(monkeypatch):
    recebido = {}

    monkeypatch.setattr(
        v, "validar", lambda modo, **kw: recebido.update(kw, modo=modo) or 0
    )

    v.principal([])

    assert recebido == {
        "modo": "completo", "ci": False,
        "relatorios": None, "commit_esperado": None,
    }


@pytest.mark.parametrize("sha", ["", "abc", "A" * 40, "g" * 40, "a" * 39, "a" * 41, "١" * 40])
def test_cli_commit_esperado_invalido(monkeypatch, sha):
    monkeypatch.setattr(v, "validar", lambda *a, **k: pytest.fail("nao deve validar"))

    with pytest.raises(SystemExit) as exc:
        v.principal(["--commit-esperado", sha])

    assert exc.value.code == 2


def test_cli_propaga_o_codigo_de_saida(monkeypatch):
    monkeypatch.setattr(v, "validar", lambda *a, **k: 7)

    assert v.principal([]) == 7


def test_cli_real_integridade_com_relatorios_novos(tmp_path):
    """Verificacao real (repositorio real, sem pytest): protegidos e relatorio gravado."""
    destino = tmp_path / "relatorios"

    resultado = subprocess.run(
        [
            sys.executable, "-B", str(v.ROOT / "scripts" / "validar.py"),
            "--modo", "integridade", "--relatorios", str(destino),
        ],
        cwd=v.ROOT, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"}, timeout=120,
    )

    assert resultado.returncode == 0, resultado.stdout[-500:] + resultado.stderr[-300:]
    assert "PROTECTED_BASELINE: PASS" in resultado.stdout
    assert "FINAL_STATE: PASS" in resultado.stdout

    relatorio = json.loads((destino / "resultado.json").read_text(encoding="utf-8"))

    assert relatorio["verificacao_final"] == "PASS"
    assert [p.name for p in destino.iterdir()] == ["resultado.json"]


def test_cli_real_relatorios_invalido_retorna_2(tmp_path):
    resultado = subprocess.run(
        [
            sys.executable, "-B", str(v.ROOT / "scripts" / "validar.py"),
            "--modo", "integridade", "--relatorios", "relativo",
        ],
        cwd=v.ROOT, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"}, timeout=120,
    )

    assert resultado.returncode == 2
    assert "ERRO_RELATORIOS" in resultado.stderr
