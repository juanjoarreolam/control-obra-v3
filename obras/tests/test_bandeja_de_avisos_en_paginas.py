"""La bandeja de avisos va en páginas de 100 (`templates/_paginas.html`, el mismo pie de «Pedidos
de la obra»), del más nuevo al más viejo; la cifra del título cuenta todos los sin leer."""

import datetime

import pytest
from django.urls import reverse
from django.utils import timezone

from obras import avisos
from obras.models import Aviso, AvisoRecibido
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.elementos import texto as lo_que_dice

pytestmark = pytest.mark.django_db

INICIO = timezone.make_aware(datetime.datetime(2026, 1, 1, 12))


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def residente(arboleda):
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", arboleda)
    return usuario


def _avisos(obra, usuario, cuantos, prefijo="Aviso"):
    """`cuantos` avisos para `usuario`; «Aviso 1» es el más viejo. Se crean en otro orden que
    su fecha (37 y `cuantos` primos entre sí), para que el orden por pk no pase por el de fecha.
    Devuelve sus textos del más nuevo al más viejo."""
    creados = Aviso.objects.bulk_create(
        Aviso(obra=obra, texto="", enlace="/destino/") for _ in range(cuantos)
    )
    for i, aviso in enumerate(creados):
        orden = (37 * i) % cuantos  # 0: el más viejo
        aviso.creado_en = INICIO + datetime.timedelta(hours=orden)
        aviso.texto = f"{prefijo} {orden + 1}"
    Aviso.objects.bulk_update(creados, ["creado_en", "texto"])
    AvisoRecibido.objects.bulk_create(AvisoRecibido(aviso=a, usuario=usuario) for a in creados)
    return [f"{prefijo} {n}" for n in range(cuantos, 0, -1)]


def _pagina(client, pagina=None):
    url = reverse("obras:avisos")
    return client.get(f"{url}?pagina={pagina}" if pagina else url).text


def _textos(pantalla):
    tabla = elemento(pantalla, "[data-bandeja-de-avisos]")
    return [
        lo_que_dice(elemento(renglon, "[data-texto-del-aviso]"))
        for renglon in elementos(tabla, "[data-aviso-recibido]")
    ]


def _pie(pantalla):
    return lo_que_dice(elemento(pantalla, "[data-paginas]"))


def _cifra(pantalla):
    """La cifra junto al título: la que se ve y lo que oye el lector de pantalla."""
    return (
        lo_que_dice(elemento(pantalla, "[data-cifra-del-titulo]")),
        lo_que_dice(elemento(pantalla, "[data-avisos-sin-leer]")),
    )


def test_140_avisos_van_en_dos_paginas_de_100_y_40_del_mas_nuevo_al_mas_viejo(
    client, arboleda, residente
):
    del_mas_nuevo = _avisos(arboleda, residente, 140)
    client.force_login(residente)

    primera = _pagina(client)
    segunda = _pagina(client, 2)

    assert _textos(primera) == del_mas_nuevo[:100]
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert 'href="?pagina=2">Más antiguos</a>' in elemento(primera, "[data-paginas]")
    assert _textos(segunda) == del_mas_nuevo[100:]
    assert _textos(segunda)[-1] == "Aviso 1"
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert 'href="?pagina=1">Más recientes</a>' in elemento(segunda, "[data-paginas]")


def test_con_100_avisos_no_hay_control_de_paginas(client, arboleda, residente):
    del_mas_nuevo = _avisos(arboleda, residente, 100)
    client.force_login(residente)

    pantalla = _pagina(client)

    assert _textos(pantalla) == del_mas_nuevo
    assert "data-paginas" not in pantalla
    assert "Página 1 de" not in pantalla


def test_con_101_avisos_la_segunda_pagina_trae_el_mas_viejo(client, arboleda, residente):
    del_mas_nuevo = _avisos(arboleda, residente, 101)
    client.force_login(residente)

    primera = _pagina(client)
    segunda = _pagina(client, 2)

    assert _textos(primera) == del_mas_nuevo[:100]
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert _textos(segunda) == ["Aviso 1"]
    assert _pie(segunda) == "Más recientes Página 2 de 2"


@pytest.mark.parametrize("pedida", ["9", "0", "x"])
def test_una_pagina_fuera_de_rango_se_resuelve_como_en_pedidos(client, arboleda, residente, pedida):
    """Como `Paginator.get_page` en «Pedidos de la obra»: un número de más lleva a la última;
    uno que no es número, a la primera; el cero, a la última."""
    del_mas_nuevo = _avisos(arboleda, residente, 140)
    client.force_login(residente)

    pantalla = _pagina(client, pedida)

    if pedida == "x":
        assert _textos(pantalla) == del_mas_nuevo[:100]
        assert _pie(pantalla) == "Página 1 de 2 Más antiguos"
    else:
        assert _textos(pantalla) == del_mas_nuevo[100:]
        assert _pie(pantalla) == "Más recientes Página 2 de 2"


def test_la_cifra_del_titulo_cuenta_todos_los_sin_leer_y_no_los_de_otro(
    client, arboleda, residente
):
    _avisos(arboleda, residente, 140)
    otro = crear_usuario("otro")
    asignar(otro, "residente", arboleda)
    _avisos(arboleda, otro, 3, prefijo="Del otro")
    client.force_login(residente)

    primera = _pagina(client)
    segunda = _pagina(client, 2)

    assert _cifra(primera) == _cifra(segunda) == ("140", "140 sin leer")
    assert "Del otro" not in primera and "Del otro" not in segunda
    # Control: el otro sí ve los suyos, con su cifra.
    client.force_login(otro)
    suya = _pagina(client)
    assert _textos(suya) == ["Del otro 3", "Del otro 2", "Del otro 1"]
    assert _cifra(suya) == ("3", "3 sin leer")


def test_marcar_todo_como_leido_desde_la_primera_pagina_lee_tambien_la_segunda(
    client, arboleda, residente
):
    _avisos(arboleda, residente, 140)
    client.force_login(residente)
    primera = _pagina(client)
    assert lo_que_dice(elemento(primera, "[data-marcar-todo-leido]")) == "Marcar todo como leído"

    client.post(reverse("obras:avisos_leidos"))

    assert avisos.sin_leer(residente) == 0
    segunda = _pagina(client, 2)
    assert len(_textos(segunda)) == 40  # control: siguen ahí
    assert "data-sin-leer" not in segunda
    assert "data-avisos-sin-leer" not in segunda
    assert "data-cifra-del-titulo" not in segunda


def test_abrir_un_aviso_de_la_segunda_pagina_lleva_a_lo_que_avisa_y_lo_deja_leido(
    client, arboleda, residente
):
    _avisos(arboleda, residente, 140)
    client.force_login(residente)
    segunda = _pagina(client, 2)
    tabla = elemento(segunda, "[data-bandeja-de-avisos]")
    renglon = elementos(tabla, "[data-aviso-recibido]")[-1]
    assert lo_que_dice(elemento(renglon, "[data-texto-del-aviso]")) == "Aviso 1"
    (recibido,) = AvisoRecibido.objects.filter(usuario=residente, aviso__texto="Aviso 1")
    assert reverse("obras:aviso", args=[recibido.pk]) in renglon

    respuesta = client.post(reverse("obras:aviso", args=[recibido.pk]))

    assert respuesta.status_code == 302
    assert respuesta.url == "/destino/"
    recibido.refresh_from_db()
    assert recibido.leido_en is not None
    assert _cifra(_pagina(client, 2)) == ("139", "139 sin leer")
