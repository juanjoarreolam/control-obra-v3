"""Dos administradores corrigen la misma empresa a la vez (ADR 0010, enmienda del 2026-12-23): el
segundo espera al primero (`empresas.bloquear`) y compara lo que mostraba su pantalla con lo que
quedó, no con lo que había al empezar."""

import pytest

from compras import empresas
from cuentas import historial
from cuentas.lo_mostrado import Cambiaron
from obras.tests.utiles import crear_administrador
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

RFC, CORREGIDO = "CAL150311QX2", "CAL150311ZZ9"


@pytest.fixture
def alfa():
    return empresas.dar_de_alta(crear_administrador(), "Constructora Alfa", clave="CA", rfc=RFC)


def _cambia(usuario: str, alfa, **campos):
    """Lo que hace la pantalla de `usuario`, abierta antes de los dos cambios."""
    quien, suya = crear_administrador(usuario), empresas.Empresa.objects.get(pk=alfa.pk)
    abrio = {"nombre": "Constructora Alfa", "clave": "CA", "rfc": RFC, "domicilio": ""}
    return lambda: empresas.cambiar(quien, suya, mostrado=abrio, **{**abrio, **campos})


def test_el_que_espera_no_regresa_lo_que_cambio_el_primero(monkeypatch, alfa):
    detenida = hilos.detener(monkeypatch, historial, "registrar_cambio")
    uno, otro = hilos.la_segunda_espera(
        detenida, _cambia("beto", alfa, rfc=CORREGIDO), _cambia("ana", alfa, domicilio="Juárez 5")
    )

    uno.resultado()
    otro.resultado()
    alfa.refresh_from_db()
    assert (alfa.rfc, alfa.domicilio) == (CORREGIDO, "Juárez 5")


def test_si_los_dos_cambian_el_rfc_el_que_espera_no_guarda_nada(monkeypatch, alfa):
    detenida = hilos.detener(monkeypatch, historial, "registrar_cambio")
    uno, otro = hilos.la_segunda_espera(
        detenida,
        _cambia("beto", alfa, rfc=CORREGIDO),
        _cambia("ana", alfa, rfc="CAL150311AA1", domicilio="Juárez 5"),
    )

    uno.resultado()
    with pytest.raises(Cambiaron):
        otro.resultado()
    alfa.refresh_from_db()
    assert (alfa.rfc, alfa.domicilio) == (CORREGIDO, "")
