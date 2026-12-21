"""Dos correcciones a la vez de la misma compra previa, o de la misma cotización, la use un pedido
o no (enmienda del 2026-12-18 al ADR 0010): la segunda espera a que la primera confirme antes de
leer lo que corrige, y su renglón en el historial dice lo que la primera dejó, no lo que había
cuando las dos se abrieron."""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from compras import cotizaciones, pedidos, previas, proveedores
from compras.cotizaciones import Precio
from compras.models import CompraPrevia, Cotizacion
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    constructora_robledo,
    requisitar,
)
from cuentas import historial
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": D("210.5"),
    "fecha": datetime.date(2026, 8, 14),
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
def ya_corregida(monkeypatch):
    """La primera, detenida con su corrección escrita y sin confirmar."""
    return hilos.detener(monkeypatch, historial, "registrar_cambio")


def _corregir_la_previa(quien, g, compra, precio: str) -> None:
    previas.guardar(
        quien, g.obra, {**CEMENTO, "precio": D(precio)}, CompraPrevia.objects.get(pk=compra.pk)
    )


def test_dos_correcciones_de_una_compra_previa(g, otra, ya_corregida):
    compra = previas.guardar(g.compras, g.obra, CEMENTO)

    for hilo in hilos.la_segunda_espera(
        ya_corregida,
        lambda: _corregir_la_previa(g.compras, g, compra, "99.75"),
        lambda: _corregir_la_previa(otra, g, compra, "150"),
    ):
        hilo.resultado()

    assert CompraPrevia.objects.get().precio == D("150")
    de_la_segunda = Cambio.objects.get(quien=otra).detalle
    assert de_la_segunda["antes"] == {"precio": "99.75"}
    assert de_la_segunda["despues"] == {"precio": "150"}


def test_quitar_una_compra_previa_mientras_se_corrige(g, otra, ya_corregida):
    compra = previas.guardar(g.compras, g.obra, CEMENTO)

    for hilo in hilos.la_segunda_espera(
        ya_corregida,
        lambda: _corregir_la_previa(g.compras, g, compra, "99.75"),
        lambda: previas.quitar(otra, CompraPrevia.objects.get(pk=compra.pk)),
    ):
        hilo.resultado()

    assert not CompraPrevia.objects.exists()
    assert Cambio.objects.get(quien=otra).detalle["antes"]["precio"] == "99.75"


def _corregir_la_cotizacion(quien, g, pk: int, precio: str, dias_de_entrega: int) -> None:
    cotizacion = Cotizacion.objects.get(pk=pk)
    cotizaciones.corregir(
        quien,
        cotizacion,
        [Precio(g.insumo("MAT-CEM"), D(precio))],
        fecha=cotizacion.fecha,
        condiciones=cotizaciones.Condiciones(dias_de_entrega=dias_de_entrega),
    )


def test_dos_correcciones_de_una_cotizacion_que_ya_usa_un_pedido(g, otra, ya_corregida):
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Materiales La Loma")
    requisitar(g, (g.muros(1), "MAT-CEM", "2"))
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [Precio(g.insumo("MAT-CEM"), D("190"))],
        fecha=timezone.localdate(),
        condiciones=cotizaciones.Condiciones(dias_de_entrega=2),
    )
    pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        constructora_robledo(),
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )

    for hilo in hilos.la_segunda_espera(
        ya_corregida,
        lambda: _corregir_la_cotizacion(g.compras, g, cotizacion.pk, "175.5", 4),
        lambda: _corregir_la_cotizacion(otra, g, cotizacion.pk, "160", 9),
    ):
        hilo.resultado()

    de_la_segunda = Cambio.objects.get(quien=otra).detalle
    assert de_la_segunda["antes"] == {
        "dias_de_entrega": 4,
        "precio de MAT-CEM": "175.5 por bulto",
    }
    assert de_la_segunda["despues"] == {
        "dias_de_entrega": 9,
        "precio de MAT-CEM": "160 por bulto",
    }


def test_dos_correcciones_de_una_cotizacion_que_nadie_pidio(g, otra, ya_corregida):
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Materiales La Loma")
    requisitar(g, (g.muros(1), "MAT-CEM", "2"))
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedor,
        [Precio(g.insumo("MAT-CEM"), D("195"))],
        fecha=timezone.localdate(),
        condiciones=cotizaciones.Condiciones(dias_de_entrega=2),
    )

    for hilo in hilos.la_segunda_espera(
        ya_corregida,
        lambda: _corregir_la_cotizacion(g.compras, g, cotizacion.pk, "210.5", 2),
        lambda: _corregir_la_cotizacion(otra, g, cotizacion.pk, "220", 2),
    ):
        hilo.resultado()

    primera = Cambio.objects.get(quien=g.compras, detalle__cotizacion=cotizacion.pk)
    de_la_segunda = Cambio.objects.get(quien=otra).detalle
    assert primera.detalle["despues"] == {"precio de MAT-CEM": "210.5 por bulto"}
    assert de_la_segunda["antes"] == {"precio de MAT-CEM": "210.5 por bulto"}
    assert de_la_segunda["despues"] == {"precio de MAT-CEM": "220 por bulto"}
    assert de_la_segunda["pedidos"] == []
