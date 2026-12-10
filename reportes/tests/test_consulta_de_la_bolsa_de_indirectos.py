"""La consulta de la bolsa de indirectos (spec #36, #53): una pantalla de Reportes, por obra, con el
total, lo cargado y lo disponible de la bolsa (`pagos.bolsa_de_indirectos`), sus gastos y sus
artículos con lo pedido y lo recibido (#55). Dice que
la bolsa es de toda la obra. La abre quien abre el reporte de costo de esa obra, y el menú de
Reportes se la ofrece; compras no la abre. No tiene Excel.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: Arboleda al 6.03 %, con el total
de su bolsa en $3,215.04, la renta y la vigilancia; Cumbres al 0 %, con la topografía. Los de los
artículos, en `pagos.tests.casos_de_lo_recibido_de_indirectos`: CA-1 lleva B-1 (de la bolsa de la
obra), B-2 y B-3, y el 20 oct llegaron 10 de los 20 garrafones y los 12 guantes.
"""

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos.tests.casos_de_lo_recibido_de_indirectos import Recibidos
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, TOPOGRAFIA, VIGILANCIA, Gastos
from reportes.tests import accesos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _url(obra) -> str:
    return reverse("reportes:indirectos", args=[obra.pk])


def _abrir(client, usuario, obra):
    client.force_login(usuario)
    return client.get(_url(obra))


def _cifras(html: str) -> dict[str, str]:
    cifras = elemento(html, "[data-cifras-de-la-bolsa-de-indirectos]")
    return {
        cual: texto(elemento(cifras, f"[data-cifra={cual}]"))
        for cual in ("total", "cargado", "disponible")
    }


def _gastos(html: str) -> list[tuple[str, str, str]]:
    return [
        tuple(texto(elemento(g, f"[data-{celda}]")) for celda in ("fecha", "concepto", "monto"))
        for g in elementos(elemento(html, "[data-gastos]"), "[data-gasto]")
    ]


def _articulos(html: str) -> list[tuple[str, ...]]:
    return [
        tuple(
            texto(elemento(a, f"[data-{celda}]"))
            for celda in ("folio", "que", "pedido", "recibido")
        )
        for a in elementos(elemento(html, "[data-articulos]"), "[data-articulo]")
    ]


def _en_el_menu(html: str, obra) -> bool:
    return f'href="{_url(obra)}"' in elemento(html, "#menu")


# La consulta muestra la bolsa de una obra con sus gastos, y dice que es de toda la obra.


def test_arboleda_muestra_su_total_lo_cargado_lo_disponible_y_sus_gastos(client, c):
    html = _abrir(client, c.direccion, c.arboleda).text

    assert _cifras(html) == {
        "total": "$3,215.04",
        "cargado": "$2,050.50",
        "disponible": "$1,164.54",
    }
    assert _gastos(html) == [
        ("5 Oct 2026", RENTA, "$1,200.00"),
        ("14 Oct 2026", VIGILANCIA, "$850.50"),
    ]
    assert TOPOGRAFIA not in html
    assert "data-rebasada" not in html


def test_dice_que_la_bolsa_es_de_toda_la_obra_sobre_vivienda_y_urbanizacion_juntas(client, c):
    nota = texto(elemento(_abrir(client, c.direccion, c.arboleda).text, "[data-de-toda-la-obra]"))

    assert "de toda la obra" in nota
    assert "vivienda y de urbanización juntos" in nota


def test_una_obra_al_cero_y_sin_gastos_da_cero_en_todo(client, time_machine):
    c = Gastos(time_machine, con_gastos=False)

    html = _abrir(client, c.direccion, c.cumbres).text

    assert _cifras(html) == {"total": "$0.00", "cargado": "$0.00", "disponible": "$0.00"}
    assert elemento(html, "[data-sin-gastos]")
    assert "data-gasto " not in html and elementos(html, "[data-gasto]") == []


def test_cumbres_rebasada_lo_dice(client, c):
    html = _abrir(client, c.direccion, c.cumbres).text

    assert _cifras(html)["disponible"] == "\N{MINUS SIGN}$500.00"
    assert texto(elemento(html, "[data-rebasada]")) == "Rebasada"
    # Lo disponible lleva la marca de exceso, como el de la bolsa de la obra rebasada.
    assert "data-exceso" in elemento(html, "[data-cifra=disponible]")
    # Control: el de Arboleda, sin rebasar, no la lleva.
    arboleda = _abrir(client, c.direccion, c.arboleda).text
    assert "data-exceso" not in elemento(arboleda, "[data-cifra=disponible]")
    assert _gastos(html) == [("8 Oct 2026", TOPOGRAFIA, "$500.00")]


def test_lista_los_articulos_de_indirectos_con_lo_pedido_y_lo_recibido(
    client, time_machine, archivos_en_memoria
):
    r = Recibidos(time_machine, archivos_en_memoria)

    html = _abrir(client, r.d, r.arboleda).text

    assert _articulos(html) == [
        ("B-2", "Garrafones de agua", "$700.00", "$350.00"),
        ("B-3", "Tóner para impresora", "$2,500.00", "$0.00"),
    ]
    assert _cifras(html) == {
        "total": "$3,215.04",
        "cargado": "$2,400.50",
        "disponible": "$814.54",
    }
    assert "Guantes de carnaza" not in elemento(html, "#contenido")

    # Control: B-1 sigue en el reporte de la bolsa de la obra.
    bolsa = client.get(reverse("reportes:bolsa", args=[r.arboleda.pk])).text
    articulos = [texto(a) for a in elementos(bolsa, "[data-articulo-de-la-bolsa]")]
    assert len(articulos) == 1 and "B-1 Guantes de carnaza" in articulos[0]


def test_sin_articulos_de_indirectos_lo_dice_en_lugar_de_la_tabla(client, c):
    html = _abrir(client, c.direccion, c.arboleda).text

    assert elemento(html, "[data-sin-articulos]")
    assert elementos(html, "[data-articulo]") == []
    assert _gastos(html)  # control: la página trae la bolsa


def test_no_tiene_excel(client, c):
    html = _abrir(client, c.direccion, c.arboleda).text

    assert _cifras(html)["total"] == "$3,215.04"  # control: la página trae la bolsa
    assert "Excel" not in elemento(html, "#contenido")
    assert "xlsx" not in html
    # Control: el reporte de costo de la misma obra sí ofrece su Excel, en el mismo lugar.
    costo = client.get(reverse("reportes:obra", args=[c.arboleda.pk])).text
    assert "Excel" in elemento(costo, "#contenido")


# La abre quien abre el reporte de costo de la obra; compras no.


def test_direccion_control_de_obra_y_contabilidad_la_abren_y_su_menu_se_la_ofrece(client, c):
    for clave in ("direccion", "control-de-obra", "contabilidad"):
        respuesta = _abrir(client, accesos.con_el_rol(clave, c.arboleda), c.arboleda)

        assert respuesta.status_code == 200, clave
        assert _en_el_menu(respuesta.text, c.arboleda), clave


def test_compras_ve_costos_pero_no_la_abre_ni_su_menu_se_la_ofrece(client, c):
    assert _abrir(client, c.compras, c.arboleda).status_code == 403
    casa = client.get(reverse("obras:obra", args=[c.arboleda.pk])).text
    assert not _en_el_menu(casa, c.arboleda)

    # Control: control de obra sí la abre, y desde la misma casa de la obra su menú la ofrece.
    control = accesos.con_el_rol("control-de-obra", c.arboleda)
    assert _abrir(client, control, c.arboleda).status_code == 200
    assert _en_el_menu(client.get(reverse("obras:obra", args=[c.arboleda.pk])).text, c.arboleda)


def test_con_ver_reportes_y_sin_ver_costos_responde_403(client, c):
    solo_reportes = con_rol(
        c.admin, crear_usuario("solo-reportes"), c.arboleda, Accion.VER_REPORTES
    )
    con_costos = con_rol(
        c.admin, crear_usuario("con-costos"), c.arboleda, Accion.VER_REPORTES, Accion.VER_COSTOS
    )

    assert _abrir(client, solo_reportes, c.arboleda).status_code == 403
    assert _abrir(client, con_costos, c.arboleda).status_code == 200  # control


def test_la_matriz_de_roles_sobre_arboleda(client, c):
    """ADR 0004. Los 200 y los 403 son control uno del otro."""
    quienes = {
        **{
            clave: (accesos.con_el_rol(clave, c.arboleda), 200)
            for clave in ["direccion", "control-de-obra", "contabilidad"]
        },
        **{
            clave or "sin rol": (accesos.con_el_rol(clave, c.arboleda), 403)
            for clave in ["residente", "compras", "almacenista", "recursos-humanos", None]
        },
    }

    fallas = accesos.fallas(client, quienes, {"reportes:indirectos": _url(c.arboleda)})
    assert not fallas, "\n".join(fallas)


def test_solo_la_obra_donde_la_abre(client, c):
    """C2 es contabilidad en Arboleda y control de obra en Cumbres: abre las dos. V ve costos en
    Arboleda pero no abre reportes."""
    assert _abrir(client, c.c2, c.cumbres).status_code == 200
    assert _abrir(client, c.v, c.arboleda).status_code == 403


def test_enviarle_algo_responde_403(client, c):
    client.force_login(c.direccion)

    assert client.post(_url(c.arboleda)).status_code == 403
    assert client.get(_url(c.arboleda)).status_code == 200  # control


def test_una_obra_que_no_existe_responde_404(client, c):
    client.force_login(c.direccion)

    assert client.get(reverse("reportes:indirectos", args=[999999])).status_code == 404
