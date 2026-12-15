"""La pantalla «Subir facturas»: del administrador, de todas las empresas a la vez. Sin liga en
el menú: se llega desde la bandeja de facturas."""

import re
from html import unescape

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from compras import empresas
from compras.models import Comprobante, TipoDeComprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, en_zip, facturas_distintas, xml
from compras.tests.utiles import arboleda
from cuentas.acciones import ACCIONES_DE_ROL, DEL_ADMINISTRADOR, Accion
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

INGRESO = xml("ingreso")
URL = "compras:subir_facturas"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def demo(admin):
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)


def _xml(nombre: str, contenido: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile(nombre, contenido, content_type="text/xml")


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ADR 0004: subir es una facultad del administrador, que no se reparte entre roles.


def test_sin_la_facultad_de_subir_facturas_la_pantalla_y_el_envio_responden_403(
    client, admin, demo, archivos_en_memoria
):
    assert Accion.SUBIR_FACTURAS in DEL_ADMINISTRADOR
    assert Accion.SUBIR_FACTURAS not in ACCIONES_DE_ROL
    g = arboleda()
    en_todas = crear_usuario("direccion-en-todas")
    asignar(en_todas, "direccion")  # dirección en todas las obras, incluidas las futuras
    url = reverse(URL)

    for usuario in (g.compras, g.direccion, en_todas):
        client.force_login(usuario)
        assert client.get(url).status_code == 403
        assert client.post(url, {"xml": [_xml("A1532.xml", INGRESO)]}).status_code == 403

    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    # El administrador sí la abre y sube (control).
    client.force_login(admin)
    assert client.get(url).status_code == 200
    respuesta = client.post(url, {"xml": [_xml("A1532.xml", INGRESO)]})
    assert respuesta.status_code == 200
    assert Comprobante.objects.get().uuid == "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"


def test_el_administrador_elige_varios_xml_y_ve_que_paso_con_cada_uno(
    client, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    client.post(reverse(URL), {"xml": [_xml("A1532.xml", INGRESO)]})

    respuesta = client.post(
        reverse(URL),
        {
            "xml": [
                _xml("NC88.xml", xml("egreso")),
                _xml("copia de A1532.xml", INGRESO),
                _xml("remision.pdf", b"%PDF-1.7"),
            ]
        },
    )

    renglones = [_texto(r) for r in elementos(respuesta.text, "[data-resultado]")]
    assert len(renglones) == 3
    nc88, copia, remision = renglones
    assert nc88.startswith("NC88.xml Nueva")
    assert "Egreso 88" in nc88 and "MARIA ROSALES GOMEZ" in nc88
    assert "Constructora Obra Demo" in nc88
    assert copia.startswith("copia de A1532.xml Repetida")
    assert "Factura A1532" in copia
    assert remision.startswith("remision.pdf Rechazada")
    assert "no es un XML" in remision


def test_lo_que_se_rechaza_dice_por_que_y_no_se_guarda_sin_tirar_el_resto_del_lote(
    client, admin, demo, archivos_en_memoria
):
    cfdi_33 = (
        xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47")
        .replace(
            b'xmlns:cfdi="http://www.sat.gob.mx/cfd/4"', b'xmlns:cfdi="http://www.sat.gob.mx/cfd/3"'
        )
        .replace(b'Version="4.0"', b'Version="3.3"')
    )
    ajena = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor="XAXX010101000")
    client.force_login(admin)

    respuesta = client.post(
        reverse(URL),
        {
            "xml": [
                _xml("A1498.xml", cfdi_33),
                _xml("de otro.xml", ajena),
                _xml("A1532.xml", INGRESO),
            ]
        },
    )

    viejo, de_otro, valida = (_texto(r) for r in elementos(respuesta.text, "[data-resultado]"))
    # El motivo del lector, tal cual.
    assert viejo == "A1498.xml Rechazada Es un CFDI 3.3: solo se leen los CFDI 4.0."
    assert de_otro == (
        "de otro.xml Rechazada El receptor no es una empresa del grupo (RFC XAXX010101000)."
    )
    # La válida del mismo lote sí entra (control).
    assert valida.startswith("A1532.xml Nueva Factura A1532")
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]


@pytest.mark.parametrize("parcialidad", ["1" * 4301, "٣"], ids=["4301 cifras", "digito arabigo"])
def test_un_pago_con_una_parcialidad_que_no_se_lee_se_rechaza_sin_tirar_el_resto_del_lote(
    client, admin, demo, archivos_en_memoria, parcialidad
):
    """`NumParcialidad` con más cifras de las que `int` lee tiraba la subida entera con un error
    500, y «٣» (un dígito que no es ASCII) se leía como 3 (hallazgo P4 de la revisión de los
    arreglos del 9 dic 2026). Ninguno es un número para el lector: rechaza el archivo con su
    motivo."""
    pago = xml("pago", cambios={'NumParcialidad="1"': f'NumParcialidad="{parcialidad}"'})
    client.force_login(admin)

    respuesta = client.post(
        reverse(URL), {"xml": [_xml("P41.xml", pago), _xml("A1532.xml", INGRESO)]}
    )

    rechazado, valida = (_texto(r) for r in elementos(respuesta.text, "[data-resultado]"))
    assert rechazado == (
        f"P41.xml Rechazada NumParcialidad en DoctoRelacionado no es un número: «{parcialidad}»."
    )
    # La válida del mismo lote sí entra (control).
    assert valida.startswith("A1532.xml Nueva Factura A1532")
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]


def test_con_el_almacenamiento_caido_cada_factura_dice_por_que_no_se_guardo(
    client, admin, demo, archivos_en_memoria
):
    """A mano, una persona lee el motivo de cada archivo: la subida no se interrumpe como la del
    script (`test_entrada_del_script.py`)."""
    client.force_login(admin)
    archivos_en_memoria.caido = True

    respuesta = client.post(
        reverse(URL),
        {
            "xml": [
                _xml("A1532.xml", INGRESO),
                _xml("NC88.xml", xml("egreso")),
                _xml("remision.pdf", b"%PDF-1.7"),
            ]
        },
    )

    assert respuesta.status_code == 200
    assert not elementos(respuesta.text, "#error-de-la-subida")
    sin_almacenamiento = (
        "Rechazada No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un "
        "momento."
    )
    assert [_texto(r) for r in elementos(respuesta.text, "[data-resultado]")] == [
        f"A1532.xml {sin_almacenamiento}",
        f"NC88.xml {sin_almacenamiento}",
        # Control: el que no es XML dice su propio motivo.
        "remision.pdf Rechazada El archivo no es un XML válido.",
    ]
    assert not Comprobante.objects.exists()


def test_la_factura_de_un_emisor_sin_registrar_dice_guardada_sin_mostrar_y_se_guarda(
    client, admin, demo, archivos_en_memoria
):
    sin_registrar = xml(
        "ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor="GOPJ800101AB3"
    )
    client.force_login(admin)

    respuesta = client.post(
        reverse(URL), {"xml": [_xml("G77.xml", sin_registrar), _xml("A1532.xml", INGRESO)]}
    )

    del_otro, registrada = (_texto(r) for r in elementos(respuesta.text, "[data-resultado]"))
    assert del_otro == (
        "G77.xml Guardada sin mostrar El emisor no es un proveedor registrado "
        "(RFC GOPJ800101AB3): se muestra en cuanto se registre. "
        "Factura A1532 MARIA ROSALES GOMEZ Constructora Obra Demo"
    )
    # La del proveedor registrado es nueva, sin motivo (control).
    assert registrada == "A1532.xml Nueva Factura A1532 MARIA ROSALES GOMEZ Constructora Obra Demo"
    guardada = Comprobante.objects.get(rfc_emisor="GOPJ800101AB3")
    assert guardada.conceptos.count() == 2
    assert archivos_en_memoria.objetos[guardada.xml] == sin_registrar


def test_el_administrador_sube_un_zip_tal_cual_y_ve_que_paso_con_cada_xml_de_adentro(
    client, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    eleccion = elemento(client.get(reverse(URL)).text, "#xml-de-facturas")
    assert 'accept=".xml,.zip,' in eleccion and "multiple" in eleccion
    paquete = en_zip(("NC88.xml", xml("egreso")), ("remision.pdf", b"%PDF-1.7"))

    respuesta = client.post(
        reverse(URL),
        {
            "xml": [
                SimpleUploadedFile("octubre.zip", paquete, content_type="application/zip"),
                _xml("A1532.xml", INGRESO),
            ]
        },
    )

    assert [_texto(r) for r in elementos(respuesta.text, "[data-resultado]")] == [
        "octubre.zip/NC88.xml Nueva Egreso 88 MARIA ROSALES GOMEZ Constructora Obra Demo",
        "octubre.zip/remision.pdf Rechazada De un ZIP solo se leen los .xml: este no se abrió.",
        "A1532.xml Nueva Factura A1532 MARIA ROSALES GOMEZ Constructora Obra Demo",
    ]
    egreso = Comprobante.objects.get(tipo=TipoDeComprobante.EGRESO)
    assert archivos_en_memoria.objetos[egreso.xml] == xml("egreso")


TOPE = "Una subida lleva a lo más 20 comprobantes y esta trae {}: no se guardó ninguno."


def _sueltos(desde: int, hasta: int) -> list[SimpleUploadedFile]:
    """Los XML sueltos F<desde>…F<hasta - 1>."""
    return [_xml(nombre, contenido) for nombre, contenido in facturas_distintas(desde, hasta)]


def _lote(*entradas: tuple[str, bytes]) -> SimpleUploadedFile:
    return SimpleUploadedFile("lote.zip", en_zip(*entradas), content_type="application/zip")


def _se_rechaza_entera(client, archivos_en_memoria, archivos: list, trae: int) -> None:
    """La subida de `archivos` sale rechazada entera por el tope, sin guardar nada."""
    antes = Cambio.objects.count()

    respuesta = client.post(reverse(URL), {"xml": archivos})

    assert respuesta.status_code == 200
    assert _texto(elemento(respuesta.text, "#error-de-la-subida")) == TOPE.format(trae)
    assert not elementos(respuesta.text, "[data-resultado]")
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    assert Cambio.objects.count() == antes


def _renglones(respuesta) -> list[str]:
    return [_texto(r) for r in elementos(respuesta.text, "[data-resultado]")]


def test_20_xml_sueltos_se_guardan_y_dicen_que_paso_con_cada_uno(
    client, admin, demo, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = client.post(reverse(URL), {"xml": _sueltos(1, 21)})

    renglones = _renglones(respuesta)
    assert len(renglones) == Comprobante.objects.count() == 20
    assert renglones[0].startswith("F1.xml Nueva")
    assert renglones[-1].startswith("F20.xml Nueva")
    assert not elementos(respuesta.text, "#error-de-la-subida")


@pytest.mark.parametrize("trae", [21, 50, 51])
def test_con_mas_de_20_xml_sueltos_se_rechaza_la_subida_entera_con_el_tope(
    client, admin, demo, archivos_en_memoria, trae
):
    client.force_login(admin)

    _se_rechaza_entera(client, archivos_en_memoria, _sueltos(1, trae + 1), trae)


def test_los_comprobantes_de_un_zip_cuentan_con_los_sueltos_para_el_tope(
    client, admin, demo, archivos_en_memoria
):
    client.force_login(admin)

    # 5 sueltos (F0 a F4) y un ZIP de 16 (F5 a F20): 21.
    _se_rechaza_entera(
        client,
        archivos_en_memoria,
        [*_sueltos(0, 5), _lote(*facturas_distintas(5, 21))],
        21,
    )
    # Con 4 sueltos (F1 a F4) y el mismo ZIP, 20: se guardan (control).
    respuesta = client.post(
        reverse(URL), {"xml": [*_sueltos(1, 5), _lote(*facturas_distintas(5, 21))]}
    )
    renglones = _renglones(respuesta)
    assert len(renglones) == Comprobante.objects.count() == 20
    assert renglones[-1].startswith("lote.zip/F20.xml Nueva")
    assert not elementos(respuesta.text, "#error-de-la-subida")


def test_lo_que_de_un_zip_no_se_abre_no_cuenta_para_el_tope(
    client, admin, demo, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = client.post(
        reverse(URL), {"xml": [_lote(*facturas_distintas(1, 21), ("leeme.txt", b"hola"))]}
    )

    renglones = _renglones(respuesta)
    assert Comprobante.objects.count() == 20
    assert renglones[-1] == (
        "lote.zip/leeme.txt Rechazada De un ZIP solo se leen los .xml: este no se abrió."
    )
    assert len(renglones) == 21
    assert not elementos(respuesta.text, "#error-de-la-subida")


def test_21_archivos_que_no_son_cfdi_cuentan_para_el_tope(client, admin, demo, archivos_en_memoria):
    """Se cuentan antes de leerse: no salen 21 renglones rechazados, se rechaza la subida."""
    client.force_login(admin)
    rotos = [_xml(f"R{n}.xml", b"<cfdi:Comprobante") for n in range(1, 22)]

    _se_rechaza_entera(client, archivos_en_memoria, rotos, 21)
    # Con 20, cada uno sale rechazado por el lector (control).
    renglones = _renglones(client.post(reverse(URL), {"xml": rotos[:20]}))
    assert len(renglones) == 20
    assert all(" Rechazada " in renglon for renglon in renglones)


def test_mas_de_100_archivos_sueltos_dicen_el_tope_como_21(admin, demo, archivos_en_memoria):
    # Con el CSRF exigido, como en producción: su middleware lee el envío antes que la vista.
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(admin)
    navegador.get(reverse(URL))

    respuesta = navegador.post(
        reverse(URL),
        {"xml": _sueltos(0, 101), "csrfmiddlewaretoken": navegador.cookies["csrftoken"].value},
    )

    assert respuesta.status_code == 200
    assert _texto(elemento(respuesta.text, "#error-de-la-subida")) == TOPE.format(101)
    assert not Comprobante.objects.exists()


def test_la_pantalla_de_subir_dice_el_tope_de_20(client, admin, demo, archivos_en_memoria):
    client.force_login(admin)
    sin_error = client.get(reverse(URL)).text
    con_error = client.post(reverse(URL), {"xml": _sueltos(1, 22)}).text
    assert elementos(con_error, "#error-de-la-subida")  # sí salió el error

    for pagina in (sin_error, con_error):
        tope = _texto(elemento(pagina, "#tope-de-la-subida"))
        assert tope == "A lo más 20 comprobantes por subida, contando los de cada ZIP."
        assert "50" not in tope


def principales(html: str) -> list[str]:
    """El texto de cada botón principal (`boton` sin modificador) del contenido: DESIGN.md pide
    uno por pantalla."""
    contenido = elemento(html, "#contenido")
    return [
        _texto(texto)
        for clases, texto in re.findall(
            r'<(?:button|a|summary)\b[^>]*class="([^"]*)"[^>]*>(.*?)</(?:button|a|summary)>',
            contenido,
            re.S,
        )
        if "boton" in clases.split() and not any(c.startswith("boton--") for c in clases.split())
    ]


def test_un_solo_boton_principal_con_token_y_sin_el(client, admin, demo):
    client.force_login(admin)

    assert principales(client.get(reverse(URL)).text) == ["Subir"]  # sin token
    client.post(reverse("compras:generar_token_del_script"))
    assert principales(client.get(reverse(URL)).text) == ["Subir"]  # con token


def test_sin_elegir_archivos_no_se_sube_nada(client, admin, demo, archivos_en_memoria):
    client.force_login(admin)
    antes = Cambio.objects.count()

    respuesta = client.post(reverse(URL), {})

    assert respuesta.status_code == 200
    assert "Elige al menos un XML" in elemento(respuesta.text, "#subir-facturas")
    assert not elementos(respuesta.text, "[data-resultado]")
    assert Cambio.objects.count() == antes
    # Con un archivo, la misma pantalla sí sube y dice qué pasó (control).
    respuesta = client.post(reverse(URL), {"xml": [_xml("A1532.xml", INGRESO)]})
    assert len(elementos(respuesta.text, "[data-resultado]")) == 1
    assert Cambio.objects.count() == antes + 1
