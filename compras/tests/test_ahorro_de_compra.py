"""El ahorro de compra del pedido (spec #2, ticket #7): cada renglón de un insumo guarda, al crear
el pedido, el costo de Opus por unidad de Opus de la versión vigente; el pedido suma, con signo,
ese costo menos el precio pedido, por lo que sigue pedido y sin IVA. Los de la bolsa no cuentan.

En este archivo el sintético trae la arena (MAT-ARE) como **varilla** en TON a 18,000.00 de Opus,
y el cemento (MAT-CEM) en SACO a 250.00. La varilla se pide en PZA (1 PZA = 0.00672 TON): 100 PZA a
110.00 son 0.672 TON, 12,096.00 de Opus contra 11,000.00 pedidos, ahorro 1,096.00. El cemento, 40
SACO a 265.00: 10,000.00 de Opus contra 10,600.00, ahorro -600.00. Juntos, 496.00.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import bolsa, cotizaciones, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import (
    VARILLA,
    arboleda,
    constructora_robledo,
    costo_de_opus_por_presupuesto,
    los_encinos,
    recursos_con_varilla,
    requisitar,
    varilla_en_los_dos,
)
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.publicacion import publicar, subir
from presupuesto.tests.utiles import archivo_sintetico
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

CEMENTO = "MAT-CEM"


def _sintetico(costo_de_la_varilla: str) -> bytes:
    """El sintético con la varilla en TON a `costo_de_la_varilla` y el cemento en SACO a 250."""
    recursos = recursos_con_varilla(costo_de_la_varilla)
    next(r for r in recursos if r["Clave"] == CEMENTO).update(
        UnidadMedida="SACO", CostoUnitario=D("250")
    )
    return archivo_sintetico(recursos=recursos)


@pytest.fixture
def g():
    g = arboleda(contenido=_sintetico("18000"))
    g.obra.umbral_de_autorizacion = D("1000000")
    g.obra.save()
    return g


@pytest.fixture
def pza(g):
    return unidades.definir(g.compras, g.insumo(VARILLA), "PZA", D("0.00672"))


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def aceros(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Aceros del Norte")


def _pedido(g, proveedor, empresa, *, varilla=None, cemento=False, guantes=False):
    """Requisita, cotiza y pide a `proveedor`: la varilla en `varilla` (100 PZA a 110.00), el
    cemento (40 SACO a 265.00) y unos guantes de la bolsa (10 par a 150.00 = 1,500.00)."""
    renglones, precios = [], []
    if varilla is not None:
        renglones.append((g.muros(1), VARILLA, "100", varilla))
        precios.append(Precio(g.insumo(VARILLA), D("110"), varilla))
    if cemento:
        renglones.append((g.muros(1), CEMENTO, "40"))
        precios.append(Precio(g.insumo(CEMENTO), D("265")))
    if renglones:
        requisitar(g, *renglones)
    if guantes:
        articulo = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("10"))
        precios.append(Precio(articulo, D("150")))
    cotizaciones.capturar(g.compras, g.obra, proveedor, precios)
    pedido = pedidos.crear(
        g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor)
    )
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def test_el_ahorro_del_pedido_suma_sus_renglones_con_signo(g, pza, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, varilla=pza, cemento=True)

    assert pedido.ahorro_de_compra == D("496.00")


def test_la_unidad_de_compra_se_convierte_a_la_de_opus(g, pza, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, varilla=pza)

    # No 18,000 × 100 - 11,000: el costo es por TON y lo pedido, 0.672 TON.
    assert pedido.ahorro_de_compra == D("1096.00")


def test_los_articulos_de_la_bolsa_no_cuentan(g, pza, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, varilla=pza, cemento=True, guantes=True)

    assert pedido.ahorro_de_compra == D("496.00")
    # Control: los guantes sí van en el pedido, por 1,500.00, sin costo de Opus.
    (guantes,) = [r for r in pedido.renglones.all() if r.articulo_id]
    assert (guantes.subtotal, guantes.costo_de_opus) == (D("1500.00"), None)


def test_el_costo_de_opus_queda_congelado_al_crear_el_pedido(g, pza, robledo, aceros):
    antes = _pedido(g, aceros, robledo, varilla=pza)
    admin = crear_administrador("admin-de-la-version-2")
    publicar(admin, subir(admin, g.obra, "v2.json.gz", _sintetico("20000")))
    assert g.insumo(VARILLA).costo == D("20000")  # la versión 2 es la vigente

    despues = _pedido(g, aceros, robledo, varilla=pza)

    assert antes.ahorro_de_compra == D("1096.00")
    assert despues.ahorro_de_compra == D("2440.00")  # 13,440.00 - 11,000.00


def test_cada_renglon_congela_el_costo_de_la_vigente_de_su_presupuesto(robledo):
    """Con dos presupuestos, la varilla de la obra (`Insumo.costo`) cuesta 22,000.00, el de la
    urbanización, publicada al último; el renglón de la vivienda congela los 20,000.00 de su
    versión vigente."""
    e = los_encinos()

    pedido = varilla_en_los_dos(e, robledo)

    assert e.insumo(VARILLA).costo == D("22000")
    assert costo_de_opus_por_presupuesto(pedido) == {
        "Edificios": D("20000"),
        "Urbanización sintética": D("22000"),
    }
    # Media TON a cada costo: 21,000.00 de Opus contra 17,000.00 pedidos.
    assert pedido.ahorro_de_compra == D("4000.00")


def test_el_ahorro_es_un_monto_que_solo_ve_quien_ve_costos(client, g, pza, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, varilla=pza, cemento=True)
    url = reverse("compras:pedido", args=[pedido.pk])
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)

    client.force_login(almacenista)
    respuesta = client.get(url)
    pantalla = respuesta.text
    assert "Ahorro de compra" not in pantalla
    assert not muestra_monto(respuesta, D("496.00"))
    assert "Varilla corrugada" in texto(elemento(pantalla, "[data-insumos]"))  # control
    # README «Convenciones»: el monto que no debe ver tampoco se pasa a la plantilla.
    assert respuesta.context["ahorro_de_compra"] is None

    client.force_login(g.direccion)
    respuesta = client.get(url)
    assert texto(elemento(respuesta.text, "[data-ahorro-de-compra]")) == "$496.00"
    assert muestra_monto(respuesta, D("496.00"))  # control de la negativa
    assert respuesta.context["ahorro_de_compra"] == D("496.00")


def test_el_sobrecosto_sale_como_ahorro_negativo(client, g, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, cemento=True)

    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    assert texto(elemento(pantalla, "[data-ahorro-de-compra]")) == "\N{MINUS SIGN}$600.00"


def test_un_pedido_solo_de_la_bolsa_no_dice_ahorro(client, g, robledo, aceros):
    pedido = _pedido(g, aceros, robledo, guantes=True)
    assert pedido.ahorro_de_compra is None  # sin renglones con costo de Opus: no es cero

    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    importes = texto(elemento(pantalla, "[data-importes]"))
    assert "Ahorro de compra" not in importes
    assert "$1,740.00" in importes  # control: 1,500 + 16 %
