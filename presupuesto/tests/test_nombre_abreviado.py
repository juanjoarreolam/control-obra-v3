"""El nombre abreviado de una partida de control (#24, spec #20), el que pinta la hoja de avance:
lo arma el presupuesto, con las partes del nombre que ya da (`PartidaDeControl.partes_del_nombre`).
El agrupador va de subtítulo y lo propio, en tipo oración si es texto de Opus en mayúsculas, sin
deformar siglas ni especificaciones; el nombre corto de control de obra va tal cual.

Cada caso elige una partida en la cimentación y las losas de un edificio
(`prototipo_de_cimentacion_y_losas`), con la clave y la descripción de Opus del caso en sus
renglones, como si Opus las trajera."""

import pytest

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import nombre_abreviado, partidas, vigente
from presupuesto.models import Renglon
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CT0_25X35,
    CT0_25X40,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    losa,
    prototipo_de_cimentacion_y_losas,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

CONCRETO = 'CONCRETO F\u00b4C=250 KG/CM2 TMA 3/4" EN ZAPATAS'  # con el acento suelto de Opus
LOSA_N1, LOSA_N2 = losa(1, 1), losa(1, 2)


def _elegida(renglones, cambios=None, *, nombre="", juntar=False):
    """La partida de esos renglones de Opus (de varios conceptos, con `juntar`), con su
    `nombre` corto; antes, cada renglón de `cambios` (`{ID de Opus: campos}`) toma esa clave
    o esa descripción."""
    presupuesto = prototipo_de_cimentacion_y_losas(crear_obra(), edificios=1)
    for opus_id, campos in (cambios or {}).items():
        Renglon.objects.filter(presupuesto=presupuesto, opus_id=opus_id).update(**campos)
    elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in renglones]
    control = crear_usuario("control")
    if juntar:
        partidas.juntar(control, presupuesto, elegidos, nombre)
    else:
        partidas.elegir(
            control, presupuesto, elegidos, nombres={elegidos[0]: nombre} if nombre else None
        )
    (partida,) = vigente.partidas(presupuesto)
    return partida


def _partes(partida) -> tuple[str, str]:
    abreviado = partida.nombre_abreviado
    return abreviado.subtitulo, abreviado.nombre


def test_el_concepto_lleva_su_agrupador_de_subtitulo_y_lo_propio_en_tipo_oracion():
    a = _elegida(
        [concepto_de_la_cimentacion(1, LOSA_PLANA)],
        {concepto_de_la_cimentacion(1, LOSA_PLANA): {"descripcion": CONCRETO}},
    )

    assert _partes(a) == (
        "CIMENTACION EDIFICIO",
        'Concreto F\u00b4C=250 KG/CM2 TMA 3/4" en zapatas',
    )
    # El completo queda a la mano: el de siempre.
    assert a.nombre_abreviado.completo == a.nombre == f"CIMENTACION EDIFICIO › {CONCRETO}"


@pytest.mark.parametrize(
    ("renglones", "cambios", "nombre", "partes"),
    [
        (
            [concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA)],
            {concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA): {"descripcion": "FIRME DE CONCRETO"}},
            "",
            ("LOSA N1", "Firme de concreto"),
        ),
        (
            [concepto_de_la_losa(1, 2, CIMBRA_DE_LOSA)],
            {
                LOSA_N2: {"descripcion": ""},
                concepto_de_la_losa(1, 2, CIMBRA_DE_LOSA): {
                    "descripcion": "BARRENANCLA CON ADHESIVO HIT-RE 500"
                },
            },
            "",
            ("", "Barrenancla con adhesivo HIT-RE 500"),
        ),
        (
            [LOSA_N2],
            {LOSA_N2: {"clave": "M-02", "descripcion": "MURO N2"}},
            "",
            ("", "M-02 muro N2"),
        ),
        (
            [concepto_de_la_losa(1, 1, MALLA_DE_LOSA)],
            {
                concepto_de_la_losa(1, 1, MALLA_DE_LOSA): {
                    "descripcion": "Malla electrosoldada 6-6/6-6"
                }
            },
            "",
            ("LOSA N1", "Malla electrosoldada 6-6/6-6"),
        ),
        (
            [concepto_de_la_losa(1, 1, ANCLAJE)],
            {LOSA_N1: {"descripcion": "MURO N1"}},
            "Fierro",
            ("MURO N1", "Fierro"),
        ),
        (
            [concepto_de_la_losa(1, 1, ANCLAJE)],
            {LOSA_N1: {"descripcion": "MURO N1"}},
            "MALLA",
            ("MURO N1", "MALLA"),
        ),
    ],
    ids=[
        "B",
        "D_sin_agrupador_en_su_nombre",
        "C_agrupador_con_su_clave",
        "texto_que_no_va_en_mayusculas",
        "nombre_corto",
        "nombre_corto_en_mayusculas",
    ],
)
def test_el_nombre_abreviado_de_cada_clase_de_partida(renglones, cambios, nombre, partes):
    partida = _elegida(renglones, cambios, nombre=nombre)

    assert _partes(partida) == partes


def test_la_de_varios_conceptos_lleva_su_agrupador_y_su_nombre_corto():
    contraligas = _elegida(
        [concepto_de_la_cimentacion(1, CT0_25X40), concepto_de_la_cimentacion(1, CT0_25X35)],
        nombre="Contraligas",
        juntar=True,
    )

    assert _partes(contraligas) == ("CIMENTACION EDIFICIO", "Contraligas")


@pytest.mark.parametrize(
    ("texto", "en_tipo_oracion"),
    [
        (CONCRETO, 'Concreto F\u00b4C=250 KG/CM2 TMA 3/4" en zapatas'),
        ("FIRME DE CONCRETO", "Firme de concreto"),
        ("TUBO DE PVC (HIDRAULICO)", "Tubo de PVC (hidraulico)"),
        # Sin vocales es sigla aunque pase de tres letras; «TUBO», con vocales, no lo es.
        ("TUBO DE CPVC HIDRAULICO", "Tubo de CPVC hidraulico"),
        ("EN ZAPATAS", "En zapatas"),
        ("Malla electrosoldada 6-6/6-6", "Malla electrosoldada 6-6/6-6"),
        ("M-02", "M-02"),
        # Unida con «-» o «/», es sigla si lo es alguna de sus partes: «HIT», de tres letras.
        ("ANCLAJE HIT-RE 500", "Anclaje HIT-RE 500"),
    ],
)
def test_el_tipo_oracion_conserva_siglas_y_especificaciones(texto, en_tipo_oracion):
    assert nombre_abreviado.en_tipo_oracion(texto) == en_tipo_oracion


@pytest.mark.parametrize(
    ("texto", "en_tipo_oracion"),
    [
        ("RED DE GAS", "Red de gas"),
        ("CAL HIDRATADA EN MURO", "Cal hidratada en muro"),
        ("LUZ DE EMERGENCIA", "Luz de emergencia"),
        ("CIMBRADO/DESCIMBRADO DE LOSA", "Cimbrado/descimbrado de losa"),
        ("SUB-BASE COMPACTADA AL 95%", "Sub-base compactada al 95%"),
    ],
)
def test_las_palabras_comunes_cortas_o_unidas_no_son_siglas(texto, en_tipo_oracion):
    """Una palabra común de tres letras («RED», «GAS», «CAL», «LUZ», «SUB») no es sigla, ni
    una unida con «/» o «-» cuyas partes son palabras («CIMBRADO/DESCIMBRADO», «SUB-BASE»).
    Control: «TMA» y «HIT-RE» siguen siendo siglas (el caso de arriba)."""
    assert nombre_abreviado.en_tipo_oracion(texto) == en_tipo_oracion
