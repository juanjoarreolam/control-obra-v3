"""Un mensaje vacío que es párrafo, en Chromium (fixture `navegador`): se lee como una frase, con
el texto que sigue al enlace en el mismo renglón que él (spec #403, historia 39). El de los
suministros de una semana sin actividades programadas: «… Programa un lote.» El que es caja sigue
apilando su título y su texto (`tests/test_inicio_en_navegador.py`)."""

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

# ¿El texto que sigue al enlace del párrafo cae en el mismo renglón que el enlace? Lo está si sus
# cajas se enciman de alto.
_LO_QUE_SIGUE_AL_ENLACE_VA_EN_SU_RENGLON = """p => {
  const enlace = p.querySelector("a");
  const rango = document.createRange();
  rango.selectNodeContents(enlace.nextSibling);
  const sigue = rango.getBoundingClientRect(), liga = enlace.getBoundingClientRect();
  return sigue.width > 0 && sigue.top < liga.bottom && liga.top < sigue.bottom;
}"""


@pytest.mark.parametrize("ancho", [CELULAR, ESCRITORIO])
def test_en_el_mensaje_vacio_de_suministros_el_punto_va_en_el_renglon_del_enlace(navegador, ancho):
    g = arboleda()
    pagina = abrir(navegador, g.residente, reverse("programa:suministros", args=[g.obra.pk]), ancho)

    mensaje = pagina.locator("[data-sin-suministros]")
    # Control: la página trae el mensaje esperado, con su enlace seguido del punto (el texto del
    # documento, que no depende de cómo se acomoda).
    assert " ".join(mensaje.text_content().split()).endswith(
        "no tiene actividades programadas que avancen. Programa un lote."
    )
    assert mensaje.locator("a").inner_text() == "Programa un lote"
    assert mensaje.evaluate(_LO_QUE_SIGUE_AL_ENLACE_VA_EN_SU_RENGLON)
