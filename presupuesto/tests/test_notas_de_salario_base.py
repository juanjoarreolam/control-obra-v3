"""Los textos de la mano de obra sin salario base (`presupuesto.notas`, spec #566): cómo se nombran
una, dos y tres categorías, y lo que cambia de número con ellas. Lo que dice cada pantalla con
los presupuestos publicados está en las pruebas de la explosión, su Excel y la nómina."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from presupuesto import notas
from presupuesto.versiones import SinSalarioBase

ALBANIL = SimpleNamespace(descripcion="Albañil", clave="MO-ALB")
FIERRERO = SimpleNamespace(descripcion="Fierrero", clave="MO-FIE")
PEON = SimpleNamespace(descripcion="Peón", clave="MO-PEON")


class _Presupuesto:
    """Lo que las notas leen de un presupuesto: su nombre y el número de su versión vigente."""

    def __init__(self, nombre: str, numero: int):
        self.nombre = nombre
        self.vigente = SimpleNamespace(numero=numero)


CUMBRES = _Presupuesto("Cumbres", 3)


def test_las_categorias_se_nombran_con_su_clave_y_la_ultima_va_con_y():
    assert notas.categorias([PEON]) == "«Peón» (MO-PEON)"
    assert notas.categorias([ALBANIL, PEON]) == "«Albañil» (MO-ALB) y «Peón» (MO-PEON)"
    assert notas.categorias([ALBANIL, FIERRERO, PEON]) == (
        "«Albañil» (MO-ALB), «Fierrero» (MO-FIE) y «Peón» (MO-PEON)"
    )
    assert notas.categorias([]) == ""


def test_el_aviso_de_la_version_cambia_de_numero_con_las_categorias():
    una = notas.de_la_version(SinSalarioBase([PEON], ningun_salario=False), 2)
    tres = notas.de_la_version(SinSalarioBase([ALBANIL, FIERRERO, PEON], ningun_salario=False), 2)

    assert una == (
        "A «Peón» (MO-PEON) le falta el salario base en Opus, así que la cifra a salario base no "
        "está disponible. Para leerla hay que capturar su salario en Opus, generar el archivo "
        "otra vez y publicar otra versión del presupuesto."
    )
    assert tres.startswith(
        "A «Albañil» (MO-ALB), «Fierrero» (MO-FIE) y «Peón» (MO-PEON) les falta el salario base"
    )
    assert "hay que capturar sus salarios en Opus" in tres


def test_una_version_anterior_al_importador_dice_su_numero_y_no_nombra_categorias():
    aviso = notas.de_la_version(SinSalarioBase([ALBANIL, PEON], ningun_salario=True), 4)

    assert aviso == (
        "La versión 4 se publicó antes de que el importador leyera salarios, así que la cifra a "
        "salario base no está disponible. Para leerla hay que publicar otra versión del "
        "presupuesto, generada con el importador de hoy."
    )


def test_la_causa_de_cada_presupuesto_va_con_o_sin_el_numero_de_su_version():
    faltan = {CUMBRES: SinSalarioBase([FIERRERO, PEON], ningun_salario=False)}

    assert notas.de_cada_presupuesto(faltan) == (
        "a «Cumbres» le falta en Opus el salario base de «Fierrero» (MO-FIE) y «Peón» (MO-PEON) "
        "(hay que capturarlos en Opus, generar el archivo otra vez y publicar otra versión)"
    )
    assert notas.de_la_obra(faltan).startswith(
        "La cifra de la obra a salario base no está disponible: a «Cumbres» (versión 3) le falta "
    )


# Spec #725: las cifras de la mano de obra con más de un salario base, como las leen la revisión y
# el importador: el importador las tiene como las leyó de Opus y la revisión, del archivo, con
# seis decimales.


@pytest.mark.parametrize(
    ("cifra", "se_lee"),
    [
        ("218.45", "$218.45"),
        ("218.450000", "$218.45"),
        ("218.455", "$218.455"),
        ("218.455000", "$218.455"),
        ("240", "$240.00"),
        ("1050.00", "$1,050.00"),
        ("1234567.123456", "$1,234,567.123456"),
        ("0.1234567", "$0.123457"),
        # Más de seis: a seis, sin los ceros que deja redondear.
        ("218.4550001", "$218.455"),
        ("218.4551239", "$218.455124"),
        ("218.4499999", "$218.45"),
    ],
)
def test_los_pesos_van_con_dos_decimales_o_los_que_traiga_opus_hasta_seis(cifra, se_lee):
    assert notas.pesos(D(cifra)) == se_lee
