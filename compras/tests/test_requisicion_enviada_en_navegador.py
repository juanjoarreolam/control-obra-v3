"""La requisición enviada por insumo en Chromium (fixture `navegador`, #645 y #646): con un lote
elegido, la tabla de sus renglones (partida, cantidad, estado y el botón del renglón) cabe en su
caja sin desplazarse de lado en el celular (390 px) y en el piso de escritorio (1280 × 600, junto
al lado de la hoja), y la ventana de motivo de cada renglón parte sus líneas, aunque viva en la
celda del botón (`DESIGN.md`, «Layout» y «Ventana emergente»).

Los datos: la requisición del residente, enviada, con un insumo de descripción larga (la del
vibrador del catálogo real) en el Edificio 1: 5 en «Muros», renombrada con el nombre largo de una
partida de Arboleda (rebasa el saldo y lleva su motivo), y 3 en «Cimentación», con 1 ya en un
pedido (su barra y «Pedido 1 bulto; faltan 2.»)."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import empresas, pedidos, proveedores, requisiciones
from compras.models import RenglonDeRequisicion, Requisicion
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from presupuesto.models import PartidaDeControl
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    se_desborda,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

LARGA = "VIBRADOR PARA CONCRETO DYNAPAC-KOHLER K-91 4 H.P. LONGITUD 14 PIES"
LARGO = "ANCLAJE DE VARILLAS DE 3/8 EN LOSA DE CIMENTACION PARA AMARRE DE MUROS"

# Quién ve cada botón del renglón (compras rechaza y quien pidió cancela) y el id de su ventana.
BOTONES = [("compras", "Rechazar"), ("residente", "Cancelar renglón")]
SU_VENTANA = {"Rechazar": "rechazar-renglon", "Cancelar renglón": "cancelar-renglon"}
VENTANAS = [(CELULAR, None), (LAPTOP, ALTO_DEL_PISO)]


@dataclass
class Enviada:
    requisicion: Requisicion
    muros: RenglonDeRequisicion
    cimentacion: RenglonDeRequisicion


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def enviada(g) -> Enviada:
    insumo = g.insumo("MAT-CEM")
    insumo.descripcion = LARGA
    insumo.save()
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros,) = requisiciones.agregar(
        requisicion, [g.muros(1)], insumo, D("5"), motivo="Se desperdició en el colado"
    )
    (cimentacion,) = requisiciones.agregar(requisicion, [g.cimentacion(1)], insumo, D("3"))
    # El nombre corto de la partida (solo nombra): el de una partida larga de Arboleda.
    PartidaDeControl.objects.filter(pk=muros.partida_id).update(nombre_corto=LARGO)
    requisiciones.enviar(g.residente, requisicion)
    cimentacion.refresh_from_db()
    pedidos.crear(
        g.compras,
        g.obra,
        proveedores.obtener_o_dar_de_alta(g.compras, "Cemex"),
        empresas.dar_de_alta(
            crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
        ),
        [pedidos.Renglon(cimentacion, D("1"), D("195"))],
    )
    return Enviada(requisicion, muros, cimentacion)


def _en_el_lote(enviada: Enviada) -> str:
    ruta = reverse("compras:requisicion", args=[enviada.requisicion.pk])
    return f"{ruta}?insumo={enviada.muros.insumo_id}&lote={enviada.muros.lote_id}"


def _cuanto(localizador) -> str:
    """Lo que lleva contra lo que cabe, para el mensaje de la prueba."""
    return localizador.evaluate("e => `${e.scrollWidth} px en ${e.clientWidth}`")


@pytest.mark.parametrize(("ancho", "alto"), VENTANAS)
@pytest.mark.parametrize(("quien", "boton"), BOTONES)
def test_la_tabla_del_lote_cabe_sin_desplazarse_de_lado(
    navegador, g, enviada, ancho, alto, quien, boton
):
    pagina = abrir(
        navegador, getattr(g, quien), _en_el_lote(enviada), ancho, alto, barras=ancho > CELULAR
    )
    partidas = pagina.locator("[data-partidas]")
    muros = partidas.locator(f"#renglon-{enviada.muros.pk}")
    expect(muros).to_contain_text(LARGO)

    assert not se_desborda(partidas), _cuanto(partidas)
    # El botón del renglón y el estado de cada uno, a la vista dentro de la caja de la tabla.
    assert dentro_de(muros.get_by_role("button", name=boton, exact=True), partidas)
    for renglon in (enviada.muros, enviada.cimentacion):
        assert dentro_de(partidas.locator(f"#renglon-{renglon.pk} [data-estado]"), partidas)
    # La barra del pedido en parte también.
    assert dentro_de(partidas.locator("[data-pedido-en-parte] meter"), partidas)
    assert ancho_de_la_pagina(pagina) <= ancho


@pytest.mark.parametrize(("ancho", "alto"), VENTANAS)
@pytest.mark.parametrize(("quien", "boton"), BOTONES)
def test_la_ventana_del_renglon_parte_sus_lineas(navegador, g, enviada, ancho, alto, quien, boton):
    pagina = abrir(
        navegador, getattr(g, quien), _en_el_lote(enviada), ancho, alto, barras=ancho > CELULAR
    )
    muros = pagina.locator(f"#renglon-{enviada.muros.pk}")

    muros.get_by_role("button", name=boton, exact=True).click()

    ventana = pagina.locator(f"#{SU_VENTANA[boton]}-{enviada.muros.pk}")
    expect(ventana).to_be_visible()
    assert not se_desborda(ventana), _cuanto(ventana)
    # De cuál renglón: el insumo y su cargo enteros, en más de un renglón dentro de la ventana.
    cual = ventana.locator(f"#{SU_VENTANA[boton]}-{enviada.muros.pk}-cual")
    expect(cual).to_have_text(f"{LARGA} · {LARGO} · Entrega de Edificio 1")
    assert dentro_de(cual, ventana)
    alto_de_linea = cual.evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")
    assert cual.bounding_box()["height"] > 1.5 * alto_de_linea
    assert ancho_de_la_pagina(pagina) <= ancho
