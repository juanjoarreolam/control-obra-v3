"""En el reporte de costo, lo estimado a un contrato terminado es lo devengado, aunque su precio
tenga centavos y se haya estimado en varios pasos (enmienda del 2026-11-11 del ADR 0021)."""

import datetime
from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from reportes import costo
from subcontratos.tests.utiles import (
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _con_rol(obra, nombre: str, rol: str):
    usuario = crear_usuario(nombre)
    asignar(usuario, rol, obra)
    return usuario


def test_lo_estimado_al_contrato_terminado_es_lo_devengado(time_machine, archivos_en_memoria):
    obra = crear_obra()
    control = _con_rol(obra, "control", "control-de-obra")
    residente = _con_rol(obra, "residente", "residente")
    direccion = _con_rol(obra, "direccion", "direccion")
    _hoy(time_machine, 5)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=1)
    pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    # Con IVA de 16 % y retención de 5 %: lo estimado y lo devengado van sin ellos.
    elegido = con_alcance(contrato(obra, control), pb, D("1250.50"), 1)
    autorizado(elegido, control, direccion)

    for dia, paso in zip((6, 7, 8, 9), (25, 50, 75, 100), strict=True):
        _hoy(time_machine, dia)
        capturar_con_foto(
            archivos_en_memoria, residente, obra, en_lotes(pb, 1), paso, maistro=el_maistro(obra)
        )
        estimacion_autorizada(elegido, control, direccion)

    (del_contrato,) = costo.de_la_obra(obra, datetime.date(2026, 10, 9), con_bolsa=True).devengados
    assert del_contrato.devengado == D("1250.50")
    assert del_contrato.estimado == del_contrato.devengado
