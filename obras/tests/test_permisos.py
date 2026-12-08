"""La pregunta de permisos: `puede(usuario, accion, obra)` y `filtrar` (ADR 0002)."""

import pytest

from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.permisos import filtrar, puede, tiene
from obras.asignaciones import asignar_rol
from obras.models import Asignacion, Obra
from obras.tests.utiles import (
    asignar,
    crear_administrador,
    crear_obra,
    crear_usuario,
)

pytestmark = pytest.mark.django_db


def test_un_residente_asignado_solo_a_arboleda_no_ve_otras_obras():
    arboleda = crear_obra("Bosques Arboleda")
    otra = crear_obra("Real del Valle")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)

    assert puede(residente, Accion.VER_REQUISICIONES, arboleda)
    assert not puede(residente, Accion.VER_REQUISICIONES, otra)
    assert list(filtrar(residente, Accion.VER_OBRA, Obra.objects.all(), campo="pk")) == [arboleda]


def test_un_rol_en_todas_las_obras_incluye_las_futuras():
    directora = crear_usuario("directora")
    asignar(directora, "direccion")
    futura = crear_obra("Obra del año que entra")

    assert puede(directora, Accion.AUTORIZAR_PEDIDOS, futura, autor=crear_usuario("compras"))
    assert list(filtrar(directora, Accion.VER_OBRA, Obra.objects.all(), campo="pk")) == [futura]


def test_los_permisos_de_varios_roles_en_la_misma_obra_se_suman():
    arboleda = crear_obra()
    usuario = crear_usuario("multiusos")
    asignar(usuario, "almacenista", arboleda)
    assert not puede(usuario, Accion.VER_COSTOS, arboleda)

    asignar(usuario, "compras", arboleda)

    assert puede(usuario, Accion.VER_COSTOS, arboleda)
    assert puede(usuario, Accion.EDITAR_ALMACEN, arboleda)


def test_nadie_autoriza_lo_que_creo_salvo_direccion():
    arboleda = crear_obra()
    gerente = Rol.objects.create(nombre="Gerente de compras", permisos=["pedidos.autorizar"])
    jefe = crear_usuario("jefe-de-compras")
    asignar_rol(crear_administrador(), jefe, gerente, arboleda)
    directora = crear_usuario("directora")
    asignar(directora, "direccion", arboleda)
    otro = crear_usuario("comprador")

    assert puede(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda, autor=otro)
    assert not puede(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda, autor=jefe)
    assert puede(directora, Accion.AUTORIZAR_PEDIDOS, arboleda, autor=directora)


def test_una_autorizacion_no_se_pregunta_sin_autor():
    arboleda = crear_obra()
    directora = crear_usuario("directora")
    asignar(directora, "direccion", arboleda)

    with pytest.raises(TypeError):
        puede(directora, Accion.AUTORIZAR_AJUSTES, arboleda)


def test_tiene_pregunta_por_el_permiso_en_la_obra_sin_autor_y_sin_autorizar_lo_propio():
    arboleda = crear_obra("Bosques Arboleda")
    otra = crear_obra("Real del Valle")
    admin = crear_administrador()
    gerente = Rol.objects.create(nombre="Gerente de compras", permisos=["pedidos.autorizar"])
    jefe = crear_usuario("jefe-de-compras")
    asignar_rol(admin, jefe, gerente, arboleda)

    # Para mostrar o dejar entrar: tiene el permiso, aunque no autorice lo que él creó.
    assert tiene(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda)
    assert tiene(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda.pk)
    assert not puede(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda, autor=jefe)
    assert tiene(jefe, Accion.VER_OBRA, arboleda)  # el implícito, como en `filtrar`
    assert not tiene(jefe, Accion.AUTORIZAR_PEDIDOS, otra)
    assert not tiene(jefe, Accion.VER_PEDIDOS, arboleda)
    # Inactivo, como en `filtrar`: nada, diga lo que diga su rol.
    jefe.is_active = False
    jefe.save()
    assert not tiene(jefe, Accion.AUTORIZAR_PEDIDOS, arboleda)


def test_el_administrador_administra_pero_no_entra_a_ninguna_obra_sin_rol():
    arboleda = crear_obra()
    admin = crear_administrador()

    assert puede(admin, Accion.ADMINISTRAR_USUARIOS)
    assert not puede(admin, Accion.VER_OBRA, arboleda)
    assert not puede(crear_usuario("residente"), Accion.ADMINISTRAR_USUARIOS)


def test_un_usuario_desactivado_no_puede_nada():
    arboleda = crear_obra()
    directora = crear_usuario("directora", es_administrador=True)
    asignar(directora, "direccion")
    directora.is_active = False
    directora.save()

    assert not puede(directora, Accion.VER_OBRA, arboleda)
    assert not puede(directora, Accion.ADMINISTRAR_USUARIOS)
    assert not filtrar(directora, Accion.VER_OBRA, Obra.objects.all(), campo="pk").exists()


def test_filtrar_sigue_la_ruta_a_la_obra_desde_otro_modelo():
    arboleda = crear_obra()
    otra = crear_obra("Real del Valle")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    asignar(crear_usuario("a"), "compras", arboleda)
    asignar(crear_usuario("b"), "compras", otra)

    visibles = filtrar(residente, Accion.VER_PEDIDOS, Asignacion.objects.all(), campo="obra")

    assert {a.obra for a in visibles} == {arboleda}


# Matriz por defecto de la resolución de #5, para los módulos de los cortes 1 y 2.
# E = crea/edita, V = ve, A = autoriza, — = nada. Columnas: Dir, CO, Res, Com, Alm, Cont.
ROLES = ["direccion", "control-de-obra", "residente", "compras", "almacenista", "contabilidad"]
MATRIZ_DE_5 = {
    "Presupuestos": "V E V V V V",
    "Requisiciones": "V V E V V —",
    "Pedidos": "A V V E V V",
    "Almacén": "V V V V E V",
    "Ajustes": "A V V — E V",
    # Pagos salió de Compras (spec #35): control de obra, residente y compras ya no ven pagos.
    "Pagos": "V — — — — E",
}
ACCIONES_POR_LETRA = {
    "Presupuestos": {"V": [Accion.VER_PRESUPUESTOS], "E": [Accion.EDITAR_PRESUPUESTOS]},
    "Requisiciones": {"V": [Accion.VER_REQUISICIONES], "E": [Accion.EDITAR_REQUISICIONES]},
    "Pedidos": {
        "V": [Accion.VER_PEDIDOS],
        "E": [Accion.EDITAR_PEDIDOS],
        "A": [Accion.AUTORIZAR_PEDIDOS],
    },
    "Almacén": {"V": [Accion.VER_ALMACEN], "E": [Accion.EDITAR_ALMACEN]},
    "Ajustes": {
        "V": [Accion.VER_AJUSTES],
        "E": [Accion.SOLICITAR_AJUSTES],
        "A": [Accion.AUTORIZAR_AJUSTES],
    },
    "Pagos": {"V": [Accion.VER_PAGOS], "E": [Accion.REGISTRAR_PAGOS]},
}


@pytest.mark.parametrize("modulo", MATRIZ_DE_5)
def test_la_matriz_por_defecto_es_la_de_la_resolucion_de_5(modulo):
    arboleda = crear_obra()
    autor = crear_usuario("autor")
    for clave, letra in zip(ROLES, MATRIZ_DE_5[modulo].split(), strict=True):
        usuario = crear_usuario(f"{clave}-{modulo}")
        asignar(usuario, clave, arboleda)
        acciones = ACCIONES_POR_LETRA[modulo]
        esperadas = set(acciones.get(letra, []))
        if letra in "EA":
            esperadas |= set(acciones["V"])  # Quien edita o autoriza también ve.
        for accion in {a for lista in acciones.values() for a in lista}:
            obtenido = puede(usuario, accion, arboleda, autor=autor)
            assert obtenido == (accion in esperadas), f"{clave} · {accion.label}"


def test_montos_por_defecto():
    # Almacenista sin «ver costos» ni «ver precio de venta»; residente solo «ver costos»; la bolsa
    # solo la ven compras y dirección (#37).
    arboleda = crear_obra()
    esperado = {
        "direccion": (True, True, True),
        "control-de-obra": (True, True, False),
        "residente": (True, False, False),
        "compras": (True, True, True),
        "almacenista": (False, False, False),
        "contabilidad": (True, True, False),
    }
    for clave, (costos, venta, bolsa) in esperado.items():
        usuario = crear_usuario(clave)
        asignar(usuario, clave, arboleda)
        assert puede(usuario, Accion.VER_COSTOS, arboleda) == costos, clave
        assert puede(usuario, Accion.VER_PRECIO_DE_VENTA, arboleda) == venta, clave
        assert puede(usuario, Accion.VER_BOLSA, arboleda) == bolsa, clave
