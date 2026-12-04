"""Programar en varios lotes una posición con una partida que una versión de Opus dejó vigente y
sin lote, arriba del nivel de lotificación (#471): no tiene ubicación y no se programa; las de su
posición que siguen en sus lotes, sí. La lista lo dice bajo su nombre (#628). Que la regla la
rechace aunque se mande a mano lo vigila `test_una_pregunta_por_peticion.py`. Hoy es el martes
20/10/2026 (`conftest`)."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    unica_cimentacion_fuera_de_los_lotes,
)
from programa.models import ActividadProgramada
from programa.tests.utiles import programado, semana
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def clave_fuera():
    """Arboleda tras la versión que sube la Cimentación del Edificio 1, la clave de su posición,
    arriba de los lotes: `g.fuera`, que manda sin lote y queda pendiente, y `g.replicas`, las del
    Edificio 2 y del 3, en sus lotes. Muros sigue en sus tres lotes."""
    g = arboleda()
    g.fuera, g.replicas = cimentacion_fuera_de_los_lotes(g.obra, 1)
    return g


def _url(g) -> str:
    return reverse("programa:en_masa", args=[g.presupuesto.pk])


def _programar(client, g, clave: int, n: int, paso: int):
    """La posición de `clave` al `paso` en la semana `n`, en los tres lotes."""
    datos = {
        "lote": [lote.pk for lote in vigente.lotes(g.presupuesto)],
        "semana": semana(n).isoformat(),
        f"paso-{clave}": str(paso),
    }
    return client.post(_url(g), datos, follow=True)


def _renglon(html: str, clave: int) -> str:
    return elemento(elemento(html, "[data-partidas]"), f"[data-partida={clave}]")


def test_la_posicion_cuya_clave_quedo_fuera_dice_que_no_se_programa_y_se_programa_en_sus_lotes(
    client, clave_fuera
):
    g = clave_fuera
    client.force_login(g.residente)

    html = client.get(_url(g)).text
    respuesta = _programar(client, g, g.fuera.pk, 1, 50)

    cimentacion = _renglon(html, g.fuera.pk)
    assert texto(elemento(cimentacion, "[data-nombre]")) == "Cimentación · 2 lotes"
    assert [texto(p) for p in elementos(cimentacion, "[data-fuera-de-los-lotes]")] == [
        "«Cimentación» está fuera de los lotes: no se programa."
    ]
    # Control: la posición sin nada fuera de los lotes, con sus tres y sin el aviso.
    muros = _renglon(html, g.muros(1).pk)
    assert texto(elemento(muros, "[data-nombre]")) == "Muros · 3 lotes"
    assert "data-fuera-de-los-lotes" not in muros
    # Marcados los tres lotes: en el de la que quedó fuera no hay nada que programar.
    assert [programado(p) for p in g.replicas] == [{1: 50}, {1: 50}]
    assert programado(g.fuera, lote=None) == {}
    # Su lote de antes no tiene partida de la posición: ahí no se programó (#629).
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida.",
        "«Cimentación»: no se programó en 1 de 3 lotes. No está en ese lote: Entrega de "
        "Edificio 1.",
    ]


@pytest.fixture
def replica_fuera():
    """Arboleda tras la versión que sube la Cimentación del Edificio 2, una réplica, arriba de los
    lotes: `g.fuera`, que queda pendiente como la clave (#486), y `g.en_sus_lotes`, la clave del
    Edificio 1, que manda, y la réplica del 3."""
    g = arboleda()
    g.fuera, g.en_sus_lotes = cimentacion_fuera_de_los_lotes(g.obra, 2)
    return g


def _guardada(g, partida, lote, n: int, paso: int) -> None:
    """Una actividad guardada con el ORM, sin pasar por las reglas."""
    ActividadProgramada.objects.create(
        obra=g.obra,
        presupuesto=g.presupuesto,
        partida=partida,
        lote=lote,
        semana=semana(n),
        paso=paso,
        capturada_por=g.residente,
    )


def test_la_regla_de_las_semanas_sigue_rechazando_a_la_que_esta_en_su_lote(client, replica_fuera):
    """La réplica del Edificio 3, con lote, tiene guardados 50 % la semana 3; subir la 2 a 75 % la
    dejaría bajando, y se rechaza por eso. La clave del Edificio 1 se programa; la réplica que
    quedó fuera no tiene lote que marcar."""
    g = replica_fuera
    clave, del_3 = g.en_sus_lotes
    _guardada(g, del_3, del_3.lote, 3, 50)
    client.force_login(g.residente)

    respuesta = _programar(client, g, clave.pk, 2, 75)

    assert respuesta.status_code == 200
    assert programado(clave) == {2: 75}
    assert programado(del_3) == {3: 50}
    assert programado(g.fuera, lote=None) == {}
    # El Edificio 2, el de la que quedó fuera, no tiene partida de la posición (#629).
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 02/11/2026: 1 actividad de 1 partida.",
        f"«Cimentación»: no se programó en 2 de 3 lotes. No está en ese lote: Entrega de "
        f"Edificio 2. El programa no baja de una semana a otra: {del_3.lote.nombre}.",
    ]


def test_la_posicion_cuya_unica_partida_quedo_fuera_no_sale_en_la_lista(client):
    """Sin réplicas, la Cimentación del Edificio 1 sube arriba de los lotes: su posición no tiene
    ningún lote que programar y no se ofrece."""
    g = arboleda()
    control = get_user_model().objects.get(username="control")
    unica = unica_cimentacion_fuera_de_los_lotes(g.obra, control)
    client.force_login(g.residente)

    lista = elemento(client.get(_url(g)).text, "[data-partidas]")

    assert [texto(n) for n in elementos(lista, "[data-nombre]")] == ["Muros · 3 lotes"]
    assert f"paso-{unica.pk}" not in lista
