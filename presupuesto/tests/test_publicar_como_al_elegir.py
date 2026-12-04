"""«Publicar como» sin JavaScript (spec #654, ticket #661): el formulario llega marcado para
`static/js/recargar-al-elegir.js`, con «Revisar» dentro y sin ocultar. Con JavaScript, el
selector se envía solo: lo vigila `test_publicar_como_al_elegir_en_navegador.py`.

El formulario de publicar lleva `data-trae-lo-mandado` solo cuando vuelve con su error (spec
#699, ticket #701): con ella, el script conserva lo mandado al cambiar «Publicar como»."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.forms import ELIGE_EL_NIVEL
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    de_otro_archivo,
    obra_con_edificios_y_urbanizacion,
    publicar_sintetico,
    tercer_archivo_con_dos_conflictos,
)
from tests.elementos import elemento, etiqueta
from tests.recargar_al_elegir import (
    MARCA,
    TRAE_LO_MANDADO,
    BotonDelSelector,
    botones_del_selector,
    carga_el_script,
)

pytestmark = pytest.mark.django_db


def test_publicar_como_trae_revisar_dentro_de_su_formulario_sin_ocultar(client):
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2, nombre="Edificios")
    admin = crear_administrador()
    archivo = subir(admin, obra, "otro.presupuesto.json.gz", de_otro_archivo())
    client.force_login(admin)

    html = client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text

    # El formulario marcado es el de «Publicar como», y su único botón es «Revisar», a la vista.
    marcado = elemento(html, f"[{MARCA}]")
    assert 'name="destino"' in marcado
    assert "Versión nueva de «Edificios»" in marcado
    assert botones_del_selector(html) == [BotonDelSelector("Revisar", "submit", [])]
    assert carga_el_script(html)
    # Control: el de publicar no lleva la marca y sigue con su botón.
    publicar = elemento(html, "[data-publicar]")
    assert MARCA not in publicar
    assert ">Publicar</button>" in publicar


def test_el_formulario_de_publicar_lleva_la_marca_de_lo_mandado_solo_con_el_rechazo(client):
    obra = obra_con_edificios_y_urbanizacion()
    admin = crear_administrador()
    archivo = subir(admin, obra, "otro.presupuesto.json.gz", tercer_archivo_con_dos_conflictos())
    client.force_login(admin)
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    edificios = Presupuesto.objects.get(obra=obra, nombre="Edificios")

    recien_abierta = client.get(url).text
    como_version = client.get(url, {"destino": edificios.pk}).text
    nuevo = {"destino": "", "nombre": "Urbanización etapa 2", "tipo": "urbanizacion"}
    rechazada = client.post(url, {**nuevo, "resolucion-MAT-CEM": "archivo"}).text
    # El formulario también se rechaza solo: «Vivienda» sin nivel de lotificación.
    sin_nivel = client.post(url, {**nuevo, "tipo": "vivienda"}).text

    for html in (recien_abierta, como_version):
        assert TRAE_LO_MANDADO not in etiqueta(html, "[data-publicar]")
        assert TRAE_LO_MANDADO not in html
    assert "Versión 2 de Edificios" in elemento(como_version, "[data-la-version]")
    falta = "Falta decidir la unidad y descripción de: MAT-ARE."
    assert falta in elemento(rechazada, "[data-publicar]")
    assert TRAE_LO_MANDADO in etiqueta(rechazada, "[data-publicar]")
    # Control: en esa misma respuesta, el formulario de «Publicar como» no la lleva.
    assert TRAE_LO_MANDADO not in elemento(rechazada, f"[{MARCA}]")
    assert ELIGE_EL_NIVEL in elemento(sin_nivel, "[data-publicar]")
    assert TRAE_LO_MANDADO in etiqueta(sin_nivel, "[data-publicar]")
    assert Presupuesto.objects.filter(obra=obra).count() == 2
