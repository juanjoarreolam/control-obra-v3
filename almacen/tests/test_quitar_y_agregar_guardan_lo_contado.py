"""«Quitar» y «Agregar insumo» en la captura del conteo envían su formulario: el servidor guarda
lo que llega como «Guardar» y después quita el renglón o lleva a «Agregar al conteo». Lo
tecleado en el renglón que se quita no se lee; lo que no se puede guardar en otro renglón se
avisa con los mensajes de «Guardar» y la acción sigue. Si otra persona cambió lo mismo mientras
tanto: `test_quitar_y_agregar_en_el_conteo_abierto_antes.py`.

Un conteo de Arboleda sin nada guardado, con el cemento, la arena y la malla."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import conteos, unidades
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elementos
from tests.enviados import IDS_CON_NO_EXISTE, NO_SON_PK

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def _conteo_de_tres(obra, quien):
    """El conteo de las pruebas de «Quitar» y «Agregar insumo», también las de navegador."""
    conteo = conteos.crear(quien, obra)
    for clave, unidad in (("MAT-CEM", "ton"), ("MAT-ARE", "m3"), ("MAT-MAL", "m2")):
        conteos.agregar(conteo.creado_por, conteo, _insumo(obra, clave, unidad))
    return conteo


@pytest.fixture
def conteo(arboleda, almacenista):
    return _conteo_de_tres(arboleda, almacenista)


def _renglones(conteo):
    return [conteo.renglones.get(insumo__clave=c) for c in ("MAT-CEM", "MAT-ARE", "MAT-MAL")]


def _mensajes(respuesta):
    return elementos(respuesta.content.decode(), "[data-mensaje]")


# El pk que manda el navegador (tarjeta 10 de la revisión del 9 dic 2026): lo que no es un pk
# da 404, como un pk que no existe, y no un error 500.


@pytest.mark.parametrize("malo", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_quitar_un_renglon_que_no_es_un_pk_da_404(client, conteo, almacenista, malo):
    cemento, _arena, malla = _renglones(conteo)
    client.force_login(almacenista)
    url = reverse("almacen:conteo", args=[conteo.pk])

    assert client.post(url, {f"c-{cemento.pk}": "9", "quitar": malo}).status_code == 404
    assert conteo.renglones.filter(pk=malla.pk).exists()
    # Control: el renglón del conteo se quita.
    assert client.post(url, {"quitar": malla.pk}).status_code == 302
    assert not conteo.renglones.filter(pk=malla.pk).exists()


@pytest.mark.parametrize("malo", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_agregar_un_insumo_que_no_es_un_pk_da_404(client, arboleda, conteo, almacenista, malo):
    varilla = _insumo(arboleda, "MAT-VAR", "kg")
    client.force_login(almacenista)
    url = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    assert client.post(url, {"insumo": malo}).status_code == 404
    # Control: el insumo de la obra se agrega.
    assert client.post(url, {"insumo": varilla.pk}).status_code == 302
    assert conteo.renglones.filter(insumo=varilla).exists()


def test_quitar_no_lee_lo_tecleado_en_el_renglon_que_se_quita(client, conteo, almacenista):
    cemento, _arena, malla = _renglones(conteo)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {f"c-{cemento.pk}": "9", f"c-{malla.pk}": "abc", "quitar": malla.pk},
        follow=True,
    )

    assert not conteo.renglones.filter(pk=malla.pk).exists()
    assert _mensajes(respuesta) == []
    # Control: lo demás sí se leyó y se guardó.
    cemento.refresh_from_db()
    assert cemento.contado == D("9")


def test_quitar_guarda_los_demas_y_avisa_lo_que_no_se_pudo(client, conteo, almacenista):
    cemento, arena, malla = _renglones(conteo)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {f"c-{cemento.pk}": "9", f"c-{arena.pk}": "abc", f"c-{malla.pk}": "", "quitar": malla.pk},
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == conteos.enlace(conteo)
    assert not conteo.renglones.filter(pk=malla.pk).exists()
    cemento.refresh_from_db()
    arena.refresh_from_db()
    assert (cemento.contado, arena.contado) == (D("9"), None)
    mensajes = _mensajes(respuesta)
    assert len(mensajes) == 1
    assert "Insumo MAT-ARE: «abc» no es una cantidad." in mensajes[0]


def test_quitar_y_agregar_insumo_guardan_lo_contado_en_la_unidad_elegida(
    client, conteo, almacenista
):
    cemento, arena, malla = _renglones(conteo)
    kilo = unidades.definir(almacenista, cemento.insumo, "kilo", D("0.001"))
    lata = unidades.definir(almacenista, arena.insumo, "lata", D("0.019"))
    url = reverse("almacen:conteo", args=[conteo.pk])
    client.force_login(almacenista)

    client.post(url, {f"c-{cemento.pk}": "9500", f"u-{cemento.pk}": kilo.pk, "quitar": malla.pk})
    client.post(url, {f"c-{arena.pk}": "100", f"u-{arena.pk}": lata.pk, "accion": "agregar"})

    cemento.refresh_from_db()
    arena.refresh_from_db()
    assert (cemento.contado, cemento.unidad, cemento.contado_en_opus) == (
        D("9500"),
        "kilo",
        D("9.5"),
    )
    assert (arena.contado, arena.unidad, arena.contado_en_opus) == (D("100"), "lata", D("1.9"))
    assert not conteo.renglones.filter(pk=malla.pk).exists()


def test_agregar_insumo_guarda_lo_contado_y_lleva_a_agregar(client, conteo, almacenista):
    cemento, arena, malla = _renglones(conteo)
    client.force_login(almacenista)

    respuesta = client.post(
        reverse("almacen:conteo", args=[conteo.pk]),
        {f"c-{cemento.pk}": "9", f"c-{arena.pk}": "abc", f"c-{malla.pk}": "", "accion": "agregar"},
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == reverse("almacen:agregar_al_conteo", args=[conteo.pk])
    cemento.refresh_from_db()
    arena.refresh_from_db()
    assert (cemento.contado, arena.contado) == (D("9"), None)
    assert conteo.renglones.count() == 3
    mensajes = _mensajes(respuesta)
    assert len(mensajes) == 1
    assert "Insumo MAT-ARE: «abc» no es una cantidad." in mensajes[0]
