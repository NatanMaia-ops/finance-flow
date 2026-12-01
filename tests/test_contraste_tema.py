"""M3.5-A: contraste (WCAG 2.x) dos principais pares de cores do tema. Texto normal exige pelo menos 4,5:1."""
import pytest

from casa_v2.interface import tema


def _lum(hexa: str) -> float:
    h = hexa.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contraste(a: str, b: str) -> float:
    claro, escuro = sorted((_lum(a), _lum(b)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


PARES = [
    ("TEXTO", "FUNDO"), ("TEXTO", "BRANCO"), ("TEXTO", "SUPERFICIE"), ("TEXTO", "HOVER"), ("TEXTO", "DOURADO"), ("TEXTO", "BORDA"),
    ("SECUNDARIO", "FUNDO"), ("SECUNDARIO", "BRANCO"), ("SECUNDARIO", "SUPERFICIE"), ("SECUNDARIO", "BORDA"),
    ("SECUNDARIO", "HOVER"), ("SECUNDARIO", "DOURADO"),
    ("BRANCO", "MARROM"), ("DOURADO", "MARROM"), ("MARROM", "DOURADO"), ("MARROM", "BRANCO"), ("MARROM", "FUNDO"),
    ("MARROM", "SUPERFICIE"),
    ("ALERTA", "BRANCO"), ("ALERTA", "SUPERFICIE"), ("ALERTA", "BORDA"), ("ALERTA", "FUNDO"),
    ("SUCESSO", "BRANCO"), ("SUCESSO", "SUPERFICIE"), ("SUCESSO", "FUNDO"),
    ("SUCESSO", "HOVER"), ("ALERTA", "HOVER"),                # obrigação quitada (fundo recuado)
]


@pytest.mark.parametrize("texto, fundo", PARES)
def test_par_de_cores_atinge_contraste_minimo_para_texto(texto, fundo):
    assert contraste(getattr(tema, texto), getattr(tema, fundo)) >= 4.5, (texto, fundo)


def test_formula_de_contraste_confere_com_valores_de_referencia():
    assert round(contraste("#000000", "#FFFFFF"), 2) == 21.0
    assert round(contraste("#777777", "#FFFFFF"), 2) == 4.48          # valor conhecido da WCAG
