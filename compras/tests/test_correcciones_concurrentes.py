"""Proponer una corrección de factor mientras el administrador autoriza o rechaza la pendiente de
la misma unidad (ADR 0010): las dos toman primero la unidad y luego la corrección, así que una
espera a la otra sin deadlock.

La prueba tiene tomada la unidad mientras llegan: proponer llega primero y la espera; autorizar
(o rechazar) llega detrás. Al soltarla, proponer reemplaza la pendiente y la de autorizar ya no
está pendiente. Si autorizar tomara antes la corrección, proponer, ya con la unidad, la esperaría
y autorizar esperaría la unidad: deadlock.
"""

from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import unidades
from almacen.models import EstadoDeCorreccion, UnidadDeCompra
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DE_45_KG = D("0.0222222222")
DE_40_KG = D("0.025")


@pytest.fixture
def g():
    return arboleda(obra="Arboleda")


@pytest.fixture
def kilo(g):
    return unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))


@pytest.fixture
def pendiente(g, kilo):
    return unidades.proponer(g.compras, kilo, DE_45_KG, "Bulto de 45 kg.", obra=g.obra)


@pytest.mark.parametrize(
    "resolver",
    [
        lambda admin, correccion, obra: unidades.autorizar(admin, correccion, obra=obra),
        lambda admin, correccion, obra: unidades.rechazar(admin, correccion, "No.", obra=obra),
    ],
    ids=["autorizar", "rechazar"],
)
def test_proponer_mientras_se_resuelve_la_pendiente_no_queda_en_deadlock(
    g, kilo, pendiente, resolver
):
    admin = crear_administrador()

    with transaction.atomic():
        UnidadDeCompra.objects.select_for_update(of=("self",)).get(pk=kilo.pk)
        propuesta = hilos.en_otro_hilo(
            lambda: unidades.proponer(g.compras, kilo, DE_40_KG, "Bulto de 40 kg.", obra=g.obra)
        )
        hilos.esperan_un_candado(1)  # proponer espera la unidad
        resuelta = hilos.en_otro_hilo(lambda: resolver(admin, pendiente, g.obra))
        hilos.esperan_un_candado(2)  # autorizar también, detrás

    nueva = propuesta.resultado()
    with pytest.raises(unidades.UnidadRechazada, match="reemplazada"):
        resuelta.resultado()
    pendiente.refresh_from_db()
    kilo.refresh_from_db()
    assert pendiente.estado == EstadoDeCorreccion.REEMPLAZADA
    assert unidades.pendiente(kilo) == nueva
    assert kilo.factor == D("0.02")
