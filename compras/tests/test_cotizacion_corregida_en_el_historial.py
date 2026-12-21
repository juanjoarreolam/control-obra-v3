"""Toda corrección que cambia algo de una cotización deja su renglón en el historial de cambios, la
use un pedido o no: así queda a la vista, por ejemplo, la vigencia que se alargó antes de pedir.
Guardarla sin cambiar nada no deja renglón, y capturar una nueva tampoco: no es una corrección.
La que ya usa un pedido lo dice en su frase (`test_cotizacion_que_ya_usa_un_pedido.py`)."""

import datetime
from decimal import Decimal as D

import pytest

from compras import cotizaciones, proveedores
from compras.cotizaciones import Condiciones, CotizacionRechazada, Precio
from compras.models import Cotizacion
from compras.tests.utiles import arboleda, requisitar
from cuentas.models import Cambio

pytestmark = pytest.mark.django_db

DEL_10_DE_DICIEMBRE = datetime.date(2026, 12, 10)
VENCIDA = datetime.date(2026, 12, 15)
HASTA_ENERO = datetime.date(2027, 1, 15)


@pytest.fixture
def g():
    g = arboleda(obra="Torre Norte")
    requisitar(g, (g.muros(1), "MAT-CEM", "2"), (g.muros(1), "MAT-ARE", "3"))
    return g


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def cotizacion(g, cemex):
    """La de Cemex del 10/12/2026, del cemento a 195 el bulto y ya vencida, que no usa ningún
    pedido."""
    return cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("195"))],
        fecha=DEL_10_DE_DICIEMBRE,
        condiciones=Condiciones(vigencia=VENCIDA),
    )


def _corregir(g, cotizacion, precios=None, *, vigencia=VENCIDA, proveedor=None):
    cotizaciones.corregir(
        g.compras,
        Cotizacion.objects.get(pk=cotizacion.pk),
        precios or [Precio(g.insumo("MAT-CEM"), D("195"))],
        fecha=DEL_10_DE_DICIEMBRE,
        condiciones=Condiciones(vigencia=vigencia),
        proveedor=proveedor,
    )


def _nuevos(antes: int) -> list[Cambio]:
    return list(Cambio.objects.order_by("pk")[antes:])


def test_alargar_la_vigencia_de_una_que_nadie_pidio_queda_en_el_historial(g, cotizacion):
    antes = Cambio.objects.count()

    _corregir(g, cotizacion, vigencia=HASTA_ENERO)

    (cambio,) = _nuevos(antes)
    assert (cambio.quien, cambio.descripcion) == (
        g.compras,
        "Corrigió la cotización de Cemex · 10/12/2026 en Torre Norte: "
        "vigencia 15/12/2026 → 15/01/2027.",
    )
    assert cambio.detalle == {
        "cotizacion": cotizacion.pk,
        "obra": g.obra.pk,
        "pedidos": [],
        "antes": {"vigencia": "2026-12-15"},
        "despues": {"vigencia": "2027-01-15"},
    }


def test_el_precio_se_nombra_en_la_frase_y_sus_cifras_van_en_el_detalle(g, cotizacion):
    antes = Cambio.objects.count()

    _corregir(g, cotizacion, [Precio(g.insumo("MAT-CEM"), D("210.5"))])

    (cambio,) = _nuevos(antes)
    assert cambio.descripcion == (
        f"Corrigió la cotización de Cemex · 10/12/2026 en Torre Norte: "
        f"precio de {g.insumo('MAT-CEM')}."
    )
    assert "195" not in cambio.descripcion and "210" not in cambio.descripcion
    assert cambio.detalle["antes"] == {"precio de MAT-CEM": "195 por bulto"}
    assert cambio.detalle["despues"] == {"precio de MAT-CEM": "210.5 por bulto"}
    assert cambio.detalle["pedidos"] == []


def test_varias_cosas_en_un_solo_guardado_dejan_un_renglon_con_el_proveedor_de_antes(g, cotizacion):
    la_loma = proveedores.obtener_o_dar_de_alta(g.compras, "Materiales La Loma")
    antes = Cambio.objects.count()

    _corregir(
        g,
        cotizacion,
        [Precio(g.insumo("MAT-CEM"), D("195")), Precio(g.insumo("MAT-ARE"), D("290"))],
        vigencia=HASTA_ENERO,
        proveedor=la_loma,
    )

    (cambio,) = _nuevos(antes)
    assert cambio.descripcion == (
        "Corrigió la cotización de Cemex · 10/12/2026 en Torre Norte: "
        "proveedor Cemex → Materiales La Loma; "
        f"vigencia 15/12/2026 → 15/01/2027; precio de {g.insumo('MAT-ARE')}."
    )
    assert cambio.detalle["despues"] == {
        "proveedor": "Materiales La Loma",
        "vigencia": "2027-01-15",
        "precio de MAT-ARE": "290 por m3",
    }


def test_dos_correcciones_dejan_dos_renglones_y_la_segunda_parte_de_la_primera(g, cotizacion):
    antes = Cambio.objects.count()

    _corregir(g, cotizacion, [Precio(g.insumo("MAT-CEM"), D("210.5"))])
    _corregir(g, cotizacion, [Precio(g.insumo("MAT-CEM"), D("220"))])

    primera, segunda = _nuevos(antes)
    assert primera.detalle["despues"] == {"precio de MAT-CEM": "210.5 por bulto"}
    assert segunda.detalle["antes"] == {"precio de MAT-CEM": "210.5 por bulto"}
    assert segunda.detalle["despues"] == {"precio de MAT-CEM": "220 por bulto"}


def test_guardarla_igual_no_deja_renglon(g, cotizacion):
    antes = Cambio.objects.count()

    _corregir(g, cotizacion)

    assert _nuevos(antes) == []


def test_capturar_una_nueva_no_es_una_correccion(g, cemex, cotizacion):
    antes = Cambio.objects.count()

    otra = cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(g.insumo("MAT-ARE"), D("290"))], fecha=VENCIDA
    )

    assert _nuevos(antes) == []
    assert Cotizacion.objects.filter(pk=otra.pk).exists()  # control: sí se capturó


def test_una_correccion_rechazada_no_deja_renglon_ni_cambia_la_cotizacion(g, cotizacion):
    antes = Cambio.objects.count()

    with pytest.raises(CotizacionRechazada, match="anterior a la fecha"):
        _corregir(
            g,
            cotizacion,
            [Precio(g.insumo("MAT-CEM"), D("210.5"))],
            vigencia=datetime.date(2026, 12, 9),
        )

    assert _nuevos(antes) == []
    cotizacion.refresh_from_db()
    assert cotizacion.vigencia == VENCIDA
    assert [r.precio for r in cotizacion.renglones.all()] == [D("195")]
