"""El historial de cambios de los ajustes y los conteos de un almacén que surte a varias obras (spec
#210): mueven la existencia de todas, así que el renglón las nombra a todas. Los de un almacén de
una sola obra, en `test_ajustes.py` y `test_conteos.py`.

El mundo (`almacen.tests.cumbres`): «Cumbres» surte a Etapa 1 y Etapa 2, y «Los Fresnos», a otra.
Ana solicita en Etapa 1 y Raúl autoriza en las dos."""

from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos
from almacen.tests.cumbres import Cumbres
from cuentas.acciones import Accion
from cuentas.models import Cambio

pytestmark = pytest.mark.django_db

LAS_DOS = "Cumbres Etapa 1 y Cumbres Etapa 2"


@pytest.fixture
def m(client):
    return Cumbres(client)


def _solicitado(m, g):
    return ajustes.solicitar(
        m.ana, g.insumo("MAT-CEM"), D("2"), en_mas=False, motivo="merma", obra=g.obra
    )


def _ultimo(quien) -> Cambio:
    return Cambio.objects.filter(quien=quien).latest("pk")


def test_el_ajuste_autorizado_o_rechazado_nombra_a_todas_las_obras_del_almacen(m):
    las_dos = [m.uno.obra.pk, m.dos.obra.pk]

    ajuste = _solicitado(m, m.uno)
    ajustes.autorizar(m.raul, ajuste)

    cambio = _ultimo(m.raul)
    assert cambio.descripcion == f"Autorizó el {ajuste} en {LAS_DOS} (merma)."
    assert (cambio.detalle["obra"], cambio.detalle["obras"]) == (m.uno.obra.pk, las_dos)

    ajuste = _solicitado(m, m.uno)
    ajustes.rechazar(m.raul, ajuste, "Se volvió a contar")

    cambio = _ultimo(m.raul)
    assert cambio.descripcion == f"Rechazó el {ajuste} en {LAS_DOS}: Se volvió a contar"
    assert cambio.detalle == {"ajuste": ajuste.pk, "obra": m.uno.obra.pk, "obras": las_dos}


def test_el_conteo_autorizado_o_rechazado_nombra_a_todas_las_obras_del_almacen(m):
    las_dos = [m.uno.obra.pk, m.dos.obra.pk]

    conteo = m.contado_por_ana()
    conteos.rechazar(m.raul, conteo, "Faltó la arena")

    cambio = _ultimo(m.raul)
    assert cambio.descripcion == f"Rechazó el {conteo} de {LAS_DOS}: Faltó la arena"
    assert cambio.detalle == {"conteo": conteo.pk, "obra": m.uno.obra.pk, "obras": las_dos}

    conteo = m.contado_por_ana()
    conteos.autorizar(m.raul, conteo)

    cambio = _ultimo(m.raul)
    assert cambio.descripcion == f"Autorizó el {conteo} de {LAS_DOS} (1 diferencia)."
    assert (cambio.detalle["obra"], cambio.detalle["obras"]) == (m.uno.obra.pk, las_dos)


def test_el_de_un_almacen_de_una_sola_obra_la_nombra_solo_a_ella(m):
    m.fresnos.entra("MAT-CEM", "15", costo="190")
    m.le_dan(m.raul, m.fresnos, Accion.AUTORIZAR_AJUSTES)
    ajuste = _solicitado(m, m.fresnos)

    ajustes.rechazar(m.raul, ajuste, "No es merma")

    cambio = _ultimo(m.raul)
    assert cambio.descripcion == f"Rechazó el {ajuste} en Los Fresnos: No es merma"
    assert cambio.detalle == {"ajuste": ajuste.pk, "obra": m.fresnos.obra.pk}
