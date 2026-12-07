"""Funções puras do instalador e do montador do pacote Web local (M5.1-F). Sem rede, sem pip, sem PowerShell, sem dados."""
import hashlib
import re
from pathlib import Path

import pytest

from web_local import instalar, iniciar_web, montar_pacote


def _manifesto(pasta: Path, arquivos: dict):
    linhas = []
    for rel, conteudo in arquivos.items():
        f = pasta / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(conteudo)
        linhas.append(f"{hashlib.sha256(conteudo).hexdigest()}  {rel}")
    (pasta / "MANIFESTO.sha256").write_text("\n".join(linhas) + "\n", encoding="utf-8")


def test_manifesto_integro(tmp_path):
    _manifesto(tmp_path, {"src/a.py": b"1", "web_local/b.txt": b"2"})
    assert instalar.conferir_manifesto(tmp_path) == (2, [])


def test_manifesto_detecta_alteracao_ausencia_e_falta_do_manifesto(tmp_path):
    _manifesto(tmp_path, {"src/a.py": b"1", "web_local/b.txt": b"2"})
    (tmp_path / "src/a.py").write_bytes(b"alterado")
    (tmp_path / "web_local/b.txt").unlink()
    ok, problemas = instalar.conferir_manifesto(tmp_path)
    assert ok == 0 and sorted(problemas) == ["AUSENTE web_local/b.txt", "DIFERENTE src/a.py"]
    vazio = tmp_path / "vazio"
    vazio.mkdir()
    assert instalar.conferir_manifesto(vazio) == (0, ["MANIFESTO.sha256 ausente"])


def test_destino_nao_pode_ficar_na_pasta_dos_dados(tmp_path):
    dados = tmp_path / "Casa do Leite"
    assert instalar.destino_valido(dados, dados)
    assert instalar.destino_valido(dados / "app", dados)
    assert instalar.destino_valido(dados / "a" / "b", dados)
    assert instalar.destino_valido(tmp_path / "Programs" / "CasaDoLeiteWeb", dados) is None
    assert instalar.destino_valido(tmp_path / "Casa do Leite 2", dados) is None   # prefixo textual não é "dentro"


def test_pasta_de_dados_padrao_vem_do_localappdata():
    assert instalar.pasta_dados_padrao({"LOCALAPPDATA": "X:/L"}) == Path("X:/L") / "Casa do Leite"


def test_varredura_reprova_dados_backup_e_caminho_da_maquina(tmp_path):
    (tmp_path / "web_local").mkdir()
    (tmp_path / "web_local" / "ok.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "web_local" / "tela_backup.py").write_text("y = 2\n", encoding="utf-8")   # .py com a palavra backup é código
    assert montar_pacote.varrer(tmp_path) == []
    (tmp_path / "financeiro.sqlite3").write_bytes(b"")
    (tmp_path / "backup-1.zip").write_bytes(b"")
    (tmp_path / "web_local" / "ruim.py").write_text("p = " + chr(34) + "C:" + chr(92) + "Projetos" + chr(92) + "x" + chr(34) + "\n", encoding="utf-8")
    (tmp_path / "web_local" / "dados.md").write_text("veja dados_sinteticos\n", encoding="utf-8")
    ruins = montar_pacote.varrer(tmp_path)
    assert len(ruins) == 4 and any("financeiro.sqlite3" in r for r in ruins) and any("ruim.py" in r for r in ruins)


def test_varredura_ignora_marcas_dentro_de_licencas(tmp_path):
    lic = tmp_path / "web_local" / "licencas"
    lic.mkdir(parents=True)
    (lic / "x.md").write_text("natan\n", encoding="utf-8")
    assert montar_pacote.varrer(tmp_path) == []


def test_montar_recusa_saida_dentro_do_repositorio_ou_nao_vazia(tmp_path):
    with pytest.raises(SystemExit):
        montar_pacote.montar(montar_pacote.REPO / "saida_x")
    cheia = tmp_path / "cheia"
    cheia.mkdir()
    (cheia / "a").write_text("x")
    with pytest.raises(SystemExit):
        montar_pacote.montar(cheia)


def test_o_pacote_montado_nao_leva_ferramentas_nem_ps1_e_passa_na_propria_conferencia(tmp_path):
    saida = tmp_path / "pkg"
    n, h = montar_pacote.montar(saida)
    nomes = {p.name for p in saida.rglob("*") if p.is_file()}
    assert not (nomes & montar_pacote.FORA_DO_PACOTE)
    assert not any(n.endswith(".ps1") for n in nomes)
    assert {"instalar.py", "iniciar_web.py", "guarda.py", "requirements-web.txt", "MANIFESTO.sha256"} <= nomes
    assert instalar.conferir_manifesto(saida) == (n, [])
    assert montar_pacote.varrer(saida) == []


def test_requirements_web_fixa_versao_e_hash_em_todos_os_pacotes():
    texto = (montar_pacote.REPO / "web_local" / "requirements-web.txt").read_text(encoding="utf-8")
    pacotes = [l for l in texto.splitlines() if "==" in l and not l.startswith("#")]
    hashes = [l for l in texto.splitlines() if "--hash=sha256:" in l]
    assert len(pacotes) == len(hashes) == 28
    assert all(len(l.split("sha256:")[1]) == 64 for l in hashes)


def test_nenhum_arquivo_de_distribuicao_usa_bypass_ou_unblock():
    web = montar_pacote.REPO / "web_local"
    q = chr(34)
    proibidos = (q + "-ExecutionPolicy" + q, q + "Bypass" + q, "Set-ExecutionPolicy", q + "Unblock-File" + q)
    for f in list(web.glob("*.py")) + list(web.glob("*.md")):
        if f.name in ("mutacao_guarda.py", "LEIA-ME_INSTALACAO.md"):
            continue  # o LEIA-ME só cita os nomes para dizer que não são usados (conferido abaixo)
        assert not any(p in f.read_text(encoding="utf-8") for p in proibidos), f.name
    leia = (web / "LEIA-ME_INSTALACAO.md").read_text(encoding="utf-8")
    assert "powershell -NoProfile -ExecutionPolicy" not in leia.lower() and "-executionpolicy bypass" not in leia.lower()


@pytest.mark.parametrize("codigo,trecho", [(0, None), (2, "já está aberto"), (3, "não abriu a tempo"), (1, "código 1"), (7, "código 7")])
def test_mensagem_por_codigo_de_saida(codigo, trecho):
    m = iniciar_web.mensagem_para_codigo(codigo)
    assert (m is None) if trecho is None else (trecho in m)


def test_aviso_grafico_pede_primeiro_plano_para_nao_abrir_atras_do_navegador(monkeypatch):
    """Segundo clique no atalho: a caixa "já está aberto" tem de vir para a frente (sonda no Windows Sandbox, 07/12/2026)."""
    import ctypes
    import sys
    import types
    chamadas = []
    falso = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=lambda *a: chamadas.append(a) or 1))
    monkeypatch.setattr(ctypes, "windll", falso, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    iniciar_web.avisar("texto sintetico")
    assert len(chamadas) == 1 and chamadas[0][1] == "texto sintetico"
    flags = chamadas[0][3]
    assert flags & 0x40                      # ícone de informação, como antes
    assert flags & 0x10000                   # MB_SETFOREGROUND
    assert flags & 0x40000                   # MB_TOPMOST


def _arquivos_e_hashes(pasta: Path) -> dict:
    return {p.relative_to(pasta).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(pasta.rglob("*")) if p.is_file()}


def test_o_pacote_leva_o_license_da_raiz_byte_a_byte_e_o_lista_no_manifesto(tmp_path):
    saida = tmp_path / "pkg"
    n, _ = montar_pacote.montar(saida)
    origem = montar_pacote.REPO / "LICENSE"
    assert origem.is_file()
    assert (saida / "LICENSE").read_bytes() == origem.read_bytes()
    linhas = (saida / "MANIFESTO.sha256").read_text(encoding="utf-8").splitlines()
    assert f"{hashlib.sha256(origem.read_bytes()).hexdigest()}  LICENSE" in linhas
    assert instalar.conferir_manifesto(saida) == (n, [])


def test_o_pacote_preserva_integralmente_os_avisos_de_terceiros(tmp_path):
    saida = tmp_path / "pkg"
    montar_pacote.montar(saida)
    origem = montar_pacote.REPO / "web_local" / "licencas"
    assert _arquivos_e_hashes(saida / "web_local" / "licencas") == _arquivos_e_hashes(origem)


def test_documentos_citados_no_license_existem_no_pacote(tmp_path):
    saida = tmp_path / "pkg"
    montar_pacote.montar(saida)
    texto = (saida / "LICENSE").read_text(encoding="utf-8")
    citados = re.findall(r"web_local/[\w./-]+\.md", texto)
    assert citados, "o LICENSE deve citar ao menos o aviso de terceiros"
    for rel in citados:
        assert (saida / rel).is_file(), rel
    assert "docs/" not in texto, "docs/ não vai no pacote; o LICENSE não pode depender dela"


def test_montar_falha_se_o_license_da_raiz_nao_existir(tmp_path, monkeypatch):
    falso = tmp_path / "repo"
    (falso / "src" / "casa_v2").mkdir(parents=True)
    (falso / "web_local").mkdir()
    (falso / "web_local" / "LEIA-ME_INSTALACAO.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(montar_pacote, "REPO", falso)
    with pytest.raises(SystemExit, match="LICENSE"):
        montar_pacote.montar(tmp_path / "out")


def _pacote_minimo(pasta: Path, licenca: bytes | None = b"Licenca de teste\n", no_manifesto: bool = True, hash_no_manifesto: bytes | None = None):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "a.txt").write_bytes(b"a")
    linhas = [f"{hashlib.sha256(b'a').hexdigest()}  a.txt"]
    if licenca is not None:
        (pasta / "LICENSE").write_bytes(licenca)
    if no_manifesto:
        linhas.append(f"{hashlib.sha256(hash_no_manifesto if hash_no_manifesto is not None else (licenca or b'')).hexdigest()}  LICENSE")
    (pasta / "MANIFESTO.sha256").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return pasta


def test_conferir_licenca_aceita_o_license_integro_e_listado(tmp_path):
    assert instalar.conferir_licenca(_pacote_minimo(tmp_path / "p")) == []


@pytest.mark.parametrize("cenario, esperado", [
    (dict(licenca=None, no_manifesto=False), "ausente"),
    (dict(licenca=b"", no_manifesto=True), "vazio"),
    (dict(no_manifesto=False), "não consta"),
    (dict(hash_no_manifesto=b"outro texto"), "diferente"),
])
def test_conferir_licenca_recusa_ausente_vazio_nao_listado_ou_adulterado(tmp_path, cenario, esperado):
    problemas = instalar.conferir_licenca(_pacote_minimo(tmp_path / "p", **cenario))
    assert problemas and esperado in problemas[0]


def test_instalador_recusa_pacote_sem_license_valido_antes_de_instalar(tmp_path, monkeypatch, capsys):
    pacote = _pacote_minimo(tmp_path / "p", licenca=None, no_manifesto=False)
    monkeypatch.setattr(instalar, "PACOTE", pacote)
    with pytest.raises(SystemExit) as e:
        instalar.principal(["--somente-verificar", "--destino", str(tmp_path / "app")])
    assert e.value.code not in (0, None)
    assert "LICENSE" in capsys.readouterr().out
    assert not (tmp_path / "app").exists()


def test_copiar_licenca_preserva_o_license_na_pasta_instalada_e_restaura_se_adulterado(tmp_path):
    pacote = _pacote_minimo(tmp_path / "p")
    destino = tmp_path / "app"
    destino.mkdir()
    (destino / "outro.txt").write_text("fica", encoding="utf-8")
    instalar.copiar_licenca(pacote, destino)
    assert (destino / "LICENSE").read_bytes() == (pacote / "LICENSE").read_bytes()
    (destino / "LICENSE").write_bytes(b"adulterado")
    instalar.copiar_licenca(pacote, destino)  # atualizacao por cima: restaura o texto do pacote
    assert (destino / "LICENSE").read_bytes() == b"Licenca de teste\n"
    assert (destino / "outro.txt").read_text(encoding="utf-8") == "fica"


def test_o_pacote_real_montado_passa_em_conferir_licenca(tmp_path):
    saida = tmp_path / "pkg"
    montar_pacote.montar(saida)
    assert instalar.conferir_licenca(saida) == []
