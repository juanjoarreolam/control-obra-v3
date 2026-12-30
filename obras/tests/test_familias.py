"""Una familia de pantallas (`obras.familias`) de lo que es de varias obras: basta el permiso en una
de ellas (`Familia.exigir_en_una`; spec #210, ticket #215). Lo de una sola obra lo prueban las
pantallas de cada app."""

import pytest
from django.core.exceptions import PermissionDenied

from cuentas.acciones import Accion
from obras.familias import Con, Familia
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


def test_la_familia_se_exige_en_una_de_las_obras():
    ve_y_solicita = Familia(
        "Ajustes", abre=Con(Accion.VER_AJUSTES), edita=Con(Accion.SOLICITAR_AJUSTES)
    )
    admin = crear_administrador("ines")
    uno, dos = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    ve, edita, ajeno = (crear_usuario(nombre) for nombre in ("ve", "edita", "ajeno"))
    con_rol(admin, ve, dos, Accion.VER_AJUSTES)
    con_rol(admin, edita, uno, Accion.VER_AJUSTES)
    con_rol(admin, edita, dos, Accion.SOLICITAR_AJUSTES)
    for obra in (uno, dos):
        con_rol(admin, ajeno, obra, Accion.VER_ALMACEN)

    assert ve_y_solicita.exigir_en_una(ve, [uno, dos]) is False
    assert ve_y_solicita.exigir_en_una(edita, [uno, dos], envia=True) is True
    for usuario, obras, envia in (
        (ajeno, [uno, dos], False),
        (ve, [uno], False),
        (ve, [uno, dos], True),
    ):
        with pytest.raises(PermissionDenied):
            ve_y_solicita.exigir_en_una(usuario, obras, envia=envia)
