"""«Proveedores por validar», al pie de la bandeja de facturas (ADR 0033, spec #110, ticket #116):
solo para el administrador, los proveedores con RFC y algún pedido emitido (de cualquier empresa)
que aún no están validados (`proveedores.por_validar`), cada uno con su nombre, su RFC y «Validar».
No lleva facturas ni importes. «Validar» valida y vuelve a la bandeja de la misma empresa.
"""

import re
from decimal import Decimal
from html import unescape

import pytest
from django.urls import reverse

from compras import proveedores
from compras.models import (
    Comprobante,
    EstadoDePedido,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.validacion import ACEROS, CEMENTOS, EL_15, escenario, pedido, validado
from tests.elementos import columnas, elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

BANDEJA = "compras:facturas"
SECCION = "[data-por-validar]"


@pytest.fixture
def g():
    return escenario()


def dos_por_validar(g):
    """Cementos del Valle, con un pedido emitido de Constructora Alfa, y Aceros del Norte, con uno
    de Inmobiliaria Beta cancelado después de emitirse: los dos, por validar."""
    pedido(g, g.cementos, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    pedido(g, g.aceros, g.beta, EstadoDePedido.CANCELADO, emitido=True)
    return g


def _bandeja(client, usuario, **parametros) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse(BANDEJA), parametros)
    assert respuesta.status_code == 200
    return respuesta.text


def _filas(html: str) -> list[str]:
    """El texto de cada fila de «Proveedores por validar», en su orden."""
    return [texto(f) for f in elementos(elemento(html, SECCION), "[data-proveedor-por-validar]")]


def _encabezado(html: str) -> str:
    return texto(elemento(elemento(html, SECCION), "[data-encabezado]"))


def _formulario_de_validar(html: str, proveedor) -> tuple[str, dict]:
    """La dirección y lo que envía el «Validar» de la fila de `proveedor`."""
    fila = elemento(elemento(html, SECCION), f"[data-proveedor-por-validar={proveedor.pk}]")
    (accion,) = re.findall(r'<form [^>]*action="([^"]+)"', fila)
    campos = dict(re.findall(r'<input [^>]*name="([^"]+)" [^>]*value="([^"]*)"', fila))
    campos.pop("csrfmiddlewaretoken", None)
    return unescape(accion), {k: unescape(v) for k, v in campos.items()}


def test_salen_exactamente_los_que_tienen_rfc_y_algun_pedido_emitido_sin_validar(client, g):
    dos_por_validar(g)
    ferreteria = proveedores.dar_de_alta(g.luis, "Ferretería Sol", rfc="FSO170808GH4")
    pedido(g, ferreteria, g.alfa, EstadoDePedido.POR_AUTORIZAR, emitido=False)
    pinturas = proveedores.dar_de_alta(g.luis, "Pinturas Sur", rfc="PSU180505JK5")
    pedido(g, pinturas, g.alfa, EstadoDePedido.RECHAZADO, emitido=False)
    pedido(g, g.papeleria, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    maderas = proveedores.dar_de_alta(g.luis, "Maderas Roble", rfc="MRO160404LM6")
    validado(maderas, g.ana, EL_15)
    pedido(g, maderas, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    ladrillera = proveedores.dar_de_alta(g.luis, "Ladrillera Sur", rfc="LSU150202NP7")
    pedido(g, ladrillera, g.alfa, EstadoDePedido.CANCELADO, emitido=False)

    html = _bandeja(client, g.ana)

    assert _filas(html) == [
        f"Aceros del Norte {ACEROS} Validar",
        f"Cementos del Valle {CEMENTOS} Validar",
    ]
    assert _encabezado(html) == "Proveedores por validar 2"
    seccion = elemento(html, SECCION)
    for fuera in ("Ferretería Sol", "Pinturas Sur", "Papelería Centro", "Maderas Roble"):
        assert fuera not in unescape(seccion), fuera
    # Cuenta la emisión, no el estado «cancelado».
    assert "Ladrillera Sur" not in unescape(seccion)


def test_un_proveedor_con_pedidos_de_dos_empresas_sale_en_una_sola_fila(client, g):
    pedido(g, g.cementos, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    pedido(g, g.cementos, g.alfa, EstadoDePedido.CERRADO, emitido=True)
    pedido(g, g.cementos, g.beta, EstadoDePedido.EMITIDO, emitido=True)

    assert _filas(_bandeja(client, g.ana)) == [f"Cementos del Valle {CEMENTOS} Validar"]


def test_la_seccion_no_muestra_facturas_ni_importes(client, g):
    dos_por_validar(g)
    # Como la dejaba la subida antes de la regla del ADR 0033: con ella no entraría.
    Comprobante.objects.create(
        uuid="9A1E5F3C-2D7B-4C8E-9A41-0D6E2B7C3F18",
        tipo=TipoDeComprobante.FACTURA,
        empresa=g.beta,
        rfc_emisor=ACEROS,
        nombre_emisor="ACEROS DEL NORTE",
        folio="881",
        fecha_emision=EL_15,
        fecha_timbrado=EL_15,
        moneda="MXN",
        subtotal=Decimal("10000.00"),
        descuento=Decimal("0"),
        total=Decimal("11600.00"),
        trasladados=Decimal("1600.00"),
        retenidos=Decimal("0"),
        sello="ABCDEFGH",
        xml="comprobantes/881.xml",
        subido_por=g.ana,
        situacion=SituacionDeLaFactura.POR_LIGAR,
    )

    html = _bandeja(client, g.ana, empresa=g.beta.pk)

    seccion = elemento(html, SECCION)
    assert "11,600.00" not in seccion
    assert columnas(seccion) == ["Proveedor", "RFC", "Acción"]
    # Control: la sección sí salió, con Aceros del Norte.
    assert f"Aceros del Norte {ACEROS} Validar" in _filas(html)


def test_el_validado_por_la_migracion_no_sale(client, g):
    dos_por_validar(g)
    validado(g.aceros, None, EL_15)

    assert _filas(_bandeja(client, g.ana)) == [f"Cementos del Valle {CEMENTOS} Validar"]


def test_la_seccion_no_depende_de_la_empresa_elegida(client, g):
    dos_por_validar(g)

    for empresa in (g.alfa, g.beta):
        assert _filas(_bandeja(client, g.ana, empresa=empresa.pk)) == [
            f"Aceros del Norte {ACEROS} Validar",
            f"Cementos del Valle {CEMENTOS} Validar",
        ]


def test_solo_el_administrador_ve_la_seccion(client, g):
    dos_por_validar(g)

    html = _bandeja(client, g.luis)

    assert "data-por-validar" not in html
    assert "Proveedores por validar" not in html
    # Control: Ana sí la ve.
    assert len(_filas(_bandeja(client, g.ana))) == 2


def test_sin_proveedores_por_validar_la_seccion_no_sale(client, g):
    pedido(g, g.cementos, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    validado(g.cementos, g.ana, EL_15)

    html = _bandeja(client, g.ana)

    assert "data-por-validar" not in html
    # Control: con uno por validar, sí sale.
    pedido(g, g.aceros, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    assert _filas(_bandeja(client, g.ana)) == [f"Aceros del Norte {ACEROS} Validar"]


def test_validado_una_vez_vale_para_la_empresa_que_le_emite_su_primer_pedido_despues(client, g):
    pedido(g, g.cementos, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    pedido(g, g.aceros, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    client.force_login(g.ana)
    client.post(reverse("compras:validar_proveedor", args=[g.cementos.pk]))

    pedido(g, g.cementos, g.beta, EstadoDePedido.EMITIDO, emitido=True)

    assert _filas(_bandeja(client, g.ana, empresa=g.beta.pk)) == [
        f"Aceros del Norte {ACEROS} Validar"
    ]
    assert proveedores.permite(g.beta.rfc, CEMENTOS)
    assert proveedores.permite(g.alfa.rfc, CEMENTOS)


def test_el_que_no_tiene_pedidos_se_valida_desde_su_ficha_sin_salir_al_pie(client, g):
    pedido(g, g.aceros, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    antes = _filas(_bandeja(client, g.ana))

    client.post(reverse("compras:validar_proveedor", args=[g.cementos.pk]))

    g.cementos.refresh_from_db()
    assert g.cementos.validado
    despues = _filas(_bandeja(client, g.ana))
    assert antes == despues == [f"Aceros del Norte {ACEROS} Validar"]


def test_validar_desde_la_bandeja_vuelve_a_la_bandeja_de_la_misma_empresa(client, g):
    dos_por_validar(g)
    html = _bandeja(client, g.ana, empresa=g.beta.pk)
    accion, datos = _formulario_de_validar(html, g.cementos)

    respuesta = client.post(accion, datos)

    assert respuesta.status_code == 302
    de_vuelta = client.get(respuesta.url)
    assert de_vuelta.context["empresa"] == g.beta
    assert _filas(de_vuelta.text) == [f"Aceros del Norte {ACEROS} Validar"]
    assert mensajes(de_vuelta.text) == [
        "Validaste a «Cementos del Valle»: desde la próxima corrida del script llegan sus "
        "comprobantes de las empresas que le emitieron pedidos."
    ]


def test_compras_no_valida_con_el_boton_de_la_bandeja(client, g):
    dos_por_validar(g)
    accion, datos = _formulario_de_validar(_bandeja(client, g.ana, empresa=g.beta.pk), g.cementos)
    client.force_login(g.luis)

    assert client.post(accion, datos).status_code == 403

    g.cementos.refresh_from_db()
    assert not g.cementos.validado
    assert len(_filas(_bandeja(client, g.ana))) == 2
