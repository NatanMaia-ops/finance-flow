"""``python -m casa_v2 [--dados PASTA]``: inicia o aplicativo (ver ``main.py``)."""
import sys

from .main import executar

if __name__ == "__main__":
    sys.exit(executar())
