"""Otra persona da de alta un proveedor mientras una carga da de alta los suyos
(`proveedores.obtener_o_dar_de_alta_varios`), con transacciones reales: la carga espera a que la
otra termine, se queda con su proveedor y da de alta los demás. No toma candados (ADR 0010): lo
que espera es el nombre, que no se repite.

La primera se detiene con su proveedor ya dado de alta y sin confirmar; la carga corre en otro
hilo con su propia conexión."""

import pytest
from django.db import transaction

from compras import proveedores
from compras.models import Proveedor
from obras.tests.utiles import crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_la_carga_usa_el_proveedor_que_otra_persona_da_de_alta_a_la_vez(monkeypatch):
    compras, otra = crear_usuario("compras"), crear_usuario("otra")
    dado_de_alta = hilos.detener(monkeypatch, proveedores, "dar_de_alta")

    def alta_sin_confirmar():
        with transaction.atomic():
            return proveedores.dar_de_alta(otra, "Cementos del Norte")

    alta, carga = hilos.la_segunda_espera(
        dado_de_alta,
        alta_sin_confirmar,
        lambda: proveedores.obtener_o_dar_de_alta_varios(
            compras, ["Aceros del Sur", "CEMENTOS DEL NORTE", "Ferretería El Clavo"]
        ),
    )

    suyo = alta.resultado()
    juntos = carga.resultado()
    assert juntos["CEMENTOS DEL NORTE"] == suyo
    assert [(p.nombre, p.dado_de_alta_por) for p in Proveedor.objects.order_by("nombre")] == [
        ("Aceros del Sur", compras),
        ("Cementos del Norte", otra),
        ("Ferretería El Clavo", compras),
    ]
    assert [juntos[n].nombre for n in juntos] == [
        "Aceros del Sur",
        "Cementos del Norte",
        "Ferretería El Clavo",
    ]
