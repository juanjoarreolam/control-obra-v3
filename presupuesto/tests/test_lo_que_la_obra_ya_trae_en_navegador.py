"""En Chromium (fixture `navegador`): al publicar la versión base, los avisos que no bloquean se
ven solo con la opción del tipo que los dispara, y publicar funciona con ellos a la vista. Sin JS:
los muestra u oculta el CSS (`:has(:checked)`)."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import archivo_sintetico, de_otro_archivo, publicar_sintetico
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

_OPCION = '[data-tipo="{}"]'


def _revisar(navegador, obra, contenido, ancho):
    admin = crear_administrador()
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", contenido)
    return abrir(navegador, admin, reverse("presupuesto:revisar", args=[archivo.pk]), ancho)


@pytest.mark.parametrize("ancho", [CELULAR, ESCRITORIO])
def test_en_una_obra_de_vivienda_los_avisos_se_ven_con_urbanizacion_y_publica(navegador, ancho):
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2)
    pagina = _revisar(navegador, obra, de_otro_archivo(), ancho)

    pregunta = pagina.locator("[data-tipo-de-presupuesto]")
    vivienda = pregunta.locator(_OPCION.format("vivienda"))
    urbanizacion = pregunta.locator(_OPCION.format("urbanizacion"))
    dos_tipos = pagina.locator("[data-aviso-de-los-dos-tipos]")
    lotes = pagina.locator("[data-aviso-de-lotes-identicos]")
    ya_tiene = pagina.locator("[data-la-obra-ya-tiene]")

    # Llega marcada «Vivienda» (los tres edificios son idénticos): ningún aviso a la vista.
    assert vivienda.locator("input").is_checked()
    assert not dos_tipos.is_visible()
    assert not lotes.is_visible()
    # Control: lo que la obra ya trae se ve con cualquier opción.
    assert ya_tiene.is_visible()

    urbanizacion.click()
    assert dos_tipos.is_visible()
    assert "tendrá vivienda y urbanización" in dos_tipos.inner_text()
    assert lotes.is_visible()
    assert "no tendrá lotes" in lotes.inner_text()

    vivienda.click()
    assert not dos_tipos.is_visible()
    assert not lotes.is_visible()

    urbanizacion.click()
    pagina.locator("[data-publicar] button[type=submit]").click()
    pagina.wait_for_url(lambda url: "/publicar/" not in url)
    assert (
        "Publicado como presupuesto de urbanización."
        in pagina.locator("[data-mensajes]").inner_text()
    )
    assert Presupuesto.objects.filter(obra=obra).count() == 2


def test_en_una_obra_de_urbanizacion_el_aviso_de_los_dos_tipos_se_ve_con_vivienda(navegador):
    obra = crear_obra()
    publicar_sintetico(obra, de_otro_archivo())
    pagina = _revisar(navegador, obra, archivo_sintetico(), ESCRITORIO)

    pregunta = pagina.locator("[data-tipo-de-presupuesto]")
    urbanizacion = pregunta.locator(_OPCION.format("urbanizacion"))
    dos_tipos = pagina.locator("[data-aviso-de-los-dos-tipos]")
    lotes = pagina.locator("[data-aviso-de-lotes-identicos]")

    # Llega marcada «Vivienda»: se ve el de los dos tipos; el de los lotes, no.
    assert dos_tipos.is_visible()
    assert not lotes.is_visible()

    urbanizacion.click()
    assert not dos_tipos.is_visible()
    assert lotes.is_visible()
