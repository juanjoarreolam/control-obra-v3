"""El RFC del proveedor (opcional: sin él es que no factura) y el de la empresa (obligatorio): con
ellos se reconoce al emisor y al receptor de cada factura."""

import html

import pytest
from django.urls import reverse

from compras import empresas, proveedores
from compras.models import Empresa, Proveedor
from compras.tests.utiles import arboleda
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def compras():
    return crear_usuario("compras")


@pytest.fixture
def g():
    return arboleda()


# Proveedores.


def test_el_rfc_del_proveedor_se_guarda_en_mayusculas_y_sin_espacios(compras):
    cemex = proveedores.dar_de_alta(compras, "Cemex", rfc=" cem 880726 ue5 ")
    perez = proveedores.dar_de_alta(compras, "Juan Pérez Soto", rfc="pesj800101ab1")

    cemex.refresh_from_db()
    perez.refresh_from_db()
    assert (cemex.rfc, perez.rfc) == ("CEM880726UE5", "PESJ800101AB1")


@pytest.mark.parametrize(
    "mal_formado",
    [
        "ABC123",  # corto
        "CEM880726UE",  # 11
        "CEMEX880726UE5",  # 14: cinco letras
        "CEM880726UE5X",  # 13, con la forma de uno de 12 al inicio
        "PESJ800101AB1Z",  # 14, con la forma de uno de 13 al inicio
        "CE1880726UE5",  # un dígito entre las letras
        "CEM88O726UE5",  # una letra O en la fecha
        "CEM-880726-UE5",  # con guiones
    ],
)
def test_un_rfc_del_proveedor_sin_la_forma_del_sat_se_rechaza(compras, mal_formado):
    with pytest.raises(proveedores.ProveedorRechazado, match="forma del SAT") as error:
        proveedores.dar_de_alta(compras, "Cemex", rfc=mal_formado)

    assert error.value.campo == "rfc"
    assert not proveedores.todos().exists()


def test_dos_proveedores_no_comparten_rfc_y_sin_rfc_si_conviven(compras):
    cemex = proveedores.dar_de_alta(compras, "Cemex", rfc="CEM880726UE5")
    clavo = proveedores.dar_de_alta(compras, "Ferretería El Clavo")
    aceros = proveedores.dar_de_alta(compras, "Aceros del Norte", rfc="  ")

    with pytest.raises(proveedores.ProveedorRechazado, match="ya es del proveedor «Cemex»"):
        proveedores.dar_de_alta(compras, "Cementos Mexicanos", rfc="cem880726ue5")
    with pytest.raises(proveedores.ProveedorRechazado, match="ya es del proveedor «Cemex»"):
        proveedores.cambiar(compras, clavo, clavo.nombre, rfc="CEM 880726 UE5")

    assert list(proveedores.todos()) == [aceros, cemex, clavo]
    assert [p.rfc for p in proveedores.todos()] == ["", "CEM880726UE5", ""]


def test_se_le_pone_cambia_o_quita_el_rfc_a_un_proveedor(compras):
    clavo = proveedores.dar_de_alta(compras, "Ferretería El Clavo")
    cemex = proveedores.dar_de_alta(compras, "Cemex", rfc="CEM880726UE5")

    proveedores.cambiar(compras, clavo, "Ferretería El Clavo", rfc="fec 010203 ab9")
    proveedores.cambiar(compras, cemex, "Cemex", rfc="CEM880726UE5")  # el suyo: se queda
    clavo.refresh_from_db()
    cemex.refresh_from_db()
    assert (clavo.rfc, cemex.rfc) == ("FEC010203AB9", "CEM880726UE5")

    proveedores.cambiar(compras, cemex, "Cemex", rfc="")
    cemex.refresh_from_db()
    assert cemex.rfc == ""


def test_un_cambio_rechazado_no_toca_al_proveedor(compras):
    clavo = proveedores.dar_de_alta(compras, "Ferreteria El Clavo", rfc="FEC010203AB9")

    with pytest.raises(proveedores.ProveedorRechazado):
        proveedores.cambiar(compras, clavo, "Ferretería El Clavo", rfc="ABC123")

    assert (clavo.nombre, clavo.rfc) == ("Ferreteria El Clavo", "FEC010203AB9")
    clavo.refresh_from_db()
    assert (clavo.nombre, clavo.rfc) == ("Ferreteria El Clavo", "FEC010203AB9")


# Pantallas del proveedor.


def test_compras_captura_el_rfc_en_el_alta_y_al_editar_y_su_pagina_lo_muestra(client, g):
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:proveedores"), {"nombre": "Cemex", "correo": "", "rfc": "cem880726ue5"}
    )
    assert respuesta.status_code == 302
    cemex = Proveedor.objects.get()
    url = reverse("compras:proveedor", args=[cemex.pk])
    assert "CEM880726UE5" in elemento(client.get(url).text, "[data-rfc]")

    respuesta = client.post(url, {"nombre": "Cemex", "correo": "", "rfc": "CEM 880726 UE6"})
    assert respuesta.status_code == 302
    pagina = client.get(url).text
    assert "CEM880726UE6" in elemento(pagina, "[data-rfc]")
    assert "CEM880726UE5" not in pagina

    respuesta = client.post(url, {"nombre": "Cemex", "correo": "", "rfc": ""})
    assert respuesta.status_code == 302
    cemex.refresh_from_db()
    assert cemex.rfc == ""
    assert "Sin RFC" in elemento(client.get(url).text, "[data-rfc]")


def test_un_rfc_mal_formado_se_rechaza_con_mensaje_y_no_cambia_al_proveedor(client, g):
    clavo = proveedores.dar_de_alta(g.compras, "Ferreteria El Clavo", rfc="FEC010203AB9")
    client.force_login(g.compras)
    url = reverse("compras:proveedor", args=[clavo.pk])

    respuesta = client.post(
        url, {"nombre": "Ferretería El Clavo", "correo": "clavo@correo.mx", "rfc": "ABC123"}
    )
    alta = client.post(reverse("compras:proveedores"), {"nombre": "Holcim", "rfc": "ABC123"})

    assert respuesta.status_code == 200
    assert "forma del SAT" in elemento(respuesta.text, "#id_rfc_error")
    assert "FEC010203AB9" in elemento(respuesta.text, "[data-rfc]")
    clavo.refresh_from_db()
    assert (clavo.nombre, clavo.correo, clavo.rfc) == ("Ferreteria El Clavo", "", "FEC010203AB9")
    assert alta.status_code == 200
    assert "forma del SAT" in elemento(alta.text, "#id_rfc_error")
    assert list(Proveedor.objects.values_list("nombre", flat=True)) == ["Ferreteria El Clavo"]


def test_el_rfc_de_otro_proveedor_se_rechaza_nombrandolo(client, g):
    proveedores.dar_de_alta(g.compras, "Cemex", rfc="CEM880726UE5")
    clavo = proveedores.dar_de_alta(g.compras, "Ferretería El Clavo")
    client.force_login(g.compras)

    alta = client.post(reverse("compras:proveedores"), {"nombre": "Holcim", "rfc": "CEM880726UE5"})
    cambio = client.post(
        reverse("compras:proveedor", args=[clavo.pk]),
        {"nombre": "Ferretería El Clavo", "rfc": "CEM880726UE5"},
    )

    for respuesta in (alta, cambio):
        assert respuesta.status_code == 200
        assert "ya es del proveedor «Cemex»" in html.unescape(
            elemento(respuesta.text, "#id_rfc_error")
        )
    clavo.refresh_from_db()
    assert clavo.rfc == ""
    assert Proveedor.objects.count() == 2


# Empresas.


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="caa 010101 ab1")


def test_la_empresa_se_da_de_alta_con_su_rfc_en_mayusculas_y_sin_espacios(robledo):
    robledo.refresh_from_db()
    assert robledo.rfc == "CAA010101AB1"


@pytest.mark.parametrize(
    "rfc, mensaje",
    [
        ("", "Escribe el RFC"),
        ("   ", "Escribe el RFC"),
        ("ABC123", "forma del SAT"),
        ("caa010101ab1", "ya es de la empresa «Constructora Robledo»"),
    ],
)
def test_una_empresa_no_se_da_de_alta_sin_rfc_ni_con_el_de_otra(admin, robledo, rfc, mensaje):
    with pytest.raises(empresas.EmpresaRechazada, match=mensaje):
        empresas.dar_de_alta(admin, "Inmobiliaria Zafiro", clave="CIMA", rfc=rfc)

    assert list(empresas.todas()) == [robledo]


@pytest.mark.parametrize(
    "rfc, mensaje",
    [
        ("", "Escribe el RFC"),
        ("ABC123", "forma del SAT"),
        ("CAA010101AB1", "ya es de la empresa «Constructora Robledo»"),
    ],
)
def test_una_empresa_no_se_cambia_sin_rfc_ni_con_el_de_otra(admin, robledo, rfc, mensaje):
    cima = empresas.dar_de_alta(admin, "Inmobiliaria Zafiro", clave="CIMA", rfc="IZA180101AB1")

    with pytest.raises(empresas.EmpresaRechazada, match=mensaje):
        empresas.cambiar(admin, cima, "Inmobiliaria Zafiro SA de CV", clave="CIMA", rfc=rfc)

    cima.refresh_from_db()
    assert (cima.nombre, cima.rfc) == ("Inmobiliaria Zafiro", "IZA180101AB1")


def test_la_empresa_se_cambia_con_un_rfc_propio_y_queda_en_el_historial(admin, robledo):
    cima = empresas.dar_de_alta(admin, "Inmobiliaria Zafiro", clave="CIMA", rfc="IZA180101AB1")

    empresas.cambiar(admin, cima, "Inmobiliaria Zafiro", clave="CIMA", rfc="IZA180101AB1")
    empresas.cambiar(admin, cima, "Inmobiliaria Zafiro", clave="CIMA", rfc="iza 180101 ab2")

    cima.refresh_from_db()
    assert cima.rfc == "IZA180101AB2"
    assert list(
        Cambio.objects.filter(descripcion__contains="CIMA")
        .order_by("pk")
        .values_list("quien", "descripcion")
    ) == [
        (admin.pk, "Dio de alta la empresa «Inmobiliaria Zafiro» (CIMA)."),
        # Guardarla igual no deja renglón.
        (
            admin.pk,
            "Cambió la empresa «Inmobiliaria Zafiro» (CIMA): RFC IZA180101AB1 → IZA180101AB2.",
        ),
    ]


# Pantallas de la empresa.


def _datos_de_empresa(nombre, clave, rfc):
    return {"nombre": nombre, "clave": clave, "rfc": rfc, "domicilio": ""}


def test_el_administrador_no_da_de_alta_una_empresa_sin_rfc_ni_con_el_de_otra(
    client, admin, robledo
):
    client.force_login(admin)
    url = reverse("compras:empresas")

    sin_rfc = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro", "CIMA", ""))
    ajeno = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro", "CIMA", "CAA010101AB1"))
    assert sin_rfc.status_code == ajeno.status_code == 200
    assert elemento(sin_rfc.text, "#id_rfc_error")
    assert "ya es de la empresa «Constructora Robledo»" in html.unescape(
        elemento(ajeno.text, "#id_rfc_error")
    )
    assert list(Empresa.objects.all()) == [robledo]

    propio = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro", "CIMA", "iza180101ab1"))
    assert propio.status_code == 302
    assert Empresa.objects.get(clave="CIMA").rfc == "IZA180101AB1"


def test_el_administrador_no_le_quita_el_rfc_a_una_empresa_ni_le_pone_el_de_otra(
    client, admin, robledo
):
    cima = empresas.dar_de_alta(admin, "Inmobiliaria Zafiro", clave="CIMA", rfc="IZA180101AB1")
    client.force_login(admin)
    url = reverse("compras:empresa", args=[cima.pk])

    sin_rfc = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro SA", "CIMA", ""))
    ajeno = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro SA", "CIMA", "CAA010101AB1"))
    assert sin_rfc.status_code == ajeno.status_code == 200
    assert elemento(sin_rfc.text, "#id_rfc_error")
    assert "ya es de la empresa «Constructora Robledo»" in html.unescape(
        elemento(ajeno.text, "#id_rfc_error")
    )
    cima.refresh_from_db()
    assert (cima.nombre, cima.rfc) == ("Inmobiliaria Zafiro", "IZA180101AB1")

    propio = client.post(url, _datos_de_empresa("Inmobiliaria Zafiro SA", "CIMA", "IZA180101AB1"))
    assert propio.status_code == 302
    cima.refresh_from_db()
    assert (cima.nombre, cima.rfc) == ("Inmobiliaria Zafiro SA", "IZA180101AB1")
