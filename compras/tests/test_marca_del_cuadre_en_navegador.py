"""La marca del egreso que no resta, en Chromium (fixture `navegador`): cabe en el bloque «Cuadre»
del lado de la hoja, que mide 17rem en el escritorio. Su motivo más largo, «no resta: acredita
facturas que ya no cuentan», es una oración: se parte en renglones en lugar de salirse.

Los datos son los de #481: la factura A1, ligada, que A2 sustituye, y el egreso 88, que solo
acredita a A1."""

import pytest
from django.urls import reverse

from compras.tests import test_cuadre as base
from compras.tests.cfdis import egreso_por, factura_por
from tests.navegador import CELULAR, LAPTOP, abrir, ancho_de_la_pagina, dentro_de, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, admin, contabilidad, demo, rosales = (
    base.g,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
)


@pytest.mark.parametrize("ancho", [LAPTOP, CELULAR])
def test_la_marca_del_egreso_que_no_resta_cabe_en_el_bloque_del_cuadre(
    navegador, g, admin, contabilidad, demo, rosales, archivos_en_memoria, ancho
):
    pedido = base._pedido(g, rosales, demo)
    (a1,) = base._ligar(g, admin, pedido, factura_por(1, "2500.00", "400.00"))
    base._subir(
        admin,
        factura_por(2, "2300.00", "368.00", relaciona=(("04", a1.uuid),)),
        egreso_por(88, "100.00", "16.00", (("01", a1.uuid),)),
    )

    pagina = abrir(navegador, contabilidad, reverse("compras:pedido", args=[pedido.pk]), ancho)

    renglon = pagina.locator("[data-cuadre] [data-egreso]")
    marca = renglon.locator("[data-no-resta]")
    # Control: la marca está a la vista, con su motivo entero.
    assert marca.inner_text() == "no resta: acredita facturas que ya no cuentan"
    assert marca.is_visible()
    assert not se_desborda(marca)
    assert dentro_de(marca, renglon)
    assert ancho_de_la_pagina(pagina) == ancho
