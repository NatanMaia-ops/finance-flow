"""Prova por mutação (não é teste): quebra de propósito uma linha do código da V2, roda os testes que deveriam falhar,
restaura o arquivo e confere que o teste voltou a passar. Alvos ficam em src/casa_v2 ou, para protótipo apenas
sintético, no suporte de testes explicitamente indicado (nunca no repositório antigo).

Isolamento: as mutações NUNCA são aplicadas na working tree. O script copia o projeto (conteúdo atual de src, tests e
docs, incluindo arquivos modificados e não rastreados, mais pytest.ini) para uma pasta temporária, reexecuta a si mesmo
lá dentro e confere, no fim, que os hashes dos arquivos originais não mudaram. A pasta temporária é removida ao final,
mesmo com interrupção.

Uso: CDL_ENGINE_ROOT=<raiz antiga> python -B tests/medidas/mutacao.py [--grupo] [--filtro PREFIXO] [saida.txt]
"""
import fnmatch
import hashlib
import json
import os
import secrets
import re
import shutil
import stat
import subprocess
import sys
import tempfile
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

RC = RAIZ / "src" / "casa_v2" / "aplicacao" / "recuperacao.py"
ALVOS_B03 = ["tests/test_historia_recuperacao.py"]

# Historico cumulativo, historia indeterminada, bloqueio e liberacao (DEV-01B0.3). Uso: ... mutacao.py --b03 [saida.txt]
MUTACOES_B03 = [
    ("D1 id descartado nao e consultado", R, "if operation_id in descartados:", "if False:", ALVOS_B03),
    ("D2 a escrita ignora os ids descartados lidos", R, "pendente, _, descartados = resumo_recuperacao(con)",
     "pendente, _, descartados = resumo_recuperacao(con)[0], None, frozenset()", ALVOS_B03),
    ("D3 restauracao nao carrega os descartados ja conhecidos do destino", B,
     "(do_destino.ops | do_destino.descartados) if do_destino", "do_destino.ops if do_destino", ALVOS_B03),
    ("D4 ids que voltam pelo backup continuam marcados como descartados", B,
     "- do_backup.ops - do_backup.descartados)", ")", ALVOS_B03),
    ("D5 evento nao grava os ids descartados", B,
     '"descartados": descartados, "historia_completa": not motivos,', '"descartados": [], "historia_completa": not motivos,',
     ALVOS_B03),
    ("D6 situacao nao conta os descartados", R, "descartados |= ev.descartados", "descartados |= frozenset()", ALVOS_B03),
    ("H1 historia indeterminada nao exige o aceite", B,
     "if motivos and not aceita_historia_indeterminada:", "if False:", ALVOS_B03),
    ("H2 o aceite dispensa a autorizacao", B, "if motivos and not autorizado:", "if False:", ALVOS_B03),
    ("H3 testemunha corrompida sem banco e instalacao nova", B,
     '    elif testemunha_corrompida:\n        motivos.append("testemunha_corrompida_sem_banco")\n', "", ALVOS_B03),
    ("H4 destino ausente com testemunha valida e instalacao nova", B,
     '    elif marco is not None:\n        motivos.append("destino_ausente_com_testemunha")\n', "", ALVOS_B03),
    ("H5 cadeia invalida do destino nao e indeterminada", B,
     '            except BackupInvalido:\n                motivos.append("destino_invalido")\n',
     "            except BackupInvalido:\n                pass\n", ALVOS_B03),
    ("H6 conhecimento parcial do destino nao e indeterminado", B,
     '            if conhecimento.parcial and "destino_invalido" not in motivos:', "            if False:", ALVOS_B03),
    ("H7 destino atras da testemunha nao e indeterminado", B,
     "elif (marco.geracao, marco.revisao) > (lido.geracao, lido.revisao):", "elif False:", ALVOS_B03),
    ("H8 testemunha de outra instalacao nao e indeterminada", B,
     "if marco.installation_id != lido.installation_id:", "if False:", ALVOS_B03),
    ("H9 destino que nao e da V2 nao e indeterminado", B,
     '        elif lido is None:\n            motivos.append("destino_nao_v2")\n', "", ALVOS_B03),
    ("H10 destino ilegivel nao e indeterminado", B,
     '        if not abre:\n            motivos.append("destino_ilegivel")\n', "        if not abre:\n            pass\n",
     ALVOS_B03),
    ("P1 a pendencia do destino nao e carregada", B,
     "pendente = bool(motivos) or bool(do_destino and do_destino.pendente) or do_backup.pendente",
     "pendente = bool(motivos) or do_backup.pendente", ALVOS_B03),
    ("P2 a pendencia do backup nao e carregada", B,
     "pendente = bool(motivos) or bool(do_destino and do_destino.pendente) or do_backup.pendente",
     "pendente = bool(motivos) or bool(do_destino and do_destino.pendente)", ALVOS_B03),
    ("P3 a incerteza desta restauracao nao gera pendencia", B,
     "pendente = bool(motivos) or bool(do_destino and do_destino.pendente) or do_backup.pendente",
     "pendente = bool(do_destino and do_destino.pendente) or do_backup.pendente", ALVOS_B03),
    ("P4 as incertezas do destino nao sao carregadas", B,
     "incertezas = set(do_destino.incertezas) if do_destino else set()", "incertezas = set()", ALVOS_B03),
    ("P5 o evento sempre grava pendente falso", B, '"pendente": pendente,', '"pendente": False,', ALVOS_B03),
    ("P6 evento legado nao conta como pendencia", R,
     'frozenset({(geracao, "evento_legado")}), True, True)', 'frozenset({(geracao, "evento_legado")}), False, True)',
     ALVOS_B03),
    ("P7 JSON invalido de evento e engolido", R,
     'raise _evento_invalido("json") from exc',
     "return EventoRestauracao(frozenset(), frozenset(), False, False)", ALVOS_B03),
    ("B1 operacao financeira nao e bloqueada", R, "if pendente and tipo not in TIPOS_CADASTRAIS:", "if False:", ALVOS_B03),
    ("B2 tipo nao classificado passa (sem padrao conservador)", R,
     "if pendente and tipo not in TIPOS_CADASTRAIS:", "if pendente and tipo in TIPOS_FINANCEIROS:", ALVOS_B03),
    ("B3 operacao cadastral tambem e bloqueada", R,
     "if pendente and tipo not in TIPOS_CADASTRAIS:", "if pendente and True:", ALVOS_B03),
    ("B4 os eventos sao lidos do ultimo para o primeiro (a pendencia seria a do primeiro)", R,
     '"ORDER BY seq", (TIPO_RESTAURACAO, TIPO_LIBERACAO)):', '"ORDER BY seq DESC", (TIPO_RESTAURACAO, TIPO_LIBERACAO)):',
     ALVOS_B03),
    ("B5 a liberacao nao encerra a pendencia", R,
     "        if tipo == TIPO_LIBERACAO:\n            pendente = False\n            continue\n",
     "        if tipo == TIPO_LIBERACAO:\n            continue\n", ALVOS_B03),
    ("L1 liberacao sem pendencia e aceita", R, "if tipo == TIPO_LIBERACAO and not pendente:", "if False:", ALVOS_B03),
    ("L2 a liberacao pode alterar o Ledger", R, "if tipo == TIPO_LIBERACAO and novo != antigo:", "if False:", ALVOS_B03),
    ("L3 a liberacao dispensa o estado visto", R,
     "if tipo == TIPO_LIBERACAO and esperado_revisao is None:", "if False:", ALVOS_B03),
    ("L4 a liberacao nao exige confirmacao explicita", RC, "if confirmo is not True:", "if False:", ALVOS_B03),
    ("L5 responsavel ou justificativa vazios sao aceitos", RC, "    if not aparado:", "    if False:", ALVOS_B03),
    ("L6 texto acima do limite e aceito", RC, "    if len(valor) > limite:", "    if False:", ALVOS_B03),
    ("L7 texto nao string e aceito", RC, "    if not isinstance(valor, str):", "    if False:", ALVOS_B03),
    # D1: tipo cadastral nao altera dados financeiros durante a pendencia
    ("G1 a conferencia de tabelas do tipo cadastral e removida", R,
     "if pendente and tipo in TIPOS_CADASTRAIS and (set(inserir) | set(atualizar)) - TABELAS_CADASTRAIS:", "if False:",
     ALVOS_B03),
    ("G2 as tabelas cadastrais incluem tabelas financeiras", R,
     'TABELAS_CADASTRAIS = frozenset({"funcionario", "fornecedor", "categoria"})',
     'TABELAS_CADASTRAIS = frozenset({"funcionario", "fornecedor", "categoria", "obrigacao", "pagamento", "conta"})', ALVOS_B03),
    ("G3 a conferencia ignora as alteracoes (so olha as insercoes)", R,
     "(set(inserir) | set(atualizar)) - TABELAS_CADASTRAIS:", "set(inserir) - TABELAS_CADASTRAIS:", ALVOS_B03),
    ("G4 a conferencia ignora as insercoes (so olha as alteracoes)", R,
     "(set(inserir) | set(atualizar)) - TABELAS_CADASTRAIS:", "set(atualizar) - TABELAS_CADASTRAIS:", ALVOS_B03),
    # D2: uma regra semantica para todos os eventos
    ("A1 campos parciais de um evento contam como legado", R,
     '        raise _evento_invalido("campos parciais")\n',
     '        return EventoRestauracao(frozenset(), frozenset({(geracao, "evento_legado")}), True, True)\n', ALVOS_B03),
    ("A2 item de descartados nao e validado como operation_id", R, "            domain.validate_id(i)\n",
     "            pass\n", ALVOS_B03),
    ("A3 ids repetidos em descartados sao aceitos", R,
     '    if len(set(ids)) != len(ids):\n        raise _evento_invalido("descartados com item repetido")\n', "",
     ALVOS_B03),
    ("A4 pendente nao booleano e aceito", R,
     '    if type(pendente) is not bool:\n        raise _evento_invalido("pendente nao e booleano")\n', "", ALVOS_B03),
    ("A5 incerteza fora do formato e aceita", R,
     'and it["geracao"] >= 1 and isinstance(it["motivo"], str) and 0 < len(it["motivo"]) <= MAX_MOTIVO):',
     'and isinstance(it["motivo"], str)):', ALVOS_B03),
    ("A6 campos opcionais nao booleanos sao aceitos", R,
     '        if k in d and type(d[k]) is not bool:\n            raise _evento_invalido(f"{k} nao e booleano")\n',
     "        pass\n", ALVOS_B03),
    ("A7 so o ultimo evento e interpretado na escrita", R,
     '"ORDER BY seq", (TIPO_RESTAURACAO, TIPO_LIBERACAO)):', '"ORDER BY seq DESC LIMIT 1", (TIPO_RESTAURACAO, TIPO_LIBERACAO)):',
     ALVOS_B03),
    ("A8 detalhe que nao e objeto JSON e aceito", R,
     '    if not isinstance(d, dict):\n        raise _evento_invalido("detalhe nao e objeto")\n', "", ALVOS_B03),
    # consistencia do snapshot da restauracao
    ("N1 o destino pode mudar entre a analise e a copia", B,
     '        if sha_copia != sha_inicial:\n            raise RepositorioError("o destino mudou entre a analise da historia e a copia: nada foi substituido")\n',
     "", ALVOS_B03),
    ("N2 escrita so no WAL entre a analise e a copia nao e vista", B,
     '_conferir_sem_wal(destino, "o destino recebeu escrita depois da analise da historia (WAL com dados): "',
     '(lambda *a: None)(destino, "o destino recebeu escrita depois da analise da historia (WAL com dados): "',
     ALVOS_B03),
    ("N3 escrita no WAL entre a validacao e a troca nao e vista", B,
     '_conferir_sem_wal(destino, "o destino recebeu escrita antes da troca (WAL com dados): nada foi substituido")',
     '(lambda *a: None)(destino, "o destino recebeu escrita antes da troca (WAL com dados): nada foi substituido")',
     ALVOS_B03),
]

PF = RAIZ / "src" / "casa_v2" / "aplicacao" / "pagamentos_funcionarios.py"
ALVOS_B2 = ["tests/test_pagamentos_funcionarios.py"]

# Pagamentos de funcionarios (DEV-01B2). Uso: ... mutacao.py --b2 [saida.txt]
MUTACOES_B2 = [
    ("M1 data futura e aceita", PF,
     '    if data > hoje:\n        raise domain.ValidationError("pagamento funcionario: data futura")\n', "", ALVOS_B2),
    ("M2 pagamento anterior a abertura da conta e aceito na previa", PF,
     '    if data < conta.data_abertura:\n        raise domain.ValidationError("pagamento funcionario: anterior a abertura da conta")\n',
     "", ALVOS_B2),
    ("M3 saldo projetado zero passa a exigir confirmacao", PF,
     "return self.projetado_hoje < 0", "return self.projetado_hoje <= 0", ALVOS_B2),
    ("M4 a referencia principal do saldo e a data do pagamento e nao hoje", PF,
     "saldo_hoje = calc.saldo_real(ledger, conta.id, hoje, **kw)", "saldo_hoje = calc.saldo_real(ledger, conta.id, data, **kw)",
     ALVOS_B2),
    ("M5 a projecao nao desconta o valor do pagamento", PF,
     "return _Analise(saldo_hoje, saldo_data, cheques, saldo_hoje - valor, saldo_data - valor)",
     "return _Analise(saldo_hoje, saldo_data, cheques, saldo_hoje, saldo_data - valor)", ALVOS_B2),
    ("M6 cheques a compensar nao sao apresentados", PF,
     "cheques = calc.cheques_a_compensar(ledger, conta.id, hoje, **kw)", 'cheques = Decimal("0.00")', ALVOS_B2),
    ("M7 o token nao amarra o pedido", PF, '{"pedido": pedido, "referencia"', '{"pedido": {}, "referencia"', ALVOS_B2),
    ("M8 qualquer token confirma o saldo negativo", PF,
     "if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):", "if confirmacao is None:", ALVOS_B2),
    ("M9 a confirmacao de saldo negativo nao e exigida", PF,
     "            if a.exige_confirmacao:\n", "            if False:\n", ALVOS_B2),
    ("M10 o dia que muda entre a previa e a confirmacao nao e conferido", PF,
     '            if hoje != previa.referencia:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")\n',
     "", ALVOS_B2),
    ("M11 meio de cheque e aceito", PF,
     '    if meio.id in domain.meios_com_indicio_de_cheque(ledger):\n        raise domain.ValidationError("pagamento funcionario: cheque proibido")\n',
     "", ALVOS_B2),
    ("M12 cadastros inativos sao aceitos", PF,
     "    if not (func.ativo and conta.ativo and meio.ativo and categoria.ativo):", "    if False:", ALVOS_B2),
    ("M13 meio exclusivo de entrada e aceito", PF, '    if meio.natureza == "entrada":', "    if False:", ALVOS_B2),
    ("M14 entidade inexistente nao e recusada", PF,
     "    if func is None or conta is None or meio is None or categoria is None:", "    if False:", ALVOS_B2),
    ("M15 valor booleano ou nao inteiro e aceito", PF,
     "if type(valor_centavos) is not int or not 0 < valor_centavos <= MAX_CENTAVOS:",
     "if not 0 < valor_centavos <= MAX_CENTAVOS:", ALVOS_B2),
    ("M16 datetime e aceito como data", PF, "if type(data) is not date:", "if not isinstance(data, date):", ALVOS_B2),
    ("M17 observacao sem limite", PF,
     "if not isinstance(observacao, str) or len(observacao) > MAX_OBSERVACAO:", "if not isinstance(observacao, str):",
     ALVOS_B2),
    ("M18 a precondicao de revisao e cabeca nao e passada ao repositorio", PF,
     "                                  esperado_revisao=previa.revisao, esperado_cabeca=previa.cabeca)", "                                  )",
     ALVOS_B2),
    ("M19 o tipo deixa de estar classificado como financeiro", R,
     '    "registrar_pagamento_funcionario",\n',
     '', ALVOS_B2),
    ("M20 o tipo passa a ser cadastral (nao bloqueado na pendencia)", R,
     '"alterar_situacao_funcionario",', '"alterar_situacao_funcionario", "registrar_pagamento_funcionario",', ALVOS_B2),
    ("M21 a confirmacao entra no request_hash", PF,
     'request_hash = hash_pedido("registrar_pagamento_funcionario", pedido)',
     'request_hash = hash_pedido("registrar_pagamento_funcionario", {**pedido, "c": confirmacao})', ALVOS_B2),
    ("M22 a identidade da previa nao e validada", PF,
     "if (type(previa.referencia) is not date or type(previa.revisao) is not int",
     "if (False or type(previa.revisao) is not int", ALVOS_B2),
    ("M23 o formato do token de confirmacao nao e validado", PF,
     "if confirmacao is not None and (not isinstance(confirmacao, str) or not _HEX64.fullmatch(confirmacao)):",
     "if False:", ALVOS_B2),
    ("M24 o estado da prévia nao entra na recomputacao do token (usa zero)", PF,
     "_centavos(a.projetado_hoje), previa.revisao, previa.cabeca)", "_centavos(a.projetado_hoje), 0, previa.cabeca)",
     ALVOS_B2),
    ("M25 revisao negativa da previa e aceita pelo servico", PF,
     "type(previa.revisao) is not int or previa.revisao < 0", "type(previa.revisao) is not int", ALVOS_B2),
    ("M26 os ids do pagamento deixam de ser derivados do operation_id como esperado", PF,
     '("obrigacao", "pagamento", "operacao")', '("obrigacao", "pagamento2", "operacao")', ALVOS_B2),
    ("M27 o valor maximo em centavos e recusado", PF,
     "not 0 < valor_centavos <= MAX_CENTAVOS", "not 0 < valor_centavos < MAX_CENTAVOS", ALVOS_B2),
    ("M28 o valor acima do maximo passa do limite do servico", PF,
     "not 0 < valor_centavos <= MAX_CENTAVOS", "not 0 < valor_centavos <= MAX_CENTAVOS + 1", ALVOS_B2),
    ("M29 o saldo de hoje passa a ser o consolidado das contas e nao o da conta escolhida", PF,
     "saldo_hoje = calc.saldo_real(ledger, conta.id, hoje, **kw)",
     "saldo_hoje = calc.saldo_real_consolidado(ledger, hoje, **kw)", ALVOS_B2),
]


EF = RAIZ / "src" / "casa_v2" / "aplicacao" / "estornos_funcionarios.py"
HF = RAIZ / "src" / "casa_v2" / "aplicacao" / "historico_funcionarios.py"
ALVOS_B3 = ["tests/test_estornos_funcionarios.py"]

# Mutantes EQUIVALENTES, deliberadamente fora da lista (nao ha teste que os mate, e nao deve haver): remover a conferencia
# "obrigacao.natureza != NATUREZA", a do vinculo com a Operacao (estornos_funcionarios.py) ou o filtro "o.natureza == NATUREZA" do
# historico nao muda comportamento algum, porque o dominio ja garante, em validate_ledger (domain.py, linhas 436 a 441 e
# 705 a 730), que a obrigacao de fornecedor tem funcionario_id nulo e que toda obrigacao tecnica tem Operacao vinculada.
# Sao defesas redundantes, mantidas para falhar fechado se esse contrato do dominio um dia mudar.
# Estornos e historico de funcionarios (DEV-01B3). Uso: ... mutacao.py --b3 [saida.txt]
MUTACOES_B3 = [
    ("E1 data futura do estorno e aceita", EF,
     '    if data > hoje:\n        raise domain.ValidationError("estorno funcionario: data futura (E1)")\n', "", ALVOS_B3),
    ("E2 a fronteira de hoje passa a ser recusada", EF, "    if data > hoje:", "    if data >= hoje:", ALVOS_B3),
    ("E3 estorno anterior ao pagamento e aceito", EF,
     '    if data < pagamento.data:\n        raise domain.ValidationError("estorno funcionario: anterior a data do pagamento (E4)")\n',
     "", ALVOS_B3),
    ("E4 estorno no proprio dia do pagamento passa a ser recusado", EF,
     "    if data < pagamento.data:", "    if data <= pagamento.data:", ALVOS_B3),
    ("E5 motivo vazio ou em branco e aceito", EF,
     '    if not aparado:\n        raise domain.ValidationError("motivo: obrigatorio (E3)")\n', "", ALVOS_B3),
    ("E6 motivo sem limite de tamanho", EF, "    if len(motivo) > MAX_MOTIVO:", "    if False:", ALVOS_B3),
    ("E7 o motivo gravado nao e aparado", EF, '"motivo": aparado}', '"motivo": motivo}', ALVOS_B3),
    ("E8 motivo que nao e texto nao e recusado como erro de validacao", EF,
     "    if not isinstance(motivo, str):", "    if False:", ALVOS_B3),
    ("E9 funcionario inativo passa a ser recusado (E5 de negocio)", EF,
     '    if not any(f.id == pedido["funcionario_id"] for f in ledger.funcionarios):',
     '    if not any(f.id == pedido["funcionario_id"] and f.ativo for f in ledger.funcionarios):', ALVOS_B3),
    ("E10 o segundo estorno do mesmo pagamento nao e detectado pelo servico", EF,
     "    if any(e.pagamento_id == pagamento.id for e in ledger.estornos):", "    if False:", ALVOS_B3),
    ("E11 o vinculo pagamento-funcionario nao e conferido", EF,
     ' or obrigacao.funcionario_id != pedido["funcionario_id"]', "", ALVOS_B3),
    ("E14 funcionario inexistente nao e recusado", EF,
     '    if not any(f.id == pedido["funcionario_id"] for f in ledger.funcionarios):', "    if False:", ALVOS_B3),
    ("E15 pagamento inexistente nao e recusado", EF, "    if pagamento is None:", "    if False:", ALVOS_B3),
    ("E16 a precondicao de revisao e cabeca nao e passada ao repositorio", EF,
     "transformar=transformar, esperado_revisao=previa.revisao,\n                                  esperado_cabeca=previa.cabeca)",
     "transformar=transformar)", ALVOS_B3),
    ("E17 o dia que muda entre a previa e a confirmacao nao e conferido", EF,
     '            if hoje != previa.referencia:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")\n',
     "", ALVOS_B3),
    ("E18 o tipo deixa de estar classificado como financeiro", R,
     '    "estornar_pagamento_funcionario",\n', '', ALVOS_B3),
    ("E19 o tipo passa a ser cadastral (nao bloqueado na pendencia)", R,
     '"alterar_situacao_funcionario",', '"alterar_situacao_funcionario", "estornar_pagamento_funcionario",', ALVOS_B3),
    ("E20 o motivo nao entra no request_hash", EF,
     '"data": data.isoformat(), "motivo": aparado}', '"data": data.isoformat(), "motivo": ""}', ALVOS_B3),
    ("E21 o id do estorno deixa de ser o operation_id", EF,
     "a = _analisar(ledger, pedido, hoje, operation_id)",
     'a = _analisar(ledger, pedido, hoje, str(uuid5(UUID(operation_id), "estorno")))', ALVOS_B3),
    ("E22 a previa mostra o saldo apos o estorno sem aplicar o estorno", EF,
     "depois = calc.saldo_real(novo, pagamento.conta_id", "depois = calc.saldo_real(ledger, pagamento.conta_id", ALVOS_B3),
    ("E23 a identidade da previa nao e validada", EF,
     "if (type(previa.referencia) is not date or type(previa.revisao) is not int",
     "if (False or type(previa.revisao) is not int", ALVOS_B3),
    ("E24 datetime e aceito como data do estorno", EF, "    if type(data) is not date:",
     "    if not isinstance(data, date):", ALVOS_B3),
    ("E25 o resultado devolve a operacao original errada", EF,
     '"operacao_original_id": a.pagamento.operacao_id,', '"operacao_original_id": operation_id,', ALVOS_B3),
    ("H1 o historico mostra todo pagamento como ativo", HF, "ESTORNADO if e else ATIVO", "ATIVO", ALVOS_B3),
    ("H2 o historico nao filtra por funcionario", HF, " and o.funcionario_id == func.id}", "}", ALVOS_B3),
    ("H4 o historico nao informa a operacao da reversao", HF,
     "e.motivo if e else None, e.id if e else None", "e.motivo if e else None, None", ALVOS_B3),
    ("H5 o historico nao informa o motivo do estorno", HF,
     "e.data if e else None, e.motivo if e else None", "e.data if e else None, None", ALVOS_B3),
    ("H6 o historico nao e ordenado por data", HF, "        itens.sort(key=lambda i: i.data)", "        pass", ALVOS_B3),
    ("H7 o historico aceita funcionario inexistente", HF, "        if func is None:", "        if False:", ALVOS_B3),
    ("H8 o historico usa a conta errada", HF, "p.conta_id, contas[p.conta_id],", "p.conta_id, meios[p.meio_id],", ALVOS_B3),
]

UI = RAIZ / "src" / "casa_v2" / "interface"
ALVOS_C1 = ["tests/test_interface_formatacao.py", "tests/test_interface_fluxos.py"]

# Camada da interface sem Flet (DEV-01C1). Uso: ... mutacao.py --c1 [saida.txt]
MUTACOES_C1 = [
    ("U1 agrupamento ambiguo de milhar e aceito (1.23)", UI / "formatacao.py",
     r"(\d{1,3}(?:\.\d{3})+|\d+)", r"(\d{1,3}(?:\.\d{1,3})+|\d+)", ALVOS_C1),
    ("U2 valor acima do limite e aceito", UI / "formatacao.py", "    if centavos > MAX_CENTAVOS:", "    if False:", ALVOS_C1),
    ("U3 valor negativo perde o sinal", UI / "formatacao.py",
     'sinal = "-" if centavos < 0 else ""', 'sinal = ""', ALVOS_C1),
    ("U4 bool e aceito como centavos", UI / "formatacao.py",
     "    if type(centavos) is not int:", "    if not isinstance(centavos, int):", ALVOS_C1),
    ("U5 digitos nao ASCII sao aceitos na data", UI / "formatacao.py",
     r'(\d{2})/(\d{2})/(\d{4})", re.ASCII)', r'(\d{2})/(\d{2})/(\d{4})", 0)', ALVOS_C1),
    ("U6 o operation_id e trocado depois de um sucesso", UI / "submissao.py",
     "            self.concluida = True ", "            self._id = None\n            self.concluida = True ", ALVOS_C1),
    ("U7 falha incerta troca o operation_id", UI / "submissao.py",
     "                if traduzir(exc).definitivo:", "                if True:", ALVOS_C1),
    ("U8 clique repetido nao e barrado no envio", UI / "submissao.py",
     '            raise SubmissaoEmAndamento("envio em andamento")\n        try:\n            try:',
     '            pass\n        try:\n            try:', ALVOS_C1),
    ("U9 saldo negativo e enviado sem a confirmacao do usuario", UI / "fluxos.py",
     "        if previa.exige_confirmacao and confirmou_saldo_negativo is not True:", "        if False:", ALVOS_C1),
    ("U10 previa obsoleta de pagamento nao e descartada", UI / "fluxos.py",
     "        if d.ok or d.previa_obsoleta:\n            self.invalidar()\n        return d\n\n\n# ------------------------------------------------------------------ estorno",
     "        if d.ok:\n            self.invalidar()\n        return d\n\n\n# ------------------------------------------------------------------ estorno", ALVOS_C1),
    ("U11 o estorno nao exige a confirmacao explicita", UI / "fluxos.py",
     "        if confirmou is not True:", "        if False:", ALVOS_C1),
    ("U12 a previa do estorno e descartada em falha incerta", UI / "fluxos.py",
     'registrado.")\n        if d.ok or d.previa_obsoleta:', 'registrado.")\n        if True:', ALVOS_C1),
    ("U13 historia indeterminada deixa de ter mensagem propria", UI / "mensagens.py",
     "isinstance(exc, rp.HistoriaPendente)", "isinstance(exc, rp.CadeiaInvalida)", ALVOS_C1),
    ("U14 confirmacao de saldo negativo invalida nao descarta a previa", UI / "mensagens.py",
     "    if isinstance(exc, ConfirmacaoDeSaldoNegativoInvalida):", "    if False:", ALVOS_C1),
    ("U15 falha de banco passa a ser definitiva", UI / "mensagens.py",
     '"seguro e não duplica.", definitivo=False, recarregar=True)', '"seguro e não duplica.", definitivo=True, recarregar=True)',
     ALVOS_C1),
    ("U16 estorno duplicado nao pede recarregar", UI / "mensagens.py",
     "previa_obsoleta=trecho in _RECARREGAR, recarregar=trecho in _RECARREGAR)", "previa_obsoleta=False, recarregar=False)",
     ALVOS_C1),
    ("U17 a lista vista usa uma cabeca fixa", UI / "adaptadores.py",
     "self._visao = (lista.revisao, lista.cabeca)", 'self._visao = (lista.revisao, "0" * 64)', ALVOS_C1),
    ("U18 meios exclusivos de entrada sao oferecidos", UI / "adaptadores.py",
     'm.natureza != "entrada" and ', "", ALVOS_C1),
    ("U19 meios de cheque sao oferecidos", UI / "adaptadores.py", " and m.id not in cheques)", ")", ALVOS_C1),
    ("U20 todo pagamento do historico pode ser estornado", UI / "adaptadores.py",
     "i.estorno_operacao_id, i.situacao != ESTORNADO) for i in h.itens)", "i.estorno_operacao_id, True) for i in h.itens)",
     ALVOS_C1),
    ("U21 o total pago inclui pagamentos estornados", UI / "adaptadores.py",
     "pago = sum(i.valor_centavos for i in h.itens if i.situacao != ESTORNADO)", "pago = sum(i.valor_centavos for i in h.itens)",
     ALVOS_C1),
    ("U22 o aviso de saldo negativo some da previa", UI / "fluxos.py",
     "        if previa.exige_confirmacao:\n            aviso_texto", "        if False:\n            aviso_texto", ALVOS_C1),
]

CF = RAIZ / "src" / "casa_v2" / "aplicacao" / "consultas_financeiras.py"
UIC = UI / "consultas.py"
ALVOS_C2 = ["tests/test_consultas_financeiras.py", "tests/test_interface_consultas.py"]

# Consultas financeiras centralizadas e adaptadores puros (DEV-01C2). Uso: ... mutacao.py --c2 [saida.txt]
MUTACOES_C2 = [
    ("C2_1 saldo apos cheques soma em vez de subtrair cheques emitidos", CF,
     "apos_cheques = real_conta - cheques_conta", "apos_cheques = real_conta + cheques_conta", ALVOS_C2),
    ("C2_2 conta aberta depois da referencia nao e filtrada", CF,
     "if c.data_abertura > ref:\n                continue", "if False:\n                continue", ALVOS_C2),
    ("C2_3 obrigacao tecnica de funcionario vaza para pendencias", CF,
     "if not calc.obrigacao_de_fornecedor(o):\n                continue", "if False:\n                continue", ALVOS_C2),
    ("C2_4 obrigacao futura aparece antes da data de origem", CF,
     "if o.data_origem > ref:\n                continue", "if False:\n                continue", ALVOS_C2),
    ("C2_5 obrigacao quitada ou em compensacao ganha janela de vencimento", CF,
     "janelas = calc.janela_vencimento(o.vencimento, ref) if em_aberto else ()",
     "janelas = calc.janela_vencimento(o.vencimento, ref)", ALVOS_C2),
    ("C2_6 filtro de fornecedor nas pendencias e ignorado", CF,
     "if forn_id is not None and o.fornecedor_id != forn_id:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_7 filtro de janela nas pendencias e ignorado", CF,
     "if janela != JANELA_TODAS and janela not in janelas:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_8 filtro de situacao nas pendencias e ignorado", CF,
     "if situacao != SITUACAO_TODAS and estado_atual != situacao:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_9 obrigacao tecnica vira divida vinculada no historico de funcionario", CF,
     "ob_id, ob_desc, ob_venc = None, None, None",
     "ob_id, ob_desc, ob_venc = ob.id, ob.descricao, ob.vencimento", ALVOS_C2),
    ("C2_10 pagamento comum estornado aparece como ativo no historico", CF,
     "situacao = SITUACAO_PAGAMENTO_ESTORNADO if est is not None else SITUACAO_PAGAMENTO_ATIVO",
     "situacao = SITUACAO_PAGAMENTO_ATIVO", ALVOS_C2),
    ("C2_11 cheque ignora eventos e fica sempre como emitido no historico", CF,
     "est_cheque = domain.estado_cheque_em_eventos(list(evs)).value",
     'est_cheque = "EMITIDO"', ALVOS_C2),
    ("C2_12 filtro por conta no historico e ignorado", CF,
     "if cnt_id is not None and p.conta_id != cnt_id:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_13 historico nao ordena cronologicamente por data", CF,
     "itens.sort(key=lambda i: i.data)", "pass", ALVOS_C2),
    ("C2_14 adaptador nao marca alerta quando saldo apos cheques fica negativo", UIC,
     "elif c.saldo_apos_cheques_centavos < 0:\n                obs_saldo, alerta = \"Saldo insuficiente após cheques emitidos\", True",
     "elif c.saldo_apos_cheques_centavos < 0:\n                obs_saldo, alerta = \"Saldo insuficiente após cheques emitidos\", False",
     ALVOS_C2),
    ("C2_15 adaptador nao indica disponivel operacional negativo", UIC,
     "disp_neg = pos.disponivel_operacional_centavos < 0", "disp_neg = False", ALVOS_C2),
    ("C2_16 filtro de vencimento inicial nas pendencias e ignorado", CF,
     "if vencimento_inicio is not None and o.vencimento < vencimento_inicio:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_17 filtro de vencimento final nas pendencias e ignorado", CF,
     "if vencimento_fim is not None and o.vencimento > vencimento_fim:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_18 filtro de data inicial no historico e ignorado", CF,
     "if data_inicio is not None and p.data < data_inicio:\n                continue",
     "if False:\n                continue", ALVOS_C2),
    ("C2_19 filtro de data final no historico e ignorado", CF,
     "if data_fim is not None and p.data > data_fim:\n                continue",
     "if False:\n                continue", ALVOS_C2),
]

TF = RAIZ / "src" / "casa_v2" / "tela_financeiro.py"
TFU = RAIZ / "src" / "casa_v2" / "tela_funcionarios.py"
NAV = RAIZ / "src" / "casa_v2" / "navegacao.py"
ALVOS_C2_AJUSTES = ["tests/test_c2_ajustes_interface.py"]

# Correções de interface pós-homologação visual do C2 (P1 a P5 e navegação). Uso: ... mutacao.py --c2-ajustes [saida.txt]
MUTACOES_C2_AJUSTES = [
    ("A1 P1 filtro de fornecedor volta a dividir a linha em colunas estreitas", TF,
     "_campo_largo(self.filtro_fornecedor, COL_INTEIRA)",
     '_campo_largo(self.filtro_fornecedor, {"xs": 12, "md": 4})', ALVOS_C2_AJUSTES),
    ("A2 P2 formulario nao e limpo depois do pagamento registrado", TFU,
     "            if d.ok:\n                self.limpar_formulario_pagamento()",
     "            if False:\n                self.limpar_formulario_pagamento()", ALVOS_C2_AJUSTES),
    ("A3 P2 formulario tambem e apagado quando a previa esta obsoleta", TFU,
     "            if d.ok:\n                self.limpar_formulario_pagamento()",
     "            if d.ok or d.previa_obsoleta:\n                self.limpar_formulario_pagamento()", ALVOS_C2_AJUSTES),
    ("A4 P2 mensagem de sucesso nao some ao iniciar novo preenchimento", TFU,
     "    async def mudar_pagamento(self, e):\n        self.encerrar_mensagem_de_pagamento_registrado()\n",
     "    async def mudar_pagamento(self, e):\n", ALVOS_C2_AJUSTES),
    ("A5 P2 previa e confirmacao nao sao reinicializadas depois do sucesso", TFU,
     "            self.limpar_previa_pagamento()\n            if d.ok:\n                self.limpar_formulario_pagamento()",
     "            if d.ok:\n                self.limpar_formulario_pagamento()", ALVOS_C2_AJUSTES),
    ("A6 P3 erro da secao volta a repetir-se no topo da tela", TF,
     '        msg = self._erro_geral or ""',
     '        msg = self._erro_geral or self.erros_secao[self.indice_secao] or ""', ALVOS_C2_AJUSTES),
    ("A7 P3 cartao de erro deixa de ocupar a largura da secao", TF,
     'col={"xs": 12},\n        ),\n    ])',
     'col={"xs": 6},\n        ),\n    ])', ALVOS_C2_AJUSTES),
    ("A8 P4 faixa compacta volta a encolher ao tamanho do conteudo", NAV,
     "spacing=0, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)",
     "spacing=0, horizontal_alignment=ft.CrossAxisAlignment.START)", ALVOS_C2_AJUSTES),
    ("A9 P5 cartoes deixam de igualar a altura na linha", TF,
     "intrinsic_height=len(grupo) > 1,", "intrinsic_height=False,", ALVOS_C2_AJUSTES),
    ("A10 P5 cartoes de metrica ganham altura fixa", TF,
     "        border=ft.Border.all(2, tema.DOURADO) if destaque else None,\n        expand=1,\n    )",
     "        border=ft.Border.all(2, tema.DOURADO) if destaque else None,\n        expand=1,\n        height=120,\n    )", ALVOS_C2_AJUSTES),
    ("A10b P5 cartoes de conta ganham altura fixa", TF,
     "        borda=ft.Border.all(2, tema.ALERTA) if negativo else ft.Border.all(1, tema.BORDA if conta.ativo else tema.SECUNDARIO),\n        expand=1,\n    )",
     "        borda=ft.Border.all(2, tema.ALERTA) if negativo else ft.Border.all(1, tema.BORDA if conta.ativo else tema.SECUNDARIO),\n        expand=1,\n        height=120,\n    )", ALVOS_C2_AJUSTES),
    ("A11 P5 grade de cartoes ignora o redimensionamento da janela", NAV,
     "            ouvinte(atual if atual_valida else None)", "            pass", ALVOS_C2_AJUSTES),
    ("A13 P1 dropdown deixa de ocupar a coluna e volta a cortar o valor selecionado", TF,
     "    dropdown.expand = True\n    return ft.Row", "    return ft.Row", ALVOS_C2_AJUSTES),
    ("A12 navegacao deixa de recarregar o financeiro ao voltar de Funcionarios", NAV,
     "            self.financeiro.carregar()\n", "            pass\n", ALVOS_C2_AJUSTES),
    ("A14 P1 secao de posicao deixa de esticar o painel consolidado em erro", TF,
     "            painel(\n"
     '                "Posição consolidada",\n'
     "                [self.resumo_referencia_posicao, self.cards_consolidados, self.situacao_disponivel_texto],\n"
     '                "Resumo global das contas abertas até a data de referência e compromissos de fornecedores.",\n'
     "            ),\n"
     "        ], spacing=16, visible=False, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)",
     "            painel(\n"
     '                "Posição consolidada",\n'
     "                [self.resumo_referencia_posicao, self.cards_consolidados, self.situacao_disponivel_texto],\n"
     '                "Resumo global das contas abertas até a data de referência e compromissos de fornecedores.",\n'
     "            ),\n"
     "        ], spacing=16, visible=False)",
     ALVOS_C2_AJUSTES),
    ("A15 P2 historico de funcionarios volta a quebrar data e valor em colunas estreitas", TFU,
     "            ft.Row(\n"
     "                [\n"
     "                    ft.Text(i.data, no_wrap=True),\n"
     "                    ft.Text(i.valor, weight=ft.FontWeight.BOLD, no_wrap=True),\n"
     "                    ft.Text(i.situacao, color=tema.ALERTA if i.estornado else tema.SUCESSO, no_wrap=True),\n"
     "                ],\n"
     "                wrap=True,\n"
     "                spacing=12,\n"
     "                run_spacing=4,\n"
     "            ),",
     "            ft.ResponsiveRow([ft.Text(i.data, col={\"xs\": 4, \"sm\": 3}),\n"
     "                              ft.Text(i.valor, col={\"xs\": 4, \"sm\": 3}, weight=ft.FontWeight.BOLD),\n"
     "                              ft.Text(i.situacao, col={\"xs\": 4, \"sm\": 3},\n"
     "                                      color=tema.ALERTA if i.estornado else tema.SUCESSO)], spacing=8),",
     ALVOS_C2_AJUSTES),
]

# M4.2-D2: prova localizada da navegação, dos cartões, dos estados de preparo e da confirmação de criação.
ALVOS_D2 = ["tests/test_inicio_premium.py", "tests/test_navegacao_cinco_areas.py", "tests/test_inicializacao.py"]
MUTACOES_D2 = [
    ("D2_1 selecao invertida", NAV, "            selecionado = item.chave == self.ativo\n",
     "            selecionado = item.chave != self.ativo\n", ALVOS_D2),
    ("D2_2 icone bancario incorreto", TF, 'conta.natureza_conta.casefold() == "banco"',
     'conta.natureza_conta.casefold() != "banco"', ALVOS_D2),
    ("D2_3 estado de preparo invertido", RAIZ / "src" / "casa_v2" / "tela_inicio.py",
     "        concluido = passo is None\n", "        concluido = passo is not None\n", ALVOS_D2),
    ("D2_4 criacao sem confirmacao", RAIZ / "src" / "casa_v2" / "main.py",
     "criar_banco_novo(self.caminhos, confirmado=True)", "criar_banco_novo(self.caminhos, confirmado=False)", ALVOS_D2),
]

# M4.2-D3: prova localizada de filtros recolhíveis (aplicado x editado), prévia, saldo negativo, ações e navegação de Pendências e Movimentações.
TM = RAIZ / "src" / "casa_v2" / "tela_movimentacoes.py"
COMP = RAIZ / "src" / "casa_v2" / "componentes.py"
ALVOS_D3 = ["tests/test_d3_movimentacoes_pendencias.py", "tests/test_movimentacoes_interface.py"]
MUTACOES_D3 = [
    ("D3_1 resumo acompanha a edicao (aplicado ignorado)", TF,
     "        if aplicou or self._aplicados_pendencias is None:\n            self._aplicados_pendencias = atual\n",
     "        if True:\n            self._aplicados_pendencias = atual\n", ALVOS_D3),
    ("D3_2 periodo invalido aparece como aplicado", TF,
     '            self._sincronizar_resumo_historico()\n            self.resumo_entradas.value = ""',
     '            self._sincronizar_resumo_historico(aplicou=True)\n            self.resumo_entradas.value = ""', ALVOS_D3),
    ("D3_3 confirmar habilitado com saldo negativo", TM,
     "            self.btn_confirmar.disabled = r.exige_confirmacao\n", "            self.btn_confirmar.disabled = False\n", ALVOS_D3),
    ("D3_4 aviso de saldo negativo escondido", TM,
     "            self.bloco_aviso.visible = bool(r.aviso)\n", "            self.bloco_aviso.visible = False\n", ALVOS_D3),
    ("D3_5 caixa de confirmacao do negativo some", TM,
     "            self.saldo_negativo.visible = r.exige_confirmacao\n", "            self.saldo_negativo.visible = False\n", ALVOS_D3),
    ("D3_6 Pagar oferecido em obrigacao encerrada", TF,
     '        if (self.ao_pagar is not None and item.em_aberto and item.saldo_aberto_centavos > 0\n                and item.estado_codigo != "CANCELADA"):\n',
     "        if (self.ao_pagar is not None and item.saldo_aberto_centavos >= 0):\n", ALVOS_D3),
    ("D3_7 Nova obrigacao leva ao formulario errado", NAV,
     'ao_nova_obrigacao=lambda: self.ir_para("obrigacao")', 'ao_nova_obrigacao=lambda: self.ir_para("entrada")', ALVOS_D3),
    ("D3_8 resumo mostra o identificador, nao o rotulo", TF,
     "next((o.text for o in dropdown.options if o.key == dropdown.value), \"\")",
     "next((o.text for o in dropdown.options if o.text == dropdown.value), \"\")", ALVOS_D3),
    ("D3_9 quadro da previa sobrevive a edicao", TM,
     "        self.previa_valores.controls, self.previa_valores.visible = [], False\n", "        self.previa_valores.controls = []\n", ALVOS_D3),
    ("D3_10 recolher nao esconde o corpo dos filtros", COMP,
     "        self.expandido = not self.expandido\n        self.corpo.visible = self.expandido\n",
     "        self.expandido = not self.expandido\n        self.corpo.visible = True\n", ALVOS_D3),
]

# M4.2-D4: remodelagem de Cadastros. Só comportamentos críticos: situação dita por texto, seleção, homônimos, ordem de foco, destino das
# sub-abas e ações compatíveis com a situação. Nada de mutante para detalhe estético.
TC = RAIZ / "src" / "casa_v2" / "tela_cadastros.py"
TFUN = RAIZ / "src" / "casa_v2" / "tela_funcionarios.py"
ALVOS_D4 = ["tests/test_d4_cadastros.py", "tests/test_cadastros_interface.py", "tests/test_tela_funcionarios.py"]
MUTACOES_D4 = [
    ("D4_1 inativo com selo de ativo (fundo verde)", COMP,
     "fundo=tema.SUPERFICIE_SUCESSO if ativo else tema.HOVER)]", "fundo=tema.SUPERFICIE_SUCESSO)]", ALVOS_D4),
    ("D4_2 selo diz sempre Ativo", COMP,
     "marcas = [selo(situacao, ft.Icons.CHECK_CIRCLE", 'marcas = [selo("Ativo", ft.Icons.CHECK_CIRCLE', ALVOS_D4),
    ("D4_3 item escolhido nao e marcado na listagem", COMP,
     "    if selecionado:\n        marcas.insert(", "    if False:\n        marcas.insert(", ALVOS_D4),
    ("D4_4 lista de funcionarios perde a desambiguacao de homonimos", TFUN,
     "linha_cadastro(titulo_funcionario(i), i.situacao", "linha_cadastro(i.nome, i.situacao", ALVOS_D4),
    ("D4_5 selecao da lista de catalogos nao acompanha o seletor", TC,
     "selecionado=i.id == self.selecao.value) for i in self.itens] or [", "selecionado=False) for i in self.itens] or [", ALVOS_D4),
    ("D4_6 selecao da lista de contas ignora a conferencia do texto (DT-01)", TC,
     "selecionado=i.id == self._selecao_id()) for i in self.itens] or [", "selecionado=i.id == self.selecao.value) for i in self.itens] or [", ALVOS_D4),
    ("D4_7 ordem de foco da abertura de conta trocada", TC,
     "ft.ResponsiveRow([self.nome, _campo_largo(self.tipo, COL_DUAS), self.saldo, self.data],",
     "ft.ResponsiveRow([self.nome, self.saldo, _campo_largo(self.tipo, COL_DUAS), self.data],", ALVOS_D4),
    ("D4_8 todas as sub-abas levam a primeira secao", TC,
     "aba(t, self._escolher(i), icone=ICONES_CADASTROS[i])", "aba(t, self._escolher(0), icone=ICONES_CADASTROS[i])", ALVOS_D4),
    ("D4_9 todas as sub-abas aparecem selecionadas", COMP,
     "botao.bgcolor = tema.DOURADO if selecionada else tema.SUPERFICIE", "botao.bgcolor = tema.DOURADO", ALVOS_D4),
    ("D4_10 Inativar oferecido para item ja inativo (catalogos)", TC,
     "self.btn_inativar.visible = bool(item and item.ativo)", "self.btn_inativar.visible = bool(item)", ALVOS_D4),
    ("D4_11 Inativar oferecido para funcionario ja inativo", TFUN,
     "self.btn_inativar.visible = bool(item and item.ativo)", "self.btn_inativar.visible = bool(item)", ALVOS_D4),
    ("D4_12 inicializacao de meios sempre desabilitada", TC,
     "self.btn.disabled = not lista.faltantes", "self.btn.disabled = True", ALVOS_D4),
    ("D4_14 homonimos de funcionarios perdem o numero na lista", TFUN,
     "return item.nome + item.rotulo[len(prefixo):] if", "return item.nome if", ALVOS_D4),
    ("D4_13 lista de contas esconde tipo e saldo inicial", TC,
     'detalhe=f"{i.tipo} · saldo inicial {i.saldo_inicial} · aberta em {i.data_abertura}"', 'detalhe=f"aberta em {i.data_abertura}"', ALVOS_D4),
]

# M4.2-D5: acabamento visual. Só comportamento que carrega significado: aviso de filtro não aplicado, indicadores por largura, ID completo,
# aviso de escopo presente, mensagem no painel certo, ordem do par de painéis, título de Funcionários, detalhes do erro e progresso real.
TI = RAIZ / "src" / "casa_v2" / "tela_inicio.py"
MAIN = RAIZ / "src" / "casa_v2" / "main.py"
ALVOS_D5 = ["tests/test_d5_acabamento.py", "tests/test_d3_movimentacoes_pendencias.py", "tests/test_c2_ajustes_interface.py",
            "tests/test_inicializacao.py", "tests/test_inicio_premium.py"]
MUTACOES_D5 = [
    ("D5_1 aviso de filtro nao aplicado some", COMP,
     "        self.aviso.visible = nao_aplicado\n", "        self.aviso.visible = False\n", ALVOS_D5),
    ("D5_2 indicadores secundarios sempre em duas colunas", TF,
     "secundarios = 2 if largura >= LARGURA_CARTOES_EM_PARES else 1", "secundarios = 2", ALVOS_D5),
    ("D5_3 ID da obrigacao truncado", TF,
     'f"ID: {item.obrigacao_id}", size=tokens.TAM_AUXILIAR', 'f"ID: {item.obrigacao_id[:8]}", size=tokens.TAM_AUXILIAR', ALVOS_D5),
    ("D5_4 aviso de escopo removido da tela", TF,
     "                self.aviso_escopo,", "                ft.Container(),", ALVOS_D5),
    ("D5_5 erro de cadastro aparece no painel de gerenciamento", TC,
     'self.cad_id, self.nome, onde="cadastro")', 'self.cad_id, self.nome, onde="gerenciar")', ALVOS_D5),
    ("D5_6 mensagem duplicada em todos os paineis", TC,
     "slot.controls = [self.status] if nome == onde else []", "slot.controls = [self.status]", ALVOS_D5),
    ("D5_7 mensagem de abrir conta posta no painel de gerenciar", TC,
     '                self.slots["cadastro"]],', '                self.slots["gerenciar"]],', ALVOS_D5),
    ("D5_8 ordem do par de paineis trocada", TC,
     "self.controle.content = ft.Row([self.esquerdo, self.direito], spacing=tokens.ESPACO_L,",
     "self.controle.content = ft.Row([self.direito, self.esquerdo], spacing=tokens.ESPACO_L,", ALVOS_D5),
    ("D5_9 limite do par de paineis fora do lugar", TC,
     "largura >= LARGURA_PAR_DE_PAINEIS", "largura > LARGURA_PAR_DE_PAINEIS", ALVOS_D5),
    ("D5_10 titulo repetido na aba Cadastro de Funcionarios", TFUN,
     "self.titulo_secao.visible = self.descricao_secao.visible = indice != 0", "self.titulo_secao.visible = self.descricao_secao.visible = True", ALVOS_D5),
    ("D5_11 detalhes tecnicos do erro sempre abertos", MAIN,
     "spacing=tokens.ESPACO_XS, visible=False)", "spacing=tokens.ESPACO_XS, visible=True)", ALVOS_D5),
    ("D5_12 separar_detalhe apaga a mensagem", MAIN,
     "    return mensagem, \"\"", "    return \"\", \"\"", ALVOS_D5),
    ("D5_13 progresso desligado dos passos reais", TI,
     "self.barra.value = (3 - len(pendentes)) / 3", "self.barra.value = 0", ALVOS_D5),
    ("D5_14 aba selecionada sem marca de borda", COMP,
     "if selecionada else None,\n        padding", "if False else None,\n        padding", ALVOS_D5),
    ("D5_15 concordancia de categorias perdida", TC,
     '"cadastrados" if entidade == "fornecedor" else "cadastradas"', '"cadastrados"', ALVOS_D5),
]

CFG = RAIZ / "src" / "casa_v2" / "aplicacao" / "configuracao.py"
CAD = RAIZ / "src" / "casa_v2" / "aplicacao" / "cadastros.py"
CNT = RAIZ / "src" / "casa_v2" / "aplicacao" / "contas_financeiras.py"
ALVOS_M1 = ["tests/test_inicio_operacao.py", "tests/test_cadastros_base.py", "tests/test_contas_financeiras.py"]

# Fundacao operacional M1 (inicio da operacao, cadastros base, meios e contas). Uso: ... mutacao.py --m1 [saida.txt]
MUTACOES_M1 = [
    ("M1_1 inicio_operacao aceita data futura", CFG,
     '        if data_inicio > hoje_atual:\n            raise domain.ValidationError("inicio_operacao: data futura")',
     '        if False:\n            raise domain.ValidationError("inicio_operacao: data futura")', ALVOS_M1),
    ("M1_1b inicio_operacao aceita inicio posterior ao corte", CFG,
     '            if ledger.data_corte is not None and data_inicio > ledger.data_corte:\n                raise domain.ValidationError("inicio_operacao: posterior ao corte")',
     '            if False:\n                raise domain.ValidationError("inicio_operacao: posterior ao corte")', ALVOS_M1),
    ("M1_2 inicio_operacao nao verifica request_hash contra resultado", CFG,
     '        if esperado != req_hash:\n            raise CadeiaInvalida("inicio_operacao: request_hash diverge do resultado persistido")',
     '        if False:\n            raise CadeiaInvalida("inicio_operacao: request_hash diverge do resultado persistido")', ALVOS_M1),
    ("M1_3 inicio_operacao permite segunda configuracao na transacao", R,
     '                if ja_inicio > 0:\n                    raise domain.ValidationError("inicio_operacao: ja configurada")',
     '                if False:\n                    raise domain.ValidationError("inicio_operacao: ja configurada")', ALVOS_M1),
    ("M1_4 cadastros ignoram limite de 200 caracteres", CAD,
     '    if len(nome) > MAX_NOME:', '    if len(nome.strip()) > MAX_NOME:', ALVOS_M1),
    ("M1_5 cadastros aceitam situacao igual a atual", CAD,
     '            if antigo.ativo is ativo:\n                raise domain.ValidationError(f"{self._entidade}: situacao ja e a solicitada")',
     '            if False:\n                raise domain.ValidationError(f"{self._entidade}: situacao ja e a solicitada")', ALVOS_M1),
    ("M1_6 meios padrao classificam cheque como comum", CAD,
     '("cheque", "Cheque", "saida", domain.TipoInstrumento.CHEQUE.value),',
     '("cheque", "Cheque", "saida", domain.TipoInstrumento.COMUM.value),', ALVOS_M1),
    ("M1_7 inicializacao de meios duplica existentes", CAD,
     '                if nome.strip().casefold() in existentes:\n                    ja_existentes.append(nome)\n                    continue',
     '                if False:\n                    ja_existentes.append(nome)\n                    continue', ALVOS_M1),
    ("M1_8 conta aceita saldo inicial negativo", CNT,
     '    if type(saldo_centavos) is not int or saldo_centavos < 0 or saldo_centavos > MAX_CENTAVOS:',
     '    if type(saldo_centavos) is not int or saldo_centavos > MAX_CENTAVOS:', ALVOS_M1),
    ("M1_9 conta aceita data anterior ao inicio da operacao", CNT,
     '        if data_abertura < inicio.data:\n            raise domain.ValidationError("conta.data_abertura: anterior ao inicio da operacao")',
     '        if False:\n            raise domain.ValidationError("conta.data_abertura: anterior ao inicio da operacao")', ALVOS_M1),
    ("M1_10 conta aceita data futura", CNT,
     '        if data_abertura > hoje_atual:\n            raise domain.ValidationError("conta.data_abertura: data futura")',
     '        if False:\n            raise domain.ValidationError("conta.data_abertura: data futura")', ALVOS_M1),
    ("M1_11 conta aceita tipo diferente de caixa/banco", CNT,
     '    if norm not in TIPOS_CONTA:', '    if False:', ALVOS_M1),
    ("M1_12 abertura de conta nao passa precondicao de revisao e cabeca", CNT,
     '            return replace(ledger, contas=ledger.contas + (nova,)), {"conta_id": conta_id}\n\n'
     '        return self.repo.executar(\n'
     '            operation_id=operation_id,\n'
     '            tipo=tipo_op,\n'
     '            request_hash=hash_pedido(tipo_op, pedido),\n'
     '            transformar=transformar,\n'
     '            esperado_revisao=esperado,\n'
     '            esperado_cabeca=cabeca,',
     '            return replace(ledger, contas=ledger.contas + (nova,)), {"conta_id": conta_id}\n\n'
     '        return self.repo.executar(\n'
     '            operation_id=operation_id,\n'
     '            tipo=tipo_op,\n'
     '            request_hash=hash_pedido(tipo_op, pedido),\n'
     '            transformar=transformar,\n'
     '            esperado_revisao=None,\n'
     '            esperado_cabeca=None,', ALVOS_M1),
]


MOV = RAIZ / "src" / "casa_v2" / "aplicacao" / "movimentacoes.py"
CONS = RAIZ / "src" / "casa_v2" / "aplicacao" / "consultas_financeiras.py"
ALVOS_M2 = ["tests/test_movimentacoes.py"]
ALVOS_M2_TIPOS = ["tests/test_movimentacoes.py", "tests/test_historia_recuperacao.py"]

# Movimentacoes essenciais M2 (entradas, obrigacoes e pagamentos de fornecedor, historico de entradas). Uso: ... mutacao.py --m2
MUTACOES_M2 = [
    ("N1 entrada aceita data futura", MOV,
     '            if data > hoje:\n                raise domain.ValidationError("entrada: data futura")',
     '            if False:\n                raise domain.ValidationError("entrada: data futura")', ALVOS_M2),
    ("N2 entrada aceita conta inativa", MOV,
     '            _exigir_ativo(_achar(ledger.contas, conta_id, "conta"), "conta")\n            _conferir_meio_de_movimentacao(ledger, meio_id)',
     '            _achar(ledger.contas, conta_id, "conta")\n            _conferir_meio_de_movimentacao(ledger, meio_id)', ALVOS_M2),
    ("N3 meio com indicio de cheque e aceito", MOV,
     '    if meio.id in domain.meios_com_indicio_de_cheque(ledger):', '    if False:', ALVOS_M2),
    ("N4 meio inativo e aceito", MOV,
     '    meio = _exigir_ativo(_achar(ledger.meios, meio_id, "meio"), "meio")', '    meio = _achar(ledger.meios, meio_id, "meio")', ALVOS_M2),
    ("N5 valor zero e aceito", MOV,
     'if type(valor) is not int or not 0 < valor <= MAX_CENTAVOS:', 'if type(valor) is not int or not 0 <= valor <= MAX_CENTAVOS:', ALVOS_M2),
    ("N6 valor acima do limite e aceito", MOV,
     'if type(valor) is not int or not 0 < valor <= MAX_CENTAVOS:', 'if type(valor) is not int or not 0 < valor:', ALVOS_M2),
    ("N7 booleano e aceito como valor", MOV,
     'if type(valor) is not int or not 0 < valor <= MAX_CENTAVOS:', 'if not isinstance(valor, int) or not 0 < valor <= MAX_CENTAVOS:', ALVOS_M2),
    ("N8 descricao vazia e aceita", MOV, '    if obrigatorio and not aparado:', '    if False:', ALVOS_M2),
    ("N9 vencimento anterior a origem e aceito", MOV,
     '        if venc < origem:\n            raise domain.ValidationError("vencimento: anterior a data de origem")',
     '        if False:\n            raise domain.ValidationError("vencimento: anterior a data de origem")', ALVOS_M2),
    ("N10 obrigacao com origem futura e aceita", MOV,
     '            if origem > hoje:\n                raise domain.ValidationError("obrigacao: data de origem futura")',
     '            if False:\n                raise domain.ValidationError("obrigacao: data de origem futura")', ALVOS_M2),
    ("N11 obrigacao aceita fornecedor inativo", MOV,
     '            _exigir_ativo(_achar(ledger.fornecedores, fornecedor_id, "fornecedor"), "fornecedor")',
     '            _achar(ledger.fornecedores, fornecedor_id, "fornecedor")', ALVOS_M2),
    ("N12 obrigacao aceita categoria inativa", MOV,
     '            _exigir_ativo(_achar(ledger.categorias, categoria_id, "categoria"), "categoria")',
     '            _achar(ledger.categorias, categoria_id, "categoria")', ALVOS_M2),
    ("N13 pagamento acima do saldo em aberto e aceito pela regra do servico", MOV,
     '    if valor > aberto:\n        raise domain.ValidationError("pagamento: acima do saldo em aberto da obrigacao")',
     '    if False:\n        raise domain.ValidationError("pagamento: acima do saldo em aberto da obrigacao")', ALVOS_M2),
    ("N14 obrigacao quitada e aceita pela regra do servico", MOV,
     '    if aberto <= 0:\n        raise domain.ValidationError("obrigacao: quitada")',
     '    if False:\n        raise domain.ValidationError("obrigacao: quitada")', ALVOS_M2),
    ("N15 saldo negativo dispensa a confirmacao", MOV,
     '            if a.exige_confirmacao:\n                esperado = ', '            if False:\n                esperado = ', ALVOS_M2),
    ("N16 o token da confirmacao nao e comparado", MOV,
     'if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):', 'if confirmacao is None:', ALVOS_M2),
    ("N17 a fronteira do saldo negativo inclui zero", MOV,
     '        return self.projetado_hoje < 0', '        return self.projetado_hoje <= 0', ALVOS_M2),
    ("N18 pagamento sem precondicao de revisao e cabeca", MOV,
     '                                  transformar=transformar, esperado_revisao=previa.revisao,\n                                  esperado_cabeca=previa.cabeca)',
     '                                  transformar=transformar)', ALVOS_M2),
    ("N19 mudanca de dia entre previa e gravacao e ignorada", MOV,
     '            if hoje != previa.referencia:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")',
     '            if False:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")', ALVOS_M2),
    ("N20 obrigacao de funcionario e paga por aqui", MOV,
     '    if not calc.obrigacao_de_fornecedor(ob):\n        raise domain.ValidationError("obrigacao: nao e de fornecedor")',
     '    if False:\n        raise domain.ValidationError("obrigacao: nao e de fornecedor")', ALVOS_M2),
    ("N21 obrigacao cancelada e aceita", MOV,
     '    if ob.estado_operacional != "ativa":\n        raise domain.ValidationError("obrigacao: cancelada")',
     '    if False:\n        raise domain.ValidationError("obrigacao: cancelada")', ALVOS_M2),
    ("N22 pagamento aceita data futura", MOV,
     '    if data > hoje:\n        raise domain.ValidationError("pagamento: data futura")',
     '    if False:\n        raise domain.ValidationError("pagamento: data futura")', ALVOS_M2),
    ("N23 pagamento aceita data anterior a origem da obrigacao", MOV,
     '    if data < ob.data_origem:\n        raise domain.ValidationError("pagamento: anterior a origem da obrigacao")',
     '    if False:\n        raise domain.ValidationError("pagamento: anterior a origem da obrigacao")', ALVOS_M2),
    ("N24 historico de entradas ignora o fim do periodo", CONS,
     '            if data_fim is not None and e.data > data_fim:\n                continue',
     '            if False:\n                continue', ALVOS_M2),
    ("N25 historico de entradas ignora o filtro de conta", CONS,
     '            if cnt_id is not None and e.conta_id != cnt_id:\n                continue',
     '            if False:\n                continue', ALVOS_M2),
    ("N26 historico de entradas fora de ordem cronologica", CONS,
     'tuple(sorted(itens, key=lambda i: i.data))', 'tuple(itens)', ALVOS_M2),
    ("N27 total do historico de entradas nao soma", CONS,
     'sum(i.valor_centavos for i in ordenados))\n', '0)\n', ALVOS_M2),
    ("N28 a entrada deixa de estar classificada como financeira", R,
     '    "registrar_entrada",\n', '', ALVOS_M2_TIPOS),
    ("N29 o pagamento de fornecedor deixa de estar classificado como financeiro", R,
     '    "registrar_pagamento_fornecedor",\n', '', ALVOS_M2_TIPOS),
    ("N30 a obrigacao de fornecedor passa a ser cadastral (nao bloqueada na pendencia)", R,
     '    "alterar_situacao_categoria",\n    TIPO_LIBERACAO,', '    "alterar_situacao_categoria",\n    "criar_obrigacao_fornecedor",\n    TIPO_LIBERACAO,', ALVOS_M2_TIPOS),
]

# ---------------------------------------------------------------------------------------------- isolamento
ENC = RAIZ / "src" / "casa_v2" / "encerramento.py"
ALVOS_E21 = ["tests/test_encerramento_asyncio.py", "tests/test_e21_homonimos_selecionado.py"]
MUTACOES_E21 = [
    ("E31_1 soquete protegido nao tolera conexao reiniciada no shutdown", ENC,
     "        except ConnectionError:               # o par", "        except KeyboardInterrupt:               # o par", ALVOS_E21),
    ("E31_2 soquete protegido tolera qualquer OSError no shutdown", ENC,
     "        except ConnectionError:               # o par", "        except OSError:               # o par", ALVOS_E21),
    ("E31_3 erro de conexao do callback e suprimido", ENC,
     "            original(self, exc)\n        except BaseException:", "            original(self, exc)\n        except ConnectionError:\n            pass\n        except BaseException:", ALVOS_E21),
    ("E31_4 callback executado duas vezes", ENC,
     "        try:\n            original(self, exc)\n", "        try:\n            self._protocol.connection_lost(exc)\n            original(self, exc)\n", ALVOS_E21),
    ("E31_5 soquete real nao e devolvido apos falha nao relacionada", ENC,
     "                self._sock = sock\n            raise", "                pass\n            raise", ALVOS_E21),
    ("E31_6 marca de idempotencia nao gravada", ENC,
     "    setattr(protegido, _MARCA, True)\n", "    pass\n", ALVOS_E21),
    ("E31_7 protecao nunca e aplicada", ENC,
     "    classe._call_connection_lost = _envolver(original)\n    return True", "    return False", ALVOS_E21),
    ("E31_8 soquete protegido nao fecha o soquete real", ENC,
     "        return self._real.close()", "        return None", ALVOS_E21),
    ("E31_9 soquete protegido nao chama o shutdown real", ENC,
     "            return self._real.shutdown(*args)", "            return None", ALVOS_E21),
    ("E31_10 runtime incompativel aceito em silencio", ENC,
     "    if codigo is None or not _NOMES_ESPERADOS <= set(codigo.co_names):", "    if False:", ALVOS_E21),
    ("E21_6 protecao nao e aplicada no ponto de entrada", MAIN,
     "    proteger_encerramento_asyncio()             # A1", "    pass             # A1", ALVOS_E21),
    ("E21_8 Selecionado dos catalogos sem a numeracao dos homonimos", TC,
     'f"Selecionado: {item.titulo} · {item.situacao}" if item else "Nenhum item selecionado"',
     'f"Selecionado: {item.nome} · {item.situacao}" if item else "Nenhum item selecionado"', ALVOS_E21),
    ("E21_9 Selecionado de funcionarios sem a numeracao dos homonimos", TFUN,
     'f"Selecionado: {titulo_funcionario(item)} · {item.situacao}" if item', 'f"Selecionado: {item.nome} · {item.situacao}" if item', ALVOS_E21),
]

# Extrato individual da conta (FIN-01B): servico, adaptador, painel e mensagens. Uso: ... mutacao.py --fin01b
EXT_UI = RAIZ / "src" / "casa_v2" / "tela_extrato.py"
EXT_AD = RAIZ / "src" / "casa_v2" / "interface" / "consultas.py"
EXT_TC = RAIZ / "src" / "casa_v2" / "tela_cadastros.py"
EXT_MSG = RAIZ / "src" / "casa_v2" / "interface" / "mensagens.py"
ALVOS_FIN01B = ["tests/test_extrato_conta.py", "tests/test_extrato_interface.py"]
MUTACOES_FIN01B = [
    ("X1 debito antes do credito no mesmo dia", CONS,
     "grupo = 2 if valor_inf is not None else (0 if credito else 1)", "grupo = 2 if valor_inf is not None else (1 if credito else 0)", ALVOS_FIN01B),
    ("X2 ordem do mesmo dia ignora a posicao no ledger", CONS,
     "return (self.data, self.grupo, self.ordem_tipo, self.posicao, self.origem_id)", "return (self.data, self.grupo, self.ordem_tipo, self.origem_id)", ALVOS_FIN01B),
    ("X3 estorno de pagamento ignorado", CONS,
     "if p is not None and es.data <= ref:", "if False:", ALVOS_FIN01B),
    ("X4 estorno de pagamento posterior a referencia incluido", CONS,
     "if p is not None and es.data <= ref:", "if p is not None:", ALVOS_FIN01B),
    ("X5 estorno de transferencia ignorado", CONS,
     "if achado is not None and achado[1].data <= ref:", "if False:", ALVOS_FIN01B),
    ("X6 estorno de transferencia posterior a referencia incluido", CONS,
     "if achado is not None and achado[1].data <= ref:", "if achado is not None:", ALVOS_FIN01B),
    ("X7 transferencia recebida lancada como saida", CONS,
     '_juntar("De " + contas[t.conta_origem_id], t.observacao), credito=valor)', '_juntar("De " + contas[t.conta_origem_id], t.observacao), debito=valor)', ALVOS_FIN01B),
    ("X8 compensacao de cheque sem saida", CONS,
     "EXTRATO_CHEQUE_COMPENSADO, desc, debito=_centavos(p.valor))", "EXTRATO_CHEQUE_COMPENSADO, desc, debito=0)", ALVOS_FIN01B),
    ("X9 devolucao apos compensacao tratada como informativa", CONS,
     "elif antes == domain.EstadoCheque.COMPENSADO and depois != domain.EstadoCheque.COMPENSADO:", "elif False:", ALVOS_FIN01B),
    ("X10 emissao de cheque reduz o saldo", CONS,
     "valor_inf=_centavos(p.valor))\n            evs =", "valor_inf=_centavos(p.valor), debito=_centavos(p.valor))\n            evs =", ALVOS_FIN01B),
    ("X11 entrada posterior a referencia incluida", CONS,
     "if e.conta_id == conta.id and e.data <= ref:", "if e.conta_id == conta.id:", ALVOS_FIN01B),
    ("X12 periodo nao e cortado na referencia", CONS,
     "fim = min(data_fim, ref) if data_fim is not None else ref", "fim = data_fim if data_fim is not None else ref", ALVOS_FIN01B),
    ("X13 inicio anterior a abertura nao e ajustado", CONS,
     "inicio = max(data_inicio, conta.data_abertura) if data_inicio is not None else conta.data_abertura",
     "inicio = data_inicio if data_inicio is not None else conta.data_abertura", ALVOS_FIN01B),
    ("X14 saldo anterior assume a abertura", CONS,
     "anterior = saldo_ate(inicio - timedelta(days=1))", "anterior = abertura", ALVOS_FIN01B),
    ("X15 sem conferencia do saldo atual", CONS,
     '_conferir_saldo_do_extrato(saldo_atual, calc.saldo_real(ledger, conta.id, ref, **kw), "atual")', "pass", ALVOS_FIN01B),
    ("X16 sem conferencia do saldo final", CONS,
     '_conferir_saldo_do_extrato(saldo, calc.saldo_real(ledger, conta.id, fim, **kw), "final")', "pass", ALVOS_FIN01B),
    ("X17 conferencia do saldo anterior contra o dia errado", CONS,
     'calc.saldo_real(ledger, conta.id, inicio - timedelta(days=1), **kw), "anterior")', 'calc.saldo_real(ledger, conta.id, inicio, **kw), "anterior")', ALVOS_FIN01B),
    ("X18 cheques a compensar sempre zero", CONS,
     "_centavos(calc.cheques_a_compensar(ledger, conta.id, ref, **kw)), estado.revisao, estado.cabeca)", "0, estado.revisao, estado.cabeca)", ALVOS_FIN01B),
    ("X19 revisao e cabeca nao vem do snapshot lido", CONS,
     "_centavos(calc.cheques_a_compensar(ledger, conta.id, ref, **kw)), estado.revisao, estado.cabeca)",
     '_centavos(calc.cheques_a_compensar(ledger, conta.id, ref, **kw)), 0, "0" * 64)', ALVOS_FIN01B),
    ("X20 total de entradas do periodo nao acumula", CONS,
     "            entradas += e.credito\n", "            entradas += 0\n", ALVOS_FIN01B),
    ("X21 conta inexistente aceita como identificador vazio", CONS,
     'if _validar_uuid_opcional(conta_id, "conta_id") is None:', "if False:", ALVOS_FIN01B),
    ("U1 painel ignora a paginacao", EXT_UI,
     "itens = self.paginador.fatia(visao.linhas) if visao else ()", "itens = visao.linhas if visao else ()", ALVOS_FIN01B),
    ("U2 estado vazio com periodo usa o texto sem periodo", EXT_UI,
     "(VAZIO_NO_PERIODO if visao is not None and visao.com_filtro else VAZIO_SEM_MOVIMENTO) if vazio", "VAZIO_SEM_MOVIMENTO if vazio", ALVOS_FIN01B),
    ("U3 saida sem a palavra Saida", EXT_UI,
     'ft.Text(f"Saída {item.saida}"', 'ft.Text(f"{item.saida}"', ALVOS_FIN01B),
    ("U4 trocar de conta mantem o periodo", EXT_UI,
     "if conta_id != self.conta_id:", "if False:", ALVOS_FIN01B),
    ("U5 erro de consulta deixa o resumo anterior na tela", EXT_UI,
     "            self.resumo.controls = []\n            self.lista.controls = []\n            self.paginador.esvaziar()\n            return",
     "            self.lista.controls = []\n            self.paginador.esvaziar()\n            return", ALVOS_FIN01B),
    ("U6 extrato aberto nao e relido apos mudanca", EXT_UI,
     "if self.aberto and self.conta_id:", "if False:", ALVOS_FIN01B),
    ("U7 Ver extrato visivel sem conta escolhida", EXT_TC,
     "self.btn_extrato.visible = self._item_selecionado() is not None", "self.btn_extrato.visible = True", ALVOS_FIN01B),
    ("U8 rotulo do saldo anterior sempre abertura", EXT_AD,
     '"Saldo de abertura" if e.periodo_inicio == e.data_abertura else "Saldo anterior ao período"', '"Saldo de abertura"', ALVOS_FIN01B),
    ("U9 linha informativa sem a nota de que nao altera o saldo", EXT_AD,
     "if l.informativa else \"\")", "if False else \"\")", ALVOS_FIN01B),
    ("U10 divergencia sem mensagem propria", EXT_MSG,
     '("extrato: divergencia", ', '("extrato: xdivergencia", ', ALVOS_FIN01B),
]

# Cadastros FIN-02: meios de pagamento (servico, classificacao), adaptador e telas. Uso: ... mutacao.py --fin02
F2_AD = RAIZ / "src" / "casa_v2" / "interface" / "cadastros.py"
ALVOS_FIN02 = ["tests/test_fin02_meios.py", "tests/test_fin02_interface.py"]
MUTACOES_FIN02 = [
    ("F1 nome repetido de meio aceito", CAD,
     "if any(m.id != exceto and m.nome.strip().casefold() == chave for m in ledger.meios):", "if False:", ALVOS_FIN02),
    ("F2 duplicidade de meio sensivel a maiusculas", CAD,
     "m.nome.strip().casefold() == chave for m in ledger.meios", "m.nome.strip() == chave for m in ledger.meios", ALVOS_FIN02),
    ("F3 o proprio meio conta como repetido ao renomear", CAD,
     "if any(m.id != exceto and m.nome", "if any(m.nome", ALVOS_FIN02),
    ("F4 nome cheque aceito para meio", CAD,
     'if chave == "cheque" or domain.is_cheque_name(nome):', "if False:", ALVOS_FIN02),
    ("F5 meio de cheque ou indeterminado editavel", CAD,
     "if meio.tipo_instrumento != domain.TipoInstrumento.COMUM.value or meio.id in domain.meios_com_indicio_de_cheque(ledger):",
     "if False:", ALVOS_FIN02),
    ("F6 natureza muda mesmo com movimentacoes", CAD,
     "if any(p.meio_id == meio_id for p in ledger.pagamentos) or any(e.meio_id == meio_id for e in ledger.entradas):", "if False:", ALVOS_FIN02),
    ("F7 natureza ignora o uso em entradas", CAD,
     " or any(e.meio_id == meio_id for e in ledger.entradas):", ":", ALVOS_FIN02),
    ("F8 meio novo nasce indeterminado", CAD,
     "domain.MeioPagamento(meio_id, aparado, nat, True, domain.TipoInstrumento.COMUM.value)",
     "domain.MeioPagamento(meio_id, aparado, nat, True, domain.TipoInstrumento.INDETERMINADO.value)", ALVOS_FIN02),
    ("F9 meio novo nasce inativo", CAD,
     "domain.MeioPagamento(meio_id, aparado, nat, True,", "domain.MeioPagamento(meio_id, aparado, nat, False,", ALVOS_FIN02),
    ("F10 situacao repetida de meio aceita", CAD,
     'raise domain.ValidationError("meio: situacao ja e a solicitada")', "pass", ALVOS_FIN02),
    ("F11 renomear meio sem a precondicao de estado", CAD,
     '{"meio_id": meio_id, "nome": aparado}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar, esperado_revisao=esperado, esperado_cabeca=cabeca)',
     '{"meio_id": meio_id, "nome": aparado}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar)', ALVOS_FIN02),
    ("F12 situacao do meio sem a precondicao de estado", CAD,
     '{"meio_id": meio_id, "ativo": ativo}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar, esperado_revisao=esperado, esperado_cabeca=cabeca)',
     '{"meio_id": meio_id, "ativo": ativo}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar)', ALVOS_FIN02),
    ("F13 natureza do meio sem a precondicao de estado", CAD,
     '{"meio_id": meio_id, "natureza": nat}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar, esperado_revisao=esperado, esperado_cabeca=cabeca)',
     '{"meio_id": meio_id, "natureza": nat}\n\n        return self.repo.executar(operation_id=operation_id, tipo=tipo, request_hash=hash_pedido(tipo, pedido),\n'
     '                                  transformar=transformar)', ALVOS_FIN02),
    ("F14 tipo de meio tratado como cadastral na pendencia", R,
     '    "cadastrar_categoria",\n', '    "cadastrar_categoria",\n    "cadastrar_meio_pagamento",\n', ALVOS_FIN02),
    ("F15 meio nao classificado como financeiro", R,
     '    "cadastrar_meio_pagamento",\n    "renomear_meio_pagamento",\n', '    "renomear_meio_pagamento",\n', ALVOS_FIN02),
    ("G1 Editar oferecido para meio nao editavel", TC,
     "        if m.editavel:\n            acoes.append", "        if True:\n            acoes.append", ALVOS_FIN02),
    ("G2 natureza do meio sempre editavel na tela", TC,
     "self.nova_natureza.disabled = not (m and m.natureza_editavel)", "self.nova_natureza.disabled = False", ALVOS_FIN02),
    ("G3 adaptador ignora o uso do meio", F2_AD,
     "editavel and m.id not in em_uso, m.padrao", "editavel, m.padrao", ALVOS_FIN02),
    ("G4 adaptador trata todo meio como editavel", F2_AD,
     "editavel = (m.tipo_instrumento == domain.TipoInstrumento.COMUM.value and m.id not in bloqueados\n                        and not m.padrao and not m.incompativel_padrao)", "editavel = True", ALVOS_FIN02),
    ("G5 acao da linha inverte a situacao pedida", TC,
     "self._depois(self._alterar_situacao(not item.ativo), self.situacao_id, onde=\"lista\")",
     "self._depois(self._alterar_situacao(item.ativo), self.situacao_id, onde=\"lista\")", ALVOS_FIN02),
    ("G6 busca ignorada", TC,
     "return [i for i in itens if termo in self._texto_de_busca(i)]", "return list(itens)", ALVOS_FIN02),
    ("G7 extrato abre sem recolher os formularios", TC,
     "        self.modo = None                                # o extrato fica no alto: formulários não relacionados se recolhem\n        self._aplicar_modo()\n", "", ALVOS_FIN02),
    ("G8 Novo abre o formulario de edicao", TC,
     '        self.modo = "novo"\n        self._aplicar_modo()\n        self.page.update()\n\n    async def fechar_painel(self, e) -> None:\n        self._limpar_status()\n        self.modo = None\n        self._aplicar_modo()',
     '        self.modo = "editar"\n        self._aplicar_modo()\n        self.page.update()\n\n    async def fechar_painel(self, e) -> None:\n        self._limpar_status()\n        self.modo = None\n        self._aplicar_modo()', ALVOS_FIN02),
    ("G9 meio duplicado sem mensagem propria", EXT_MSG,
     '("meio.nome: ja existe", ', '("meio.nome: xja existe", ', ALVOS_FIN02),
    ("G10 lista financeira nao relida apos alterar meio", TC,
     "            self.carregar()\n            self.ao_alterar()\n        elif d.recarregar:\n            self.carregar()\n        self.page.update()\n\n    # ------------------------------------------------------------------ ações",
     "            self.carregar()\n        elif d.recarregar:\n            self.carregar()\n        self.page.update()\n\n    # ------------------------------------------------------------------ ações", ALVOS_FIN02),
    ("G11 mensagem anterior permanece ao abrir formulario", TC,
     '        self.status.value = ""\n        self._mostrar_status("lista")', '        pass', ALVOS_FIN02),
    ("G12 mensagem anterior permanece ao abrir formulario de meio", TC,
     '        self.status.value, self.status.visible = "", False', '        pass', ALVOS_FIN02),
]

# Cadastros FIN-02-R2: nomes reservados dos meios padrao e falha de carregamento. Uso: ... mutacao.py --fin02r2
ALVOS_FIN02R2 = ["tests/test_fin02_r2_meios_padrao.py", "tests/test_fin02_meios.py", "tests/test_fin02_interface.py"]
MUTACOES_FIN02R2 = [
    ('H1 nome reservado aceito para meio personalizado', CAD, '        if chave in NOMES_RESERVADOS:\n', '        if False:\n', ALVOS_FIN02R2),
    ('H2 normalizacao do nome reservado sensivel a maiusculas', CAD, '    return nome.strip().casefold()\n', '    return nome.strip()\n', ALVOS_FIN02R2),
    ('H3 meio padrao pode ser renomeado', CAD, '        if e_nome_reservado(meio.nome):\n            raise domain.ValidationError(\n', '        if False:\n            raise domain.ValidationError(\n', ALVOS_FIN02R2),
    ('H4 natureza do meio padrao pode mudar', CAD, '            self._exigir_personalizado(antigo)\n            if any(p.meio_id == meio_id', '            if any(p.meio_id == meio_id', ALVOS_FIN02R2),
    ('H5 inicializacao recria padrao inativo', CAD, '                if atual is not None:          # inclusive inativo', '                if atual is not None and atual.ativo:          # inclusive inativo', ALVOS_FIN02R2),
    ('H6 inicializacao reativa padrao inativo', CAD, 'replace(ledger, meios=ledger.meios + tuple(novos)),', 'replace(ledger, meios=tuple(replace(m, ativo=True) for m in ledger.meios) + tuple(novos)),', ALVOS_FIN02R2),
    ('H7 padrao incompativel aceito como valido', CAD, '    return definicao is not None and (meio.natureza, meio.tipo_instrumento) == (definicao[2], definicao[3])', '    return definicao is not None', ALVOS_FIN02R2),
    ('H8 incompatibilidade nao informada pela inicializacao', CAD, '                    if not padrao_compativel(atual):\n                        incompativeis.append(nome)', '                    if False:\n                        incompativeis.append(nome)', ALVOS_FIN02R2),
    ('H9 adaptador oferece edicao do meio padrao', F2_AD, '                        and not m.padrao and not m.incompativel_padrao)', '                        )', ALVOS_FIN02R2),
    ('H10 falha de leitura mantem a lista antiga', TC, '        self.itens = ()\n        self.adaptador._visao = None                       # edições', '        self.adaptador._visao = None                       # edições', ALVOS_FIN02R2),
    ('H11 falha de leitura dos meios mantem a lista antiga', TC, '        self.lista.controls = [_vazio("Não foi possível carregar os meios de pagamento. Use \\"Tentar novamente\\".")]\n', '        pass\n', ALVOS_FIN02R2),
    ('H12 meios continuam validos apos falha de leitura', TC, '        self.valido = False\n', '        self.valido = True\n', ALVOS_FIN02R2),
    ('H13 cadastro de meio sem a guarda de lista invalida', TC, '    async def cadastrar(self, e) -> None:\n        if not self.valido:\n            return\n        self._depois(self.adaptador.cadastrar(', '    async def cadastrar(self, e) -> None:\n        self._depois(self.adaptador.cadastrar(', ALVOS_FIN02R2),
    ('H14 meios nao voltam a ser validos apos nova leitura', TC, '        self.valido = True\n        for b in (self.btn_novo', '        for b in (self.btn_novo', ALVOS_FIN02R2),
]

# FIN-03: gestao de pagamentos e obrigacoes (estorno, correcao, edicao, cancelamento). Uso: ... mutacao.py --fin03
GF3 = RAIZ / "src" / "casa_v2" / "aplicacao" / "gestao_financeira.py"
IG3 = RAIZ / "src" / "casa_v2" / "interface" / "gestao.py"
TG3 = RAIZ / "src" / "casa_v2" / "tela_gestao.py"
TF3 = RAIZ / "src" / "casa_v2" / "tela_financeiro.py"
ALVOS_FIN03 = ["tests/test_fin03_gestao.py", "tests/test_fin03_interface.py"]
MUTACOES_FIN03 = [
    ('I1 estorno aceita data futura', GF3, '    if dia > hoje:\n        raise domain.ValidationError("estorno: data futura")', '    if False:\n        raise domain.ValidationError("estorno: data futura")', ALVOS_FIN03),
    ('I2 estorno aceita data anterior ao pagamento', GF3, '    if dia < pagamento.data:\n        raise domain.ValidationError("estorno: anterior a data do pagamento")', '    if False:\n        raise domain.ValidationError("estorno: anterior a data do pagamento")', ALVOS_FIN03),
    ('I3 estorno repetido aceito pela regra do servico', GF3, '    if any(e.pagamento_id == pagamento.id for e in ledger.estornos):\n        raise domain.ValidationError("estorno: pagamento ja estornado")', '    if False:\n        raise domain.ValidationError("estorno: pagamento ja estornado")', ALVOS_FIN03),
    ('I4 correcao paga em data diferente da do estorno', GF3, 'novo_pag = domain.Pagamento(id=novo_id, obrigacao_id=ob.id, data=dia,', 'novo_pag = domain.Pagamento(id=novo_id, obrigacao_id=ob.id, data=hoje,', ALVOS_FIN03),
    # FIN-05B: o teste "sem alteracao" passou a ser compartilhado com a retificacao; o mutante desliga so o ramo da correcao.
    ('I5 correcao sem alteracao aceita', GF3, 'pag.observacao) and (not retroativa or dia == pag.data):\n        raise domain.ValidationError("retificacao: sem alteracao" if retroativa else "correcao: sem alteracao")', 'pag.observacao) and (not retroativa or dia == pag.data) and retroativa:\n        raise domain.ValidationError("retificacao: sem alteracao" if retroativa else "correcao: sem alteracao")', ALVOS_FIN03),
    ('I6 correcao nao estorna o pagamento original', GF3, '    parcial = replace(ledger, estornos=ledger.estornos + (est,))\n    # O pagamento novo', '    parcial = ledger\n    # O pagamento novo', ALVOS_FIN03),
    ('I7 confirmacao de saldo negativo ignorada', GF3, '            if motivo is not None:\n                chave =', '            if False:\n                chave =', ALVOS_FIN03),
    ('I8 edicao muda valor ou fornecedor com pagamentos', GF3, '        if ob.pago_antes_corte != 0 or any(p.obrigacao_id == ob.id for p in ledger.pagamentos):', '        if False:', ALVOS_FIN03),
    ('I9 edicao de obrigacao cancelada aceita', GF3, '    if ob.estado_operacional != "ativa":\n        raise domain.ValidationError("obrigacao: cancelada")\n    venc', '    if False:\n        raise domain.ValidationError("obrigacao: cancelada")\n    venc', ALVOS_FIN03),
    ('I10 cancelamento nao estorna os pagamentos', GF3, '    for p in ativos:\n        (eid,)', '    for p in []:\n        (eid,)', ALVOS_FIN03),
    ('I11 cancelamento com estornos nao exige confirmacao', GF3, '        return MOTIVO_ESTORNOS if self.n_estornos else None', '        return None', ALVOS_FIN03),
    ('I12 cancelamento aceita data anterior a pagamento', GF3, '    if any(p.data > dia for p in todos):', '    if False:', ALVOS_FIN03),
    ('I13 cancelamento grava hoje em vez da data informada', GF3, 'estado_operacional="cancelada", data_cancelamento=dia,', 'estado_operacional="cancelada", data_cancelamento=hoje,', ALVOS_FIN03),
    ('I14 pedido fora do hash de idempotencia', GF3, 'request_hash=hash_pedido(tipo, pedido),\n                                  transformar=transformar, esperado_revisao=previa.revisao,', 'request_hash=hash_pedido(tipo, {}),\n                                  transformar=transformar, esperado_revisao=previa.revisao,', ALVOS_FIN03),
    ('I15 dia da previa nao conferido', GF3, '            if hoje != previa.referencia:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")\n            fx =', '            if False:\n                raise RevisaoDesatualizada("o dia mudou desde a previa")\n            fx =', ALVOS_FIN03),
    ('I16 adaptador confirma sem a marca do operador', IG3, '        if resumo.exige_confirmacao and confirmou is not True:', '        if False:', ALVOS_FIN03),
    # FIN-05C: o roteamento para o modo de funcionário passou a ser o mapa DO_FUNCIONARIO (interface/gestao.py); mesma intenção.
    ('I17 funcionario estornado pelo servico de fornecedor', IG3, 'DO_FUNCIONARIO = {ESTORNAR_FORNECEDOR: ESTORNAR_FUNCIONARIO,', 'DO_FUNCIONARIO = {ESTORNAR_FORNECEDOR: ESTORNAR_FORNECEDOR,', ALVOS_FIN03),
    ('I18 tela libera valor e fornecedor com pagamentos', TG3, '                bloqueado = ctx.tem_pagamentos', '                bloqueado = False', ALVOS_FIN03),
    ('I19 previa nao invalidada ao mudar um campo', TG3, '    async def mudou(self, e) -> None:\n        self._limpar_previa()', '    async def mudou(self, e) -> None:\n        pass', ALVOS_FIN03),
    ('I20 tela oferece cancelamento para obrigacao com cheque', TF3, 'if item.obrigacao_id not in self._com_cheque:', 'if True:', ALVOS_FIN03),
    ('I21 tela oferece estorno de pagamento ja estornado', TF3, 'if (self.ao_gerir_pagamento is not None and not item.inativo_financeiro and not item.eh_cheque', 'if (self.ao_gerir_pagamento is not None and not item.eh_cheque', ALVOS_FIN03),
    ('I22 obrigacoes com cheque nao identificadas', IG3, '    return frozenset(p.obrigacao_id for p in ledger.pagamentos if p.meio_id in cheques)', '    return frozenset()', ALVOS_FIN03),
]

# FIN-03-R2: integridade da previa, avisos historicos da edicao, data do cancelamento e obrigacoes migradas. Uso: ... mutacao.py --fin03r2
ALVOS_FIN03R2 = ["tests/test_fin03_r2.py", "tests/test_fin03_gestao.py"]
MUTACOES_FIN03R2 = [
    ('R1 selo do pedido nao conferido (divergencia aceita)', GF3, '        if not hmac.compare_digest(_selo(tipo, pedido), previa.selo):', '        if False:', ALVOS_FIN03R2),
    ('R2 selo ignora o conteudo do pedido', GF3, '"operacao": tipo, "pedido": dict(pedido)})', '"operacao": tipo, "pedido": {}})', ALVOS_FIN03R2),
    ('R3 pedido da previa volta a ser dict mutavel', GF3, '    return MappingProxyType(dict(pedido))', '    return dict(pedido)', ALVOS_FIN03R2),
    ('R4 pedido da previa compartilha o dict do chamador', GF3, '    return MappingProxyType(dict(pedido))', '    return MappingProxyType(pedido)', ALVOS_FIN03R2),
    ('R5 pedido com valor nao escalar aceito', GF3, '    if any(type(v) not in (str, int) for v in pedido.values()):', '    if False:', ALVOS_FIN03R2),
    ('R6 sem aviso de reclassificacao da categoria', GF3, '    if "categoria" in campos:\n        avisos.append(AVISO_CATEGORIA)', '    if False:\n        avisos.append(AVISO_CATEGORIA)', ALVOS_FIN03R2),
    ('R7 sem aviso de alteracao do vencimento', GF3, '    if "vencimento" in campos:\n        avisos.append(AVISO_VENCIMENTO)', '    if False:\n        avisos.append(AVISO_VENCIMENTO)', ALVOS_FIN03R2),
    ('R8 aviso de categoria mesmo sem mudar a categoria', GF3, '    if "categoria" in campos:\n        avisos.append(AVISO_CATEGORIA)', '    if True:\n        avisos.append(AVISO_CATEGORIA)', ALVOS_FIN03R2),
    ('R9 cancelamento sem a validacao especifica do estorno existente (so mensagem)', GF3, '    if any(e.pagamento_id in ids_ob and e.data > dia for e in ledger.estornos):', '    if False:', ALVOS_FIN03R2),
    ('R10 cancelamento recusa a data igual a do estorno', GF3, 'e.pagamento_id in ids_ob and e.data > dia for e', 'e.pagamento_id in ids_ob and e.data >= dia for e', ALVOS_FIN03R2),
    ('R11 cancelamento de migrada sem a regra do servico (so mensagem)', GF3, '    if ob.pago_antes_corte != 0:\n        raise domain.ValidationError("cancelamento: obrigacao com base paga antes do corte")', '    if False:\n        raise domain.ValidationError("cancelamento: obrigacao com base paga antes do corte")', ALVOS_FIN03R2),
    ('R12 valor e fornecedor da migrada sem pagamentos editaveis', GF3, '        if ob.pago_antes_corte != 0 or any(p.obrigacao_id == ob.id for p in ledger.pagamentos):', '        if any(p.obrigacao_id == ob.id for p in ledger.pagamentos):', ALVOS_FIN03R2),
    ('R13 adaptador nao mostra o aviso da edicao', IG3, '        aviso, rotulo = (aviso_edicao if modo == EDITAR_OBRIGACAO else None), None', '        aviso, rotulo = None, None', ALVOS_FIN03R2),
    ('R14 mensagem do cancelamento nao diz que nao devolve dinheiro (so mensagem)', IG3, 'Não é devolução de dinheiro: o registro original', 'O registro original', ALVOS_FIN03R2),
]

# FIN-04: transferencias entre contas (registro, estorno, correcao). Uso: ... mutacao.py --fin04
# Classes: F = financeiro (muda dinheiro ou regra de saldo), E = estrutural (protecao, atomicidade, auditoria, replay),
# A = apresentacao (tela e texto). A classe esta no prefixo do nome.
TR4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "transferencias.py"
ST4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "_saldos_temporais.py"      # FIN-04B: helper compartilhado (antes dentro de TR4)
IT4 = RAIZ / "src" / "casa_v2" / "interface" / "transferencias.py"
TT4 = RAIZ / "src" / "casa_v2" / "tela_transferencias.py"
RP4 = RAIZ / "src" / "casa_v2" / "persistencia" / "repositorio.py"
ALVOS_FIN04 = ["tests/test_fin04_transferencias.py", "tests/test_fin04_interface.py", "tests/test_fin04_r2_temporal.py"]
_NOVA4 = '    return domain.Transferencia(nid, dia, origem_id, destino_id, _decimal(valor), obs, corrige_id=corrige_id)'
MUTACOES_FIN04 = [
    ('F1 origem e destino invertidos', TR4, _NOVA4, '    return domain.Transferencia(nid, dia, destino_id, origem_id, _decimal(valor), obs, corrige_id=corrige_id)', ALVOS_FIN04),
    ('F2 valor da transferencia errado', TR4, _NOVA4, '    return domain.Transferencia(nid, dia, origem_id, destino_id, _decimal(valor + 1), obs, corrige_id=corrige_id)', ALVOS_FIN04),
    ('F3 contas iguais aceitas', TR4, '    if origem_id == destino_id:', '    if False:', ALVOS_FIN04),
    ('F4 conta de destino inativa aceita', TR4, '    destino = _exigir_ativo(_achar(ledger.contas, destino_id, "conta de destino"), "conta de destino")', '    destino = _achar(ledger.contas, destino_id, "conta de destino")', ALVOS_FIN04),
    ('F5 conta de origem inativa aceita', TR4, '    origem = _exigir_ativo(_achar(ledger.contas, origem_id, "conta de origem"), "conta de origem")', '    origem = _achar(ledger.contas, origem_id, "conta de origem")', ALVOS_FIN04),
    ('F6 data futura aceita no registro', TR4, '    if dia > hoje:\n        raise domain.ValidationError("transferencia: data futura")', '    if False:\n        raise domain.ValidationError("transferencia: data futura")', ALVOS_FIN04),
    ('F7 abertura do destino ignorada', TR4, '    if dia < origem.data_abertura or dia < destino.data_abertura:', '    if dia < origem.data_abertura:', ALVOS_FIN04),
    ('F8 abertura da origem ignorada', TR4, '    if dia < origem.data_abertura or dia < destino.data_abertura:', '    if dia < destino.data_abertura:', ALVOS_FIN04),
    ('F9 estorno duplicado aceito', TR4, '    if any(e.transferencia_id == trf.id for e in ledger.estornos_transferencia):', '    if False:', ALVOS_FIN04),
    ('F10 data do estorno anterior a transferencia aceita', TR4, '    if dia < trf.data:', '    if False:', ALVOS_FIN04),
    ('F11 data futura aceita no estorno', TR4, '    if dia > hoje:\n        raise domain.ValidationError("estorno_transferencia: data futura")', '    if False:\n        raise domain.ValidationError("estorno_transferencia: data futura")', ALVOS_FIN04),
    ('F12 valor do estorno diferente do original', TR4, 'domain.EstornoTransferencia(eid, trf.id, dia, trf.valor, motivo)', 'domain.EstornoTransferencia(eid, trf.id, dia, trf.valor * 2, motivo)', ALVOS_FIN04),
    ('F13 correcao sem o estorno (so a nova)', TR4, '    novo = replace(parcial, transferencias=parcial.transferencias + (nova,))', '    novo = replace(ledger, transferencias=ledger.transferencias + (nova,))', ALVOS_FIN04),
    ('F14 correcao sem a nova (so o estorno)', TR4, '    novo = replace(parcial, transferencias=parcial.transferencias + (nova,))', '    novo = parcial', ALVOS_FIN04),
    ('F15 correcao sem alteracao aceita', TR4, '            not retroativa or dia == trf.data):\n        raise domain.ValidationError("transferencia: retificacao sem alteracao" if retroativa', '            not retroativa or dia == trf.data) and retroativa:\n        raise domain.ValidationError("transferencia: retificacao sem alteracao" if retroativa', ALVOS_FIN04),
    ('F18 correcao avalia so duas das quatro contas', ST4, '    for cid in conta_ids:', '    for cid in tuple(conta_ids)[:2]:', ALVOS_FIN04),
    ('F19 registro avalia so a conta de origem', TR4, 'dia, (nova.conta_origem_id, nova.conta_destino_id))', 'dia, (nova.conta_origem_id,))', ALVOS_FIN04),
    ('E1 confirmacao de saldo negativo nao conferida', TR4, '                if confirmacao is None or not hmac.compare_digest(confirmacao, esperado):', '                if False:', ALVOS_FIN04),
    ('E2 selo do pedido nao conferido', TR4, '        if not hmac.compare_digest(_selo(tipo, pedido), previa.selo):', '        if False:', ALVOS_FIN04),
    ('E3 pedido da previa nao revalidado', TR4, '        pedido = self._revalidar_pedido(tipo, dict(previa.pedido))', '        pedido = dict(previa.pedido)', ALVOS_FIN04),
    ('E4 previa de outro dia aceita', TR4, '            if hoje != previa.referencia:', '            if False:', ALVOS_FIN04),
    ('E5 sem precondicao de revisao', TR4, 'transformar=transformar, esperado_revisao=previa.revisao,', 'transformar=transformar, esperado_revisao=None,', ALVOS_FIN04),
    ('E6 sem precondicao de cabeca da auditoria', TR4, 'esperado_cabeca=previa.cabeca)\n\n    def _revalidar_pedido', 'esperado_cabeca=None)\n\n    def _revalidar_pedido', ALVOS_FIN04),
    ('E7 hash de idempotencia ignora o pedido', TR4, 'request_hash=hash_pedido(tipo, pedido)', 'request_hash=hash_pedido(tipo, {})', ALVOS_FIN04),
    ('E8 estorno de transferencia fora dos tipos financeiros', RP4, '    "estornar_transferencia",\n', '', ALVOS_FIN04),
    ('E9 correcao perde o vinculo com a original', TR4, 'pedido["observacao"], hoje, trf.id)', 'pedido["observacao"], hoje, None)', ALVOS_FIN04),
    ('A1 tela confirma sem exigir a marca do saldo negativo', IT4, '        if resumo.exige_confirmacao and confirmou is not True:', '        if False:', ALVOS_FIN04),
    ('A2 tela nao envia o token da previa', IT4, '        token = previa.token_confirmacao if resumo.exige_confirmacao else None', '        token = None', ALVOS_FIN04),
    # FIN-05C: trechos de A3, A4 e A11 atualizados ao código atual (comentário na linha, conjunto _COM_DATA_REGISTRO e o aviso
    # retroativo que repete o formato); mesma intenção de cada mutante.
    ('A3 estornada continua com Estornar e Corrigir', TT4, '        if not item.estornada:                 # neutralizada', '        if True:                 # neutralizada', ALVOS_FIN04),
    ('A4 data do estorno ignorada pela tela', TT4, '(self.data.value if self.modo in _COM_DATA_REGISTRO else self.data_evento.value)', 'self.data.value', ALVOS_FIN04),
    ('A5 editar campo nao invalida a previa', TT4, '    async def mudou(self, e) -> None:\n        self._limpar_previa()\n', '    async def mudou(self, e) -> None:\n', ALVOS_FIN04),
    ('A6 correcao nao parte dos dados da original', TT4, '                self.valor.value = formatar_reais(ctx.valor_centavos).removeprefix("R$ ")', '                self.valor.value = ""', ALVOS_FIN04),
    ('A7 pagina da lista acima de 50', TT4, 'LIMITE_LINHAS = TAMANHO_PAGINA ', 'LIMITE_LINHAS = 500 ', ALVOS_FIN04),
    ('A8 estorno nao avisa que nao executa transferencia bancaria', IT4, 'saldo das contas na data informada. Não executa "', 'saldo das contas na data informada. "', ALVOS_FIN04),
    ('A9 lista nao relida depois de gravar', TT4, '            self.carregar()\n            self.ao_gravar()\n        else:', '            self.ao_gravar()\n        else:', ALVOS_FIN04),
    # FIN-04-R2: saldo negativo intermediario (datas de evento entre a data efetiva e hoje) e paginacao da lista.
    ('F21 saldos intermediarios nao avaliados (so data efetiva e hoje)', ST4, '        datas = ({ini, efetiva, hoje} | {d for d in datas_afetadas if ini <= d <= hoje}\n                 | datas_de_eventos(antes, cid, ini, hoje) | datas_de_eventos(depois, cid, ini, hoje))', '        datas = {ini, efetiva, hoje}', ALVOS_FIN04),
    ('F22 datas de transferencias existentes ignoradas', ST4, '    datas |= {t.data for t in ledger.transferencias if t.id in trf}\n', '', ALVOS_FIN04),
    ('F23 datas de estornos de transferencia ignoradas', ST4, '    datas |= {e.data for e in ledger.estornos_transferencia if e.transferencia_id in trf}\n', '', ALVOS_FIN04),
    ('F24 datas de pagamentos ignoradas', ST4, '    datas |= {p.data for p in ledger.pagamentos if p.id in pag}\n', '', ALVOS_FIN04),
    ('F25 datas de estornos de pagamento ignoradas', ST4, '    datas |= {e.data for e in ledger.estornos if e.pagamento_id in pag}\n', '', ALVOS_FIN04),
    ('F26 datas de eventos de cheque ignoradas', ST4, '    datas |= {e.data for e in ledger.cheque_eventos if e.pagamento_id in pag}      # compensação de cheque já existente\n', '', ALVOS_FIN04),
    ('F27 datas de entradas ignoradas', ST4, '    datas = {e.data for e in ledger.entradas if e.conta_id == conta_id}', '    datas = set()', ALVOS_FIN04),
    ('F28 datas fora do intervalo entram na avaliacao', ST4, '    return {d for d in datas if de <= d <= ate}', '    return datas', ALVOS_FIN04),
    ('F29 pior ocorrencia e a menos negativa', ST4, '                if pior is None or x1 < pior[2]:', '                if pior is None or x1 > pior[2]:', ALVOS_FIN04),
    ('F30 saldo negativo melhorado ou inalterado conta como agravado', ST4, '            if x1 < x0:\n                n += 1', '            if True:\n                n += 1', ALVOS_FIN04),
    ('F31 saldo zero tratado como negativo', ST4, '            if x1 >= 0:\n                continue', '            if x1 > 0:\n                continue', ALVOS_FIN04),
    ('F32 data de hoje fora da avaliacao', ST4, '        datas = ({ini, efetiva, hoje} |', '        datas = ({ini, efetiva} |', ALVOS_FIN04),
    ('A10 nova transferencia nao volta para a primeira pagina', TT4, '            self.pag.reiniciar()                                 # a nova transferência (ou a substituta) aparece no topo\n', '', ALVOS_FIN04),
    ('A11 aviso sem a data do pior saldo', IT4, '({formatar_reais(c.pior_depois)} em {formatar_data(c.pior_data)})"\n                              for c in _contas_negativas(p))\n            aviso = f"Atenção: ficará com saldo negativo: {nomes}. Para registrar', '({formatar_reais(c.pior_depois)})"\n                              for c in _contas_negativas(p))\n            aviso = f"Atenção: ficará com saldo negativo: {nomes}. Para registrar', ALVOS_FIN04),
    ('A12 previa sem a linha do pior saldo negativo', IT4, '        if c.pior_data is not None:                  # saldo negativo criado ou agravado em qualquer data até hoje', '        if False:', ALVOS_FIN04),
    ('A13 lista ignora a pagina atual (sempre as 50 primeiras)', TT4, 'for i in self.pag.fatia(self.itens)]', 'for i in self.itens[:LIMITE_LINHAS]]', ALVOS_FIN04),
]

# FIN-04B: consistencia temporal compartilhada. Uso: ... mutacao.py --fin04b
# Alem dos F18 e F21-F32 (agora no helper, grupo --fin04), mutantes dos servicos que passaram a usar o helper e das telas.
GF4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "gestao_financeira.py"
PF4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "pagamentos_funcionarios.py"
MV4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "movimentacoes.py"
FM4 = RAIZ / "src" / "casa_v2" / "interface" / "formatacao.py"
IM4 = RAIZ / "src" / "casa_v2" / "interface" / "movimentacoes.py"
IG4 = RAIZ / "src" / "casa_v2" / "interface" / "gestao.py"
IF4 = RAIZ / "src" / "casa_v2" / "interface" / "fluxos.py"
ALVOS_FIN04B = ["tests/test_fin04b_temporal.py", "tests/test_fin04_r2_temporal.py", "tests/test_fin03_r2.py"]
# FIN-05B: os trechos acompanham o código atual (avaliação compartilhada com a retificação, ``datas_afetadas``).
_AV_FORN = '    ocorrencias, pior = avaliar_contas(ledger, novo, hoje, dia, (pag.conta_id, pedido["conta_id"]), datas_afetadas=afetadas)'
_AV_FUNC = '    ocorrencias, pior = avaliar_contas(ledger, novo, hoje, dia, (pag.conta_id, pedido["conta_id"]),\n                                       datas_afetadas=(pag.data,) if retroativa else ())'
MUTACOES_FIN04B = [
    ('G1 correcao de fornecedor avalia so a conta nova', GF4, _AV_FORN, _AV_FORN.replace('(pag.conta_id, pedido["conta_id"]),', '(pedido["conta_id"],),'), ALVOS_FIN04B),
    ('G2 correcao de fornecedor avalia so o pagamento novo (nao o liquido)', GF4, _AV_FORN, _AV_FORN.replace('avaliar_contas(ledger, novo', 'avaliar_contas(parcial, novo'), ALVOS_FIN04B),
    ('G3 correcao de funcionario avalia so o pagamento novo (nao o liquido)', GF4, _AV_FUNC, _AV_FUNC.replace('avaliar_contas(ledger, novo', 'avaliar_contas(parcial, novo'), ALVOS_FIN04B),
    ('G4 correcao de funcionario avalia so a data efetiva e hoje', GF4, _AV_FUNC, _AV_FUNC.replace('avaliar_contas(ledger, novo, hoje, dia,', 'avaliar_contas(ledger, novo, hoje, hoje,'), ALVOS_FIN04B),
    ('G5 correcao sem confirmacao temporal', GF4, '        if (self.projetado_hoje is not None and self.projetado_hoje < 0) or self.pior is not None:', '        if (self.projetado_hoje is not None and self.projetado_hoje < 0):', ALVOS_FIN04B),
    ('G6 correcao sem a protecao antiga (so a temporal)', GF4, '        if (self.projetado_hoje is not None and self.projetado_hoje < 0) or self.pior is not None:', '        if self.pior is not None:', ALVOS_FIN04B),
    ('G7 correcao executa sem conferir a confirmacao', GF4, '            if motivo is not None:\n                chave = fx.chave_saldo', '            if False:\n                chave = fx.chave_saldo', ALVOS_FIN04B),
    ('G8 token da correcao sem o menor saldo temporal', GF4, '        return chave_do_saldo(self.projetado_hoje, self.pior)', '        return chave_do_saldo(self.projetado_hoje)', ALVOS_FIN04B),
    ('P1 pagamento de fornecedor sem confirmacao temporal', MV4, '        return self.projetado_hoje < 0 or self.pior is not None', '        return self.projetado_hoje < 0', ALVOS_FIN04B),
    ('P2 pagamento de fornecedor sem a protecao antiga', MV4, '        return self.projetado_hoje < 0 or self.pior is not None', '        return self.pior is not None', ALVOS_FIN04B),
    ('P3 pagamento de fornecedor avalia o livro sem o pagamento', MV4, '    contas, pior = avaliar_contas(ledger, projetado, hoje, data, (conta.id,))', '    contas, pior = avaliar_contas(ledger, ledger, hoje, data, (conta.id,))', ALVOS_FIN04B),
    ('P4 pagamento de fornecedor sem datas intermediarias', MV4, '    contas, pior = avaliar_contas(ledger, projetado, hoje, data, (conta.id,))', '    contas, pior = avaliar_contas(ledger, projetado, hoje, hoje, (conta.id,))', ALVOS_FIN04B),
    ('P5 pagamento de fornecedor executa sem conferir a confirmacao', MV4, '            a = _analisar_pagamento(ledger, pedido, hoje)\n            if a.exige_confirmacao:', '            a = _analisar_pagamento(ledger, pedido, hoje)\n            if False:', ALVOS_FIN04B),
    ('P6 token do pagamento de fornecedor sem o menor saldo temporal', MV4, '        return chave_do_saldo(_centavos(self.projetado_hoje), self.pior)', '        return chave_do_saldo(_centavos(self.projetado_hoje))', ALVOS_FIN04B),
    ('Q1 pagamento de funcionario sem confirmacao temporal', PF4, '        return self.projetado_hoje < 0 or self.pior is not None', '        return self.projetado_hoje < 0', ALVOS_FIN04B),
    ('Q2 pagamento de funcionario sem a protecao antiga', PF4, '        return self.projetado_hoje < 0 or self.pior is not None', '        return self.pior is not None', ALVOS_FIN04B),
    ('Q3 pagamento de funcionario avalia o livro sem o pagamento', PF4, '    contas, pior = avaliar_contas(ledger, projetado, hoje, data, (conta.id,))', '    contas, pior = avaliar_contas(ledger, ledger, hoje, data, (conta.id,))', ALVOS_FIN04B),
    ('Q4 pagamento de funcionario sem datas intermediarias', PF4, '    contas, pior = avaliar_contas(ledger, projetado, hoje, data, (conta.id,))', '    contas, pior = avaliar_contas(ledger, projetado, hoje, hoje, (conta.id,))', ALVOS_FIN04B),
    ('Q5 pagamento de funcionario executa sem conferir a confirmacao', PF4, '            a = _analisar(ledger, pedido, hoje)\n            if a.exige_confirmacao:', '            a = _analisar(ledger, pedido, hoje)\n            if False:', ALVOS_FIN04B),
    ('U1 aviso temporal sem a data do pior saldo', FM4, '{formatar_reais(c.pior_depois)} em {formatar_data(c.pior_data)})"', '{formatar_reais(c.pior_depois)})"', ALVOS_FIN04B),
    ('U2 aviso do pagamento de fornecedor ignora o risco temporal', IM4, '            if (ocorrencias := texto_pior_saldo(previa.contas)):', '            if False:', ALVOS_FIN04B),
    ('U3 aviso do pagamento de funcionario ignora o risco temporal', IF4, '            if (ocorrencias := texto_pior_saldo(previa.contas)):', '            if False:', ALVOS_FIN04B),
    ('U4 aviso da correcao ignora o risco temporal', IG4, '            if (ocorrencias := texto_pior_saldo(p.ocorrencias)):', '            if False:', ALVOS_FIN04B),
]

# FIN-04B-R2: id provisorio do pagamento projetado sem colisao. Uso: ... mutacao.py --fin04br2
ST4B = RAIZ / "src" / "casa_v2" / "aplicacao" / "_saldos_temporais.py"
ALVOS_FIN04BR2 = ["tests/test_fin04b_r2_colisao.py", "tests/test_fin04b_temporal.py"]
MUTACOES_FIN04BR2 = [
    ('R1 pagamento de fornecedor volta ao id fixo (colisao)', MV4, '        id=id_provisorio(ledger, _ID_PREVIA), obrigacao_id=ob.id,', '        id=_ID_PREVIA, obrigacao_id=ob.id,', ALVOS_FIN04BR2),
    ('R2 pagamento de funcionario volta ao id fixo (colisao)', PF4, '    provisorio = id_provisorio(ledger, _ID_PREVIA)', '    provisorio = _ID_PREVIA', ALVOS_FIN04BR2),
    ('R3 helper devolve sempre a base, ocupada ou nao (os dois fluxos)', ST4B, '    if base not in usados:\n        return base', '    if True:\n        return base', ALVOS_FIN04BR2),
    ('R4 sequencia de candidatos nao confere os ids usados', ST4B, 'for k in count(1)) if c not in usados)', 'for k in count(1)))', ALVOS_FIN04BR2),
    ('R5 referencias de estornos fora do conjunto de ids', ST4B, '    usados.update(e.pagamento_id for e in ledger.estornos)\n', '', ALVOS_FIN04BR2),
    ('R6 registros de outras colecoes fora do conjunto (so pagamentos)', ST4B, '            usados.update(r.id for r in registros if hasattr(r, "id"))', '            usados.update(r.id for r in registros if hasattr(r, "id") and campo.name == "pagamentos")', ALVOS_FIN04BR2),
]

# FIN-05B: anulacao e retificacao retroativas e janela pela menor data afetada. Uso: ... mutacao.py --fin05b
# Fora da campanha, por equivalencia (ver docs/FIN05_GERENCIAMENTO_RETROATIVO.md): tirar ``datas_afetadas`` dos pagamentos de
# fornecedor e de funcionario (um pagamento movido para frente so devolve dinheiro entre as duas datas; para tras, a janela ja
# comeca na data substituta).
VF5 = RAIZ / "src" / "casa_v2" / "aplicacao" / "vinculos_financeiros.py"
ALVOS_FIN05B = ["tests/test_fin05b_pagamentos.py", "tests/test_fin05b_transferencias.py"]
_EST_FORN = '        estorno_id, novo_id = _ids(op, "estorno", "pagamento")\n    est = _estorno(ledger, pag, pag.data if retroativa else dia,'
_EST_FUNC = '        estorno_id, ob_id, pag_id, operacao_id = _ids(op, "estorno", "obrigacao", "pagamento", "operacao")\n    est = _estorno(ledger, pag, pag.data if retroativa else dia,'
MUTACOES_FIN05B = [
    ('V1 janela comeca na data efetiva (ignora a data original)', ST4, '    return min((dia, *datas_afetadas))', '    return dia', ALVOS_FIN05B),
    ('V2 retificacao de transferencia avalia sem a data original', TR4, '                                      datas_afetadas=(trf.data,) if retroativa else ())', '                                      datas_afetadas=())', ALVOS_FIN05B),
    ('V3 anulacao de transferencia avalia so a partir de hoje', TR4, 'avaliar_contas(ledger, novo, hoje, trf.data, (trf.conta_origem_id', 'avaliar_contas(ledger, novo, hoje, hoje, (trf.conta_origem_id', ALVOS_FIN05B),
    ('V4 janela nao respeita a abertura da conta', ST4, '        ini, efetiva = max(inicio, abertura), max(dia, abertura)', '        ini, efetiva = inicio, dia', ALVOS_FIN05B),
    ('V5 anulacao de fornecedor na data de hoje', GF4, '    est = _estorno(ledger, pag, pag.data, pedido["motivo"], estorno_id, hoje)', '    est = _estorno(ledger, pag, hoje, pedido["motivo"], estorno_id, hoje)', ALVOS_FIN05B),
    ('V6 retificacao de fornecedor estorna na data substituta', GF4, _EST_FORN, _EST_FORN.replace('pag.data if retroativa else dia,', 'dia,'), ALVOS_FIN05B),
    ('V7 retificacao de transferencia estorna na data substituta', TR4, 'est = _estorno(ledger, trf, trf.data if retroativa else dia,', 'est = _estorno(ledger, trf, dia,', ALVOS_FIN05B),
    ('V8 funcionario aceita substituto em data anterior', GF4, '    if retroativa and dia < pag.data:\n        raise', '    if False:\n        raise', ALVOS_FIN05B),
    ('V9 anulacao de funcionario na data de hoje', GF4, '"data": pag.data.isoformat(), "motivo": pedido["motivo"]}, hoje, estorno_id)', '"data": hoje.isoformat(), "motivo": pedido["motivo"]}, hoje, estorno_id)', ALVOS_FIN05B),
    ('V10 retificacao de funcionario estorna na data substituta', GF4, _EST_FUNC, _EST_FUNC.replace('pag.data if retroativa else dia,', 'dia,'), ALVOS_FIN05B),
    ('V11 substituto de fornecedor sem vinculo com o original', GF4, 'observacao=pedido["observacao"], corrige_id=pag.id)', 'observacao=pedido["observacao"], corrige_id=None)', ALVOS_FIN05B),
    ('V12 transferencia substituta sem vinculo com a original', TR4, 'pedido["observacao"], hoje, trf.id)', 'pedido["observacao"], hoje, None)', ALVOS_FIN05B),
    ('V13 anulacao de pagamento aceita data acrescentada ao pedido', GF4, '        if set(p) != set(chaves):', '        if False:', ALVOS_FIN05B),
    ('V14 anulacao de transferencia aceita data acrescentada ao pedido', TR4, '                if set(p) != {"transferencia_id", "motivo"}:', '                if False:', ALVOS_FIN05B),
    ('V15 transferencia executa sem conferir a confirmacao', TR4, '            if fx.negativo is not None:\n                esperado', '            if False:\n                esperado', ALVOS_FIN05B),
    ('V16 estorno duplicado nao e barrado pelo servico', GF4, '    if any(e.pagamento_id == pagamento.id for e in ledger.estornos):\n        raise domain.ValidationError("estorno: pagamento ja estornado")', '    if False:\n        raise domain.ValidationError("estorno: pagamento ja estornado")', ALVOS_FIN05B),
    ('V17 vinculos inferem a natureza pela data', VF5, '            natureza = NATUREZA_POR_TIPO[tipo] if tipo else INDETERMINADA', '            natureza = (ANULACAO if est.data == original.data and NATUREZA_POR_TIPO[tipo] != RETIFICACAO else NATUREZA_POR_TIPO[tipo]) if tipo else INDETERMINADA', ALVOS_FIN05B),
    ('V18 vinculos aceitam operacao que aponta para estorno inexistente', VF5, '            if par is None or par[0] != especie or estorno_id in origem:', '            if estorno_id in origem:', ALVOS_FIN05B),
    # V19: trecho atualizado na FIN-05B-R2 (a conferência passou a ser bidirecional sobre todas as linhas); mesma intenção.
    ('V19 operacoes registradas sem conferir a auditoria', R, '            if elo is None or elo[:3] != (tipo, rh, revisao) or op_id in vistos:', '            if False:', ALVOS_FIN05B + ["tests/test_fin05b_r2_vinculos.py"]),
    ('V20 vinculos aceitam substituto que nao corrige o original', VF5, '                if substituto is None or substituto.corrige_id != original.id or alvo_resultado != original.id:', '                if substituto is None:', ALVOS_FIN05B),
]

# FIN-05B-R2: integridade do conteúdo da prévia (B1) e correspondência bidirecional auditoria x operações (B2).
PC5 = RAIZ / "src" / "casa_v2" / "aplicacao" / "_previa_canonica.py"
ALVOS_FIN05BR2 = ["tests/test_fin05b_r2_gestao.py", "tests/test_fin05b_r2_transferencias.py", "tests/test_fin05b_r2_vinculos.py",
                  "tests/test_fin05b_pagamentos.py", "tests/test_fin05b_transferencias.py"]
_CONF_GF = '            conferir_conteudo(previa, self._montar_previa(tipo, pedido, previa.referencia, previa.revisao, previa.cabeca, fx))\n            motivo = fx.motivo_confirmacao'
_CONF_TR = '            conferir_conteudo(previa, self._montar_previa(tipo, pedido, previa.referencia, previa.revisao, previa.cabeca, fx))\n            if fx.negativo is not None:'
MUTACOES_FIN05BR2 = [
    ('W1 previa de gestao com valores mutaveis', GF4, 'congelar_mapa(fx.valores), tuple(fx.contas),', 'fx.valores, tuple(fx.contas),', ALVOS_FIN05BR2),
    ('W2 gestao confirma sem conferir o conteudo apresentado', GF4, _CONF_GF, '            motivo = fx.motivo_confirmacao', ALVOS_FIN05BR2),
    ('W3 transferencia confirma sem conferir o conteudo apresentado', TR4, _CONF_TR, '            if fx.negativo is not None:', ALVOS_FIN05BR2),
    ('W4 previa de transferencia com valores mutaveis', TR4, 'congelar_mapa(fx.valores),\n', 'fx.valores,\n', ALVOS_FIN05BR2),
    ('W5 forma canonica omite as datas', PC5, '    return json.dumps([[f.name, _canon(getattr(previa, f.name))] for f in fields(previa)],', '    return json.dumps([[f.name, _canon(getattr(previa, f.name))] for f in fields(previa) if f.name != "datas"],', ALVOS_FIN05BR2),
    ('W6 comparacao de conteudo desligada', PC5, '    if forma_canonica(recebida) != forma_canonica(esperada):', '    if False:', ALVOS_FIN05BR2),
    ('W7 forma canonica aceita objeto de tipo desconhecido', PC5, '        return {"c": [_canon(getattr(v, f.name)) for f in fields(ContaAfetada)]}\n    raise _invalido()', '        return {"c": [_canon(getattr(v, f.name)) for f in fields(ContaAfetada)]}\n    return {"m": [[k, _canon(v[k])] for k in sorted(v)]} if hasattr(v, "keys") else repr(v)', ALVOS_FIN05BR2),
    ('W8 elo de auditoria sem operacao registrada tolerado', R, '        if len(por_op) != len(ops):\n            raise CadeiaInvalida', '        if False:\n            raise CadeiaInvalida', ALVOS_FIN05BR2),
    ('W9 tipo divergente entre operacao e auditoria tolerado', R, 'elo[:3] != (tipo, rh, revisao)', 'elo[1:3] != (rh, revisao)', ALVOS_FIN05BR2),
    ('W10 elo sem operation_id aceito para qualquer tipo', R, '                if tipo not in _TIPOS_SEM_OPERACAO or rh is not None:', '                if rh is not None:', ALVOS_FIN05BR2),
    ('W11 elo duplicado para a mesma operacao tolerado', R, '            if op_id in por_op:\n                raise CadeiaInvalida', '            if False:\n                raise CadeiaInvalida', ALVOS_FIN05BR2),
    ('W12 linhas do Ledger sem procedencia toleradas', R, '            if len(contagem[t]) != len(getattr(ledger, POR_NOME[t].grupo)):', '            if False:', ALVOS_FIN05BR2),
    ('W13 detalhe de elo ilegivel tratado como sem insercoes', R, '    ins = d.get("inseridos") if isinstance(d, dict) else None', '    ins = d.get("inseridos", {}) if isinstance(d, dict) else {}', ALVOS_FIN05BR2),
    ('W14 estorno de operacao nao financeira reivindicado por neutralizacao', VF5, '            elif reivindicado is not None:\n                raise _incoerente()', '            elif False:\n                raise _incoerente()', ALVOS_FIN05BR2),
    ('W15 estorno inserido por neutralizacao sem ser reivindicado por ela', VF5, '                if reivindicado is None or reivindicado[1] != op_ins:', '                if reivindicado is not None and reivindicado[1] != op_ins:', ALVOS_FIN05BR2),
    ('W16 vinculos ignoram a procedencia (indeterminada por padrao)', VF5, '            if tipo_ins in NATUREZA_POR_TIPO:\n                if reivindicado', '            if False:\n                if reivindicado', ALVOS_FIN05BR2),
]

# FIN-05C: integração das anulações, retificações e vínculos na interface (só adaptadores e telas; serviços intactos).
SUB5C = RAIZ / "src" / "casa_v2" / "interface" / "submissao.py"
IG5C = RAIZ / "src" / "casa_v2" / "interface" / "gestao.py"
IC5C = RAIZ / "src" / "casa_v2" / "interface" / "consultas.py"
IT5C = RAIZ / "src" / "casa_v2" / "interface" / "transferencias.py"
MS5C = RAIZ / "src" / "casa_v2" / "interface" / "mensagens.py"
TG5C = RAIZ / "src" / "casa_v2" / "tela_gestao.py"
TT5C = RAIZ / "src" / "casa_v2" / "tela_transferencias.py"
TF5C = RAIZ / "src" / "casa_v2" / "tela_financeiro.py"
ALVOS_FIN05C = ["tests/test_fin05c_interface.py"]
MUTACOES_FIN05C = [
    ('X1 replay sem o aviso de que nada foi duplicado', SUB5C, '    if replay:\n        texto = "Esta', '    if False:\n        texto = "Esta', ALVOS_FIN05C),
    ('X2 desfecho nao marca o replay', SUB5C, 'replay=replay), resultado', 'replay=False), resultado', ALVOS_FIN05C),
    ('X3 gestao retroativa sem aceite explicito obrigatorio', IG5C, 'return p, ResumoGestao(frase, tuple(linhas), aviso, True, rotulo)', 'return p, ResumoGestao(frase, tuple(linhas), aviso, p.exige_confirmacao, rotulo)', ALVOS_FIN05C),
    ('X4 sucesso do replay de gestao anunciado como novo', IG5C, '        return ("Situação registrada anteriormente: " + feito) if replay else feito', '        return feito', ALVOS_FIN05C),
    ('X5 anulacao mostra campo de data', TG5C, '        self.data.visible = modo in _DATA\n', '        self.data.visible = modo in _MOTIVO\n', ALVOS_FIN05C),
    ('X6 pagamento de funcionario aberto no modo de fornecedor', TG5C, 'modo = DO_FUNCIONARIO[modo] if ctx.funcionario else modo', 'modo = modo', ALVOS_FIN05C),
    ('X7 historico aceita vinculos divergentes', IC5C, '            if _coerente_com_vinculos(res.itens, vinculos):\n                break', '            if True:\n                break', ALVOS_FIN05C),
    ('X8 situacao do pagamento ignora a natureza', IC5C, '(ROTULOS_NATUREZA_SITUACAO.get(neut.natureza, "Estornado") if neut', '("Estornado" if neut', ALVOS_FIN05C),
    ('X9 substituto sem vinculo exibido', IC5C, '            sub = substitutos.get(i.pagamento_id)', '            sub = None', ALVOS_FIN05C),
    ('X10 anulacao descrita como estorno comum', IC5C, '    if neut.natureza == vf.ANULACAO:\n        return f"Anulado', '    if False:\n        return f"Anulado', ALVOS_FIN05C),
    ('X11 transferencias aceitam vinculos divergentes', IT5C, '        if all(l.estornada == (l.transferencia_id in vinculos)', '        if True or all(l.estornada == (l.transferencia_id in vinculos)', ALVOS_FIN05C),
    ('X12 transferencia retificada descrita como estornada', IT5C, '    if natureza == vf.RETIFICACAO:\n        return f"Retificada', '    if False:\n        return f"Retificada', ALVOS_FIN05C),
    ('X13 substituta de retificacao descrita como correcao', IT5C, 'verbo = "Retifica" if orig is not None and orig.natureza == vf.RETIFICACAO else "Corrige"', 'verbo = "Corrige"', ALVOS_FIN05C),
    ('X14 previa retroativa de transferencia sem contas e negativos', IT5C, '        linhas = [*linhas, *_linhas_contas(p, self._hoje())]', '        linhas = list(linhas)', ALVOS_FIN05C),
    ('X15 transferencia neutralizada oferece nova neutralizacao', TT5C, '        if not item.estornada:                 # neutralizada', '        if True:                 # neutralizada', ALVOS_FIN05C),
    ('X16 retificacao de transferencia le a data do estorno', TT5C, '(self.data.value if self.modo in _COM_DATA_REGISTRO else self.data_evento.value)', '(self.data.value if self.modo == REGISTRAR else self.data_evento.value)', ALVOS_FIN05C),
    ('X17 retificacao de transferencia sem a data original pre-preenchida', TT5C, '                    self.data.value = formatar_data(ctx.data)     # parte da data original', '                    pass     # parte da data original', ALVOS_FIN05C),
    ('X18 pagamento neutralizado oferece acoes', TF5C, 'self.ao_gerir_pagamento is not None and not item.inativo_financeiro and not item.eh_cheque', 'self.ao_gerir_pagamento is not None and not item.eh_cheque', ALVOS_FIN05C),
    ('X20 rotulo longo de confirmacao (cortado a 1280 px na homologacao)', IT5C, 'rotulo = f"Confirmo retificar esta transferência desde {formatar_data(d[\'original\'])} (muda saldos passados)"', 'rotulo = f"Confirmo retificar esta transferência: a original deixa de valer desde {formatar_data(d[\'original\'])} e os saldos de datas passadas mudam"', ALVOS_FIN05C),
    ('X21 aviso de escopo volta a negar a retificacao', TF5C, '"Ainda não existem: eventos de cheque, exclusão física de registros e retificação de "', '"Ainda não existem: correção retroativa da data de um lançamento, eventos de cheque, retificação de transferências, "', ALVOS_FIN05C),
    ('X19 limite do funcionario sem mensagem propria', MS5C, '    ("retificacao funcionario: data anterior ao pagamento original", ', '    ("retificacao funcionario: regra desligada pelo mutante", ', ALVOS_FIN05C),
]

ISOLADO = "CDL_MUTACAO_ISOLADO"
TOKEN = "CDL_MUTACAO_TOKEN"
MARCA = ".cdl-mutacao-snapshot.json"      # criada so por executar_isolado, na raiz da copia
PREFIXO_TMP = "cdl-mutacao-"
ALVO_IMPORTS = "tests/test_mutacao_isolamento.py::test_casa_v2_vem_da_raiz_atual"
RAIZES_SNAPSHOT = ("src", "tests", "docs", "web_local")
ARQUIVOS_SNAPSHOT = ("pytest.ini",)
# Nada disto entra na copia: caches, bancos, testemunhas, backups, planilhas, segredos e ambientes virtuais.
PADROES_IGNORADOS = ("__pycache__", "*.py[co]", ".pytest_cache", ".venv", "venv", ".git", ".idea", ".env", ".env.*",
                     "*.sqlite", "*.sqlite3", "*.db", "*.sqlite-*", "*.testemunha.json*", "*.restauracao.tmp",
                     "*.sqlite.tmp", "anteriores", "backups", "data", "runtime", "tmp", "*.xlsx", "*.xlsm", "*.xls",
                     "*.csv", "*.zip", "*.7z", "*.bak", "*.pem", "*.key", "*.pfx", "credenciais*")


O44B = RAIZ / "src" / "casa_v2" / "persistencia" / "migracao_origem.py"
S44C = RAIZ / "tests" / "apoio" / "migracao_sintetica.py"
ALVOS_44C = ["tests/test_fin06a_s44c_transacao.py"]
MUTACOES_44C = [
    ("C1 permite conexao em arquivo", S44C, 'if any(nome not in ("main", "temp") or caminho for _, nome, caminho in bancos):', 'if False:', ALVOS_44C),
    ("C2 ignora F0", S44C, 'or atual != esperado:', 'or False:', ALVOS_44C),
    ("C3 ignora assinatura V2", S44C, 'or not conferir_assinatura_v2(con).valida:', 'or False:', ALVOS_44C),
    ("C4 nao reverte transacao", S44C, '            con.execute("ROLLBACK")', '            pass', ALVOS_44C),
    ("C5 nao classifica falha apos commit", S44C, '        if commit_tentado:', '        if False:', ALVOS_44C),
]
ALVOS_44B = ["tests/test_fin06a_s44b_origem.py"]
MUTACOES_44B = [
    ("O1 ignora testemunha", O44B, "            verificar_testemunha(con, origem, estado)", "            None", ALVOS_44B),
    ("O2 ignora divergencia entre origem e backup", O44B, "        if (dados.installation_id, dados.geracao, dados.revisao, dados.cabeca, insp.digest, insp.hash_por_tabela) != (", "        if False and (dados.installation_id, dados.geracao, dados.revisao, dados.cabeca, insp.digest, insp.hash_por_tabela) != (", ALVOS_44B),
    ("O3 aceita copia divergente", O44B, "        if _sha256(destino) != f0.sha256_backup:", "        if False:", ALVOS_44B),
    ("O4 sobrescreve arquivo parcial", O44B, 'destino.open("xb")', 'destino.open("wb")', ALVOS_44B),
]

V31 = RAIZ / "src" / "casa_v2" / "persistencia" / "verificacao_migracao.py"
ALVOS_B31 = ["tests/test_fin06a_s44c_b31.py"]
ALVOS_B31_R = ["tests/test_fin06a_s44c_b31.py", "-k", "aninhado or cabeca_meta or legitimo or depois_do_uso"]
MUTACOES_B31_R = [
    ("R1 V10 nao trata recursao", V31, 'except (TypeError, ValueError, KeyError, RecursionError):\n            _erro("contagem_divergente")', 'except (TypeError, ValueError, KeyError):\n            _erro("contagem_divergente")', ALVOS_B31_R),
    ("R2 ignora cabeca meta", V31, '    if cabeca_elo != (cab_atual,):', '    if False:', ALVOS_B31_R),
    ("R3 afirma F0 sem conferir", V31, 'atual, atual and f0 is not None)', 'atual, True)', ALVOS_B31_R),
]
REP = RAIZ / "src" / "casa_v2" / "persistencia" / "repositorio.py"
ALVOS_B31_INT = ["tests/test_repo_migracao_leitura.py"]
MUTACOES_B31_INT = [
    ("I0 ignora divergencia entre eventos e operacoes", REP, '    if eventos != operacoes:', '    if False:', ALVOS_B31_INT),
    ("I1 leitura omite verificador de migracao", REP, "    conferir_evento_migracao(con)", "    pass", ALVOS_B31_INT),
    ("I2 permite escrever tipo de sistema", REP, '        if tipo in TIPOS_SISTEMA:\n            raise RepositorioError("tipo de operacao reservado ao sistema")', '        if False:\n            raise RepositorioError("tipo de operacao reservado ao sistema")', ALVOS_B31_INT),
    ("I3 replay devolve resultado de tipo sistema", REP, '                if ja[0] in TIPOS_SISTEMA:', '                if False:', ALVOS_B31_INT),
    ("I4 aceita detalhe aninhado", REP, '    except (TypeError, ValueError, RecursionError) as exc:\n        raise CadeiaInvalida("elo de auditoria com detalhe ilegivel") from exc', '    except (TypeError, ValueError) as exc:\n        raise CadeiaInvalida("elo de auditoria com detalhe ilegivel") from exc', ALVOS_B31_INT),
]
MUTACOES_B4 = [
    ("B4-1 aceita sem L1 L2", P / "migracao_coordenacao.py",
     'if self._arquivo is None or self._mutex is None or self._encerrada:', 'if False:',
     ["tests/test_fin06a_b4_coordenacao.py"]),
    ("B4-2 ignora F0 obsoleto", P / "migracao_coordenacao.py",
     'if atual != esperado:', 'if False:', ["tests/test_fin06a_b4_coordenacao.py"]),
    ("B4-3 ignora L2", P / "migracao_coordenacao.py",
     'msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)', 'pass',
     ["tests/test_fin06a_b4_coordenacao.py"]),
]
MUTACOES_B4_R = [
    ("R1 nao limpa aquisicao", P / "migracao_coordenacao.py", 'if not adquirido:', 'if False:', ["tests/test_fin06a_b4_coordenacao.py"]),
    ("R2 converte interrupcao", P / "migracao_coordenacao.py", 'except Exception as exc:', 'except BaseException as exc:', ["tests/test_fin06a_b4_coordenacao.py"]),
    ("R3 ignora checkpoint ocupado", P / "migracao_coordenacao.py", 'if busy is None or busy[0] != 0:', 'if False:', ["tests/test_fin06a_b4_coordenacao.py"]),
    ("R4 nao fecha L3", P / "migracao_coordenacao.py", '                con.close()', '                pass', ["tests/test_fin06a_b4_coordenacao.py"]),
    ("R5 ignora F0 apos L3", P / "migracao_coordenacao.py", 'if (auxiliares_presentes(origem) or _sha256(origem) != esperado.sha256_origem', 'if (False or False', ["tests/test_fin06a_b4_coordenacao.py"]),
]
MOV06 = RAIZ / "src" / "casa_v2" / "aplicacao" / "movimentacoes.py"
MUTACOES_ENTRADA_CANCELAMENTO = [
    ("EC1 permite estorno duplicado", MOV06,
     'if any(e.entrada_id == entrada_id for e in ledger.estornos_entrada):', 'if False:',
     ["tests/test_fin06b_cancelamento_entrada.py"]),
    ("EC2 aceita previa adulterada", MOV06,
     'if previa.contas != contas or previa.exige_confirmacao != exige or previa.token != token_atual:', 'if False:',
     ["tests/test_fin06b_cancelamento_entrada.py"]),
    ("EC3 ignora revisao esperada", MOV06,
     'esperado_revisao=previa.revisao, esperado_cabeca=previa.cabeca)\n\n    # ',
     'esperado_revisao=None, esperado_cabeca=None)\n\n    # ',
     ["tests/test_fin06b_cancelamento_entrada.py"]),
]
TELA06 = RAIZ / "src" / "casa_v2" / "tela_financeiro.py"

MSG06 = RAIZ / "src" / "casa_v2" / "interface" / "mensagens.py"
T_COR = ["tests/test_fin06b_correcao_entrada.py"]
MUTACOES_ENTRADA_CORRECAO = [
    ("C1 retificacao estorna na data nova", MOV06, 'dia_estorno = original.data if retro else dia', 'dia_estorno = dia', T_COR),
    ("C2 permite estorno duplicado", MOV06, 'if any(e.entrada_id == original.id for e in ledger.estornos_entrada):', 'if False:', T_COR),
    ("C3 aceita previa adulterada", MOV06, 'if previa != esperada:', 'if False:', T_COR),
    ("C4 ignora token negativo", MOV06, 'if exige and (not isinstance(confirmacao, str) or not hmac.compare_digest(confirmacao, esperada.token)):', 'if False:', T_COR),
    ("C5 aceita correcao sem alteracao", MOV06, 'if igual and (not retro or dia == original.data):', 'if False:', T_COR),
    ("C6 janela ignora data original", MOV06, 'datas_afetadas=(original.data,) if retro else ())', 'datas_afetadas=())', T_COR),
    ("C7 sucessor sem vinculo", MOV06, 'pedido["descricao"], pedido["observacao"], corrige_id=original.id)', 'pedido["descricao"], pedido["observacao"], corrige_id=None)', T_COR),
    ("C8 ignora revisao esperada", MOV06, 'request_hash=hash_pedido(tipo, pedido),\n                                  transformar=transformar, esperado_revisao=previa.revisao,', 'request_hash=hash_pedido(tipo, pedido),\n                                  transformar=transformar, esperado_revisao=None,', T_COR),
    ("C9 tipo de auditoria unico", MOV06, 'tipo = _TIPO_MODALIDADE[pedido["modalidade"]]', 'tipo = "corrigir_entrada"', T_COR),
    ("C10 avalia so a conta nova", MOV06, '(original.conta_id, conta.id),', '(conta.id,),', T_COR),
    ("C11 ignora reconhecimento no Flet", TELA06, 'if previa is None or (previa.exige_confirmacao and not self._correcao_reconhecido):', 'if previa is None:', T_COR),
    ("C12 mensagem fora da lista", TELA06, 'if self._mensagem_entradas:           # junto da lista', 'if False:           # junto da lista', T_COR),
    ("C13 modalidade desconhecida aceita", MOV06, 'if modalidade not in MODALIDADES_ENTRADA:', 'if False:', T_COR),
    ("C14 data futura aceita", MOV06, 'if dia > hoje:\n            raise domain.ValidationError("entrada: data futura")\n        if dia_estorno', 'if False:\n            raise domain.ValidationError("entrada: data futura")\n        if dia_estorno', T_COR),
    ("C15 ja estornada sem traducao propria", MSG06, '    ("entrada: ja estornada", "Esta entrada', '    ("entrada: ja estornada XX", "Esta entrada', T_COR),
    ("C16 ja estornada sem recarga", MSG06, 'frozenset({"entrada: ja estornada", ', 'frozenset({', T_COR),
    ("C17 correcao sem alteracao sem traducao propria", MSG06, '("entrada: correcao sem alteracao", ', '("entrada: correcao sem alteracao XX", ', T_COR),
    ("C18 data anterior a original sem traducao propria", MSG06, '("correcao de entrada: anterior a data da entrada original", ', '("correcao de entrada: anterior a data da entrada original XX", ', T_COR),
]
CF_RC = RAIZ / "src" / "casa_v2" / "aplicacao" / "consultas_financeiras.py"
IC_RC = RAIZ / "src" / "casa_v2" / "interface" / "consultas.py"
TE_RC = RAIZ / "src" / "casa_v2" / "tela_extrato.py"
TC_RC = RAIZ / "src" / "casa_v2" / "tela_cadastros.py"
NAV_RC = RAIZ / "src" / "casa_v2" / "navegacao.py"
T_RC = ["tests/test_rc05_extrato_corrigir.py"]
MUTACOES_RC05 = [
    ("R1 entrada estornada continua corrigivel", CF_RC, 'corrigivel=e.id not in entradas_estornadas)', 'corrigivel=True)', T_RC),
    ("R2 pagamento estornado continua corrigivel", CF_RC, 'corrigivel=p.id not in pagamentos_estornados)', 'corrigivel=True)', T_RC),
    ("R3 transferencia recebida estornada corrigivel", CF_RC, 'credito=valor, corrigivel=t.id not in estornos_trf)', 'credito=valor, corrigivel=True)', T_RC),
    ("R4 transferencia enviada estornada corrigivel", CF_RC, 'debito=valor, corrigivel=t.id not in estornos_trf)', 'debito=valor, corrigivel=True)', T_RC),
    ("R5 adaptador ignora corrigivel", IC_RC, 'if l.corrigivel and not l.informativa else ""', 'if not l.informativa else ""', T_RC),
    ("R6 pagamento de funcionario sem acao", IC_RC, 'cf.EXTRATO_PAGAMENTO_FUNCIONARIO: ACAO_PAGAMENTO,', 'cf.EXTRATO_PAGAMENTO_FUNCIONARIO: "",', T_RC),
    ("R7 transferencia recebida sem acao", IC_RC, 'cf.EXTRATO_TRANSFERENCIA_RECEBIDA: ACAO_TRANSFERENCIA,', 'cf.EXTRATO_TRANSFERENCIA_RECEBIDA: "",', T_RC),
    ("R8 botao sem destino", TE_RC, 'if item.acao and item.origem_id and ao_corrigir is not None:', 'if item.acao and item.origem_id:', T_RC),
    ("R9 extrato nao repassa o destino", TC_RC, 'PainelExtrato(page, repo, hoje=hoje, ao_corrigir=ao_corrigir_lancamento)', 'PainelExtrato(page, repo, hoje=hoje, ao_corrigir=None)', T_RC),
    ("R10 area nao repassa o destino", TC_RC, 'ao_alterar=ao_alterar, ao_corrigir_lancamento=ao_corrigir_lancamento)', 'ao_alterar=ao_alterar, ao_corrigir_lancamento=None)', T_RC),
    ("R11 aplicacao nao liga o destino", NAV_RC, 'ao_corrigir_lancamento=self._corrigir_lancamento)', 'ao_corrigir_lancamento=None)', T_RC),
    ("R12 pagamento abre outro modo", NAV_RC, 'self._abrir_gestao_pagamento(origem_id, RETIFICAR_FORNECEDOR, resumo)', 'self._abrir_gestao_pagamento(origem_id, "estornar_fornecedor", resumo)', T_RC),
    ("R13 transferencia sem sub-aba", NAV_RC, 'self.financeiro.mostrar_secao(SECAO_TRANSFERENCIA, "Movimentações")\n            self._abrir_transferencias()', 'self._abrir_transferencias()', T_RC),
    ("R14 transferencia abre outro modo", NAV_RC, 'self.transferencias.abrir(origem_id, RETIFICAR, resumo)', 'self.transferencias.abrir(origem_id, "estornar", resumo)', T_RC),
    ("R15 entrada nao limpa o periodo", TELA06, 'self.filtro_hist_inicio.value = self.filtro_hist_fim.value = ""\n        self.garantir_historico()\n        item = next(', 'self.garantir_historico()\n        item = next(', T_RC),
    ("R16 entrada nao limpa a conta", TELA06, 'self.filtro_conta_historico.value = CHAVE_TODOS\n        self.filtro_hist_inicio.value = self.filtro_hist_fim.value = ""', 'self.filtro_hist_inicio.value = self.filtro_hist_fim.value = ""', T_RC),
    ("R17 entrada inexistente abre painel", TELA06, 'if item is None:\n            self._mensagem_entradas = "Esta entrada', 'if False:\n            self._mensagem_entradas = "Esta entrada', T_RC),
]
CF_RC4 = RAIZ / "src" / "casa_v2" / "aplicacao" / "contas_financeiras.py"
T_RC4 = ["tests/test_rc04_saldo_inicial.py"]
MUTACOES_RC04 = [
    ("K1 aceita saldo igual ao atual", CF_RC4, 'if saldo_novo == anterior:', 'if False:', T_RC4),
    ("K2 janela comeca em hoje", CF_RC4, 'avaliar_contas(ledger, projetado, hoje, antiga.data_abertura, (conta_id,))', 'avaliar_contas(ledger, projetado, hoje, hoje, (conta_id,))', T_RC4),
    ("K3 confirma so pelo saldo de hoje", CF_RC4, 'exige = contas[0].hoje_depois < 0 or pior is not None', 'exige = contas[0].hoje_depois < 0', T_RC4),
    ("K4 nunca exige confirmacao", CF_RC4, 'exige = contas[0].hoje_depois < 0 or pior is not None', 'exige = False', T_RC4),
    ("K5 confirmacao ignorada", CF_RC4, 'if exige and not confirmado:', 'if False:', T_RC4),
    ("K6 qualquer texto confirma", CF_RC4, 'confirmado = isinstance(confirmacao, str) and hmac.compare_digest(confirmacao.encode("utf-8"), token_atual.encode("utf-8"))', 'confirmado = isinstance(confirmacao, str)', T_RC4),
    ("K7 previa sem conferir saldo anterior", CF_RC4, 'if (previa.saldo_anterior_centavos != anterior or previa.contas != contas', 'if (previa.contas != contas', T_RC4),
    ("K8 previa sem conferir contas", CF_RC4, 'or previa.contas != contas', 'or False', T_RC4),
    ("K9 previa sem conferir exigencia", CF_RC4, 'or previa.exige_confirmacao != exige or previa.token != token_atual)', 'or previa.token != token_atual)', T_RC4),
    ("K10 previa sem conferir token", CF_RC4, 'or previa.exige_confirmacao != exige or previa.token != token_atual)', 'or previa.exige_confirmacao != exige)', T_RC4),
    ("K11 dia da previa nao conferido", CF_RC4, 'if hoje != previa.referencia:', 'if False:', T_RC4),
    ("K12 motivo opcional", CF_RC4, 'motivo = _texto(motivo, "motivo", MAX_OBSERVACAO, obrigatorio=True)', 'motivo = _texto(motivo, "motivo", MAX_OBSERVACAO, obrigatorio=False)', T_RC4),
    ("K13 saldo novo sem validar", CF_RC4, 'saldo_novo = _conferir_saldo_inicial(saldo_novo_centavos)', 'saldo_novo = saldo_novo_centavos', T_RC4),
    ("K14 data de abertura muda", CF_RC4, 'nova = replace(antiga, saldo_abertura=decimal_de_centavos(pedido["saldo_novo_centavos"]))', 'nova = replace(antiga, saldo_abertura=decimal_de_centavos(pedido["saldo_novo_centavos"]), data_abertura=hoje)', T_RC4),
    ("K15 auditoria sem saldo anterior", CF_RC4, '"conta_id": antiga.id, "saldo_anterior_centavos": anterior,', '"conta_id": antiga.id, "saldo_anterior_centavos": 0,', T_RC4),
    ("K16 tipo de auditoria trocado", CF_RC4, 'tipo_op = "corrigir_saldo_inicial_conta"', 'tipo_op = "renomear_conta_financeira"', T_RC4),
    ("K17 nao grava o novo saldo", CF_RC4, 'nova = replace(antiga, saldo_abertura=decimal_de_centavos(pedido["saldo_novo_centavos"]))', 'nova = antiga', T_RC4),
    ("K18 sem precondicao de revisao", CF_RC4, 'esperado_revisao=esperado, esperado_cabeca=cabeca)', 'esperado_revisao=None, esperado_cabeca=None)', T_RC4),
    ("K19 confirmacao nao ascii vira erro cru", CF_RC4, 'hmac.compare_digest(confirmacao.encode("utf-8"), token_atual.encode("utf-8"))', 'hmac.compare_digest(confirmacao, token_atual)', T_RC4),
    ("K20 confirma so pelo pior saldo criado", CF_RC4, 'exige = contas[0].hoje_depois < 0 or pior is not None', 'exige = pior is not None', T_RC4),
    ("K21 correcao vira cadastral e passa na pendencia", CF_RC4, 'tipo_op = "corrigir_saldo_inicial_conta"', 'tipo_op = "alterar_situacao_conta_financeira"', T_RC4),
]
TC_RC4 = RAIZ / "src" / "casa_v2" / "tela_cadastros.py"
IC_RC4 = RAIZ / "src" / "casa_v2" / "interface" / "cadastros.py"
MS_RC4 = RAIZ / "src" / "casa_v2" / "interface" / "mensagens.py"
T_RC4T = ["tests/test_rc04_saldo_inicial_tela.py"]
MUTACOES_RC04_TELA = [
    ("T1 aceite de saldo negativo nunca aparece", TC_RC4, 'self.chk_negativo.value, self.chk_negativo.visible = False, r.exige_confirmacao', 'self.chk_negativo.value, self.chk_negativo.visible = False, False', T_RC4T),
    ("T2 confirmar liberado sem o aceite", TC_RC4, 'self.btn_confirmar_correcao.disabled = r.exige_confirmacao', 'self.btn_confirmar_correcao.disabled = False', T_RC4T),
    ("T3 aceite nunca libera o botao", TC_RC4, 'self.btn_confirmar_correcao.disabled = not self.fluxo_correcao.tem_previa or not self.chk_negativo.value', 'self.btn_confirmar_correcao.disabled = True', T_RC4T),
    ("T4 tela envia aceite sempre", TC_RC4, 'confirmou_saldo_negativo=bool(self.chk_negativo.value))', 'confirmou_saldo_negativo=True)', T_RC4T),
    ("T5 adaptador dispensa o aceite", IC_RC4, 'if previa.exige_confirmacao and confirmou_saldo_negativo is not True:', 'if False:', T_RC4T),
    ("T6 adaptador aceita qualquer valor verdadeiro", IC_RC4, 'if previa.exige_confirmacao and confirmou_saldo_negativo is not True:', 'if previa.exige_confirmacao and not confirmou_saldo_negativo:', T_RC4T),
    ("T7 adaptador nao envia o token", IC_RC4, 'token = previa.token if previa.exige_confirmacao else None', 'token = None', T_RC4T),
    ("T8 trocar de conta nao invalida a previa", TC_RC4, 'if self.fluxo_correcao.tem_previa and self._selecao_id() != self._conta_da_previa:', 'if False:', T_RC4T),
    ("T9 mudar o saldo nao invalida a previa", TC_RC4, 'label="Novo saldo inicial (R$)", on_change=self.correcao_mudou', 'label="Novo saldo inicial (R$)", on_change=None', T_RC4T),
    ("T10 mudar o motivo nao invalida a previa", TC_RC4, 'label="Motivo da correção", on_change=self.correcao_mudou', 'label="Motivo da correção", on_change=None', T_RC4T),
    ("T11 sucesso nao limpa os campos", TC_RC4, 'self.saldo_novo.value = self.motivo.value = ""', 'pass', T_RC4T),
    ("T12 conta da previa nao e guardada", TC_RC4, 'self._conta_da_previa = conta_id', 'self._conta_da_previa = None', T_RC4T),
    ("T13 saldo igual sem traducao propria", MS_RC4, '("conta.saldo_abertura: sem alteracao", ', '("conta.saldo_abertura: sem alteracaoXX", ', T_RC4T),
    ("T14 adaptador sem conta devolve outra mensagem", IC_RC4, '"Escolha uma conta da lista."', '"Selecione."', T_RC4T),
]
MC_F6 = RAIZ / "src" / "casa_v2" / "persistencia" / "migracao_candidata.py"
T_F6 = ["tests/test_fin06a_migrador_candidata.py"]
MUTACOES_FIN06A_MIGRADOR = [
    ("G1 copia nao conferida com o backup", MC_F6, 'if _sha256(parcial) != f0.sha256_backup:', 'if False:', T_F6),
    ("G2 candidata existente nao recusada", MC_F6, 'if destino.exists() or auxiliares_presentes(parcial):', 'if auxiliares_presentes(parcial):', T_F6),
    ("G3 auxiliares presentes nao recusados", MC_F6, 'if destino.exists() or auxiliares_presentes(parcial):', 'if destino.exists():', T_F6),
    ("G4 nome do parcial nao conferido", MC_F6, 'if parcial.name != NOME_PARCIAL or not parcial.is_file() or parcial.is_symlink():', 'if not parcial.is_file():', T_F6),
    ("G5 tipo da copia nao conferido", MC_F6, 'if not isinstance(copia, CopiaV1Parcial) or not isinstance(copia.origem, OrigemVerificada):', 'if False:', T_F6),
    ("G6 estado V1 nao conferido com F0", MC_F6, 'if f0.versao != 1 or f0.assinatura_v1 != v1.SHA_ASSINATURA_V1 or atual != esperado:', 'if f0.versao != 1:', T_F6),
    ("G7 evento de migracao preexistente aceito", MC_F6, 'if any(tipo == "migracao_esquema" for _, tipo, *_ in elos) or any(op[1] == "migracao_esquema" for op in ops):', 'if False:', T_F6),
    ("G8 commit tentado nao registrado", MC_F6, 'commit_tentado = True', 'commit_tentado = False', T_F6),
    ("G9 migracao 2 incompleta", MC_F6, 'for sql in esquema.MIGRACOES[2]:', 'for sql in esquema.MIGRACOES[2][:-1]:', T_F6),
    ("G10 elo de auditoria sem a cabeca anterior", MC_F6, 'anterior=f0.cabeca)', 'anterior="0" * 64)', T_F6),
    ("G11 revisao da meta nao avanca", MC_F6, '(f0.revisao + 1, nova_cabeca, f0.revisao, f0.geracao, f0.cabeca)', '(f0.revisao, nova_cabeca, f0.revisao, f0.geracao, f0.cabeca)', T_F6),
    ("G12 verificador B3.1 da transacao removido", MC_F6, 'verificacao_migracao.conferir_evento_migracao(con, f0=f0)       # B3.1 dentro da transação de escrita', 'pass', T_F6),
    ("G13 verificacao final trocada por marco inventado", MC_F6, 'marco = _verificar_leitura(parcial, f0)', 'marco = testemunha.Marco(f0.installation_id, f0.geracao, f0.revisao + 1, "0" * 64)', T_F6),
    ("G14 candidata declarada promovida", MC_F6, 'estado: str = "candidata_v2_verificada_nao_promovida"', 'estado: str = "candidata_v2_promovida"', T_F6),
    ("G15 hash da candidata nao e o do arquivo", MC_F6, 'sha = _sha256(parcial)', 'sha = f0.sha256_backup', T_F6),
    ("G16 conexao com outro banco anexado aceita", MC_F6, 'if len(bancos) != 1 or bancos[0][1] != "main" or Path(bancos[0][2]).resolve() != caminho.resolve():', 'if False:', T_F6),
    ("G17 journal_mode nao conferido", MC_F6, 'if con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "delete":', 'if False:', T_F6),
    ("G18 foreign_keys nao conferido", MC_F6, 'if con.execute("PRAGMA foreign_keys").fetchone()[0] != 1:', 'if False:', T_F6),
    ("G19 conexao em transacao aceita", MC_F6, 'if not isinstance(con, sqlite3.Connection) or con.in_transaction:', 'if False:', T_F6),
    ("G20 rename nao feito", MC_F6, 'os.rename(parcial, destino)', 'pass', T_F6),
    ("G21 historico alterado aceito", MC_F6, 'if digest_por_versao(projetado, 1) != f0.digest_v1 or hash_de_linhas_v1(con) != dict(f0.hash_por_tabela):', 'if False:', T_F6),
    ("G22 candidata declarada promovivel", MC_F6, '        return False', '        return True', T_F6),
]
MP_F6 = RAIZ / "src" / "casa_v2" / "persistencia" / "migracao_promocao.py"
T_F6P = ["tests/test_fin06a_promocao.py"]
MUTACOES_FIN06A_PROMOCAO = [
    ("P1 candidata de tipo ou estado invalido aceita", MP_F6, 'if not isinstance(candidata, CandidataV2) or candidata.estado != ESTADO_CANDIDATA:', 'if False:', T_F6P),
    ("P2 arquivo da candidata nao conferido", MP_F6, 'if cand.name != NOME_CANDIDATA or not cand.is_file() or cand.is_symlink():', 'if not cand.is_file():', T_F6P),
    ("P3 candidata alterada depois de conferida aceita", MP_F6, 'if auxiliares_presentes(cand) or _sha256(cand) != candidata.sha256:', 'if False:', T_F6P),
    ("P4 F0 nao revalidado sob B4", MP_F6, 'coord.revalidar_f0(destino, manifesto, f0)', 'pass', T_F6P),
    ("P5 preparo pendente sobrescrito", MP_F6, 'raise PromocaoRecusada("ha um preparo de promocao anterior pendente; resolva-o antes")', 'pass', T_F6P),
    ("P6 marco da candidata preparada nao conferido", MP_F6, 'if sha_preparo != candidata.sha256 or _verificar_leitura(preparo, f0) != candidata.marco:', 'if sha_preparo != candidata.sha256:', T_F6P),
    ("P7 banco que mudou depois da revalidacao aceito", MP_F6, 'if sha_anterior != f0.sha256_origem:', 'if False:', T_F6P),
    ("P8 testemunha antiga nao preservada", MP_F6, '_copiar_verificado(marco_arquivo, testemunha_anterior)', 'pass', T_F6P),
    ("P9 auxiliares do destino ignorados", MP_F6, 'raise PromocaoRecusada("o banco de destino tem arquivos auxiliares: nada foi substituido")', 'pass', T_F6P),
    ("P10 troca nao feita", MP_F6, '_substituir(preparo, destino)                                   # a única troca de arquivo', 'pass', T_F6P),
    ("P11 testemunha nova nao gravada", MP_F6, 'testemunha.gravar(destino, candidata.marco)', 'pass', T_F6P),
    ("P12 banco promovido divergente aceito", MP_F6, 'raise PromocaoRecusada("o banco promovido nao confere com a candidata")', 'pass', T_F6P),
    ("P13 banco novo nao guardado na reversao", MP_F6, '_copiar_verificado(destino, pasta / f"{marca}-reversao-{destino.name}")      # o banco novo também fica guardado', 'pass', T_F6P),
    ("P14 testemunha antiga nao restaurada", MP_F6, '_copiar_sobre(testemunha_anterior, marco_arquivo)', 'pass', T_F6P),
    ("P15 testemunha nova nao preservada na reversao", MP_F6, 'os.replace(marco_arquivo, pasta / f"{marca}-reversao-{marco_arquivo.name}")', 'pass', T_F6P),
    ("P16 causa da reversao perdida", MP_F6, 'o banco antigo foi restaurado") from falha', 'o banco antigo foi restaurado")', T_F6P),
    ("P17 erro de preparo escapa sem traducao", MP_F6, 'except (RepositorioError, OSError, MigracaoRecusada) as exc:', 'except (RepositorioError, OSError) as exc:', T_F6P),
    ("P18 conferencia da copia anterior na reversao", MP_F6, 'if _sha256(preparo) != sha_anterior:', 'if False:', T_F6P),
    ("P19 conferencia final da reversao", MP_F6, 'if _sha256(destino) != sha_anterior or auxiliares_presentes(destino):', 'if False:', T_F6P),
    ("P20 auxiliares do banco novo nao guardados", MP_F6, '_preservar_auxiliares(destino, pasta, f"{marca}-reversao")       # -wal/-journal do banco novo, nunca apagados', 'pass', T_F6P),
    ("P21 interrupcao na troca nao reverte", MP_F6, 'trocou = trocou or (not preparo.exists() and destino.is_file() and _sha256(destino) == candidata.sha256)', 'pass', T_F6P),
    ("P22 interrupcao depois da troca so relanca", MP_F6, 'if trocou:                                                      # interrupção entre a troca e o bloco de conferência', 'if False:', T_F6P),
    ("P23 destino simbolico aceito", MP_F6, 'if destino.is_symlink():', 'if False:', T_F6P),
    ("P24 anterior nao preservado antes da troca", MP_F6, 'sha_anterior = _copiar_verificado(destino, anterior)', 'sha_anterior = f0.sha256_origem', T_F6P),
    ("P26 incerta sem lista completa", MP_F6, 'preservados = tuple(str(p) for p in candidatos if p is not None and p.exists())', 'preservados = ()', T_F6P),
    ("P27 parcial de copia sobrescrito", MP_F6, 'raise RepositorioError("parcial de copia ja existe: nunca sobrescrever")', 'pass', T_F6P),
]
MA_F6 = RAIZ / "src" / "casa_v2" / "atualizacao.py"
MM_F6 = RAIZ / "src" / "casa_v2" / "main.py"
MCO_F6 = RAIZ / "src" / "casa_v2" / "persistencia" / "migracao_coordenacao.py"
T_F6A = ["tests/test_fin06a_atualizacao.py", "tests/test_fin06a_atualizacao_tela.py"]
T_F6B4 = ["tests/test_fin06a_b4_coordenacao.py"]
MUTACOES_FIN06A_ATUALIZACAO = [
    ("A1 confirmacao explicita nao exigida", MA_F6, 'if confirmado is not True:', 'if False:', T_F6A),
    ("A2 banco que nao precisa de atualizacao aceito", MA_F6, 'if situacao.estado == NAO_NECESSARIA:', 'if False:', T_F6A),
    ("A3 auxiliares de banco v1 liberados", MA_F6, 'SituacaoAtualizacao(BLOQUEADA, MENSAGEM_AUXILIARES) if _versao_do_cabecalho(banco) == 1', 'SituacaoAtualizacao(BLOQUEADA, MENSAGEM_AUXILIARES) if False', T_F6A),
    ("A4 backup mais antigo escolhido", MA_F6, 'criado_em, manifesto, revisao = max(achados, key=lambda a: a[0])', 'criado_em, manifesto, revisao = min(achados, key=lambda a: a[0])', T_F6A),
    ("A5 erro inesperado tratado como recusa simples", MA_F6, 'INCERTA, "Ocorreu um erro inesperado', 'RECUSADA, "Ocorreu um erro inesperado', T_F6A),
    ("A6 preservados da promocao incerta perdidos", MA_F6, 'preservados=tuple(exc.preservados))', 'preservados=())', T_F6A),
    ("A7 banco anterior nao informado na conclusao", MA_F6, 'anterior=str(promocao.anterior))', 'anterior="")', T_F6A),
    ("A8 posse de L1 nao repassada a promocao", MA_F6, 'situacao.manifesto, l1_do_processo=l1_do_processo)', 'situacao.manifesto)', T_F6A),
    ("A9 esquema 2 tratado como v1", MA_F6, 'if ident.classe != ESQUEMA_1:', 'if False:', T_F6A),
    ("A10 revertida tratada como concluida", MA_F6, 'return ResultadoAtualizacao(REVERTIDA,', 'return ResultadoAtualizacao(CONCLUIDA,', T_F6A),
    ("U1 botao habilitado sem a caixa", MM_F6, 'self.btn_atualizar = ft.Button("Atualizar agora", on_click=self.atualizar, disabled=True, style=estilo_primario())', 'self.btn_atualizar = ft.Button("Atualizar agora", on_click=self.atualizar, disabled=False, style=estilo_primario())', T_F6A),
    ("U2 clique sem a caixa executa", MM_F6, 'if self._atualizando or self.chk_atualizar is None or self.chk_atualizar.value is not True:', 'if self._atualizando or self.chk_atualizar is None:', T_F6A),
    ("U3 segundo clique executa de novo", MM_F6, 'if self._atualizando or self.chk_atualizar is None or self.chk_atualizar.value is not True:', 'if self.chk_atualizar is None or self.chk_atualizar.value is not True:', T_F6A),
    ("U4 sistema abre sozinho depois de atualizar", MM_F6, 'self._mostrar_resultado_atualizacao(resultado)', 'self._abrir()', T_F6A),
    ("U5 tela de atualizacao nao aparece", MM_F6, 'if sit.estado in (at.PRONTA, at.SEM_BACKUP, at.BLOQUEADA):', 'if False:', T_F6A),
    ("U6 posse de L1 nao repassada", MM_F6, 'l1_do_processo=self._l1_do_processo)', 'l1_do_processo=False)', T_F6A),
    ("U7 atualizar oferecido sem backup", MM_F6, 'pronta = sit.estado == at.PRONTA', 'pronta = True', T_F6A),
    ("U8 caixa nao controla o botao", MM_F6, 'self.btn_atualizar.disabled = self.chk_atualizar.value is not True or self._atualizando', 'self.btn_atualizar.disabled = False', T_F6A),
    ("C1 L1 do processo readquirido", MCO_F6, 'if self._l1_do_processo:', 'if False:', T_F6B4 + T_F6A[:1]),
    ("C2 argumento de L1 nao validado", MCO_F6, 'if not isinstance(l1_do_processo, bool):', 'if False:', T_F6B4),
    ("C3 promocao nao repassa L1", MP_F6, 'with CoordenacaoB4(base, papel="manutencao", l1_do_processo=l1_do_processo) as coord:', 'with CoordenacaoB4(base, papel="manutencao") as coord:', T_F6A[:1]),
    ("C4 posse de L1 declarada nao conferida", MCO_F6, 'if not _l1_do_processo_comprovado():', 'if False:', T_F6B4 + T_F6A[:1]),
    ("C5 registro herdado de outro processo aceito", MCO_F6, 'if registro is None or registro[0] != os.getpid():', 'if registro is None:', T_F6B4),
    ("C6 handle registrado nao comparado ao mutex nomeado", MCO_F6, 'return bool(comparar(registro[1], aberto))', 'return True', T_F6B4),
    ("C7 liberar nao fecha o handle registrado", MCO_F6, 'if registro is not None and registro[0] == os.getpid():', 'if False:', T_F6B4),
    ("C8 posse nao registrada ao adquirir", MCO_F6, '_L1_PROCESSO = (os.getpid(), handle)', 'pass', T_F6B4 + T_F6A[:1]),
]
MBK_F6 = RAIZ / "src" / "casa_v2" / "persistencia" / "backup.py"
MIB_F6 = RAIZ / "src" / "casa_v2" / "interface" / "backup.py"
MTB_F6 = RAIZ / "src" / "casa_v2" / "tela_backup.py"
T_F6BK = ["tests/test_fin06a_backup_v1.py"]
MUTACOES_FIN06A_BACKUP_V1 = [
    ("B1 backup v1 nao identificado", MBK_F6, 'if isinstance(exc.__cause__, EsquemaInvalido) and identificar(arquivo).classe == ESQUEMA_1:', 'if False:', T_F6BK),
    ("B2 cabecalho nao conferido", MBK_F6, ' and identificar(arquivo).classe == ESQUEMA_1:', ':', T_F6BK),
    ("B3 causa da falha nao conferida", MBK_F6, 'if isinstance(exc.__cause__, EsquemaInvalido) and identificar', 'if identificar', T_F6BK),
    ("B4 listagem trata versao anterior como invalida", MIB_F6, 'anteriores.append(m.name)', 'invalidas.append(m.name)', T_F6BK),
    ("B5 painel nao mostra a orientacao", MTB_F6, 'if resumo.versao_anterior:', 'if False:', T_F6BK),
    ("B6 orientacao deixa de proibir apagar", MBK_F6, 'Não apague nem mova a cópia', 'Pode apagar a cópia', T_F6BK),
]
MVV_F6 = RAIZ / "src" / "casa_v2" / "persistencia" / "legado_v1" / "verificacao.py"
T_F6OW = ["tests/test_fin06a_origem_wal.py", "tests/test_fin06a_s44b_origem.py", "tests/test_fin06a_s41_compat_v1.py"]
MUTACOES_FIN06A_ORIGEM_WAL = [
    ("W1 inspecao da origem nao imutavel", MVV_F6, '?mode=ro&immutable=1"', '?mode=ro"', T_F6OW),
    ("W3 auxiliares aceitos na inspecao", MVV_F6, 'raise InspecaoV1Reprovada("auxiliares presentes ao lado do arquivo")', 'pass', T_F6OW),
    ("W4 versao de esquema nao conferida", MVV_F6, 'raise InspecaoV1Reprovada("versao de esquema diferente de 1")', 'pass', T_F6OW),
]
MUTACOES_ENTRADA_FLET = [
    ("EF1 exibe cancelar para estornadas", TELA06,
     'if item.situacao == "EFETIVA":', 'if True:', ["tests/test_fin06b_cancelamento_entrada.py"]),
    ("EF2 ignora token negativo", MOV06,
     'if not isinstance(confirmacao, str) or not hmac.compare_digest(confirmacao, esperado):',
     'if False:', ["tests/test_fin06b_cancelamento_entrada.py"]),
]
MUTACOES_ENTRADA_REVISAO = [
    ("M7 sucessor sem estorno", RAIZ / "src" / "casa_v2" / "dominio" / "domain.py",
     'or anterior in sucessores or estorno is None:', 'or anterior in sucessores:',
     ["tests/test_fin06b_entradas_dominio.py"]),
    ("M8 ignora data de estorno", RAIZ / "src" / "casa_v2" / "aplicacao" / "_saldos_temporais.py",
     '    datas |= {e.data for e in ledger.estornos_entrada if e.entrada_id in entradas}', '    pass',
     ["tests/test_fin06b_entradas_dominio.py"]),
    ("M9 ignora reconhecimento", TELA06,
     'if previa is None or (previa.exige_confirmacao and not self._cancelamento_reconhecido):', 'if previa is None:',
     ["tests/test_fin06b_cancelamento_entrada.py"]),
]
MUTACOES_B31 = [
    ("B1 V0 aceita evento duplicado", V31, "    if len(ops) > 1 or len(elos) > 1:", "    if False:", ALVOS_B31),
    ("B2 V3 ignora hash do resultado", V31, 'if hashlib.sha256(texto.encode("utf-8")).hexdigest() != m["resultado_sha256"]:', "if False:", ALVOS_B31),
    ("B3 V4 aceita chave duplicada", V31, 'raise ValueError("chave duplicada")', "pass", ALVOS_B31),
    ("B4 V5 aceita bool como inteiro", V31, 'or type(r["formato"]) is not int or r["formato"] != 1', 'or r["formato"] != 1', ALVOS_B31),
    ("B5 V6 ignora forma canonica", V31, 'if json.dumps(r, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False) != texto:', "if False:", ALVOS_B31),
    ("B6 V8 ignora request_hash", V31, "if _pedido(inst, ger, r) != rh:", "if False:", ALVOS_B31),
    ("B7 V8 ignora operation_id", V31, "if opid != esperado:", "if False:", ALVOS_B31),
    ("B8 V9 ignora assinatura V2", V31, 'if (r["assinatura_v2"] != SHA_ASSINATURA_V2 or', "if (False or", ALVOS_B31),
    ("B9 V10 ignora contagem", V31, 'if contagem != r["linhas_por_tabela"]:', "if False:", ALVOS_B31),
    ("B10 V11 ignora digest V2", V31, 'if digest_por_versao(ledger, 2) != r["digest_v2"]:', "if False:", ALVOS_B31),
    ("B11 ignora F0", V31, "if f0 is not None and (f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1) != (", "if False and (f0.installation_id, f0.geracao, f0.revisao, f0.cabeca, f0.digest_v1) != (", ALVOS_B31),
    ("B12 aceita versao nao suportada", V31, "    if versao != 2:", "    if False:", ALVOS_B31),
    ("B13 nao verifica a cadeia", V31, "    verificar_cadeia(con)", "    pass", ALVOS_B31),
]

P44 = RAIZ / "src" / "casa_v2" / "persistencia" / "migracao_projecao.py"
D44 = RAIZ / "src" / "casa_v2" / "persistencia" / "digest_versionado.py"
A44 = RAIZ / "src" / "casa_v2" / "persistencia" / "assinatura_v2.py"
ALVOS_44A = ["tests/test_fin06a_s44_projecao.py", "tests/test_fin06a_s44a_fundamentos.py"]
MUTACOES_44A = [
    ("P1 ignora estorno", P44, "ledger.estornos_entrada or ledger.remocoes", "ledger.remocoes", ALVOS_44A),
    ("P2 ignora remocao", P44, "ledger.estornos_entrada or ledger.remocoes or", "ledger.estornos_entrada or", ALVOS_44A),
    ("P3 ignora corrige_id", P44, "or any(e.corrige_id is not None for e in ledger.entradas)", "or False", ALVOS_44A),
    ("P4 aceita estrutura desconhecida", P44, "if type(ledger) is not domain.Ledger or {f.name for f in fields(ledger)} != campos_ledger:", "if False:", ALVOS_44A),
    ("D1 aceita bool como versao", D44, "type(versao) is not int", "not isinstance(versao, int)", ALVOS_44A),
    ("A1 nao confere dourado", A44, "if ref.sha256 != SHA_ASSINATURA_V2:", "if False:", ALVOS_44A),
]

ES6 = RAIZ / "src" / "casa_v2" / "persistencia" / "esquema.py"
DM6 = RAIZ / "src" / "casa_v2" / "dominio" / "domain.py"
ALVOS_FIN06A = ["tests/test_fin06a_s43_esquema_v2.py", "tests/test_esquema.py"]
# Os trechos de esquema.py estao em forma de ``repr`` (as quebras de linha sao a sequencia de dois caracteres barra-n).
MUTACOES_FIN06A = [
    ('S1 banco novo grava user_version 1', R, 'con.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")', 'con.execute("PRAGMA user_version = 1")', ALVOS_FIN06A),
    ('S2 UNIQUE (tabela, registro_id) removido da migracao 2', ES6, r',\n  UNIQUE (tabela, registro_id)\n) STRICT"', r'\n) STRICT"', ALVOS_FIN06A),
    ('S3 enum de tabela sem funcionario', ES6, "'meio', 'funcionario'))", "'meio'))", ALVOS_FIN06A),
    ('S4 FK de estorno_entrada removida', ES6, r"origem TEXT,\n  FOREIGN KEY (entrada_id) REFERENCES entrada(id) DEFERRABLE INITIALLY DEFERRED\n) STRICT", r"origem TEXT\n) STRICT", ALVOS_FIN06A),
    ('S5 gatilho de UPDATE de remocao_cadastral removido', ES6, "\"CREATE TRIGGER remocao_cadastral_sem_update BEFORE UPDATE ON remocao_cadastral BEGIN SELECT RAISE(ABORT, 'registro imutavel: remocao_cadastral'); END\",", '"SELECT 1",', ALVOS_FIN06A),
    ('S6 gatilho de DELETE de estorno_entrada removido', ES6, "\"CREATE TRIGGER estorno_entrada_sem_delete BEFORE DELETE ON estorno_entrada BEGIN SELECT RAISE(ABORT, 'registro imutavel: estorno_entrada'); END\",", '"SELECT 1",', ALVOS_FIN06A),
    ('S7 FK de entrada.corrige_id removida', ES6, "length(corrige_id) = 36) REFERENCES entrada(id) DEFERRABLE INITIALLY DEFERRED'", "length(corrige_id) = 36)'", ALVOS_FIN06A),
    ('S8 CHECK de tamanho de entrada.corrige_id removido', ES6, "CHECK (corrige_id IS NULL OR length(corrige_id) = 36) REFERENCES entrada", "REFERENCES entrada", ALVOS_FIN06A),
    ('S9 entrada.corrige_id deixa de ser nula', ES6, "ALTER TABLE entrada ADD COLUMN corrige_id TEXT CHECK", "ALTER TABLE entrada ADD COLUMN corrige_id TEXT NOT NULL DEFAULT '' CHECK", ALVOS_FIN06A),
    ('S10 migracao 1 deixa de ser a congelada', ES6, r"cheque_numero TEXT,\n", r"cheque_numero TEXT NOT NULL,\n", ALVOS_FIN06A),
    ('S11 migracao 2 truncada no registro de migracoes', ES6, '{1: MIGRACAO_1, 2: MIGRACAO_2}', '{1: MIGRACAO_1, 2: MIGRACAO_2[:5]}', ALVOS_FIN06A),
    ('S12 UNIQUE composto ignorado na derivacao das tabelas', ES6, '    for u in t.unicos:\n        partes.append("UNIQUE (" + ", ".join(u) + ")")\n', '', ALVOS_FIN06A),
    ('S13 criacao de banco novo sem replay da migracao 2', R, 'for versao in range(1, VERSAO_ESQUEMA + 1):', 'for versao in range(1, 2):', ALVOS_FIN06A),
    ('S14 guarda de remocao cadastral desligada', DM6, '    if ledger.remocoes:\n        raise ValidationError("remocao cadastral ainda nao suportada")', '    if False:\n        raise ValidationError("remocao cadastral ainda nao suportada")', ALVOS_FIN06A),
    ('S15 guarda de estorno de entrada desligada', DM6, '    if ledger.estornos_entrada or any(e.corrige_id is not None for e in ledger.entradas):', '    if any(e.corrige_id is not None for e in ledger.entradas):', ALVOS_FIN06A),
    ('S16 guarda de entrada.corrige_id desligada', DM6, '    if ledger.estornos_entrada or any(e.corrige_id is not None for e in ledger.entradas):', '    if ledger.estornos_entrada:', ALVOS_FIN06A),
    ('S17 grupos novos fora da unicidade de ids', DM6, '        "estorno_entrada": ledger.estornos_entrada, "remocao_cadastral": ledger.remocoes,\n', '', ALVOS_FIN06A),
    ('S18 documentacao do esquema nao menciona a restricao composta', ES6, '            linhas.append("Restrição composta: UNIQUE (" + ", ".join(u) + ").")', '            linhas.append("")', ALVOS_FIN06A),
]


def _ignorado(nome):
    return any(fnmatch.fnmatch(nome, p) for p in PADROES_IGNORADOS)


def listar_snapshot(raiz):
    """Caminhos relativos (com '/') do que entra na copia: o conteudo atual da working tree, nao o HEAD."""
    raiz = Path(raiz)
    achados = []
    for base in RAIZES_SNAPSHOT:
        if not (raiz / base).is_dir():
            continue
        for pasta, dirs, arquivos in os.walk(raiz / base):
            dirs[:] = sorted(d for d in dirs if not _ignorado(d))
            for a in sorted(arquivos):
                if not _ignorado(a):
                    achados.append((Path(pasta) / a).relative_to(raiz).as_posix())
    achados += [a for a in ARQUIVOS_SNAPSHOT if (raiz / a).is_file()]
    return sorted(achados)


def hashes_de(raiz, arquivos):
    return {a: hashlib.sha256((Path(raiz) / a).read_bytes()).hexdigest() for a in arquivos}


def criar_snapshot(raiz, destino):
    """Copia os bytes exatos (sem converter fim de linha) e devolve os hashes da origem."""
    arquivos = listar_snapshot(raiz)
    for a in arquivos:
        alvo = Path(destino) / a
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_bytes((Path(raiz) / a).read_bytes())
    return hashes_de(raiz, arquivos)


def _forcar_remocao(funcao, caminho, _exc):
    os.chmod(caminho, stat.S_IWRITE)
    funcao(caminho)


def _remover_temporario(tmp, raiz):
    """Remove somente a pasta temporaria criada por este script; recusa qualquer caminho que toque o original."""
    tmp, raiz = Path(tmp).resolve(), Path(raiz).resolve()
    if not tmp.name.startswith(PREFIXO_TMP) or tmp == raiz or raiz in tmp.parents or tmp in raiz.parents:
        raise RuntimeError(f"recusei remover {tmp.name}: nao e uma pasta temporaria isolada")
    shutil.rmtree(tmp, onerror=_forcar_remocao)


def executar_isolado(raiz, args, comando=None, base_tmp=None):
    """Roda o proprio script (ou `comando(copia)`, nos testes) numa copia temporaria. Devolve (codigo, original_intacto)."""
    raiz = Path(raiz).resolve()
    arquivos = listar_snapshot(raiz)
    antes = hashes_de(raiz, arquivos)
    tmp = Path(tempfile.mkdtemp(prefix=PREFIXO_TMP, dir=base_tmp))
    copia = tmp / "projeto"
    copia.mkdir()
    codigo, erro = None, None
    try:
        criar_snapshot(raiz, copia)
        if hashes_de(copia, arquivos) != antes:
            raise RuntimeError("a copia nao confere com a origem; nada foi mutado")
        token = secrets.token_hex(16)
        (copia / MARCA).write_text(json.dumps({"token": token, "origem": str(raiz), "arquivos": antes}), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update({ISOLADO: "1", TOKEN: token, "PYTHONDONTWRITEBYTECODE": "1"})
        cmd = comando(copia) if comando else [sys.executable, "-B", str(copia / "tests" / "medidas" / "mutacao.py"), *args]
        codigo = subprocess.run(cmd, cwd=copia, env=env, stdin=subprocess.DEVNULL).returncode
    except BaseException as exc:             # Ctrl+C, timeout, falha de copia: o original so e lido, nunca escrito
        erro = exc
    finally:
        depois = hashes_de(raiz, arquivos)
        _remover_temporario(tmp, raiz)
    intacto = depois == antes
    print(f"isolamento: {len(arquivos)} arquivos conferidos; original {'INTACTO' if intacto else 'ALTERADO'}; "
          f"copia temporaria removida: {not tmp.exists()}", flush=True)
    if erro is not None:
        raise erro
    return codigo, intacto


def conferir_snapshot(raiz, token):
    """Roda no filho: so aceita mutar se RAIZ e um snapshot criado por executar_isolado (marca + token + hashes)."""
    try:
        marca = json.loads((Path(raiz) / MARCA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "sem marca de snapshot"
    if not token or marca.get("token") != token:
        return "token do snapshot nao confere"
    if Path(marca.get("origem", "")).resolve() == Path(raiz).resolve():
        return "a raiz e a propria origem"
    if listar_snapshot(raiz) != sorted(marca["arquivos"]) or hashes_de(raiz, marca["arquivos"]) != marca["arquivos"]:
        return "o snapshot nao confere com o manifesto"
    return None


def _argumentos_absolutos(args):
    """Resolve o arquivo de saida contra o diretorio atual do chamador (a copia roda em outro cwd)."""
    return [str(Path(a).resolve()) if not a.startswith("--") and (i == 0 or args[i - 1] != "--filtro") else a
            for i, a in enumerate(args)]


def validar_trechos(mutacoes):
    """Antes de aplicar qualquer mutacao: cada trecho original tem de existir exatamente uma vez no arquivo."""
    problemas = []
    for nome, arquivo, de, _para, _alvos in mutacoes:
        original = arquivo.read_bytes().decode("utf-8")
        eol = "\r\n" if "\r\n" in original else "\n"
        n = original.count(de.replace("\n", eol))
        if n != 1:
            problemas.append(f"{nome}: trecho original com {n} ocorrencias em {arquivo.name} (esperado 1)")
    return problemas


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
    if os.environ.get(ISOLADO) != "1":
        codigo, intacto = executar_isolado(RAIZ, _argumentos_absolutos(args))
        raise SystemExit(codigo if intacto else 3)
    motivo = conferir_snapshot(RAIZ, os.environ.get(TOKEN))
    if motivo:
        raise SystemExit(f"recusado: mutacoes so rodam no snapshot criado pelo proprio harness ({motivo}); copia temporaria isolada")
    mutacoes = MUTACOES
    conjuntos = {"--funcionarios": MUTACOES_FUNCIONARIOS, "--b01": MUTACOES_B01, "--b02": MUTACOES_B02,
                 "--b03": MUTACOES_B03, "--b2": MUTACOES_B2, "--b3": MUTACOES_B3,
                 "--c1": MUTACOES_C1, "--c2": MUTACOES_C2, "--c2-ajustes": MUTACOES_C2_AJUSTES,
                 "--m1": MUTACOES_M1, "--m2": MUTACOES_M2, "--d2": MUTACOES_D2, "--d3": MUTACOES_D3, "--d4": MUTACOES_D4, "--d5": MUTACOES_D5, "--e21": MUTACOES_E21, "--fin01b": MUTACOES_FIN01B, "--fin02": MUTACOES_FIN02, "--fin02r2": MUTACOES_FIN02R2, "--fin03": MUTACOES_FIN03, "--fin03r2": MUTACOES_FIN03R2, "--fin04": MUTACOES_FIN04, "--fin04b": MUTACOES_FIN04B, "--fin04br2": MUTACOES_FIN04BR2, "--fin05b": MUTACOES_FIN05B, "--fin05br2": MUTACOES_FIN05BR2, "--fin05c": MUTACOES_FIN05C, "--fin06a": MUTACOES_FIN06A}
    conjuntos["--fin06a-s44a"] = MUTACOES_44A
    conjuntos["--fin06a-s44b"] = MUTACOES_44B
    conjuntos["--fin06a-s44c"] = MUTACOES_44C
    conjuntos["--fin06a-s44c-b31"] = MUTACOES_B31
    conjuntos["--fin06a-s44c-b31-r"] = MUTACOES_B31_R
    conjuntos["--fin06a-b31-integracao"] = MUTACOES_B31_INT
    conjuntos["--fin06a-b4"] = MUTACOES_B4
    conjuntos["--fin06a-b4-r"] = MUTACOES_B4_R
    conjuntos["--fin06b-cancelamento"] = MUTACOES_ENTRADA_CANCELAMENTO
    conjuntos["--fin06b-correcao"] = MUTACOES_ENTRADA_CORRECAO
    conjuntos["--rc05"] = MUTACOES_RC05
    conjuntos["--rc04"] = MUTACOES_RC04
    conjuntos["--rc04-tela"] = MUTACOES_RC04_TELA
    conjuntos["--fin06a-migrador"] = MUTACOES_FIN06A_MIGRADOR
    conjuntos["--fin06a-promocao"] = MUTACOES_FIN06A_PROMOCAO
    conjuntos["--fin06a-atualizacao"] = MUTACOES_FIN06A_ATUALIZACAO
    conjuntos["--fin06a-backup-v1"] = MUTACOES_FIN06A_BACKUP_V1
    conjuntos["--fin06a-origem-wal"] = MUTACOES_FIN06A_ORIGEM_WAL
    conjuntos["--fin06b-cancelamento-flet"] = MUTACOES_ENTRADA_FLET
    conjuntos["--fin06b-cancelamento-revisao"] = MUTACOES_ENTRADA_REVISAO
    if args[:1] and args[0] in conjuntos:
        mutacoes, args = conjuntos[args[0]], args[1:]
    if args[:1] == ["--filtro"]:
        prefixo, args = args[1], args[2:]
        mutacoes = [m for m in mutacoes if m[0].startswith(prefixo)]
        if not mutacoes:
            raise SystemExit(f"nenhuma mutacao comeca com {prefixo!r}")
    saida = args[0] if args else None
    rc, resumo, _, _ = rodar([ALVO_IMPORTS])      # prova que casa_v2 e importado desta raiz (a copia), nao da origem
    if rc != 0:
        raise SystemExit(f"os imports nao apontam para o snapshot ({resumo}); nada foi mutado")
    problemas = validar_trechos(mutacoes)
    if problemas:
        raise SystemExit("trechos originais nao conferem; nada foi mutado:\n" + "\n".join(problemas))
    # A suite original tem de passar antes de qualquer mutacao; senao "falhou" nao prova nada.
    for alvos in {tuple(m[4]) for m in mutacoes}:
        rc, resumo, _, _ = rodar(list(alvos))
        if rc != 0:
            raise SystemExit(f"suite original nao passa sem mutacao ({resumo}); nada foi mutado")
    linhas = []
    for nome, arquivo, de, para, alvos in mutacoes:
        bruto = arquivo.read_bytes()          # bytes originais: a restauracao nao pode mudar fins de linha
        antes = sha(bruto)
        assert RAIZ in arquivo.resolve().parents, f"{nome}: alvo fora da copia isolada"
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
