"""Importador contra los respaldos reales de Arboleda y de Cumbres. Opcional y solo local.

Se salta si no están `OPUS_ZIP_VIVIENDA` / `OPUS_ZIP_URBANIZACION` / `OPUS_ZIP_CUMBRES` (rutas a
los zips; el de Cumbres es el zip de Opus del prototipo de demostración, con su ruta real en el
`.env`) y `MSSQL_SA_PASSWORD`, o si no hay docker. Los respaldos ni lo que sale de ellos entran al
repo. Tarda unos 15 s por respaldo (restaurar en el SQL Server de Docker y explotar).
"""

import os
import shutil
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

from obras.tests.utiles import crear_obra
from presupuesto import versiones
from presupuesto.models import RenglonDeVersion, TipoRecurso
from presupuesto.opus import sqlserver
from presupuesto.opus.archivo import escribir, leer
from presupuesto.opus.armado import TOLERANCIA_EXPLOSION, armar
from presupuesto.tests.utiles import publicar_sintetico


def _respaldo(variable: str) -> Path:
    ruta = Path(os.environ.get(variable, "").strip())
    if not os.environ.get(variable) or not ruta.is_file():
        pytest.skip(f"Sin respaldo real en {variable}.")
    if not os.environ.get("MSSQL_SA_PASSWORD") or shutil.which("docker") is None:
        pytest.skip("Sin SQL Server de Docker (MSSQL_SA_PASSWORD o docker).")
    return ruta


def _archivo(variable: str) -> bytes:
    """El archivo del importador del respaldo, como lo sube el administrador."""
    tablas = sqlserver.leer_respaldo(
        _respaldo(variable), sqlserver.ConexionSqlServer.desde_entorno()
    )
    return escribir(armar(tablas))


def _importar(variable: str):
    presupuesto = leer(_archivo(variable))
    conceptos = presupuesto.importe_conceptos()
    explosion = sum((i.importe for i in presupuesto.explosion(presupuesto.raiz.id)), Decimal(0))
    assert abs(explosion - conceptos) <= conceptos * TOLERANCIA_EXPLOSION
    return presupuesto


def test_vivienda_trae_47_ramas_en_el_nivel_2_y_la_explosion_cuadra():
    presupuesto = _importar("OPUS_ZIP_VIVIENDA")

    ramas = [r for r in presupuesto.renglones if r.nivel == 2 and r.tipo == "agrupador"]

    assert len(ramas) == 47


@pytest.mark.parametrize("variable", ["OPUS_ZIP_VIVIENDA", "OPUS_ZIP_CUMBRES"])
def test_en_cada_categoria_el_salario_base_por_el_fsr_da_el_costo(variable):
    recursos = _importar(variable).recursos.values()

    mano_de_obra = [r for r in recursos if r.tipo == 2]
    categorias = [r for r in mano_de_obra if r.fsr != 1]

    assert all(r.salario_base is not None for r in mano_de_obra)
    assert len(categorias) >= 5
    for r in mano_de_obra:
        producto = (r.salario_base * r.fsr).quantize(Decimal("0.01"), ROUND_HALF_UP)
        assert producto == r.costo, (r.clave, r.salario_base, r.fsr, r.costo)
    assert all(r.salario_base is None and r.fsr is None for r in recursos if r.tipo != 2)


@pytest.mark.django_db
def test_la_mano_de_obra_de_la_escalera_de_cumbres_publicada_da_3000_a_salario_base():
    version = publicar_sintetico(crear_obra("Cumbres"), _archivo("OPUS_ZIP_CUMBRES"))
    # La de la primera vivienda: cada una trae la suya.
    escaleras = RenglonDeVersion.objects.filter(version=version, descripcion="ESCALERA 1")
    escalera = escaleras.order_by("orden").first()

    explosion = versiones.explosion_en(version, escalera.renglon)
    mano_de_obra = [i for i in explosion if i.insumo.tipo == TipoRecurso.MANO_DE_OBRA]
    a_salario_base = sum(i.importe_a_salario_base for i in mano_de_obra)
    a_salario_real = sum(i.importe for i in mano_de_obra)

    # Dividir el importe de cada categoría entre su FSR da $3,000.01.
    assert escalera.cantidad == 1
    assert a_salario_base.quantize(Decimal("0.01"), ROUND_HALF_UP) == Decimal("3000.00")
    assert a_salario_real.quantize(Decimal("0.01"), ROUND_HALF_UP) == Decimal("4082.78")


def test_urbanizacion_tambien_se_importa():
    presupuesto = _importar("OPUS_ZIP_URBANIZACION")

    assert presupuesto.origen.recovery_fork_id
    assert any(r.tipo == "concepto" for r in presupuesto.renglones)
