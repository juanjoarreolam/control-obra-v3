"""El barrido de permisos desde otra obra (`config.tests.barrido`): quien tiene el rol «Todo» solo
en Real de Minas pide las direcciones de Arboleda que el recorrido abrió, con GET y con POST vacío.

- Solo vale 403 o 404: cualquier 2xx o 302 cuenta como falla. Un 405 (la ruta no acepta el método)
  vale solo si con el otro método contesta 403 o 404 (`barrido.no_abre`). Así sale roja también
  una vista que revise el token del doble envío (ADR 0032) antes que el permiso, que contestaría
  «El formulario caducó» con su pantalla.
- Nada se escribe: ni el historial de cambios ni ninguna otra tabla (`barrido.escrituras`).
- En nada de lo que recibe, ni en las rutas de `GENERALES` y `DE_CUALQUIERA`, aparece Arboleda:
  ni su nombre ni los folios y lotes de sus registros (`Barrido.nombres_de_arboleda`), tampoco
  dentro de un Excel o de un PDF (`barrido.nombres_en`). Control: quien tiene todo en Arboleda los
  lee en las mismas direcciones.
"""

import pytest
from django.urls import reverse

from config.tests.barrido import (
    DE_CUALQUIERA,
    GENERALES,
    PROBADAS_POR_RUTA,
    PROVEEDOR_DEL_PEDIDO,
    escrituras,
    no_abre,
    nombres_en,
    pedir,
    rutas,
)
from obras.models import Obra

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("ruta", rutas())
def test_desde_otra_obra_cada_ruta_de_arboleda_contesta_403_o_404(barrido, ruta):
    intruso = barrido.cliente(barrido.intruso)
    fallas = []
    for metodo, url in barrido.peticiones(ruta):
        respuesta = pedir(intruso, metodo, url, contar=True)
        abre_por_regla = ruta in GENERALES or ruta in DE_CUALQUIERA
        if not abre_por_regla and not no_abre(intruso, metodo, url, respuesta):
            fallas.append(f"{metodo} {url}: {respuesta.estado} {respuesta.location}")
        if ruta not in DE_CUALQUIERA and (respuesta.escribio or respuesta.cambios):
            fallas.append(f"{metodo} {url}: escribió {respuesta.escribio}")
        if nombrados := nombres_en(respuesta, barrido.nombres_de_arboleda):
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
    assert nombres_en(de_quien_tiene_todo, barrido.nombres_de_arboleda)


def test_el_excel_de_pagos_de_general_no_nombra_a_arboleda_desde_otra_obra(barrido):
    """El reporte de pagos en Excel es de General: el intruso lo baja, con lo de Real de Minas. Su
    libro va comprimido, así que se leen sus celdas."""
    excel = reverse("pagos:reporte_excel")

    del_intruso = pedir(barrido.cliente(barrido.intruso), "GET", excel)
    de_quien_tiene_todo = pedir(barrido.cliente(barrido.con_todo), "GET", excel)

    assert (del_intruso.estado, de_quien_tiene_todo.estado) == (200, 200)
    assert "spreadsheet" in del_intruso.tipo
    assert nombres_en(del_intruso, barrido.nombres_de_arboleda) == []
    # Control: en la misma dirección, el libro de quien tiene todo sí nombra a Arboleda y el folio
    # del pedido, que en el cuerpo comprimido no se leen.
    nombrados = nombres_en(de_quien_tiene_todo, barrido.nombres_de_arboleda)
    assert {barrido.b.nombre, barrido.pedido.folio} <= set(nombrados)
    assert barrido.b.nombre not in de_quien_tiene_todo.texto


def test_quien_tiene_todo_lee_los_nombres_de_arboleda_en_lo_que_el_barrido_pide(barrido):
    """Control de `nombres_en`: en las direcciones que el barrido le pide al intruso, quien tiene
    todo en Arboleda sí lee sus nombres, en pantallas, Excel y PDF, y también sus folios y lotes."""
    lo_nombran = {}
    for ruta, urls in barrido.paginas.items():
        for url in urls[:PROBADAS_POR_RUTA]:
            if nombrados := nombres_en(barrido.de_quien_todo[url], barrido.nombres_de_arboleda):
                lo_nombran.setdefault(ruta, set()).update(nombrados)

    assert len(lo_nombran) > 100
    for ruta in ("pagos:reporte_excel", "compras:pdf_del_pedido", "reportes:obra_excel"):
        assert barrido.b.nombre in lo_nombran[ruta], ruta
    nombrados = set().union(*lo_nombran.values())
    assert {"COD-7", "R-1", "B-1", "C-1", "Entrega de Edificio 1"} <= nombrados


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
