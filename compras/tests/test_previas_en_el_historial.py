"""Corregir o quitar una compra previa queda en el historial de cambios: quién, la obra, el insumo
y lo que decía antes y después. La compra sigue a nombre de quien la capturó; quién la corrigió lo
dice el historial."""

import datetime
from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import previas
from compras.models import CompraPrevia
from compras.tests.utiles import arboleda
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_usuario

pytestmark = pytest.mark.django_db

CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": D("210.5"),
    "fecha": datetime.date(2026, 8, 14),
    "proveedor": "Materiales del Valle",
    "referencia": "F-1234",
}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def otra(g):
    otra = crear_usuario("otra-compradora")
    asignar(otra, "compras", g.obra)
    return otra


@pytest.fixture
def compra(g):
    return previas.guardar(g.compras, g.obra, {**CEMENTO, "partida": g.muros(1)})


def _renglones():
    """Los renglones del historial que son de compras previas (armar la obra deja otros)."""
    return Cambio.objects.filter(descripcion__contains="compra previa")


def _corregir(quien, g, compra, **cambios):
    datos = {**CEMENTO, "partida": compra.partida, **cambios}
    return previas.guardar(quien, g.obra, datos, CompraPrevia.objects.get(pk=compra.pk))


def test_capturar_una_compra_previa_no_deja_renglon(compra):
    assert not _renglones().exists()


def test_corregir_el_precio_dice_quien_y_que_y_deja_las_cifras_en_el_detalle(g, otra, compra):
    _corregir(otra, g, compra, precio=D("99.75"))

    cambio = _renglones().get()
    assert (cambio.quien, cambio.descripcion) == (
        otra,
        f"Corrigió la compra previa de Cemento gris (MAT-CEM) en {g.obra}: precio.",
    )
    assert cambio.detalle == {
        "compra_previa": compra.pk,
        "obra": g.obra.pk,
        "insumo": "MAT-CEM",
        "antes": {"precio": "210.5"},
        "despues": {"precio": "99.75"},
        "montos": {"precio": {"nombre": "precio", "en_pesos": True}},
    }
    compra.refresh_from_db()
    assert (compra.capturada_por, compra.precio) == (g.compras, D("99.75"))


def test_corregir_lo_demas_dice_los_dos_valores_en_la_frase(g, otra, compra):
    unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))

    _corregir(
        otra,
        g,
        compra,
        cantidad=700,
        unidad="kilo",
        fecha=datetime.date(2026, 9, 30),
        proveedor="Cemex",
        referencia="",
        partida=None,
    )

    frase = _renglones().get(quien=otra).descripcion
    for parte in (
        "cantidad 10 → 700",
        "unidad bulto → kilo",
        "factor 1 → 0.02",
        "fecha 14/08/2026 → 30/09/2026",
        "proveedor Materiales del Valle → Cemex",
        "referencia F-1234 → vacío",
        "partida Arboleda sintético · Muros · Entrega de Edificio 1 → A nivel obra (sin partida)",
    ):
        assert parte in frase, parte
    assert "precio" not in frase


def test_corregir_el_insumo_lo_dice_y_nombra_la_compra_por_el_de_antes(g, otra, compra):
    _corregir(otra, g, compra, clave="MAT-ARE", unidad="m3")

    cambio = _renglones().get()
    assert cambio.descripcion.startswith("Corrigió la compra previa de Cemento gris (MAT-CEM) en")
    assert "insumo Cemento gris (MAT-CEM) → Arena (MAT-ARE)" in cambio.descripcion


def test_guardar_sin_cambiar_nada_no_deja_renglon(g, otra, compra):
    _corregir(otra, g, compra)
    assert not _renglones().exists()

    _corregir(otra, g, compra, cantidad=D("10.0001"))  # control: lo mínimo sí
    assert _renglones().count() == 1


def test_una_correccion_rechazada_no_deja_renglon(g, otra, compra):
    with pytest.raises(previas.CompraRechazada):
        _corregir(otra, g, compra, cantidad=0)

    assert not _renglones().exists()


def test_quitar_una_compra_previa_dice_lo_que_tenia(g, otra, compra):
    pk = compra.pk

    previas.quitar(otra, compra)

    assert not CompraPrevia.objects.exists()
    cambio = _renglones().get()
    assert (cambio.quien, cambio.descripcion) == (
        otra,
        f"Quitó la compra previa de Cemento gris (MAT-CEM) en {g.obra}: 10 bulto del 14/08/2026.",
    )
    assert cambio.detalle == {
        "compra_previa": pk,
        "obra": g.obra.pk,
        "insumo": "MAT-CEM",
        "antes": {
            "insumo": "Cemento gris (MAT-CEM)",
            "cantidad": "10",
            "unidad": "bulto",
            "factor": "1",
            "precio": "210.5",
            "fecha": "2026-08-14",
            "proveedor": "Materiales del Valle",
            "referencia": "F-1234",
            "partida": "Arboleda sintético · Muros · Entrega de Edificio 1",
        },
        "montos": {"precio": {"nombre": "precio", "en_pesos": True}},
    }


def test_el_historial_dice_lo_que_la_compra_tenia_en_la_base_y_no_lo_que_traia_la_pantalla(
    g, otra, compra
):
    vieja = CompraPrevia.objects.get(pk=compra.pk)
    _corregir(g.compras, g, compra, precio=D("99.75"), cantidad=12)

    previas.guardar(
        otra, g.obra, {**CEMENTO, "partida": compra.partida, "precio": 150, "cantidad": 7}, vieja
    )

    cambio = _renglones().get(quien=otra)
    assert "cantidad 12 → 7" in cambio.descripcion
    assert cambio.detalle["antes"] == {"cantidad": "12", "precio": "99.75"}
    assert cambio.detalle["despues"] == {"cantidad": "7", "precio": "150"}


def test_quitarla_tambien_dice_lo_que_tenia_en_la_base(g, otra, compra):
    vieja = CompraPrevia.objects.get(pk=compra.pk)
    _corregir(g.compras, g, compra, precio=D("99.75"), cantidad=12)

    previas.quitar(otra, vieja)

    cambio = _renglones().get(quien=otra)
    assert cambio.descripcion.endswith(": 12 bulto del 14/08/2026.")
    assert (cambio.detalle["antes"]["cantidad"], cambio.detalle["antes"]["precio"]) == (
        "12",
        "99.75",
    )


def test_corregir_o_quitar_la_que_alguien_ya_quito(g, otra, compra):
    vieja, la_misma = (CompraPrevia.objects.get(pk=compra.pk) for _ in range(2))
    previas.quitar(g.compras, compra)

    with pytest.raises(previas.CompraRechazada, match="ya no existe"):
        previas.guardar(otra, g.obra, {**CEMENTO, "precio": 1}, vieja)
    previas.quitar(otra, la_misma)

    assert not CompraPrevia.objects.exists()
    assert list(_renglones().values_list("quien", flat=True)) == [g.compras.pk]
