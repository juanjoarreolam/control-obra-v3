"""Los emisores sin registrar, al pie de la bandeja de facturas: las facturas guardadas de
emisores que no son proveedores, por RFC, con «Registrar como proveedor». Solo los ve el
administrador (`Accion.SUBIR_FACTURAS`), que registra el emisor desde ahí aunque no edite pedidos
en ninguna obra.

Los XML son los inventados de `compras.tests.cfdis`: el ingreso (importe con IVA 9,955.24, del
31 de octubre) y la sustitución (14,442.00, del 6 de noviembre), con el RFC y el nombre del
emisor cambiados.
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from compras import empresas, facturas, proveedores
from compras.models import Proveedor
from compras.tests.cfdis import EMISOR, xml
from compras.tests.test_pantallas_de_facturas import principales
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

BANDEJA = "compras:facturas"
OTRA_EMPRESA = "CAA010101AB1"
GASOLINERA = "GAS850101AB3"
TELEFONIA = "TEL840315KT6"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def compras(admin, obra):
    """Edita pedidos y ve costos en una obra: abre la bandeja, pero no es administrador."""
    return con_rol(admin, crear_usuario("compras"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def demo(admin, obra, archivos_en_memoria):
    """Constructora Obra Demo y Constructora Robledo, con las facturas de María Rosales (proveedor
    registrado y validado, con un pedido emitido en la obra de compras) y de dos emisores sin
    registrar: la gasolinera, con tres facturas (una en
    dólares, otra a Robledo) y un egreso, y la telefonía, con una."""
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc="COD150311QX2")
    empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc=OTRA_EMPRESA)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=obra)
    _subir(
        admin,
        xml("ingreso"),
        xml(
            "ingreso",
            uuid="11111111-1111-4111-8111-111111111111",
            emisor=GASOLINERA,
            cambios={'Nombre="MARIA ROSALES GOMEZ"': 'Nombre="GASOLINERA LIBRAMIENTO"'},
        ),
        xml(
            "sustitucion",
            uuid="22222222-2222-4222-8222-222222222222",
            emisor=GASOLINERA,
            receptor=OTRA_EMPRESA,
            cambios={
                'Nombre="ACEROS Y MATERIALES DEL ARBOLEDA"': 'Nombre="GASOLINERA DEL LIBRAMIENTO"'
            },
        ),
        xml(
            "ingreso",
            uuid="33333333-3333-4333-8333-333333333333",
            emisor=GASOLINERA,
            cambios={
                'Nombre="MARIA ROSALES GOMEZ"': 'Nombre="GASOLINERA LIBRAMIENTO"',
                'Folio="1532"': 'Folio="1700"',
                'Moneda="MXN"': 'Moneda="USD" TipoCambio="18.25"',
            },
        ),
        xml("egreso", uuid="44444444-4444-4444-8444-444444444444", emisor=GASOLINERA),
        xml(
            "sustitucion",
            uuid="55555555-5555-4555-8555-555555555555",
            emisor=TELEFONIA,
            cambios={'Nombre="ACEROS Y MATERIALES DEL ARBOLEDA"': 'Nombre="TELEFONIA DEL CENTRO"'},
        ),
    )
    return demo


def _subir(quien, *contenidos: bytes) -> None:
    resultados = facturas.subir(quien, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    guardadas = {facturas.QuePaso.NUEVA, facturas.QuePaso.SIN_MOSTRAR}
    assert {r.que_paso for r in resultados} <= guardadas, resultados


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _emisores(html: str) -> list[str]:
    """El texto de cada renglón de los emisores sin registrar, en su orden."""
    return [_texto(e) for e in elementos(elemento(html, "[data-sin-registrar]"), "[data-emisor]")]


def test_el_administrador_ve_al_pie_los_emisores_sin_registrar_por_rfc_y_compras_no(
    client, admin, compras, demo
):
    client.force_login(admin)
    html = client.get(reverse(BANDEJA), {"empresa": demo.pk}).text

    # La gasolinera: tres facturas de dos empresas (el egreso no cuenta), con el nombre de la
    # más reciente y el importe con IVA por moneda.
    assert _emisores(html) == [
        "GASOLINERA DEL LIBRAMIENTO GAS850101AB3 3 $24,397.24 $9,955.24 USD "
        "Registrar como proveedor",
        "TELEFONIA DEL CENTRO TEL840315KT6 1 $14,442.00 Registrar como proveedor",
    ]
    # María Rosales es proveedor: sus facturas están en la bandeja, no al pie.
    assert EMISOR not in elemento(html, "[data-sin-registrar]")
    assert len(elementos(elemento(html, "[data-lista]"), "[data-factura]")) == 1
    # Sale en cualquier empresa y pestaña.
    html = client.get(reverse(BANDEJA), {"pestana": "egresos_y_pagos"}).text
    assert len(_emisores(html)) == 2

    # Compras abre la bandeja (control) sin ver la sección.
    client.force_login(compras)
    html = client.get(reverse(BANDEJA), {"empresa": demo.pk}).text
    assert len(elementos(elemento(html, "[data-lista]"), "[data-factura]")) == 1
    assert "data-sin-registrar" not in html
    assert GASOLINERA not in html and TELEFONIA not in html


def test_de_cada_emisor_primero_el_importe_en_pesos_y_luego_los_de_otras_monedas(
    client, admin, demo
):
    _subir(
        admin,
        xml(
            "ingreso",
            uuid="88888888-8888-4888-8888-888888888888",
            emisor=TELEFONIA,
            cambios={'Moneda="MXN"': 'Moneda="EUR" TipoCambio="19.80"'},
        ),
    )
    client.force_login(admin)

    html = client.get(reverse(BANDEJA)).text

    # EUR va antes que MXN en el alfabeto; los pesos, primero.
    assert _emisores(html)[1] == (
        "TELEFONIA DEL CENTRO TEL840315KT6 2 $14,442.00 $9,955.24 EUR Registrar como proveedor"
    )


def _registrar(html: str, rfc: str) -> str:
    """La liga «Registrar como proveedor» del renglón del emisor `rfc`."""
    renglon = elemento(elemento(html, "[data-sin-registrar]"), f"[data-emisor={rfc}]")
    (liga,) = re.findall(r'<a [^>]*href="([^"]+)"[^>]*>\s*Registrar como proveedor\s*</a>', renglon)
    return unescape(liga)


def _valor(formulario: str, campo: str) -> str:
    """Lo que ya trae puesto el campo `campo` del formulario."""
    (etiqueta,) = re.findall(rf'<input [^>]*name="{campo}"[^>]*>', formulario)
    valor = re.search(r'value="([^"]*)"', etiqueta)
    return unescape(valor.group(1)) if valor else ""


def test_registrar_como_proveedor_abre_el_alta_con_el_rfc_y_el_nombre_aunque_no_edite_pedidos(
    client, admin, demo
):
    client.force_login(admin)
    html = client.get(reverse(BANDEJA)).text

    alta = client.get(_registrar(html, GASOLINERA))
    assert alta.status_code == 200
    formulario = elemento(alta.text, "[data-alta]")
    assert _valor(formulario, "nombre") == "GASOLINERA DEL LIBRAMIENTO"
    assert _valor(formulario, "rfc") == GASOLINERA
    assert _valor(formulario, "correo") == ""

    formulario = elemento(client.get(_registrar(html, TELEFONIA)).text, "[data-alta]")
    assert _valor(formulario, "nombre") == "TELEFONIA DEL CENTRO"
    assert _valor(formulario, "rfc") == TELEFONIA

    # El de un proveedor ya registrado no es un emisor sin registrar.
    assert client.get(reverse("compras:registrar_emisor", args=[EMISOR])).status_code == 404


def _por_ligar(client, empresa) -> list[str]:
    html = client.get(reverse(BANDEJA), {"empresa": empresa.pk}).text
    return [_texto(f) for f in elementos(elemento(html, "[data-lista]"), "[data-factura]")]


def test_al_dar_de_alta_el_emisor_sus_facturas_aparecen_por_ligar_y_sale_de_la_lista(
    client, admin, demo
):
    robledo = empresas.todas().get(clave="CA")
    client.force_login(admin)
    url = reverse("compras:registrar_emisor", args=[GASOLINERA])

    # Un alta que se rechaza lo dice en el formulario y no registra nada.
    rechazada = client.post(url, {"nombre": "Gasolinera del Libramiento", "rfc": EMISOR})
    assert rechazada.status_code == 200
    assert "ya es del proveedor «María Rosales Gómez»" in _texto(
        elemento(rechazada.text, "[data-alta]")
    )
    assert len(_emisores(client.get(reverse(BANDEJA)).text)) == 2

    respuesta = client.post(url, {"nombre": "Gasolinera del Libramiento", "rfc": GASOLINERA})

    assert respuesta.status_code == 302
    assert _emisores(client.get(respuesta.url).text) == [
        "TELEFONIA DEL CENTRO TEL840315KT6 1 $14,442.00 Registrar como proveedor"
    ]
    assert _por_ligar(client, demo) == [
        "María Rosales Gómez $9,955.24 A1532 · 31 Oct 2026",
        "Gasolinera del Libramiento $9,955.24 A1532 · 31 Oct 2026",
        "Gasolinera del Libramiento $9,955.24 USD A1700 · 31 Oct 2026",
    ]
    assert _por_ligar(client, robledo) == [
        "Gasolinera del Libramiento $14,442.00 B207 · 6 Nov 2026"
    ]


def _lo_que_envia(formulario: str) -> dict[str, str]:
    """Lo que envía `formulario` tal como viene: sus campos ocultos con su valor."""
    return {
        unescape(nombre): unescape(valor)
        for nombre, valor in re.findall(
            r'<input type="hidden" name="([^"]+)" value="([^"]*)"', formulario
        )
        if nombre != "csrfmiddlewaretoken"
    }


def test_si_el_nombre_es_de_un_proveedor_sin_rfc_se_ofrece_ponerle_el_rfc_y_no_se_crea_otro(
    client, admin, demo
):
    robledo = empresas.todas().get(clave="CA")
    gasolinera = proveedores.dar_de_alta(
        admin, "Gasolinera del Libramiento", correo="pagos@gasolinera.mx"
    )
    client.force_login(admin)
    url = reverse("compras:registrar_emisor", args=[GASOLINERA])

    # El nombre de su factura es el del proveedor, en mayúsculas: no se rechaza con «ya existe».
    oferta = client.post(url, {"nombre": "GASOLINERA DEL LIBRAMIENTO", "rfc": GASOLINERA})
    assert oferta.status_code == 200
    assert "ya existe" not in _texto(elemento(oferta.text, "[data-alta]"))
    ofrece = elemento(oferta.text, "[data-ponerle-el-rfc]")
    assert _texto(ofrece) == (
        "«Gasolinera del Libramiento» ya es un proveedor, sin RFC. ¿Le pones el RFC "
        "GAS850101AB3? Sus facturas aparecerán por ligar en la bandeja de facturas. Si es otro, "
        "corrige el nombre abajo. Ponerle el RFC"
    )
    # Aún no cambia nada: sigue al pie y sin RFC.
    assert len(_emisores(client.get(reverse(BANDEJA)).text)) == 2
    gasolinera.refresh_from_db()
    assert gasolinera.rfc == ""

    respuesta = client.post(url, _lo_que_envia(ofrece))

    assert respuesta.status_code == 302
    assert list(Proveedor.objects.values_list("nombre", "correo", "rfc")) == [
        ("Gasolinera del Libramiento", "pagos@gasolinera.mx", GASOLINERA),
        ("María Rosales Gómez", "", EMISOR),
    ]
    # Como cualquier edición de un proveedor, queda en el historial.
    assert list(
        Cambio.objects.filter(descripcion__contains="proveedor").values_list("quien", "descripcion")
    ) == [(admin.pk, "Cambió el proveedor «Gasolinera del Libramiento» (RFC GAS850101AB3).")]
    assert _emisores(client.get(respuesta.url).text) == [
        "TELEFONIA DEL CENTRO TEL840315KT6 1 $14,442.00 Registrar como proveedor"
    ]
    assert _por_ligar(client, demo) == [
        "María Rosales Gómez $9,955.24 A1532 · 31 Oct 2026",
        "Gasolinera del Libramiento $9,955.24 A1532 · 31 Oct 2026",
        "Gasolinera del Libramiento $9,955.24 USD A1700 · 31 Oct 2026",
    ]
    assert _por_ligar(client, robledo) == [
        "Gasolinera del Libramiento $14,442.00 B207 · 6 Nov 2026"
    ]


def test_si_el_proveedor_de_ese_nombre_ya_tiene_otro_rfc_se_rechaza_sin_ofrecer_nada(
    client, admin, demo
):
    telefonia = proveedores.dar_de_alta(admin, "Telefonia del Centro", rfc="TEC010101AB1")
    client.force_login(admin)
    url = reverse("compras:registrar_emisor", args=[TELEFONIA])

    rechazada = client.post(url, {"nombre": "TELEFONIA DEL CENTRO", "rfc": TELEFONIA})

    assert rechazada.status_code == 200
    assert "El proveedor «Telefonia del Centro» ya existe." in _texto(
        elemento(rechazada.text, "[data-alta]")
    )
    assert "data-ponerle-el-rfc" not in rechazada.text
    # Ni aceptando a la fuerza le cambia el RFC.
    forzada = client.post(url, {"nombre": "Telefonia del Centro", "ponerle_el_rfc": "1"})
    assert forzada.status_code == 200
    telefonia.refresh_from_db()
    assert telefonia.rfc == "TEC010101AB1"
    assert Proveedor.objects.count() == 2


def test_en_pantalla_es_la_bandeja_de_facturas_y_no_la_bandeja_a_secas(client, admin, demo):
    # Glosario: «Bandeja de facturas», _Avoid_: Bandeja (a secas), que es la de avisos.
    proveedores.dar_de_alta(admin, "Gasolinera del Libramiento")  # para que ofrezca el RFC
    client.force_login(admin)
    al_pie = elemento(client.get(reverse(BANDEJA)).text, "[data-sin-registrar]")
    alta = client.post(
        reverse("compras:registrar_emisor", args=[GASOLINERA]),
        {"nombre": "GASOLINERA DEL LIBRAMIENTO", "rfc": GASOLINERA},
    ).text
    textos = [_texto(al_pie), _texto(elemento(alta, "#contenido"))]

    for texto in textos:
        assert "bandeja de facturas" in texto  # control: sí habla de ella
        assert not re.search(r"\bbandeja\b(?! de facturas)", texto), texto


def test_un_solo_boton_principal_aunque_se_ofrezca_ponerle_el_rfc(client, admin, demo):
    url = reverse("compras:registrar_emisor", args=[GASOLINERA])
    client.force_login(admin)

    assert principales(client.get(url).text) == ["Dar de alta"]

    proveedores.dar_de_alta(admin, "Gasolinera del Libramiento")
    oferta = client.post(url, {"nombre": "GASOLINERA DEL LIBRAMIENTO", "rfc": GASOLINERA}).text
    assert elementos(oferta, "[data-ponerle-el-rfc]")  # control: sí lo ofrece
    assert principales(oferta) == ["Ponerle el RFC"]


# ADR 0004: ver los emisores sin registrar es de la facultad de subir facturas, que no se reparte
# entre roles.


def test_sin_la_facultad_de_subir_facturas_el_alta_del_emisor_responde_403(
    client, admin, compras, demo
):
    url = reverse("compras:registrar_emisor", args=[GASOLINERA])
    en_todas = crear_usuario("direccion-en-todas")
    asignar(en_todas, "direccion")  # dirección en todas las obras: edita pedidos en todas

    for usuario in (compras, en_todas):
        client.force_login(usuario)
        assert client.get(url).status_code == 403
        assert client.post(url, {"nombre": "Gasolinera", "rfc": GASOLINERA}).status_code == 403

    assert not Proveedor.objects.filter(rfc=GASOLINERA).exists()
    client.force_login(admin)  # control
    assert client.get(url).status_code == 200
