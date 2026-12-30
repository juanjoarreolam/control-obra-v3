"""Los pendientes de ajustes y conteos en un almacén que surte a varias obras (spec #210, ticket
#215): salen una vez por persona, por una obra donde le tocan, y su liga le abre. El mundo:
`almacen.tests.cumbres` (Raúl autoriza en las dos etapas; Rosa, solo en Etapa 2)."""

import pytest
from django.urls import reverse

from almacen.models import Ajuste
from almacen.tests.cumbres import Cumbres
from config import pendientes
from cuentas.acciones import Accion
from obras.tests.utiles import asignar

pytestmark = pytest.mark.django_db


@pytest.fixture
def m(client):
    return Cumbres(client)


def _suelto(m):
    m.solicita(m.ana, m.uno.insumo("MAT-CEM"), m.uno)
    return "Ajuste por autorizar"


def _conteo(m):
    m.contado_por_ana()
    return "Conteo por autorizar"


@pytest.mark.parametrize("espera", [_conteo, _suelto], ids=["conteo", "ajuste-suelto"])
def test_lo_que_espera_autorizacion_sale_una_vez_y_su_liga_abre(m, espera):
    que = espera(m)

    for quien, su_obra in ((m.raul, m.uno), (m.rosa, m.dos)):
        (pendiente,) = pendientes.de(quien)
        assert (pendiente.que, pendiente.obra) == (que, su_obra.obra)
        assert pendientes.contar(quien) == 1
        assert m.sigue(quien, pendiente.url).status_code == 200
    # Quien lo pidió no lo autoriza, tampoco con el permiso de la otra obra.
    m.le_dan(m.ana, m.dos, Accion.AUTORIZAR_AJUSTES)
    assert pendientes.de(m.ana) == [] and pendientes.contar(m.ana) == 0
    asignar(m.ana, "direccion", m.dos.obra)
    assert [p.que for p in pendientes.de(m.ana)] == [que]
    assert pendientes.contar(m.ana) == 1


@pytest.mark.parametrize("espera", [_conteo, _suelto], ids=["conteo", "ajuste-suelto"])
def test_sale_en_la_casa_de_cada_obra_donde_le_toca_y_por_ella(m, espera):
    que = espera(m)

    for g in (m.uno, m.dos):
        (pendiente,) = pendientes.de_la_obra(m.raul, g.obra)
        assert (pendiente.que, pendiente.obra) == (que, g.obra)
        pagina = m.sigue(m.raul, pendiente.url)
        assert pagina.status_code == 200
        assert pagina.context["obra"] == g.obra
    assert len(pendientes.de_la_obra(m.rosa, m.dos.obra)) == 1
    assert pendientes.de_la_obra(m.rosa, m.uno.obra) == []
    assert pendientes.de_la_obra(m.raul, m.fresnos.obra) == []


def test_el_conteo_en_captura_le_sale_a_quien_lo_abrio_por_la_obra_donde_aun_captura(m):
    conteo = m.abre_conteo(m.ana, m.uno)
    (pendiente,) = pendientes.de(m.ana)
    assert (pendiente.que, pendiente.obra) == ("Conteo en captura", m.uno.obra)
    assert pendientes.de_la_obra(m.ana, m.dos.obra) == []

    m.ana.asignaciones.all().delete()
    assert pendientes.de(m.ana) == []
    m.le_dan(m.ana, m.dos, Accion.SOLICITAR_AJUSTES)

    (pendiente,) = pendientes.de(m.ana)
    assert pendiente.obra == m.dos.obra
    por = f"?obra={m.dos.obra.pk}"
    assert pendiente.url == reverse("almacen:conteo", args=[conteo.pk]) + por
    assert m.sigue(m.ana, pendiente.url).status_code == 200


def test_el_ajuste_de_otro_almacen_no_le_sale(m):
    m.le_dan(m.ana, m.fresnos, Accion.SOLICITAR_AJUSTES)
    m.solicita(m.ana, m.fresnos.insumo("MAT-CEM"), m.fresnos, en_mas="1")

    assert Ajuste.objects.count() == 1
    assert pendientes.de(m.raul) == [] and pendientes.contar(m.raul) == 0
    m.le_dan(m.raul, m.fresnos, Accion.AUTORIZAR_AJUSTES)
    assert [p.obra for p in pendientes.de(m.raul)] == [m.fresnos.obra]
