"""El «Lote» de Partidas de control sin JavaScript (spec #654, ticket #661): su formulario llega
marcado para que `static/js/recargar-al-elegir.js` pregunte antes de cambiar de lote
(`data-preguntar-al-elegir`, con el id de su emergente), con «Ver» dentro y sin ocultar. La
emergente va en la plantilla, cerrada. Con JavaScript, lo vigila
`test_lote_de_partidas_al_elegir_en_navegador.py`."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import publicar_sintetico
from tests.elementos import elemento, texto
from tests.recargar_al_elegir import (
    MARCA,
    PREGUNTA,
    BotonDelSelector,
    botones_del_selector,
    carga_el_script,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def presupuesto():
    return publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto


def _pantalla(client, presupuesto, **consulta) -> str:
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    client.force_login(control)
    return client.get(reverse("presupuesto:partidas", args=[presupuesto.pk]), consulta).text


def test_el_lote_trae_ver_dentro_de_su_formulario_sin_ocultar(client, presupuesto):
    html = _pantalla(client, presupuesto)

    marcado = elemento(html, f"[{PREGUNTA}]")
    assert 'name="lote"' in marcado
    assert f'{PREGUNTA}="cambiar-de-lote"' in marcado
    assert botones_del_selector(html, marca=PREGUNTA) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)
    # No recuerda: no lleva la marca de los que recargan.
    assert MARCA not in html


def test_la_emergente_dice_en_que_lote_estan_los_cambios(client, presupuesto):
    edificio_2 = next(
        lote for lote in vigente.lotes(presupuesto) if lote.nombre == "Entrega de Edificio 2"
    )

    html = _pantalla(client, presupuesto, lote=edificio_2.pk)

    emergente = elemento(html, "#cambiar-de-lote")
    assert texto(elemento(emergente, "#cambiar-de-lote-titulo")) == (
        "Tienes cambios sin guardar en Entrega de Edificio 2."
    )
    assert texto(elemento(emergente, "[data-motivo]")) == "Si cambias de lote, se pierden."
    assert ">Cambiar de lote</button>" in emergente
    assert ">Volver</button>" in emergente
    # Cerrada: es una emergente, que solo abre el script.
    assert " popover " in emergente.split(">")[0]
