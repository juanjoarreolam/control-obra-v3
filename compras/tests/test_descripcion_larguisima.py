"""Una descripción de Opus de varios miles de caracteres (el campo del insumo no tiene tope) no
impide pedirlo ni mandar a cotizarlo: el pedido la guarda completa y los dos PDF la llevan hasta
donde cabe, recortada con «…», así que su renglón siempre cabe en una hoja."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.pdf_de_la_solicitud import lineas_del_pdf
from compras.tests.utiles import arboleda, constructora_robledo, requisitar
from presupuesto.models import Insumo
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# 4,000 caracteres: en palabras, en renglones de una letra y de corrido, sin dónde partirla.
LARGUISIMAS = {
    "en-palabras": "Bomba sumergible " + "de acero " * 442 + "FIN. ",
    "en-renglones": "Bomba sumergible " + "x\n" * 1989 + "FIN. ",
    "de-corrido": "Bomba sumergible " + "x" * 3978 + "FIN. ",
}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture(params=LARGUISIMAS)
def larguisima(request, g) -> str:
    """La descripción que toma el cemento, con 10 bulto por pedir; la arena, 0.8 m3, se queda con
    la suya."""
    descripcion = LARGUISIMAS[request.param]
    assert len(descripcion) == 4000
    requisitar(g, (g.muros(1), "MAT-CEM", "10"), (g.muros(1), "MAT-ARE", "0.8"))
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(descripcion=descripcion)
    return descripcion


def _recortada_y_completa(lineas: list[str]) -> None:
    """El PDF lleva la descripción larga hasta donde cabe y la otra completa, con su cantidad."""
    todo = " ".join(lineas)
    assert "Bomba sumergible" in todo
    assert "…" in todo and "FIN." not in todo
    assert lineas[lineas.index("Arena") :].index("0.8") > 0


def test_la_solicitud_de_cotizacion_sale_con_la_descripcion_recortada(
    client, g, robledo, larguisima
):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]),
        {
            "empresa": robledo.pk,
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra",
            f"incluir-i{cemento.pk}": "on",
            f"cantidad-i{cemento.pk}": "10",
            f"incluir-i{arena.pk}": "on",
            f"cantidad-i{arena.pk}": "0.8",
        },
    )

    assert respuesta["Content-Type"] == "application/pdf"
    _recortada_y_completa(lineas_del_pdf(respuesta.content))


def test_el_pedido_se_crea_con_la_descripcion_completa_y_su_pdf_la_recorta(
    client, g, robledo, larguisima
):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    precios = [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("380"))]
    cotizaciones.capturar(g.compras, g.obra, cemex, precios)
    client.force_login(g.compras)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"

    respuesta = client.post(
        url, envio_al_abrir(client, url) | {"empresa": [robledo.pk], "uso_del_cfdi": ["G01"]}
    )

    pedido = Pedido.objects.get()
    assert respuesta.url == reverse("compras:pedido", args=[pedido.pk])
    assert {r.descripcion for r in pedido.renglones.all()} == {larguisima, "Arena"}
    _recortada_y_completa(lineas_del_pdf(pedidos.pdf(pedido)))


def test_una_descripcion_de_300_caracteres_sale_completa_en_el_pedido(g, robledo):
    """Control: las de siempre no se recortan."""
    descripcion = "Bomba sumergible " + "de acero " * 31 + "FIN."
    assert len(descripcion) == 300
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(descripcion=descripcion)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    todo = " ".join(lineas_del_pdf(pedidos.pdf(pedido)))

    assert descripcion in todo
    assert "…" not in todo
