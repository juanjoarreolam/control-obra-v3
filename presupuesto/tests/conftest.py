"""Lo común de las pruebas de presupuesto."""

import pytest

from presupuesto.tests.utiles import usos_dobles


@pytest.fixture
def lotes_requisitados():
    """Doble de las requisiciones de #36 en los lotes: el conjunto de pk de los lotes con algo
    requisitado. Lo preguntan el cambio de nivel de lotificación y su página."""
    with usos_dobles("lotes", "requisiciones") as cargados:
        yield cargados["requisiciones"]
