"""El excedente del pedido al autorizar, en el PDF y en el ahorro de compra (spec #78, ticket #82):
la sección de autorización lleva una señal por insumo con excedente, con su cantidad, su unidad y
su motivo, que ve quien autoriza aunque no vea costos; el excedente no manda a autorizar (el total,
con él, se compara con el umbral de la obra como siempre); el PDF dice solo la cantidad total, y el
ahorro de compra cuenta todo lo pedido.

El caso: el cemento (MAT-CEM) en TON a $10,000.00 de Opus, con dos renglones en el pedido a Cemex:
**A**, de R-1 (la requisición más antigua) en Muros E1, con 3 TON por pedir, y **B**, de R-2 en
Muros E2, con 1. Cemex lo cotiza a $9,500.00 y se piden 5 TON: 1 TON de excedente, 0.75 en A y
0.25 en B. Con él, a veces, 1 m3 de arena (MAT-ARE) de R-1 a $290.00 (bajo sus $300.00 de Opus),
sin excedente.

5 TON de cemento son $47,500.00; con la arena, $47,790.00 y $55,436.40 con IVA. Sin el excedente
(4 TON) serían $38,290.00 y $44,416.40.
"""

import dataclasses
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import pedidos, proveedores
from compras.models import EstadoDePedido
from compras.tests.test_pdf_del_pedido_por_insumo import _tabla, _texto
from compras.tests.utiles import (
    MOTIVO_DEL_EXCEDENTE,
    ahora_solo_con,
    arboleda,
    cemento_en_a_y_b,
    constructora_robledo,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from presupuesto.tests.utiles import archivo_sintetico, recursos_con
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MOTIVO = MOTIVO_DEL_EXCEDENTE
DE_LA_ARENA = "El camión trae metro y medio"
URGENTE = "Urgente: colado del lunes"


@pytest.fixture
def g():
    recursos = recursos_con("MAT-CEM", UnidadMedida="TON", CostoUnitario=D("10000"))
    g = arboleda(contenido=archivo_sintetico(recursos=recursos))
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _pedido(g, cemex, robledo, *, arena=False, arena_de_mas=False, motivo_de_autorizacion=URGENTE):
    """Pide a Cemex 5 TON de cemento (A 3.75 con 0.75 de excedente, B 1.25 con 0.25) y, con
    `arena`, 1 m3 de arena sin excedente; con `arena_de_mas`, 1.5 m3 de arena, 0.5 de
    excedente con su propio motivo (`DE_LA_ARENA`)."""
    arena = arena or arena_de_mas
    cemento_en_a_y_b(
        g,
        cemex,
        precio="9500",
        con_a=[(g.muros(1), "MAT-ARE", "1")] if arena else (),
        precios={"MAT-ARE": "290"} if arena else None,
    )
    de_mas = {g.muros(1): (D("3.75"), D("0.75")), g.muros(2): (D("1.25"), D("0.25"))}
    renglones = []
    for renglon in pedidos.propuesta(g.obra, cemex):
        if renglon.fila.insumo == g.insumo("MAT-CEM"):
            cantidad, excedente = de_mas[renglon.fila.partida]
            renglon = dataclasses.replace(
                renglon, cantidad=cantidad, excedente=excedente, motivo_del_excedente=MOTIVO
            )
        elif arena_de_mas:
            renglon = dataclasses.replace(
                renglon,
                cantidad=D("1.5"),
                excedente=D("0.5"),
                motivo_del_excedente=DE_LA_ARENA,
            )
        renglones.append(renglon)
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        renglones,
        motivo_de_autorizacion=motivo_de_autorizacion,
    )


def _autorizacion(client, usuario, pedido) -> str:
    client.force_login(usuario)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert pantalla.status_code == 200
    return elemento(pantalla.text, "[data-autorizacion]")


def _excedentes(seccion: str) -> list[str]:
    return [texto(e) for e in elementos(seccion, "[data-excedente]")]


# La señal sale para quien autoriza, vea o no costos.


def test_quien_autoriza_sin_ver_costos_ve_el_excedente_y_su_motivo(client, g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo, arena=True)
    assert (pedido.total, pedido.estado) == (D("55436.40"), EstadoDePedido.POR_AUTORIZAR)
    sin_costos = ahora_solo_con(g.direccion, g.obra, Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)

    seccion = _autorizacion(client, sin_costos, pedido)

    assert _excedentes(seccion) == [f"Cemento gris: Excedente: 1 TON. {MOTIVO}"]
    assert reverse("compras:autorizar_pedido", args=[pedido.pk]) in seccion  # sí autoriza
    assert "$" not in seccion  # y no ve costos


def test_quien_autoriza_viendo_costos_ve_el_mismo_excedente(client, g, cemex, robledo):
    pedido = _pedido(g, cemex, robledo, arena=True)

    seccion = _autorizacion(client, g.direccion, pedido)

    assert _excedentes(seccion) == [f"Cemento gris: Excedente: 1 TON. {MOTIVO}"]
    assert "rebasa por $5,436.40" in elemento(seccion, "[data-rebasa]")  # control: ve costos


def test_el_motivo_de_la_senal_conserva_sus_saltos_de_linea(client, g, cemex, robledo):
    """Se escribe en un campo de varios renglones: sale como el motivo de autorización."""
    pedido = _pedido(g, cemex, robledo)
    pedido.renglones.filter(excedente__gt=0).update(motivo_del_excedente=f"{MOTIVO}\nNo fracciona.")

    seccion = _autorizacion(client, g.direccion, pedido)

    assert f"{MOTIVO}<br>No fracciona." in elemento(seccion, "[data-excedente]")
    assert f"{URGENTE}" in elemento(seccion, "[data-motivo]")  # control: la sección salió


def test_el_insumo_sin_excedente_no_lleva_la_senal(client, g, cemex, robledo):
    """La arena va en el mismo pedido, sin excedente y bajo su costo de Opus: sin señal."""
    pedido = _pedido(g, cemex, robledo, arena=True)

    senales = elemento(_autorizacion(client, g.direccion, pedido), "[data-senales]")

    assert "Cemento gris" in senales  # control: la del cemento sí sale
    assert "Arena" not in senales


def test_dos_insumos_con_excedente_llevan_cada_uno_su_senal_con_su_motivo(
    client, g, cemex, robledo
):
    pedido = _pedido(g, cemex, robledo, arena_de_mas=True)
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR

    senales = _excedentes(_autorizacion(client, g.direccion, pedido))

    assert len(senales) == 2
    [de_la_arena] = [s for s in senales if s.startswith("Arena")]
    [del_cemento] = [s for s in senales if s.startswith("Cemento gris")]
    assert "0.5 m3" in de_la_arena
    assert DE_LA_ARENA in de_la_arena
    assert MOTIVO not in de_la_arena
    assert "1 TON" in del_cemento
    assert MOTIVO in del_cemento
    assert DE_LA_ARENA not in del_cemento


def test_la_senal_no_es_un_monto_y_llega_sin_ver_costos(client, g, cemex, robledo):
    """README «Convenciones»: llega a la plantilla sin ver costos, porque no es un monto."""
    pedido = _pedido(g, cemex, robledo, arena=True)
    sin_costos = ahora_solo_con(g.direccion, g.obra, Accion.VER_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)
    client.force_login(sin_costos)

    para_autorizar = client.get(reverse("compras:pedido", args=[pedido.pk])).context[
        "para_autorizar"
    ]

    (excedente,) = para_autorizar.excedentes
    assert (excedente.descripcion, excedente.cantidad, excedente.unidad, excedente.motivo) == (
        "Cemento gris",
        D("1"),
        "TON",
        MOTIVO,
    )
    assert para_autorizar.rebasa is None  # control: los montos no llegan


# El excedente no manda a autorizar: el umbral sigue siendo el único criterio.


def test_con_excedente_bajo_el_umbral_se_emite_directo(g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("60000.00")
    g.obra.save()

    pedido = _pedido(g, cemex, robledo, arena=True, motivo_de_autorizacion="")

    assert (pedido.total, pedido.estado, pedido.folio) == (
        D("55436.40"),
        EstadoDePedido.EMITIDO,
        "CA-1",
    )


def test_el_umbral_se_compara_con_el_total_con_excedente(g, cemex, robledo):
    """Sin el excedente serían $44,416.40, bajo los $50,000.00; con él, $55,436.40 lo rebasan."""
    with pytest.raises(pedidos.PedidoRechazado, match="rebasa el umbral"):
        _pedido(g, cemex, robledo, arena=True, motivo_de_autorizacion="")


# El PDF dice la cantidad total, sin el excedente ni su motivo.


def test_el_pdf_dice_5_ton_sin_el_motivo(g, cemex, robledo):
    g.obra.umbral_de_autorizacion = D("60000.00")  # $55,100.00: se emite sin autorizar
    g.obra.save()
    pedido = _pedido(g, cemex, robledo)

    pdf = pedidos.pdf(pedido)

    assert _tabla(pdf) == [
        ("1", "Cemento gris", "R-1, R-2", "5", "TON", "$9,500.00", "16 %", "$47,500.00"),
    ]
    assert MOTIVO not in _texto(pdf)
    assert "xcedente" not in _texto(pdf)


# El ahorro de compra se calcula sobre todo lo pedido.


def test_el_ahorro_cuenta_las_5_ton_pedidas(client, g, cemex, robledo):
    """($10,000.00 - $9,500.00) x 5 = $2,500.00; sobre lo requisitado (4 TON) serían $2,000.00."""
    pedido = _pedido(g, cemex, robledo)

    assert pedido.ahorro_de_compra == D("2500.00")
    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert texto(elemento(pantalla.text, "[data-ahorro-de-compra]")) == "$2,500.00"
    assert not muestra_monto(pantalla, D("2000.00"))
