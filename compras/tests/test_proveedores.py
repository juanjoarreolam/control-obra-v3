"""Proveedores: compras los da de alta; no entran a la app y su correo es opcional."""

import pytest

from compras import proveedores
from cuentas.models import Cambio
from obras.tests.utiles import crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def compras():
    return crear_usuario("compras")


def test_compras_da_de_alta_un_proveedor_con_o_sin_correo(compras):
    cemex = proveedores.dar_de_alta(compras, "  Materiales  Cemex ", correo="ventas@cemex.mx")
    ferreteria = proveedores.dar_de_alta(compras, "Ferretería El Clavo")

    assert (cemex.nombre, cemex.correo, cemex.dado_de_alta_por) == (
        "Materiales Cemex",
        "ventas@cemex.mx",
        compras,
    )
    assert ferreteria.correo == ""
    assert list(proveedores.todos()) == [ferreteria, cemex]


def test_no_hay_dos_proveedores_con_el_mismo_nombre(compras):
    proveedores.dar_de_alta(compras, "Ferretería El Clavo")

    with pytest.raises(proveedores.ProveedorRechazado, match="ya existe"):
        proveedores.dar_de_alta(compras, "FERRETERÍA  el clavo")
    with pytest.raises(proveedores.ProveedorRechazado, match="nombre"):
        proveedores.dar_de_alta(compras, "   ")


def test_se_corrige_el_nombre_y_el_correo_de_un_proveedor(compras):
    clavo = proveedores.dar_de_alta(compras, "Ferreteria El Clavo")
    proveedores.dar_de_alta(compras, "Aceros del Norte")

    proveedores.cambiar(compras, clavo, "Ferretería El Clavo", correo="clavo@correo.mx")

    clavo.refresh_from_db()
    assert (clavo.nombre, clavo.correo) == ("Ferretería El Clavo", "clavo@correo.mx")
    with pytest.raises(proveedores.ProveedorRechazado, match="ya existe"):
        proveedores.cambiar(compras, clavo, "aceros del norte")


def test_cada_edicion_de_un_proveedor_queda_en_el_historial_y_una_rechazada_no(compras):
    clavo = proveedores.dar_de_alta(compras, "Ferreteria El Clavo")
    aceros = proveedores.dar_de_alta(compras, "Aceros del Norte")
    administrador = crear_usuario("administrador")

    proveedores.cambiar(compras, clavo, "Ferretería El Clavo", correo="clavo@correo.mx")
    proveedores.cambiar(administrador, aceros, "Aceros del Norte", rfc="and 850101 ab3")
    with pytest.raises(proveedores.ProveedorRechazado, match="ya existe"):
        proveedores.cambiar(compras, aceros, "ferretería el clavo")

    assert [
        (c.quien, c.descripcion)
        for c in Cambio.objects.filter(descripcion__contains="proveedor").order_by("pk")
    ] == [
        (
            compras,
            "Cambió el proveedor «Ferreteria El Clavo»: nombre Ferreteria El Clavo → "
            "Ferretería El Clavo; correo vacío → clavo@correo.mx.",
        ),
        (
            administrador,
            "Cambió el proveedor «Aceros del Norte»: RFC vacío → AND850101AB3.",
        ),
    ]
    aceros.refresh_from_db()
    assert (aceros.nombre, aceros.correo, aceros.rfc) == ("Aceros del Norte", "", "AND850101AB3")


def test_el_historial_dice_lo_que_el_proveedor_tenia_en_la_base_y_no_lo_que_traia_la_pantalla(
    compras,
):
    clavo = proveedores.dar_de_alta(
        compras, "El Clavo", correo="uno@clavo.test", rfc="FCL850101AB3"
    )
    vieja = proveedores.buscar("El Clavo")
    proveedores.cambiar(compras, clavo, "El Clavo", correo="dos@clavo.test", rfc="FCL850101AB3")

    proveedores.cambiar(compras, vieja, "El Clavo", correo="tres@clavo.test", rfc="FCL850101XY9")

    ultimo = Cambio.objects.latest("pk")
    assert ultimo.descripcion == (
        "Cambió el proveedor «El Clavo» (RFC FCL850101AB3): correo dos@clavo.test → "
        "tres@clavo.test; RFC FCL850101AB3 → FCL850101XY9."
    )
    assert ultimo.detalle == {
        "proveedor": clavo.pk,
        "antes": {"correo": "dos@clavo.test", "rfc": "FCL850101AB3"},
        "despues": {"correo": "tres@clavo.test", "rfc": "FCL850101XY9"},
    }


def test_guardar_un_proveedor_sin_cambiar_nada_no_deja_renglon(compras):
    clavo = proveedores.dar_de_alta(compras, "El Clavo", correo="uno@clavo.test")

    proveedores.cambiar(compras, clavo, " El  Clavo ", correo="uno@clavo.test ")
    assert not Cambio.objects.exists()

    proveedores.cambiar(compras, clavo, "El Clavo")  # control: quitarle el correo sí
    assert Cambio.objects.get().descripcion.endswith("correo uno@clavo.test → vacío.")


def test_buscar_por_nombre_o_darlo_de_alta_para_las_compras_previas(compras):
    clavo = proveedores.dar_de_alta(compras, "Ferretería El Clavo")

    assert proveedores.buscar(" ferretería el  CLAVO ") == clavo
    assert proveedores.buscar("Aceros del Norte") is None
    assert proveedores.obtener_o_dar_de_alta(compras, "FERRETERÍA EL CLAVO") == clavo
    aceros = proveedores.obtener_o_dar_de_alta(compras, "Aceros del Norte")
    assert proveedores.buscar("aceros del norte") == aceros
