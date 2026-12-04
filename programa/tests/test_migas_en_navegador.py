"""Las migas por debajo de 64rem, en Chromium (fixture `navegador`): se ven solo la de arriba (la
penúltima) y la actual, en un renglón (spec #403, historia 40). En el escritorio, todas."""

import pytest
from django.urls import reverse

from cobro import contratos
from cobro.tests.utiles import contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from tests.navegador import BAJO_EL_ESCRITORIO, CELULAR, ESCRITORIO, abrir, en_un_renglon

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def lote_de_entregas():
    """La entrega del primer lote de un contrato, y quien la abre (control de obra)."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = publicar_sintetico(obra, con_edificios(3), nivel_de_lotificacion=2).presupuesto
    lotes = vigente.lotes(presupuesto)
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, lotes)
    ruta = reverse("programa:entrega_del_lote", args=[elegido.pk, lotes[0].pk])
    return (
        control,
        ruta,
        [obra.nombre, "Programa de entregas", f"Entregas del {elegido}", lotes[0].nombre],
    )


def _visibles(pagina):
    return pagina.locator("nav[aria-label=Ruta] li").filter(visible=True)


@pytest.mark.parametrize("ancho", [CELULAR, BAJO_EL_ESCRITORIO])
def test_por_debajo_de_64rem_las_migas_del_lote_son_la_de_arriba_y_la_actual_en_un_renglon(
    navegador, lote_de_entregas, ancho
):
    control, ruta, migas = lote_de_entregas
    pagina = abrir(navegador, control, ruta, ancho)

    # Control: la página trae las cuatro; solo se ocultan las dos primeras.
    assert pagina.locator("nav[aria-label=Ruta] li").all_inner_texts() == migas
    assert _visibles(pagina).all_inner_texts() == migas[-2:]
    assert en_un_renglon(_visibles(pagina))


def test_en_el_escritorio_se_ven_todas_las_migas(navegador, lote_de_entregas):
    control, ruta, migas = lote_de_entregas
    pagina = abrir(navegador, control, ruta, ESCRITORIO)

    assert _visibles(pagina).all_inner_texts() == migas
