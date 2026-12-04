"""La Explosión de insumos en Chromium (fixture `navegador`, spec #654, ticket #660): sus opciones
son casillas y radios, que no se envían solas; su formulario no lleva la marca de
`static/js/recargar-al-elegir.js` y «Ver» sigue a la vista. El muro del Edificio 1 del sintético
trae mano de obra (MO-ALB y MO-PEON): desmarcarla y pulsar «Ver» la quita."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.tests.utiles import publicar_sintetico, renglon_de_opus
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, MARCA

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

MURO = 22  # Muro × 40 del Edificio 1
MANO_DE_OBRA = "[data-opciones] [data-tipo='2'] input"


def _claves(pagina) -> list[str]:
    return [
        " ".join(c.split())
        for c in pagina.locator("[data-total] [data-insumo] [data-clave]").all_inner_texts()
    ]


def test_marcar_una_casilla_no_recarga_y_ver_se_ve(navegador):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    compras = crear_usuario("compras-explosion")
    asignar(compras, "compras", obra)
    ruta = reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, MURO).pk]
    )
    pagina = abrir(navegador, compras, ruta, ESCRITORIO)
    assert pagina.locator(f"form[{MARCA}]").count() == 0
    assert "MO-ALB" in _claves(pagina)

    pagina.locator(MANO_DE_OBRA).uncheck()
    pagina.wait_for_timeout(500)

    assert "tipos=" not in pagina.url
    assert "MO-ALB" in _claves(pagina)
    ver = pagina.locator("[data-opciones] button", has_text="Ver")
    assert ver.is_visible()
    # Control: con «Ver», la mano de obra sale.
    with pagina.expect_navigation(timeout=ESPERA):
        ver.click()
    assert "MO-ALB" not in _claves(pagina)
    assert "MAT-CEM" in _claves(pagina)
