"""El helper común de agrupar, la clave de orden natural y el parcial de la banda de grupo."""

from decimal import Decimal

from django.template import Context, Template
from django.template.loader import render_to_string

from presupuesto.agrupar import Grupo, agrupar, orden_natural, por_etiqueta, sin_etiqueta
from presupuesto.models import Presupuesto
from tests.elementos import elemento, elementos

# Sin guardar: la agrupación solo lee su nivel de lotificación.
ARBOLEDA = Presupuesto(nombre="Arboleda", nivel_de_lotificacion=2)
URBANIZACION = Presupuesto(nombre="Urbanización", nivel_de_lotificacion=None)


def _resumen(grupos):
    return [(g.etiqueta, g.filas) for g in grupos]


def test_agrupar_conserva_el_orden_de_primera_aparicion_y_junta_lo_no_consecutivo():
    filas = [("b", 1), ("a", 2), ("b", 3), ("c", 4), ("a", 5)]

    grupos = agrupar(filas, lambda f: f[0])

    assert _resumen(grupos) == [
        ("b", [("b", 1), ("b", 3)]),
        ("a", [("a", 2), ("a", 5)]),
        ("c", [("c", 4)]),
    ]
    assert [g.cuenta for g in grupos] == [2, 2, 1]


def test_agrupar_sigue_un_orden_dado_y_lo_que_no_esta_en_el_va_al_final():
    filas = [(None, 1), (7, 2), (3, 3), (None, 4), (9, 5), (7, 6)]
    nombres = {3: "Manzana 3", 7: "Manzana 7", 9: "Manzana 9"}

    grupos = agrupar(
        filas,
        lambda f: f[0],
        etiqueta=lambda clave: nombres.get(clave, "Sin manzana"),
        orden=[3, 7, 11],  # la 11 no tiene filas: no sale
    )

    assert [(g.clave, g.etiqueta) for g in grupos] == [
        (3, "Manzana 3"),
        (7, "Manzana 7"),
        (None, "Sin manzana"),
        (9, "Manzana 9"),
    ]
    assert grupos[1].filas == [(7, 2), (7, 6)]
    assert grupos[2].filas == [(None, 1), (None, 4)]


def test_el_subtotal_solo_se_calcula_si_se_pide():
    filas = [("a", Decimal("10.50")), ("b", Decimal("3")), ("a", Decimal("1.25"))]

    sin = agrupar(filas, lambda f: f[0])
    con = agrupar(filas, lambda f: f[0], subtotal=lambda suyas: sum(f[1] for f in suyas))

    assert [g.subtotal for g in sin] == [None, None]
    assert [g.subtotal for g in con] == [Decimal("11.75"), Decimal("3")]


def test_el_orden_natural_compara_los_numeros_como_numeros():
    nombres = ["Manzana 10", "manzana 2", "Etapa B", "Manzana 1", "Etapa a", "Manzana 2A"]

    assert sorted(nombres, key=orden_natural) == [
        "Etapa a",
        "Etapa B",
        "Manzana 1",
        "manzana 2",
        "Manzana 2A",
        "Manzana 10",
    ]


def _banda(grupo, **mas):
    return render_to_string("_banda_de_grupo.html", {"grupo": grupo, "columnas": 4, **mas})


def test_la_banda_dice_el_grupo_y_su_cuenta_y_abarca_las_columnas():
    grupo = Grupo(clave=3, etiqueta="Manzana 3", filas=["uno", "dos", "tres"])

    banda = elemento(_banda(grupo), "[data-banda]")

    assert "Manzana 3" in banda
    assert elemento(banda, "[data-cuenta]").endswith(">3</span>")
    assert 'colspan="4"' in banda


def test_el_pie_de_la_banda_pinta_el_subtotal_solo_cuando_se_le_da_un_monto():
    con = Grupo(clave=3, etiqueta="Manzana 3", filas=["uno"], subtotal=Decimal("12345.6"))
    sin = Grupo(clave=3, etiqueta="Manzana 3", filas=["uno"])
    cero = Grupo(clave=3, etiqueta="Manzana 3", filas=["uno"], subtotal=Decimal("0"))

    pie = elemento(_banda(con, pie=True, subtotal=con.subtotal), "[data-subtotal-de-grupo]")

    assert "$12,345.60" in pie
    assert 'colspan="3"' in pie
    assert _banda(sin, pie=True, subtotal=sin.subtotal).strip() == ""
    assert "$0.00" in _banda(cero, pie=True, subtotal=cero.subtotal)
    assert "data-subtotal-de-grupo" not in _banda(con)  # sin `pie`, la banda de arriba


def test_la_banda_acepta_un_grupo_de_regroup_con_su_grouper_y_cuantos_trae():
    plantilla = Template(
        "{% regroup filas by obra as grupos %}{% for grupo in grupos %}"
        '<tbody data-grupo="{{ grupo.grouper }}">'
        '{% include "_banda_de_grupo.html" with columnas=5 enlace="/obra/" %}</tbody>{% endfor %}'
    )
    filas = [{"obra": "Alameda"}, {"obra": "Arboleda"}, {"obra": "Arboleda"}]

    html = plantilla.render(Context({"filas": filas}))

    de_alameda, de_arboleda = elementos(html, "[data-grupo]")
    assert elemento(de_alameda, "[data-enlace]").endswith(">Alameda</a>")
    assert elemento(de_alameda, "[data-cuenta]").endswith(">1</span>")
    assert elemento(de_arboleda, "[data-enlace]").endswith(">Arboleda</a>")
    assert elemento(de_arboleda, "[data-cuenta]").endswith(">2</span>")
    assert 'colspan="5"' in de_arboleda


class _Fila:
    def __init__(self, etiqueta, n):
        self.etiqueta, self.n = etiqueta, n

    def __repr__(self):
        return f"{self.etiqueta or '-'}{self.n}"


def test_por_etiqueta_junta_cada_etiqueta_y_pone_al_final_lo_que_no_tiene_con_el_rotulo_unico():
    filas = [_Fila("", 1), _Fila("N1", 2), _Fila("PB", 3), _Fila("", 4), _Fila("N1", 5)]

    con_lotes = por_etiqueta(filas, ARBOLEDA)
    sin_lotes = por_etiqueta(filas, URBANIZACION)

    assert [(g.etiqueta, [f.n for f in g.filas]) for g in con_lotes] == [
        ("N1", [2, 5]),
        ("PB", [3]),
        ("Todo el edificio", [1, 4]),
    ]
    assert [g.clave for g in con_lotes] == ["N1", "PB", ""]
    assert [g.etiqueta for g in sin_lotes] == ["N1", "PB", "Sin área"]
    assert (sin_etiqueta(True), sin_etiqueta(False)) == ("Todo el edificio", "Sin área")


def test_por_etiqueta_lee_otra_etiqueta_y_deja_lo_sin_etiqueta_al_final_aunque_salga_primero():
    filas = [("", 1), ("N1", 2), ("", 3)]

    grupos = por_etiqueta(filas, ARBOLEDA, etiqueta=lambda f: f[0])

    assert [(g.etiqueta, g.filas) for g in grupos] == [
        ("N1", [("N1", 2)]),
        ("Todo el edificio", [("", 1), ("", 3)]),
    ]


class _Partida:
    """Una partida, en un lote o no. `con_lotes` dice lo que la posición: falso en la que quedó
    fuera de los lotes; la agrupación no debe leerlo."""

    def __init__(self, nombre, etiqueta, lote_id):
        self.nombre, self.etiqueta, self.lote_id = nombre, etiqueta, lote_id

    @property
    def con_lotes(self):
        return self.lote_id is not None

    def __repr__(self):
        return self.nombre


def _bandas(grupos):
    return [(g.etiqueta, [f.nombre for f in g.filas]) for g in grupos]


def test_con_lotes_lo_sin_etiqueta_es_todo_el_edificio_aunque_la_primera_quedo_fuera_de_ellos():
    filas = [
        _Partida("Cimentación", "", None),  # fuera de los lotes
        _Partida("Muros · Edificio 1", "", 11),
        _Partida("Muros · Edificio 2", "", 12),
    ]

    grupos = por_etiqueta(filas, ARBOLEDA)

    assert _bandas(grupos) == [
        ("Todo el edificio", ["Cimentación", "Muros · Edificio 1", "Muros · Edificio 2"])
    ]


def test_sin_lotes_lo_sin_etiqueta_es_sin_area():
    filas = [_Partida("Banquetas", "", None), _Partida("Guarniciones", "", None)]

    assert _bandas(por_etiqueta(filas, URBANIZACION)) == [
        ("Sin área", ["Banquetas", "Guarniciones"])
    ]


def test_con_lotes_la_etiqueta_va_primero_y_lo_sin_etiqueta_al_final_como_todo_el_edificio():
    filas = [_Partida("Losa", "Nivel 1", 11), _Partida("Muros", "", 11)]

    assert _bandas(por_etiqueta(filas, ARBOLEDA)) == [
        ("Nivel 1", ["Losa"]),
        ("Todo el edificio", ["Muros"]),
    ]


def test_la_unica_sin_etiqueta_y_fuera_de_los_lotes_va_bajo_todo_el_edificio():
    """El grupo es por etiqueta, no por ubicación: «Fuera de los lotes» es otra cosa."""
    filas = [_Partida("Cimentación", "", None)]

    assert _bandas(por_etiqueta(filas, ARBOLEDA)) == [("Todo el edificio", ["Cimentación"])]


def test_si_todas_tienen_etiqueta_ningun_grupo_lleva_el_rotulo():
    """El rótulo es de lo que no tiene etiqueta: no del último grupo."""

    filas = [
        _Partida("Losa", "Nivel 1", 11),
        _Partida("Muros", "PB", 11),
        _Partida("Trabes", "Nivel 1", 12),
    ]

    con_lotes = por_etiqueta(filas, ARBOLEDA)
    sin_lotes = por_etiqueta(filas, URBANIZACION)

    assert _bandas(con_lotes) == [("Nivel 1", ["Losa", "Trabes"]), ("PB", ["Muros"])]
    assert _bandas(sin_lotes) == [("Nivel 1", ["Losa", "Trabes"]), ("PB", ["Muros"])]
    assert [g.clave for g in con_lotes] == ["Nivel 1", "PB"]


def test_sin_filas_no_hay_grupos():
    assert por_etiqueta([], ARBOLEDA) == []
