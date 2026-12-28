"""Un precio guarda cuatro decimales: las pantallas lo escriben como el PDF del pedido, con dos o,
si los tiene, hasta cuatro. Así dos ofertas que difieren en milésimas no se leen iguales y el
precio por la cantidad da el importe que lleva al lado."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import cotizaciones, pedidos, previas, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda, constructora_robledo
from compras.tests.utiles import texto_del_pdf as del_pdf
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    """10,000 bulto de cemento y 100 m3 de arena por pedir."""
    g = arboleda()
    requisicion = requisiciones.crear(g.residente, g.obra)
    for clave, cantidad in (("MAT-CEM", "10000"), ("MAT-ARE", "100")):
        requisiciones.agregar(
            requisicion, [g.muros(1)], g.insumo(clave), D(cantidad), motivo="Prueba"
        )
    requisiciones.enviar(g.residente, requisicion)
    return g


def _cotiza(g, nombre: str, cemento: str, arena: str):
    """La cotización de `nombre`, con su precio del bulto de cemento y del m3 de arena."""
    precios = [Precio(g.insumo("MAT-CEM"), D(cemento)), Precio(g.insumo("MAT-ARE"), D(arena))]
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, nombre)
    return cotizaciones.capturar(g.compras, g.obra, proveedor, precios)


def _precios_del_comparativo(client, insumo) -> list[str]:
    pantalla = client.get(reverse("compras:comparativo_de_insumo", args=[insumo.pk])).text
    return [
        texto(elemento(oferta, "[data-precio]")) for oferta in elementos(pantalla, "[data-oferta]")
    ]


def test_el_comparativo_distingue_dos_ofertas_que_difieren_en_milesimas(client, g):
    _cotiza(g, "Cemex", "0.1210", "380")
    _cotiza(g, "Holcim", "0.1249", "380.5")
    client.force_login(g.compras)

    assert _precios_del_comparativo(client, g.insumo("MAT-CEM")) == [
        "$0.121 / bulto",
        "$0.1249 / bulto",
    ]
    # Control: el que no tiene milésimas lleva sus dos decimales.
    assert _precios_del_comparativo(client, g.insumo("MAT-ARE")) == ["$380.00 / m3", "$380.50 / m3"]


def test_la_lista_de_cotizaciones_dice_el_mismo_precio_que_el_comparativo(client, g):
    _cotiza(g, "Cemex", "0.1210", "380")
    _cotiza(g, "Holcim", "0.1249", "380.5")
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:cotizaciones", args=[g.obra.pk])).text

    ofertas = [texto(oferta) for oferta in elementos(pantalla, "[data-oferta]")]
    assert sorted(ofertas) == [
        "Cemex · $0.121 / bulto",
        "Cemex · $380.00 / m3",
        "Holcim · $0.1249 / bulto",
        "Holcim · $380.50 / m3",
    ]


def test_la_compra_previa_dice_su_precio_como_se_capturo(client, g):
    for clave, unidad, precio in (("MAT-CEM", "bulto", "0.1249"), ("MAT-ARE", "m3", "380")):
        previas.guardar(
            g.compras,
            g.obra,
            {
                "clave": clave,
                "cantidad": 100,
                "unidad": unidad,
                "precio": D(precio),
                "fecha": datetime.date(2026, 8, 1),
            },
        )
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:previas", args=[g.obra.pk])).text

    compras = [texto(compra) for compra in elementos(pantalla, "[data-compra]")]
    assert [c for c in compras if "$0.1249 / bulto" in c and "$12.49" in c]
    # Control: el que no tiene milésimas lleva sus dos decimales.
    assert [c for c in compras if "$380.00 / m3" in c]


def test_el_comparativo_lleva_a_la_unidad_de_opus_el_precio_en_otra_unidad_con_sus_milesimas(
    client, g
):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("0.0025"), kilo)])
    _cotiza(g, "Holcim", "0.1249", "380")
    client.force_login(g.compras)

    # 0.0025 entre 0.02 bulto; a centavos, las dos ofertas dirían $0.13 y $0.12. La de Holcim, en
    # la unidad de Opus, no lleva ese renglón.
    holcim, en_kilos = sorted(_precios_del_comparativo(client, cemento), key=len)
    assert holcim == "$0.1249 / bulto"
    assert en_kilos.startswith("$0.0025 / kilo ")
    assert en_kilos.endswith(" = $0.125 / bulto")


def test_la_cotizacion_el_pedido_nuevo_el_pedido_y_su_pdf_dicen_el_mismo_precio(client, g):
    # Con el umbral en 500, el pedido queda por autorizar.
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save(update_fields=["umbral_de_autorizacion"])
    cotizacion = _cotiza(g, "Holcim", "0.1249", "380")
    client.force_login(g.compras)

    de_la_cotizacion = client.get(reverse("compras:cotizacion", args=[cotizacion.pk])).text
    nuevo = client.get(
        reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cotizacion.proveedor_id}"
    ).text
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cotizacion.proveedor,
        constructora_robledo(),
        pedidos.propuesta(g.obra, cotizacion.proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    del_pedido = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    los_dos = ["$0.1249 / bulto", "$380.00 / m3"]
    cotizados = elementos(de_la_cotizacion, "[data-precio-cotizado]")
    assert sorted(texto(precio) for precio in cotizados) == los_dos
    # El renglón de captura también lleva `data-precio`, con la cifra que lee el total.
    por_pedir = [e for e in elementos(nuevo, "[data-precio]") if e.startswith("<span")]
    assert sorted(texto(precio) for precio in por_pedir) == los_dos
    lineas = [texto(linea) for linea in elementos(del_pedido, "[data-linea-del-pedido]")]
    assert sorted(linea.partition(" · $")[2] for linea in lineas) == [
        "0.1249 / bulto · importe $1,249.00",
        "380.00 / m3 · importe $38,000.00",
    ]
    # Las ofertas de cada insumo, dentro del pedido, son para quien lo autoriza.
    client.force_login(g.direccion)
    de_quien_autoriza = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    ofertas = [texto(oferta) for oferta in elementos(de_quien_autoriza, "[data-oferta]")]
    assert sorted(oferta.split(" · ")[1] for oferta in ofertas) == los_dos
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    assert "$0.1249" in del_pdf(pedidos.pdf(pedido))
