from decimal import Decimal as D

import pytest

from compras import bolsa


@pytest.fixture
def pedidos():
    """Doble de la fuente «pedidos» de #39: el importe pedido contra la bolsa por obra."""
    importes = {}
    anterior = bolsa.COMPROMETIDO.get("pedidos")
    bolsa.COMPROMETIDO["pedidos"] = lambda obra: importes.get(obra.pk, D(0))
    yield importes
    if anterior is None:
        del bolsa.COMPROMETIDO["pedidos"]
    else:
        bolsa.COMPROMETIDO["pedidos"] = anterior
