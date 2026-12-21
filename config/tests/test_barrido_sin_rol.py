"""El barrido de permisos sin rol (`config.tests.barrido`): quien tiene sesión pero ningún rol
en ninguna obra recibe 403 o 404 en toda ruta de una obra o de General, con GET y con POST vacío
(o 405, si la ruta no acepta el método). Solo las de `DE_CUALQUIERA` le contestan, por ser de
cualquier persona con sesión.
"""

import pytest
from django.urls import reverse

from config.tests.barrido import DE_CUALQUIERA, NO_ABRE, pedir, rutas

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("ruta", [r for r in rutas() if r not in DE_CUALQUIERA])
def test_sin_rol_cada_ruta_contesta_403_o_404(barrido, ruta):
    sin_rol = barrido.cliente(barrido.sin_rol)
    fallas = [
        f"{metodo} {url}: {respuesta.estado} {respuesta.location}"
        for metodo, url in barrido.peticiones(ruta)
        if (respuesta := pedir(sin_rol, metodo, url)).estado not in NO_ABRE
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
