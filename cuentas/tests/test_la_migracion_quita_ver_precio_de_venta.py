"""La migración que quita «Ver precio de venta» (ADR 0002): sale de todos los roles, de serie o
propios, y los demás permisos conservan su orden. Un rol que solo lo traía queda vacío y no se
borra. De regreso, lo recuperan solo los cuatro roles de serie que lo traían.

Los roles se ven como estaban en la migración de antes, con sus modelos de entonces."""

import pytest

from cuentas.models import Cambio, Rol
from tests.migraciones import como_antes

ANTES = ("cuentas", "0026_el_navegador_de_cada_intento")
PRECIO = "precio_de_venta.ver"
LO_TRAIAN = {"direccion", "control-de-obra", "compras", "contabilidad"}


def _permisos() -> dict[str, list[str]]:
    """Los permisos de cada rol, en su orden, por su clave (los propios, por su nombre)."""
    return {r.clave or r.nombre: list(r.permisos) for r in Rol.objects.all()}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_quita_el_precio_de_venta_de_todos_los_roles_y_conserva_el_orden():
    with como_antes(ANTES) as entonces:
        Rol = entonces.get_model("cuentas", "Rol")
        Rol.objects.filter(clave="direccion").update(
            permisos=["costos.ver", PRECIO, "pedidos.autorizar"]
        )
        Rol.objects.create(nombre="Revisa montos", permisos=[PRECIO, "costos.ver", "almacen.ver"])
        Rol.objects.create(nombre="Solo precio", permisos=[PRECIO])
        Rol.objects.create(nombre="Solo almacén", permisos=["almacen.ver", "costos.ver"])
        antes = {r.clave or r.nombre: list(r.permisos) for r in Rol.objects.all()}
        assert all(PRECIO in antes[clave] for clave in LO_TRAIAN)  # control

    despues = _permisos()

    assert despues["direccion"] == ["costos.ver", "pedidos.autorizar"]
    assert despues["Revisa montos"] == ["costos.ver", "almacen.ver"]
    assert despues["Solo precio"] == []
    assert despues["Solo almacén"] == ["almacen.ver", "costos.ver"]
    assert not any(PRECIO in permisos for permisos in despues.values())
    # Nada más cambia, y no deja renglón en el historial.
    assert despues == {rol: [p for p in ps if p != PRECIO] for rol, ps in antes.items()}
    assert not Cambio.objects.exists()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_de_regreso_solo_lo_recuperan_los_cuatro_roles_de_serie_que_lo_traian():
    Rol.objects.create(nombre="Revisa montos", permisos=["costos.ver", "almacen.ver"])
    sin_el = _permisos()

    with como_antes(ANTES) as entonces:
        regresados = {
            r.clave or r.nombre: list(r.permisos)
            for r in entonces.get_model("cuentas", "Rol").objects.all()
        }

    for clave in LO_TRAIAN:
        assert regresados[clave] == _con_el_precio(sin_el[clave]), clave
    assert PRECIO not in regresados["residente"]
    assert regresados["Revisa montos"] == ["costos.ver", "almacen.ver"]
    # Y al volver a avanzar, otra vez sin él.
    assert _permisos() == sin_el


def _con_el_precio(permisos: list[str]) -> list[str]:
    """Los permisos con el precio de venta justo después de «Ver costos e importes»."""
    despues = permisos.index("costos.ver") + 1
    return [*permisos[:despues], PRECIO, *permisos[despues:]]
