"""El sello en la subida de facturas (`compras.facturas.subir`, ADR 0038): un comprobante solo entra
si su sello coincide con lo que trae. Se verifica justo después de leerlo, antes de tocar la base o
el bucket, para facturas, egresos y complementos. El que no coincide se rechaza, a mano y por el
script; el que firmó una autoridad del SAT que esta versión de la app no conoce, por el script,
queda por reintentar con ese motivo.

Unas pruebas usan el doble que acepta todo y deja rechazar por UUID (`sello_en_memoria`); las de
`sello_de_verdad` firman los XML inventados del lector con la autoridad y el CSD de prueba
(`cfdi.tests.firmados`).
"""

import datetime
import re
import socket
from html import unescape

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from cfdi import sello
from cfdi.memoria import NO_ENCONTRADO
from cfdi.tests.firmados import CSD, autoridad, csd, firmar
from compras import empresas, facturas, token_del_script
from compras.facturas import QuePaso
from compras.models import Comprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, en_zip, xml
from obras.tests.utiles import crear_administrador
from tests.elementos import elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

UUID = "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"  # el del ingreso inventado
OTRO_UUID = "5F3C9A1E-7B2D-4C8E-9A41-000000000002"
SIN_ALTA = "OBR180922LM7"  # un receptor que no es empresa de la app


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def demo(admin):
    """La empresa a la que van los XML de prueba, con su emisora validada y con pedido."""
    empresa = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(empresa, EMISOR, "María Rosales Gómez", quien=admin)
    return empresa


def _que_paso(resultados) -> list[tuple[str, str, str]]:
    return [(r.archivo, r.que_paso, r.motivo) for r in resultados]


def _codigos(resultados) -> list[str]:
    return [r.codigo for r in resultados]


def _otro(uuid: str) -> bytes:
    """El ingreso inventado con otro UUID de timbre."""
    return xml("ingreso", uuid=uuid.lower())


# Con el doble.


def test_a_mano_el_que_no_coincide_se_rechaza_sin_guardar_nada_y_el_resto_entra(
    admin, demo, archivos_en_memoria, sello_en_memoria
):
    sello_en_memoria.rechazar(UUID)

    resultados = facturas.subir(admin, [("A1.xml", xml("ingreso")), ("A2.xml", _otro(OTRO_UUID))])

    assert _que_paso(resultados) == [
        ("A1.xml", QuePaso.RECHAZADA, sello.NO_COINCIDE),
        ("A2.xml", QuePaso.NUEVA, ""),
    ]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [OTRO_UUID]
    assert list(archivos_en_memoria.objetos.values()) == [_otro(OTRO_UUID)]


def test_por_el_script_el_que_no_coincide_tambien_se_rechaza(
    admin, demo, archivos_en_memoria, sello_en_memoria
):
    sello_en_memoria.rechazar(UUID, sello.OTRO_RFC)

    resultados = facturas.subir(admin, [("A1.xml", xml("ingreso"))], por_el_script=True)

    assert _que_paso(resultados) == [("A1.xml", QuePaso.RECHAZADA, sello.OTRO_RFC)]
    assert _codigos(resultados) == [""]
    assert not Comprobante.objects.exists()


@pytest.mark.parametrize(
    "por_el_script, que_paso",
    [(False, QuePaso.RECHAZADA), (True, QuePaso.POR_REINTENTAR)],
)
def test_la_que_firmo_una_autoridad_desconocida_a_mano_se_rechaza_y_por_el_script_se_reintenta(
    admin, demo, archivos_en_memoria, sello_en_memoria, por_el_script, que_paso
):
    sello_en_memoria.rechazar(UUID, sello.AUTORIDAD_DESCONOCIDA, reintentar=True)

    resultados = facturas.subir(
        admin,
        [("A1.xml", xml("ingreso")), ("A2.xml", _otro(OTRO_UUID))],
        por_el_script=por_el_script,
    )

    assert _que_paso(resultados) == [
        ("A1.xml", que_paso, sello.AUTORIDAD_DESCONOCIDA),
        ("A2.xml", QuePaso.NUEVA, ""),
    ]
    # El código acompaña al motivo, lo suba quien lo suba; solo el script lo lee.
    assert _codigos(resultados) == [sello.CODIGO_DE_AUTORIDAD_DESCONOCIDA, ""]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [OTRO_UUID]


@pytest.mark.parametrize("tipo", ["egreso", "pago"])
def test_tambien_se_verifica_el_de_un_egreso_y_el_de_un_complemento(
    admin, demo, archivos_en_memoria, sello_en_memoria, tipo
):
    contenido = xml(tipo)
    uuid = re.search(rb'UUID="([^"]+)" FechaTimbrado', contenido).group(1).decode().upper()
    sello_en_memoria.rechazar(uuid)

    (resultado,) = facturas.subir(admin, [(f"{tipo}.xml", contenido)])

    assert (resultado.que_paso, resultado.motivo) == (QuePaso.RECHAZADA, sello.NO_COINCIDE)
    assert sello_en_memoria.verificados == [uuid]


def test_la_entrada_del_script_contesta_por_reintentar_con_el_motivo_y_el_codigo_de_la_autoridad(
    admin, demo, archivos_en_memoria, sello_en_memoria
):
    sello_en_memoria.rechazar(UUID, sello.AUTORIDAD_DESCONOCIDA, reintentar=True)
    token = token_del_script.generar(admin)
    datos = {
        "xml": [
            SimpleUploadedFile("A1.xml", xml("ingreso"), content_type="text/xml"),
            # Control: otro «por reintentar», el de un receptor sin alta, va sin código.
            SimpleUploadedFile(
                "A2.xml",
                xml("ingreso", uuid=OTRO_UUID.lower(), receptor=SIN_ALTA),
                content_type="text/xml",
            ),
        ]
    }

    respuesta = Client(enforce_csrf_checks=True).post(
        reverse("compras:entrada_del_script"), datos, headers={"Authorization": f"Bearer {token}"}
    )

    assert respuesta.status_code == 200
    resultados = respuesta.json()["resultados"]
    assert [(r["que_paso"], r["motivo"], r["codigo"]) for r in resultados] == [
        ("por_reintentar", sello.AUTORIDAD_DESCONOCIDA, "autoridad_desconocida"),
        ("por_reintentar", f"El receptor no es una empresa del grupo (RFC {SIN_ALTA}).", ""),
    ]
    assert sello.CODIGO_DE_AUTORIDAD_DESCONOCIDA == "autoridad_desconocida"


# De verdad.


@pytest.mark.usefixtures("sello_de_verdad")
def test_el_xml_alterado_con_el_uuid_de_uno_guardado_sale_rechazado_no_repetido(
    admin, demo, archivos_en_memoria
):
    firmado = firmar(xml("ingreso"), CSD)
    (guardado,) = facturas.subir(admin, [("A1.xml", firmado)])
    alterado = firmado.replace(b'Moneda="MXN"', b'Moneda="USD"')

    (otra_vez,) = facturas.subir(admin, [("A1-usd.xml", alterado)])

    assert guardado.que_paso == QuePaso.NUEVA
    assert (otra_vez.que_paso, otra_vez.motivo, otra_vez.comprobante) == (
        QuePaso.RECHAZADA,
        sello.NO_COINCIDE,
        None,
    )
    assert Comprobante.objects.get().moneda == "MXN"


@pytest.mark.usefixtures("sello_de_verdad")
@pytest.mark.parametrize(
    "por_el_script, que_paso",
    [(False, QuePaso.RECHAZADA), (True, QuePaso.POR_REINTENTAR)],
)
def test_de_verdad_la_que_firmo_una_autoridad_desconocida(
    admin, demo, archivos_en_memoria, por_el_script, que_paso
):
    nueva = autoridad(
        datetime.datetime(2026, 1, 1), datetime.datetime(2034, 1, 1), nombre="AUTORIDAD AC6"
    )
    de_la_nueva = csd(nueva, datetime.datetime(2026, 2, 1), datetime.datetime(2030, 2, 1))

    (resultado,) = facturas.subir(
        admin, [("A1.xml", firmar(xml("ingreso"), de_la_nueva))], por_el_script=por_el_script
    )

    assert (resultado.que_paso, resultado.motivo) == (que_paso, sello.AUTORIDAD_DESCONOCIDA)
    assert not Comprobante.objects.exists()
    assert archivos_en_memoria.objetos == {}


@pytest.mark.usefixtures("sello_de_verdad")
def test_con_solo_el_uuid_del_timbre_cambiado_entra_y_el_sat_no_lo_encuentra(
    admin, demo, archivos_en_memoria, sat_en_memoria
):
    firmado = firmar(xml("ingreso"), CSD)
    otro_uuid = firmado.replace(UUID.lower().encode(), OTRO_UUID.lower().encode())
    sat_en_memoria.responder(OTRO_UUID, NO_ENCONTRADO)

    (resultado,) = facturas.subir(admin, [("A1.xml", otro_uuid)])

    assert resultado.que_paso == QuePaso.NUEVA
    assert Comprobante.objects.get(uuid=OTRO_UUID).estado == "No Encontrado"


@pytest.fixture
def red(monkeypatch):
    """Un doble de la red: anota cada intento de conexión o de resolver un nombre, y falla."""
    intentos = []

    def anotar(*args, **kwargs):
        intentos.append(args)
        raise OSError("La prueba no tiene red.")

    for donde, que in (
        (socket.socket, "connect"),
        (socket.socket, "connect_ex"),
        (socket, "create_connection"),
        (socket, "getaddrinfo"),
    ):
        monkeypatch.setattr(donde, que, anotar)
    return intentos


@pytest.mark.usefixtures("sello_de_verdad")
def test_20_xml_firmados_en_un_zip_se_verifican_sin_red(admin, demo, archivos_en_memoria, red):
    cfdis = [
        (
            f"F{n}.xml",
            firmar(
                xml(
                    "ingreso",
                    uuid=f"5f3c9a1e-7b2d-4c8e-9a41-{n:012d}",
                    cambios={'Folio="1532"': f'Folio="{n}"'},
                ),
                CSD,
            ),
        )
        for n in range(1, 21)
    ]

    resultados = facturas.subir(admin, [("octubre.zip", en_zip(*cfdis))])

    assert [r.que_paso for r in resultados] == [QuePaso.NUEVA] * 20
    assert red == []


@pytest.mark.usefixtures("sello_de_verdad")
@pytest.mark.parametrize(
    "contenido, motivo",
    [
        (
            xml(
                "ingreso",
                cambios={
                    'xmlns:cfdi="http://www.sat.gob.mx/cfd/4"': (
                        'xmlns:cfdi="http://www.sat.gob.mx/cfd/3"'
                    ),
                    'Version="4.0"': 'Version="3.3"',
                },
            ),
            "Es un CFDI 3.3: solo se leen los CFDI 4.0.",
        ),
        (
            xml(
                "ingreso",
                cambios={"<cfdi:Comprobante ": '<!DOCTYPE c [<!ENTITY e "x">]><cfdi:Comprobante '},
            ),
            "El XML trae una declaración DOCTYPE, que los del SAT no llevan.",
        ),
    ],
)
def test_un_cfdi_3_3_y_uno_con_doctype_los_rechaza_el_lector_antes_que_el_sello(
    admin, demo, archivos_en_memoria, contenido, motivo
):
    (resultado,) = facturas.subir(admin, [("A1.xml", contenido)])

    assert (resultado.que_paso, resultado.motivo) == (QuePaso.RECHAZADA, motivo)


@pytest.mark.usefixtures("sello_de_verdad")
def test_a_mano_un_certificado_truncado_sale_rechazado_en_la_pantalla_sin_error(
    admin, demo, archivos_en_memoria, client
):
    firmado = firmar(xml("ingreso"), CSD)
    truncado = re.sub(rb'(Certificado="[^"]{100})[^"]*"', rb'\1"', firmado, count=1)
    client.force_login(admin)

    respuesta = client.post(
        reverse("compras:subir_facturas"),
        {"xml": [SimpleUploadedFile("A1.xml", truncado, content_type="text/xml")]},
    )

    assert respuesta.status_code == 200
    (renglon,) = elementos(respuesta.text, "[data-resultado]")
    texto = " ".join(unescape(re.sub(r"<[^>]+>", " ", renglon)).split())
    assert sello.CERTIFICADO_ILEGIBLE in texto
    assert not Comprobante.objects.exists()
