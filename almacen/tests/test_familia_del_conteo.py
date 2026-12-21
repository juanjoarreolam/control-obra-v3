"""La pantalla del conteo y Existencias le preguntan a la familia de cada clase de conteo
(`almacen.acceso`): el inventario inicial es de `INVENTARIO_INICIAL` (lo ve quien abre el almacén
o los ajustes, lo captura quien edita el almacén) y el conteo físico, de `AJUSTES` (lo captura
quien solicita ajustes).

La pareja abre las dos clases y edita una distinta: `solicita` solicita ajustes y solo ve el
almacén; `edita` edita el almacén y solo ve los ajustes. Cada uno es el control del otro."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import acceso, conteos
from almacen.models import Conteo
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def arboleda(admin):
    return crear_obra()


@pytest.fixture
def real(admin):
    return crear_obra("Real del Valle")


@pytest.fixture
def almacenista(arboleda, real):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    asignar(usuario, "almacenista", real)
    return usuario


@pytest.fixture
def solicita(admin):
    usuario = crear_usuario("solicita")
    return con_rol(admin, usuario, None, Accion.SOLICITAR_AJUSTES, Accion.VER_ALMACEN)


@pytest.fixture
def edita(admin):
    usuario = crear_usuario("edita")
    return con_rol(admin, usuario, None, Accion.EDITAR_ALMACEN, Accion.VER_AJUSTES)


@pytest.fixture
def inicial(arboleda, almacenista):
    """El inventario inicial de Arboleda, con 50 de cemento y 20 de arena registrados."""
    _con_existencia(arboleda, almacenista, "50")
    _con_existencia(arboleda, almacenista, "20", clave="MAT-ARE")
    return conteos.crear_inventario_inicial(almacenista, arboleda)


@pytest.fixture
def fisico(real, almacenista):
    """Un conteo físico de Real del Valle, con 30 de cemento y 12 de arena registrados."""
    _con_existencia(real, almacenista, "30")
    _con_existencia(real, almacenista, "12", clave="MAT-ARE")
    return conteos.crear(almacenista, real, todos=True)


def test_la_familia_de_cada_clase(inicial, fisico):
    assert acceso.del_conteo(inicial) is acceso.INVENTARIO_INICIAL
    assert acceso.del_conteo(fisico) is acceso.AJUSTES


def test_cada_uno_captura_solo_la_clase_de_su_familia_y_ve_la_otra(
    client, solicita, edita, inicial, fisico
):
    # Quién captura qué: la clase de la familia que edita.
    for usuario, captura, solo_ve in ((edita, inicial, fisico), (solicita, fisico, inicial)):
        client.force_login(usuario)

        suya = client.get(reverse("almacen:conteo", args=[captura.pk]))
        otra = client.get(reverse("almacen:conteo", args=[solo_ve.pk]))

        assert suya.status_code == 200 and otra.status_code == 200
        cemento, arena = captura.renglones.order_by("-insumo__clave")
        captura_html = elemento(suya.content.decode(), "[data-captura-del-conteo]")
        assert f'name="c-{cemento.pk}"' in captura_html
        assert f'name="c-{arena.pk}"' in captura_html
        assert "data-captura" not in otra.content.decode()

        guardado = client.post(
            reverse("almacen:conteo", args=[captura.pk]),
            {f"c-{cemento.pk}": "7", f"c-{arena.pk}": "4"},
        )
        ajenos = list(solo_ve.renglones.all())
        rechazado = client.post(
            reverse("almacen:conteo", args=[solo_ve.pk]), {f"c-{r.pk}": "9" for r in ajenos}
        )

        assert guardado.status_code == 302
        contado = dict(captura.renglones.values_list("pk", "contado"))
        assert contado == {cemento.pk: D("7"), arena.pk: D("4")}
        assert rechazado.status_code == 403
        assert set(solo_ve.renglones.values_list("contado", flat=True)) == {None}
        # Lo guardado lo deja en blanco para el siguiente de la pareja.
        for renglon in (cemento, arena):
            conteos.contar(renglon.conteo.creado_por, renglon, None)


def test_cada_clase_regresa_a_la_pantalla_de_su_familia(client, edita, inicial, fisico):
    client.force_login(edita)

    del_inicial = client.get(reverse("almacen:conteo", args=[inicial.pk])).content.decode()
    del_fisico = client.get(reverse("almacen:conteo", args=[fisico.pk])).content.decode()

    existencias = reverse("almacen:existencias", args=[inicial.obra_id])
    ajustes = reverse("almacen:ajustes", args=[fisico.obra_id])
    assert f'href="{existencias}"' in elemento(del_inicial, "[data-volver]")
    assert ">Existencias<" in elemento(del_inicial, "[data-volver]")
    assert f'href="{ajustes}"' in elemento(del_fisico, "[data-volver]")
    assert ">Ajustes<" in elemento(del_fisico, "[data-volver]")


def test_existencias_ofrece_abrir_el_inventario_inicial_solo_a_quien_edita_el_almacen(
    client, arboleda, almacenista, solicita, edita
):
    cemento = _con_existencia(arboleda, almacenista, "50")
    existencias = reverse("almacen:existencias", args=[arboleda.pk])
    abrir = reverse("almacen:inventario_inicial", args=[arboleda.pk])

    client.force_login(solicita)
    solo_ve = client.get(existencias).content.decode()
    rechazado = client.post(abrir)
    client.force_login(edita)
    lo_edita = client.get(existencias).content.decode()

    # Control: quien solo ve el almacén ve la misma existencia.
    assert "MAT-CEM" in elemento(solo_ve, f"#insumo-{cemento.pk}")
    assert "data-abrir-inventario" not in solo_ve and abrir not in solo_ve
    assert rechazado.status_code == 403
    assert conteos.inventario_inicial(arboleda) is None
    assert f'action="{abrir}"' in elemento(lo_edita, "[data-abrir-inventario]")
    assert client.post(abrir).status_code == 302
    assert conteos.inventario_inicial(arboleda) is not None


def test_quien_solo_ve_los_ajustes_abre_el_inventario_inicial_sin_capturarlo(
    client, admin, inicial
):
    ve_ajustes = con_rol(admin, crear_usuario("ve_ajustes"), None, Accion.VER_AJUSTES)
    cemento = inicial.renglones.get(insumo__clave="MAT-CEM")
    client.force_login(ve_ajustes)

    respuesta = client.get(reverse("almacen:conteo", args=[inicial.pk]))

    assert respuesta.status_code == 200
    pagina = respuesta.content.decode()
    assert "MAT-CEM" in elemento(pagina, f"#insumo-{cemento.insumo_id}")
    assert "data-captura" not in pagina


@pytest.fixture
def pareja(request, solicita, edita, inicial, fisico):
    """(usuario, el conteo de la clase que edita, el de la que solo ve)."""
    if request.param == "edita":
        return edita, inicial, fisico
    return solicita, fisico, inicial


@pytest.mark.parametrize("pareja", ["edita", "solicita"], indirect=True)
def test_cada_uno_agrega_insumos_solo_a_la_clase_de_su_familia(client, pareja):
    usuario, suya, ajena = pareja
    nuevos = {c: _insumo(c.obra, "MAT-VAR") for c in (suya, ajena)}
    client.force_login(usuario)

    rechazado = client.post(
        reverse("almacen:agregar_al_conteo", args=[ajena.pk]), {"insumo": nuevos[ajena].pk}
    )
    agregado = client.post(
        reverse("almacen:agregar_al_conteo", args=[suya.pk]), {"insumo": nuevos[suya].pk}
    )

    assert rechazado.status_code == 403
    assert not ajena.renglones.filter(insumo=nuevos[ajena]).exists()
    assert agregado.status_code == 302
    assert suya.renglones.filter(insumo=nuevos[suya]).exists()


@pytest.mark.parametrize("pareja", ["edita", "solicita"], indirect=True)
def test_cada_uno_descarta_solo_la_clase_de_su_familia(client, pareja):
    usuario, suya, ajena = pareja
    client.force_login(usuario)

    rechazado = client.post(reverse("almacen:descartar_conteo", args=[ajena.pk]))
    descartado = client.post(reverse("almacen:descartar_conteo", args=[suya.pk]))

    assert rechazado.status_code == 403
    assert Conteo.objects.filter(pk=ajena.pk).exists()
    assert descartado.status_code == 302
    assert not Conteo.objects.filter(pk=suya.pk).exists()
