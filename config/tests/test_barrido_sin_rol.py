"""El barrido de permisos sin rol (`config.tests.barrido`): quien tiene sesión pero ningún rol
en ninguna obra recibe 403 o 404 en toda ruta de una obra o de General, con GET y con POST vacío.
Un 405 (la ruta no acepta el método) vale solo si con el otro método contesta 403 o 404
(`barrido.no_abre`). Solo las de `DE_CUALQUIERA` le contestan, por ser de cualquier persona con
sesión.
"""

import pytest
from django.urls import reverse

from config.tests.barrido import DE_CUALQUIERA, no_abre, pedir, rutas

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("ruta", [r for r in rutas() if r not in DE_CUALQUIERA])
def test_sin_rol_cada_ruta_contesta_403_o_404(barrido, ruta):
    sin_rol = barrido.cliente(barrido.sin_rol)
    fallas = [
        f"{metodo} {url}: {respuesta.estado} {respuesta.location}"
        for metodo, url in barrido.peticiones(ruta)
        if not no_abre(sin_rol, metodo, url, respuesta := pedir(sin_rol, metodo, url))
    ]

    assert not fallas, fallas


def test_sin_rol_abre_su_casa_y_no_los_pedidos_de_arboleda(barrido):
    sin_rol = barrido.cliente(barrido.sin_rol)
    pedidos = reverse("compras:pedidos", args=[barrido.b.pk])
    pedido = reverse("compras:pedido", args=[barrido.pedido.pk])

    assert pedir(sin_rol, "GET", reverse("inicio")).estado == 200  # control: sí tiene sesión
    assert pedir(sin_rol, "GET", pedidos).estado == 403
    assert pedir(sin_rol, "GET", pedido).estado == 403
    # Control: quien tiene todo en Arboleda sí los abre.
    assert pedir(barrido.cliente(barrido.con_todo), "GET", pedido).estado == 200


def test_un_405_vale_solo_si_con_el_otro_metodo_tampoco_abre(barrido):
    """Control de `no_abre`: el catálogo de unidades de un insumo solo se pide con GET. Con POST,
    los dos reciben 405; con GET, quien no tiene rol recibe 403 y quien tiene todo en Arboleda, la
    respuesta: el 405 de él no cuenta como que no abre."""
    url = barrido.paginas["almacen:catalogo_de_unidades"][0]
    sin_rol, con_todo = barrido.cliente(barrido.sin_rol), barrido.cliente(barrido.con_todo)

    del_sin_rol, de_quien_tiene_todo = pedir(sin_rol, "POST", url), pedir(con_todo, "POST", url)

    assert (del_sin_rol.estado, de_quien_tiene_todo.estado) == (405, 405)
    assert no_abre(sin_rol, "POST", url, del_sin_rol)
    assert pedir(con_todo, "GET", url).estado == 200
    assert not no_abre(con_todo, "POST", url, de_quien_tiene_todo)
