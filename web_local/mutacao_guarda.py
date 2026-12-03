"""Prova por mutação do guarda, em cópia isolada (a origem não é tocada). Uso: python -B web_local/mutacao_guarda.py"""
import hashlib, os, pathlib, shutil, subprocess, sys, tempfile

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ALVO = RAIZ / "web_local" / "guarda.py"
TESTE = RAIZ / "tests" / "test_web_local_guarda.py"
# Descartados por equivalentes (nenhum teste comportamental os distingue): compare_digest versus igualdade antes dele (só muda
# o tempo) e "sessão aceita o token inicial" (o token já é nulo quando existe sessão).
MUTANTES = {
    "BASE (sem mutacao; tem de PASSAR)": ("from __future__ import annotations", "from __future__ import annotations"),
    "M1 aceita qualquer metodo em /autorizar": ('if scope.get("method", "GET") != "GET":', 'if False:'),
    "M2 token reutilizavel": ("            self._token = None                       # uso único\n", ""),
    "M3 ignora validade": ("if self._token is not None and self._relogio() > self._validade:", "if False:"),
    "M4 cookie da sessao igual ao token": ("self._sessao = secrets.token_urlsafe(32).encode(\"ascii\")", "self._sessao = self._token_antigo"),
    "M5 descarta bytes nao ASCII": ("_igual(bruto, self._token)", "_igual(bruto.decode('ascii','ignore').encode(), self._token)"),
    "M6 sem limite de falhas": ("if self._falhas >= self._max_falhas:", "if False:"),
    "M7 nao confere Host": ("and host == self._host\n", "\n"),
    "M8 WebSocket sem origem exata": ("(origem == self._origem if ws else", "(True if ws else"),
    "M9 nao confere par loopback": ('par[0] == "127.0.0.1" and ', ""),
    "M10 ignora encerramento": ("or self._encerrando():", ":"),
    "M11 repr revela token": ('autorizada={self._autorizou})"', 'autorizada={self._autorizou}, t={self._token})"'),
    "M12 cookie sem HttpOnly": ("; HttpOnly", ""),
    "M13 cookie sem SameSite": ("; SameSite=Strict", ""),
    "M14 expirou_sem_uso ignora autorizacao": ("        if self._autorizou:\n            return False\n", ""),
}
orig = ALVO.read_text(encoding="utf-8")
h0 = hashlib.sha256(orig.encode()).hexdigest()
mortos = 0
for nome, (a, b) in MUTANTES.items():
    if orig.count(a) != 1:
        print("INVALIDO", nome, orig.count(a)); continue
    novo = orig.replace(a, b)
    if "token_antigo" in b:
        novo = novo.replace("self._token = None                       # uso único", "self._token_antigo = self._token\n            self._token = None")
        novo = novo.replace("self._sessao: bytes | None = None", "self._sessao: bytes | None = None\n        self._token_antigo = None")
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        (d / "web_local").mkdir(); (d / "tests").mkdir()
        shutil.copy(RAIZ / "web_local" / "__init__.py", d / "web_local" / "__init__.py")
        (d / "web_local" / "guarda.py").write_text(novo, encoding="utf-8")
        shutil.copy(TESTE, d / "tests" / TESTE.name)
        (d / "x.ini").write_text("[pytest]\n", encoding="utf-8")
        r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--rootdir", str(d),
                            "-c", str(d / "x.ini"), str(d / "tests")], cwd=d, capture_output=True, text=True,
                           env={"PYTHONPATH": str(d), "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "PATH": ""})
    morto = r.returncode != 0
    if nome.startswith("BASE"):
        print("BASE passou" if not morto else "BASE FALHOU: harness invalido " + r.stdout[-600:] + r.stderr[-300:])
        if morto: sys.exit(2)
        continue
    mortos += morto
    print(("MORTO   " if morto else "SOBREVIVEU"), nome)
assert hashlib.sha256(ALVO.read_text(encoding="utf-8").encode()).hexdigest() == h0
print(f"{mortos} de {len(MUTANTES)-1} mortos; origem intacta (sha256 {h0[:16]})")
