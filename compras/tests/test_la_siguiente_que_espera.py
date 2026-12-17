"""La siguiente factura por ligar es la siguiente que espera (#777): ligar, marcar «No es de
pedido» y «Saltar» pasan por encima de las canceladas en el SAT y de las sustituidas, que siguen en
la lista; y sin factura elegida, el detalle muestra la primera que espera.

A1532, A1600 y A1601, de María Rosales Gómez a Constructora Obra Demo (COD), por ligar, en ese
orden (del 1, 2 y 3 de noviembre, salvo que la prueba diga otra fecha); el pedido COD-7. La
cancelada se cancela al subirla: el SAT simulado (`sat_en_memoria`) la reporta así.
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from cfdi.memoria import CANCELADO
from compras import facturas
from compras.models import Comprobante
from compras.tests import test_ligar_facturas as ligar
from compras.tests.cfdis import factura_por, uuid_de_la_factura
from compras.tests.test_ligar_facturas import _pedido, _texto
from tests.elementos import elemento, elementos

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("rosales")]

# Los de ligar: el administrador, Real de Minas, quien liga ahí (compras), la Constructora Obra
# Demo y María Rosales Gómez, el emisor de las facturas, registrado en todas las pruebas: la
# bandeja de facturas las muestra.
admin, obra, compras, demo, rosales = (
    ligar.admin,
    ligar.obra,
    ligar.compras,
    ligar.demo,
    ligar.rosales,
)

URL = "compras:facturas"
FECHAS = {1532: "2026-11-01T10:00:00", 1600: "2026-11-02T10:00:00", 1601: "2026-11-03T10:00:00"}


@pytest.fixture
def cod7(admin, obra, rosales, demo):
    return _pedido(admin, obra, rosales, demo, 7, "17164.69")


def _subir(admin, sat, folios=(1532, 1600, 1601), canceladas=(), fechas=None) -> list:
    """Sube las facturas `folios`, por ligar; las de `canceladas`, el SAT las reporta canceladas
    al subirlas."""
    fechas = {**FECHAS, **(fechas or {})}
    for folio in canceladas:
        sat.responder(uuid_de_la_factura(folio), CANCELADO)
    resultados = facturas.subir(
        admin,
        [
            (f"A{folio}.xml", factura_por(folio, "100.00", "16.00", fecha=fechas[folio]))
            for folio in folios
        ],
    )
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return [r.comprobante for r in resultados]


def _sustituir_a_1601_por_1610(admin, compras, a1601, pedido):
    """A1610 sustituye a A1601 y compras ya la ligó al pedido."""
    (a1610,) = facturas.subir(
        admin,
        [
            (
                "A1610.xml",
                factura_por(
                    1610,
                    "100.00",
                    "16.00",
                    fecha="2026-11-04T10:00:00",
                    relaciona=(("04", a1601.uuid),),
                ),
            )
        ],
    )
    facturas.ligar(compras, a1610.comprobante, pedido)


def _bandeja(client, empresa, **pedido) -> str:
    """La bandeja de `empresa`, en «Por ligar» si no pide otra pestaña."""
    return client.get(reverse(URL), {"empresa": empresa.pk, "pestana": "por_ligar", **pedido}).text


def _elegida(html: str) -> str:
    return _texto(elemento(elemento(html, "[data-detalle]"), "#factura-elegida"))


def _saltar(html: str) -> str | None:
    """El folio al que lleva «Saltar» del detalle, o None si no lo hay."""
    enlaces = elementos(elemento(html, "[data-detalle]"), "[data-saltar]")
    if not enlaces:
        return None
    (enlace,) = enlaces
    href = unescape(re.search(r'href="([^"]+)"', enlace).group(1))
    pk = re.search(r"factura=(\d+)", href).group(1)
    return _folio_de(pk)


def _folio_de(pk) -> str:
    return Comprobante.objects.get(pk=pk).folio_mostrado


def _ligar(client, factura, pedido) -> str:
    respuesta = client.post(
        reverse("compras:ligar_factura", args=[factura.pk]), {"pedido": pedido.pk}
    )
    assert respuesta.status_code == 302
    return respuesta.url


def _a_donde(client, url: str) -> str:
    """El folio de la factura del detalle al que lleva `url`."""
    return _elegida(client.get(url).text).split(" · ")[0]


# Ligar, marcar y «Saltar».


@pytest.mark.parametrize(("canceladas", "llega_a"), [((1601,), "A1532"), ((), "A1601")])
def test_ligar_lleva_a_la_siguiente_que_espera_y_no_a_la_cancelada(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria, canceladas, llega_a
):
    _, a1600, _ = _subir(admin, sat_en_memoria, canceladas=canceladas)
    client.force_login(compras)

    assert _a_donde(client, _ligar(client, a1600, cod7)) == llega_a


def test_marcar_y_saltar_llevan_a_la_siguiente_que_espera(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria
):
    _, a1600, _ = _subir(admin, sat_en_memoria, canceladas=(1601,))
    client.force_login(compras)

    assert _saltar(_bandeja(client, demo, factura=a1600.pk)) == "A1532"
    respuesta = client.post(reverse("compras:marcar_factura", args=[a1600.pk]))
    assert respuesta.status_code == 302
    assert _a_donde(client, respuesta.url) == "A1532"


def test_ligar_no_lleva_a_la_sustituida_y_la_lista_la_marca(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria
):
    _, a1600, a1601 = _subir(admin, sat_en_memoria)
    _sustituir_a_1601_por_1610(admin, compras, a1601, cod7)
    client.force_login(compras)

    assert _a_donde(client, _ligar(client, a1600, cod7)) == "A1532"
    (renglon,) = [
        r
        for r in elementos(_bandeja(client, demo), "[data-factura]")
        if _texto(elemento(r, "[data-folio]")) == "A1601"
    ]
    assert _texto(elemento(renglon, "[data-sustituida]")) == "Sustituida por A1610"


def test_la_cancelada_sigue_en_la_lista_sin_marca_y_saltar_desde_ella_lleva_a_la_que_espera(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria
):
    _, _, a1601 = _subir(admin, sat_en_memoria, canceladas=(1601,))
    client.force_login(compras)

    lista = elementos(_bandeja(client, demo), "[data-factura]")
    assert [_texto(elemento(r, "[data-folio]")) for r in lista] == ["A1532", "A1600", "A1601"]
    assert not elementos(lista[2], "[data-sustituida]")
    html = _bandeja(client, demo, factura=a1601.pk)
    assert _elegida(html) == "A1601 · María Rosales Gómez"
    assert _texto(elemento(elemento(html, "[data-detalle]"), "[data-cancelada]")) == (
        "Cancelada en el SAT: ya no se liga a un pedido."
    )
    assert _saltar(html) == "A1532"


@pytest.mark.parametrize(("canceladas", "saltar"), [((1600, 1601), None), ((1600,), "A1601")])
def test_con_una_sola_que_espera_no_hay_saltar(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria, canceladas, saltar
):
    a1532, _, _ = _subir(admin, sat_en_memoria, canceladas=canceladas)
    client.force_login(compras)

    html = _bandeja(client, demo, factura=a1532.pk)

    assert _elegida(html) == "A1532 · María Rosales Gómez"
    assert _saltar(html) == saltar


def test_con_las_tres_esperando_saltar_desde_la_ultima_lleva_a_la_primera(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria
):
    _, _, a1601 = _subir(admin, sat_en_memoria)
    client.force_login(compras)

    assert _saltar(_bandeja(client, demo, factura=a1601.pk)) == "A1532"


# Sin factura elegida.

DEL_1_Y_2 = {1601: "2026-11-01T10:00:00", 1532: "2026-11-02T10:00:00"}


@pytest.mark.parametrize(("canceladas", "muestra"), [((1601,), "A1532"), ((), "A1601")])
def test_sin_factura_elegida_muestra_la_primera_que_espera(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria, canceladas, muestra
):
    _subir(admin, sat_en_memoria, (1601, 1532), canceladas, DEL_1_Y_2)
    client.force_login(compras)

    html = _bandeja(client, demo)

    assert [_texto(elemento(r, "[data-folio]")) for r in elementos(html, "[data-factura]")] == [
        "A1601",
        "A1532",
    ]
    assert _elegida(html) == f"{muestra} · María Rosales Gómez"


def test_sin_factura_elegida_no_muestra_la_sustituida(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria
):
    a1601, _ = _subir(admin, sat_en_memoria, (1601, 1532), fechas=DEL_1_Y_2)
    _sustituir_a_1601_por_1610(admin, compras, a1601, cod7)
    client.force_login(compras)

    assert _elegida(_bandeja(client, demo)) == "A1532 · María Rosales Gómez"


def test_si_solo_queda_una_cancelada_la_muestra_sin_saltar(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria
):
    _subir(admin, sat_en_memoria, (1601,), canceladas=(1601,))
    client.force_login(compras)

    html = _bandeja(client, demo)

    assert _elegida(html) == "A1601 · María Rosales Gómez"
    assert _saltar(html) is None


def test_ligar_la_ultima_que_espera_vuelve_a_por_ligar_y_muestra_la_cancelada(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria
):
    _, a1532 = _subir(admin, sat_en_memoria, (1601, 1532), (1601,), DEL_1_Y_2)
    client.force_login(compras)

    url = _ligar(client, a1532, cod7)

    assert url == f"{reverse(URL)}?empresa={demo.pk}&pestana=por_ligar"
    assert _elegida(client.get(url).text) == "A1601 · María Rosales Gómez"


# Las otras pestañas: ahí ninguna espera, y sin factura elegida el detalle muestra la primera.


def test_en_ligadas_sin_factura_elegida_muestra_la_primera_aunque_este_sustituida(
    client, admin, compras, demo, cod7, sat_en_memoria, archivos_en_memoria
):
    a1601, a1532 = _subir(admin, sat_en_memoria, (1601, 1532), fechas=DEL_1_Y_2)
    for factura in (a1601, a1532):
        facturas.ligar(compras, factura, cod7)
    (a1610,) = facturas.subir(
        admin,
        [
            (
                "A1610.xml",
                factura_por(
                    1610,
                    "100.00",
                    "16.00",
                    fecha="2026-11-04T10:00:00",
                    relaciona=(("04", a1601.uuid),),
                ),
            )
        ],
    )
    assert a1610.motivo == f"Se ligó sola al {cod7}: sustituye a A1601."  # control
    client.force_login(compras)

    html = _bandeja(client, demo, pestana="ligadas")

    lista = elementos(html, "[data-factura]")
    assert [_texto(elemento(r, "[data-folio]")) for r in lista] == ["A1601", "A1532", "A1610"]
    assert _texto(elemento(lista[0], "[data-sustituida]")) == "Sustituida por A1610"
    assert _elegida(html) == "A1601 · María Rosales Gómez"


def test_en_no_son_de_pedido_sin_factura_elegida_muestra_la_primera_aunque_este_cancelada(
    client, admin, compras, demo, sat_en_memoria, archivos_en_memoria
):
    a1601, a1532 = _subir(admin, sat_en_memoria, (1601, 1532), (1601,), DEL_1_Y_2)
    for factura in (a1601, a1532):
        facturas.marcar(compras, factura)
    assert Comprobante.objects.get(pk=a1601.pk).cancelado  # control
    client.force_login(compras)

    html = _bandeja(client, demo, pestana="no_son_de_pedido")

    assert [_texto(elemento(r, "[data-folio]")) for r in elementos(html, "[data-factura]")] == [
        "A1601",
        "A1532",
    ]
    assert _elegida(html) == "A1601 · María Rosales Gómez"
