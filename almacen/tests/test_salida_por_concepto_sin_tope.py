"""La captura por concepto de la salida (spec #667, ticket #676) trae todos los conceptos de las
requisiciones con que llegó el insumo, cada uno con su campo, no solo los de las recepciones más
recientes. Si son más de 900 (`views_salidas.CONCEPTOS_EN_LA_CAPTURA`), trae esos y dice cuántos no
salen en la captura, que se agregan con «Agregar otra partida».

Los datos: la excavación y la losa plana de `con_cimentacion_y_losas` en seis edificios, doce
conceptos en sus lotes, y para el recorte la losa plana en 902 edificios; la fuente de mentira dice
para cuáles llegó el concreto."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from django.urls import reverse

from almacen import salidas
from obras.models import Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    EXCAVACION,
    LOSA_PLANA,
    concepto_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def datos():
    obra = crear_obra()
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=6)
    control, almacenista = crear_usuario("control"), crear_usuario("almacenista")
    asignar(control, "control-de-obra", obra)
    asignar(almacenista, "almacenista", obra)
    conceptos = [
        p
        for c in (EXCAVACION, LOSA_PLANA)
        for p in partidas.elegir(
            control, presupuesto, [renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, c))]
        ).creadas
    ]
    salidas.registrar_propuestas("prueba-sin-tope", lambda insumo: conceptos)
    yield obra, almacenista, conceptos
    salidas.registrar_propuestas("prueba-sin-tope", None)


def _captura(client, obra, almacenista) -> str:
    insumo = Insumo.objects.filter(obra=obra, clave="MAT-CONCRETO").get()
    client.force_login(almacenista)
    url = reverse("almacen:nueva_salida", args=[obra.pk]) + f"?insumo={insumo.pk}"
    return client.get(url).text


def test_salen_los_doce_conceptos_con_su_campo(client, datos):
    obra, almacenista, conceptos = datos
    assert len(conceptos) == 12

    html = _captura(client, obra, almacenista)

    filas = elementos(html, "[data-concepto]")
    assert sorted(int(re.search(r'data-concepto="(\d+)"', f)[1]) for f in filas) == sorted(
        p.pk for p in conceptos
    )
    assert all('name="cantidad-' in elemento(f, "[data-campo]") for f in filas)
    assert "data-mas-conceptos" not in html


@pytest.fixture(scope="module")
def _novecientos_dos(django_db_setup, django_db_blocker):
    """La losa plana en 902 edificios: 902 conceptos en sus lotes, armados una vez para el módulo
    (tardan segundos) y deshechos al terminar. Los pk de la obra, del almacenista y de los
    conceptos, en su orden. El hasher barato de `conftest._hasher_rapido`, que aún no corre a esta
    altura, se pone aquí."""
    with (
        django_db_blocker.unblock(),
        override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO),
        transaction.atomic(),
    ):
        obra = crear_obra()
        presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=902)
        control, almacenista = crear_usuario("control"), crear_usuario("almacenista")
        asignar(control, "control-de-obra", obra)
        asignar(almacenista, "almacenista", obra)
        renglones = [
            renglon_de_opus(presupuesto, concepto_de_la_cimentacion(n, LOSA_PLANA))
            for n in range(1, 903)
        ]
        conceptos = partidas.elegir(control, presupuesto, renglones).creadas
        assert len(conceptos) == 902
        yield obra.pk, almacenista.pk, [concepto.pk for concepto in conceptos]
        transaction.set_rollback(True)


@pytest.fixture
def novecientos_dos(_novecientos_dos):
    """La obra, su almacenista y los 902 conceptos, recién leídos: tras el rollback de cada prueba,
    un objeto compartido quedaría viejo. Cada prueba dice para cuántos llegó el concreto."""
    obra, almacenista, pks = _novecientos_dos
    leidos = PartidaDeControl.objects.in_bulk(pks)
    yield (
        Obra.objects.get(pk=obra),
        get_user_model().objects.get(pk=almacenista),
        [leidos[pk] for pk in pks],
    )
    salidas.registrar_propuestas("prueba-sin-tope", None)


@pytest.mark.parametrize(
    ("cuantos", "aviso"),
    [
        (900, None),
        (
            901,
            "1 partida más de sus requisiciones no sale en esta captura: dales salida con "
            "«Agregar otra partida».",
        ),
        (
            902,
            "2 partidas más de sus requisiciones no salen en esta captura: dales salida con "
            "«Agregar otra partida».",
        ),
    ],
    ids=["900", "901", "902"],
)
def test_la_captura_trae_a_lo_mas_900_conceptos(client, novecientos_dos, cuantos, aviso):
    obra, almacenista, conceptos = novecientos_dos
    salidas.registrar_propuestas("prueba-sin-tope", lambda insumo: conceptos[:cuantos])

    html = _captura(client, obra, almacenista)

    assert len(elementos(html, "[data-concepto]")) == 900
    if aviso is None:
        assert "data-mas-conceptos" not in html
    else:
        assert texto(elemento(html, "[data-mas-conceptos]")) == aviso
