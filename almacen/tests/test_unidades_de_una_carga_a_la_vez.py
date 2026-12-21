"""Otra persona agrega un nombre al catálogo de unidades mientras una carga da de alta sus
unidades (`unidades.definir_varias`), con transacciones reales: la carga espera a que la otra
termine, usa su nombre del catálogo y da de alta sus unidades. No toma candados (ADR 0010): lo que
espera es el nombre, que no se repite.

La primera se detiene con su nombre ya agregado y sin confirmar; la carga corre en otro hilo con
su propia conexión."""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import unidades
from almacen.models import CambioDeUnidadDeCompra, NombreDeUnidad
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_la_carga_usa_el_nombre_que_otra_persona_agrega_al_catalogo_a_la_vez(monkeypatch):
    arboleda = crear_obra("Arboleda")
    compras, otra = crear_usuario("compras"), crear_usuario("otra")
    cemento = _insumo(arboleda, "MAT-CEM", "ton")
    agregado = hilos.detener(monkeypatch, unidades, "agregar_nombre")

    def agrega_sin_confirmar():
        with transaction.atomic():
            return unidades.agregar_nombre(otra, "Tarima", obra=arboleda)

    agrega, carga = hilos.la_segunda_espera(
        agregado,
        agrega_sin_confirmar,
        lambda: unidades.definir_varias(
            compras, [(cemento, "Costal", D("0.05")), (cemento, "TARIMA.", D("2"))]
        ),
    )

    suyo = agrega.resultado()
    costal, tarima = carga.resultado()
    assert tarima.del_catalogo == suyo
    assert (costal.nombre, tarima.nombre) == ("Costal", "Tarima")
    assert NombreDeUnidad.objects.get(normalizado="TARIMA").agregado_por == otra
    assert [str(u) for u in unidades.de(cemento)] == ["1 Costal = 0.05 ton", "1 Tarima = 2 ton"]
    assert [c.descripcion for c in CambioDeUnidadDeCompra.objects.order_by("pk")] == [
        "Dio de alta 1 Costal = 0.05 ton.",
        "Dio de alta 1 Tarima = 2 ton.",
    ]
