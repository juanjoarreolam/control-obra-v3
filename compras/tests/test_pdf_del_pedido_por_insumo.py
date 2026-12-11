"""El PDF del pedido lleva un renglón por insumo del pedido (spec #667, ADR 0027): su
descripción, los folios de sus requisiciones (sin lotes), la cantidad, la unidad, el precio, la
tasa de IVA y el importe, que es la suma de los importes de sus renglones, cada uno al centavo.

Caso base: en Arboleda, R-1 (la más antigua) se capturó con el E2 primero: cemento 6 bultos en
Muros E2 y 4 en Muros E1. R-2 pide cemento 5 bultos en Muros E3 y arena 0.8 m3 en Muros E1.
Cemex cotiza el cemento a 195 el bulto y la arena a 380 el m3.
"""

import io
import re
from dataclasses import replace
from decimal import Decimal as D

import pytest
from pypdf import PdfReader

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.tests.utiles import (
    arboleda,
    cemento_en_tres_lotes,
    con_sku,
    requisitar,
    varilla_y_cemento_del_sku,
)
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db

# pypdf lee cada celda de la tabla en su propia línea: el encabezado, y luego cada renglón con su
# número, su SKU (spec #86), su descripción, lo que va bajo ella (los folios), la cantidad, la
# unidad, el precio, la tasa de IVA y el importe. Una celda vacía no da línea: un renglón sin SKU
# lleva una celda menos.
ENCABEZADO = ["#", "SKU", "Descripción", "Cantidad", "Unidad", "P. unitario", "IVA", "Importe"]


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


def _texto(pdf: bytes) -> str:
    return "\n".join(hoja.extract_text() for hoja in PdfReader(io.BytesIO(pdf)).pages)


def _lineas(pdf: bytes) -> list[str]:
    """Las líneas de texto de todas las hojas, sin espacios de más."""
    return [" ".join(linea.split()) for linea in _texto(pdf).splitlines() if linea.strip()]


def _tabla(pdf: bytes) -> list[tuple[str, ...]]:
    """Los renglones de la tabla, entre su encabezado y el subtotal, cada uno con sus celdas: cada
    renglón termina en su importe, la celda que sigue a la tasa de IVA."""
    lineas = _lineas(pdf)
    largo = len(ENCABEZADO)
    inicio = next(i for i in range(len(lineas)) if lineas[i : i + largo] == ENCABEZADO) + largo
    renglones, renglon = [], []
    for celda in lineas[inicio : lineas.index("Subtotal", inicio)]:
        renglon.append(celda)
        if len(renglon) >= 2 and re.fullmatch(r"\d+ %", renglon[-2]):
            renglones.append(tuple(renglon))
            renglon = []
    assert not renglon, f"celdas sueltas al final de la tabla: {renglon}"
    return renglones


def _totales(pdf: bytes) -> list[tuple[str, str]]:
    """El subtotal, el IVA y el total, cada uno con su cifra."""
    lineas = _lineas(pdf)
    inicio = lineas.index("Subtotal", lineas.index("Importe"))
    return list(
        zip(lineas[inicio : inicio + 6 : 2], lineas[inicio + 1 : inicio + 6 : 2], strict=True)
    )


def _pedir(g, proveedor, empresa, propuesta=None):
    propuesta = pedidos.propuesta(g.obra, proveedor) if propuesta is None else propuesta
    return pedidos.crear(g.compras, g.obra, proveedor, empresa, propuesta)


def test_un_renglon_por_insumo_con_los_folios_de_sus_requisiciones_y_sin_los_lotes(
    g, cemex, robledo
):
    cemento_en_tres_lotes(g, cemex)
    pedido = _pedir(g, cemex, robledo)

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "Arena", "R-2", "0.8", "m3", "$380.00", "16 %", "$304.00"),
        ("2", "Cemento gris", "R-1, R-2", "15", "bulto", "$195.00", "16 %", "$2,925.00"),
    ]
    assert _totales(pdf) == [("Subtotal", "$3,229.00"), ("IVA", "$516.64"), ("Total", "$3,745.64")]
    assert "Edificio" not in _texto(pdf)


def test_el_importe_del_insumo_suma_los_de_sus_renglones_cada_uno_al_centavo(g, cemex, robledo):
    # 3 bultos a 33.335 dan 100.005, que al centavo es 100.01; cada lote, 33.34, y los tres,
    # 100.02. El IVA de cada uno, 5.33: 15.99, y no los 16.00 del 16 % de 100.02.
    requisitar(
        g, (g.muros(1), "MAT-CEM", "1"), (g.muros(2), "MAT-CEM", "1"), (g.muros(3), "MAT-CEM", "1")
    )
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("33.335"))])
    pedido = _pedir(g, cemex, robledo)

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "Cemento gris", "R-1", "3", "bulto", "$33.335", "16 %", "$100.02"),
    ]
    assert _totales(pdf) == [("Subtotal", "$100.02"), ("IVA", "$15.99"), ("Total", "$116.01")]
    assert (pedido.subtotal, pedido.iva, pedido.total) == (D("100.02"), D("15.99"), D("116.01"))


def test_un_total_de_mas_de_diez_millones_cabe_en_un_renglon(g, cemex, robledo):
    # 500 toneladas a 21,286 son 10,643,000.00; con el 16 %, 12,345,880.00: ocho cifras enteras,
    # en la letra grande del total.
    g.obra.umbral_de_autorizacion = D("20000000")
    g.obra.save()
    acero = bolsa.pedir(g.residente, g.obra, "Acero de refuerzo", "ton", D("500"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(acero, D("21286"))])

    pdf = pedidos.pdf(_pedir(g, cemex, robledo))

    assert _totales(pdf) == [
        ("Subtotal", "$10,643,000.00"),
        ("IVA", "$1,702,880.00"),
        ("Total", "$12,345,880.00"),
    ]


def test_la_bolsa_sale_como_hoy_un_renglon_por_articulo_al_final(g, cemex, robledo):
    cemento_en_tres_lotes(g, cemex)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    pedido = _pedir(g, cemex, robledo)
    en_la_bolsa = f"{guantes.folio} · bolsa de la obra"

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "Arena", "R-2", "0.8", "m3", "$380.00", "16 %", "$304.00"),
        ("2", "Cemento gris", "R-1, R-2", "15", "bulto", "$195.00", "16 %", "$2,925.00"),
        ("3", "Guantes de carnaza", en_la_bolsa, "2", "par", "$40.00", "16 %", "$80.00"),
    ]
    assert _totales(pdf) == [("Subtotal", "$3,309.00"), ("IVA", "$529.44"), ("Total", "$3,838.44")]


def test_un_pedido_viejo_con_dos_iva_para_el_cemento_da_dos_renglones(g, cemex, robledo):
    cemento_en_tres_lotes(g, cemex)
    propuesta = [
        replace(r, tasa_de_iva=8) if r.fila.partida_id == g.muros(2).pk else r
        for r in pedidos.propuesta(g.obra, cemex)
    ]
    pedido = _pedir(g, cemex, robledo, propuesta)

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "Arena", "R-2", "0.8", "m3", "$380.00", "16 %", "$304.00"),
        ("2", "Cemento gris", "R-1, R-2", "9", "bulto", "$195.00", "16 %", "$1,755.00"),
        ("3", "Cemento gris", "R-1", "6", "bulto", "$195.00", "8 %", "$1,170.00"),
    ]
    # El IVA: 48.64 de la arena, 124.80 y 156.00 del cemento de E1 y E3, y 93.60 del de E2.
    assert _totales(pdf) == [("Subtotal", "$3,229.00"), ("IVA", "$423.04"), ("Total", "$3,652.04")]
    assert pedido.total == D("3652.04")


def test_la_columna_sku_va_entre_el_numero_y_la_descripcion_y_vacia_sin_sku(g, cemex, robledo):
    varilla, _ = varilla_y_cemento_del_sku(g)
    requisitar(g, (g.muros(1), "ACE-038", "0.8"), (g.muros(1), "CEM-50", "4"))
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(varilla, D("380")), Precio(g.insumo("CEM-50"), D("195"))],
    )
    pedido = _pedir(g, cemex, robledo)
    con_sku(pedido, varilla, "VAR-38")

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "VAR-38", "Varilla corrugada", "R-1", "0.8", "m3", "$380.00", "16 %", "$304.00"),
        ("2", "Cemento gris", "R-1", "4", "bulto", "$195.00", "16 %", "$780.00"),
    ]


def test_la_varilla_de_dos_requisiciones_con_el_mismo_sku_es_una_sola_fila(g, cemex, robledo):
    varilla, _ = varilla_y_cemento_del_sku(g)
    requisitar(g, (g.muros(1), "ACE-038", "0.8"))
    requisitar(g, (g.muros(2), "ACE-038", "0.5"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(varilla, D("380"))])
    pedido = _pedir(g, cemex, robledo)
    con_sku(pedido, varilla, "VAR-38")

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "VAR-38", "Varilla corrugada", "R-1, R-2", "1.3", "m3", "$380.00", "16 %", "$494.00"),
    ]


# Los anchos de las columnas (spec #86): una palabra que no cabe en su celda sale partida a media
# palabra, en dos líneas de la celda.


def _pedido_de_varilla(g, cemex, robledo, *, sku: str = "", **de_la_varilla):
    """El pedido de 0.8 de varilla (ACE-038) de R-1 a 380, con `sku`; `de_la_varilla` le cambia
    antes la unidad de Opus o la descripción."""
    varilla, _ = varilla_y_cemento_del_sku(g)
    if de_la_varilla:
        Insumo.objects.filter(pk=varilla.pk).update(**de_la_varilla)
        varilla.refresh_from_db()
    requisitar(g, (g.muros(1), "ACE-038", "0.8"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(varilla, D("380"))])
    pedido = _pedir(g, cemex, robledo)
    con_sku(pedido, varilla, sku)
    return pedido


@pytest.mark.parametrize(
    "unidad", ["Tonelada", "CUBETA", "Kilogramo", "Paquete", "Cartucho", "Galones"]
)
def test_el_nombre_de_la_unidad_sale_entero_en_su_columna(g, cemex, robledo, unidad):
    pedido = _pedido_de_varilla(g, cemex, robledo, unidad=unidad)

    assert _tabla(pedidos.pdf(pedido)) == [
        ("1", "Varilla corrugada", "R-1", "0.8", unidad, "$380.00", "16 %", "$304.00"),
    ]


@pytest.mark.parametrize("sku", ["7501234567890", "CMX-CPC30R"])
def test_un_codigo_de_barras_o_una_clave_de_diez_letras_sale_entero_en_la_columna_sku(
    g, cemex, robledo, sku
):
    pedido = _pedido_de_varilla(g, cemex, robledo, sku=sku)

    assert _tabla(pedidos.pdf(pedido)) == [
        ("1", sku, "Varilla corrugada", "R-1", "0.8", "m3", "$380.00", "16 %", "$304.00"),
    ]


def test_junto_a_un_sku_la_descripcion_larga_sigue_en_renglones_de_palabras_enteras(
    g, cemex, robledo
):
    descripcion = "Impermeabilizante prefabricado de poliéster reforzado con gravilla de 4.5 mm"
    pedido = _pedido_de_varilla(g, cemex, robledo, sku="7501234567890", descripcion=descripcion)

    ((numero, sku, *lineas, folios, cantidad, _unidad, _precio, _iva, _importe),) = _tabla(
        pedidos.pdf(pedido)
    )

    assert (numero, sku, folios, cantidad) == ("1", "7501234567890", "R-1", "0.8")
    assert len(lineas) > 1  # control: no cabe en un renglón
    assert " ".join(lineas) == descripcion


def test_un_sku_con_signos_de_html_sale_tal_cual(g, cemex, robledo):
    pedido = _pedido_de_varilla(g, cemex, robledo, sku="A<B&C>D")

    assert _tabla(pedidos.pdf(pedido)) == [
        ("1", "A<B&C>D", "Varilla corrugada", "R-1", "0.8", "m3", "$380.00", "16 %", "$304.00"),
    ]
