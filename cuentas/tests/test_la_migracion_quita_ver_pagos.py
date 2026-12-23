"""La migración que saca Pagos de Compras (spec #35, ticket #46): les quita «Ver pagos» a los roles
de serie compras, control de obra y residente, y no toca nada más. Dirección y contabilidad quedan
como están, y un rol propio con «Ver pagos» lo conserva.

Los roles se ven como estaban en la migración de antes, con sus modelos de entonces."""

import pytest

from cuentas.models import Rol
from tests.migraciones import como_antes

ANTES = ("cuentas", "0018_telefono_del_usuario")
VER_PAGOS = "pagos.ver"
# Lo que las migraciones de después les dan a los roles de serie: `como_antes` migra hasta la
# última al salir. «Fijar el % de indirectos», a dirección (`0020`, spec #36).
DE_DESPUES = {"indirectos.fijar"}
# Y lo que les quitan: «Ver precio de venta», que deja de existir (`0027`).
SALE_DESPUES = {"precio_de_venta.ver"}
PIERDEN = {"compras", "control-de-obra", "residente"}
PROPIO = "Revisa pagos"


def _permisos() -> dict[str, set[str]]:
    """Los permisos de cada rol, por su clave (los propios, por su nombre)."""
    return {r.clave or r.nombre: set(r.permisos) for r in Rol.objects.all()}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_compras_control_de_obra_y_residente_pierden_ver_pagos_y_nada_mas_cambia():
    with como_antes(ANTES) as entonces:
        Rol = entonces.get_model("cuentas", "Rol")
        Rol.objects.create(nombre=PROPIO, permisos=[VER_PAGOS, "costos.ver"])
        antes = {r.clave or r.nombre: set(r.permisos) - SALE_DESPUES for r in Rol.objects.all()}
        # Control: antes, los tres sí lo tenían.
        assert all(VER_PAGOS in antes[clave] for clave in PIERDEN)

    despues = {rol: permisos - DE_DESPUES for rol, permisos in _permisos().items()}

    for clave in PIERDEN:
        assert VER_PAGOS not in despues[clave], clave
    assert VER_PAGOS in despues["direccion"]
    assert {VER_PAGOS, "pagos.registrar"} <= despues["contabilidad"]
    assert {"pedidos.ver", "costos.ver"} <= despues["compras"]
    assert despues[PROPIO] == {VER_PAGOS, "costos.ver"}
    # Nada más cambia: los tres, sin «Ver pagos»; los demás, igual.
    assert despues == {
        rol: permisos - {VER_PAGOS} if rol in PIERDEN else permisos
        for rol, permisos in antes.items()
    }


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_si_el_administrador_borro_el_rol_de_compras_la_migracion_corre_sin_error():
    with como_antes(ANTES) as entonces:
        entonces.get_model("cuentas", "Rol").objects.filter(clave="compras").delete()

    despues = _permisos()

    assert "compras" not in despues
    # Control: los otros dos sí lo perdieron.
    assert VER_PAGOS not in despues["control-de-obra"]
    assert VER_PAGOS not in despues["residente"]
