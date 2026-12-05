"""Los comparativos se leen de una vez (spec #765, ticket #769): los de todos los insumos del
pedido por autorizar que abre dirección y los de todos los renglones de la cotización que compras
corrige, con las mismas lecturas cuantos insumos o renglones lleven.

Caso base: obra Arboleda con el umbral en $500. R-1 pide cemento en Muros de los tres edificios
(4, 6 y 5 bultos); R-2, cemento 4 en Muros del Edificio 1, arena 0.8 m3 en Muros del Edificio 2 y
EQ-REV 2 en Muros del Edificio 3. Cemex cotiza el cemento a $195, la arena a $380 y EQ-REV a $450;
Holcim cotiza el cemento a $199; compras eligió a Cemex para el cemento. El pedido de solo cemento
lleva lo de R-1 y el otro lo de R-2: los dos quedan por autorizar.
"""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import bolsa, comparativo, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, EstadoDePedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    con_el_cemento_de_e3_en_kilos,
    requisitar,
)
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

COTIZACIONES = '"compras_renglondecotizacion"'
BOLSA = '"compras_articulodelabolsa"'


@pytest.fixture
def g():
    obra = arboleda()
    obra.obra.umbral_de_autorizacion = D("500")
    obra.obra.save()
    return obra


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def holcim(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Holcim")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


def _requisiciones(g):
    r1 = requisitar(
        g, (g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-CEM", "6"), (g.muros(3), "MAT-CEM", "5")
    )
    r2 = requisitar(
        g, (g.muros(1), "MAT-CEM", "4"), (g.muros(2), "MAT-ARE", "0.8"), (g.muros(3), "EQ-REV", "2")
    )
    return r1, r2


def _cotizar(g, cemex, holcim, *otros):
    """Cemex: el cemento a $195, la arena a $380, EQ-REV a $450 y `otros`; Holcim, el cemento a
    $199; compras elige a Cemex para el cemento."""
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [
            Precio(g.insumo("MAT-CEM"), D("195")),
            Precio(g.insumo("MAT-ARE"), D("380")),
            Precio(g.insumo("EQ-REV"), D("450")),
            *otros,
        ],
    )
    cotizaciones.capturar(g.compras, g.obra, holcim, [Precio(g.insumo("MAT-CEM"), D("199"))])
    comparativo.elegir(g.compras, g.insumo("MAT-CEM"), cemex)


def _por_autorizar(g, cemex, robledo, cual, cambiar=lambda propuesta: propuesta):
    """El pedido por autorizar a Cemex de lo propuesto que `cual` escoge."""
    propuesta = cambiar([r for r in pedidos.propuesta(g.obra, cemex) if cual(r.fila)])
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        propuesta,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    return pedido


def _de(requisicion):
    return lambda fila: getattr(fila, "requisicion_id", None) == requisicion.pk


def _pantalla(client, quien, pedido) -> str:
    client.force_login(quien)
    return client.get(reverse("compras:pedido", args=[pedido.pk])).text


def _consultas(client, quien, pedido) -> tuple[list[str], str]:
    _pantalla(client, quien, pedido)
    with CaptureQueriesContext(connection) as hechas:
        html = _pantalla(client, quien, pedido)
    return [q["sql"] for q in hechas.captured_queries], html


def _cuentas(html) -> list[tuple[str, str]]:
    """(texto del encabezado, lo que dice su «Cotizaciones de este insumo») de cada insumo del
    pedido, en su orden."""
    cuentas = []
    for detalle in elementos(html, "[data-detalle-del-insumo]"):
        encabezado = elemento(detalle, "[data-encabezado-del-insumo]")
        ofertas = elementos(encabezado, "[data-ofertas]")
        cuentas.append((texto(encabezado), texto(ofertas[0]) if ofertas else ""))
    return cuentas


def _cuenta_de(html, clave) -> list[str]:
    """Lo que dice el «Cotizaciones de este insumo» de cada insumo del pedido de `clave`."""
    return [
        ofertas.split(" Cemex")[0].split(" Holcim")[0]
        for encabezado, ofertas in _cuentas(html)
        if clave in encabezado
    ]


def test_direccion_abre_el_pedido_de_tres_insumos_con_las_lecturas_del_de_uno(
    client, g, cemex, holcim, robledo
):
    r1, r2 = _requisiciones(g)
    _cotizar(g, cemex, holcim)
    de_cemento = _por_autorizar(g, cemex, robledo, _de(r1))
    de_tres = _por_autorizar(g, cemex, robledo, _de(r2))

    de_uno, html_de_uno = _consultas(client, g.direccion, de_cemento)
    de_tres_insumos, html_de_tres = _consultas(client, g.direccion, de_tres)

    assert _cuenta_de(html_de_uno, "MAT-CEM") == ["Cotizaciones de este insumo (2)"]
    assert [_cuenta_de(html_de_tres, clave) for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV")] == [
        ["Cotizaciones de este insumo (2)"],
        ["Cotizaciones de este insumo (1)"],
        ["Cotizaciones de este insumo (1)"],
    ]
    assert len(de_tres_insumos) == len(de_uno)


def test_cada_insumo_del_pedido_trae_sus_propias_ofertas(client, g, cemex, holcim, robledo):
    r1, r2 = _requisiciones(g)
    _cotizar(g, cemex, holcim)
    _por_autorizar(g, cemex, robledo, _de(r1))
    de_tres = _por_autorizar(g, cemex, robledo, _de(r2))

    html = _pantalla(client, g.direccion, de_tres)

    ofertas = {
        clave: oferta
        for encabezado, oferta in _cuentas(html)
        for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV")
        if clave in encabezado
    }
    assert "$195.00" in ofertas["MAT-CEM"] and "Holcim · $199.00" in ofertas["MAT-CEM"]
    assert "$380.00" in ofertas["MAT-ARE"] and "Holcim" not in ofertas["MAT-ARE"]
    assert "$450.00" in ofertas["EQ-REV"] and "$380.00" not in ofertas["EQ-REV"]


def test_un_articulo_de_la_bolsa_suma_solo_la_lectura_de_la_bolsa(
    client, g, cemex, holcim, robledo
):
    r1, r2 = _requisiciones(g)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    _cotizar(g, cemex, holcim, Precio(guantes, D("85")))
    de_cemento = _por_autorizar(g, cemex, robledo, _de(r1))
    cemento_de_r2 = r2.renglones.get(insumo__clave="MAT-CEM").pk
    con_guantes = _por_autorizar(
        g,
        cemex,
        robledo,
        lambda fila: isinstance(fila, ArticuloDeLaBolsa) or fila.pk == cemento_de_r2,
    )

    de_uno, _ = _consultas(client, g.direccion, de_cemento)
    de_dos, html = _consultas(client, g.direccion, con_guantes)

    [de_los_guantes] = [o for e, o in _cuentas(html) if "B-1" in e]
    assert "Cotizaciones de este insumo (1)" in de_los_guantes and "$85.00" in de_los_guantes
    assert len(de_dos) == len(de_uno) + 1
    assert sum(BOLSA in q for q in de_dos) == sum(BOLSA in q for q in de_uno) + 1


def test_el_cemento_en_dos_insumos_del_pedido_comparte_su_comparativo(
    client, g, cemex, holcim, robledo
):
    """El cemento de R-1, con el de Muros del Edificio 3 en kilos, son dos insumos del pedido; se
    compara con el pedido del cemento de R-2, que es uno."""
    r1, r2 = _requisiciones(g)
    _cotizar(g, cemex, holcim)
    en_kilos = _por_autorizar(
        g, cemex, robledo, _de(r1), lambda propuesta: con_el_cemento_de_e3_en_kilos(g, propuesta)
    )
    cemento_de_r2 = r2.renglones.get(insumo__clave="MAT-CEM").pk
    de_uno = _por_autorizar(g, cemex, robledo, lambda fila: fila.pk == cemento_de_r2)

    con_dos, html = _consultas(client, g.direccion, en_kilos)
    con_uno, html_de_uno = _consultas(client, g.direccion, de_uno)

    assert _cuenta_de(html, "MAT-CEM") == ["Cotizaciones de este insumo (2)"] * 2
    assert _cuenta_de(html_de_uno, "MAT-CEM") == ["Cotizaciones de este insumo (2)"]
    assert len(con_dos) == len(con_uno)


def test_compras_no_ve_los_comparativos_ni_lee_cotizaciones(client, g, cemex, holcim, robledo):
    r1, r2 = _requisiciones(g)
    _cotizar(g, cemex, holcim)
    _por_autorizar(g, cemex, robledo, _de(r1))
    de_tres = _por_autorizar(g, cemex, robledo, _de(r2))

    de_compras, html_de_compras = _consultas(client, g.compras, de_tres)
    de_direccion, html_de_direccion = _consultas(client, g.direccion, de_tres)

    assert "Cotizaciones de este insumo" not in html_de_compras
    assert not any(COTIZACIONES in q for q in de_compras)
    # Control: dirección sí las ve, y las lee una vez.
    assert len(elementos(html_de_direccion, "[data-ofertas]")) == 3
    assert sum(COTIZACIONES in q for q in de_direccion) == 1


def test_los_comparativos_de_varios_items_son_los_de_cada_uno_sin_repetidos(
    g, cemex, holcim, django_assert_num_queries
):
    _requisiciones(g)
    _cotizar(g, cemex, holcim)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")

    with django_assert_num_queries(3):  # lo por pedir, las cotizaciones y las elecciones
        varios = comparativo.de_varios(g.obra, [cemento, arena, cemento])

    assert list(varios) == [cemento, arena]
    assert varios[cemento] == comparativo.de(cemento)
    assert varios[arena] == comparativo.de(arena)
    assert [o.proveedor.nombre for o in varios[cemento].ofertas] == ["Cemex", "Holcim"]
    assert varios[cemento].elegida.proveedor == cemex
    assert (varios[arena].cantidad, [o.precio for o in varios[arena].ofertas]) == (
        D("0.8"),
        [D("380")],
    )


# La cotización que compras corrige.


def _corregir(client, g, cotizacion) -> tuple[int, str]:
    client.force_login(g.compras)
    url = reverse("compras:cotizacion", args=[cotizacion.pk])
    client.get(url)
    with CaptureQueriesContext(connection) as hechas:
        html = client.get(url).text
    return len(hechas), html


def _precios(html, g) -> list[tuple[str, str]]:
    """(clave del insumo, precio en su campo) de cada renglón del formulario de corrección, en su
    orden."""
    formulario = elemento(html, "[data-correccion]")
    claves = {f"i{g.insumo(c).pk}": c for c in ("MAT-CEM", "MAT-ARE", "EQ-REV")}
    precios = []
    for renglon in elementos(formulario, "[data-renglon]"):
        clave = re.search(r'data-renglon="([^"]*)"', renglon).group(1)
        campo = re.search(rf'<input[^>]*name="precio-{clave}"[^>]*>', renglon).group(0)
        valor = re.search(r'value="([^"]*)"', campo)
        precios.append((claves[clave], valor.group(1) if valor else ""))
    return precios


def test_compras_corrige_la_cotizacion_de_tres_renglones_con_las_lecturas_de_la_de_uno(
    client, g, cemex
):
    _requisiciones(g)
    de_cemento = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))]
    )
    de_tres = cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [
            Precio(g.insumo("MAT-CEM"), D("195")),
            Precio(g.insumo("MAT-ARE"), D("380")),
            Precio(g.insumo("EQ-REV"), D("450")),
        ],
    )

    de_uno, html_de_uno = _corregir(client, g, de_cemento)
    de_tres_renglones, html_de_tres = _corregir(client, g, de_tres)

    assert _precios(html_de_tres, g) == [
        ("MAT-CEM", "195"),
        ("MAT-ARE", "380"),
        ("EQ-REV", "450"),
    ]
    # La arena y EQ-REV, por pedir, siguen después del cemento para cotizarlas, como lo por
    # cotizar: por clave.
    assert _precios(html_de_uno, g) == [("MAT-CEM", "195"), ("EQ-REV", ""), ("MAT-ARE", "")]
    assert de_tres_renglones == de_uno
