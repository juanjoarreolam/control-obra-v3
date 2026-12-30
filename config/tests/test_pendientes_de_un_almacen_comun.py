"""Los pendientes de ajustes, conteos (ticket #215) y traspasos (ticket #217) en un almacén que
surte a varias obras (spec #210): salen una vez por persona, por una obra donde le tocan, y su liga
le abre. El mundo: `almacen.tests.cumbres` (Raúl autoriza en las dos etapas; Rosa, solo en Etapa
2)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import traspasos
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


@pytest.mark.parametrize("a", ["uno", "dos"])
def test_el_traspaso_en_camino_sale_una_vez_y_en_la_casa_de_cada_obra_del_destino(m, a):
    cemento = m.fresnos.entra("MAT-CEM", "15", costo="190")
    en_las_dos = m.quien("beto", None, Accion.EDITAR_ALMACEN, en=[m.uno, m.dos])
    tomas = m.quien("tomas", m.dos, Accion.EDITAR_ALMACEN)
    fabian = m.quien("fabian", m.fresnos, Accion.EDITAR_ALMACEN)
    solo_ve = m.quien("vera", m.dos, Accion.VER_ALMACEN)
    traspaso = traspasos.enviar(
        fabian, m.fresnos.obra, getattr(m, a).obra, [traspasos.PorEnviar(cemento, D("8"))]
    )

    # La que guarda el traspaso es Etapa 1, diga lo que diga quien envía: las dos tienen historia.
    for quien, su_obra in ((en_las_dos, m.uno), (tomas, m.dos)):
        (pendiente,) = pendientes.de(quien)
        assert (pendiente.que, pendiente.titulo) == ("Traspaso por recibir", "De Los Fresnos")
        assert pendiente.obra == su_obra.obra
        assert pendientes.contar(quien) == 1
        assert m.sigue(quien, pendiente.url).context["obra"] == su_obra.obra
    for g in (m.uno, m.dos):
        (pendiente,) = pendientes.de_la_obra(en_las_dos, g.obra)
        assert pendiente.obra == g.obra
        assert m.sigue(en_las_dos, pendiente.url).context["obra"] == g.obra
    assert pendientes.de_la_obra(tomas, m.uno.obra) == []
    for quien in (fabian, solo_ve):
        assert pendientes.de(quien) == [] and pendientes.contar(quien) == 0

    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(tomas, traspaso, {renglon: D("8")})
    assert pendientes.de(en_las_dos) == pendientes.de(tomas) == []
