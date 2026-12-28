"""«Requisiciones» y «Bolsa de la obra» en páginas de 100, como «Pedidos de la obra»: el encabezado
dice cuántas hay en total y lo más viejo sigue a la mano en la última página, con lo que ahí se
puede hacer. La obra Arboleda, con 101 de cada una: R-1 a R-101 y B-1 a B-101."""

import re

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import views
from compras.models import ArticuloDeLaBolsa, EstadoDeRequisicion, Requisicion
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CIENTO_UNO = range(1, 102)


@pytest.fixture
def g():
    return arboleda()


def _enviar(g, quien, numeros) -> None:
    Requisicion.objects.bulk_create(
        Requisicion(
            obra=g.obra,
            numero=n,
            pedida_por=quien,
            estado=EstadoDeRequisicion.ENVIADA,
            enviada_en=timezone.now(),
        )
        for n in numeros
    )


def _pedir_a_la_bolsa(g, numeros) -> None:
    ArticuloDeLaBolsa.objects.bulk_create(
        ArticuloDeLaBolsa(
            obra=g.obra,
            numero=n,
            pedido_por=g.residente,
            descripcion=f"Pala {n}",
            unidad="pza",
            cantidad=2,
        )
        for n in numeros
    )


def _abrir(client, quien, nombre: str, obra, pagina=None) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse(nombre, args=[obra.pk]), {} if pagina is None else {"pagina": pagina}
    )
    assert respuesta.status_code == 200
    return respuesta.text


def _folios(pantalla: str, marca: str) -> list[str]:
    return [
        re.search(rf'{marca}="([^"]+)"', renglon).group(1)
        for renglon in elementos(pantalla, f"[{marca}]")
    ]


def _pie(pantalla: str) -> str:
    return texto(elemento(pantalla, "[data-paginas]"))


def test_las_enviadas_van_en_paginas_y_la_mas_vieja_queda_en_la_ultima(client, g):
    _enviar(g, g.residente, CIENTO_UNO)

    primera = _abrir(client, g.compras, "compras:requisiciones", g.obra)
    segunda = _abrir(client, g.compras, "compras:requisiciones", g.obra, 2)

    assert views.REQUISICIONES_POR_PAGINA == 100
    assert _folios(primera, "data-enviada") == [f"R-{n}" for n in range(101, 1, -1)]
    assert _folios(segunda, "data-enviada") == ["R-1"]
    for pantalla in (primera, segunda):
        assert texto(elemento(pantalla, "[data-cuenta-de-enviadas]")) == "101"
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert _pie(segunda) == "Más recientes Página 2 de 2"


def test_quien_solo_ve_las_suyas_cuenta_y_pagina_las_suyas(client, g):
    otro = con_rol(
        crear_administrador(), crear_usuario("otro"), g.obra, Accion.EDITAR_REQUISICIONES
    )
    _enviar(g, g.residente, range(1, 100))
    _enviar(g, otro, (100, 101))

    suyas = _abrir(client, otro, "compras:requisiciones", g.obra)

    assert _folios(suyas, "data-enviada") == ["R-101", "R-100"]
    assert texto(elemento(suyas, "[data-cuenta-de-enviadas]")) == "2"
    assert not elementos(suyas, "[data-paginas]")


def test_lo_pedido_a_la_bolsa_va_en_paginas_y_el_mas_viejo_conserva_sus_botones(client, g):
    _pedir_a_la_bolsa(g, CIENTO_UNO)

    primera = _abrir(client, g.residente, "compras:bolsa", g.obra)
    segunda = _abrir(client, g.residente, "compras:bolsa", g.obra, 2)

    assert views.ARTICULOS_POR_PAGINA == 100
    assert _folios(primera, "data-articulo") == [f"B-{n}" for n in range(101, 1, -1)]
    assert _folios(segunda, "data-articulo") == ["B-1"]
    for pantalla in (primera, segunda):
        assert texto(elemento(pantalla, "[data-cuenta-de-articulos]")) == "101"
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    el_mas_viejo = ArticuloDeLaBolsa.objects.get(numero=1)
    cancelar = reverse("compras:cancelar_articulo", args=[el_mas_viejo.pk])
    rechazar = reverse("compras:rechazar_articulo", args=[el_mas_viejo.pk])
    assert cancelar in elemento(segunda, "[data-articulo=B-1]")
    de_compras = _abrir(client, g.compras, "compras:bolsa", g.obra, 2)
    assert rechazar in elemento(de_compras, "[data-articulo=B-1]")


def test_tras_un_error_al_pedir_las_paginas_llevan_a_la_bolsa(client, g):
    """El formulario se envía a otra dirección, que no se abre: las ligas llevan la de la bolsa."""
    _pedir_a_la_bolsa(g, CIENTO_UNO)
    client.force_login(g.residente)

    con_error = client.post(reverse("compras:pedir_a_la_bolsa", args=[g.obra.pk]), {}).text

    assert "errorlist" in elemento(con_error, "[data-pedir]")
    liga = re.search(r'href="([^"]+)"', elemento(con_error, "[data-paginas]")).group(1)
    siguiente = client.get(liga)
    assert siguiente.status_code == 200
    assert _folios(siguiente.text, "data-articulo") == ["B-1"]
