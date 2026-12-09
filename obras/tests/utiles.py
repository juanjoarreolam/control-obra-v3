"""Funciones para armar usuarios, obras y asignaciones en las pruebas de cualquier app."""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model

from cuentas.acciones import Accion
from cuentas.models import Rol
from obras import avisos
from obras.asignaciones import asignar_rol, quitar_rol
from obras.models import Maistro, Obra

CONTRASENA = "andamio-de-obra-27"


def crear_usuario(username: str, **campos):
    return get_user_model().objects.create_user(username=username, password=CONTRASENA, **campos)


def nombrar(usuario, nombre: str, apellidos: str):
    """Le pone nombre y apellidos a un usuario ya creado (el de un escenario), para las pantallas
    que nombran a la persona y no su cuenta. Lo devuelve."""
    usuario.first_name, usuario.last_name = nombre, apellidos
    usuario.save()
    return usuario


def con_ana_de_residente(obra: Obra, usuario, telefono: str = "618 555 1234"):
    """`usuario` pasa a ser Ana Ruiz, con ese teléfono, y el residente de la ficha de `obra`. Lo
    devuelve."""
    nombrar(usuario, "Ana", "Ruiz")
    usuario.telefono = telefono
    usuario.save()
    obra.residente = usuario
    obra.save()
    return usuario


def crear_administrador(username: str = "admin"):
    return crear_usuario(username, es_administrador=True)


def crear_obra(nombre: str = "Bosques Arboleda", **campos) -> Obra:
    campos.setdefault("fecha_de_corte", datetime.date(2026, 10, 1))
    campos.setdefault("umbral_de_autorizacion", Decimal("50000.00"))
    return Obra.objects.create(nombre=nombre, **campos)


def asignar(usuario, clave_del_rol: str, obra: Obra | None = None):
    """Asigna un rol de serie en `obra` (o en todas las obras si es None)."""
    quien = get_user_model().objects.filter(es_administrador=True).first() or crear_administrador(
        "admin-de-pruebas"
    )
    return asignar_rol(quien, usuario, Rol.objects.get(clave=clave_del_rol), obra)


def con_rol(admin, usuario, obra: Obra | None, *permisos):
    """Asigna a `usuario` en `obra` (o en todas si es None) un rol hecho a la medida, sin clave
    (no es dirección), con solo esos permisos (`Accion` o su valor)."""
    rol = Rol.objects.create(
        nombre=f"Rol {Rol.objects.count()}", permisos=[str(p) for p in permisos]
    )
    asignar_rol(admin, usuario, rol, obra)
    return usuario


def le_cambian_el_rol(admin, usuario, obra: Obra, clave_del_rol: str, *permisos):
    """«Le cambian el rol»: `admin` le quita a `usuario` su rol de serie `clave_del_rol` en `obra`
    y le deja uno a la medida con solo `permisos`. Sigue en la obra (ve sus avisos) y abre solo
    lo que esos permisos abren. Lo devuelve."""
    quitar_rol(admin, usuario.asignaciones.get(obra=obra, rol__clave=clave_del_rol))
    return con_rol(admin, usuario, obra, *permisos)


def con_los_de_los_avisos(g):
    """El caso base de los avisos «a quienes puedan» (spec #702) sobre `g`, que trae `obra`
    (Arboleda), `real_de_minas` y `compras`: compras también en Real de Minas y, además,
    «compras-rm», con el rol de compras solo en Real de Minas; «compras-todas», con el de compras
    en todas las obras; «compras-baja», con el de compras en Arboleda y dado de baja; y
    «autoriza», con un rol a la medida que solo autoriza pedidos en Arboleda. Los pone en `g`
    (`g.compras_rm`, `g.compras_todas`, `g.compras_baja`, `g.autoriza`) y lo devuelve."""
    asignar(g.compras, "compras", g.real_de_minas)
    g.compras_rm = crear_usuario("compras-rm")
    asignar(g.compras_rm, "compras", g.real_de_minas)
    g.compras_todas = crear_usuario("compras-todas")
    asignar(g.compras_todas, "compras")
    g.compras_baja = crear_usuario("compras-baja")
    asignar(g.compras_baja, "compras", g.obra)
    g.compras_baja.is_active = False
    g.compras_baja.save()
    quien = get_user_model().objects.filter(es_administrador=True).first()
    g.autoriza = con_rol(quien, crear_usuario("autoriza"), g.obra, Accion.AUTORIZAR_PEDIDOS)
    return g


def crear_maistro(*obras: Obra, nombre: str = "Jesús Ibarra", categoria: str = "Albañilería"):
    """Un maistro mayor activo en `obras`, dado de alta por el administrador de pruebas."""
    quien = get_user_model().objects.filter(es_administrador=True).first() or crear_administrador(
        "admin-de-pruebas"
    )
    maistro = Maistro.objects.create(nombre=nombre, categoria=categoria, creado_por=quien)
    maistro.obras.set(obras)
    return maistro


def avisos_de(usuario) -> list[tuple[str, str]]:
    """La bandeja de avisos de `usuario`, el más nuevo primero: (texto, enlace), con "" si le
    llegó sin liga."""
    return [(recibido.aviso.texto, recibido.aviso.enlace) for recibido in avisos.bandeja(usuario)]


def enlaces_de_la_bandeja(usuario) -> list[str]:
    """El enlace de cada aviso en la bandeja de `usuario`, el más nuevo primero ("" si le llegó
    sin liga)."""
    return [recibido.aviso.enlace for recibido in avisos.bandeja(usuario)]
