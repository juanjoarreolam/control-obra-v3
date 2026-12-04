"""Cada versión guarda el salario base y el FSR de su mano de obra, y la explosión de insumos
suma la mano de obra a salario base: jornales por salario base (spec #515, historias 22 y 33).

Las categorías del sintético traen FSR distintos (albañil 369.14 × 1.3545, peón 218.45 ×
1.37332): dividir el importe entre un solo factor, o el de cada una entre el suyo, da otra cifra.
Las cuentas están hechas a mano en cada prueba."""

from decimal import Decimal as D

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, versiones, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CT0_25X35,
    CT0_25X40,
    EXCAVACION,
    archivo_sintetico,
    con_cimentacion_y_losas,
    con_el_peon_dos_veces,
    con_jornales_distintos,
    concepto_de_la_cimentacion,
    de_otro_archivo,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db


def _salarios(version):
    return {
        s.insumo.clave: (s.salario_base, s.fsr) for s in versiones.salarios_en(version).values()
    }


def _con_salario_del_albanil(salario: str) -> list[dict]:
    return [
        {**fila, "SalarioBase": D(salario)} if fila["RecursoId"] == 201 else fila
        for fila in opus_sintetico.mano_de_obra()
    ]


def test_cada_version_guarda_el_salario_base_y_el_fsr_de_sus_categorias():
    obra = crear_obra()
    primera = publicar_sintetico(obra)

    segunda = publicar_sintetico(
        obra, modificado_en_opus(mano_de_obra=_con_salario_del_albanil("400"))
    )

    # Ni el material ni la cuadrilla (que no es insumo hoja: la explosión baja a sus categorías).
    assert _salarios(primera) == {
        "MO-ALB": (D("369.14"), D("1.3545")),
        "MO-PEON": (D("218.45"), D("1.37332")),
    }
    assert _salarios(segunda) == {
        "MO-ALB": (D("400"), D("1.3545")),
        "MO-PEON": (D("218.45"), D("1.37332")),
    }


def _de_un_renglon(version, renglon):
    return versiones.explosion_en(version, renglon)


def _de_varios(version, renglon):
    return versiones.explosiones_en(version, [renglon])[renglon.pk]


# Las dos lecturas de la explosión de un renglón: la de uno y la de varios en una consulta.
LECTURAS = pytest.mark.parametrize("explotar", [_de_un_renglon, _de_varios])


def _importes(insumos):
    """{clave: (importe, importe a salario base)}."""
    return {i.insumo.clave: (i.importe, i.importe_a_salario_base) for i in insumos}


@LECTURAS
def test_la_explosion_de_un_concepto_da_su_mano_de_obra_a_salario_base(explotar):
    version = publicar_sintetico(crear_obra(), con_jornales_distintos())
    muro = renglon_de_opus(version.presupuesto, 22)  # Muro × 40 m2 del Edificio 1

    importes = _importes(explotar(version, muro))

    # 40 × 0.13 = 5.2 jornales × 369.14 y 40 × 0.05 = 2 × 218.45. El importe entre el FSR da
    # 1,919.5275 y 436.8975.
    assert importes["MO-ALB"] == (D("2600"), D("1919.528"))
    assert importes["MO-PEON"] == (D("600"), D("436.9"))
    # Lo que no es mano de obra, vacío; la herramienta va en porcentaje de la mano de obra.
    assert {clave: base for clave, (_, base) in importes.items() if clave[:3] != "MO-"} == {
        "MAT-CEM": None,
        "MAT-ARE": None,
        "HE-MEN": None,
        "EQ-REV": None,
    }
    assert importes["MAT-CEM"][0] == D("800")


@LECTURAS
def test_la_explosion_de_un_agrupador_suma_la_de_sus_conceptos_por_categoria(explotar):
    version = publicar_sintetico(crear_obra(), con_jornales_distintos())
    edificio_1 = renglon_de_opus(version.presupuesto, 20)

    importes = _importes(explotar(version, edificio_1))

    # Muro × 40 y Firme × 120.004, con 0.1 de muro por m2: 52.0004 m2 de muro; 6.760052 jornales
    # de albañil × 369.14 y 2.60002 de peón × 218.45.
    assert importes["MO-ALB"] == (D("3380.026"), D("2495.40559528"))
    assert importes["MO-PEON"] == (D("780.006"), D("567.974369"))


def test_la_explosion_de_una_partida_de_varios_conceptos_suma_la_de_cada_uno():
    # La excavación (0.4 jornales de excavador por m3) y dos contraligas con la cuadrilla de
    # colado (0.5 y 0.1 jornales por m), con otras dos categorías de FSR distintos.
    salarios = [
        {"RecursoId": 231, "SalarioBase": D("369.14"), "FactorDeSalarioReal": D("1.3545")},
        {"RecursoId": 233, "SalarioBase": D("736.92"), "FactorDeSalarioReal": D("1.357")},
    ]
    archivo = con_cimentacion_y_losas(1, mano_de_obra_en_los_colados=True, mano_de_obra=salarios)
    presupuesto = publicar_sintetico(crear_obra(), archivo).presupuesto
    conceptos = [
        renglon_de_opus(presupuesto, concepto_de_la_cimentacion(1, cual))
        for cual in (EXCAVACION, CT0_25X40, CT0_25X35)
    ]
    eleccion = partidas.juntar(
        crear_usuario("control"), presupuesto, conceptos, "Excavación y CT-0"
    )
    (juntada,) = eleccion.creadas

    importes = _importes(vigente.explosion_por_partida([juntada])[juntada])

    # Excavación: 190 m3 × 0.4 = 76 jornales × 369.14. Colado: 157.133 m × 0.5 + 9.952 m × 0.1 =
    # 79.5617 jornales × 736.92 (el importe entre el FSR da 58,630.58).
    assert importes["MO-EXCAVADOR"] == (D("38000"), D("28054.64"))
    assert importes["MO-COLADO"] == (D("79561.7"), D("58630.607964"))
    assert importes["MAT-CONCRETO"][1] is None


# Una versión sin salarios: la de un archivo sin la tabla `ManoDeObra`, como las publicadas antes
# de que el importador la leyera.


@LECTURAS
def test_en_una_version_sin_salarios_la_mano_de_obra_va_vacia_y_su_importe_no_cambia(explotar):
    con = publicar_sintetico(crear_obra())
    sin = publicar_sintetico(crear_obra("Cumbres"), archivo_sintetico(mano_de_obra=[]))

    con_salarios = _importes(explotar(con, renglon_de_opus(con.presupuesto, 22)))
    sin_salarios = _importes(explotar(sin, renglon_de_opus(sin.presupuesto, 22)))

    # Muro × 40: 4 jornales de cada categoría, a 500 y 300 de costo.
    assert con_salarios["MO-ALB"] == (D("2000"), D("1476.56"))
    assert con_salarios["MO-PEON"] == (D("1200"), D("873.8"))
    assert sin_salarios["MO-ALB"] == (D("2000"), None)
    assert sin_salarios["MO-PEON"] == (D("1200"), None)
    assert {clave: importe for clave, (importe, _) in sin_salarios.items()} == {
        clave: importe for clave, (importe, _) in con_salarios.items()
    }


def test_la_suma_de_explosiones_queda_sin_salario_base_si_a_una_le_falta():
    obra = crear_obra()
    con = publicar_sintetico(obra)
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[]))
    muro_con = versiones.explosion_en(con, renglon_de_opus(con.presupuesto, 22))
    muro_sin = versiones.explosion_en(sin, renglon_de_opus(sin.presupuesto, 22))

    juntas = _importes(versiones.sumar_explosiones([muro_con, muro_sin]))
    dos_con_salario = _importes(versiones.sumar_explosiones([muro_con, muro_con]))

    assert juntas["MO-ALB"] == (D("4000"), None)
    assert dos_con_salario["MO-ALB"] == (D("4000"), D("2953.12"))


# Spec #725, ticket #726: con el peón dos veces (`con_el_peon_dos_veces`), publicar guarda un solo
# insumo por clave, con el salario de la primera copia (202), y todos sus jornales se leen a él. En
# los tres edificios, 7.80006 jornales de cada copia: 15.60012 de MO-PEON.


def _peon_de_todo_el_presupuesto(version):
    """(jornales, importe a salario base a centavos) del peón en la explosión de la raíz."""
    raiz = renglon_de_opus(version.presupuesto, 1)
    (peon,) = [i for i in versiones.explosion_en(version, raiz) if i.insumo.clave == "MO-PEON"]
    return peon.cantidad, peon.importe_a_salario_base.quantize(D("0.01"))


def test_con_el_peon_dos_veces_se_publica_con_el_salario_de_la_primera_copia():
    version = publicar_sintetico(crear_obra(), archivo_sintetico(**con_el_peon_dos_veces()))

    assert version.numero == 1
    assert version.presupuesto.vigente == version
    assert _salarios(version)["MO-PEON"] == (D("218.45"), D("1.37332"))
    # Todos a $218.45; con el de cada copia serían $3,575.94.
    assert _peon_de_todo_el_presupuesto(version) == (D("15.60012"), D("3407.85"))


def test_va_el_salario_de_la_primera_copia_no_el_menor():
    # El 202 a $240.00 × 1.25 y el 203 a $218.45 × 1.37332: los dos dan $300.00.
    archivo = archivo_sintetico(
        **con_el_peon_dos_veces(("218.45", "1.37332"), peon=("240.00", "1.25"))
    )

    version = publicar_sintetico(crear_obra(), archivo)

    assert _salarios(version)["MO-PEON"] == (D("240.00"), D("1.25"))
    assert _peon_de_todo_el_presupuesto(version) == (D("15.60012"), D("3744.03"))
