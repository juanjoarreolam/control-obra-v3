"""El reparto de cada diferencia del inventario inicial, en Chromium (fixture `navegador`), en la
pantalla con que Dirección lo autoriza: cabe en el celular y en una laptop sin tapar el nombre del
insumo ni esconder de lado la diferencia o el importe (`DESIGN.md`)."""

import pytest

from almacen import conteos
from compras.tests.cumbres import ARENA, CEMENTO, cumbres, enviar
from tests.navegador import LAPTOP, abrir, ancho_de_la_pagina, dentro_de, se_desborda

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

CELULAR_ANGOSTO = 375


@pytest.mark.parametrize("etapas", [2, 3])
def test_el_reparto_no_tapa_ni_esconde_nada_a_quien_autoriza(navegador, etapas):
    todas = cumbres(etapas)
    # Cantidades que no se reparten en cifras cerradas: 21.8182 y 18.1818 entre dos.
    for e, cantidad in zip(todas, (120, 100, 70), strict=False):
        e.compro(cantidad, 190)
    una = todas[0]
    conteo = enviar(una, {CEMENTO: "40", ARENA: "5"})
    ruta = conteos.enlace(conteo, una.obra)

    for ancho in (CELULAR_ANGOSTO, LAPTOP):
        pagina = abrir(navegador, una.direccion, ruta, ancho, barras=ancho == LAPTOP)
        assert pagina.locator("[data-autorizar-conteo]").is_visible()
        assert ancho_de_la_pagina(pagina) <= ancho
        tabla = pagina.locator(".tabla--diferencias")
        assert not se_desborda(tabla)
        renglon = pagina.locator(f"#insumo-{una.insumo(CEMENTO).pk}")
        nombre = renglon.locator(".celda--insumo > strong")
        # Antes salía una letra por línea: se lee entero, en dos líneas a lo más.
        assert nombre.bounding_box()["width"] > 100
        assert nombre.bounding_box()["height"] < 60
        partes = renglon.locator("[data-reparto] [data-parte]")
        assert partes.count() == etapas
        diferencia = renglon.get_by_text("Sobrante 40 bulto")
        importe = renglon.locator("[data-etiqueta=Importe]")
        assert "$7,600.00" in importe.inner_text()
        for celda in (nombre, diferencia, importe, *partes.all()):
            assert dentro_de(celda, tabla)
        pagina.close()
