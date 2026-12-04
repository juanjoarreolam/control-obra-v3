"""«Por revisar» (spec #808, ticket #812): la sección de Partidas de control con lo que las
versiones le dejaron a control de obra deja de llamarse «Pendientes», como la bandeja de Inicio, y
el párrafo de las que salieron de la rama modelo dice qué hace cada salida. Nada guardado cambia,
ni qué partidas quedan pendientes, ni «Quitar».

Los datos: el sintético (`_muros_y_cimentacion`: «Muros» 21 y «Cimentación» 23 elegidas en el
Edificio 1, la rama modelo, con réplicas en el 2, 11 y 13, y en el 3, 31 y 33). Los párrafos de las
demás causas, que no cambian, los fijan sus pruebas en `test_pendientes_por_causa`."""

import pytest
from django.urls import reverse

from presupuesto import vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_revision_de_la_rama_modelo import (
    _las_dos_al_edificio_2,
    _muros_y_cimentacion,
)
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_control_de_obra,
    muros_del_edificio_1_al_2,
    pantalla_de_partidas,
    partida_de_opus,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

POR_REVISAR = "[data-pendientes]"
SALIERON = "[data-cuantas-fuera-de-la-rama-modelo]"

SALIO = (
    "1 partida de control salió de la rama modelo: una versión movió su agrupador a otro lote y ya "
    "no se replica en los lotes nuevos. Sigue pendiente hasta que otra versión de Opus regrese su "
    "agrupador a la rama modelo. Quitarla, en las partidas de su lote, quita también su posición "
    "de todos los lotes si es la que manda en ella, y hay que elegirla otra vez."
)
SALIERON_LAS_DOS = (
    "2 partidas de control salieron de la rama modelo: una versión movió su agrupador a otro lote "
    "y ya no se replican en los lotes nuevos. Siguen pendientes hasta que otra versión de Opus "
    "regrese sus agrupadores a la rama modelo. Quitar una, en las partidas de su lote, quita "
    "también su posición de todos los lotes si es la que manda en ella, y hay que elegirla otra "
    "vez."
)


def _el_firme_en_su_edificio(*firmes: int) -> bytes:
    """El sintético con esos Firmes (14 del Edificio 2, 34 del 3) colgando directo de su edificio,
    sin «Cimentación» en medio: sus conceptos quedan sin partida."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in firmes:
            renglon.update(RenglonPadreId=rid - 4, Indice=3, Nivel=3)
    return archivo_sintetico(renglones=renglones)


def _con(contenido):
    """El sintético tras publicar `contenido` (los bytes del archivo)."""

    def escenario(obra, control):
        presupuesto = _muros_y_cimentacion(obra, control)
        publicar_sintetico(obra, contenido)
        return presupuesto

    return escenario


def _pantalla(client, presupuesto, lote=None) -> str:
    return client.get(pantalla_de_partidas(presupuesto, lote)).text


def _titulo(html: str) -> str:
    return texto(elemento(elemento(html, POR_REVISAR), "#pendientes"))


# --- El nombre de la sección -------------------------------------------------------------------


def test_la_seccion_se_llama_por_revisar_y_cuenta_los_conceptos_sin_partida(client):
    presupuesto, _ = con_control_de_obra(client, _con(_el_firme_en_su_edificio(14, 34)))

    html = _pantalla(client, presupuesto)

    assert _titulo(html) == "Por revisar"
    assert texto(elemento(elemento(html, POR_REVISAR), "[data-resumen]")) == (
        "2 conceptos sin partida: sus insumos no se pueden requisitar."
    )


def test_pendientes_no_sale_en_la_seccion_y_el_menu_sigue_con_su_liga(client):
    presupuesto, _ = con_control_de_obra(client, _con(_el_firme_en_su_edificio(14, 34)))

    html = _pantalla(client, presupuesto)

    assert "Pendientes" not in texto(elemento(html, POR_REVISAR))
    # Control: la sección sí trae lo suyo, y el menú sigue con su liga a Pendientes.
    assert "2 conceptos sin partida" in texto(elemento(html, POR_REVISAR))
    menu = elemento(html, "[data-navegacion-inferior]")
    assert "Pendientes" in texto(menu)
    assert f'href="{reverse("inicio")}"' in menu


def test_sin_nada_por_revisar_lo_dice(client):
    presupuesto, _ = con_control_de_obra(client, _muros_y_cimentacion)

    html = _pantalla(client, presupuesto)

    assert texto(elemento(html, POR_REVISAR)) == (
        "Por revisar Nada por revisar: cada concepto cuelga de una partida de control."
    )


# --- Las que salieron de la rama modelo --------------------------------------------------------


def test_la_que_salio_de_la_rama_modelo_dice_que_hace_cada_salida(client):
    presupuesto, _ = con_control_de_obra(client, _con(muros_del_edificio_1_al_2()))

    seccion = elemento(_pantalla(client, presupuesto), POR_REVISAR)

    assert texto(elemento(seccion, SALIERON)) == SALIO
    assert "Decide si se queda así o si la quitas" not in seccion


def test_las_dos_que_salieron_de_la_rama_modelo_lo_dicen_en_plural(client):
    presupuesto, _ = con_control_de_obra(client, _con(_las_dos_al_edificio_2()))

    seccion = elemento(_pantalla(client, presupuesto), POR_REVISAR)

    assert texto(elemento(seccion, SALIERON)) == SALIERON_LAS_DOS
    filas = elementos(elemento(seccion, "[data-fuera-de-la-rama-modelo]"), "[data-partida]")
    assert len(filas) == 2


def test_la_lista_sigue_sin_quitar_y_en_su_lote_quitar_se_lleva_su_posicion(client):
    presupuesto, _ = con_control_de_obra(client, _con(muros_del_edificio_1_al_2()))
    muros = partida_de_opus(21)
    edificio_2 = vigente.lotes(presupuesto)[1]
    assert muros.lote_id == edificio_2.pk

    lista = elemento(_pantalla(client, presupuesto), "[data-fuera-de-la-rama-modelo]")
    respuesta = client.post(
        pantalla_de_partidas(presupuesto, edificio_2), {"quitar": muros.pk}, follow=True
    )

    assert f'data-partida="{muros.pk}"' in lista
    assert 'name="quitar"' not in lista
    assert mensajes(respuesta.text) == ["3 partidas de control quitadas."]
    assert sorted((p.renglon or p.agrupador).opus_id for p in PartidaDeControl.objects.all()) == [
        13,
        23,
        33,
    ]
