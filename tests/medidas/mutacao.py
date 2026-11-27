"""Prova por mutação (não é teste): quebra de propósito uma linha do código da V2, roda os testes que deveriam falhar,
restaura o arquivo e confere que o teste voltou a passar. Só mexe em src/casa_v2 da V2 (nunca no repositório antigo).

Uso: CDL_ENGINE_ROOT=<raiz antiga> python -B tests/medidas/mutacao.py [saida.txt]
"""
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
P = RAIZ / "src" / "casa_v2" / "persistencia"

MUTACOES = [
    ("M1 dinheiro volta com 1 centavo a mais", P / "mapeamento.py",
     "return Decimal(celula).scaleb(-2)", "return Decimal(celula + 1).scaleb(-2)",
     ["tests/test_roundtrip.py", "tests/test_oraculo_golden.py"]),
    ("M2 leitura sem a ordem do Ledger", P / "mapeamento.py",
     'ORDER BY seq").fetchall()', 'ORDER BY id").fetchall()',
     ["tests/test_roundtrip.py", "tests/test_oraculo_golden.py"]),
    ("M3 commit parcial no meio da operacao", P / "repositorio.py",
     '                self._gancho(f"apos_inserir_{t.nome}")\n',
     '                self._gancho(f"apos_inserir_{t.nome}")\n'
     '                if t.nome == "obrigacao" and inserir:\n'
     '                    con.execute("COMMIT"); con.execute("BEGIN IMMEDIATE")\n',
     ["tests/test_interrupcao_processo.py", "tests/test_atomicidade.py"]),
    ("M4 sem validate_ledger antes do commit", P / "repositorio.py",
     "            domain.validate_ledger(novo)\n", "",
     ["tests/test_servicos.py"]),
    ("M5 sem consulta de idempotencia", P / "repositorio.py",
     "            if ja is not None:", "            if False:",
     ["tests/test_idempotencia.py", "tests/test_atomicidade.py"]),
    ("M6 testemunha nunca confere", P / "repositorio.py",
     "    marco = testemunha.ler(banco)\n    atual =", "    return None\n    marco = testemunha.ler(banco)\n    atual =",
     ["tests/test_backup_restauracao.py"]),
    ("M7 trigger de imutabilidade removido", P / "esquema.py",
     "        if t.imutavel:\n            out.extend(ddl_imutabilidade(t))", "        pass",
     ["tests/test_esquema.py"]),
    ("M8 restauracao sem exigir autorizacao", P / "backup.py",
     "if (existe or marco is not None) and not mesmo and not autorizado:", "if False:",
     ["tests/test_backup_restauracao.py"]),
    ("M9 CHECK de data aceita NULL de date()", P / "esquema.py",
     "date({n}) IS {n})", "{n} = date({n}))",
     ["tests/test_esquema.py"]),
]


def rodar(alvos):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", *alvos], cwd=RAIZ, env=env,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=1500)
    ultima = [ln for ln in p.stdout.strip().splitlines() if ln.strip()][-1]
    return p.returncode, ultima


def main():
    linhas = []
    for nome, arquivo, de, para, alvos in MUTACOES:
        bruto = arquivo.read_bytes()          # bytes originais: a restauracao nao pode mudar fins de linha
        original = bruto.decode("utf-8")
        eol = "\r\n" if "\r\n" in original else "\n"
        de, para = de.replace("\n", eol), para.replace("\n", eol)
        assert original.count(de) == 1, f"{nome}: trecho nao encontrado exatamente uma vez"
        try:
            arquivo.write_bytes(original.replace(de, para).encode("utf-8"))
            rc, resumo = rodar(alvos)
        finally:
            arquivo.write_bytes(bruto)
        assert arquivo.read_bytes() == bruto, f"{nome}: arquivo nao voltou byte a byte"
        rc2, resumo2 = rodar(alvos)
        linhas.append(f"{nome}: mutante {'MORTO (teste falhou)' if rc != 0 else 'SOBREVIVEU'} [{resumo}] | restaurado: {resumo2}")
        print(linhas[-1], flush=True)
        assert rc2 == 0, "restauracao nao voltou a passar"
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text("\n".join(linhas) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
