"""La pantalla para mover las fechas de un documento de lo por pagar (#47): lo que la consulta no
ve. Contabilidad llega a ella desde su renglón y mueve ahí el vencimiento y la programada; a lo por
facturar solo la programada. Quien no tiene «Registrar pagos» en la obra del documento no ve cómo
moverlas, y un envío armado a mano se rechaza.

Los datos están en `pagos.tests.casos_de_las_fechas`; el reloj, quieto el miércoles 4 nov.
"""

import pytest
from django.urls import reverse

from compras import facturas
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos.tests.casos_de_las_fechas import HOY, Fechas
from tests.a_la_hora import a_las
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

LO_POR_PAGAR = reverse("pagos:lo_por_pagar")


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    casos = Fechas(archivos_en_memoria)
    a_las(time_machine, HOY)
    return casos


@pytest.fixture
def otro(c):
    """El otro usuario de contabilidad: «Registrar pagos» en Arboleda y solo «Ver pagos» en
    Cumbres, con ver costos en las dos."""
    usuario = con_rol(
        c.admin,
        crear_usuario("otra-contabilidad"),
        c.arboleda,
        Accion.REGISTRAR_PAGOS,
        Accion.VER_COSTOS,
    )
    return con_rol(c.admin, usuario, c.cumbres, Accion.VER_PAGOS, Accion.VER_COSTOS)


def _fechas(tipo: str, documento) -> str:
    return reverse("pagos:fechas", args=[tipo, documento.pk])


def _lo_por_pagar(client, quien) -> str:
    client.force_login(quien)
    respuesta = client.get(LO_POR_PAGAR)
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(html: str, documento: str, pedido_o_contrato: str = "CA-1") -> str:
    """El único renglón cuyo documento empieza con `documento` y es de `pedido_o_contrato`."""
    (hallado,) = [
        r
        for r in elementos(html, "[data-renglon]")
        if texto(elemento(r, "[data-documento]")).startswith(documento)
        and texto(elemento(r, "[data-pedido-o-contrato]")).startswith(pedido_o_contrato)
    ]
    return hallado


def _vence_programada_y_proximidad(html: str, documento: str, de: str = "CA-1") -> tuple:
    renglon = _renglon(html, documento, de)
    return tuple(
        texto(elemento(renglon, celda))
        for celda in ("[data-vence]", "[data-programada]", "[data-proximidad]")
    )


def _mover(client, quien, url: str, que: str, fecha: str):
    client.force_login(quien)
    return client.post(url, {"que": que, "fecha": fecha})


# Desde su renglón, contabilidad llega a mover las fechas.


def test_cada_renglon_liga_a_mover_sus_fechas(client, c):
    html = _lo_por_pagar(client, c.contabilidad)

    def liga(documento, de="CA-1"):
        return elemento(_renglon(html, documento, de), "[data-mover-fechas]")

    assert f'href="{_fechas("factura", c.fa)}"' in liga("Factura F1")
    assert f'href="{_fechas("por-facturar", c.ca1)}"' in liga("Por facturar")
    assert f'href="{_fechas("estimacion", c.e2)}"' in liga("Estimación de subcontrato 2", "C-1")
    assert f'href="{_fechas("anticipo", c.a2)}"' in liga(
        "Anticipo al contratista del 10 Nov 2026", "C-1"
    )


@pytest.mark.parametrize(
    ("tipo", "cual", "titulo"),
    [
        ("estimacion", "e2", "Estimación de subcontrato 2 del contrato C-1"),
        ("anticipo", "a2", "Anticipo al contratista del 10 Nov 2026 del contrato C-1"),
        ("factura", "fa", "Factura F1 del pedido CA-1"),
    ],
    ids=["la-estimacion", "el-anticipo", "la-factura"],
)
def test_la_pantalla_nombra_el_documento_como_el_glosario(client, c, tipo, cual, titulo):
    client.force_login(c.contabilidad)
    respuesta = client.get(_fechas(tipo, getattr(c, cual)))

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-documento]")) == titulo


def test_contabilidad_mueve_el_vencimiento_de_fa_y_deja_de_estar_vencida(client, c):
    assert _vence_programada_y_proximidad(_lo_por_pagar(client, c.contabilidad), "Factura F1") == (
        "31 Oct 2026",
        "31 Oct 2026",
        "Vencido",
    )

    respuesta = _mover(
        client, c.contabilidad, _fechas("factura", c.fa), "vencimiento", "2026-11-20"
    )

    assert respuesta.status_code == 302
    html = _lo_por_pagar(client, c.contabilidad)
    assert _vence_programada_y_proximidad(html, "Factura F1") == (
        "20 Nov 2026 era 31 Oct",
        "20 Nov 2026",
        "Después",
    )


def test_bajo_vence_solo_la_movida_dice_cual_era(client, c):
    """La calculada sale tenue bajo la puesta; una programada puesta no toca lo pactado, y quien
    vuelve a poner la calculada ya no la mueve."""
    f1 = _fechas("factura", c.fa)
    _mover(client, c.contabilidad, f1, "programada", "2026-11-12")
    assert elementos(_lo_por_pagar(client, c.contabilidad), "[data-vencia]") == []

    _mover(client, c.contabilidad, f1, "vencimiento", "2027-01-08")
    html = _lo_por_pagar(client, c.contabilidad)
    (vencia,) = elementos(html, "[data-vencia]")
    # De otro año, con su año.
    assert texto(vencia) == "era 31 Oct 2026"
    assert vencia in _renglon(html, "Factura F1")

    _mover(client, c.contabilidad, f1, "vencimiento", "2026-10-31")
    assert elementos(_lo_por_pagar(client, c.contabilidad), "[data-vencia]") == []


def test_primero_se_ofrece_la_programada_y_el_vencimiento_dice_cuando_se_cambia(client, c):
    client.force_login(c.contabilidad)
    html = client.get(_fechas("factura", c.fa)).text

    programada = elemento(html, "[data-mover-programada]")
    vencimiento = elemento(html, "[data-mover-vencimiento]")
    assert html.index(programada) < html.index(vencimiento)
    # El botón principal de la pantalla es el de todos los días.
    assert '<button type="submit" class="boton">Cambiar la programada</button>' in programada
    assert (
        '<button type="submit" class="boton boton--secundario">Cambiar el vencimiento</button>'
        in vencimiento
    )
    nota = "Solo si el proveedor dio otra fecha: deja de verse como vencida."
    assert nota in texto(vencimiento)
    assert nota not in texto(programada)


def test_en_un_contrato_el_vencimiento_lo_cambia_su_contratista(client, c):
    client.force_login(c.contabilidad)

    estimacion = client.get(_fechas("estimacion", c.e2)).text
    anticipo = client.get(_fechas("anticipo", c.a2)).text

    assert "Solo si el contratista dio otra fecha: deja de verse como vencida." in texto(
        elemento(estimacion, "[data-mover-vencimiento]")
    )
    assert "Solo si el contratista dio otra fecha: deja de verse como vencido." in texto(
        elemento(anticipo, "[data-mover-vencimiento]")
    )


def test_la_pantalla_dice_la_fecha_puesta_quien_la_puso_y_cuando(client, c):
    _mover(client, c.contabilidad, _fechas("factura", c.fa), "vencimiento", "2026-11-20")

    respuesta = client.get(_fechas("factura", c.fa))

    assert texto(elemento(respuesta.text, "[data-mensajes]")) == (
        "Fecha de vencimiento movida al 20/11/2026."
    )
    vence = texto(elemento(respuesta.text, "[data-vencimiento]"))
    assert "20 Nov 2026" in vence
    assert "calculada: 31 Oct 2026" in vence
    assert f"Puesta por {c.contabilidad} el 4 Nov 2026" in vence
    # Control: la programada nadie la puso; sigue al vencimiento.
    programada = texto(elemento(respuesta.text, "[data-programada]"))
    assert "20 Nov 2026" in programada
    assert "Puesta por" not in programada


def test_contabilidad_mueve_la_programada_de_fd_sin_tocar_su_vencimiento(client, c):
    _mover(client, c.contabilidad, _fechas("factura", c.fd), "programada", "2026-11-06")

    assert _vence_programada_y_proximidad(_lo_por_pagar(client, c.contabilidad), "Factura F4") == (
        "19 Nov 2026",
        "6 Nov 2026",
        "Esta semana",
    )


# A lo por facturar solo se le pone fecha programada.


def test_a_lo_por_facturar_solo_se_le_ofrece_la_programada(client, c):
    client.force_login(c.contabilidad)
    html = client.get(_fechas("por-facturar", c.ca1)).text

    assert "data-mover-vencimiento" not in html
    assert elemento(html, "[data-mover-programada]")  # control
    # Control: a una factura sí se le ofrece el vencimiento.
    assert elemento(client.get(_fechas("factura", c.fd)).text, "[data-mover-vencimiento]")


def test_lo_por_facturar_de_ca1_programado_al_12_nov_sale_la_proxima(client, c):
    _mover(client, c.contabilidad, _fechas("por-facturar", c.ca1), "programada", "2026-11-12")

    assert _vence_programada_y_proximidad(
        _lo_por_pagar(client, c.contabilidad), "Por facturar"
    ) == (
        "—",
        "12 Nov 2026",
        "La próxima",
    )


def test_un_envio_armado_a_mano_que_le_pone_vencimiento_a_lo_por_facturar_se_rechaza(client, c):
    respuesta = _mover(
        client, c.contabilidad, _fechas("por-facturar", c.ca1), "vencimiento", "2026-10-30"
    )

    html = client.get(respuesta.url).text
    assert "Lo por facturar no tiene fecha de vencimiento" in texto(
        elemento(html, "[data-mensajes]")
    )
    assert _vence_programada_y_proximidad(
        _lo_por_pagar(client, c.contabilidad), "Por facturar"
    ) == (
        "—",
        "—",
        "Después",
    )


# Solo quien tiene «Registrar pagos» en la obra del documento mueve sus fechas.


def test_direccion_con_ver_pagos_no_ve_como_mover_las_fechas(client, c):
    html = _lo_por_pagar(client, c.direccion)

    assert "data-mover-fechas" not in html
    assert len(elementos(html, "[data-renglon]")) > 10  # control: sí ve lo por pagar
    pantalla = client.get(_fechas("factura", c.fa)).text
    assert "data-mover-vencimiento" not in pantalla
    assert "data-mover-programada" not in pantalla
    assert "31 Oct 2026" in texto(elemento(pantalla, "[data-vencimiento]"))  # control: la ve
    # Control: contabilidad sí ve cómo moverlas.
    assert len(elementos(_lo_por_pagar(client, c.contabilidad), "[data-mover-fechas]")) == 18


def test_un_envio_armado_a_mano_de_direccion_que_mueve_fa_se_rechaza_y_fa_sigue_vencida(client, c):
    respuesta = _mover(client, c.direccion, _fechas("factura", c.fa), "vencimiento", "2026-11-20")

    assert respuesta.status_code == 403
    html = _lo_por_pagar(client, c.contabilidad)
    assert _vence_programada_y_proximidad(html, "Factura F1")[2] == "Vencido"
    # Control: contabilidad sí la mueve.
    _mover(client, c.contabilidad, _fechas("factura", c.fa), "vencimiento", "2026-11-20")
    html = _lo_por_pagar(client, c.contabilidad)
    assert _vence_programada_y_proximidad(html, "Factura F1")[2] == "Después"


def test_el_otro_de_contabilidad_no_programa_lo_por_facturar_de_ci1_en_cumbres(client, c, otro):
    html = _lo_por_pagar(client, otro)
    assert "data-mover-fechas" not in _renglon(html, "Por facturar", "CI-1")
    assert elemento(_renglon(html, "Por facturar", "CA-1"), "[data-mover-fechas]")  # control

    respuesta = _mover(client, otro, _fechas("por-facturar", c.ci1), "programada", "2026-11-12")

    assert respuesta.status_code == 403
    html = _lo_por_pagar(client, otro)
    assert _vence_programada_y_proximidad(html, "Por facturar", "CI-1")[1] == "—"


def test_el_otro_de_contabilidad_si_programa_lo_por_facturar_de_ca1_en_arboleda(client, c, otro):
    respuesta = _mover(client, otro, _fechas("por-facturar", c.ca1), "programada", "2026-11-12")

    assert respuesta.status_code == 302
    html = _lo_por_pagar(client, otro)
    assert _vence_programada_y_proximidad(html, "Por facturar", "CA-1")[1] == "12 Nov 2026"


def test_quien_no_abre_pagos_en_la_obra_del_documento_recibe_403(client, c):
    client.force_login(c.almacenista)

    assert client.get(_fechas("factura", c.fa)).status_code == 403
    client.force_login(c.contabilidad)
    assert client.get(_fechas("factura", c.fa)).status_code == 200  # control


@pytest.mark.parametrize("tipo", ["pedido", "factura-sin-ligar"])
def test_un_documento_que_no_es_de_lo_por_pagar_da_404(client, c, tipo):
    facturas.desligar(c.g.compras, c.fd, c.ca1)
    client.force_login(c.contabilidad)
    url = (
        reverse("pagos:fechas", args=["pedido", c.ca1.pk])
        if tipo == "pedido"
        else _fechas("factura", c.fd)
    )

    assert client.get(url).status_code == 404
    assert client.get(_fechas("factura", c.fa)).status_code == 200  # control
