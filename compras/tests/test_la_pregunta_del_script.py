"""La pregunta del script del SAT (ADR 0033 y su enmienda del ADR 0025): un envío sin archivos a la
entrada del script, con el token vigente, contesta 400 con los RFC de las empresas de la app, los
pares (RFC de la empresa, RFC del proveedor) que el script puede subir y los UUID de los
comprobantes que la app guarda. Es lo único que el token lee: ni facturas, ni nombres, ni importes.

Empresas: «Constructora Alfa» (CAL150311QX2) e «Inmobiliaria Beta» (IBE180922LM7). Proveedores:
«Cementos del Valle» (CVA101215AB3), «Aceros del Norte» (ANO0907223T8), «Ferretería Sol»
(FSO130505CD6) y «Papelería Centro» (PCE880726UE5). Los pedidos se arman directo en la base, con el
estado y la fecha de emisión de cada caso.
"""

import json
import re
from datetime import datetime
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas, proveedores, token_del_script
from compras.models import Comprobante, EstadoDePedido, Pedido, TipoDeComprobante
from compras.tests.cfdis import (
    EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    uuid_del_egreso,
    xml,
)
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

CENTRO = ZoneInfo("America/Mexico_City")
ENTRADA = "compras:entrada_del_script"

ALFA, BETA = "CAL150311QX2", "IBE180922LM7"
CEMENTOS, ACEROS = "CVA101215AB3", "ANO0907223T8"
FERRETERIA, PAPELERIA = "FSO130505CD6", "PCE880726UE5"

# Los tres comprobantes que la app guarda, uno de cada tipo (una factura, un egreso y un complemento
# de pago): su UUID como viene en el timbre (en minúsculas) y como lo guarda la app.
DEL_INGRESO = "5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"
DEL_EGRESO = "0b6e3d9a-4f1c-4a7e-9d2b-8c5f1e3a7d40"
DEL_PAGO = "f6c1a8e3-5d2b-4c9f-b7e0-9a4d3c2b1f85"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def alfa(admin):
    return empresas.dar_de_alta(admin, "Constructora Alfa", clave="ALFA", rfc=ALFA)


@pytest.fixture
def beta(admin):
    return empresas.dar_de_alta(admin, "Inmobiliaria Beta", clave="BETA", rfc=BETA)


@pytest.fixture
def torre():
    return crear_obra("Torre Norte")


@pytest.fixture
def token(admin):
    return token_del_script.generar(admin)


@pytest.fixture
def script():
    """El script: sin sesión ni cookie de la protección de formularios."""
    return Client(enforce_csrf_checks=True)


def _pedido(empresa, proveedor, obra, estado, emitido: bool) -> Pedido:
    """Un pedido armado a mano, con ese estado; con fecha de emisión si `emitido`."""
    return Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        estado=estado,
        emitido_en=timezone.now() if emitido else None,
        creado_por=proveedor.dado_de_alta_por,
    )


@pytest.fixture
def el_caso(admin, alfa, beta, torre):
    """Cementos del Valle, validado, con un pedido emitido de Alfa y, de Beta, uno por autorizar y
    uno rechazado; Aceros del Norte, validado, con un pedido cerrado de Alfa y uno cancelado
    después de emitirse de Beta; Ferretería Sol, con RFC y sin validar, con un pedido emitido de
    Alfa; Papelería Centro, validada, con un solo pedido de Alfa, cancelado cuando aún estaba por
    autorizar."""
    compras = crear_usuario("compras")
    cementos = proveedores.dar_de_alta(compras, "Cementos del Valle", rfc=CEMENTOS)
    aceros = proveedores.dar_de_alta(compras, "Aceros del Norte", rfc=ACEROS)
    ferreteria = proveedores.dar_de_alta(compras, "Ferretería Sol", rfc=FERRETERIA)
    papeleria = proveedores.dar_de_alta(compras, "Papelería Centro", rfc=PAPELERIA)
    for validado in (cementos, aceros, papeleria):
        proveedores.validar(admin, validado)
    _pedido(alfa, cementos, torre, EstadoDePedido.EMITIDO, emitido=True)
    _pedido(beta, cementos, torre, EstadoDePedido.POR_AUTORIZAR, emitido=False)
    _pedido(beta, cementos, torre, EstadoDePedido.RECHAZADO, emitido=False)
    _pedido(alfa, aceros, torre, EstadoDePedido.CERRADO, emitido=True)
    _pedido(beta, aceros, torre, EstadoDePedido.CANCELADO, emitido=True)
    _pedido(alfa, ferreteria, torre, EstadoDePedido.EMITIDO, emitido=True)
    _pedido(alfa, papeleria, torre, EstadoDePedido.CANCELADO, emitido=False)


def _a_alfa(contenido: bytes, uuid_del_archivo: str, uuid: str) -> bytes:
    """`contenido` (de `compras.tests.cfdis`, de EMISOR a RECEPTOR, con el UUID
    `uuid_del_archivo`), de Cementos del Valle a Alfa y con el UUID `uuid`, como lo trae el
    timbre."""
    for antes, despues in (
        (uuid_del_archivo.lower(), uuid),
        (f'Rfc="{EMISOR}"', f'Rfc="{CEMENTOS}"'),
        (f'Rfc="{RECEPTOR}"', f'Rfc="{ALFA}"'),
    ):
        assert antes.encode() in contenido, antes
        contenido = contenido.replace(antes.encode(), despues.encode())
    return contenido


def _de_cementos_a_alfa(uuid: str, subtotal: str, iva: str) -> bytes:
    """Una factura de Cementos del Valle a Alfa con ese UUID (como lo trae el timbre) y esas
    cifras: su total es `subtotal` + `iva`."""
    return _a_alfa(factura_por(1, subtotal, iva), uuid_de_la_factura(1), uuid)


def _egreso_de_cementos_a_alfa(uuid: str, subtotal: str, iva: str) -> bytes:
    """Un egreso de Cementos del Valle a Alfa con ese UUID y esas cifras, que relaciona (como
    nota de crédito) la factura `DEL_INGRESO`."""
    relaciona = (("01", DEL_INGRESO.upper()),)
    return _a_alfa(egreso_por(88, subtotal, iva, relaciona), uuid_del_egreso(88), uuid)


@pytest.fixture
def guardadas(admin, el_caso, archivos_en_memoria):
    """Los tres comprobantes que guarda la app, subidos a mano, uno de cada tipo: una factura de
    $1,160.00, un egreso de $2,320.00 y un complemento de pago (su total es 0)."""
    resultados = facturas.subir(
        admin,
        [
            ("A1.xml", _de_cementos_a_alfa(DEL_INGRESO, "1000.00", "160.00")),
            ("NC88.xml", _egreso_de_cementos_a_alfa(DEL_EGRESO, "2000.00", "320.00")),
            ("P41.xml", xml("pago", emisor=CEMENTOS, receptor=ALFA)),
        ],
    )
    assert [r.que_paso for r in resultados] == [facturas.QuePaso.NUEVA] * 3
    assert dict(Comprobante.objects.values_list("uuid", "tipo")) == {
        DEL_INGRESO.upper(): TipoDeComprobante.FACTURA,
        DEL_EGRESO.upper(): TipoDeComprobante.EGRESO,
        DEL_PAGO.upper(): TipoDeComprobante.COMPLEMENTO_DE_PAGO,
    }


def _preguntar(script, token: str | None):
    """La pregunta del script: la entrada sin archivos y, si hay, con el token en la cabecera."""
    cabeceras = {} if token is None else {"Authorization": f"Bearer {token}"}
    return script.post(reverse(ENTRADA), headers=cabeceras)


def test_con_el_token_vigente_contesta_las_empresas_los_pares_permitidos_y_los_uuid_guardados(
    script, token, guardadas
):
    respuesta = _preguntar(script, token)

    assert respuesta.status_code == 400
    # Ningún par de Beta con Cementos del Valle (sus pedidos ahí están por autorizar y
    # rechazado), ni de Ferretería Sol (sin validar), ni de Papelería Centro (su pedido nunca se
    # emitió). Los UUID, los de los tres tipos de comprobante: el script da por salido de la app
    # todo lo entregado que no venga aquí.
    assert respuesta.json() == {
        "error": "Elige al menos un XML o un ZIP.",
        "empresas": [ALFA, BETA],
        "pares": [[ALFA, ACEROS], [ALFA, CEMENTOS], [BETA, ACEROS]],
        "uuids": [DEL_EGRESO.upper(), DEL_INGRESO.upper(), DEL_PAGO.upper()],
    }


def test_lo_que_contesta_no_trae_nombres_ni_importes(script, token, guardadas):
    respuesta = _preguntar(script, token)

    texto = json.dumps(respuesta.json(), ensure_ascii=False)
    for dato in (
        "Cementos del Valle",
        "Aceros del Norte",
        "Ferretería Sol",
        "Papelería Centro",
        "Constructora Alfa",
        "MARIA ROSALES GOMEZ",  # el nombre del emisor en el XML
        "1160",
        "1,160",
        "2320",
        "2,320",
    ):
        assert dato.lower() not in texto.lower(), dato
    # Control: la app sí guarda esos importes, y los pares sí salen.
    assert sorted(Comprobante.objects.values_list("total", flat=True)) == [0, 1160, 2320]
    assert respuesta.json()["pares"]


def test_el_uuid_que_el_xml_trae_en_minusculas_sale_en_mayusculas(
    admin, script, token, el_caso, archivos_en_memoria
):
    contenido = _de_cementos_a_alfa(DEL_INGRESO, "1000.00", "160.00")
    assert f'UUID="{DEL_INGRESO}"'.encode() in contenido
    facturas.subir(admin, [("A1.xml", contenido)])

    assert _preguntar(script, token).json()["uuids"] == ["5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"]


def test_sin_nada_validado_ni_comprobantes_guardados_las_listas_van_vacias_y_las_empresas_salen(
    script, token, alfa, beta, torre
):
    ferreteria = proveedores.dar_de_alta(crear_usuario("compras"), "Ferretería Sol", rfc=FERRETERIA)
    _pedido(alfa, ferreteria, torre, EstadoDePedido.EMITIDO, emitido=True)

    respuesta = _preguntar(script, token)

    assert respuesta.status_code == 400
    assert respuesta.json() == {
        "error": "Elige al menos un XML o un ZIP.",
        "empresas": [ALFA, BETA],
        "pares": [],
        "uuids": [],
    }


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def test_la_pregunta_no_guarda_nada_ni_deja_renglon_en_el_historial_y_si_anota_el_uso_del_token(
    client, script, admin, guardadas, archivos_en_memoria, time_machine
):
    time_machine.move_to(datetime(2026, 11, 9, 23, 40, tzinfo=CENTRO), tick=False)
    token = token_del_script.generar(admin)
    client.force_login(admin)
    vigente = lambda: _texto(  # noqa: E731
        elemento(client.get(reverse("compras:subir_facturas")).text, "[data-token-vigente]")
    )
    assert vigente().endswith("Aún no se ha usado.")
    antes = (Cambio.objects.count(), Comprobante.objects.count(), dict(archivos_en_memoria.objetos))
    time_machine.move_to(datetime(2026, 11, 10, 2, 17, tzinfo=CENTRO), tick=False)

    assert _preguntar(script, token).status_code == 400

    despues = (Cambio.objects.count(), Comprobante.objects.count(), archivos_en_memoria.objetos)
    assert despues == antes
    # La noche no tuvo nada que subir, pero la pantalla dice que el script usó el token.
    assert vigente() == (
        "Generado el 9 Nov 2026, 23:40 por admin. Usado por última vez el 10 Nov 2026, 02:17."
    )


def test_sin_token_o_con_uno_revocado_contesta_401_sin_listas_y_con_un_xml_sube_como_hoy(
    script, admin, guardadas, archivos_en_memoria
):
    revocado = token_del_script.generar(admin)
    token_del_script.revocar(admin)
    vigente = token_del_script.generar(admin)

    for token in (None, revocado):
        respuesta = _preguntar(script, token)

        assert respuesta.status_code == 401, token
        assert respuesta.json() == {
            "error": "Falta el token del script o ya no sirve: no se subió nada."
        }
    # Con el vigente y un XML, sube y contesta los resultados, como hoy (control).
    otro = _de_cementos_a_alfa("8e2a5c7f-3b9d-4e1a-a6c4-1f8d0b3e5a92", "500.00", "80.00")
    respuesta = script.post(
        reverse(ENTRADA),
        {"xml": [SimpleUploadedFile("A3.xml", otro, content_type="text/xml")]},
        headers={"Authorization": f"Bearer {vigente}"},
    )
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "resultados": [
            {
                "archivo": "A3.xml",
                "que_paso": "nueva",
                "motivo": "",
                "codigo": "",
                "uuid": "8E2A5C7F-3B9D-4E1A-A6C4-1F8D0B3E5A92",
            }
        ]
    }
