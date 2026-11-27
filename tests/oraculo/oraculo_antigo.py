"""Oráculo do motor antigo (SOMENTE LEITURA do repositório antigo). Roda em processo separado, com ``-I -B``.

  gerar     <raiz_antiga> <saida_dir> <inicio> <fim> <grandes 0|1>   grava os livros do gerador antigo em JSON
  impressao <raiz_antiga> <entrada_dir>                              imprime {arquivo: sha} usando o código de
                                                                     equivalência antigo (posicao.montar, pagar.listar)

O código antigo nunca é importado pela V2: a troca de dados é JSON com tipos marcados (tests/apoio/json_ledger.py).
Nada é escrito na raiz antiga (``-B`` impede .pyc; a saída vai para ``saida_dir``).
"""
import json
import sys
from pathlib import Path

V2 = Path(__file__).resolve().parents[2]


def main(argv):
    modo, raiz = argv[1], Path(argv[2]).resolve()
    sys.path.insert(0, str(raiz))
    sys.path.append(str(V2 / "tests" / "apoio"))
    import json_ledger as jl
    from src.v11 import domain as dominio_antigo
    from tests import test_equivalencia_desempenho as eq
    from tests import sintetica_rica as sr

    if modo == "gerar":
        saida = Path(argv[3])
        saida.mkdir(parents=True, exist_ok=True)
        for semente in range(int(argv[4]), int(argv[5]) + 1):
            jl.gravar(saida / f"s{semente}.json", eq.livro_da_semente(semente))
        if argv[6] == "1":
            for n in (1000, 5000):
                for cheque in (False, True):
                    jl.gravar(saida / f"g{n}{'c' if cheque else 'p'}.json", eq.livro_grande(n, cheque))
        return 0
    if modo == "impressao":
        entrada = Path(argv[3])
        out = {}
        for arq in sorted(entrada.glob("*.json")):
            ledger = jl.ler(arq, dominio_antigo)
            dominio_antigo.validate_ledger(ledger)
            if arq.stem.startswith("s"):
                out[arq.stem] = eq.impressao(ledger)
            else:
                out[arq.stem] = eq.impressao(ledger, refs=(sr.REF,), combinacoes=eq.COMBINACOES_GRANDES)
        print(json.dumps(out, sort_keys=True))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
