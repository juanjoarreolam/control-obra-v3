"""Pantalla de existencias del almacén de una obra: en unidad de Opus y, al lado, en una unidad
de compra, con su costo para quien ve costos. En qué unidad arranca cada insumo, «Ver en» y
«Otra unidad…»: `test_existencias_en_otra_unidad.py`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, unidades
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


def test_quien_ve_el_almacen_ve_las_existencias_sin_costos(client):
    arboleda = crear_obra()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    cemento = _insumo(arboleda)
    libro.registrar_entrada(
        cemento,
        Cantidad(D("3.5")),
        costo_unitario=D("98765.43"),
        origen=arboleda,
        quien=almacenista,
    )
    client.force_login(almacenista)

    respuesta = client.get(reverse("almacen:existencias", args=[arboleda.pk]))

    assert respuesta.status_code == 200
    fila = " ".join(elemento(respuesta.content.decode(), f"#insumo-{cemento.pk}").split())
    assert "MAT-CEM" in fila and "3.5 ton" in fila
    assert not muestra_monto(respuesta, D("98765.43"))


def test_quien_no_ve_el_almacen_de_la_obra_no_entra(client):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    almacenista_de_alameda = crear_usuario("almacenista")
    asignar(almacenista_de_alameda, "almacenista", alameda)
    client.force_login(almacenista_de_alameda)

    assert client.get(reverse("almacen:existencias", args=[arboleda.pk])).status_code == 403


def _cemento_con_existencia(obra, quien, toneladas="3.5", costo="4020"):
    cemento = _insumo(obra)
    libro.registrar_entrada(
        cemento, Cantidad(D(toneladas)), costo_unitario=D(costo), origen=obra, quien=quien
    )
    return cemento


def _texto(respuesta) -> str:
    return " ".join(respuesta.content.decode().split())


def test_quien_ve_costos_ve_el_costo_promedio_y_el_almacenista_no(client):
    arboleda = crear_obra()
    compras, almacenista = crear_usuario("compras"), crear_usuario("almacenista")
    asignar(compras, "compras", arboleda)
    asignar(almacenista, "almacenista", arboleda)
    cemento = _cemento_con_existencia(arboleda, almacenista, toneladas="2", costo="3900")
    libro.registrar_entrada(
        cemento, Cantidad(D("3")), costo_unitario=D("4100"), origen=arboleda, quien=almacenista
    )
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    url = reverse("almacen:existencias", args=[arboleda.pk]) + f"?u-{cemento.pk}={saco.pk}"

    client.force_login(compras)
    texto = _texto(client.get(url))
    assert muestra_monto(texto, D("4020"))  # (2 × 3,900 + 3 × 4,100) / 5, por tonelada
    assert muestra_monto(texto, D("201"))  # por saco
    assert muestra_monto(texto, D("20100"))  # 5 toneladas
    client.force_login(almacenista)
    texto = _texto(client.get(url))
    assert "5 ton · 100 saco" in texto
    assert not muestra_monto(texto, D("4020"))
    assert not muestra_monto(texto, D("20100"))


def test_la_existencia_en_la_unidad_de_compra_es_la_del_libro(client):
    """De 1 ton salen 1.5 «bolsitas» de 0.3333333333 ton (0.49999999995 → 0.5 ton): quedan
    0.5 ton, que en bolsitas son 1.50000000015; el costo de 4,000 por ton es 1,333.33 por
    bolsita."""
    arboleda = crear_obra()
    compras = crear_usuario("compras")
    asignar(compras, "compras", arboleda)
    cemento = _cemento_con_existencia(arboleda, compras, toneladas="1", costo="4000")
    bolsita = unidades.definir(compras, cemento, "bolsita", D("0.3333333333"))
    libro.registrar_salida(
        cemento,
        unidades.Cantidad(D("1.5"), unidades.Unidad("bolsita", D("0.3333333333"))),
        origen=arboleda,
        quien=compras,
    )
    client.force_login(compras)

    url = reverse("almacen:existencias", args=[arboleda.pk])
    texto = _texto(client.get(url, {f"u-{cemento.pk}": bolsita.pk}))

    assert libro.existencia(cemento) == D("0.5")
    assert "0.5 ton · 1.5 bolsita" in texto
    assert muestra_monto(texto, D("1333.33"))  # por bolsita
