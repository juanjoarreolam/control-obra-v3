"""La fecha de corte fija (#291): `compras` registra «compras previas» en `obras.ficha`. Las de
otra obra no cuentan."""

import datetime
import io

import pytest

from compras import previas
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from obras import ficha

pytestmark = pytest.mark.django_db

PREVIAS = "compras previas"

CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
    "proveedor": "Materiales del Valle",
    "referencia": "F-1234",
}


def test_las_compras_previas_fijan_la_fecha_de_corte_de_su_obra_y_no_la_de_otra():
    g = arboleda()
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    assert PREVIAS not in ficha.usos_de_la_fecha_de_corte(g.obra)

    previas.cargar(g.compras, g.obra, io.BytesIO(llenar(previas.plantilla(g.obra), CEMENTO)))

    assert PREVIAS in ficha.usos_de_la_fecha_de_corte(g.obra)
    assert PREVIAS not in ficha.usos_de_la_fecha_de_corte(otra.obra)
