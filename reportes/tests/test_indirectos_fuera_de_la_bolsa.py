"""Lo de indirectos no cuenta en la bolsa de la obra en los reportes (spec #36, ticket #52): ni en
el reporte de la bolsa ni en el renglón «Bolsa de la obra» del reporte de costo, ni en su vista
por semana. Los datos, en `compras.tests.indirectos`: CA-1 (el cemento, B-1 con $120.00 de la
bolsa de la obra y B-2 con $700.00 de indirectos) y CA-2 (B-3, $2,500.00 de indirectos) se emiten,
y CA-1 se recibe completo el martes 20 de octubre. Lo de indirectos carga su propia bolsa (#55) y
el reporte de costo lo cuenta en su renglón «Indirectos» (#56)."""

import datetime
from decimal import Decimal as D

import pytest

from compras.tests import indirectos as datos
from compras.tests.indirectos import recibir_completo
from reportes import costo, de_la_bolsa, notas

pytestmark = pytest.mark.django_db

g, cemex, robledo, caso = datos.g, datos.cemex, datos.robledo, datos.caso
almacenista, foto = datos.almacenista, datos.foto

HOY = datetime.date(2026, 10, 20)  # martes: la semana de la obra empieza el lunes 19


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to(
        datetime.datetime.combine(HOY, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )


@pytest.fixture
def recibido(caso, almacenista, foto):
    caso.cotizar()
    ca_1 = caso.ca_1()
    caso.ca_2()
    recibir_completo(almacenista, ca_1, foto)
    return caso.g


def test_el_reporte_de_la_bolsa_lista_b_1_y_no_los_de_indirectos(recibido):
    reporte = de_la_bolsa.reporte(recibido.obra, HOY)

    assert [(f.articulo.folio, f.pedido, f.recibido) for f in reporte.articulos] == [
        ("B-1", D("120.00"), D("120.00"))
    ]
    assert (reporte.bolsa.comprometido, reporte.recibido) == (D("120.00"), D("120.00"))


def test_el_costo_de_la_bolsa_de_la_obra_no_lleva_los_garrafones(recibido):
    reporte = costo.de_la_obra(recibido.obra, HOY, con_bolsa=True)

    # Con los garrafones serían $820.00. El cemento está en el almacén: aún no es costo.
    assert reporte.bolsa.real == D("120.00")
    # Control: los garrafones van a su renglón, una sola vez.
    assert reporte.indirectos.real == D("700.00")
    assert reporte.total.real == D("820.00")
    assert notas.INDIRECTOS in [r.nombre for r in reporte.renglones]


def test_la_semana_de_la_recepcion_lleva_los_garrafones_una_sola_vez(recibido):
    reporte = costo.por_semana(recibido.obra, HOY, con_bolsa=True)

    antes, semana = reporte.filas
    assert antes.real == 0
    # Los guantes de la bolsa y los garrafones de indirectos; dos veces serían $1,520.00.
    assert (semana.real, semana.real_acumulado) == (D("820.00"), D("820.00"))
