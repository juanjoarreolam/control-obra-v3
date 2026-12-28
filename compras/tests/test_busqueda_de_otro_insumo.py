"""La búsqueda de otro insumo de la obra en el paso 3 de la requisición («¿Otro insumo de la
obra?»): ofrece hasta 50 insumos que se requisitan y, si casan más de 50 contando los que no se
requisitan, lo dice.

Arboleda se publica una sola vez por módulo (`_mundo`): cada prueba agrega sus insumos y su
requisición, que se deshacen al terminarla, y recibe la obra recién leída de la base."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import Arboleda, arboleda
from obras.models import Obra
from presupuesto.models import Insumo, Presupuesto, TipoRecurso
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(scope="module")
def _mundo(django_db_setup, django_db_blocker):
    """Los pk de Arboleda, publicada una vez para el módulo y deshecha al terminar. El hasher
    barato de `conftest._hasher_rapido`, que aún no corre a esta altura, se pone aquí."""
    with (
        django_db_blocker.unblock(),
        override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO),
        transaction.atomic(),
    ):
        g = arboleda()
        yield (g.obra.pk, g.presupuesto.pk, g.residente.pk, g.compras.pk, g.direccion.pk)
        transaction.set_rollback(True)


@pytest.fixture
def g(_mundo):
    """Arboleda recién leída: tras el rollback de cada prueba, un objeto compartido quedaría
    viejo."""
    obra, presupuesto, *usuarios = _mundo
    leidos = get_user_model().objects.in_bulk(usuarios)
    return Arboleda(
        Obra.objects.get(pk=obra),
        Presupuesto.objects.get(pk=presupuesto),
        *(leidos[pk] for pk in usuarios),
    )


def _buscar(client, g, texto: str) -> str:
    """El paso 3 de una requisición nueva del residente, con «Muros» del Edificio 1, tras buscar."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = reverse("compras:agregar", args=[requisicion.pk])
    return client.get(f"{url}?p={g.muros(1).pk}&q={texto}&buscar=1").text


def _ofrecidos(html: str) -> list[str]:
    """Los pk de los insumos que ofrece la búsqueda, en su orden."""
    return re.findall(r'name="insumo" value="(\d+)"', elemento(html, "[data-otros]"))


def _tubos(g, cuantos: int, *, desde: int = 1) -> list[Insumo]:
    return [
        Insumo.objects.create(
            obra=g.obra,
            clave=f"MAT-TUB-{n:02}",
            descripcion=f"Tubo PVC {n:02}",
            unidad="pza",
            tipo=TipoRecurso.MATERIAL,
            costo=10,
        )
        for n in range(desde, desde + cuantos)
    ]


def _tuberos(g, cuantos: int) -> list[Insumo]:
    """Mano de obra que casa con «tub», con clave menor que la de los tubos: no se requisita."""
    return [
        Insumo.objects.create(
            obra=g.obra,
            clave=f"A-MO-{n:02}",
            descripcion=f"Tubero {n:02}",
            unidad="jor",
            tipo=TipoRecurso.MANO_DE_OBRA,
            costo=500,
        )
        for n in range(1, cuantos + 1)
    ]


def test_la_busqueda_ofrece_50_que_se_requisitan_aunque_antes_casen_otros_y_avisa_que_hay_mas(
    client, g
):
    """Casan 60: 10 de mano de obra, con clave menor, y 50 tubos. Cortar antes de quitar la mano
    de obra dejaría 40; el aviso cuenta los 60, no solo los 50 que se requisitan."""
    _tuberos(g, 10)
    tubos = _tubos(g, 50)

    html = _buscar(client, g, "tub")

    assert _ofrecidos(html) == [str(t.pk) for t in tubos]
    assert "Hay más: escribe más letras." in elemento(html, "[data-hay-mas]")
    assert "Sin resultados." not in html


def test_la_busqueda_avisa_que_hay_mas_aunque_se_requisiten_menos_de_50(client, g):
    """Casan 55: 30 tubos y 25 de mano de obra. Salen los 30 y el aviso, porque casan más de 50."""
    _tuberos(g, 25)
    tubos = _tubos(g, 30)

    html = _buscar(client, g, "tub")

    assert _ofrecidos(html) == [str(t.pk) for t in tubos]
    assert "Hay más: escribe más letras." in elemento(html, "[data-hay-mas]")


@pytest.mark.parametrize(
    ("buscado", "salen"),
    # El control: las palabras que traen los tres dan los tres.
    [("02 PVC túbo", [1]), ("pvc tubo", [0, 1, 2])],
)
def test_la_busqueda_casa_todas_las_palabras_en_cualquier_orden_y_sin_acentos(
    client, g, buscado, salen
):
    """La misma de las pantallas del almacén (`presupuesto.buscar_insumos`)."""
    tubos = _tubos(g, 3)

    assert _ofrecidos(_buscar(client, g, buscado)) == [str(tubos[n].pk) for n in salen]


@pytest.mark.parametrize(
    ("tuberos", "avisa"), [(0, False), (1, True)], ids=["casan 50", "casan 51"]
)
def test_la_busqueda_avisa_desde_51_que_casan(client, g, tuberos, avisa):
    """50 tubos y, en una, un tubero más: con 50 los ofrece todos sin aviso; con 51, avisa."""
    _tuberos(g, tuberos)
    tubos = _tubos(g, 50)

    html = _buscar(client, g, "tub")

    assert _ofrecidos(html) == [str(t.pk) for t in tubos]
    if avisa:
        assert "Hay más: escribe más letras." in elemento(html, "[data-hay-mas]")
    else:
        assert "Hay más" not in html


NINGUNO = "Ninguno de los primeros 50 se puede requisitar: escribe más letras."


def test_con_mas_de_50_y_ninguno_requisitable_dice_un_solo_texto(client, g):
    """Casan 60 de mano de obra, que no se requisita: ni «Sin resultados.» ni «Hay más:», solo
    que ninguno de los primeros 50 se puede requisitar."""
    _tuberos(g, 60)

    html = _buscar(client, g, "tub")

    assert NINGUNO in elemento(html, "[data-ninguno-requisitable]")
    assert "Sin resultados." not in html
    assert "Hay más" not in html
    assert "data-otros" not in html


def test_con_mas_de_50_y_requisitables_sigue_hay_mas_sin_el_texto_nuevo(client, g):
    """Control del anterior: casan 60, 10 de mano de obra y 50 tubos que sí se requisitan."""
    _tuberos(g, 10)
    _tubos(g, 50)

    html = _buscar(client, g, "tub")

    assert "Hay más: escribe más letras." in elemento(html, "[data-hay-mas]")
    assert "Ninguno de los primeros" not in html


def test_si_no_casa_ninguno_sigue_sin_resultados(client, g):
    """Control: hay 60 de mano de obra, pero no casa ninguno: sigue «Sin resultados.» y no el
    texto de los 50."""
    _tuberos(g, 60)

    html = _buscar(client, g, "zzz")

    assert "Sin resultados." in elemento(html, "[data-sin-resultados]")
    assert "Ninguno de los primeros" not in html
    assert "Hay más" not in html


def test_la_busqueda_con_pocos_los_ofrece_todos_sin_avisar(client, g):
    tubos = _tubos(g, 5)

    html = _buscar(client, g, "tub")

    assert _ofrecidos(html) == [str(t.pk) for t in tubos]
    assert "Hay más" not in html


def test_la_busqueda_no_ofrece_lo_que_va_en_porcentaje(client, g):
    """Una herramienta en `(%)mo` es de la bolsa de la obra: no se requisita, aunque su tipo sí."""
    Insumo.objects.create(
        obra=g.obra,
        clave="HE-TUB",
        descripcion="Herramienta para tubo",
        unidad="(%)mo",
        tipo=TipoRecurso.HERRAMIENTA,
        costo=0,
    )
    (tubo,) = _tubos(g, 1)

    html = _buscar(client, g, "tub")

    assert _ofrecidos(html) == [str(tubo.pk)]
