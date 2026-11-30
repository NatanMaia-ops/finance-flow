"""Fronteira dos textos da liberação de história indeterminada: responsável até 80 e justificativa até 500 caracteres."""
import pytest

from casa_v2.aplicacao.recuperacao import MAX_JUSTIFICATIVA, MAX_RESPONSAVEL, ServicoRecuperacao
from casa_v2.dominio import domain
from casa_v2.persistencia.repositorio import RepositorioSqlite
from tests.test_historia_recuperacao import _banco_pendente, _liberar


def test_limites_documentados():
    assert (MAX_RESPONSAVEL, MAX_JUSTIFICATIVA) == (80, 500)


@pytest.mark.parametrize("campo, limite", [("responsavel", 80), ("justificativa", 500)])
def test_texto_no_limite_e_aceito_e_um_acima_e_recusado(repo, banco, tmp_path, relogio, campo, limite):
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        with pytest.raises(domain.ValidationError, match="acima de"):
            _liberar(r, **{campo: "x" * (limite + 1)})
        assert ServicoRecuperacao(r).situacao().pendente is True
        _liberar(r, **{campo: "x" * limite})                      # a fronteira exata passa
        assert ServicoRecuperacao(r).situacao().pendente is False


def test_limite_vale_para_o_texto_sem_aparar(repo, banco, tmp_path, relogio):
    """O limite olha o texto como veio: 80 caracteres úteis mais espaços passam do limite e são recusados."""
    _banco_pendente(repo, banco, tmp_path, relogio)
    with RepositorioSqlite.abrir(banco, relogio=relogio) as r:
        with pytest.raises(domain.ValidationError, match="acima de"):
            _liberar(r, responsavel="x" * 80 + " ")
        assert ServicoRecuperacao(r).situacao().pendente is True
