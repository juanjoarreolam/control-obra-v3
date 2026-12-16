"""La tabla de insumos del PDF del pedido mide lo mismo que la franja de entrega y los totales, y
la de la solicitud de cotización lo mismo que las cajas «Facturar a» y «Proveedor» (spec #92,
ticket #102): la columna «Importe» cae bajo el total.

La prueba lee las rayas que dibuja la hoja. ReportLab traza cada raya de una tabla como un
`m`/`l`/`S` dentro de su `cm`, con el grueso de su `w`: la del encabezado de la tabla, de 0.8;
las de sus renglones, de 0.25; la de encima del Total, de 1.2. La franja de entrega es un `re`
relleno de su gris (#EBEBEB), y cada caja de la solicitud un recuadro de cuatro rayas.

Bosques Arboleda le pide cemento a Materiales CIMA a nombre de Constructora Robledo; dentro de los
márgenes de la hoja carta, la franja va de x = 48.52 a 563.48 pt."""

import io
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse
from pypdf import PdfReader

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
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


# Lo que dibuja cada hoja.


@dataclass(frozen=True)
class Raya:
    """Una raya horizontal de la hoja, de `x0` a `x1` a la altura `y`, de grueso `grueso`."""

    x0: float
    x1: float
    y: float
    grueso: float


@dataclass(frozen=True)
class Hoja:
    rayas: list[Raya]
    rellenos: list[tuple[tuple[float, ...], float, float]]  # (color, x0, x1)
    textos: list[tuple[float, float, str]]  # (x, y, texto)

    def donde(self, texto: str) -> tuple[float, float]:
        lugares = [(x, y) for x, y, t in self.textos if t == texto]
        assert len(lugares) == 1, f"«{texto}» sale {len(lugares)} veces en la hoja"
        return lugares[0]

    def raya_sobre(self, texto: str) -> Raya:
        """La raya más cercana encima de `texto` que pasa por donde empieza."""
        x, y = self.donde(texto)
        encima = [r for r in self.rayas if r.x0 <= x <= r.x1 and r.y > y]
        assert encima, f"ninguna raya encima de «{texto}»"
        return min(encima, key=lambda r: r.y)

    def raya_bajo(self, texto: str) -> Raya:
        """La raya más cercana debajo de `texto` que pasa por donde empieza."""
        x, y = self.donde(texto)
        debajo = [r for r in self.rayas if r.x0 <= x <= r.x1 and r.y < y]
        assert debajo, f"ninguna raya debajo de «{texto}»"
        return max(debajo, key=lambda r: r.y)

    def de_grueso(self, grueso: float) -> list[Raya]:
        return [r for r in self.rayas if abs(r.grueso - grueso) < 0.01]


_CON_CIFRAS = {b"w", b"rg", b"m", b"l", b"re"}


def _hojas(pdf: bytes) -> list[Hoja]:
    return [_leer(pagina) for pagina in PdfReader(io.BytesIO(pdf)).pages]


def _leer(pagina) -> Hoja:
    rayas, rellenos, textos = [], [], []
    estado = {"w": 1.0, "rg": (0.0, 0.0, 0.0)}
    guardados, desde, rectangulos = [], None, []

    def en_la_hoja(x, y, cm):
        return x * cm[0] + y * cm[2] + cm[4], x * cm[1] + y * cm[3] + cm[5]

    def visitar(operador, operandos, cm, _tm):
        nonlocal desde, estado
        valores = [float(v) for v in operandos] if operador in _CON_CIFRAS else []
        if operador == b"q":
            guardados.append(dict(estado))
        elif operador == b"Q":
            estado = guardados.pop()
        elif operador == b"w":
            estado["w"] = valores[0]
        elif operador == b"rg":
            estado["rg"] = tuple(valores)
        elif operador == b"m":
            desde = en_la_hoja(*valores, cm)
        elif operador == b"l":
            hasta = en_la_hoja(*valores, cm)
            if desde and abs(desde[1] - hasta[1]) < 0.01:
                x0, x1 = sorted((desde[0], hasta[0]))
                rayas.append(Raya(x0, x1, desde[1], estado["w"]))
            desde = hasta
        elif operador == b"re":
            x, y, ancho, _alto = valores
            rectangulos.append(sorted((en_la_hoja(x, y, cm)[0], en_la_hoja(x + ancho, y, cm)[0])))
        elif operador in (b"f", b"f*", b"B", b"B*"):
            color = tuple(round(v, 6) for v in estado["rg"])
            rellenos.extend((color, x0, x1) for x0, x1 in rectangulos)
            rectangulos.clear()
        elif operador in (b"n", b"S"):
            rectangulos.clear()

    def visitar_texto(texto, cm, tm, _fuente, _tamano):
        if texto.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            textos.append((x, y, " ".join(texto.split())))

    pagina.extract_text(visitor_operand_before=visitar, visitor_text=visitar_texto)
    return Hoja(rayas, rellenos, textos)


def _franja(hoja: Hoja) -> tuple[float, float]:
    """Las orillas de la franja de entrega: el único relleno de su gris."""
    franjas = [(x0, x1) for color, x0, x1 in hoja.rellenos if color == GRIS_DE_LA_FRANJA]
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
    (hoja,) = _hojas(pedidos.pdf(bajo_el_umbral(g, robledo, cima)))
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
    (hoja,) = _hojas(pedidos.pdf(_pedido_de(g, robledo, cima, articulos=1)))
    encabezado = _encabezado(hoja)

    renglones = hoja.de_grueso(0.25)

    assert len(renglones) == 3  # control: una por insumo
    assert [(r.x0, r.x1) for r in renglones] == [(encabezado.x0, encabezado.x1)] * 3
    assert _cerca(encabezado.x0, 48.52) and _cerca(encabezado.x1, 563.48), encabezado


def test_en_un_pedido_de_varias_hojas_el_encabezado_repetido_mide_lo_mismo(g, robledo, cima):
    primera, segunda, *_ = _hojas(pedidos.pdf(_pedido_de(g, robledo, cima, articulos=40)))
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
    (hoja,) = _hojas(_solicitud(client, g, robledo))
    izquierda = hoja.raya_sobre("FACTURAR A").x0
    derecha = hoja.raya_sobre("PROVEEDOR").x1
    assert _cerca(izquierda, 48.52) and _cerca(derecha, 563.48), (izquierda, derecha)
    assert len(hoja.de_grueso(0.25)) == 2  # control: una raya por renglón

    encabezado = _encabezado(hoja)

    assert _cerca(encabezado.x0, 48.52) and _cerca(encabezado.x1, 563.48), encabezado
    assert _cerca(encabezado.x0, izquierda) and _cerca(encabezado.x1, derecha)


# Sin la franja o sin el Total, la lectura sale roja en lugar de comparar contra nada.


def test_sin_franja_ni_total_la_lectura_de_la_hoja_sale_roja(client, g, robledo):
    (hoja,) = _hojas(_solicitud(client, g, robledo))
    assert hoja.raya_sobre("FACTURAR A")  # control: la hoja sí se leyó

    with pytest.raises(AssertionError, match="franjas"):
        _franja(hoja)
    with pytest.raises(AssertionError, match="Total"):
        hoja.raya_sobre("Total")
