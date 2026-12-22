"""La migración de «Fijar el % de indirectos» (spec #36, ticket #50): se lo da al rol de serie de
dirección y no toca nada más. Si el administrador ya borró ese rol, corre sin error.

Los roles se ven como estaban en la migración de antes, con sus modelos de entonces."""

import pytest

from cuentas.models import Rol
from tests.migraciones import como_antes

ANTES = ("cuentas", "0019_pagos_sale_de_compras")
FIJAR = "indirectos.fijar"
PROPIO = "Revisa costos"
# Lo que una migración de después les quita a los roles: `como_antes` migra hasta la última al
# salir. «Ver precio de venta», que deja de existir (`0027`).
SALE_DESPUES = {"precio_de_venta.ver"}


def _permisos() -> dict[str, set[str]]:
    """Los permisos de cada rol, por su clave (los propios, por su nombre)."""
    return {r.clave or r.nombre: set(r.permisos) for r in Rol.objects.all()}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_solo_direccion_lo_recibe_y_nada_mas_cambia():
    with como_antes(ANTES) as entonces:
        Rol = entonces.get_model("cuentas", "Rol")
        Rol.objects.create(nombre=PROPIO, permisos=["costos.ver"])
        antes = {r.clave or r.nombre: set(r.permisos) - SALE_DESPUES for r in Rol.objects.all()}
        # Control: antes, nadie lo tenía.
        assert all(FIJAR not in permisos for permisos in antes.values())

    despues = _permisos()

    assert FIJAR in despues["direccion"]
    assert despues == {
        rol: permisos | {FIJAR} if rol == "direccion" else permisos
        for rol, permisos in antes.items()
    }


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_si_el_administrador_borro_el_rol_de_direccion_la_migracion_corre_sin_error():
    with como_antes(ANTES) as entonces:
        entonces.get_model("cuentas", "Rol").objects.filter(clave="direccion").delete()

    despues = _permisos()

    assert "direccion" not in despues
    # Control: los demás roles de serie siguen, sin el permiso.
    assert "control-de-obra" in despues
    assert all(FIJAR not in permisos for permisos in despues.values())
