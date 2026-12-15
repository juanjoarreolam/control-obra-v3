"""Con «guardada sin mostrar» se fueron «Emisores sin registrar» (al pie de la bandeja de
facturas), «Registrar como proveedor» y la oferta de ponerle el RFC a un proveedor desde ahí
(ADR 0033): lo que no cumple la regla ya no se guarda. El RFC se le sigue poniendo en su ficha."""

import re
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas, proveedores
from compras.models import Comprobante, EstadoDePedido, Pedido
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elementos

pytestmark = pytest.mark.django_db

ALFA = "CAL150311QX2"  # Constructora Alfa
CEMENTOS = "CVA101215AB3"  # Cementos del Valle
GASOLINERA = "GSU050505HT9"  # Gasolinera Sur
# La dirección que tenía «Registrar como proveedor».
REGISTRAR = f"/compras/facturas/emisores/{GASOLINERA}/registrar/"


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _a_alfa(contenido: bytes, emisor: str = CEMENTOS) -> bytes:
    """`contenido` (de `factura_por`) de `emisor` a Constructora Alfa."""
    return contenido.replace(f'Rfc="{EMISOR}"'.encode(), f'Rfc="{emisor}"'.encode()).replace(
        f'Rfc="{RECEPTOR}"'.encode(), f'Rfc="{ALFA}"'.encode()
    )


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def torre():
    return crear_obra("Torre Norte")


@pytest.fixture
def compras(torre):
    """Quien liga en Torre Norte y edita sus pedidos y proveedores."""
    compras = crear_usuario("compras")
    asignar(compras, "compras", torre)
    return compras


@pytest.fixture
def alfa(admin, torre, archivos_en_memoria):
    """Constructora Alfa, con una factura de Cementos del Valle (validado, con un pedido emitido
    de Alfa) de $2,320.00, y una de la Gasolinera Sur de $1,160.00 guardada directo en la base,
    como la dejaba la subida de antes sin mostrarla."""
    alfa = empresas.dar_de_alta(admin, "Constructora Alfa", clave="ALFA", rfc=ALFA)
    cementos = proveedores.dar_de_alta(admin, "Cementos del Valle", rfc=CEMENTOS)
    proveedores.validar(admin, cementos)
    Pedido.objects.create(
        obra=torre,
        proveedor=cementos,
        empresa=alfa,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    de_cementos, de_la_gasolinera = facturas.subir(
        admin,
        [
            ("A2.xml", _a_alfa(factura_por(2, "2000.00", "320.00"))),
            ("A1.xml", _a_alfa(factura_por(1, "1000.00", "160.00"))),
        ],
    )
    assert {de_cementos.que_paso, de_la_gasolinera.que_paso} == {facturas.QuePaso.NUEVA}
    Comprobante.objects.filter(pk=de_la_gasolinera.comprobante.pk).update(
        rfc_emisor=GASOLINERA, nombre_emisor="GASOLINERA SUR"
    )
    return alfa


def test_la_bandeja_del_administrador_ya_no_tiene_emisores_sin_registrar(
    client, admin, alfa, archivos_en_memoria
):
    client.force_login(admin)

    pagina = client.get(reverse("compras:facturas"), {"empresa": alfa.pk, "pestana": "por_ligar"})

    assert pagina.status_code == 200
    texto = _texto(pagina.text)
    for ausente in ("Emisores sin registrar", "Registrar como proveedor", GASOLINERA, "$1,160.00"):
        assert ausente not in texto
    assert "gasolinera" not in texto.lower()
    assert "data-sin-registrar" not in pagina.text
    # La de Cementos del Valle sí está en su pestaña (control).
    (renglon,) = (_texto(f) for f in elementos(pagina.text, "[data-factura]"))
    assert "$2,320.00" in renglon


def test_la_direccion_de_registrar_al_emisor_ya_no_existe(
    client, admin, compras, alfa, archivos_en_memoria
):
    for usuario in (admin, compras):
        client.force_login(usuario)
        assert client.get(REGISTRAR).status_code == 404
        assert (
            client.post(REGISTRAR, {"nombre": "Gasolinera Sur", "rfc": GASOLINERA}).status_code
            == 404
        )
    assert not proveedores.todos().filter(rfc=GASOLINERA).exists()
    # La pantalla de subir facturas sigue abriendo al administrador (control).
    client.force_login(admin)
    assert client.get(reverse("compras:subir_facturas")).status_code == 200


def test_el_rfc_de_un_proveedor_sin_rfc_se_le_pone_en_su_ficha(client, admin, compras):
    papeleria = proveedores.dar_de_alta(admin, "Papelería Centro")
    client.force_login(compras)

    respuesta = client.post(
        reverse("compras:proveedor", args=[papeleria.pk]),
        {"nombre": "Papelería Centro", "correo": "", "rfc": "PCE880726UE5"},
    )

    assert respuesta.status_code == 302
    papeleria.refresh_from_db()
    assert papeleria.rfc == "PCE880726UE5"
