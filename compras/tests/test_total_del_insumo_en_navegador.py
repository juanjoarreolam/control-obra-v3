"""El total del insumo en el pedido nuevo, en Chromium (fixture `navegador`, ticket #670): al
escribirlo rellena en vivo los lotes con el reparto en orden y el total con IVA; al ajustar un lote,
el total dice la suma; su «Máx» pide todo lo por pedir.

El caso base de la spec #667 (`cemento_en_tres_lotes`): cemento gris 4, 6 y 5 bultos en el orden
del reparto (R-1 E1, R-1 E2, R-2 E3) a $195, y arena 0.8 m3 a $380, con Cemex."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras.models import Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_nuevo_por_insumo_en_navegador as nuevo
from compras.tests.utiles import cantidad_en_el_pedido_nuevo
from tests.navegador import LAPTOP, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# La de `test_pedido_nuevo_por_insumo_en_navegador`: Arboleda con el caso base y la dirección de su
# pedido nuevo a Cemex.
caso = nuevo.caso
# Y su cemento en dos requisiciones: A con 3 bultos por pedir y B con 1.
a_3_y_1 = nuevo.a_3_y_1


def _lotes(pagina, g):
    """Los campos de los tres lotes del cemento, en el orden del reparto."""
    seccion = pagina.locator("[data-de-insumo]").filter(has_text="Cemento gris")
    return [
        seccion.locator(f"input[name={cantidad_en_el_pedido_nuevo(r)}]")
        for r in (
            RenglonDeRequisicion.objects.get(
                requisicion__numero=folio, partida=g.muros(edificio), insumo=g.insumo("MAT-CEM")
            )
            for folio, edificio in ((1, 1), (1, 2), (2, 3))
        )
    ]


def _al_cemento(pagina):
    pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris").click()
    return pagina.locator("[data-de-insumo]").filter(has_text="Cemento gris")


def test_escribir_el_total_rellena_los_lotes_en_orden_y_el_total_con_iva(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    total = cemento.locator("[data-total-a-pedir] input")
    expect(total).to_have_value("15")
    e1, e2, e3 = _lotes(pagina, g)

    total.fill("7")

    expect(e1).to_have_value("4")
    expect(e2).to_have_value("3")
    expect(e3).to_have_value("0")
    # 7 × 195 = 1,365 y la arena, 304, ambos al 16 %.
    expect(pagina.locator("[data-total-del-pedido] [data-total]")).to_have_text("$1,936.04")
    en_la_lista = pagina.locator("[data-insumos] [data-insumo]").filter(has_text="Cemento gris")
    expect(en_la_lista.locator("[data-cantidad-del-insumo]")).to_have_text("7")

    pagina.get_by_role("button", name="Crear pedido").click()

    pagina.wait_for_url(re.compile(r"/compras/pedidos/\d+/$"))
    assert sorted(
        (r.renglon_de_requisicion.partida_id, r.descripcion, r.cantidad)
        for r in Pedido.objects.get().renglones.all()
    ) == sorted(
        [
            (g.muros(1).pk, "Cemento gris", D("4")),
            (g.muros(2).pk, "Cemento gris", D("3")),
            (g.muros(1).pk, "Arena", D("0.8")),
        ]
    )


def test_ajustar_un_lote_cambia_el_total_y_su_maximo_pide_todo(navegador, caso):
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    total = cemento.locator("[data-total-a-pedir] input")
    e1, e2, e3 = _lotes(pagina, g)

    e1.fill("2")
    expect(total).to_have_value("13")

    # Por encima de su «Máx», el total no avisa que rebasa: no tiene tope, y lo de más es el
    # excedente del pedido, que pide su motivo (spec #78).
    total.fill("16")
    motivo = cemento.locator("[data-motivo-del-excedente]")
    expect(motivo).to_be_visible()
    expect(cemento.locator("[data-total-a-pedir]")).not_to_contain_text("Rebasa lo por pedir")

    cemento.locator("[data-total-a-pedir]").get_by_role("button", name="Máx").click()
    expect(total).to_have_value("15")
    expect(e1).to_have_value("4")
    expect(e2).to_have_value("6")
    expect(e3).to_have_value("5")
    expect(motivo).to_be_hidden()


def test_al_volver_con_atras_el_excedente_escrito_pide_su_motivo(navegador, caso):
    """El navegador devuelve lo escrito después de que corrieron los scripts y sin avisar: el motivo
    del excedente se vuelve a pedir, y el lote que se puso en cero sigue fuera del pedido."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    cemento = _al_cemento(pagina)
    total = cemento.locator("[data-total-a-pedir] input")
    motivo = cemento.locator("[data-motivo-del-excedente]")
    e1, e2, e3 = _lotes(pagina, g)
    e1.fill("0")
    total.fill("16")  # 6 y 5 por pedir en los otros dos: 5 de más
    expect(motivo).to_be_visible()

    pagina.goto(reverse("compras:requisiciones", args=[g.obra.pk]))
    expect(total).to_have_count(0)
    pagina.go_back()
    _al_cemento(pagina)

    # Control: lo escrito sí volvió; sin él, no habría excedente.
    expect(e1).to_have_value("0")
    expect(total).to_have_value("16")
    expect(motivo).to_be_visible()

    total.fill("7")

    expect(e1).to_have_value("0")
    expect(e2).to_have_value("6")
    expect(e3).to_have_value("1")
    expect(motivo).to_be_hidden()


# ───── Cifras exactas (spec #92, ticket #100) ─────
#
# En flotante, 545617.68 + 443777.21 es 989394.8900000001: el servidor rechazaría la partida que
# la lleve («Rebasa lo por pedir: …») o pediría el motivo del excedente a quien no pidió de más.
# El total y el relleno cuentan en diezmilmillonésimas, como el servidor.


@pytest.mark.parametrize(
    ("a", "b", "suman"),
    [
        ("545617.68", "443777.21", "989394.89"),
        # Control: con cifras chicas el flotante no se nota.
        ("3", "1", "4"),
    ],
)
def test_al_abrir_el_total_dice_la_suma_exacta_y_no_pide_el_motivo(navegador, a, b, suman):
    g, ruta = nuevo.cemento_en_a_y_b_para_cemex(a, b, en_ton=True)
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, en_a, en_b, motivo = nuevo._del_cemento(g, pagina)
    # Control: las partidas llegan con lo suyo.
    expect(en_a).to_have_value(a)
    expect(en_b).to_have_value(b)

    expect(total).to_have_value(suman)
    expect(motivo).to_be_hidden()


def _a_en_dos_renglones_grandes(a) -> None:
    """Reescribe el data-reparto de la partida A: dos renglones, de 545617.68 y 443777.21 por
    pedir, con los turnos 0 y 2 (el 1 es el de B)."""
    a.evaluate(
        """campo => {
            campo.dataset.reparto = JSON.stringify([[0, "545617.68"], [2, "443777.21"]]);
        }"""
    )


def test_escribir_el_total_rellena_la_partida_con_la_suma_exacta_de_sus_renglones(
    navegador, a_3_y_1
):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = nuevo._del_cemento(g, pagina)
    _a_en_dos_renglones_grandes(a)
    b.fill("0")
    # Control: B quedó en cero a mano y el total dice lo que suman.
    expect(total).to_have_value("3")

    total.fill("989394.89")

    expect(a).to_have_value("989394.89")
    expect(b).to_have_value("0")
    expect(motivo).to_be_hidden()


def test_el_total_que_pasa_de_los_renglones_grandes_viaja_sin_cortarse(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = nuevo._del_cemento(g, pagina)
    _a_en_dos_renglones_grandes(a)
    b.fill("0")
    total.fill("989394.89")
    # Control: el total que no pasa de lo por pedir no pide el motivo.
    expect(motivo).to_be_hidden()

    total.fill("1000000")

    expect(a).to_have_value("989394.89")
    expect(b).to_have_value("0")
    expect(total).to_have_value("1000000")
    expect(motivo).to_be_visible()


def test_ajustar_las_partidas_pone_en_el_total_su_suma_exacta(navegador, a_3_y_1):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = nuevo._del_cemento(g, pagina)

    b.fill("443777.21")
    a.fill("545617.68")

    expect(total).to_have_value("989394.89")
    expect(motivo).to_be_hidden()


def test_el_total_que_el_flotante_no_distingue_de_la_suma_si_rellena_las_partidas(navegador):
    """989394.8899999999 y 989394.89 son el mismo flotante en diezmilmillonésimas, pero no la
    misma cifra: al escribir el total, la comparación de «no cambia» es exacta y B se rellena."""
    g, ruta = nuevo.cemento_en_a_y_b_para_cemex("545617.68", "443777.21", en_ton=True)
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, motivo = nuevo._del_cemento(g, pagina)
    b.fill("443777.2099999999")
    # Control: el total dice lo que suman, a la cifra exacta.
    expect(total).to_have_value("989394.8899999999")

    total.fill("989394.89")

    expect(b).to_have_value("443777.21")
    expect(a).to_have_value("545617.68")
    expect(motivo).to_be_hidden()


def test_con_cifras_chicas_el_total_rellena_los_lotes_como_hoy(navegador, caso):
    """El total 7, que deja el último lote en cero, ya lo vigila
    `test_escribir_el_total_rellena_los_lotes_en_orden_y_el_total_con_iva`. Con 12, el último lleva
    lo que queda."""
    g, ruta = caso
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total = _al_cemento(pagina).locator("[data-total-a-pedir] input")
    expect(total).to_have_value("15")
    e1, e2, e3 = _lotes(pagina, g)

    total.fill("12")

    expect(e1).to_have_value("4")
    expect(e2).to_have_value("6")
    expect(e3).to_have_value("2")


@pytest.mark.parametrize(
    ("escrito", "en_a", "en_b"),
    [
        # A no cambia y no se reescribe; B no lleva ceros a la derecha («0.5000000000»).
        ("3.5", "3", "0.5"),
        # Sin notación científica («1e-7»).
        ("0.0000001", "0.0000001", "0"),
    ],
)
def test_las_partidas_se_escriben_sin_ceros_a_la_derecha_ni_notacion_cientifica(
    navegador, a_3_y_1, escrito, en_a, en_b
):
    g, ruta = a_3_y_1
    pagina = abrir(navegador, g.compras, ruta, LAPTOP)
    total, a, b, _ = nuevo._del_cemento(g, pagina)

    total.fill(escrito)

    expect(a).to_have_value(en_a)
    expect(b).to_have_value(en_b)
