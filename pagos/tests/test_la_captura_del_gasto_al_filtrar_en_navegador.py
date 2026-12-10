"""La captura de un gasto indirecto que volvió con su error, en Chromium (fixture `navegador`,
spec #36): cambiar el filtro de obra, que recarga solo (`data-recargar-al-elegir`), conserva lo
que se mandó, cambiado o no, porque el formulario de la captura lleva `data-trae-lo-mandado`
(DESIGN.md, «Selectores que recargan»). Sin JavaScript, la marca sola la vigila
`test_pantalla_de_los_gastos_indirectos.py`.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: el reloj, en el miércoles 21 oct
a las 10:00, hora de la app. C1 es contabilidad en Arboleda y en Cumbres.
"""

import pytest
from django.urls import reverse

from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import RENTA, TOPOGRAFIA, VIGILANCIA, Gastos
from tests.navegador import ESCRITORIO, abrir
from tests.recargar_al_elegir import ESPERA, a_la_vista, elegir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

URL = reverse("pagos:gastos_indirectos")
FILTRO = "[data-filtro-de-obra]"
CAPTURA = "[data-capturar-gasto] form"


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _campo(pagina, nombre: str):
    return pagina.locator(f"{CAPTURA} [name={nombre}]")


def _capturado(pagina) -> tuple[str, str, str, str]:
    """Lo que dice la captura: la obra a la vista, el concepto, la fecha y el monto."""
    return (
        a_la_vista(pagina, f"{CAPTURA} [name=obra]"),
        _campo(pagina, "concepto").input_value(),
        _campo(pagina, "fecha").input_value(),
        _campo(pagina, "monto").input_value(),
    )


def _conceptos(pagina) -> list[str]:
    return pagina.locator("[data-gastos] [data-concepto]").all_inner_texts()


def _rechazada(navegador, c):
    """C1 captura en Arboleda la papelería del 20 oct con el monto en cero, y la captura vuelve
    con su error y con lo que se mandó."""
    pagina = abrir(navegador, c.c1, URL, ESCRITORIO)
    _campo(pagina, "obra").select_option(label="Arboleda")
    _campo(pagina, "concepto").fill("Papelería")
    _campo(pagina, "fecha").fill("2026-10-20")
    _campo(pagina, "monto").fill("0")
    with pagina.expect_navigation(timeout=ESPERA):
        pagina.locator(f"{CAPTURA} button[type=submit]").click()
    assert "mayor que cero" in pagina.locator(CAPTURA).inner_text()
    assert _capturado(pagina) == ("Arboleda", "Papelería", "2026-10-20", "0")
    return pagina


def test_tras_el_rechazo_cambiar_el_filtro_de_obra_conserva_lo_que_se_mando(navegador, c):
    pagina = _rechazada(navegador, c)

    elegir(pagina, FILTRO, etiqueta="Cumbres")

    # La página nueva es la de Cumbres, sin el error, y la captura sigue como se mandó.
    assert a_la_vista(pagina, FILTRO) == "Cumbres"
    assert _conceptos(pagina) == [TOPOGRAFIA]
    assert pagina.locator(f"{CAPTURA} .errorlist").count() == 0
    assert _capturado(pagina) == ("Arboleda", "Papelería", "2026-10-20", "0")
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()


def test_sin_rechazo_el_filtro_de_obra_lleva_su_obra_a_la_captura_vacia(navegador, c):
    """Control: sin nada capturado, la página nueva trae la captura como la pinta el servidor."""
    pagina = abrir(navegador, c.c1, URL, ESCRITORIO)
    assert _conceptos(pagina) == [RENTA, VIGILANCIA, TOPOGRAFIA]

    elegir(pagina, FILTRO, etiqueta="Cumbres")

    assert _conceptos(pagina) == [TOPOGRAFIA]
    assert _capturado(pagina) == ("Cumbres", "", "", "")
