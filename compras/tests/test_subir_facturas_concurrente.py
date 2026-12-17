"""Dos subidas del mismo XML casi a la vez (el administrador a mano y, más adelante, el script):
la segunda espera a la primera y dice «repetida», sin guardar otro comprobante.

La primera se detiene dentro de su transacción, ya guardado el comprobante, en cuanto deja su
renglón en el historial (`historial.registrar`), mientras la segunda corre en otro hilo con su
propia conexión: no lo ve todavía y espera en el INSERT (el UUID es único).
"""

import contextlib

import pytest

from archivos import turno
from compras import empresas, facturas
from compras.models import Comprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, xml
from cuentas import historial
from obras.tests.utiles import crear_administrador
from tests import hilos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_dos_subidas_a_la_vez_del_mismo_xml_guardan_un_solo_comprobante(
    monkeypatch, archivos_en_memoria
):
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    ingreso = xml("ingreso")

    def subir():
        (resultado,) = facturas.subir(admin, [("A1532.xml", ingreso)])
        return resultado

    # En un mismo proceso el turno ya las pone en fila: aquí se vigila la base, que es la que las
    # cuida entre procesos.
    monkeypatch.setattr(turno, "de_uno_en_uno", contextlib.nullcontext)
    primera_detenida = hilos.detener(monkeypatch, historial, "registrar")
    primera, segunda = hilos.la_segunda_espera(primera_detenida, subir, subir)

    nueva, repetida = primera.resultado(), segunda.resultado()

    factura = Comprobante.objects.get()
    assert (nueva.que_paso, nueva.comprobante) == (facturas.QuePaso.NUEVA, factura)
    assert (repetida.que_paso, repetida.comprobante) == (facturas.QuePaso.REPETIDA, factura)
    assert archivos_en_memoria.objetos[factura.xml] == ingreso
