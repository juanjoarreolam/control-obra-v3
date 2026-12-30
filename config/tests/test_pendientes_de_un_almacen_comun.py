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
from obras.tests.utiles import asignar, con_rol, crear_obra
from tests.almacen_compartido import comparten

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


def _conteo_en_los_fresnos(m):
    m.fresnos.entra("MAT-CEM", "15", costo="190")
    m.cuenta(m.ana, m.abre_conteo(m.ana, m.fresnos), MAT_CEM="14")


def _suelto_en_los_fresnos(m):
    m.solicita(m.ana, m.fresnos.insumo("MAT-CEM"), m.fresnos, en_mas="1")


@pytest.mark.parametrize(
    "en_cumbres, en_los_fresnos",
    [(_conteo, _conteo_en_los_fresnos), (_suelto, _suelto_en_los_fresnos)],
    ids=["conteo", "ajuste-suelto"],
)
def test_lo_suyo_le_sale_solo_en_el_almacen_donde_es_direccion(m, en_cumbres, en_los_fresnos):
    m.le_dan(m.ana, m.uno, Accion.AUTORIZAR_AJUSTES)
    m.le_dan(m.ana, m.fresnos, Accion.SOLICITAR_AJUSTES, Accion.AUTORIZAR_AJUSTES)
    que = en_cumbres(m)
    en_los_fresnos(m)
    assert pendientes.de(m.ana) == [] and pendientes.contar(m.ana) == 0

    asignar(m.ana, "direccion", m.fresnos.obra)

    assert [(p.que, p.obra) for p in pendientes.de(m.ana)] == [(que, m.fresnos.obra)]
    assert pendientes.contar(m.ana) == 1


@pytest.mark.parametrize("espera", [_conteo, _suelto], ids=["conteo", "ajuste-suelto"])
def test_sale_por_la_obra_del_registro_y_si_ahi_no_puede_por_la_primera_por_nombre(m, espera):
    """Cumbres surte también a Cumbres Anexo: la última que se dio de alta y la primera por
    nombre."""
    anexo = crear_obra("Cumbres Anexo")
    comparten(anexo, con=m.uno.obra)
    for quien in (m.raul, m.rosa):
        con_rol(m.admin, quien, anexo, Accion.AUTORIZAR_AJUSTES)
    que = espera(m)  # desde Etapa 1

    for quien, su_obra in ((m.raul, m.uno.obra), (m.rosa, anexo)):
        (pendiente,) = pendientes.de(quien)
        assert (pendiente.que, pendiente.obra) == (que, su_obra)
        assert m.sigue(quien, pendiente.url).context["obra"] == su_obra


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


def test_el_traspaso_que_sale_de_cumbres_dice_el_almacen_y_no_la_obra(m):
    fabian = m.quien("fabian", m.fresnos, Accion.EDITAR_ALMACEN)
    cemento = m.uno.insumo("MAT-CEM")

    traspasos.enviar(
        m.uno.almacenista, m.uno.obra, m.fresnos.obra, [traspasos.PorEnviar(cemento, D("8"))]
    )

    (pendiente,) = pendientes.de(fabian)
    assert (pendiente.que, pendiente.titulo) == ("Traspaso por recibir", "De Cumbres")
    assert pendiente.obra == m.fresnos.obra
