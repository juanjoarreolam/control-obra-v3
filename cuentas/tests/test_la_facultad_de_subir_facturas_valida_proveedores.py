"""La facultad de subir facturas también valida proveedores (ADR 0033, spec #110, ticket #116):
cambia su texto, y con él las opciones de los permisos de los roles, con su migración. Ningún rol
gana ni pierde permisos: la facultad es del administrador y no se reparte entre roles."""

import io

import pytest
from django.core.management import call_command

from cuentas.acciones import ACCIONES_DE_ROL, DEL_ADMINISTRADOR, Accion
from cuentas.models import Rol
from tests.migraciones import como_antes

ANTES = ("cuentas", "0023_formularios_enviados")
PROPIO = "Revisa costos"
# Lo que una migración de después les quita a los roles: `como_antes` migra hasta la última al
# salir. «Ver precio de venta», que deja de existir (`0027`).
SALE_DESPUES = {"precio_de_venta.ver"}


def test_el_texto_de_la_facultad_dice_que_valida_proveedores():
    assert Accion.SUBIR_FACTURAS.label == (
        "Subir facturas, validar proveedores y manejar el token del script"
    )
    assert Accion.SUBIR_FACTURAS in DEL_ADMINISTRADOR
    assert Accion.SUBIR_FACTURAS not in ACCIONES_DE_ROL


@pytest.mark.django_db
def test_no_queda_ninguna_migracion_de_cuentas_por_crear():
    salida = io.StringIO()

    call_command("makemigrations", "cuentas", "--check", "--dry-run", stdout=salida)

    assert "No changes detected" in salida.getvalue()


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_la_migracion_no_cambia_los_permisos_de_ningun_rol():
    with como_antes(ANTES) as entonces:
        RolDeEntonces = entonces.get_model("cuentas", "Rol")
        RolDeEntonces.objects.create(nombre=PROPIO, permisos=["costos.ver"])
        antes = {
            r.clave or r.nombre: set(r.permisos) - SALE_DESPUES for r in RolDeEntonces.objects.all()
        }

    despues = {r.clave or r.nombre: set(r.permisos) for r in Rol.objects.all()}

    assert despues[PROPIO] == {"costos.ver"}
    assert despues == antes
    # Control: los roles de serie siguen ahí, con lo suyo.
    assert {"pedidos.ver", "pedidos.editar"} <= despues["compras"]
