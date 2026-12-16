"""La tabla de insumos del PDF del pedido mide lo mismo que la franja de entrega y los totales, y
la de la solicitud de cotización lo mismo que las cajas «Facturar a» y «Proveedor» (spec #92,
ticket #102): la columna «Importe» cae bajo el total.

La prueba lee las rayas que dibuja la hoja (`hojas_del_pdf`). ReportLab traza cada raya de una
tabla como un `m`/`l`/`S` dentro de su `cm`, con el grueso de su `w`: la del encabezado de la
tabla, de 0.8; las de sus renglones, de 0.25; la de encima del Total, de 1.2. La franja de entrega
es un `re` relleno de su gris (#EBEBEB), y cada caja de la solicitud un recuadro de cuatro rayas.

Bosques Arboleda le pide cemento a Materiales CIMA a nombre de Constructora Robledo; dentro de los
márgenes de la hoja carta, la franja va de x = 48.52 a 563.48 pt."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.tests.hojas_del_pdf import Hoja, Raya, hojas
from compras.tests.utiles import arboleda, bajo_el_umbral, requisitar
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db

HOLGURA = 0.5  # pt
GRIS_DE_LA_FRANJA = (0.921569, 0.921569, 0.921569)


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cima(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Materiales CIMA")


def _franja(hoja: Hoja) -> tuple[float, float]:
    """Las orillas de la franja de entrega: el único relleno de su gris."""
    franjas = [(r.x0, r.x1) for r in hoja.rellenos if r.color == GRIS_DE_LA_FRANJA]
    assert len(franjas) == 1, f"la hoja trae {len(franjas)} franjas de entrega"
    return franjas[0]


def _encabezado(hoja: Hoja) -> Raya:
    """La raya bajo el encabezado de la tabla, la de 0.8 bajo «Descripción»."""
    raya = hoja.raya_bajo("Descripción")
    assert _cerca(raya.grueso, 0.8), raya
    return raya


def _cerca(a: float, b: float) -> bool:
    return abs(a - b) <= HOLGURA


# El pedido.


def test_la_tabla_del_pedido_va_de_orilla_a_orilla_de_la_franja_y_termina_con_el_total(
    g, robledo, cima
):
    (hoja,) = hojas(pedidos.pdf(bajo_el_umbral(g, robledo, cima)))
    izquierda, derecha = _franja(hoja)
    total = hoja.raya_sobre("Total")
    assert _cerca(izquierda, 48.52) and _cerca(derecha, 563.48), (izquierda, derecha)
    assert _cerca(total.x1, 563.48), total

    encabezado = _encabezado(hoja)

    assert _cerca(encabezado.x0, 48.52) and _cerca(encabezado.x1, 563.48), encabezado
    assert _cerca(encabezado.x0, izquierda) and _cerca(encabezado.x1, derecha)
    assert _cerca(encabezado.x1, total.x1)


def _pedido_de(g, robledo, cima, articulos: int):
    """El pedido a CIMA de 2 bultos de cemento, 0.5 m3 de arena y `articulos` de la bolsa, emitido
    al crearlo."""
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    requisitar(g, (g.muros(1), "MAT-CEM", "2"), (g.muros(1), "MAT-ARE", "0.5"))
    guantes = [
        bolsa.pedir(g.residente, g.obra, f"Guante {n}", "par", D("1")) for n in range(articulos)
    ]
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cima,
        [
            Precio(g.insumo("MAT-CEM"), D("195")),
            Precio(g.insumo("MAT-ARE"), D("380")),
            *(Precio(guante, D("40")) for guante in guantes),
        ],
    )
    return pedidos.crear(g.compras, g.obra, cima, robledo, pedidos.propuesta(g.obra, cima))


def test_las_rayas_de_los_renglones_tienen_los_extremos_de_la_del_encabezado(g, robledo, cima):
    (hoja,) = hojas(pedidos.pdf(_pedido_de(g, robledo, cima, articulos=1)))
    encabezado = _encabezado(hoja)

    renglones = hoja.de_grueso(0.25)

    assert len(renglones) == 3  # control: una por insumo
    assert [(r.x0, r.x1) for r in renglones] == [(encabezado.x0, encabezado.x1)] * 3
    assert _cerca(encabezado.x0, 48.52) and _cerca(encabezado.x1, 563.48), encabezado


def test_en_un_pedido_de_varias_hojas_el_encabezado_repetido_mide_lo_mismo(g, robledo, cima):
    primera, segunda, *_ = hojas(pedidos.pdf(_pedido_de(g, robledo, cima, articulos=40)))
    izquierda, derecha = _franja(primera)
    assert "Guante 39" not in " ".join(t for _, _, t in primera.textos)  # control: no cupo

    repetido = _encabezado(segunda)

    assert _cerca(repetido.x0, 48.52) and _cerca(repetido.x1, 563.48), repetido
    assert _cerca(repetido.x0, izquierda) and _cerca(repetido.x1, derecha)


# La solicitud de cotización.


def _solicitud(client, g, empresa) -> bytes:
    """La solicitud a quien corresponda de 10 bultos de cemento y 0.8 m3 de arena."""
    requisitar(g, (g.muros(1), "MAT-CEM", "10"), (g.muros(1), "MAT-ARE", "0.8"))
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    client.force_login(g.compras)
    respuesta = client.post(
        reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk]),
        {
            "empresa": empresa.pk,
            "lugar_de_entrega": "Calle Pino 12, Durango",
            "fecha_limite": "2026-11-26",
            "contacto": "Karla Ibarra · compras@robledo.mx",
            f"incluir-i{cemento.pk}": "on",
            f"cantidad-i{cemento.pk}": "10",
            f"incluir-i{arena.pk}": "on",
            f"cantidad-i{arena.pk}": "0.8",
        },
    )
    assert respuesta["Content-Type"] == "application/pdf"
    return respuesta.content


def test_la_tabla_de_la_solicitud_va_de_facturar_a_hasta_proveedor(client, g, robledo):
    (hoja,) = hojas(_solicitud(client, g, robledo))
    izquierda = hoja.raya_sobre("FACTURAR A").x0
    derecha = hoja.raya_sobre("PROVEEDOR").x1
    assert _cerca(izquierda, 48.52) and _cerca(derecha, 563.48), (izquierda, derecha)
    assert len(hoja.de_grueso(0.25)) == 2  # control: una raya por renglón

    encabezado = _encabezado(hoja)

    assert _cerca(encabezado.x0, 48.52) and _cerca(encabezado.x1, 563.48), encabezado
    assert _cerca(encabezado.x0, izquierda) and _cerca(encabezado.x1, derecha)


# Sin la franja o sin el Total, la lectura sale roja en lugar de comparar contra nada.


def test_sin_franja_ni_total_la_lectura_de_la_hoja_sale_roja(client, g, robledo):
    (hoja,) = hojas(_solicitud(client, g, robledo))
    assert hoja.raya_sobre("FACTURAR A")  # control: la hoja sí se leyó

    with pytest.raises(AssertionError, match="franjas"):
        _franja(hoja)
    with pytest.raises(AssertionError, match="Total"):
        hoja.raya_sobre("Total")
