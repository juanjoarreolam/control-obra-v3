"""Ayudantes de las pruebas con un almacén que surte a varias obras."""

from dataclasses import dataclass

from django.contrib.auth.models import AbstractUser

from almacen import almacenes
from almacen.models import Almacen, ObraDelAlmacen
from almacen.tests.test_salidas import Almacen as ObraConAlmacen
from almacen.tests.test_salidas import obra_con_almacen
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario


def compartir(obra, *otras) -> Almacen:
    """El almacén de `obra` surte también a `otras`: mueve su liga a mano, antes de que tengan
    movimientos (con historia, ninguna obra cambia de almacén)."""
    almacen = almacenes.de(obra)
    ObraDelAlmacen.objects.filter(obra__in=otras).update(almacen=almacen)
    return almacen


def surtir_cumbres(etapa_1: ObraConAlmacen, etapa_2: ObraConAlmacen) -> Almacen:
    """«Cumbres» surte a las dos, con 120 bulto de cemento a $205.00: 100 a $200 que recibió Etapa 1
    y 20 a $230 que recibió Etapa 2."""
    almacen = compartir(etapa_1.obra, etapa_2.obra)
    almacen.nombre = "Cumbres"
    almacen.save()
    etapa_1.entra("MAT-CEM", "100", costo="200")
    etapa_2.entra("MAT-CEM", "20", costo="230")
    return almacen


@dataclass
class Cumbres:
    """«Cumbres» surte a Etapa 1 y Etapa 2, con 120 bulto de cemento a $205.00 (`surtir_cumbres`) y
    16 m3 de arena que recibió Etapa 2; «Los Fresnos» tiene el suyo. Ana solicita ajustes solo en
    Etapa 1; Raúl los autoriza en las dos y Rosa, solo en Etapa 2: ninguno ve costos."""

    almacen: Almacen
    etapa_1: ObraConAlmacen
    etapa_2: ObraConAlmacen
    fresnos: ObraConAlmacen
    admin: AbstractUser
    ana: AbstractUser
    raul: AbstractUser
    rosa: AbstractUser

    def con(self, nombre: str, de: ObraConAlmacen | None, *acciones: Accion) -> AbstractUser:
        """Un usuario nuevo con solo esos permisos en la obra (en todas, si es None)."""
        return con_rol(self.admin, crear_usuario(nombre), de and de.obra, *acciones)


def cumbres() -> Cumbres:
    etapa_1, etapa_2 = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    fresnos = obra_con_almacen("Los Fresnos")
    almacen = surtir_cumbres(etapa_1, etapa_2)
    etapa_2.entra("MAT-ARE", "16", costo="300")
    admin = crear_administrador()
    ana, raul, rosa = (crear_usuario(nombre) for nombre in ("ana", "raul", "rosa"))
    con_rol(admin, ana, etapa_1.obra, Accion.SOLICITAR_AJUSTES)
    for etapa in (etapa_1, etapa_2):
        con_rol(admin, raul, etapa.obra, Accion.AUTORIZAR_AJUSTES)
    con_rol(admin, rosa, etapa_2.obra, Accion.AUTORIZAR_AJUSTES)
    return Cumbres(almacen, etapa_1, etapa_2, fresnos, admin, ana, raul, rosa)
