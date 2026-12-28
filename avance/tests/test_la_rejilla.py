"""La rejilla de captura de la hoja de avance (#24, spec #20): lo que pinta el servidor. Las
partidas del lote, agrupadas por etiqueta de ubicación, en siete columnas: Partida (su nombre
abreviado), Unidad y Total (su medida del avance, «—» sin ella), Llevaba (la cantidad de su
última captura o la derivada del %, y su %), Hoy (vacío al abrir), Nuevo % y Δ (sin cifra: las
llena el navegador). Cada grupo, con su %, cuántas partidas tiene y, a quien ve costos, su
importe. Quien no captura la ve en solo lectura.

Los datos son A, B, C y D de los casos del ticket (`avance.tests.utiles.CUATRO`) en el lote
«Edificio A»: A, concepto de «CIMENTACION EDIFICIO», 51.80 M3, PB; B, de «LOSA N1», 498.80 M2,
de un contratista, N1; C, el agrupador «M-02 MURO N2», sin medida, N2; D, un concepto sin
agrupador en su nombre, 5 PZA, N2. Lo que cambia la medida la pone en el renglón de la versión
vigente, como si Opus la trajera (`medir`)."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from avance.tests.rejilla import abrir, hoy, llevaba, renglon, url
from avance.tests.utiles import (
    CONCRETO_EN_ZAPATAS,
    OPUS_A,
    OPUS_B,
    OPUS_D,
    alcance_falso,
    cuatro,
    de_la_rejilla,
    medir,
    renglon_de_la_rejilla,
    ya_en,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import TipoDeRenglon
from tests.elementos import columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def h(obra, control):
    """A, B, C y D; B, en el alcance de un contratista."""
    datos = cuatro(obra, control)
    with alcance_falso() as falso:
        falso.dar(datos.b)
        yield datos


def _hoja(client, quien, datos) -> str:
    return abrir(client, quien, datos)


def _celda(html: str, partida, marca: str) -> str:
    return texto(elemento(renglon(html, partida), f"[data-{marca}]"))


def _medida(html: str, partida) -> tuple[str, str]:
    return _celda(html, partida, "unidad"), _celda(html, partida, "total")


def _pks(html: str) -> list[int]:
    return [int(pk) for pk in re.findall(r'data-renglon="(\d+)"', elemento(html, "[data-rejilla]"))]


# Las columnas y la medida


def test_la_rejilla_trae_las_siete_columnas_y_un_renglon_por_partida(client, h):
    html = _hoja(client, h.residente, h)

    assert columnas(elemento(html, "[data-rejilla]")) == [
        "Partida",
        "Unidad",
        "Total",
        "Llevaba",
        "Hoy",
        "Nuevo %",
        "Δ",
    ]
    assert _pks(html) == [h.a.pk, h.b.pk, h.c.pk, h.d.pk]
    assert _medida(html, h.a) == ("M3", "51.8")
    assert _medida(html, h.b) == ("M2", "498.8")
    assert _medida(html, h.d) == ("PZA", "5")


def test_la_que_no_tiene_medida_dice_raya_y_su_hoy_va_en_porcentaje(client, h):
    html = _hoja(client, h.residente, h)

    assert _medida(html, h.c) == ("—", "—")
    assert f'name="porcentaje-{h.c.pk}"' in hoy(html, h.c)
    assert texto(elemento(renglon(html, h.c), "[data-hoy]")) == "%"
    # Control: la de A, con medida, va en cantidad contra ella.
    assert f'name="cantidad-{h.a.pk}"' in hoy(html, h.a)
    assert texto(elemento(renglon(html, h.a), "[data-hoy]")) == "de 51.8 M3"


def test_en_porcentaje_con_total_en_cero_o_sin_unidad_no_hay_medida(client, h):
    medir(h.presupuesto, OPUS_A, "51.80", "%")
    medir(h.presupuesto, OPUS_B, "0", "M2")
    medir(h.presupuesto, OPUS_D, "5", "")

    html = _hoja(client, h.residente, h)

    for partida in (h.a, h.b, h.d):
        assert _medida(html, partida) == ("—", "—")
        assert f'name="porcentaje-{partida.pk}"' in hoy(html, partida)
        assert llevaba(html, partida) == (None, "0 %", False)


@pytest.mark.parametrize(
    ("segundo", "medida"),
    [(("30.25", "m2"), ("M2", "42.75")), (("3", "M3"), ("—", "—"))],
    ids=["M2_y_m2", "M2_y_M3"],
)
def test_la_de_varios_conceptos_suma_su_medida_si_van_en_la_misma_unidad(
    client, obra, control, segundo, medida
):
    cantidad, unidad = segundo
    v = de_la_rejilla(
        obra,
        control,
        [
            (
                "",
                "CIMENTACION EDIFICIO",
                [
                    ("CONTRALIGA CT-0", "M2", "12.5", "2500", "0"),
                    ("CT-1", unidad, cantidad, "600", "0"),
                ],
            )
        ],
        (),
        juntas={"Contraligas": [renglon_de_la_rejilla(1, 1), renglon_de_la_rejilla(1, 2)]},
    )
    (contraligas,) = v.partidas

    html = _hoja(client, v.residente, v)

    assert _medida(html, contraligas) == medida


def test_al_abrir_nuevo_y_delta_no_traen_cifra(client, h):
    ya_en(h, h.a, 33)

    html = _hoja(client, h.residente, h)

    renglones = elementos(elemento(html, "[data-rejilla]"), "[data-renglon]")
    assert len(renglones) == 4
    for fila in renglones:
        assert texto(elemento(fila, "[data-nuevo]")) == ""
        assert texto(elemento(fila, "[data-delta]")) == ""


def test_sin_lotes_la_hoja_del_presupuesto_es_la_misma_rejilla(client):
    obra = crear_obra("Urbanización")
    u = de_la_rejilla(
        obra,
        crear_usuario("control"),
        [
            (
                "",
                "CALLES",
                [("GUARNICION", "ML", "12", "2400", "0"), ("REGISTRO", "PZA", "5", "1000", "0")],
            )
        ],
        (renglon_de_la_rejilla(1, 1), renglon_de_la_rejilla(1, 2)),
        con_lotes=False,
    )
    guarnicion, registro = u.partidas
    assert u.lote is None

    html = _hoja(client, u.residente, u)

    assert len(columnas(elemento(html, "[data-rejilla]"))) == 7
    assert _pks(html) == [guarnicion.pk, registro.pk]
    assert _medida(html, registro) == ("PZA", "5")


# Los encabezados de grupo


@pytest.fixture
def pb(obra, control):
    """El grupo PB con tres partidas de importe sin la bolsa $10,000.00 al 50 %, $30,000.00 al
    0 % y $10,000.00 al 100 %; la primera lleva además $1,000.00 de mano de obra en porcentaje
    (la bolsa de la obra). Y en N3, una de importe $0.00."""
    datos = de_la_rejilla(
        obra,
        control,
        [
            (
                "",
                "CIMENTACION EDIFICIO",
                [
                    ("CONCRETO UNO", "M3", "1", "11000", "1000"),
                    ("CONCRETO DOS", "M3", "1", "30000", "0"),
                    ("CONCRETO TRES", "M3", "1", "10000", "0"),
                    ("CONCRETO CERO", "M3", "1", "0", "0"),
                ],
            )
        ],
        [renglon_de_la_rejilla(1, j) for j in (1, 2, 3, 4)],
        ("PB", "PB", "PB", "N3"),
    )
    uno, _, tres, _ = datos.partidas
    ya_en(datos, uno, 50)
    ya_en(datos, tres, 100)
    return datos


def _banda(html: str, grupo: str) -> str:
    return elemento(elemento(html, f'[data-grupo="{grupo}"]'), "[data-banda]")


def _del_grupo(html: str, grupo: str) -> tuple[str, str, str, str | None]:
    """(etiqueta, cuántas partidas, %, importe o None sin él)."""
    banda = _banda(html, grupo)
    importe = None
    if "data-importe-del-grupo" in banda:
        importe = texto(elemento(banda, "[data-importe-del-grupo]"))
    return (
        texto(banda).split(" ")[0],
        texto(elemento(banda, "[data-cuenta]")),
        texto(elemento(banda, "[data-avance-del-grupo]")),
        importe,
    )


def test_el_grupo_pondera_sin_la_bolsa_y_a_quien_ve_la_bolsa_le_da_su_importe_con_ella(
    client, obra, pb
):
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)

    html = _hoja(client, direccion, pb)

    # Ni 50 % (promedio simple) ni 30.4 % (ponderado con la bolsa).
    assert _del_grupo(html, "PB") == ("PB", "3 partidas", "30 %", "de $51,000.00")


def test_a_quien_ve_costos_sin_la_bolsa_el_importe_va_sin_ella(client, pb):
    html = _hoja(client, pb.residente, pb)

    assert _del_grupo(html, "PB") == ("PB", "3 partidas", "30 %", "de $50,000.00")


@pytest.fixture
def con_centavos(obra, control):
    """El grupo PB con dos partidas de $12,345.67 y $23,456.78 ($35,802.45), la primera al 50 %."""
    datos = de_la_rejilla(
        obra,
        control,
        [
            (
                "",
                "CIMENTACION EDIFICIO",
                [
                    ("CONCRETO UNO", "M3", "1", "12345.67", "0"),
                    ("CONCRETO DOS", "M3", "1", "23456.78", "0"),
                ],
            )
        ],
        [renglon_de_la_rejilla(1, j) for j in (1, 2)],
        ("PB", "PB"),
    )
    ya_en(datos, datos.partidas[0], 50)
    return datos


def test_sin_ver_costos_la_hoja_no_lleva_ningun_monto(client, obra, con_centavos):
    consulta = con_rol(
        crear_administrador(), crear_usuario("consulta"), obra, Accion.VER_PRESUPUESTOS
    )
    montos = (D("35802.45"), D("12345.67"), D("23456.78"))

    html = _hoja(client, consulta, con_centavos)

    assert _del_grupo(html, "PB")[3] is None
    assert not any(muestra_monto(html, monto) for monto in montos)
    # Control: a quien ve costos, la misma hoja le da el importe del grupo.
    assert muestra_monto(_hoja(client, con_centavos.residente, con_centavos), D("35802.45"))


def test_el_grupo_cuenta_sus_partidas_en_singular_y_plural(client, h):
    html = _hoja(client, h.residente, h)

    assert _del_grupo(html, "N2")[:2] == ("N2", "2 partidas")
    assert _del_grupo(html, "N1")[:2] == ("N1", "1 partida")


def test_el_grupo_sin_importe_lo_dice_en_lugar_del_porcentaje(client, pb):
    html = _hoja(client, pb.residente, pb)

    assert _del_grupo(html, "N3") == ("N3", "1 partida", "sin importe", None)
    assert _del_grupo(html, "PB")[2] == "30 %"  # control


def test_el_resumen_del_lote_no_lleva_monto_ni_a_quien_ve_la_bolsa(client, obra, pb):
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)

    html = _hoja(client, direccion, pb)

    resumen = elemento(html, "[data-resumen-de-avance]")
    assert "$" not in resumen and "30 %" in texto(resumen)
    assert "$51,000.00" in texto(_banda(html, "PB"))  # control: el grupo sí


# Llevaba


def test_la_cantidad_de_su_ultima_captura_contra_el_total_de_hoy_no_es_derivada(client, h):
    medir(h.presupuesto, OPUS_A, "40", "M2")
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == ("18.5", "46 %", False)  # derivada daría 18.4


def test_si_el_total_cambio_la_cantidad_sale_del_porcentaje_y_se_marca(client, h):
    medir(h.presupuesto, OPUS_A, "36", "M2")
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == ("16.56", "46 %", True)
    # La marca dice por qué en el renglón, en su línea del celular y en el panel inferior.
    por_que = (
        'title="Sale del % por el total de hoy: la última captura no se hizo contra este total"'
    )
    fila = renglon(html, h.a)
    assert por_que in elemento(fila, "[data-derivada]")
    assert por_que in elemento(fila, "[data-corto-derivada]")
    assert por_que in elemento(html, "[data-hoja-derivada]")
    assert "hidden" in elemento(html, "[data-hoja-derivada]")  # hasta que el script la muestre


@pytest.mark.parametrize(
    ("unidad_de_hoy", "esperado"),
    [("ML", ("18.4", "46 %", True)), ("m2", ("18.5", "46 %", False))],
    ids=["otra_unidad", "la_misma_escrita_distinto"],
)
def test_si_la_unidad_cambio_con_el_mismo_total_la_cantidad_sale_del_porcentaje_y_se_marca(
    client, h, unidad_de_hoy, esperado
):
    """18.5 M2 no son 18.5 ML: la cantidad de la última captura solo se lleva si se hizo contra
    el total y la unidad de hoy. «m2» sí es la misma unidad que «M2»."""
    medir(h.presupuesto, OPUS_A, "40", unidad_de_hoy)
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == esperado
    assert _medida(html, h.a)[1] == "40"


def test_tras_una_captura_en_porcentaje_la_cantidad_sale_del_porcentaje(client, h):
    medir(h.presupuesto, OPUS_A, "40", "M2")
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))
    ya_en(h, h.a, 50)

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == ("20", "50 %", True)


@pytest.mark.parametrize(
    ("cual", "paso", "esperado"),
    [
        ("a", 33, ("17.094", "33 %", True)),
        ("b", 40, ("199.52", "40 %", True)),
        ("c", 40, (None, "40 %", False)),
    ],
    ids=["A_al_33", "B_al_40", "C_sin_medida"],
)
def test_la_captura_de_antes_de_la_medida_da_la_cantidad_derivada_con_sus_decimales(
    client, h, cual, paso, esperado
):
    partida = getattr(h, cual)
    ya_en(h, partida, paso)

    html = _hoja(client, h.residente, h)

    assert llevaba(html, partida) == esperado


def test_si_pierde_su_medida_solo_lleva_el_porcentaje(client, obra, control):
    v = de_la_rejilla(
        obra,
        control,
        [
            (
                "",
                "CIMENTACION EDIFICIO",
                [("CONTRALIGA CT-0", "M2", "20", "4000", "0"), ("CT-1", "M2", "20", "4000", "0")],
            )
        ],
        (),
        juntas={"Contraligas": [renglon_de_la_rejilla(1, 1), renglon_de_la_rejilla(1, 2)]},
    )
    (contraligas,) = v.partidas
    ya_en(v, contraligas, 46, ("18.5", "40", "M2"))
    assert llevaba(_hoja(client, v.residente, v), contraligas) == ("18.5", "46 %", False)
    medir(v.presupuesto, renglon_de_la_rejilla(1, 2), "20", "M3")  # ya no van en la misma

    html = _hoja(client, v.residente, v)

    assert llevaba(html, contraligas) == (None, "46 %", False)


def test_mas_de_lo_presupuestado_lleva_lo_que_se_escribio(client, h):
    medir(h.presupuesto, OPUS_A, "120", "M2")
    ya_en(h, h.a, 100, ("130", "120", "M2"))

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == ("130", "100 %", False)


def test_con_medida_y_sin_capturas_lleva_cero(client, h):
    medir(h.presupuesto, OPUS_A, "40", "M2")

    html = _hoja(client, h.residente, h)

    assert llevaba(html, h.a) == ("0", "0 %", False)


# El formato de las cantidades


@pytest.mark.parametrize(
    ("total", "se_lee"),
    [("7.125", "7.125"), ("1234.5", "1,234.5"), ("40.000000", "40"), ("2.123456", "2.123456")],
)
def test_las_cantidades_van_con_todos_sus_decimales_y_comas_de_miles(client, h, total, se_lee):
    medir(h.presupuesto, OPUS_A, total, "M3")

    html = _hoja(client, h.residente, h)

    assert _medida(html, h.a) == ("M3", se_lee)
    assert texto(elemento(renglon(html, h.a), "[data-hoy]")) == f"de {se_lee} M3"


# El nombre abreviado


def _nombre(html: str, partida) -> tuple[str | None, str]:
    """(subtítulo o None sin él, nombre)."""
    celda = elemento(renglon(html, partida), "[data-partida]")
    subtitulo = texto(elemento(celda, "[data-subtitulo]")) if "data-subtitulo" in celda else None
    return subtitulo, texto(elemento(celda, "[data-nombre]"))


def test_la_partida_va_con_su_nombre_abreviado_y_el_agrupador_de_subtitulo(client, h):
    html = _hoja(client, h.residente, h)

    assert _nombre(html, h.a) == (
        "CIMENTACION EDIFICIO",
        'Concreto F\u00b4C=250 KG/CM2 TMA 3/4" en zapatas',
    )
    assert _nombre(html, h.b) == ("LOSA N1", "Firme de concreto")
    assert _nombre(html, h.d) == (None, "Barrenancla con adhesivo HIT-RE 500")
    assert _nombre(html, h.c) == (None, "M-02 muro N2")


def test_el_nombre_completo_queda_a_la_mano_y_es_el_que_da_el_presupuesto(client, h):
    html = _hoja(client, h.residente, h)

    nombre = elemento(renglon(html, h.a), "[data-nombre]")
    completo = f"CIMENTACION EDIFICIO › {CONCRETO_EN_ZAPATAS}"
    assert re.search(r'title="([^"]*)"', nombre)[1].replace("&quot;", '"') == completo
    abreviado = h.a.nombre_abreviado  # lo arma el presupuesto, sin avance
    assert (abreviado.subtitulo, abreviado.nombre) == _nombre(html, h.a)
    assert abreviado.completo == completo


# «Hoy» vacío y un solo botón


def test_hoy_abre_vacio_aunque_la_partida_lleve_avance(client, h):
    ya_en(h, h.a, 33)

    html = _hoja(client, h.residente, h)

    assert 'value=""' in hoy(html, h.a)
    # Sin su `name`, que lleva el pk de la partida: puede traer un 33 (cantidad-1133).
    campo = re.sub(r'name="[^"]*"', "", hoy(html, h.a))
    assert "17.094" not in campo and "33" not in campo
    assert llevaba(html, h.a) == ("17.094", "33 %", True)  # control: lo que llevaba, sí


def test_un_solo_boton_registra_la_hoja_sin_botones_de_paso(client, h):
    html = _hoja(client, h.residente, h)

    formulario = elemento(html, "[data-rejilla-de-avance]")
    botones = re.findall(r'<button[^>]*type="submit"[^>]*>(.*?)</button>', formulario, re.S)
    assert [texto(b) for b in botones] == ["Registrar avance"]
    assert 'name="tocar"' not in html and 'name="paso"' not in html


# Solo lectura


@pytest.fixture
def consulta(obra):
    """Con «Ver presupuestos, lotes, partidas de control y su avance», sin «Capturar avance»."""
    return con_rol(crear_administrador(), crear_usuario("consulta"), obra, Accion.VER_PRESUPUESTOS)


def test_quien_no_captura_ve_la_rejilla_en_solo_lectura(client, h, consulta):
    ya_en(h, h.a, 33)

    html = _hoja(client, consulta, h)

    assert columnas(elemento(html, "[data-rejilla]")) == ["Partida", "Unidad", "Total", "Llevaba"]
    assert llevaba(html, h.a) == ("17.094", "33 %", True)
    assert _del_grupo(html, "PB")[:2] == ("PB", "1 partida")
    assert "data-hoy" not in html and 'name="maistro"' not in html
    assert 'name="motivo"' not in html and "data-fotos" not in html
    assert "Registrar avance" not in html
    # Control: el residente sí tiene «Hoy» en A.
    assert f'name="cantidad-{h.a.pk}"' in hoy(_hoja(client, h.residente, h), h.a)


# Cuántas consultas


def _con_n_de_cada_clase(obra, control, n: int, residente: str):
    """n partidas de varios conceptos («M2» y «m2»), n de agrupador y n de concepto, con capturas
    en cantidad y sin ella y un total que cambió desde la última captura."""
    agrupadores, elegidos, juntas = [], [], {}
    for i in range(n):
        base = 3 * i
        agrupadores += [
            (
                "",
                f"CIMENTACION {i}",
                [
                    ("CONTRALIGA CT-0", "M2", "12.5", "2500", "0"),
                    ("CT-1", "m2", "30.25", "6050", "0"),
                ],
            ),
            ("", f"MURO {i}", [("MURO DE BLOCK", "M2", "10", "2000", "0")]),
            ("", f"LOSA {i}", [("FIRME DE CONCRETO", "M2", "36", "7200", "0")]),
        ]
        elegidos += [renglon_de_la_rejilla(base + 2), renglon_de_la_rejilla(base + 3, 1)]
        juntas[f"Contraligas {i}"] = [
            renglon_de_la_rejilla(base + 1, 1),
            renglon_de_la_rejilla(base + 1, 2),
        ]
    datos = de_la_rejilla(obra, control, agrupadores, elegidos, juntas=juntas, residente=residente)
    for partida in datos.partidas:
        if partida.renglon_id is None:
            ya_en(datos, partida, 46, ("20", "42.75", "M2"))  # su total de hoy
        elif partida.renglon.tipo == TipoDeRenglon.CONCEPTO:
            ya_en(datos, partida, 46, ("18.5", "40", "M2"))  # el de hoy es 36
        else:
            ya_en(datos, partida, 40)
    return datos


def _consultas(client, quien, datos) -> int:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url(datos))
    assert respuesta.status_code == 200
    return len(consultas)


def test_abrir_la_hoja_hace_las_mismas_consultas_con_3_partidas_que_con_30(client, control):
    tres = _con_n_de_cada_clase(crear_obra("Tres"), control, 1, "residente-3")
    treinta = _con_n_de_cada_clase(crear_obra("Treinta"), control, 10, "residente-30")
    direccion = crear_usuario("direccion")
    for datos in (tres, treinta):
        asignar(direccion, "direccion", datos.obra)
    html = _hoja(client, treinta.residente, treinta)
    assert len(re.findall(r"data-renglon=", elemento(html, "[data-rejilla]"))) == 30
    assert "data-derivada" in html and "$" in html  # derivadas, e importes de los grupos

    assert _consultas(client, tres.residente, tres) == _consultas(
        client, treinta.residente, treinta
    )
    assert _consultas(client, direccion, tres) == _consultas(client, direccion, treinta)
