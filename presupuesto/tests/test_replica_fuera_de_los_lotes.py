"""La réplica que una versión deja fuera de los lotes queda pendiente para control de obra, como
la clave (enmienda del 2026-11-11 al ADR 0011, #486): la revisión antes de publicar la nombra, sin
bloquear (ADR 0005), y «Por revisar» la lista con su porqué hasta que control de obra la quite o una
versión la regrese a su lote.

El escenario: Muros y Cimentación elegidas en el Edificio 1, la rama modelo, con réplicas en el 2
y en el 3; `arriba_de_los_lotes(13)` sube la Cimentación del Edificio 2 arriba de los lotes."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import (
    administrador_que_publica,
    archivo_sintetico,
    arriba_de_los_lotes,
    pantalla_de_partidas,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def presupuesto():
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", presupuesto.obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])
    return presupuesto


def _revisar_y_publicar(client, presupuesto, contenido) -> str:
    """Revisa y publica el archivo como el administrador: el HTML de la revisión."""
    administrador = administrador_que_publica()
    archivo = subir(administrador, presupuesto.obra, "version.json.gz", contenido)
    url = reverse("presupuesto:revisar", args=[archivo.pk])
    client.force_login(administrador)
    revision = client.get(url).text
    assert client.post(url, {}, follow=True).status_code == 200
    return revision


def _pendientes(client, presupuesto) -> str:
    """La sección «Por revisar» de la pantalla de partidas, como control de obra."""
    client.force_login(get_user_model().objects.get(username="control"))
    return elemento(client.get(pantalla_de_partidas(presupuesto)).text, "[data-pendientes]")


def test_la_revision_nombra_la_replica_que_queda_fuera_y_pendientes_la_lista_con_su_porque(
    client, presupuesto
):
    replica, del_3 = partida_de_opus(13), partida_de_opus(33)
    control = get_user_model().objects.get(username="control")
    partidas.etiquetar(control, presupuesto, {partida_de_opus(23): "N3"})  # y a sus réplicas

    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))
    html = _pendientes(client, presupuesto)

    seccion = elemento(revision, "[data-fuera-de-los-lotes]")
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert "No impide publicar: quedará pendiente para control de obra" in seccion
    assert "Cimentación · Entrega de Edificio 2" in seccion
    # Control: la réplica del 3 no sale en la revisión, ni nadie como de la rama modelo (en su
    # parte de esta sección sale la de la rama modelo que sube: la prueba siguiente).
    assert "Edificio 3" not in seccion
    assert "data-fuera-de-la-rama-modelo" not in revision
    fuera = elemento(html, "[data-fuera-de-los-lotes]")
    assert "1 partida de control quedó fuera de los lotes" in fuera
    assert "su avance no se captura" in fuera
    (fila,) = elementos(fuera, "[data-partida]")
    assert f'data-partida="{replica.pk}"' in fila.split(">")[0]
    assert "Cimentación" in fila
    assert " ".join(elemento(fila, "[data-ubicacion]").split()) == (
        '<td data-ubicacion data-etiqueta="Ubicación">Fuera de los lotes · N3</td>'
    )
    # Control: la del 3 sigue en su lote y no queda pendiente; tampoco sale de la rama modelo.
    assert f'data-partida="{del_3.pk}"' not in html
    assert "data-fuera-de-la-rama-modelo" not in html
    assert vigente.pendientes([replica, del_3]) == {replica.pk}


def test_la_de_la_rama_modelo_que_sube_no_sale_entre_las_replicas(client, presupuesto):
    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(23))

    html = _pendientes(client, presupuesto)

    # La que sube es la de la rama modelo: va en su parte de las que quedan fuera de los lotes, no
    # con las réplicas ni entre las que salen de la rama modelo, y no se nombra dos veces (#730).
    seccion = elemento(revision, "[data-fuera-de-los-lotes]")
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert "Cimentación · Entrega de Edificio 1" in elemento(seccion, "[data-de-la-rama-sin-lote]")
    assert "data-demas-sin-lote" not in revision
    assert "data-fuera-de-la-rama-modelo" not in revision
    assert "data-fuera-de-los-lotes" not in html
    # En «Por revisar», la de la rama modelo que manda en su posición va en su lista (#729).
    assert "1 partida de control de la rama modelo quedó fuera de los lotes" in elemento(
        html, "[data-de-la-rama-sin-lote]"
    )
    assert "data-fuera-de-la-rama-modelo" not in html


def test_otra_version_no_vuelve_a_nombrar_la_que_ya_quedo_fuera(client, presupuesto):
    _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))

    # La del 2 sigue fuera y ahora sube también la del 3.
    revision = _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13, 33))

    seccion = elemento(revision, "[data-fuera-de-los-lotes]")
    assert "1 partida de control queda fuera de los lotes" in seccion
    assert "Cimentación · Entrega de Edificio 3" in seccion
    assert "Edificio 2" not in seccion
    # «Por revisar» sí las lista a las dos.
    fuera = elemento(_pendientes(client, presupuesto), "[data-fuera-de-los-lotes]")
    assert len(elementos(fuera, "[data-partida]")) == 2


def test_la_que_quedo_fuera_deja_de_estar_pendiente_si_una_version_la_regresa_a_su_lote(
    client, presupuesto
):
    replica = partida_de_opus(13)
    _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))
    assert vigente.pendientes([replica]) == {replica.pk}

    _revisar_y_publicar(client, presupuesto, archivo_sintetico())

    assert vigente.pendientes([replica]) == set()
    assert "data-fuera-de-los-lotes" not in _pendientes(client, presupuesto)
    # Control: ya tiene lote, el de antes.
    assert partida_de_opus(13).lote.nombre == "Entrega de Edificio 2"


def test_la_que_quedo_fuera_deja_de_estar_pendiente_si_control_de_obra_la_quita(
    client, presupuesto
):
    replica = partida_de_opus(13)
    _revisar_y_publicar(client, presupuesto, arriba_de_los_lotes(13))
    fuera = elemento(_pendientes(client, presupuesto), "[data-fuera-de-los-lotes]")
    (fila,) = elementos(fuera, "[data-partida]")
    assert f'name="quitar" value="{replica.pk}"' in fila
    assert '<form method="post"' in fuera

    respuesta = client.post(pantalla_de_partidas(presupuesto), {"quitar": replica.pk}, follow=True)

    assert "1 partida de control quitada." in elemento(respuesta.text, "[data-mensajes]")
    assert "data-fuera-de-los-lotes" not in elemento(respuesta.text, "[data-pendientes]")
    # Control: la quitada es solo esa; las demás de su posición siguen.
    assert [p.renglon.opus_id for p in vigente.partidas(presupuesto)] == [23, 21, 11, 33, 31]
