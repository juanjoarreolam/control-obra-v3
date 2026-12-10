"""La pantalla de Pagos (#41), de General: lo que la consulta no ve. Quién la abre y ve su liga
en el menú, los renglones y lo a favor como se leen, el total por pagar y los filtros que manda la
dirección.

Los datos están en `pagos.tests.casos`, con el reloj quieto el miércoles 4 nov a mediodía: el
color de cada renglón se lee contra ese día.
"""

import pytest
from django.urls import reverse

from compras.tests.lo_por_pagar import DE_F1, DE_F2, Arboleda
from pagos.tests.casos import Casos
from pagos.tests.casos_de_contratos import AHORA
from tests.elementos import elemento, elementos, texto
from tests.enviados import IDS, NO_SE_LEEN

pytestmark = pytest.mark.django_db

URL = reverse("pagos:lo_por_pagar")


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(AHORA, tick=False)
    return Casos(archivos_en_memoria)


def _abrir(client, usuario, **filtros):
    client.force_login(usuario)
    return client.get(URL, {k: v.pk for k, v in filtros.items()})


def _renglones(html: str) -> list[str]:
    return [texto(r) for r in elementos(html, "[data-renglon]")]


def _opciones(html: str, filtro: str) -> list[str]:
    return [texto(o) for o in elementos(elemento(html, filtro), "[data-opcion]")]


def _liga_en_el_menu(html: str) -> bool:
    return f'href="{URL}"' in elemento(html, "#menu")


def test_contabilidad_ve_la_liga_en_el_menu_y_los_cinco_renglones(client, c):
    respuesta = _abrir(client, c.contabilidad)

    assert respuesta.status_code == 200
    html = respuesta.text
    assert _liga_en_el_menu(html)
    assert sorted(_renglones(html)) == sorted(
        [
            "Factura F2 del 20 Oct 2026 CA-1 Materiales del Bosque Constructora Robledo "
            "Arboleda 20 Oct 2026 20 Oct 2026 Vencido $2,032.50 Mover fechas",
            "Por facturar CA-1 Materiales del Bosque Constructora Robledo Arboleda — — Después "
            "$3,480.00 Mover fechas",
            "Factura G1 del 15 Oct 2026 CI-2 Materiales del Bosque Grupo CIMA Arboleda "
            "15 Oct 2026 15 Oct 2026 Vencido $1,740.00 Mover fechas",
            "Por facturar CI-1 Materiales del Bosque Grupo CIMA Cumbres — — Después $2,320.00 "
            "Mover fechas",
            "Por facturar CN-1 Materiales del Bosque Desarrollos Norte Cumbres — — Después $580.00 "
            "Mover fechas",
        ]
    )


def test_lo_a_favor_sale_aparte_con_el_cancelado(client, c):
    html = _abrir(client, c.contabilidad).text

    assert [
        texto(r) for r in elementos(elemento(html, "[data-a-favor]"), "[data-renglon-a-favor]")
    ] == [
        "CA-5 Materiales del Bosque Constructora Robledo Arboleda $1,160.00",
        "CA-7 Cancelado Materiales del Bosque Constructora Robledo Arboleda $500.00",
    ]


def test_el_total_por_pagar_de_arboleda_con_ca1_ca3_y_ca5_no_lo_baja_lo_a_favor(
    client, archivos_en_memoria
):
    """El «Por pagar en la obra» de #40, que dejó el cuadre por #46: es el total de Pagos con la
    obra elegida. Los datos son los comunes de `compras.tests.lo_por_pagar`."""
    a = Arboleda(archivos_en_memoria)
    ca1 = a.pedido(1, "11600.00")  # por pagar $5,512.50
    a.factura(ca1, 1, "4640.00", retenido="50.00", fecha=DE_F1)
    a.factura(ca1, 2, "3480.00", retenido="37.50", fecha=DE_F2)
    a.pagar(ca1, "6000.00")
    ca3 = a.pedido(3, "2320.00")  # sin facturas: por facturar $1,320.00
    a.pagar(ca3, "1000.00")
    ca5 = a.pedido(5, "2320.00")  # pagado completo y cerrado con faltante: $1,160.00 a favor
    a.pagar(ca5, "2320.00")
    a.cerrar_con_faltante(ca5, "1160.00")

    html = _abrir(client, a.contabilidad, obra=a.obra).text

    assert texto(elemento(html, "[data-total]")) == "Total por pagar $6,832.50"
    assert texto(elemento(html, "[data-a-favor]")).endswith("$1,160.00")


def test_el_filtro_de_empresa_ofrece_las_que_tienen_algo_y_no_valle(client, c):
    html = _abrir(client, c.contabilidad).text

    assert _opciones(html, "[data-filtro-de-empresa]") == [
        "Todas",
        "Constructora Robledo",
        "Constructora Sierra",
        "Desarrollos Norte",
        "Grupo CIMA",
    ]
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda", "Cumbres"]


def test_con_la_obra_arboleda_y_la_empresa_cima_sale_solo_g1(client, c):
    html = _abrir(client, c.contabilidad, empresa=c.cima, obra=c.arboleda).text

    assert _renglones(html) == [
        "Factura G1 del 15 Oct 2026 CI-2 Materiales del Bosque Grupo CIMA Arboleda "
        "15 Oct 2026 15 Oct 2026 Vencido $1,740.00 Mover fechas"
    ]
    assert "selected" in elemento(
        elemento(html, "[data-filtro-de-empresa]"), f"[data-opcion={c.cima.pk}]"
    )


def test_sin_ver_costos_en_cumbres_pedirla_no_trae_nada_de_cumbres(client, c):
    respuesta = _abrir(client, c.repartido, obra=c.cumbres)

    assert respuesta.status_code == 200
    assert _renglones(respuesta.text) == []
    assert "Cumbres" not in respuesta.text
    # Control: sin filtro ve los de Arboleda, y el filtro de obra le ofrece solo Arboleda.
    html = _abrir(client, c.repartido).text
    assert len(_renglones(html)) == 3
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda"]


def test_con_solo_registrar_pagos_y_ver_costos_en_arboleda_entra(client, c):
    respuesta = _abrir(client, c.registra)

    assert respuesta.status_code == 200
    assert _liga_en_el_menu(respuesta.text)
    assert len(_renglones(respuesta.text)) == 3


def test_con_ver_pedidos_sin_pagos_no_tiene_la_liga_y_la_pantalla_responde_403(client, c):
    assert _abrir(client, c.ve_pedidos).status_code == 403
    client.force_login(c.ve_pedidos)
    assert not _liga_en_el_menu(client.get(reverse("inicio")).text)
    # Control: contabilidad ve la liga desde la misma pantalla.
    client.force_login(c.contabilidad)
    assert _liga_en_el_menu(client.get(reverse("inicio")).text)


# ADR 0004: la pantalla solo lee; enviarle algo es 403, también a contabilidad.


def test_enviarle_algo_responde_403(client, c):
    client.force_login(c.contabilidad)

    assert client.post(URL).status_code == 403
    assert client.get(URL).status_code == 200  # control


@pytest.mark.parametrize("filtro", ["empresa", "obra"])
def test_un_filtro_que_no_existe_responde_404(client, c, filtro):
    client.force_login(c.contabilidad)

    assert client.get(URL, {filtro: "999999"}).status_code == 404
    assert client.get(URL, {filtro: "abc"}).status_code == 404
    assert client.get(URL, {filtro: ""}).status_code == 200  # control: vacío es todas


@pytest.mark.parametrize("filtro", ["empresa", "obra"])
@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
def test_un_filtro_que_no_se_lee_responde_404(client, c, filtro, malo):
    """«²» pasa `isdigit` y un número de 4,301 cifras no cabe en un pk: 404, no error 500."""
    elegido = {"empresa": c.cima, "obra": c.arboleda}[filtro]
    client.force_login(c.contabilidad)

    assert client.get(URL, {filtro: malo}).status_code == 404
    assert client.get(URL, {filtro: elegido.pk}).status_code == 200  # control: el que sí existe
