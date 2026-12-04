"""La revisión antes de publicar nombra la mano de obra sin salario base en Opus y no bloquea
(spec #566, ticket #568). Lo que nombra es lo que la versión, ya publicada, dice que le falta
(`vigente.sin_salario_base`, ticket #567).

El sintético trae dos categorías (MO-ALB Albañil y MO-PEON Peón, 201 y 202), la cuadrilla
(CU-ALB, que no llega a la explosión) y la herramienta menor en `(%)mo` (HE-MEN)."""

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto import vigente
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    archivo_sintetico,
    mano_de_obra_sin_el_peon,
    publicar_sintetico,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

SIN_SALARIO = "[data-mano-de-obra-sin-salario]"


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def admin(client):
    admin = crear_administrador()
    client.force_login(admin)
    return admin


def _sin_el_peon():
    return archivo_sintetico(mano_de_obra=mano_de_obra_sin_el_peon())


def _url(admin, obra, contenido):
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", contenido)
    return reverse("presupuesto:revisar", args=[archivo.pk])


def test_la_revision_de_la_base_nombra_al_peon_y_deja_publicar(client, obra, admin):
    url = _url(admin, obra, _sin_el_peon())

    pagina = client.get(url).text

    aviso = texto(elemento(pagina, SIN_SALARIO))
    assert (
        "Este archivo trae 1 categoría de mano de obra sin salario base en Opus: "
        "«Peón» (MO-PEON). No impide publicar." in aviso
    )
    assert "Albañil" not in aviso
    assert "Cuadrilla" not in aviso
    assert "Herramienta" not in aviso
    elemento(pagina, "[data-publicar]")

    client.post(url, {"tipo": "vivienda", "nivel_de_lotificacion": "2"})

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.vigente is not None
    assert presupuesto.vigente.numero == 1
    # Lo que la versión publicada dice que le falta es lo que la revisión nombró.
    faltan = vigente.sin_salario_base(obra)[presupuesto]
    assert [(i.descripcion, i.clave) for i in faltan.categorias] == [("Peón", "MO-PEON")]
    assert not faltan.anterior_al_importador


def test_la_revision_de_una_version_siguiente_tambien_lo_dice(client, obra, admin):
    presupuesto = publicar_sintetico(obra).presupuesto

    pagina = client.get(_url(admin, obra, _sin_el_peon())).text

    assert "Versión 2 de" in texto(elemento(pagina, "[data-la-version]"))
    aviso = texto(elemento(pagina, SIN_SALARIO))
    assert "«Peón» (MO-PEON)" in aviso
    assert "Albañil" not in aviso
    elemento(pagina, "[data-publicar]")
    assert presupuesto.vigente.numero == 1


def test_sin_la_tabla_de_salarios_nombra_las_dos_categorias(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico(mano_de_obra=[]))).text

    aviso = texto(elemento(pagina, SIN_SALARIO))
    assert (
        "Este archivo trae 2 categorías de mano de obra sin salario base en Opus: "
        "«Albañil» (MO-ALB) y «Peón» (MO-PEON)." in aviso
    )
    assert "CU-ALB" not in aviso
    assert "HE-MEN" not in aviso


def test_la_revision_del_sintetico_completo_no_trae_el_aviso(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert "data-mano-de-obra-sin-salario" not in pagina
    assert "sin salario base" not in pagina
    # Control: la revisión sí salió, con su versión y su formulario.
    elemento(pagina, "[data-la-version]")
    elemento(pagina, "[data-publicar]")
