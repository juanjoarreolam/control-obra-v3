"""Los datos comunes de la spec #150 (`compras.tests.ligar_en_facturas`): lo que las pruebas de la
pestaña dan por hecho de ellos."""

import pytest

from compras.models import ArticuloDeLaBolsa
from compras.tests.ligar_en_facturas import Linea, encinal

pytestmark = pytest.mark.django_db

VALVULA = Linea("Válvula check 2 pulg", "10", "pza", "500.00")
NIPLE = Linea("Niple 2 pulg", "4", "pza", "45.00")


def _el_mayor(obra) -> int:
    return max(ArticuloDeLaBolsa.objects.filter(obra=obra).values_list("numero", flat=True))


@pytest.mark.parametrize("de_opus", [True, False], ids=["de-opus", "de-la-bolsa"])
def test_un_pedido_nuevo_en_torre_arce_numera_sus_articulos_despues_del_mayor(de_opus):
    """Con `de_opus`, las líneas 1 a 5 del PE-412 dejan de ser artículos de la bolsa y su
    numeración en Torre Arce queda con huecos: el pedido nuevo sigue después del mayor, como sin
    ella."""
    e = encinal(de_opus=de_opus)
    mayor = _el_mayor(e.torre_arce)

    e.pedido("PE-433", e.torre_arce, (VALVULA, NIPLE))

    assert [r.articulo.numero for r in e.lineas["PE-433"]] == [mayor + 1, mayor + 2]
