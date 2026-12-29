"""El reporte de costo lee el libro del almacén de una vez: consulta lo mismo con un insumo
movido que con cinco (spec #210, ticket #211)."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import libro
from almacen.unidades import Cantidad
from presupuesto.models import Insumo
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_costo import HOY

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g


def _se_mueven(g, *claves) -> None:
    """De cada insumo entran 3 a 100 y sale 1 a Muros del Edificio 1."""
    muros = g.muros(1)
    for clave in claves:
        insumo = Insumo.objects.create(
            obra=g.obra, clave=clave, descripcion=clave, unidad="pza", tipo=1, costo=D("90")
        )
        movido = {"origen": g.obra, "quien": g.direccion}
        libro.registrar_entrada(insumo, Cantidad(D("3")), costo_unitario=D("100"), **movido)
        libro.registrar_salida(insumo, Cantidad(D("1")), partida=muros, lote=muros.lote, **movido)


@pytest.mark.parametrize(
    "vista", ["reportes:obra", "reportes:obra_excel", "reportes:partidas", "reportes:semanas"]
)
def test_el_reporte_de_costo_consulta_lo_mismo_con_un_insumo_que_con_cinco(client, g, vista):
    client.force_login(g.direccion)
    url = reverse(vista, args=[g.obra.pk])

    def consultas() -> int:
        client.get(url)  # llena los cachés del proceso
        with CaptureQueriesContext(connection) as hechas:
            respuesta = client.get(url)
        assert respuesta.status_code == 200
        return len(hechas)

    _se_mueven(g, "MAT-1")
    con_uno = consultas()
    _se_mueven(g, "MAT-2", "MAT-3", "MAT-4", "MAT-5")

    assert consultas() == con_uno
    # Control: el reporte sí cuenta los cinco.
    cuadre = costo.de_la_obra(g.obra, HOY, con_bolsa=True).cuadre
    assert (cuadre.comprado, cuadre.en_almacen, cuadre.consumido) == (1500, 1000, 500)
