"""Dos almacenes no toman el mismo nombre a la vez, aunque uno lo escriba en mayúsculas: la pregunta
de `almacenes` no ve lo que otro todavía no confirma, así que lo detiene la base."""

import pytest
from django.db import transaction

from almacen import almacenes
from almacen.models import Almacen
from cuentas import historial
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def ines():
    return crear_administrador("ines")


def _nombres() -> set[str]:
    return set(Almacen.objects.values_list("nombre", flat=True))


@pytest.mark.parametrize("escrito", ["Cumbres", "CUMBRES"])
def test_al_cambiar_dos_nombres_por_el_mismo_el_segundo_se_rechaza(ines, monkeypatch, escrito):
    norte, sur = (almacenes.de(crear_obra(nombre)) for nombre in ("Torre Norte", "Torre Sur"))
    al_renombrar = hilos.detener(monkeypatch, historial, "registrar_cambio")

    uno, otro = hilos.la_segunda_espera(
        al_renombrar,
        lambda: almacenes.renombrar(ines, norte, "Cumbres"),
        lambda: almacenes.renombrar(ines, sur, escrito),
    )

    uno.resultado()
    with pytest.raises(almacenes.AlmacenRechazado, match=f"se llama «{escrito}»"):
        otro.resultado()
    assert _nombres() == {"Cumbres", "Torre Sur"}


def test_dos_obras_que_se_llaman_casi_igual_nacen_a_la_vez_cada_una_con_su_almacen(monkeypatch):
    """La segunda no lo ve tomado y lo detiene la base: su almacén lleva el siguiente libre."""
    al_nacer = hilos.detener(monkeypatch, almacenes, "nace_con")
    dar_de_alta = transaction.atomic(crear_obra)

    una, otra = hilos.la_segunda_espera(
        al_nacer, lambda: dar_de_alta("Cumbres"), lambda: dar_de_alta("CUMBRES")
    )

    assert almacenes.de(una.resultado()).nombre == "Cumbres"
    assert almacenes.de(otra.resultado()).nombre == "CUMBRES (2)"


def test_renombrar_la_obra_mientras_otro_toma_ese_nombre_deja_el_siguiente_libre(ines, monkeypatch):
    norte, sur = crear_obra("Torre Norte"), crear_obra("Torre Sur")
    al_renombrar = hilos.detener(monkeypatch, historial, "registrar_cambio")
    Obra.objects.filter(pk=sur.pk).update(nombre="CUMBRES")

    uno, otro = hilos.la_segunda_espera(
        al_renombrar,
        lambda: almacenes.renombrar(ines, almacenes.de(norte), "Cumbres"),
        lambda: almacenes.renombrar_con_la_obra(sur.pk, "Torre Sur"),
    )

    uno.resultado()
    otro.resultado()
    assert _nombres() == {"Cumbres", "CUMBRES (2)"}
