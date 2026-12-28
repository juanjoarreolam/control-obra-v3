"""Las cifras de una cotización o de una compra previa corregidas, en el historial de cambios, como
las ve quien ve costos en la obra (`obras/tests/test_historial_con_cifras.py` vigila a quien no):
el precio de una cotización y sus otras condiciones salen tal cual, que son texto; el precio de
una compra previa, en pesos con todos sus decimales."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from almacen import unidades
from compras import cotizaciones, pedidos, previas, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import CompraPrevia
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    constructora_robledo,
    requisitar,
)
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador
from tests.elementos import elemento, elementos, texto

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
def ines(g):
    """Administradora con Compras en la obra: ve costos ahí."""
    ines = crear_administrador("ines")
    asignar(ines, "compras", g.obra)
    return ines


def _cifras(client, quien, cambio: Cambio) -> list[str]:
    client.force_login(quien)
    pagina = client.get(reverse("cuentas:historial")).text
    renglon = elemento(pagina, f'[data-cambio="{cambio.pk}"]')
    cifras = elemento(renglon, "[data-cifras-del-cambio]")
    return [texto(cifra) for cifra in elementos(cifras, "[data-cifra]")]


def _cotizada(g):
    """La cotización de Cemex del cemento a 190 el bulto, que ya usa un pedido."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisitar(g, (g.muros(1), "MAT-CEM", "2"))
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo("MAT-CEM"), D("190"))],
        fecha=timezone.localdate(),
    )
    pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        constructora_robledo(),
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    return cotizacion


def test_el_precio_y_las_otras_condiciones_de_una_cotizacion_salen_tal_cual(client, g, ines):
    cotizacion = _cotizada(g)
    saco = unidades.definir(g.compras, g.insumo("MAT-CEM"), "saco", D("1.2"))

    cotizaciones.corregir(
        g.compras,
        cotizacion,
        [Precio(g.insumo("MAT-CEM"), D("210.5"), saco)],
        fecha=cotizacion.fecha,
        condiciones=Condiciones(otras="500"),
    )

    assert _cifras(client, ines, Cambio.objects.latest("pk")) == [
        "otras condiciones: vacío → 500",
        f"precio de {g.insumo('MAT-CEM')}: 190 por bulto → 210.5 por saco (factor 1.2)",
    ]


def test_el_precio_de_una_compra_previa_sale_con_sus_cuatro_decimales(client, g, ines):
    compra = previas.guardar(g.compras, g.obra, {**CEMENTO, "precio": D("195.1234")})

    previas.guardar(
        g.compras,
        g.obra,
        {**CEMENTO, "precio": D("195.1249")},
        CompraPrevia.objects.get(pk=compra.pk),
    )

    cambio = Cambio.objects.get(descripcion__startswith="Corrigió la compra previa")
    assert _cifras(client, ines, cambio) == ["precio: $195.1234 → $195.1249"]


def test_quitar_una_compra_previa_deja_ver_solo_el_precio_que_tenia(client, g, ines):
    compra = previas.guardar(g.compras, g.obra, CEMENTO)

    previas.quitar(g.compras, compra)

    cambio = Cambio.objects.get(descripcion__startswith="Quitó la compra previa")
    assert _cifras(client, ines, cambio) == ["precio: $210.50"]
