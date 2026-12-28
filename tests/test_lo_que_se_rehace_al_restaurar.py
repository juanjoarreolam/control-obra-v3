"""Tras restaurar un respaldo, docs/respaldos.md (sección C, paso 5) saca del historial lo que se le
quitó a alguien después del respaldo. Los textos los escribe la app: si uno cambia y el filtro del
documento no, esa persona recupera su acceso y la lista no lo dice."""

import re
import shlex
from pathlib import Path

import pytest
from django.conf import settings

from compras import token_del_script
from cuentas import roles, usuarios
from cuentas.models import Cambio, Rol
from obras import asignaciones
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


def _filtro() -> re.Pattern:
    """El de `grep -E` en el comando que saca la lista."""
    guia = (Path(settings.BASE_DIR) / "docs" / "respaldos.md").read_text(encoding="utf-8")
    (comando,) = [r for r in guia.splitlines() if "--table=cuentas_cambio" in r]
    _, filtro = shlex.split(comando.split("| grep")[1])
    return re.compile(filtro)


def test_la_lista_trae_cada_cosa_que_le_quita_el_acceso_a_alguien():
    admin = crear_administrador()
    beto = crear_usuario("beto")
    asignacion = asignar(beto, "residente", crear_obra())
    residente = Rol.objects.get(pk=asignacion.rol_id)
    otra = crear_administrador("otra")
    token_del_script.generar(admin)
    respaldo = Cambio.objects.latest("pk").pk  # hasta aquí, lo que el respaldo ya traía

    roles.cambiar_rol(admin, residente, nombre=residente.nombre, permisos=residente.permisos[1:])
    asignaciones.quitar_rol(admin, asignacion)
    usuarios.cambiar(admin, otra, es_administrador=False)
    usuarios.restablecer_contrasena(admin, beto, "temporal-de-obra-31")
    usuarios.cambiar(admin, beto, is_active=False)
    token_del_script.generar(admin)
    token_del_script.revocar(admin)

    despues = Cambio.objects.filter(pk__gt=respaldo).order_by("pk")
    escritos = list(despues.values_list("descripcion", flat=True))
    assert len(escritos) == 7
    filtro = _filtro()
    assert [texto for texto in escritos if not filtro.search(texto)] == []

    # Control: lo que no le quita nada a nadie no entra a la lista.
    usuarios.cambiar(admin, beto, is_active=True)
    assert not filtro.search(Cambio.objects.latest("pk").descripcion)
