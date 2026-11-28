"""Processo filho para a interrupção real da restauração (DEV-01B0.2).

Uso: filho_restauracao.py <banco> <manifesto> <k> [aceita].  k = 0 não mata; ``aceita`` passa
aceita_historia_indeterminada=True. Código de saída 77 = morreu de propósito
(os._exit, sem fechar conexões nem limpar arquivos). Imprime ``MORREU <gancho>`` ao morrer e ``GANCHOS <n>`` ao terminar.
"""
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "src"), str(RAIZ)]

from casa_v2.persistencia import backup as bk  # noqa: E402

if __name__ == "__main__":
    banco, manifesto, k = sys.argv[1], sys.argv[2], int(sys.argv[3])
    aceita = len(sys.argv) > 4 and sys.argv[4] == "aceita"
    contador = [0]

    def gancho(nome):
        contador[0] += 1
        if k and contador[0] == k:
            print(f"MORREU {nome}", flush=True)
            os._exit(77)

    bk.restaurar_backup(manifesto, banco, autorizado=True, aceita_historia_indeterminada=aceita, ganchos=gancho)
    print(f"GANCHOS {contador[0]}", flush=True)
    sys.exit(0)
