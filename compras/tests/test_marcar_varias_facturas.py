"""Marcar varias facturas en «Ligar facturas al pedido» (ticket #136 de la spec #129): la suma de
lo marcado y el texto del botón, que el servidor calcula con todas las marcadas juntas y manda en
la respuesta parcial de las casillas (htmx) o, sin JavaScript, en la pantalla que repinta
«Comparar las marcadas». Los datos son los del ticket (`compras.tests.marcar_varias`).

Lo que pasa en el navegador (que la página no se vuelve a pedir y la regla de «petición en curso»)
está en `test_marcar_varias_facturas_en_navegador.py`."""

import re
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.conf import settings
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras.models import Comprobante, ConceptoDelComprobante, SituacionDeLaFactura
from compras.tests.marcar_varias import encinal
from cuentas.models import FormularioEnviado
from cuentas.tests.montos import MENOS, muestra_monto
from obras.tests.utiles import crear_usuario
from tests.elementos import elemento, elementos, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PLANTILLAS = Path(settings.BASE_DIR) / "compras" / "templates" / "compras"


@pytest.fixture
def c():
    return encinal()


def _seleccion(marcadas=(), desplegadas=()) -> dict[str, list[int]]:
    return {"marcada": [f.pk for f in marcadas], "desplegada": [f.pk for f in desplegadas]}


def _parcial(client, quien, pedido, marcadas=(), desplegadas=()):
    """La respuesta parcial de las casillas, como la pide htmx: con la selección del formulario."""
    client.force_login(quien)
    return client.get(
        reverse("compras:marcadas_al_ligar", args=[pedido.pk]),
        _seleccion(marcadas, desplegadas),
        headers={"HX-Request": "true"},
    )


def _pantalla(client, quien, pedido, marcadas=(), desplegadas=()):
    """La pantalla con la selección en la dirección, como la deja «Comparar las marcadas»."""
    client.force_login(quien)
    return client.get(
        reverse("compras:ligar_facturas", args=[pedido.pk]), _seleccion(marcadas, desplegadas)
    )


def _html(respuesta) -> str:
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _suma(html: str) -> dict[str, str | None]:
    """Los renglones de la suma de lo marcado (None el que no sale) y el texto del botón."""
    suma = elemento(html, "[data-suma]")

    def renglon(cual: str) -> str | None:
        hay = elementos(suma, f"[data-renglon={cual}]")
        return texto(hay[0]) if hay else None

    boton = elementos(html, "[data-ligar-marcadas]")
    return {
        "falta": renglon("falta"),
        "egresos": renglon("egresos"),
        "recibido": renglon("recibido"),
        "boton": texto(boton[0]) if boton else None,
    }


def _del_parcial(client, c, pedido, *folios) -> dict[str, str | None]:
    return _suma(_html(_parcial(client, c.tomas, pedido, c.f(*folios))))


# Al marcar o desmarcar, el servidor devuelve la suma y el botón con todas las marcadas juntas.


def test_la_respuesta_parcial_ya_trae_escritas_las_cifras_y_el_boton(client, c):
    html = _html(_parcial(client, c.tomas, c.pe412, c.f("BV-1310", "BV-1311")))

    assert "$1,160.00" in texto(elemento(html, "[data-suma]"))
    assert texto(elemento(html, "[data-ligar-marcadas]")) == "Ligar 2 facturas"


def test_la_respuesta_parcial_no_trae_las_filas_de_las_candidatas(client, c):
    html = _html(_parcial(client, c.tomas, c.pe412, c.f("BV-1310", "BV-1311")))

    assert not elementos(html, "[data-candidata]")
    assert elementos(html, "[data-suma]")  # control: sí trae la suma


def test_suma_el_importe_con_iva_y_no_el_total_que_descuenta_lo_retenido(client, c):
    suma = _del_parcial(client, c, c.pe412, "BV-1310")

    assert suma["falta"] == "falta por facturar $8,400.00"  # y no $8,525.00
    assert suma["boton"] == "Ligar 1 factura"


def test_la_respuesta_parcial_deja_la_seleccion_en_la_direccion(client, c):
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    respuesta = _parcial(client, c.tomas, c.pe412, [bv1311], desplegadas=[bv1310])

    direccion = urlsplit(respuesta.headers["HX-Replace-Url"])
    assert direccion.path == reverse("compras:ligar_facturas", args=[c.pe412.pk])
    assert parse_qsl(direccion.query) == [
        ("marcada", str(bv1311.pk)),
        ("desplegada", str(bv1310.pk)),
    ]


def _filas(html: str) -> list[tuple[str, str]]:
    """Cada candidata, en su orden, con su leyenda «Con esta factura»."""
    return [
        (texto(elemento(fila, "[data-folio]")), texto(elemento(fila, "[data-con-esta-factura]")))
        for fila in elementos(elemento(html, "[data-candidatas]"), "[data-fila]")
        if elementos(fila, "[data-con-esta-factura]")
    ]


def test_marcar_no_cambia_las_leyendas_ni_el_orden_de_las_candidatas(client, c):
    al_abrir = _filas(_html(_pantalla(client, c.tomas, c.pe412)))
    con_las_dos = _filas(_html(_pantalla(client, c.tomas, c.pe412, c.f("BV-1310", "BV-1311"))))

    assert con_las_dos == al_abrir
    leyendas = dict(con_las_dos)
    # NC-9 no resta en la fila de ninguna sola.
    assert leyendas["BV-1310"] == "Con esta factura: parcial: faltarían $8,400.00"
    assert leyendas["BV-1311"] == "Con esta factura: parcial: faltarían $11,600.00"


def test_las_que_no_son_candidatas_no_cuentan(client, c):
    """Un pk que no es candidata (el egreso NC-9) se ignora: la suma es la de BV-1310 sola."""
    bv1310, nc9 = c.f("BV-1310", "NC-9")

    suma = _suma(_html(_parcial(client, c.tomas, c.pe412, [bv1310, nc9])))

    assert (suma["falta"], suma["boton"]) == ("falta por facturar $8,400.00", "Ligar 1 factura")


# La suma cuenta los egresos que empezarían a restar con lo marcado.


@pytest.mark.parametrize(
    ("pedido", "folios", "falta", "egresos"),
    [
        ("pe412", ("BV-1311",), "$11,600.00", None),
        ("pe412", ("BV-1310",), "$8,400.00", None),  # a NC-9 le falta BV-1311
        ("pe412", ("BV-1310", "BV-1311"), "$1,160.00", f"con el egreso NC-9 de {MENOS}$1,160.00"),
        ("pe414", ("BV-1330",), "$3,712.00", f"con el egreso NC-14 de {MENOS}$232.00"),
    ],
    ids=["BV-1311", "BV-1310", "BV-1310-y-BV-1311", "PE-414-BV-1330"],
)
def test_la_suma_cuenta_los_egresos_que_empezarian_a_restar(
    client, c, pedido, folios, falta, egresos
):
    suma = _del_parcial(client, c, getattr(c, pedido), *folios)

    assert suma["falta"] == f"falta por facturar {falta}"
    assert suma["egresos"] == egresos


def test_al_desmarcar_el_egreso_ya_no_sale_en_la_suma(client, c):
    con_las_dos = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1311")
    sin_bv1311 = _del_parcial(client, c, c.pe412, "BV-1310")

    assert con_las_dos["egresos"] == f"con el egreso NC-9 de {MENOS}$1,160.00"  # control
    assert sin_bv1311["falta"] == "falta por facturar $8,400.00"
    assert sin_bv1311["egresos"] is None


# La suma se lee también contra lo recibido, con la regla del encabezado.


@pytest.mark.parametrize(
    ("pedido", "folios", "recibido"),
    [
        ("pe412", ("BV-1310",), "contra lo recibido: falta $3,480.00"),
        ("pe412", ("BV-1310", "BV-1311"), "Facturado mayor que lo recibido por $3,760.00"),
        ("pe413", ("BV-1320",), "sin recepciones"),
        # Tuvo recepciones, aunque se devolviera todo: dice la cifra.
        ("pe414", ("BV-1330",), "Facturado mayor que lo recibido por $2,088.00"),
    ],
    ids=["BV-1310", "BV-1310-y-BV-1311", "PE-413-sin-recepciones", "PE-414-todo-devuelto"],
)
def test_la_suma_contra_lo_recibido(client, c, pedido, folios, recibido):
    """En la respuesta parcial de las casillas y en la pantalla que se abre con esas marcadas en la
    dirección (como la deja «Comparar las marcadas»)."""
    pedido = getattr(c, pedido)

    assert _del_parcial(client, c, pedido, *folios)["recibido"] == recibido
    assert _suma(_html(_pantalla(client, c.tomas, pedido, c.f(*folios))))["recibido"] == recibido


def test_sin_recepciones_dice_tambien_la_falta_por_facturar(client, c):
    suma = _del_parcial(client, c, c.pe413, "BV-1320")

    assert (suma["recibido"], suma["falta"]) == (
        "sin recepciones",
        "falta por facturar $3,000.00",
    )


@pytest.mark.parametrize(
    ("otra", "recibido", "falta"),
    [
        ("BV-1316", "Facturado mayor que lo recibido por $1.01", "$4,918.99"),
        ("BV-1315", "contra lo recibido: igual", "$4,919.00"),
        ("BV-1325", "contra lo recibido: igual", "$4,919.50"),
        ("BV-1319", "contra lo recibido: igual", "$4,920.50"),
        ("BV-1317", "contra lo recibido: igual", "$4,921.00"),
        ("BV-1318", "contra lo recibido: falta $1.01", "$4,921.01"),
    ],
)
def test_los_bordes_del_peso_contra_lo_recibido(client, c, otra, recibido, falta):
    """Contra el recibido neto de $15,080.00 del PE-412, con BV-1310 ($11,600.00) y una más."""
    suma = _del_parcial(client, c, c.pe412, "BV-1310", otra)

    assert suma["recibido"] == recibido
    assert suma["falta"] == f"falta por facturar {falta}"


def test_lo_recibido_no_cuenta_para_el_boton(client, c):
    """Con BV-1310 y BV-1316 rebasan lo recibido por $1.01, pero la falta queda en $4,918.99."""
    suma = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1316")

    assert suma["recibido"] == "Facturado mayor que lo recibido por $1.01"
    assert suma["boton"] == "Ligar 2 facturas"


def test_el_igual_de_la_falta_no_viene_de_lo_recibido(client, c):
    """El PE-413 no tuvo recepciones: el «igual» es contra la falta por facturar."""
    suma = _del_parcial(client, c, c.pe413, "BV-1320", "BV-1322")

    assert suma["falta"] == "falta por facturar: igual"
    assert suma["recibido"] == "sin recepciones"
    assert suma["boton"] == "Ligar 2 facturas (igual)"


# El botón dice cuántas se ligan y cómo dejan la falta por facturar.


@pytest.mark.parametrize(
    ("folios", "boton", "falta"),
    [
        (("BV-1320",), "Ligar 1 factura", "falta por facturar $3,000.00"),
        (("BV-1331",), "Ligar 1 factura (igual)", "falta por facturar: igual"),
        (
            ("BV-1320", "BV-1321"),
            "Ligar 2 facturas (rebasan por $2,320.00)",
            f"falta por facturar {MENOS}$2,320.00",
        ),
        # Bordes, con BV-1320 ($7,000.00) y una más, contra la falta de $10,000.00.
        (
            ("BV-1320", "BV-1323"),
            "Ligar 2 facturas (rebasan por $1.01)",
            f"falta por facturar {MENOS}$1.01",
        ),
        (("BV-1320", "BV-1322"), "Ligar 2 facturas (igual)", "falta por facturar: igual"),
        (("BV-1320", "BV-1326"), "Ligar 2 facturas (igual)", "falta por facturar: igual"),
        (("BV-1320", "BV-1327"), "Ligar 2 facturas (igual)", "falta por facturar: igual"),
        (("BV-1320", "BV-1328"), "Ligar 2 facturas (igual)", "falta por facturar: igual"),
        (("BV-1320", "BV-1329"), "Ligar 2 facturas", "falta por facturar $1.01"),
    ],
    ids=[
        "BV-1320-falta-3000",
        "BV-1331-falta-0.50",
        "rebasan-2320",
        "rebasan-1.01",
        "igual-a-menos-1",
        "igual-a-menos-0.50",
        "igual-a-0.50",
        "igual-a-1",
        "falta-1.01",
    ],
)
def test_el_boton_y_la_falta_por_facturar_del_pe413(client, c, folios, boton, falta):
    suma = _del_parcial(client, c, c.pe413, *folios)

    assert suma["boton"] == boton
    assert suma["falta"] == falta


def test_rebasar_lo_recibido_no_es_rebasar_la_falta(client, c):
    """BV-1310 y BV-1311 rebasan lo recibido por $3,760.00, pero la falta queda en $1,160.00."""
    suma = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1311")

    assert suma["recibido"] == "Facturado mayor que lo recibido por $3,760.00"  # control
    assert suma["boton"] == "Ligar 2 facturas"


def test_el_boton_cuenta_el_egreso_que_empieza_a_restar(client, c):
    """$23,481.00 menos NC-9 ($1,160.00) deja la falta en -$2,321.00; sin NC-9 diría $3,481.00."""
    suma = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1311", "BV-1315")

    assert suma["boton"] == "Ligar 3 facturas (rebasan por $2,321.00)"


def test_con_una_sola_rebasa_en_singular(client, c):
    """Con BV-1331 ($9,999.50) sola en el PE-414 (falta $5,800.00) rebasa por $4,199.50."""
    assert _del_parcial(client, c, c.pe414, "BV-1331")["boton"] == (
        "Ligar 1 factura (rebasa por $4,199.50)"
    )


# Una factura en otra moneda se marca con las de pesos, no entra a la suma y el botón lo dice.


def test_la_de_otra_moneda_no_entra_a_la_suma_y_el_boton_lo_dice(client, c):
    sin_usd = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1311")
    con_usd = _del_parcial(client, c, c.pe412, "BV-1310", "BV-1311", "BV-1314")

    assert con_usd["boton"] == "Ligar 3 facturas (1 en USD, que no se suma)"
    assert con_usd["falta"] == sin_usd["falta"] == "falta por facturar $1,160.00"


def test_la_de_otra_moneda_sola(client, c):
    suma = _del_parcial(client, c, c.pe412, "BV-1314")

    assert suma["boton"] == "Ligar 1 factura (1 en USD, que no se suma)"
    assert suma["falta"] == "falta por facturar $20,000.00"


@pytest.mark.parametrize(
    ("folios", "boton"),
    [
        (
            ("BV-1320", "BV-1321", "BV-1324"),
            "Ligar 3 facturas (rebasan por $2,320.00; 1 en USD, que no se suma)",
        ),
        (("BV-1320", "BV-1322", "BV-1324"), "Ligar 3 facturas (igual; 1 en USD, que no se suma)"),
    ],
    ids=["con-rebasan", "con-igual"],
)
def test_la_de_otra_moneda_va_tras_un_punto_y_coma(client, c, folios, boton):
    suma = _del_parcial(client, c, c.pe413, *folios)

    assert suma["boton"] == boton
    if "igual" in boton:  # la misma falta que sin BV-1324: -$1.00
        assert suma["falta"] == "falta por facturar: igual"


def test_dos_de_otra_moneda_no_se_suman(client, c):
    suma = _del_parcial(client, c, c.pe413, "BV-1320", "BV-1314", "BV-1324")

    assert suma["boton"] == "Ligar 3 facturas (2 en USD, que no se suman)"


# Sin JavaScript, «Comparar las marcadas» repinta la pantalla con la selección.


def _comparar(navegador, c, marcadas, *, sin=(), **seleccion):
    """Abre la pantalla de PE-412 con `seleccion` en la dirección, marca `marcadas` y pulsa
    «Comparar las marcadas»: envía lo que manda el formulario de las casillas (sin los campos de
    `sin`) con el método y a la dirección de ese botón."""
    html = _html(navegador.get(reverse("compras:ligar_facturas", args=[c.pe412.pk]), seleccion))
    metodo, direccion = a_donde_envia(html, "[data-seleccion]", "[data-comparar]")
    envio = como_datos(lo_que_manda(html, "[data-seleccion]")) | {
        "marcada": [f.pk for f in marcadas]
    }
    return getattr(navegador, metodo)(direccion, {k: v for k, v in envio.items() if k not in sin})


def test_comparar_las_marcadas_es_un_boton_del_formulario_de_las_casillas(client, c):
    html = _html(_pantalla(client, c.tomas, c.pe412))

    formulario = elemento(html, "[data-seleccion]")
    comparar = elemento(formulario, "[data-comparar]")
    assert texto(comparar) == "Comparar las marcadas"
    assert 'type="submit"' in comparar
    casilla = elemento(formulario, f"[data-candidata={c.f('BV-1310')[0].pk}]")
    assert 'name="marcada"' in casilla and f'value="{c.f("BV-1310")[0].pk}"' in casilla


def test_comparar_las_marcadas_vuelve_con_solo_la_seleccion_en_la_direccion(c):
    """El formulario de las casillas lleva sus tokens y la huella: por eso «Comparar las
    marcadas» envía por POST, y lo que queda en la dirección es solo la selección."""
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(c.tomas)
    bv1310, bv1311, bv1315 = c.f("BV-1310", "BV-1311", "BV-1315")

    respuesta = _comparar(navegador, c, [bv1311, bv1310], desplegada=[bv1315.pk], lineas="todas")

    assert respuesta.status_code == 302
    pantalla = reverse("compras:ligar_facturas", args=[c.pe412.pk])
    assert respuesta["Location"] == (
        f"{pantalla}?marcada={bv1310.pk}&marcada={bv1311.pk}&desplegada={bv1315.pk}&lineas=todas"
    )
    # Sin el token contra la falsificación no pasa (control: el envío de arriba lo llevaba).
    sin_token = _comparar(navegador, c, [bv1310], sin=("csrfmiddlewaretoken",))
    assert sin_token.status_code == 403


def test_comparar_las_marcadas_no_liga_ni_consulta_ni_gasta_el_formulario(
    client, c, sat_en_memoria
):
    client.force_login(c.tomas)
    marcadas = c.f("BV-1310", "BV-1311")

    respuesta = _comparar(client, c, marcadas)

    assert respuesta.status_code == 302
    assert not Comprobante.objects.filter(situacion=SituacionDeLaFactura.LIGADA).exists()
    assert sat_en_memoria.expresiones == []
    assert not FormularioEnviado.objects.exists()
    # Control: la pantalla a la que vuelve sí trae la suma de las dos.
    assert _suma(_html(client.get(respuesta["Location"])))["boton"] == "Ligar 2 facturas"


def test_comparar_las_marcadas_ignora_las_que_no_son_candidatas(client, c):
    client.force_login(c.tomas)
    (bv1310,) = c.f("BV-1310")
    nc9 = c.f("NC-9")[0]  # un egreso: no es candidata

    respuesta = _comparar(client, c, [bv1310, nc9])

    pantalla = reverse("compras:ligar_facturas", args=[c.pe412.pk])
    assert respuesta["Location"] == f"{pantalla}?marcada={bv1310.pk}"


def _lee_los_conceptos(consultas) -> bool:
    tabla = ConceptoDelComprobante._meta.db_table
    return any(tabla in consulta["sql"] for consulta in consultas)


def test_comparar_las_marcadas_no_lee_los_conceptos_de_las_candidatas(client, c):
    """Solo arma una dirección con sus pk: los conceptos los lee la pantalla a la que vuelve."""
    client.force_login(c.tomas)
    comparar = reverse("compras:comparar_las_marcadas", args=[c.pe412.pk])

    with CaptureQueriesContext(connection) as al_comparar:
        respuesta = client.post(comparar, {"marcada": [f.pk for f in c.f("BV-1310", "BV-1311")]})
    with CaptureQueriesContext(connection) as al_volver:
        _html(client.get(respuesta["Location"]))

    assert not _lee_los_conceptos(al_comparar)
    assert _lee_los_conceptos(al_volver)  # control: la pantalla sí


def _cancelar_en_el_sat(*facturas) -> None:
    """El SAT las reporta canceladas, como tras «Revisar estatus» en la bandeja de facturas."""
    Comprobante.objects.filter(pk__in=[f.pk for f in facturas]).update(
        estado=estatus.CANCELADO, consultado_en=timezone.now()
    )


def test_comparar_las_marcadas_conserva_a_la_marcada_que_ya_no_se_liga(client, c):
    """Tomás abre la pantalla con BV-1310 y BV-1311 marcadas y BV-1315 desplegada; el SAT reporta
    canceladas a BV-1311 y a BV-1315, y pulsa «Comparar las marcadas»: la marcada se queda, con su
    motivo; la desplegada sin marcar ya no es candidata."""
    client.force_login(c.tomas)
    bv1310, bv1311, bv1315 = c.f("BV-1310", "BV-1311", "BV-1315")
    pantalla = reverse("compras:ligar_facturas", args=[c.pe412.pk])
    abierta = _html(
        client.get(pantalla, {"marcada": [bv1310.pk, bv1311.pk], "desplegada": [bv1315.pk]})
    )
    metodo, direccion = a_donde_envia(abierta, "[data-seleccion]", "[data-comparar]")
    envio = como_datos(lo_que_manda(abierta, "[data-seleccion]"))
    assert envio["desplegada"] == [str(bv1315.pk)]  # control: el formulario sí la lleva
    _cancelar_en_el_sat(bv1311, bv1315)

    respuesta = getattr(client, metodo)(direccion, envio)

    assert respuesta["Location"] == f"{pantalla}?marcada={bv1310.pk}&marcada={bv1311.pk}"
    html = _html(client.get(respuesta["Location"]))
    assert _marcada(html, bv1311)
    assert texto(
        elemento(elemento(html, f"[data-candidata={bv1311.pk}]"), "[data-ya-no-se-liga]")
    ) == ("La factura BV-1311 está cancelada en el SAT: ya no se liga.")
    assert not elementos(html, f"[data-candidata={bv1315.pk}]")


def test_comparar_las_marcadas_solo_lo_pulsa_quien_liga(client, c):
    comparar = reverse("compras:comparar_las_marcadas", args=[c.pe412.pk])
    envio = {"marcada": [c.f("BV-1310")[0].pk]}

    client.force_login(c.ines)  # administradora sin rol: ve la pantalla en solo lectura
    assert client.post(comparar, envio).status_code == 403
    client.force_login(crear_usuario("ximena"))  # sin rol en la obra
    assert client.post(comparar, envio).status_code == 404
    client.force_login(c.tomas)
    assert client.post(comparar, envio).status_code == 302  # control
    assert client.get(comparar, envio).status_code == 405  # la selección no llega por GET


def _marcada(html: str, factura) -> bool:
    casilla = elemento(elemento(html, f"[data-candidata={factura.pk}]"), "[data-casilla]")
    return " checked" in casilla


def test_comparar_las_marcadas_da_la_misma_suma_que_la_respuesta_parcial(client, c):
    bv1310, bv1311 = marcadas = c.f("BV-1310", "BV-1311")
    pantalla = _html(_pantalla(client, c.tomas, c.pe412, marcadas))
    parcial = _html(_parcial(client, c.tomas, c.pe412, marcadas))

    assert _marcada(pantalla, bv1310) and _marcada(pantalla, bv1311)
    assert (
        _suma(pantalla)
        == _suma(parcial)
        == {
            "falta": "falta por facturar $1,160.00",
            "egresos": f"con el egreso NC-9 de {MENOS}$1,160.00",
            "recibido": "Facturado mayor que lo recibido por $3,760.00",
            "boton": "Ligar 2 facturas",
        }
    )


def test_comparar_conserva_la_desplegada_sin_marcar(client, c):
    bv1310, bv1311 = c.f("BV-1310", "BV-1311")
    html = _html(_pantalla(client, c.tomas, c.pe412, [bv1311], desplegadas=[bv1310]))

    fila = elemento(html, f"[data-candidata={bv1310.pk}]")
    assert "data-desplegada" in fila[: fila.index(">")]
    assert not _marcada(html, bv1310)
    assert _marcada(html, bv1311)  # control
    assert _suma(html)["falta"] == "falta por facturar $11,600.00"


# La pantalla no propone combinaciones ni marca hasta completar lo que falta.


def test_al_abrir_no_hay_ninguna_marcada_ni_combinaciones(client, c):
    html = _html(_pantalla(client, c.tomas, c.pe413))

    assert not [f for f in c.f("BV-1320", "BV-1322", "BV-1331") if _marcada(html, f)]
    assert " checked" not in elemento(html, "[data-candidatas]")
    assert texto(elemento(html, "[data-suma]")) == "Marca las facturas que vas a ligar."
    assert not elementos(html, "[data-ligar-marcadas]")
    pagina = texto(html).lower()
    for propuesta in ("completar", "combinaci"):
        assert propuesta not in pagina
    assert texto(elemento(html, "[data-comparar]")) == "Comparar las marcadas"  # control


# La pantalla carga htmx ella misma, con defer, sin hx-on.

_HTMX = re.compile(r'<script src="[^"]*/js/htmx-2\.0\.11\.min\.js" defer></script>')


def test_la_pantalla_carga_htmx_con_defer_y_la_bandeja_no(client, c):
    pantalla = _html(_pantalla(client, c.tomas, c.pe412))
    client.force_login(c.tomas)
    bandeja = _html(client.get(reverse("compras:facturas"), {"pestana": "por_ligar"}))

    assert _HTMX.search(pantalla)
    assert "htmx-2.0.11" not in bandeja
    assert "BV-1310" in bandeja  # control: la bandeja abrió con sus facturas


_HX_ON = re.compile(r"\shx-on[\w:.-]*\s*=")  # el atributo, con o sin su evento (hx-on:click=)


def test_las_plantillas_de_la_pantalla_no_usan_hx_on():
    assert _HX_ON.search('<button hx-on:click="alert(1)">')  # control: la expresión lo reconoce
    for nombre in ("ligar_facturas.html", "_lo_marcado.html"):
        assert not _HX_ON.search((PLANTILLAS / nombre).read_text(encoding="utf-8"))
    # Control: la pantalla sí pide con htmx.
    assert "hx-get=" in (PLANTILLAS / "ligar_facturas.html").read_text(encoding="utf-8")


def test_el_formulario_pide_la_respuesta_parcial_al_cambiar_una_casilla(client, c):
    formulario = elemento(_html(_pantalla(client, c.tomas, c.pe412)), "[data-seleccion]")
    apertura = formulario[: formulario.index(">") + 1]

    assert f'hx-get="{reverse("compras:marcadas_al_ligar", args=[c.pe412.pk])}"' in apertura
    assert 'hx-trigger="change"' in apertura and 'hx-target="#lo-marcado"' in apertura
    assert elementos(formulario, "#lo-marcado")


# Los montos de la suma solo llegan a quien ve costos en la obra del pedido.


def test_los_montos_de_la_respuesta_parcial_solo_llegan_a_quien_liga(client, c):
    marcadas = c.f("BV-1310", "BV-1311")
    de_tomas = _parcial(client, c.tomas, c.pe412, marcadas)
    de_ines = _parcial(client, c.ines, c.pe412, marcadas)

    for monto in (D("1160.00"), D("3760.00")):
        assert muestra_monto(de_tomas, monto)
        assert not muestra_monto(de_ines, monto)


def test_los_montos_de_la_pantalla_con_la_seleccion_solo_llegan_a_quien_liga(client, c):
    marcadas = c.f("BV-1310", "BV-1311")
    de_tomas = _pantalla(client, c.tomas, c.pe412, marcadas)
    de_ines = _pantalla(client, c.ines, c.pe412, marcadas)

    assert de_ines.status_code == 200  # la ve en solo lectura
    for monto in (D("1160.00"), D("3760.00")):
        assert muestra_monto(de_tomas, monto)
        assert not muestra_monto(de_ines, monto)
    # Ni siquiera llegan a su plantilla.
    assert de_ines.context["lo_marcado"] is None
    assert de_tomas.context["lo_marcado"] is not None  # control


def test_la_respuesta_parcial_contesta_403_a_quien_solo_ve_la_pantalla(client, c):
    assert _parcial(client, c.ines, c.pe412, c.f("BV-1310")).status_code == 403
    assert _parcial(client, c.tomas, c.pe412, c.f("BV-1310")).status_code == 200  # control


# La respuesta parcial corre en un número fijo de consultas.


def _consultas(client, quien, pedido, marcadas) -> int:
    client.force_login(quien)
    url = reverse("compras:marcadas_al_ligar", args=[pedido.pk])
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url, _seleccion(marcadas))
    assert respuesta.status_code == 200
    return len(consultas)


def test_la_respuesta_parcial_corre_en_un_numero_fijo_de_consultas(client, c):
    """Con 2 y con 12 marcadas, cada una con un egreso propio que empezaría a restar."""
    propias = []
    for n in range(12):
        folio = f"BV-14{n:02d}"
        propias.append(c.factura(folio, f"{100 + n}.00", 23))
        c.egreso(f"NC-4{n:02d}", "11.60", 24, acredita=(folio,))

    con_2 = _consultas(client, c.tomas, c.pe413, propias[:2])
    con_12 = _consultas(client, c.tomas, c.pe413, propias)

    assert con_12 == con_2
    # Control: las 12 sí entraron a la suma, cada una con su egreso.
    suma = _suma(_html(_parcial(client, c.tomas, c.pe413, propias)))
    assert suma["boton"] == "Ligar 12 facturas"
    assert suma["egresos"].count("NC-4") == 12


def _consultas_de_la_pantalla(client, quien, pedido, marcadas) -> int:
    client.force_login(quien)
    url = reverse("compras:ligar_facturas", args=[pedido.pk])
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url, _seleccion(marcadas))
    assert respuesta.status_code == 200
    return len(consultas)


def test_la_pantalla_con_las_marcadas_corre_en_un_numero_fijo_de_consultas(client, c):
    """La pantalla entera con 2 y con 12 marcadas en la dirección (como la deja «Comparar las
    marcadas»), cada una con un egreso propio que empezaría a restar."""
    propias = []
    for n in range(12):
        folio = f"BV-14{n:02d}"
        propias.append(c.factura(folio, f"{100 + n}.00", 23))
        c.egreso(f"NC-4{n:02d}", "11.60", 24, acredita=(folio,))

    con_2 = _consultas_de_la_pantalla(client, c.tomas, c.pe413, propias[:2])
    con_12 = _consultas_de_la_pantalla(client, c.tomas, c.pe413, propias)

    assert con_12 == con_2
    # Control: las 12 sí entraron a la suma, cada una con su egreso.
    suma = _suma(_html(_pantalla(client, c.tomas, c.pe413, propias)))
    assert suma["boton"] == "Ligar 12 facturas"
    assert suma["egresos"].count("NC-4") == 12
