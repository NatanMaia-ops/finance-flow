"""Avaliação temporal de saldo negativo, compartilhada pelos serviços de movimentação financeira (FIN-04B).

Nasceu na FIN-04-R2 dentro de ``transferencias.py`` e foi extraída sem mudar a lógica. Serve a qualquer operação que, a partir de
uma data efetiva, mude o saldo de contas: transferências, pagamentos de fornecedor e de funcionário e suas correções.

O saldo real de uma conta só muda em datas de evento. Por isso, dados o livro ORIGINAL e o PROJETADO (já com a operação inteira,
inclusive a composta: estorno + pagamento substituto), basta avaliar a data efetiva, hoje e cada data de evento das contas entre as
duas, nos dois livros, sempre com ``calculations.saldo_real`` (com índice; nenhuma fórmula paralela). Contas e datas são
deduplicadas. Uma ocorrência é um saldo projetado negativo E menor que o original na mesma data: saldo negativo CRIADO ou AGRAVADO.
Negativo preexistente inalterado, melhorado ou recomposto depois não conta; saldo exatamente zero não é negativo. A ordem dos
eventos dentro de um dia não é cronologia: vale o saldo de fim de dia (o mesmo de ``saldo_real``).

Este módulo não decide a política de confirmação: cada serviço combina o resultado com a sua regra anterior (por exemplo, "saldo
projetado de hoje negativo") e amarra o token ao menor saldo (``chave_do_saldo``).
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date
from itertools import count
from uuid import UUID, uuid5

from ..dominio import calculations as calc
from ..dominio import domain
from ._valores import centavos_de_decimal as _centavos


@dataclass(frozen=True)
class ContaAfetada:
    """Saldos reais de uma conta, em centavos, antes e depois da operação, hoje e na data efetiva.

    ``pior_*`` descreve a pior ocorrência de saldo negativo CRIADA ou AGRAVADA pela operação em qualquer data de evento entre a
    data efetiva e hoje (inclusive intermediária, ainda que recomposta depois); ``ocorrencias`` conta essas datas."""
    nome: str
    hoje_antes: int
    hoje_depois: int
    data_antes: int
    data_depois: int
    pior_data: date | None = None
    pior_antes: int | None = None
    pior_depois: int | None = None
    ocorrencias: int = 0


def datas_de_eventos(ledger: domain.Ledger, conta_id: str, de: date, ate: date) -> set[date]:
    """Datas em que algum evento do livro pode mudar o saldo da conta (as mesmas fontes de ``calculations.saldo_real``)."""
    datas = {e.data for e in ledger.entradas if e.conta_id == conta_id}
    trf = {t.id for t in ledger.transferencias if conta_id in (t.conta_origem_id, t.conta_destino_id)}
    datas |= {t.data for t in ledger.transferencias if t.id in trf}
    datas |= {e.data for e in ledger.estornos_transferencia if e.transferencia_id in trf}
    pag = {p.id for p in ledger.pagamentos if p.conta_id == conta_id}
    datas |= {p.data for p in ledger.pagamentos if p.id in pag}
    datas |= {e.data for e in ledger.estornos if e.pagamento_id in pag}
    datas |= {e.data for e in ledger.cheque_eventos if e.pagamento_id in pag}      # compensação de cheque já existente
    return {d for d in datas if de <= d <= ate}


def avaliar_contas(antes: domain.Ledger, depois: domain.Ledger, hoje: date, dia: date, conta_ids) -> tuple[tuple, int | None]:
    """Saldos de TODAS as contas afetadas (até quatro) em toda data relevante entre a data efetiva e hoje.

    O saldo só muda em datas de evento; por isso basta avaliar a data efetiva, hoje e cada data de evento das contas nos dois
    livros (original e projetado), sempre com ``saldo_real`` do domínio. Criado ou agravado conta; preexistente e inalterado,
    melhorado ou recomposto depois de uma data negativa não apaga a ocorrência da própria data."""
    ia, id_ = calc.construir_indice(antes), calc.construir_indice(depois)
    real = lambda led, ind, cid, d: _centavos(calc.saldo_real(led, cid, d, validar=False, indice=ind))
    saida, negativos, vistos = [], [], set()
    for cid in conta_ids:
        if cid in vistos:
            continue
        vistos.add(cid)
        nome = next(c.nome for c in antes.contas if c.id == cid)
        datas = {dia, hoje} | datas_de_eventos(antes, cid, dia, hoje) | datas_de_eventos(depois, cid, dia, hoje)
        pior, n = None, 0
        for d in sorted(datas):
            x1 = real(depois, id_, cid, d)
            if x1 >= 0:
                continue
            x0 = real(antes, ia, cid, d)
            if x1 < x0:
                n += 1
                if pior is None or x1 < pior[2]:
                    pior = (d, x0, x1)
        h0, h1 = real(antes, ia, cid, hoje), real(depois, id_, cid, hoje)
        d0, d1 = real(antes, ia, cid, dia), real(depois, id_, cid, dia)
        saida.append(ContaAfetada(nome, h0, h1, d0, d1, *(pior or (None, None, None)), ocorrencias=n))
        if pior is not None:
            negativos.append(pior[2])
    return tuple(saida), (min(negativos) if negativos else None)




def ids_do_livro(ledger: domain.Ledger) -> set[str]:
    """Todo id do Ledger: o de cada registro de cada coleção e os que os registros referenciam (pagamento, obrigação,
    transferência). Num Ledger válido as referências já estão entre os ids; incluí-las protege a análise ``validar=False``."""
    usados: set[str] = set()
    for campo in fields(ledger):
        registros = getattr(ledger, campo.name)
        if isinstance(registros, tuple):
            usados.update(r.id for r in registros if hasattr(r, "id"))
    usados.update(p.obrigacao_id for p in ledger.pagamentos)
    usados.update(e.pagamento_id for e in ledger.estornos)
    usados.update(e.pagamento_id for e in ledger.cheque_eventos)
    usados.update(e.transferencia_id for e in ledger.estornos_transferencia)
    return usados


def id_provisorio(ledger: domain.Ledger, base: str) -> str:
    """Id do registro projetado na análise de uma prévia (FIN-04B-R2): nunca gravado e comprovadamente ausente do Ledger.

    ``calculations`` agrega pagamentos por id; um id repetido descartaria o projetado ou o existente. Determinístico: a ``base``
    se estiver livre, senão o primeiro livre de ``uuid5(base, "previa:1")``, ``"previa:2"``, ... (o conjunto é finito, então
    termina). Os tokens não dependem deste id."""
    usados = ids_do_livro(ledger)
    if base not in usados:
        return base
    raiz = UUID(base)
    return next(c for c in (str(uuid5(raiz, f"previa:{k}")) for k in count(1)) if c not in usados)


def chave_do_saldo(*saldos_centavos: int | None) -> int | None:
    """Menor saldo negativo entre os informados (ignora ``None`` e não negativos): o valor que amarra o token. ``None`` se nenhum."""
    negativos = [x for x in saldos_centavos if x is not None and x < 0]
    return min(negativos) if negativos else None
