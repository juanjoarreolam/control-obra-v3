"""«Lo que tiene el pedido» en el lado derecho de «Pedidos por facturar» (ticket #154, spec #150):
cada línea del pedido elegido con su número y su descripción, su SKU (o «sin SKU»), lo que sigue
pedido en su unidad (y «se emitieron N» si difiere de lo emitido), su precio solo a quien ve costos
en la obra del pedido, lo recibido, lo ya facturado con las ligadas que lo cubren y lo que queda (o
«no se sabe cuánto queda», en una línea de un empate de una ligada). Encima, el aviso de hoy de los
conceptos de las ligadas que no encontraron línea. Marcar una factura no lo cambia: es lo que
tiene el pedido, sin las marcadas.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal y
su PE-412 de 10 líneas en Torre Arce, con BV-1990 (la coladera, por precio con la línea 10, y la
maniobra, sin línea) y BV-1991 (las abrazaderas, en empate entre las líneas 8 y 9) ligadas; Tomás,
que liga, e Inés, administradora sin rol en la obra."""

import pytest
from django.urls import reverse

from compras.tests.ligar_en_facturas import Concepto, Encinal, Linea, en_diciembre, encinal
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PESTANA = "pedidos_por_facturar"


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _pestana(client, quien, e: Encinal, folio: str = "PE-412", **seleccion) -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido y la selección de `seleccion`
    (cada clave, una lista de folios de factura: `marcada`, `desplegada`)."""
    client.force_login(quien)
    parametros = {k: [e[f].pk for f in folios] for k, folios in seleccion.items()}
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": PESTANA, "pedido": e[folio].pk, **parametros},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _lo_que_tiene(html: str) -> str:
    """«Lo que tiene el pedido», en el lado derecho."""
    return elemento(elemento(html, "[data-pedido-elegido]"), "[data-lo-que-tiene]")


def _lineas(html: str) -> list[str]:
    return _lineas_de(_lo_que_tiene(html))


def _lineas_de(lo_que_tiene: str) -> list[str]:
    return elementos(lo_que_tiene, "[data-linea]")


def _linea(html: str, numero: int) -> str:
    """La línea `numero` (desde 1) de lo que tiene el pedido."""
    return _lineas(html)[numero - 1]


def _dato(linea: str, cual: str) -> str:
    return texto(elemento(linea, f"[data-de-linea={cual}]"))


# Cada línea dice lo de hoy.


def test_la_linea_1_dice_lo_de_hoy(client, e):
    linea = _linea(_pestana(client, e.tomas, e), 1)

    assert _dato(linea, "descripcion") == '1. Tubo PVC 4" sanitario'
    assert _dato(linea, "sku") == "SKU TUB-PVC-4"
    assert _dato(linea, "cantidad") == "60 tramo"
    assert _dato(linea, "precio") == "$385.00"
    assert _dato(linea, "recibido") == "recibido 60"
    assert _dato(linea, "ya") == "ya facturado 0"
    assert _dato(linea, "queda") == "queda 60 tramo"


def test_la_linea_5_dice_sin_sku(client, e):
    html = _pestana(client, e.tomas, e)

    assert _dato(_linea(html, 5), "descripcion") == "5. Pegamento PVC 1 L"
    assert _dato(_linea(html, 5), "sku") == "sin SKU"
    # El control: la de antes sí tiene SKU.
    assert _dato(_linea(html, 4), "sku") == "SKU YEE-4"


def test_la_linea_6_dice_recibido_1_y_queda_2_en_ton(client, e):
    linea = _linea(_pestana(client, e.tomas, e), 6)

    assert _dato(linea, "cantidad") == "2 ton"
    assert _dato(linea, "recibido") == "recibido 1"
    assert _dato(linea, "queda") == "queda 2 ton"


def test_la_linea_10_dice_ya_facturado_2_con_bv1990_y_queda_4(client, e):
    linea = _linea(_pestana(client, e.tomas, e), 10)

    assert _dato(linea, "ya") == "ya facturado 2 (BV-1990)"
    assert _dato(linea, "queda") == "queda 4 pza"
    # El control: la línea 1, que no cubre ninguna ligada, no nombra ninguna.
    assert _dato(_linea(_pestana(client, e.tomas, e), 1), "ya") == "ya facturado 0"


def test_la_linea_4_dice_10_pza_y_que_se_emitieron_12(client, e):
    html = _pestana(client, e.tomas, e)

    assert _dato(_linea(html, 4), "cantidad") == "10 pza"
    assert _dato(_linea(html, 4), "emitido") == "se emitieron 12"
    assert _dato(_linea(html, 4), "queda") == "queda 10 pza"
    # El control: en la línea 3, emitida como sigue pedida, no sale.
    assert "se emitieron" not in _linea(html, 3)


def test_las_lineas_8_y_9_no_saben_cuanto_queda(client, e):
    html = _pestana(client, e.tomas, e)

    assert _dato(_linea(html, 8), "queda") == "no se sabe cuánto queda"
    assert _dato(_linea(html, 9), "queda") == "no se sabe cuánto queda"
    # BV-1991 no les suma nada: su concepto está en empate.
    assert _dato(_linea(html, 8), "ya") == "ya facturado 0"
    # El control: la línea 10 sí sabe cuánto le queda.
    assert "no se sabe" not in _linea(html, 10)


def test_el_aviso_de_hoy_va_encima_de_las_lineas(client, e):
    lo_que_tiene = _lo_que_tiene(_pestana(client, e.tomas, e))
    aviso = elemento(lo_que_tiene, "[data-sin-linea-en-las-ligadas]")

    # Uno: la «MANIOBRA» de BV-1990.
    assert texto(aviso) == (
        "1 concepto de las facturas ligadas no encontró línea: lo que queda puede ser menos"
    )
    assert lo_que_tiene.index(aviso) < lo_que_tiene.index(_lineas_de(lo_que_tiene)[0])


def test_sin_conceptos_sin_linea_no_sale_el_aviso(client, e):
    """El PE-98 no tiene ligadas: ni aviso. El control: sí tiene sus dos líneas."""
    lo_que_tiene = _lo_que_tiene(_pestana(client, e.tomas, e, "PE-98"))

    assert "data-sin-linea-en-las-ligadas" not in lo_que_tiene
    assert len(_lineas_de(lo_que_tiene)) == 2


def test_van_las_10_lineas_en_su_orden_y_el_rotulo_las_cuenta(client, e):
    html = _pestana(client, e.tomas, e)

    assert [_dato(linea, "descripcion")[:3] for linea in _lineas(html)] == [
        f"{n}. " if n < 10 else "10." for n in range(1, 11)
    ]
    assert texto(elemento(_lo_que_tiene(html), "[data-rotulo]")) == (
        "Lo que tiene el pedido (10 líneas)"
    )


def test_el_rotulo_de_una_sola_linea_va_en_singular(client, e):
    """El PE-415 tiene una línea (y no está en la lista: llega elegido por la dirección)."""
    html = _pestana(client, e.tomas, e, "PE-415")

    assert texto(elemento(_lo_que_tiene(html), "[data-rotulo]")) == (
        "Lo que tiene el pedido (1 línea)"
    )


def test_va_arriba_de_las_facturas_por_ligar(client, e):
    elegido = elemento(_pestana(client, e.tomas, e), "[data-pedido-elegido]")

    assert elegido.index("data-lo-que-tiene") < elegido.index("data-facturas-por-ligar")


# El precio, solo a quien ve costos en la obra del pedido.


def test_a_ines_la_linea_1_le_llega_sin_el_precio(client, e):
    linea = _linea(_pestana(client, e.ines, e), 1)

    assert "$385.00" not in linea
    assert 'data-de-linea="precio"' not in linea
    # El control: sí dice lo que sigue pedido y lo que queda.
    assert _dato(linea, "cantidad") == "60 tramo"
    assert _dato(linea, "queda") == "queda 60 tramo"


def test_beto_ve_costos_en_torre_arce_y_le_llega_el_precio(client, e):
    """Beto no liga en Torre Arce, pero ve costos ahí."""
    assert _dato(_linea(_pestana(client, e.beto, e), 1), "precio") == "$385.00"


# Marcar una factura no cambia lo que tiene el pedido.


def test_tomas_marca_bv2001_y_la_linea_1_sigue_diciendo_queda_60(client, e):
    sin_marcar = _lo_que_tiene(_pestana(client, e.tomas, e))
    marcada = _pestana(client, e.tomas, e, marcada=["BV-2001"])

    assert _dato(_linea(marcada, 1), "queda") == "queda 60 tramo"
    assert _lo_que_tiene(marcada) == sin_marcar
    # El control: BV-2001 sí quedó marcada.
    renglon = elemento(
        elemento(marcada, "[data-facturas-por-ligar]"), f"[data-candidata={e['BV-2001'].pk}]"
    )
    assert "checked" in renglon


def test_marcar_y_desplegar_varias_tampoco_lo_cambia(client, e):
    sin_marcar = _lo_que_tiene(_pestana(client, e.tomas, e))
    marcadas = _pestana(client, e.tomas, e, marcada=["BV-2004", "BV-2006"], desplegada=["BV-2005"])

    assert _lo_que_tiene(marcadas) == sin_marcar


# Lo que las ligadas dejan raro.


def test_la_linea_devuelta_entera_sigue_a_la_vista_en_cero(client, e):
    """PE-433: «Válvula check 2 pulg», 10 pza recibidas y devueltas las 10, y «Niple 2 pulg», 4
    pza sin recibir. La devuelta ya no sigue pedida, y sigue siendo su línea 1."""
    e.pedido(
        "PE-433",
        e.torre_arce,
        (
            Linea("Válvula check 2 pulg", "10", "pza", "500.00", recibido="10"),
            Linea("Niple 2 pulg", "4", "pza", "45.00"),
        ),
    )
    e.devolver_lo_recibido("PE-433")

    html = _pestana(client, e.tomas, e, "PE-433")

    assert [_dato(linea, "descripcion") for linea in _lineas(html)] == [
        "1. Válvula check 2 pulg",
        "2. Niple 2 pulg",
    ]
    devuelta = _linea(html, 1)
    assert _dato(devuelta, "cantidad") == "0 pza"
    assert _dato(devuelta, "emitido") == "se emitieron 10"
    assert _dato(devuelta, "recibido") == "recibido 0"
    assert _dato(devuelta, "queda") == "queda 0 pza"
    # El control: la que no se recibió sigue pedida entera.
    assert _dato(_linea(html, 2), "cantidad") == "4 pza"
    assert "se emitieron" not in _linea(html, 2)


def test_si_las_ligadas_rebasan_lo_que_sigue_pedido_lo_dice(client, e):
    """Al PE-98 se le liga «Mortero» 12 bulto a $10.00 (por precio con la línea 2), y le quedaban
    10."""
    e.factura(
        "BV-1960",
        en_diciembre(1),
        Concepto("", "MORTERO", "12", "bulto", "10.00"),
        pedido=e["PE-98"],
    )
    html = _pestana(client, e.tomas, e, "PE-98")

    assert _dato(_linea(html, 2), "ya") == "ya facturado 12 (BV-1960)"
    assert _dato(_linea(html, 2), "queda") == "rebasa por 2 bulto"
    # El control: la línea 1 sigue con lo suyo.
    assert _dato(_linea(html, 1), "queda") == "queda 500 pza"


def test_lo_ligado_en_otra_unidad_no_se_suma_y_no_se_sabe_cuanto_queda(client, e):
    """Al PE-412 se le liga la malla por su SKU en m2 (la línea 7 va en rollo, sin conversión
    segura y a otro precio): «dos cantidades»."""
    e.factura(
        "BV-1995",
        en_diciembre(1, 12),
        Concepto("MALLA-66", "MALLA ELECTROSOLDADA", "40", "m2", "92.50"),
        pedido=e["PE-412"],
    )
    html = _pestana(client, e.tomas, e)

    assert _dato(_linea(html, 7), "ya") == "ya facturado 0 y 40 m2 (BV-1995)"
    assert _dato(_linea(html, 7), "queda") == "no se sabe cuánto queda: dos cantidades"
    # El control: la línea 10 sigue con lo suyo.
    assert _dato(_linea(html, 10), "queda") == "queda 4 pza"


def test_una_linea_cubierta_por_dos_ligadas_las_nombra_a_las_dos(client, e):
    e.factura(
        "BV-1996",
        en_diciembre(1, 12),
        Concepto("", "COLADERA DE PISO", "1", "pza", "145.00"),
        pedido=e["PE-412"],
    )
    linea = _linea(_pestana(client, e.tomas, e), 10)

    assert _dato(linea, "ya") == "ya facturado 3 (BV-1990, BV-1996)"
    assert _dato(linea, "queda") == "queda 3 pza"
