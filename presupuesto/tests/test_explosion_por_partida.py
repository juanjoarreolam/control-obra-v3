"""La explosión de insumos de un renglón dice de qué partida de control viene cada insumo (spec
#329, historias 20 a 25): conserva la tabla consolidada («Total del renglón») y debajo pone una
sección por partida contenida y, al final, «Sin partida de control».

El prototipo de muros de dos edificios (lotes «Entrega de Edificio 1» y «2»): en el Edificio 1
(rama modelo, replicada al 2) son partida el agrupador «MURO N1» (sus tres conceptos: cimbra,
malla y concreto, $445 mil) y la malla del «MURO N2» (nombre corto «Fierro», $66,500). La cimbra
y el concreto del «MURO N2» ($48,500 y $107,500) no tienen partida. Cada concepto trae un solo
insumo: MO-CIMB, MAT-MALLA y MAT-CONC; en N1, 100 de cada uno, en N2, 50."""

import io
import itertools
import re

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    CIMBRA,
    CIMBRA_DE_LOSA,
    FIERRO,
    MALLA,
    arriba_de_los_lotes,
    con_muros_de_conceptos,
    concepto_de_la_losa,
    concepto_del_muro,
    muro,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

EDIFICIO_1, EDIFICIO_2 = "Entrega de Edificio 1", "Entrega de Edificio 2"


def malla(edificio):
    return concepto_del_muro(edificio, 2, MALLA)


@pytest.fixture
def muros():
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=2)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, muro(1, 1)), renglon_de_opus(presupuesto, malla(1))],
    )
    fierro = PartidaDeControl.objects.get(renglon__opus_id=malla(1))
    partidas.nombrar(control, presupuesto, {fierro: "Fierro"})
    return presupuesto


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-explosion")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _explosion(client, presupuesto, opus_id, version=None) -> str:
    """La explosión dividida por partida de control (desde la spec #515, una opción)."""
    url = reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )
    url += "?division=partida-de-control"
    respuesta = client.get(url if version is None else f"{url}&version={version}")
    assert respuesta.status_code == 200
    return respuesta.text


def _partida(presupuesto, opus_id) -> PartidaDeControl:
    return next(p for p in vigente.partidas(presupuesto) if p.renglon.opus_id == opus_id)


def _de_lote(presupuesto, opus_id, lote) -> PartidaDeControl:
    """La partida que en `lote` ocupa el lugar de la de `opus_id` del Edificio 1 (o ella misma)."""
    nombre = _partida(presupuesto, opus_id).nombre
    return next(
        p for p in vigente.partidas(presupuesto) if p.nombre == nombre and p.lote.nombre == lote
    )


def _insumos(html) -> list[tuple[str, str]]:
    """(clave, cantidad) de cada renglón de insumo del elemento, en orden."""
    return [
        (_texto(elemento(fila, "[data-clave]")), _texto(elemento(fila, "[data-cantidad]")))
        for fila in elementos(html, "[data-insumo]")
    ]


def _texto(html) -> str:
    return re.sub(r"<[^>]*>", "", html).strip()


def _seccion(html, partida) -> str:
    return elemento(html, f"[data-partida={partida.pk}]")


def test_la_explosion_del_lote_conserva_el_total_y_pone_cada_partida_y_lo_sin_partida(
    client, muros
):
    html = _explosion(_quien(client, "compras", muros.obra), muros, 1000)
    muro_n1, fierro = _partida(muros, muro(1, 1)), _partida(muros, malla(1))

    total = elemento(html, "[data-total]")
    assert "Total del renglón" in total
    assert _insumos(total) == [("MAT-CONC", "150"), ("MAT-MALLA", "150"), ("MO-CIMB", "150")]
    assert muestra_monto(total, "667500.00")

    de_muro = _seccion(html, muro_n1)
    assert "MURO N1" in elemento(de_muro, "[data-banda]")
    assert EDIFICIO_1 in elemento(de_muro, "[data-banda]")
    assert "N1" in elemento(de_muro, "[data-banda]")
    assert _insumos(de_muro) == [("MAT-CONC", "100"), ("MAT-MALLA", "100"), ("MO-CIMB", "100")]
    assert muestra_monto(elemento(de_muro, "[data-subtotal-de-grupo]"), "445000.00")

    de_fierro = _seccion(html, fierro)
    assert "MURO N2 › Fierro" in elemento(de_fierro, "[data-banda]")
    assert "N2" in elemento(de_fierro, "[data-banda]")
    assert _insumos(de_fierro) == [("MAT-MALLA", "50")]
    assert muestra_monto(elemento(de_fierro, "[data-subtotal-de-grupo]"), "66500.00")

    sin = elemento(html, "[data-sin-partida-de-control]")
    assert "Sin partida de control" in elemento(sin, "[data-banda]")
    assert _insumos(sin) == [("MAT-CONC", "50"), ("MO-CIMB", "50")]
    assert muestra_monto(elemento(sin, "[data-subtotal-de-grupo]"), "156000.00")

    # En el orden del árbol, y lo sin partida al final.
    de_muro_en, de_fierro_en = (html.index(f'data-partida="{p.pk}"') for p in (muro_n1, fierro))
    assert de_muro_en < de_fierro_en < html.index("data-sin-partida-de-control")


def test_la_raiz_agrupa_por_lote_con_las_partidas_plegadas(client, muros):
    html = _explosion(_quien(client, "compras", muros.obra), muros, 1)

    assert _insumos(elemento(html, "[data-total]")) == [
        ("MAT-CONC", "300"),
        ("MAT-MALLA", "300"),
        ("MO-CIMB", "300"),
    ]
    lotes = elementos(html, "[data-lote]")
    assert len(lotes) == 2
    for lote, nombre in zip(lotes, (EDIFICIO_1, EDIFICIO_2), strict=True):
        assert lote.startswith("<details")
        assert " open" not in lote.split(">", 1)[0]
        assert nombre in elemento(lote, "[data-resumen-del-lote]")
        muro_n1 = _de_lote(muros, muro(1, 1), nombre)
        fierro = _de_lote(muros, malla(1), nombre)
        assert _insumos(_seccion(lote, muro_n1)) == [
            ("MAT-CONC", "100"),
            ("MAT-MALLA", "100"),
            ("MO-CIMB", "100"),
        ]
        assert _insumos(_seccion(lote, fierro)) == [("MAT-MALLA", "50")]
    # La réplica del Edificio 2 no está en el lote del Edificio 1.
    assert f'data-partida="{_de_lote(muros, muro(1, 1), EDIFICIO_2).pk}"' not in lotes[0]
    assert f'data-partida="{_de_lote(muros, muro(1, 1), EDIFICIO_1).pk}"' in lotes[0]
    sin = elemento(html, "[data-sin-partida-de-control]")
    assert _insumos(sin) == [("MAT-CONC", "100"), ("MO-CIMB", "100")]
    assert muestra_monto(elemento(sin, "[data-subtotal-de-grupo]"), "312000.00")


def test_si_el_renglon_es_una_partida_o_esta_dentro_de_una_sale_un_solo_encabezado(client, muros):
    client = _quien(client, "compras", muros.obra)
    es_partida = _explosion(client, muros, muro(1, 1))
    dentro = _explosion(client, muros, concepto_del_muro(2, 1, CIMBRA))
    contiene = _explosion(client, muros, muro(1, 2))

    encabezado = elemento(es_partida, "[data-partida-de-la-explosion]")
    assert "MURO N1" in encabezado
    assert EDIFICIO_1 in encabezado
    en = elemento(dentro, "[data-partida-de-la-explosion]")
    assert "MURO N1" in en
    assert EDIFICIO_2 in en
    for html in (es_partida, dentro):
        assert "data-partida=" not in html
        assert "data-sin-partida-de-control" not in html
        assert "data-total" in html
    assert _insumos(elemento(dentro, "[data-total]")) == [("MO-CIMB", "100")]
    # Control: «MURO N2» no es partida, contiene al fierro y deja fuera la cimbra y el concreto.
    assert "data-partida-de-la-explosion" not in contiene
    assert _insumos(_seccion(contiene, _partida(muros, malla(1)))) == [("MAT-MALLA", "50")]
    assert _insumos(elemento(contiene, "[data-sin-partida-de-control]")) == [
        ("MAT-CONC", "50"),
        ("MO-CIMB", "50"),
    ]


def test_sin_permiso_de_costos_no_sale_ningun_importe_ni_subtotal(client, muros):
    sin_costos = _explosion(_quien(client, "almacenista", muros.obra), muros, 1000)
    con_costos = _explosion(_quien(client, "compras", muros.obra), muros, 1000)

    assert "data-partida=" in sin_costos
    assert "data-subtotal-de-grupo" not in sin_costos
    for monto in ("445000.00", "66500.00", "156000.00", "667500.00"):
        assert not muestra_monto(sin_costos, monto)
        assert muestra_monto(con_costos, monto)


def test_una_version_que_no_es_la_vigente_solo_trae_el_total(client, muros):
    publicar_sintetico(muros.obra, con_muros_de_conceptos(2, con_curado_en=(1,)))
    client = _quien(client, "compras", muros.obra)
    anterior = _explosion(client, muros, 1000, version=1)
    vigente_ = _explosion(client, muros, 1000)

    assert _insumos(elemento(anterior, "[data-total]")) == [
        ("MAT-CONC", "150"),
        ("MAT-MALLA", "150"),
        ("MO-CIMB", "150"),
    ]
    assert "data-partida" not in anterior
    assert "data-sin-partida-de-control" not in anterior
    # Control: la vigente (con el curado nuevo) sí trae las secciones.
    assert "data-partida=" in vigente_
    # El curado del «MURO N2» (500 m2 × 0.1) no tiene partida; el del «MURO N1» es de ella.
    assert ("MO-CURA", "50") in _insumos(elemento(vigente_, "[data-sin-partida-de-control]"))


# Sin lotes, el «Edificio 1» del sintético (renglón 20): partida su «Muros» (renglón 21, Muro
# × 40 m2 a $113.40 = $4,536; de eso, $96 de herramienta menor, `(%)mo`: la bolsa de la obra).
# La cimentación (Firme × 120.004 a $111.34 = $13,360.80) no tiene partida.
MUROS_CON_BOLSA, MUROS_SIN_BOLSA = "4536.00", "4440.00"


def test_sin_permiso_de_la_bolsa_el_subtotal_de_la_partida_no_la_cuenta(client):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    de_muros = _partida(presupuesto, 21)

    residente = _seccion(_explosion(_quien(client, "residente", obra), presupuesto, 20), de_muros)
    compras = _seccion(_explosion(_quien(client, "compras", obra), presupuesto, 20), de_muros)

    assert "Muros" in elemento(residente, "[data-banda]")
    assert muestra_monto(elemento(residente, "[data-subtotal-de-grupo]"), MUROS_SIN_BOLSA)
    assert not muestra_monto(residente, MUROS_CON_BOLSA)
    assert muestra_monto(elemento(compras, "[data-subtotal-de-grupo]"), MUROS_CON_BOLSA)


def _prototipo_vertical() -> int:
    """El renglón de Opus del prototipo vertical: arriba de los lotes, debajo del catálogo."""
    _, _, vertical, *_ = opus_sintetico.renglones()
    return vertical["RenglonDePresupuestoId"]


def test_un_renglon_arriba_de_los_lotes_que_no_es_la_raiz_tambien_agrupa_por_lote(client, muros):
    client = _quien(client, "compras", muros.obra)
    html = _explosion(client, muros, _prototipo_vertical())

    lotes = elementos(elemento(html, "[data-por-partida]"), "[data-lote]")
    assert [_texto(elemento(lote, "[data-resumen-del-lote]")).split(" ")[:4] for lote in lotes] == [
        EDIFICIO_1.split(" "),
        EDIFICIO_2.split(" "),
    ]
    assert f'data-partida="{_de_lote(muros, muro(1, 1), EDIFICIO_2).pk}"' in lotes[1]
    # Control: el lote (un solo lote debajo) sigue con una sección por partida, sin plegar.
    del_lote = _explosion(client, muros, 1000)
    assert "data-lote=" not in elemento(del_lote, "[data-por-partida]")
    assert "data-partida=" in del_lote


def test_un_renglon_sin_ninguna_partida_dice_que_todo_es_sin_partida_sin_repetir_la_tabla(
    client, muros
):
    client = _quien(client, "compras", muros.obra)
    suelto = _explosion(client, muros, concepto_del_muro(1, 2, CIMBRA))
    contiene = _explosion(client, muros, muro(1, 2))

    nota = elemento(suelto, "[data-todo-sin-partida]")
    assert "Sin partida de control" in nota
    assert "data-sin-partida-de-control" not in suelto
    assert "data-partida-de-la-explosion" not in suelto
    assert _insumos(elemento(suelto, "[data-total]")) == [("MO-CIMB", "50")]
    # Control: el muro que sí contiene una partida reparte, sin la nota.
    assert "data-todo-sin-partida" not in contiene
    assert "data-sin-partida-de-control" in contiene


@pytest.mark.parametrize("consulta", ["", "?division=concepto", "?division=partida-de-opus"])
def test_en_la_vigente_la_marca_de_la_partida_sale_con_cualquier_division(client, muros, consulta):
    client = _quien(client, "compras", muros.obra)

    def explosion(opus_id, ruta="explosion"):
        url = reverse(f"presupuesto:{ruta}", args=[muros.pk, renglon_de_opus(muros, opus_id).pk])
        respuesta = client.get(url + consulta)
        assert respuesta.status_code == 200
        return respuesta.text

    es_partida = elemento(explosion(muro(1, 1)), "[data-partida-de-la-explosion]")
    dentro = elemento(explosion(concepto_del_muro(2, 1, CIMBRA)), "[data-partida-de-la-explosion]")
    impresa = elemento(explosion(muro(1, 1), "explosion_impresa"), "[data-partida-de-la-explosion]")
    suelto = explosion(concepto_del_muro(1, 2, CIMBRA))

    assert "Es la partida de control MURO N1" in es_partida
    assert EDIFICIO_1 in es_partida
    assert "En la partida de control MURO N1" in dentro
    assert "Es la partida MURO N1" in impresa
    # La marca no divide: el Excel no pone la partida como «División» de sus filas.
    renglon = renglon_de_opus(muros, muro(1, 1)).pk
    url = reverse("presupuesto:explosion_excel", args=[muros.pk, renglon])
    (hoja,) = load_workbook(io.BytesIO(client.get(url + consulta).content)).worksheets
    renglones = list(hoja.iter_rows(values_only=True))
    inicio = next(i for i, r in enumerate(renglones) if r[:2] == ("Presupuesto", "División"))
    filas = list(itertools.takewhile(any, renglones[inicio + 1 :]))
    assert filas
    # Sin dividir, sin «División»; dividida, la de la partida de Opus o del concepto.
    assert ({fila[1] for fila in filas} == {None}) == (consulta == "")
    # El control: un concepto que ninguna partida cubre no lleva marca, y sí su explosión.
    assert "data-partida-de-la-explosion" not in suelto
    assert _insumos(elemento(suelto, "[data-total]")) == [("MO-CIMB", "50")]


# La explosión dividida arriba de los lotes, en los casos que la raíz no afirmaba (spec #725,
# ticket #727): fijados antes de que dejara de releer las partidas que ya trae; lo que dice no
# cambia. El prototipo de muros de tres edificios de `test_visor_sin_leer_todas_las_partidas.py`:
# la versión 2 le agrega a los dos muros del Edificio 1 un curado (MO-CURA, $41,000 en «MURO
# N1» y $20,500 en «MURO N2»), que en el «MURO N1» es de su partida y en el «MURO N2» no.

EDIFICIO_3 = "Entrega de Edificio 3"


@pytest.fixture
def tres_con_curado():
    obra = crear_obra()
    presupuesto = prototipo_de_muros(obra, edificios=3)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, muro(1, 1)), renglon_de_opus(presupuesto, malla(1))],
    )
    fierro = PartidaDeControl.objects.get(renglon__opus_id=malla(1))
    partidas.nombrar(control, presupuesto, {fierro: "Fierro"})
    publicar_sintetico(obra, con_muros_de_conceptos(3, con_curado_en=(1,)))
    return presupuesto


def _lote(html, nombre) -> str:
    """La sección plegada del lote `nombre` en la explosión dividida."""
    (lote,) = [
        lote
        for lote in elementos(elemento(html, "[data-por-partida]"), "[data-lote]")
        if _texto(elemento(lote, "[data-resumen-del-lote]")).startswith(f"{nombre} ")
    ]
    return lote


def test_la_raiz_con_tres_edificios_y_el_curado_dice_lo_de_cada_lote(client, tres_con_curado):
    p = tres_con_curado
    html = _explosion(_quien(client, "compras", p.obra), p, 1)

    total = elemento(html, "[data-total]")
    assert _insumos(total) == [
        ("MAT-CONC", "450"),
        ("MAT-MALLA", "450"),
        ("MO-CIMB", "450"),
        ("MO-CURA", "150"),
    ]
    assert muestra_monto(total, "2064000.00")

    del_1 = _lote(html, EDIFICIO_1)
    muro_n1 = _seccion(del_1, _de_lote(p, muro(1, 1), EDIFICIO_1))
    assert "MURO N1" in elemento(muro_n1, "[data-banda]")
    assert _insumos(muro_n1) == [
        ("MAT-CONC", "100"),
        ("MAT-MALLA", "100"),
        ("MO-CIMB", "100"),
        ("MO-CURA", "100"),
    ]
    assert muestra_monto(elemento(muro_n1, "[data-subtotal-de-grupo]"), "486000.00")
    fierro = _seccion(del_1, _de_lote(p, malla(1), EDIFICIO_1))
    assert "MURO N2 › Fierro" in elemento(fierro, "[data-banda]")
    assert _insumos(fierro) == [("MAT-MALLA", "50")]
    assert muestra_monto(elemento(fierro, "[data-subtotal-de-grupo]"), "66500.00")

    for nombre in (EDIFICIO_2, EDIFICIO_3):
        suyo = _lote(html, nombre)
        muro_n1 = _seccion(suyo, _de_lote(p, muro(1, 1), nombre))
        assert _insumos(muro_n1) == [("MAT-CONC", "100"), ("MAT-MALLA", "100"), ("MO-CIMB", "100")]
        assert muestra_monto(elemento(muro_n1, "[data-subtotal-de-grupo]"), "445000.00")
        fierro = _seccion(suyo, _de_lote(p, malla(1), nombre))
        assert _insumos(fierro) == [("MAT-MALLA", "50")]
        assert muestra_monto(elemento(fierro, "[data-subtotal-de-grupo]"), "66500.00")
    # La réplica del Edificio 2 no sale en el lote del 1.
    assert f'data-partida="{_de_lote(p, muro(1, 1), EDIFICIO_2).pk}"' not in del_1

    sin = elemento(html, "[data-sin-partida-de-control]")
    assert _insumos(sin) == [("MAT-CONC", "150"), ("MO-CIMB", "150"), ("MO-CURA", "50")]
    assert muestra_monto(elemento(sin, "[data-subtotal-de-grupo]"), "488500.00")


def _sintetico_con_muros_y_cimentacion(client, contenido) -> tuple:
    """El sintético con lotes en el nivel 2, «Muros» (21) y «Cimentación» (23) del Edificio 1
    elegidas (con sus réplicas en el 2 y el 3) y después la versión `contenido`. Devuelve el
    presupuesto y la explosión dividida de su raíz, como la ve compras."""
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(
        control, presupuesto, [renglon_de_opus(presupuesto, 21), renglon_de_opus(presupuesto, 23)]
    )
    publicar_sintetico(obra, contenido)
    return presupuesto, _explosion(_quien(client, "compras", obra), presupuesto, 1)


def test_en_la_raiz_lo_de_una_partida_dentro_de_otra_cuenta_solo_en_la_de_adentro(client):
    p, html = _sintetico_con_muros_y_cimentacion(client, muros_dentro_de_la_cimentacion())

    del_1 = _lote(html, EDIFICIO_1)
    cimentacion = _seccion(del_1, _partida(p, 23))
    muros = _seccion(del_1, _partida(p, 21))
    # Firme × 120.004 (61.20204 bultos) y Muro × 40 (4): sin descontarla, 65.2020.
    assert ("MAT-CEM", "61.2020") in _insumos(cimentacion)
    assert ("MAT-CEM", "4") in _insumos(muros)


def test_en_la_raiz_lo_de_fuera_de_los_lotes_va_aparte(client):
    p, html = _sintetico_con_muros_y_cimentacion(client, arriba_de_los_lotes(13))

    cimentacion_del_2 = _partida(p, 13)
    fuera = _lote(html, partidas.FUERA_DE_LOS_LOTES)
    assert ("MAT-CEM", "61.2020") in _insumos(_seccion(fuera, cimentacion_del_2))
    del_2 = _lote(html, EDIFICIO_2)
    assert f'data-partida="{cimentacion_del_2.pk}"' not in del_2
    (muros,) = elementos(del_2, "[data-partida]")
    assert ("MAT-CEM", "4") in _insumos(muros)
    assert "Muros" in elemento(muros, "[data-banda]")


def test_en_la_raiz_la_partida_de_varios_conceptos_trae_solo_lo_de_sus_conceptos(client):
    obra = crear_obra()
    p = prototipo_de_cimentacion_y_losas(obra, edificios=1)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)

    def renglones(*opus_ids):
        return [renglon_de_opus(p, i) for i in opus_ids]

    fierro = [concepto_de_la_losa(1, 1, cual) for cual in FIERRO]
    (fierro_n1,) = partidas.juntar(control, p, renglones(*fierro), "Fierro").creadas
    (cimbra,) = partidas.elegir(
        control, p, renglones(concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA))
    ).creadas
    fierro = [concepto_de_la_losa(1, 2, cual) for cual in FIERRO]
    (fierro_n2,) = partidas.juntar(control, p, renglones(*fierro), "Fierro").creadas

    html = _explosion(_quien(client, "compras", obra), p, 1)

    assert _insumos(_seccion(html, fierro_n1)) == [
        ("MAT-ALAMBRE", "100"),
        ("MAT-EPOXICO", "8"),
        ("MAT-MALLA-6X6", "200"),
        ("MAT-VARILLA", "1,130"),
    ]
    assert _insumos(_seccion(html, cimbra)) == [("MAT-TRIPLAY", "20"), ("MO-CIMBRERO", "20")]
    assert _insumos(_seccion(html, fierro_n2)) == [
        ("MAT-ALAMBRE", "50"),
        ("MAT-EPOXICO", "4"),
        ("MAT-MALLA-6X6", "100"),
        ("MAT-VARILLA", "565"),
    ]
