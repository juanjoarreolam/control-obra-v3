"""La revisión antes de publicar avisa de la categoría de mano de obra con más de un salario
base para la misma clave y deja publicar, que guarda lo de hoy: un solo insumo por clave, con el
salario de la primera copia (spec #725, ticket #726).

El sintético trae «Albañil» (MO-ALB, 201: $369.14 × 1.3545) y «Peón» (MO-PEON, 202: $218.45 ×
1.37332) en la cuadrilla CU-ALB (210), que no llega a la explosión, y la herramienta menor
(HE-MEN) en `(%)mo`. El peón dos veces (`con_el_peon_dos_veces`): la copia 203, a $240.00 ×
1.25, con medio jornal de cada copia en la cuadrilla."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Presupuesto
from presupuesto.opus.archivo import leer
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    Copia,
    archivo_sintetico,
    con_copias,
    con_el_peon_dos_veces,
    publicar_sintetico,
    recursos_con,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

VARIOS = "[data-varios-salarios-base]"
ENCABEZADO = "Mano de obra con más de un salario base para la misma clave"
PARRAFO = (
    "No impide publicar. En la obra cada clave es un solo insumo, con un solo salario base: con "
    "esta versión vigente, todos sus jornales se leerán al salario con que se publica en la "
    "explosión de insumos a salario base y en Pagado contra ganado; a salario real no cambian. "
    "Para evitarlo, deja en Opus una sola clave por categoría, o el mismo salario base en sus "
    "copias, y genera el archivo otra vez."
)


def _aviso(cuantas: str) -> str:
    return (
        f"Este archivo trae {cuantas} de mano de obra con más de un salario base en Opus para la "
        "misma clave."
    )


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def admin(client):
    admin = crear_administrador()
    client.force_login(admin)
    return admin


def _url(admin, obra, contenido):
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", contenido)
    return reverse("presupuesto:revisar", args=[archivo.pk])


def _filas(seccion) -> list[tuple[str, str, str, str]]:
    """(clave de su marca, categoría, salarios base en Opus, se publica con) de cada fila."""
    return [
        (
            re.search(r'data-categoria="([^"]*)"', fila)[1],
            *(texto(elemento(fila, celda)) for celda in _CELDAS),
        )
        for fila in elementos(seccion, "[data-categoria]")
    ]


_CELDAS = ("[data-nombre]", "[data-salarios-base]", "[data-se-publica-con]")


def test_la_revision_de_la_base_avisa_del_peon_y_deja_publicar(client, obra, admin):
    url = _url(admin, obra, archivo_sintetico(**con_el_peon_dos_veces()))

    pagina = client.get(url).text

    seccion = elemento(pagina, VARIOS)
    assert texto(elemento(seccion, "#varios-salarios")) == ENCABEZADO
    assert _aviso("1 categoría") in texto(seccion)
    assert "Categoría Salarios base en Opus Se publica con" in texto(seccion)
    assert _filas(seccion) == [("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $240.00", "$218.45")]
    assert PARRAFO in texto(seccion)
    assert "Albañil" not in seccion
    elemento(pagina, "[data-publicar]")

    client.post(url, {"tipo": "vivienda", "nivel_de_lotificacion": "2"})

    presupuesto = Presupuesto.objects.get(obra=obra)
    assert presupuesto.vigente is not None
    assert presupuesto.vigente.numero == 1


def test_la_revision_de_una_version_siguiente_tambien_lo_dice(client, obra, admin):
    presupuesto = publicar_sintetico(obra).presupuesto

    pagina = client.get(_url(admin, obra, archivo_sintetico(**con_el_peon_dos_veces()))).text

    assert "Versión 2 de" in texto(elemento(pagina, "[data-la-version]"))
    seccion = elemento(pagina, VARIOS)
    assert texto(elemento(seccion, "#varios-salarios")) == ENCABEZADO
    assert _filas(seccion) == [("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $240.00", "$218.45")]
    elemento(pagina, "[data-publicar]")
    assert presupuesto.vigente.numero == 1


def test_el_sintetico_con_el_peon_una_vez_no_trae_la_seccion(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert "data-varios-salarios-base" not in pagina
    assert "más de un salario base" not in pagina
    # Control: la revisión sí salió, con su versión y su formulario.
    elemento(pagina, "[data-la-version]")
    elemento(pagina, "[data-publicar]")


def _revision(client, admin, obra, tablas) -> str:
    return client.get(_url(admin, obra, archivo_sintetico(**tablas))).text


SIN_SALARIO = "[data-mano-de-obra-sin-salario]"
_SALARIO_DEL_PEON = ("218.45", "1.37332")


# Ticket #726, criterio 2: solo avisa de otro salario base entre copias con salario de una misma
# categoría.


@pytest.mark.parametrize(
    ("copia", "fila"),
    [
        (("240.00", "1.25"), ("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $240.00", "$218.45")),
        (_SALARIO_DEL_PEON, None),
        (("218.455", "1.37332"), ("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $218.455", "$218.45")),
        # El FSR no cambia la cifra a salario base.
        (("218.45", "1.40"), None),
    ],
    ids=["a-240", "los-dos-a-218.45", "a-218.455", "otro-fsr"],
)
def test_avisa_solo_si_la_copia_trae_otro_salario_base(client, obra, admin, copia, fila):
    pagina = _revision(client, admin, obra, con_el_peon_dos_veces(copia))

    if fila is None:
        assert "data-varios-salarios-base" not in pagina
        assert "más de un salario base" not in pagina
    else:
        assert _filas(elemento(pagina, VARIOS)) == [fila]
    # Control: la revisión salió y deja publicar.
    elemento(pagina, "[data-la-version]")
    elemento(pagina, "[data-publicar]")


def test_va_primero_el_salario_de_la_primera_copia_no_el_menor(client, obra, admin):
    tablas = con_el_peon_dos_veces(_SALARIO_DEL_PEON, peon=("240.00", "1.25"))

    pagina = _revision(client, admin, obra, tablas)

    assert _filas(elemento(pagina, VARIOS)) == [
        ("MO-PEON", "«Peón» (MO-PEON)", "$240.00 y $218.45", "$240.00")
    ]


def test_sin_salario_la_primera_copia_solo_sale_la_mano_de_obra_sin_salario(client, obra, admin):
    pagina = _revision(client, admin, obra, con_el_peon_dos_veces(("240.00", "1.25"), peon=None))

    assert "data-varios-salarios-base" not in pagina
    assert "más de un salario base" not in pagina
    # Como hoy: la mano de obra sin salario base nombra al peón.
    aviso = texto(elemento(pagina, SIN_SALARIO))
    assert "«Peón» (MO-PEON)" in aviso
    assert "Albañil" not in aviso


def test_sin_salario_la_primera_de_tres_copias_tampoco_se_avisa(client, obra, admin):
    # El 202 sin salario y las otras dos copias con salarios distintos: publicar no guardará
    # salario para la clave.
    tablas = con_copias(
        Copia(203, 202, ("240.00", "1.25")),
        Copia(204, 202, ("260.00", "1.15385")),
        salarios={202: None},
    )

    pagina = _revision(client, admin, obra, tablas)

    assert "data-varios-salarios-base" not in pagina
    assert "más de un salario base" not in pagina
    assert "«Peón» (MO-PEON)" in texto(elemento(pagina, SIN_SALARIO))


def test_sin_salario_la_otra_copia_no_sale_ninguna_de_las_dos_secciones(client, obra, admin):
    pagina = _revision(client, admin, obra, con_el_peon_dos_veces(None))

    assert "data-varios-salarios-base" not in pagina
    assert "data-mano-de-obra-sin-salario" not in pagina
    assert "salario base" not in pagina
    elemento(pagina, "[data-publicar]")


@pytest.mark.parametrize(
    ("clave", "tablas"),
    [
        # La herramienta menor, de tipo 2 y en `(%)mo`: lo que va en porcentaje no es una
        # categoría.
        (
            "HE-MEN",
            con_copias(
                Copia(302, 301, ("120.00", "1")),
                salarios={301: ("100.00", "1")},
                recursos=recursos_con("HE-MEN", TipoRecurso=2),
            ),
        ),
        # El cemento, a $200.00 y $210.00: no es mano de obra.
        ("MAT-CEM", con_copias(Copia(103, 101, costo="210.00"))),
    ],
    ids=["herramienta-menor", "cemento"],
)
def test_lo_que_no_es_una_categoria_no_se_avisa(client, obra, admin, clave, tablas):
    contenido = archivo_sintetico(**tablas)
    # Las dos copias llegan a la explosión, con otro salario base o costo: la regla sí se preguntó.
    copias = [r for r in leer(contenido).hojas() if r.clave == clave]
    assert len({(r.salario_base, r.costo) for r in copias}) == 2

    pagina = client.get(_url(admin, obra, contenido)).text

    assert "data-varios-salarios-base" not in pagina
    assert "más de un salario base" not in pagina
    elemento(pagina, "[data-publicar]")


def test_la_copia_con_otra_descripcion_es_el_error_de_hoy(client, obra, admin):
    tablas = con_copias(Copia(203, 202, ("240.00", "1.25"), descripcion="Peón B"))

    pagina = _revision(client, admin, obra, tablas)

    assert (
        "El archivo trae 2 insumos distintos con la clave «MO-PEON» («Peón» (jor) y «Peón B» "
        "(jor)). En la obra un insumo es uno solo por clave: corrige la clave en Opus y vuelve a "
        "generar el archivo." in texto(elemento(pagina, "[data-errores]"))
    )
    assert "data-varios-salarios-base" not in pagina
    assert "más de un salario base" not in pagina
    assert "data-publicar" not in pagina


# Criterio 3: varias copias y varias categorías salen completas y en orden, y se cruzan bien con la
# mano de obra sin salario base.


@pytest.mark.parametrize(
    ("copias", "salarios"),
    [
        ([("240.00", "1.25"), ("240.00", "1.25")], "$218.45 y $240.00"),
        ([("240.00", "1.25"), ("260.00", "1.15385")], "$218.45, $240.00 y $260.00"),
        # La copia sin salario no cuenta ni apaga el aviso.
        ([None, ("240.00", "1.25")], "$218.45 y $240.00"),
        ([("1050.00", "0.28571")], "$218.45 y $1,050.00"),
    ],
    ids=["tres-con-dos-iguales", "tres-distintos", "una-sin-salario", "con-miles"],
)
def test_salen_todos_los_salarios_base_de_sus_copias_en_orden(
    client, obra, admin, copias, salarios
):
    tablas = con_copias(*(Copia(203 + n, 202, salario) for n, salario in enumerate(copias)))

    pagina = _revision(client, admin, obra, tablas)

    seccion = elemento(pagina, VARIOS)
    assert _aviso("1 categoría") in texto(seccion)
    assert _filas(seccion) == [("MO-PEON", "«Peón» (MO-PEON)", salarios, "$218.45")]


# El albañil también dos veces: la copia 205 a $400.00 × 1.25 → $500.00, con medio jornal de cada
# copia en la cuadrilla.
_EL_ALBANIL_DOS_VECES = Copia(205, 201, ("400.00", "1.25"))
_EL_PEON_DOS_VECES = Copia(203, 202, ("240.00", "1.25"))


def test_con_dos_categorias_salen_las_dos_en_orden_de_clave(client, obra, admin):
    pagina = _revision(client, admin, obra, con_copias(_EL_PEON_DOS_VECES, _EL_ALBANIL_DOS_VECES))

    seccion = elemento(pagina, VARIOS)
    assert _aviso("2 categorías") in texto(seccion)
    assert _filas(seccion) == [
        ("MO-ALB", "«Albañil» (MO-ALB)", "$369.14 y $400.00", "$369.14"),
        ("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $240.00", "$218.45"),
    ]


def test_con_el_albanil_sin_salario_salen_las_dos_secciones(client, obra, admin):
    pagina = _revision(client, admin, obra, con_copias(_EL_PEON_DOS_VECES, salarios={201: None}))

    sin_salario = texto(elemento(pagina, SIN_SALARIO))
    assert "Este archivo trae 1 categoría de mano de obra sin salario base en Opus: " in sin_salario
    assert "«Albañil» (MO-ALB)" in sin_salario
    assert "Peón" not in sin_salario
    seccion = elemento(pagina, VARIOS)
    assert _filas(seccion) == [("MO-PEON", "«Peón» (MO-PEON)", "$218.45 y $240.00", "$218.45")]
    assert "Albañil" not in seccion
