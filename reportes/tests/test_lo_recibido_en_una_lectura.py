"""El reporte de costo lee lo recibido de los pedidos (`compras.recepciones.valuado`) una sola vez
por vista: el real de la bolsa de la obra y el del renglón «Indirectos»
(`pagos.bolsa_de_indirectos.cargado_al`) salen de la misma lectura (spec #36). Vea o no la bolsa
quien pregunta: el renglón «Indirectos» lo ve igual."""

import datetime

import pytest

from compras import recepciones
from compras.tests.utiles import arboleda
from reportes import costo

pytestmark = pytest.mark.django_db

AL = datetime.date(2026, 10, 20)


@pytest.fixture
def lecturas(monkeypatch) -> list:
    """Los días a los que se leyó lo recibido, uno por lectura."""
    hechas = []
    original = recepciones.valuado

    def contada(obra, al):
        hechas.append(al)
        return original(obra, al)

    monkeypatch.setattr(recepciones, "valuado", contada)
    return hechas


@pytest.mark.parametrize("con_bolsa", [True, False], ids=["con-la-bolsa", "sin-la-bolsa"])
@pytest.mark.parametrize("vista", [costo.de_la_obra, costo.por_semana], ids=["obra", "semanas"])
def test_cada_vista_lee_lo_recibido_una_vez(lecturas, vista, con_bolsa):
    vista(arboleda().obra, AL, con_bolsa=con_bolsa)

    assert lecturas == [AL]
