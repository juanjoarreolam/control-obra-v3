"""La rejilla del programa en la ventana baja de escritorio (1280 × 600, menos de 700 px de alto,
con ratón), en Chromium (fixture `navegador`): es la excepción de la regla (`DESIGN.md`,
«Layout»). Se recorre de lado por diseño, así que conserva su caja de 80 % del alto, con su
desplazamiento propio y su cabecera de semanas fija. Su botón de guardar, en cambio, deja de
flotar, como los demás. Las ventanas abren con las barras de desplazamiento a la vista.

El Edificio 1 con dieciséis partidas de control: más de las que caben en la caja."""

import pytest
from django.urls import reverse

from avance.tests.utiles import edificio_1_con_diez
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.navegador import (
    ALTO_DEL_PISO,
    LAPTOP,
    abrir,
    cabecera_a_la_vista,
    en_la_ventana,
    girar_la_rueda,
    se_desplaza_por_dentro,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_OTRAS = (
    "Muro PB",
    "Losa PB",
    "Escalera PB",
    "Castillos PB",
    "Muro N1",
    "Losa N1",
    "Castillos N1",
    "Muro N2",
    "Losa N2",
    "Castillos N2",
    "Pretil",
    "Impermeabilización",
    "Pintura",
    "Limpieza",
)


@pytest.fixture
def hoja_del_lote():
    """Control de obra y la ruta de la hoja del Edificio 1, que captura."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas = edificio_1_con_diez(obra, control, otras=_OTRAS)
    return control, reverse("programa:lote", args=[partidas[0].presupuesto.pk, partidas[0].lote_id])


@pytest.mark.parametrize(("alto", "flota"), [(ALTO_DEL_PISO, False), (800, True)])
def test_la_rejilla_del_programa_conserva_su_caja_y_su_boton_de_guardar_flota_desde_700_px(
    navegador, hoja_del_lote, alto, flota
):
    pagina = abrir(navegador, *hoja_del_lote, LAPTOP, alto, barras=True)
    rejilla = pagina.locator("#hoja-del-programa")
    assert rejilla.locator("tbody th[scope=row]").count() == 2 + len(_OTRAS)

    assert se_desplaza_por_dentro(rejilla)
    assert rejilla.bounding_box()["height"] == pytest.approx(0.8 * alto, abs=0.5)  # 480 y 640
    movido = girar_la_rueda(pagina, rejilla)
    assert movido.caja > 0
    assert movido.pagina == 0
    assert cabecera_a_la_vista(rejilla)

    pagina.evaluate("() => scrollTo(0, 0)")
    guardar = en_la_ventana(pagina.get_by_role("button", name="Guardar el programa"))
    assert guardar.asoma is flota
    if flota:
        assert guardar.abajo == pytest.approx(alto - 16)
