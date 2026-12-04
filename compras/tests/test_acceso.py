"""La pregunta de las familias de compras, por su interface y sin HTTP (spec #270).

Compras previas y cotizaciones son las familias de regla compuesta: las abre quien abre la de
los pedidos (ver, editar o autorizar pedidos) y las edita quien edita pedidos y ve costos, en la
misma obra.
"""

import datetime
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import acceso
from compras.models import EstadoDeRequisicion, Requisicion
from compras.tests.utiles import ahora_solo_con
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obras(admin):
    return crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")


def _con_rol(admin, nombre, *por_obra):
    """Un usuario con un rol a la medida en cada obra: `(obra, [permisos])`."""
    usuario = crear_usuario(nombre)
    for obra, permisos in por_obra:
        rol = Rol.objects.create(nombre=f"Rol {Rol.objects.count()}", permisos=permisos)
        asignar_rol(admin, usuario, rol, obra)
    return usuario


FAMILIAS_DE_PRECIO = ["COMPRAS_PREVIAS", "COTIZACIONES"]


@pytest.mark.parametrize("nombre", FAMILIAS_DE_PRECIO)
def test_quien_edita_pedidos_abre_la_familia_y_la_edita_solo_si_ve_costos(admin, obras, nombre):
    arboleda, valle = obras
    sin_costos = _con_rol(admin, "comprador", (arboleda, ["pedidos.editar"]))
    con_costos = _con_rol(admin, "con-costos", (arboleda, ["pedidos.editar", "costos.ver"]))
    familia = getattr(acceso, nombre)

    assert familia.abre(sin_costos, arboleda)
    assert not familia.abre(sin_costos, valle)
    assert not familia.edita(sin_costos, arboleda)
    assert familia.exigir(sin_costos, arboleda) is False
    with pytest.raises(PermissionDenied):
        familia.exigir(sin_costos, arboleda, envia=True)
    with pytest.raises(PermissionDenied):
        familia.exigir(sin_costos, valle)
    assert list(familia.obras_donde_abre(sin_costos)) == [arboleda]

    assert familia.edita(con_costos, arboleda)
    assert familia.exigir(con_costos, arboleda, envia=True) is True


@pytest.mark.parametrize("nombre", FAMILIAS_DE_PRECIO)
def test_la_familia_se_edita_con_los_dos_permisos_en_la_misma_obra(admin, obras, nombre):
    arboleda, valle = obras
    repartido = _con_rol(
        admin, "repartido", (arboleda, ["pedidos.editar"]), (valle, ["costos.ver"])
    )
    familia = getattr(acceso, nombre)

    assert familia.abre(repartido, arboleda)
    assert not familia.abre(repartido, valle)  # ver costos no abre
    assert not familia.edita(repartido, arboleda)
    assert not familia.edita(repartido, valle)
    assert list(familia.obras_donde_abre(repartido)) == [arboleda]


@pytest.mark.parametrize("nombre", FAMILIAS_DE_PRECIO)
def test_quien_autoriza_pedidos_abre_la_familia_sin_editarla(admin, obras, nombre):
    arboleda, valle = obras
    jefe = _con_rol(admin, "jefe", (valle, ["pedidos.autorizar", "costos.ver"]))
    familia = getattr(acceso, nombre)

    assert familia.abre(jefe, valle)
    assert not familia.abre(jefe, arboleda)
    assert not familia.edita(jefe, valle)
    assert familia.exigir(jefe, valle) is False
    assert list(familia.obras_donde_abre(jefe)) == [valle]


def test_los_proveedores_los_abre_quien_abre_pedidos_en_alguna_obra_y_los_edita_quien_los_edita(
    admin, obras
):
    arboleda, valle = obras
    jefe = _con_rol(admin, "jefe", (valle, ["pedidos.autorizar"]))
    comprador = _con_rol(admin, "comprador", (arboleda, ["pedidos.editar"]))
    residente = _con_rol(admin, "residente", (arboleda, ["requisiciones.editar"]))

    assert acceso.exigir_proveedores(jefe) is False
    with pytest.raises(PermissionDenied):
        acceso.exigir_proveedores(jefe, envia=True)
    assert acceso.exigir_proveedores(comprador, envia=True) is True
    with pytest.raises(PermissionDenied):
        acceso.exigir_proveedores(residente)


def test_los_proveedores_los_abre_y_los_edita_quien_sube_facturas_aunque_no_abra_pedidos(admin):
    """El administrador (la facultad «Subir facturas») los edita desde el flujo de facturas, aun
    sin obras: quien no la tiene ni abre pedidos en ninguna obra sigue sin abrirlos."""
    assert acceso.exigir_proveedores(admin) is True
    assert acceso.exigir_proveedores(admin, envia=True) is True

    residente = _con_rol(admin, "residente", (crear_obra(), ["requisiciones.editar"]))
    with pytest.raises(PermissionDenied):
        acceso.exigir_proveedores(residente)


def test_el_cuadre_lo_ve_quien_abre_los_pedidos_o_sus_pagos_y_ve_costos_en_la_misma_obra(
    admin, obras
):
    arboleda, valle = obras
    compras = _con_rol(admin, "compras", (arboleda, ["pedidos.ver", "costos.ver"]))
    contabilidad = _con_rol(admin, "contabilidad", (arboleda, ["pagos.ver", "costos.ver"]))
    sin_costos = _con_rol(admin, "auditor", (arboleda, ["pedidos.ver", "pagos.registrar"]))
    repartido = _con_rol(
        admin, "repartido", (arboleda, ["pedidos.ver"]), (valle, ["costos.ver", "pagos.ver"])
    )

    assert acceso.VEN_EL_CUADRE.en(compras, arboleda)
    assert acceso.VEN_EL_CUADRE.en(contabilidad, arboleda)
    assert not acceso.VEN_EL_CUADRE.en(compras, valle)
    assert not acceso.VEN_EL_CUADRE.en(sin_costos, arboleda)  # abre, pero no ve costos
    assert not acceso.VEN_EL_CUADRE.en(repartido, arboleda)  # ve costos en otra obra
    assert acceso.VEN_EL_CUADRE.en(repartido, valle)  # control: ahí abre los pagos y los ve


def test_suben_facturas_solo_con_la_facultad_del_administrador(admin, obras):
    arboleda, _ = obras
    direccion = _con_rol(admin, "direccion", (arboleda, ["pedidos.editar", "costos.ver"]))

    acceso.exigir_que_suba_facturas(admin)  # control: el administrador, sin obras
    with pytest.raises(PermissionDenied):
        acceso.exigir_que_suba_facturas(direccion)


def test_todas_las_requisiciones_las_ve_solo_quien_las_ve_en_esa_obra(admin, obras):
    arboleda, valle = obras
    lector = _con_rol(admin, "lector", (arboleda, ["requisiciones.ver"]))
    residente = _con_rol(admin, "residente", (arboleda, ["requisiciones.editar"]))

    assert acceso.ve_todas_las_requisiciones(lector, arboleda)
    assert not acceso.ve_todas_las_requisiciones(lector, valle)
    # Quien solo las edita abre las requisiciones, pero ve solo las suyas.
    assert acceso.REQUISICIONES.abre(residente, arboleda)
    assert not acceso.ve_todas_las_requisiciones(residente, arboleda)


@pytest.fixture
def caso(admin, obras):
    """El caso base de «¿abre esta requisición?»: en Arboleda, «autor» y «editor» editan
    requisiciones y «lector» las ve; «lector-rv» las ve solo en Real del Valle. El borrador, la
    propuesta y la enviada son de Arboleda; el borrador y la enviada los pidió «autor»."""
    arboleda, valle = obras
    autor = _con_rol(admin, "autor", (arboleda, ["requisiciones.editar"]))
    return SimpleNamespace(
        arboleda=arboleda,
        autor=autor,
        editor=_con_rol(admin, "editor", (arboleda, ["requisiciones.editar"])),
        lector=_con_rol(admin, "lector", (arboleda, ["requisiciones.ver"])),
        lector_rv=_con_rol(admin, "lector-rv", (valle, ["requisiciones.ver"])),
        borrador=Requisicion.objects.create(obra=arboleda, pedida_por=autor),
        propuesta=Requisicion.objects.create(
            obra=arboleda,
            estado=EstadoDeRequisicion.PROPUESTA,
            semana=datetime.date(2026, 10, 26),
        ),
        enviada=Requisicion.objects.create(
            obra=arboleda, pedida_por=autor, estado=EstadoDeRequisicion.ENVIADA, numero=1
        ),
    )


def test_el_borrador_lo_abre_solo_su_autor(caso):
    assert acceso.abre_la_requisicion(caso.autor, caso.borrador)
    assert not acceso.abre_la_requisicion(caso.editor, caso.borrador)
    assert not acceso.abre_la_requisicion(caso.lector, caso.borrador)


def test_el_autor_que_ya_solo_ve_requisiciones_abre_su_enviada_y_no_su_borrador(admin, caso):
    ahora_solo_con(caso.autor, caso.arboleda, "requisiciones.ver", admin=admin)

    # Ser el autor no basta (#58): el borrador es de quien aún edita requisiciones.
    assert not acceso.abre_la_requisicion(caso.autor, caso.borrador)
    assert acceso.abre_la_requisicion(caso.autor, caso.enviada)


def test_la_propuesta_la_abre_quien_edita_requisiciones(caso):
    assert acceso.abre_la_requisicion(caso.editor, caso.propuesta)
    assert acceso.abre_la_requisicion(caso.autor, caso.propuesta)
    # Ver todas las de la obra no abre la propuesta: no tiene dueño y se edita (ADR 0013).
    assert not acceso.abre_la_requisicion(caso.lector, caso.propuesta)


def test_la_enviada_la_abre_quien_ve_las_de_su_obra_o_su_autor(caso):
    assert acceso.abre_la_requisicion(caso.lector, caso.enviada)
    assert acceso.abre_la_requisicion(caso.autor, caso.enviada)
    # Quien solo edita requisiciones abre las suyas, no la de otro.
    assert not acceso.abre_la_requisicion(caso.editor, caso.enviada)
    # Ver las de otra obra no abre las de esta.
    assert not acceso.abre_la_requisicion(caso.lector_rv, caso.enviada)


def test_el_autor_que_ya_solo_ve_pedidos_no_abre_su_enviada(admin, caso):
    ahora_solo_con(caso.autor, caso.arboleda, "pedidos.ver", admin=admin)

    assert not acceso.abre_la_requisicion(caso.autor, caso.enviada)
    assert acceso.abre_la_requisicion(caso.lector, caso.enviada)  # control


def test_la_pregunta_no_lee_la_obra_ni_el_autor_de_la_requisicion(caso):
    """Pregunta con sus ids: la requisición sin su obra ni su autor precargados no suma la lectura
    de ninguno de los dos."""
    tablas = (Obra._meta.db_table, get_user_model()._meta.db_table)
    for requisicion in (caso.borrador, caso.propuesta, caso.enviada):
        sin_precargar = Requisicion.objects.get(pk=requisicion.pk)
        with CaptureQueriesContext(connection) as consultas:
            acceso.abre_la_requisicion(caso.autor, sin_precargar)
        leidas = [c["sql"] for c in consultas if any(f'FROM "{t}"' in c["sql"] for t in tablas)]
        assert leidas == []
        assert consultas  # control: sí pregunta (los roles de «autor»)
