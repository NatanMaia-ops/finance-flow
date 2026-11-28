"""Prova por mutação (não é teste): quebra de propósito uma linha do código da V2, roda os testes que deveriam falhar,
restaura o arquivo e confere que o teste voltou a passar. Só mexe em src/casa_v2 da V2 (nunca no repositório antigo).

Uso: CDL_ENGINE_ROOT=<raiz antiga> python -B tests/medidas/mutacao.py [saida.txt]
"""
import hashlib
import os
import re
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


F = RAIZ / "src" / "casa_v2" / "aplicacao" / "funcionarios.py"
ALVOS_F = ["tests/test_funcionarios_cadastro.py", "tests/test_funcionarios_robustez.py"]
ALVOS_F_RAPIDOS = [*ALVOS_F, "-m", "not lento"]

# Regras novas do cadastro de funcionários (DEV-01B1). Uso: ... mutacao.py --funcionarios [saida.txt]
MUTACOES_FUNCIONARIOS = [
    ("F1 limite de 200 sobre o texto aparado", F,
     "if len(nome) > MAX_NOME:", "if len(nome.strip()) > MAX_NOME:", ALVOS_F_RAPIDOS),
    ("F2 id derivado de outro nome", F,
     'uuid5(UUID(operation_id), "funcionario")', 'uuid5(UUID(operation_id), "funcionario2")', ALVOS_F_RAPIDOS),
    ("F3 pedido do cadastro sem aparar o nome", F,
     'pedido = {"nome": novo.nome}', 'pedido = {"nome": nome}', ALVOS_F_RAPIDOS),
    ("F4 revisao esperada entra no request_hash da renomeacao", F,
     'pedido = {"funcionario_id": funcionario_id, "nome": validado.nome}',
     'pedido = {"funcionario_id": funcionario_id, "nome": validado.nome, "r": esperado}', ALVOS_F_RAPIDOS),
    ("F5 renomear sem conferir a revisao esperada", F,
     'hash_pedido("renomear_funcionario", pedido), transformar=transformar,\n'
     '                                  esperado_revisao=esperado, esperado_cabeca=cabeca)',
     'hash_pedido("renomear_funcionario", pedido), transformar=transformar)', ALVOS_F_RAPIDOS),
    ("F6 situacao igual a atual deixa de ser recusada", F,
     "if antigo.ativo is ativo:", "if False:", ALVOS_F_RAPIDOS),
    ("F7 renomear para o mesmo nome passa a ser recusado", F,
     "            novo = replace(antigo, nome=validado.nome)\n",
     '            if antigo.nome == validado.nome:\n'
     '                raise domain.ValidationError("funcionario: nome igual")\n'
     "            novo = replace(antigo, nome=validado.nome)\n", ALVOS_F_RAPIDOS),
    ("F8 renomear muda a posicao no cadastro", F,
     "tuple(novo if f.id == novo.id else f for f in ledger.funcionarios)",
     "tuple(f for f in ledger.funcionarios if f.id != novo.id) + (novo,)", ALVOS_F_RAPIDOS),
    ("F9 revisao esperada aceita booleano", F,
     "if type(valor) is not int or valor < 0:", "if not isinstance(valor, int) or valor < 0:", ALVOS_F_RAPIDOS),
    ("F10 operation_id nao validado no cadastro", F,
     "        domain.validate_id(operation_id)\n        _conferir_nome(nome)\n        funcionario_id",
     "        _conferir_nome(nome)\n        funcionario_id", ALVOS_F_RAPIDOS),
]


R = RAIZ / "src" / "casa_v2" / "persistencia" / "repositorio.py"
B = RAIZ / "src" / "casa_v2" / "persistencia" / "backup.py"
ALVOS_B01 = ["tests/test_restauracao_identidade.py"]

# Identidade do estado depois de restauracoes (DEV-01B0.1). Uso: ... mutacao.py --b01 [saida.txt]
MUTACOES_B01 = [
    ("G1 geracao nova so do backup (ignora destino e testemunha)", B,
     "nova_ger = _proxima_geracao(ger, geracao_destino, marco.geracao if marco is not None else None)",
     "nova_ger = ger + 1", ALVOS_B01),
    ("G2 geracao nova ignora o destino lido", B,
     "_proxima_geracao(ger, geracao_destino, marco.geracao", "_proxima_geracao(ger, None, marco.geracao", ALVOS_B01),
    ("G3 geracao nova ignora a testemunha", B,
     "_proxima_geracao(ger, geracao_destino, marco.geracao if marco is not None else None)",
     "_proxima_geracao(ger, geracao_destino, None)", ALVOS_B01),
    ("G4 geracao nova ignora a geracao do backup", B,
     "_proxima_geracao(ger, geracao_destino,", "_proxima_geracao(None, geracao_destino,", ALVOS_B01),
    ("G5 geracao aceita booleano e fora da faixa", B,
     "type(g) is int and 1 <= g <= _GERACAO_MAX", "isinstance(g, int)", ALVOS_B01),
    ("N1 nome do backup sem a cabeca", B,
     "-{estado.cabeca[:12]}.sqlite", ".sqlite", ALVOS_B01),
    ("P1 cabeca esperada nao e comparada", R,
     "(esperado_revisao != rev or esperado_cabeca != cab)", "(esperado_revisao != rev)", ALVOS_B01),
    ("P2 precondicao incompleta aceita", R,
     '        if (esperado_revisao is None) != (esperado_cabeca is None):\n'
     '            raise RepositorioError("esperado_revisao e esperado_cabeca devem vir juntos")\n', "", ALVOS_B01),
    ("P3 cabeca esperada aceita maiuscula", R,
     'r"[0-9a-f]{64}", re.ASCII)', 'r"[0-9a-fA-F]{64}", re.ASCII)', ALVOS_B01),
    ("P4 revisao esperada aceita booleano", R,
     "type(esperado_revisao) is not int or esperado_revisao < 0", "esperado_revisao < 0", ALVOS_B01),
    ("P5 lista de funcionarios nao expoe a cabeca do instantaneo", F,
     "ListaFuncionarios(estado.revisao, estado.cabeca,", 'ListaFuncionarios(estado.revisao, "0" * 64,', ALVOS_B01),
    ("P6 funcionarios aceitam cabeca esperada malformada", F,
     "not _CABECA.fullmatch(valor)", "False", ALVOS_B01),
]


ALVOS_B02 = ["tests/test_restauracao_robustez.py"]

# Robustez da restauracao SQLite (DEV-01B0.2). Uso: ... mutacao.py --b02 [saida.txt]
MUTACOES_B02 = [
    ("W1 checkpoint ocupado e ignorado", B,
     'if con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:', "if False:", ALVOS_B02),
    ("W2 abre com o SQLite arquivo sem a assinatura (consome os auxiliares)", B,
     "    if assinatura != _ASSINATURA_SQLITE:\n        return False\n", "", ALVOS_B02),
    ("W3 WAL nao vazio depois do checkpoint e ignorado", B,
     "if wal.exists() and wal.stat().st_size > 0:", "if False:", ALVOS_B02),
    ("W4 travamento do SQLite (BUSY e LOCKED) deixa de ser 'em uso'", B,
     "if codigo in (_SQLITE_BUSY, _SQLITE_LOCKED):", "if False:", ALVOS_B02),
    ("C1 copia anterior sem conferir tamanho e SHA-256", B,
     "if parcial.stat().st_size != origem.stat().st_size or _sha256(parcial) != sha:", "if False:", ALVOS_B02),
    ("C2 copia anterior sobrescreve", B,
     '        if final.exists():\n            raise RepositorioError("copia anterior ja existe: nunca sobrescrever")\n', "",
     ALVOS_B02),
    ("C3 candidato sem validacao completa", B,
     "estado_c, _ = _inspecionar(candidato)",
     "estado_c = type('E', (), {'geracao': nova_ger, 'revisao': nova_rev, 'cabeca': h})()", ALVOS_B02),
    ("C4 candidato validado mas sem conferir o estado montado", B,
     "if (estado_c.geracao, estado_c.revisao, estado_c.cabeca) != (nova_ger, nova_rev, h):", "if False:", ALVOS_B02),
    ("C5 sobras do candidato nao sao limpas antes da tentativa", B,
     "        _limpar_candidato(candidato)                   # sobras de uma tentativa interrompida\n",
     "        pass\n", ALVOS_B02),
    ("C6 candidato nao e removido quando a restauracao falha", B,
     "    except BaseException:\n        _limpar_candidato(candidato)\n        raise\n",
     "    except BaseException:\n        raise\n", ALVOS_B02),
    ("S1 destino nao e reconferido antes da troca", B,
     "if sha_copia is not None and _sha256(destino) != sha_copia:", "if False:", ALVOS_B02),
    ("S2 auxiliares do destino nao sao preservados", B,
     "        movidos = _preservar_auxiliares(destino, pasta, marca)\n", "        movidos = []\n", ALVOS_B02),
    ("S3 auxiliares movidos nao voltam se a troca falha", B,
     "            nao_voltaram = _desfazer_movimentos(movidos)\n", "            nao_voltaram = []\n", ALVOS_B02),
    ("S4 arquivo preso na troca nao vira DestinoEmUso", B,
     "        except PermissionError as exc:\n            if tentativa", "        except ZeroDivisionError as exc:\n            if tentativa",
     ALVOS_B02),
    ("S5 sem retentativa na troca", B, "_TENTATIVAS_SUBSTITUICAO = 3", "_TENTATIVAS_SUBSTITUICAO = 1", ALVOS_B02),
    ("S6 retentativa sem limite razoavel", B, "_TENTATIVAS_SUBSTITUICAO = 3", "_TENTATIVAS_SUBSTITUICAO = 50",
     ALVOS_B02),
    ("S7 reversao que falha na troca e escondida", B,
     "raise AuxiliaresNaoRestaurados(nao_voltaram) from falha", "raise falha", ALVOS_B02),
    ("S8 falha no 2o auxiliar nao devolve o 1o", B,
     "        falhas = _desfazer_movimentos(movidos)\n", "        falhas = []\n", ALVOS_B02),
    ("S9 reversao que falha dentro da preservacao e escondida", B,
     "        if falhas:\n            raise AuxiliaresNaoRestaurados(falhas) from exc\n", "", ALVOS_B02),
    ("S10 devolucao que falha conta como bem-sucedida", B,
     "            nao_voltaram.append(alvo.name)", "            pass", ALVOS_B02),
    ("X1 banco corrompido passa pelo checkpoint (sem pre-verificacao somente leitura)", B,
     '        if resultado != ["ok"]:\n            return False\n', "", ALVOS_B02),
    ("X2 qualquer erro do SQLite conta como corrupcao", B,
     "if codigo in (_SQLITE_NOTADB, _SQLITE_CORRUPT):", "if True:", ALVOS_B02),
    ("X3 codigo estendido nao e reduzido ao primario", B,
     "return codigo & 0xFF if type(codigo) is int else None", "return codigo if type(codigo) is int else None",
     ALVOS_B02),
    ("X4 codigo nao inteiro e aceito como confiavel", B,
     "return codigo & 0xFF if type(codigo) is int else None", "return codigo & 0xFF if codigo is not None else None",
     ALVOS_B02),
    ("X5 leitura do estado trata qualquer erro do SQLite como 'nao e V2'", B,
     "if _codigo_primario(exc) in (_SQLITE_ERROR, _SQLITE_CORRUPT, _SQLITE_NOTADB):", "if True:", ALVOS_B02),
    ("X6 leitura do estado engole erro desconhecido", B,
     "except (RepositorioError, ValueError, KeyError, TypeError, ArithmeticError):", "except Exception:", ALVOS_B02),
    ("X7 erro de arquivo na assinatura vira 'ilegivel'", B,
     '    except OSError as exc:\n        raise DestinoNaoVerificavel("nao foi possivel ler o banco de destino") from exc\n',
     "    except OSError:\n        return False\n", ALVOS_B02),
    ("X8 arquivo preso na assinatura nao vira DestinoEmUso", B,
     '    except PermissionError as exc:\n        raise DestinoEmUso("banco de destino nao pode ser lido',
     '    except ZeroDivisionError as exc:\n        raise DestinoEmUso("banco de destino nao pode ser lido', ALVOS_B02),
]


def rodar(alvos):
    """Roda os alvos e devolve (codigo de saida, ultima linha, testes que falharam, erros de coleta/ambiente)."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-rfE", *alvos], cwd=RAIZ, env=env,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=1500)
    linhas = [ln for ln in p.stdout.strip().splitlines() if ln.strip()]
    ultima = linhas[-1] if linhas else "(sem saida)"
    falhas = [m.group(1) for ln in linhas if (m := re.match(r"FAILED (\S+?)::", ln))]
    erros = [ln for ln in linhas if ln.startswith("ERROR ")]
    return p.returncode, ultima, falhas, erros


def classificar(rc, falhas, erros, alvos):
    """MORTO só com saída 1, ao menos um teste dos alvos falhando e nenhum erro de coleta/ambiente.
    Saída 0 sobrevive; 2-5 (interrompido, uso, nenhum teste) e qualquer outro valor são execução inválida."""
    if rc == 0:
        return "SOBREVIVEU"
    if rc != 1:
        return f"INVALIDO (pytest saiu com {rc}; nao conta como morto)"
    arquivos = {a for a in alvos if a.endswith(".py")}
    if erros:
        return "INVALIDO (erro de coleta ou de ambiente; nao conta como morto)"
    if not any(f in arquivos for f in falhas):
        return "INVALIDO (saida 1 sem falha de teste dos alvos; nao conta como morto)"
    return "MORTO (teste dos alvos falhou)"


def sha(b):
    return hashlib.sha256(b).hexdigest()[:12]


def main():
    args = sys.argv[1:]
    mutacoes = MUTACOES
    conjuntos = {"--funcionarios": MUTACOES_FUNCIONARIOS, "--b01": MUTACOES_B01, "--b02": MUTACOES_B02}
    if args[:1] and args[0] in conjuntos:
        mutacoes, args = conjuntos[args[0]], args[1:]
    saida = args[0] if args else None
    # A suite original tem de passar antes de qualquer mutacao; senao "falhou" nao prova nada.
    for alvos in {tuple(m[4]) for m in mutacoes}:
        rc, resumo, _, _ = rodar(list(alvos))
        if rc != 0:
            raise SystemExit(f"suite original nao passa sem mutacao ({resumo}); nada foi mutado")
    linhas = []
    for nome, arquivo, de, para, alvos in mutacoes:
        bruto = arquivo.read_bytes()          # bytes originais: a restauracao nao pode mudar fins de linha
        antes = sha(bruto)
        original = bruto.decode("utf-8")
        eol = "\r\n" if "\r\n" in original else "\n"
        de, para = de.replace("\n", eol), para.replace("\n", eol)
        assert original.count(de) == 1, f"{nome}: trecho nao encontrado exatamente uma vez"
        mutado = original.replace(de, para).encode("utf-8")
        assert mutado != bruto, f"{nome}: a mutacao nao alterou o arquivo"
        try:
            arquivo.write_bytes(mutado)
            rc, resumo, falhas, erros = rodar(alvos)
            veredito = classificar(rc, falhas, erros, alvos)
        except BaseException as exc:          # timeout, Ctrl+C, falha do subprocesso: nunca vira "morto"
            veredito, resumo = f"INVALIDO ({type(exc).__name__})", "sem resultado"
        finally:
            arquivo.write_bytes(bruto)        # roda em todos os caminhos, inclusive excecao
        depois = sha(arquivo.read_bytes())
        assert arquivo.read_bytes() == bruto, f"{nome}: arquivo nao voltou byte a byte"
        rc2, resumo2, _, _ = rodar(alvos)
        linhas.append(f"{nome}: {veredito} [{resumo}] | sha256 antes={antes} depois={depois} | restaurado: {resumo2}")
        print(linhas[-1], flush=True)
        assert rc2 == 0, "restauracao nao voltou a passar"
    if saida:
        Path(saida).write_text("\n".join(linhas) + "\n", encoding="utf-8")
    if any(": MORTO" not in ln for ln in linhas):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
