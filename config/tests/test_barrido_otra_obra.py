"""El barrido de permisos desde otra obra (`config.tests.barrido`): quien tiene el rol «Todo» solo
en Real de Minas pide las direcciones de Arboleda que el recorrido abrió, con GET y con POST vacío.

- Solo vale 403 o 404 (o 405, si la ruta no acepta el método): cualquier 2xx o 302 cuenta como
  falla. Así sale roja también una vista que revise el token del doble envío (ADR 0032) antes
  que el permiso, que contestaría «El formulario caducó» con su pantalla.
- Nada se escribe: ni el historial de cambios ni ninguna otra tabla (`barrido.escrituras`).
- En nada de lo que recibe, ni en las rutas de `GENERALES` y `DE_CUALQUIERA`, aparece Arboleda:
  ni su nombre ni los folios de sus pedidos.
"""

import re

import pytest
from django.urls import reverse

from config.tests.barrido import (
    DE_CUALQUIERA,
    GENERALES,
    NO_ABRE,
    PROVEEDOR_DEL_PEDIDO,
    escrituras,
    pedir,
    rutas,
)
from obras.models import Obra

pytestmark = pytest.mark.django_db


def _nombra(texto: str, nombres: list[str]) -> list[str]:
    return [n for n in nombres if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", texto)]


@pytest.mark.parametrize("ruta", rutas())
def test_desde_otra_obra_cada_ruta_de_arboleda_contesta_403_o_404(barrido, ruta):
    intruso = barrido.cliente(barrido.intruso)
    nombres = barrido.nombres_de_arboleda()
    fallas = []
    for metodo, url in barrido.peticiones(ruta):
        respuesta = pedir(intruso, metodo, url, contar=True)
        abre_por_regla = ruta in GENERALES or ruta in DE_CUALQUIERA
        if not abre_por_regla and respuesta.estado not in NO_ABRE:
            fallas.append(f"{metodo} {url}: {respuesta.estado} {respuesta.location}")
        if ruta not in DE_CUALQUIERA and (respuesta.escribio or respuesta.cambios):
            fallas.append(f"{metodo} {url}: escribió {respuesta.escribio}")
        if nombrados := _nombra(respuesta.texto, nombres):
            fallas.append(f"{metodo} {url}: nombra {nombrados}")

    assert not fallas, fallas


def test_desde_otra_obra_el_pedido_de_arboleda_no_se_abre_ni_se_lee(barrido):
    pedido = reverse("compras:pedido", args=[barrido.pedido.pk])

    del_intruso = pedir(barrido.cliente(barrido.intruso), "GET", pedido)
    de_quien_tiene_todo = pedir(barrido.cliente(barrido.con_todo), "GET", pedido)

    assert del_intruso.estado in (403, 404)
    for dato in ("1,800.00", "288.00", "Rosales", barrido.b.nombre, barrido.pedido.folio):
        assert dato not in del_intruso.texto
    # Control: quien tiene todo en las dos obras, en la misma dirección, sí lo lee.
    assert de_quien_tiene_todo.estado == 200
    assert "1,800.00" in de_quien_tiene_todo.texto
    assert PROVEEDOR_DEL_PEDIDO in de_quien_tiene_todo.texto
    assert _nombra(de_quien_tiene_todo.texto, barrido.nombres_de_arboleda())


def test_desde_otra_obra_los_envios_de_arboleda_se_piden_todos(barrido):
    """Control del barrido: los POST vacíos del intruso van a cada acción que el recorrido halló,
    no a una lista vacía."""
    acciones = [u for r, urls in barrido.envios.items() if r not in GENERALES for u in urls]

    assert len(acciones) > 60


def test_el_conteo_de_escrituras_ve_lo_que_se_escribe(barrido):
    """Control de `escrituras`: ve un renglón cambiado dentro de la transacción del archivo."""
    antes = escrituras()

    Obra.objects.filter(pk=barrido.a.pk).update(nombre=barrido.a.nombre)

    assert escrituras().get("obras_obra", 0) == antes.get("obras_obra", 0) + 1
