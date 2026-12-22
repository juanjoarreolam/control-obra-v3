"""«Guardar» en Partidas de control avisa si cambia cuántas viviendas cuentan: los niveles del
prototipo son las etiquetas de sus partidas, y una vivienda de un nivel que ya no está no cuenta.
«Quitar», «Juntar», «Elegir los conceptos sin partida» y «Guardar sus conceptos» avisan igual.
Y lo que dicen después la ficha del lote y las viviendas del prototipo, también antes de elegir
las partidas de control."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, views, vigente, viviendas
from presupuesto.models import PartidaDeControl, Presupuesto, ViviendaDelLote
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    MALLA,
    NIVELES_DE_CUATRO,
    cimentacion_del_edificio,
    con_edificios,
    con_muros_de_conceptos,
    concepto_del_muro,
    pantalla_de_partidas,
    partida_de_opus,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)
from presupuesto.tests.utiles import muro as muro_de_conceptos
from tests.consultas import alrededor_del_candado, anotar_consultas, contar, partidas_leidas
from tests.elementos import elemento, elementos, mensajes, mensajes_con_su_nivel, texto

pytestmark = pytest.mark.django_db

PB, N1, N2, N3 = MUROS = 1010, 1020, 1030, 1040  # los del Edificio 1, la rama modelo
TRES = ("PB", "N1", "N2")
NORTE_Y_SUR = ["Norte", "Sur"]


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(client, obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    client.force_login(usuario)
    return usuario


def _sin_partidas(obra, edificios: int, muros: int = 3):
    return publicar_sintetico(
        obra, con_edificios(edificios, niveles=NIVELES_DE_CUATRO[:muros]), nivel_de_lotificacion=2
    ).presupuesto


def _de_tres_niveles(obra, control, edificios: int = 10, etiquetas=TRES, por_nivel=None):
    """Los muros del Edificio 1, uno por etiqueta, elegidos con ellas y réplica en los demás, y dos
    viviendas en cada nivel (o las de `por_nivel`)."""
    presupuesto = _sin_partidas(obra, edificios, len(etiquetas))
    muros = [renglon_de_opus(presupuesto, i) for i in MUROS[: len(etiquetas)]]
    partidas.elegir(control, presupuesto, muros, dict(zip(muros, etiquetas, strict=True)))
    niveles = [e for e in dict.fromkeys(etiquetas) if e]
    if niveles:
        por_nivel = por_nivel or dict.fromkeys(niveles, NORTE_Y_SUR)
        viviendas.guardar_prototipo(control, presupuesto, por_nivel)
    return presupuesto


def _cuantas(presupuesto) -> int:
    return vigente.cuantas_viviendas(vigente.lotes(presupuesto))


def _guardar(client, presupuesto, etiquetas: dict[int, str]) -> list[str]:
    """Los mensajes de «Guardar» con esas etiquetas ({ID de Opus del renglón: etiqueta})."""
    datos = {f"etiqueta-partida-{partida_de_opus(i).pk}": e for i, e in etiquetas.items()}
    return mensajes(client.post(pantalla_de_partidas(presupuesto), datos, follow=True).text)


def _cambiadas(n: int, replicas: int) -> str:
    que = "etiqueta de ubicación cambiada" if n == 1 else "etiquetas de ubicación cambiadas"
    return f"{n} {que} y {replicas} réplicas en los demás lotes."


def test_pasar_a_n3_todo_lo_de_n2_avisa_las_20_viviendas_que_dejan_de_contar(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control)
    assert _cuantas(presupuesto) == 60

    avisos = _guardar(client, presupuesto, {N2: "N3"})

    assert _cuantas(presupuesto) == 40
    assert avisos == [
        _cambiadas(1, 9),
        "20 viviendas dejan de contar: el nivel N2 ya no está en el prototipo.",
    ]


def test_si_se_van_varios_niveles_los_nombra_y_cuenta_las_de_cada_lote(client, obra, control):
    presupuesto = _de_tres_niveles(
        obra, control, edificios=3, por_nivel={"PB": ["Norte"], "N1": NORTE_Y_SUR, "N2": ["Sur"]}
    )
    # Un lote con una excepción (sin su N1 Sur): 3 + 2 en los otros dos lotes, y 2 en él.
    dos = vigente.lotes(presupuesto)[1]
    (sur,) = [v for v in viviendas.del_lote(dos).niveles[1].viviendas if v.orientacion == "Sur"]
    viviendas.quitar(sur)

    avisos = _guardar(client, presupuesto, {N1: "PB", N2: "PB"})

    assert avisos == [
        _cambiadas(2, 4),
        "8 viviendas dejan de contar: los niveles N1 y N2 ya no están en el prototipo.",
    ]
    assert _cuantas(presupuesto) == 3


def test_una_sola_vivienda_se_dice_en_singular_y_el_nivel_sin_viviendas_no_se_nombra(
    client, obra, control
):
    presupuesto = _de_tres_niveles(
        obra, control, edificios=1, por_nivel={"PB": NORTE_Y_SUR, "N2": ["Sur"]}
    )

    avisos = _guardar(client, presupuesto, {N1: "PB", N2: "PB"})

    assert avisos == [
        "2 etiquetas de ubicación cambiadas.",
        "1 vivienda deja de contar: el nivel N2 ya no está en el prototipo.",
    ]


def test_poner_el_primer_nivel_al_elegir_avisa_que_falta_decir_cuantas_hay(client, obra, control):
    presupuesto = _sin_partidas(obra, 4)
    muro = renglon_de_opus(presupuesto, N1).pk
    datos = {"renglon": muro, f"etiqueta-renglon-{muro}": "N1"}

    respuesta = client.post(pantalla_de_partidas(presupuesto), datos, follow=True)

    assert mensajes(respuesta.text) == [
        "1 partida de control elegida y 3 réplicas en los demás lotes.",
        "4 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno.",
    ]
    assert _cuantas(presupuesto) == 0


def test_poner_el_primer_nivel_a_una_partida_ya_elegida_tambien_avisa(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, edificios=4, etiquetas=("", "", ""))
    assert _cuantas(presupuesto) == 4

    assert _guardar(client, presupuesto, {PB: "PB"}) == [
        _cambiadas(1, 3),
        "4 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno.",
    ]


def test_quitar_todos_los_niveles_avisa_que_cada_lote_cuenta_como_una(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control)

    assert _guardar(client, presupuesto, {PB: "", N1: "", N2: ""}) == [
        _cambiadas(3, 27),
        "El prototipo ya no tiene niveles: cada lote cuenta como una vivienda (10 en total).",
    ]
    assert _cuantas(presupuesto) == 10


@pytest.mark.parametrize(
    ("etiquetas", "por_nivel", "cambio"),
    [
        (("PB", "N2", "N2"), None, {N1: "N1"}),
        (TRES, {"PB": NORTE_Y_SUR}, {N2: "N3"}),
        (TRES, {"PB": ["Norte"]}, {PB: "", N1: "", N2: ""}),
        (("", "", ""), None, {PB: ""}),
    ],
    ids=[
        "al nivel le queda otra partida",
        "el nivel que se va no tenía viviendas",
        "sin niveles hay las mismas",
        "nada cambia",
    ],
)
def test_si_la_cuenta_no_cambia_no_hay_aviso(client, obra, control, etiquetas, por_nivel, cambio):
    presupuesto = _de_tres_niveles(
        obra, control, edificios=4, etiquetas=etiquetas, por_nivel=por_nivel
    )
    antes = _cuantas(presupuesto)

    avisos = _guardar(client, presupuesto, cambio)

    assert _cuantas(presupuesto) == antes
    # Control: el guardado sí contestó.
    assert len(avisos) == 1
    assert "vivienda" not in avisos[0]


@pytest.mark.parametrize(
    ("se_van", "vuelve", "antes", "despues"),
    [
        ({N2: "N3"}, {N2: "N2"}, 16, 24),
        # Sin niveles hay 4, una por lote; con el primero que vuelve, sus dos en cada uno.
        ({PB: "", N1: "", N2: ""}, {PB: "PB"}, 4, 8),
    ],
    ids=["con otros niveles", "es el primero"],
)
def test_si_vuelve_un_nivel_y_la_cuenta_sube_no_hay_aviso(
    client, obra, control, se_van, vuelve, antes, despues
):
    presupuesto = _de_tres_niveles(obra, control, edificios=4)
    _guardar(client, presupuesto, se_van)
    assert _cuantas(presupuesto) == antes

    avisos = _guardar(client, presupuesto, vuelve)

    assert _cuantas(presupuesto) == despues
    assert avisos == [_cambiadas(1, 3)]


def test_si_un_nivel_se_va_y_otro_vuelve_cuenta_solo_las_del_que_se_va(client, obra, control):
    presupuesto = _de_tres_niveles(
        obra, control, edificios=4, por_nivel={"PB": ["Norte"], "N1": NORTE_Y_SUR, "N2": ["Sur"]}
    )
    _guardar(client, presupuesto, {N2: "N3"})
    assert _cuantas(presupuesto) == 12

    avisos = _guardar(client, presupuesto, {N1: "N3", N2: "N2"})

    # Se van las 8 de N1 y vuelven las 4 de N2: la cuenta baja 4.
    assert _cuantas(presupuesto) == 8
    assert avisos == [
        _cambiadas(2, 6),
        "8 viviendas dejan de contar: el nivel N1 ya no está en el prototipo.",
    ]


def test_las_viviendas_de_un_lote_retirado_no_entran_en_el_aviso(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, edificios=4)
    publicar_sintetico(obra, con_edificios(4, niveles=TRES, sin=(3,)))
    (retirado,) = vigente.lotes_retirados(presupuesto)
    # Control: conserva las suyas, también las dos de N2.
    assert ViviendaDelLote.objects.filter(lote=retirado, etiqueta="N2").count() == 2

    avisos = _guardar(client, presupuesto, {N2: "N3"})

    assert avisos[1:] == ["6 viviendas dejan de contar: el nivel N2 ya no está en el prototipo."]
    assert _cuantas(presupuesto) == 12


@pytest.mark.parametrize(
    ("vuelven", "por_que"),
    [
        ({PB: "PB"}, "el prototipo ya tiene niveles."),
        (
            {PB: "PB", N1: "N1"},
            "el prototipo ya tiene niveles y falta decir cuántas hay en cada uno.",
        ),
    ],
    ids=["los que vuelven ya las traen", "a uno le faltan"],
)
def test_al_volver_a_poner_niveles_solo_dice_que_falta_decir_cuantas_si_falta(
    client, obra, control, vuelven, por_que
):
    presupuesto = _de_tres_niveles(obra, control, edificios=4, por_nivel={"PB": ["Norte"]})
    for lote in vigente.lotes(presupuesto)[1:3]:
        (norte,) = viviendas.del_lote(lote).niveles[0].viviendas
        viviendas.quitar(norte)
    _guardar(client, presupuesto, {PB: "", N1: "", N2: ""})
    assert _cuantas(presupuesto) == 4

    avisos = _guardar(client, presupuesto, vuelven)

    assert _cuantas(presupuesto) == 2
    assert avisos[1:] == [f"2 viviendas dejan de contar: {por_que}"]


def _elegir_en(client, presupuesto, edificio: int, muro: int, etiqueta: str) -> list[str]:
    """Los mensajes de «Guardar» en la rama de ese edificio con el muro (su ID de Opus) marcado."""
    lote = vigente.lotes(presupuesto)[edificio - 1]
    pk = renglon_de_opus(presupuesto, muro).pk
    datos = {"renglon": pk, f"etiqueta-renglon-{pk}": etiqueta}
    return mensajes(client.post(pantalla_de_partidas(presupuesto, lote), datos, follow=True).text)


def test_elegir_a_mano_en_otro_lote_no_le_pone_niveles_al_prototipo(client, obra, control):
    presupuesto = _sin_partidas(obra, 4)
    muro = renglon_de_opus(presupuesto, N1)
    partidas.elegir(control, presupuesto, [muro], {muro: ""})  # el Edificio 1, la rama modelo

    avisos = _elegir_en(client, presupuesto, 3, 3030, "N2")

    assert avisos == ["1 partida de control elegida."]
    assert partida_de_opus(3030).etiqueta == "N2"
    assert _cuantas(presupuesto) == 4
    # Control: el mismo nivel, elegido en la rama modelo, sí los pone.
    assert _elegir_en(client, presupuesto, 1, PB, "PB")[-1] == (
        "4 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno."
    )
    assert _cuantas(presupuesto) == 0


def test_si_al_elegir_nace_la_rama_modelo_avisa_por_los_niveles_que_ya_tenia_ese_lote(
    client, obra, control
):
    presupuesto = _sin_partidas(obra, 3)
    # De dos lotes a la vez no hay rama modelo, ni niveles.
    muros = [renglon_de_opus(presupuesto, i) for i in (2010, 3020)]
    partidas.elegir(control, presupuesto, muros, dict(zip(muros, ("PB", "N1"), strict=True)))
    assert _cuantas(presupuesto) == 3

    avisos = _elegir_en(client, presupuesto, 2, 2030, "")

    # El Edificio 2 es ya la rama modelo, y su «Muro PB» le pone el nivel PB al prototipo.
    assert vigente.etiquetas(presupuesto) == ["PB"]
    assert _cuantas(presupuesto) == 0
    assert avisos[-1] == (
        "3 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en"
        " cada uno."
    )


def test_en_urbanizacion_nunca_hay_aviso_de_viviendas(client, obra, control):
    presupuesto = publicar_sintetico(obra).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 13)])

    for etiqueta in ("Etapa 1", "Etapa 2", ""):
        assert _guardar(client, presupuesto, {21: etiqueta, 13: etiqueta}) == [
            "2 etiquetas de ubicación cambiadas."
        ]


def test_partidas_de_control_dice_que_la_etiqueta_define_que_viviendas_cuentan(
    client, obra, control
):
    con_lotes = _sin_partidas(obra, 2)
    otra = crear_obra("Otra")
    asignar(control, "control-de-obra", otra)
    urbanizacion = publicar_sintetico(otra).presupuesto

    def sobre_la_etiqueta(presupuesto):
        html = client.get(pantalla_de_partidas(presupuesto)).text
        return texto(elemento(html, "[data-sobre-la-etiqueta]"))

    assert sobre_la_etiqueta(con_lotes).endswith(
        "antes de guardar; agrupa la captura y los porcentajes, y define qué viviendas cuentan."
    )
    assert sobre_la_etiqueta(urbanizacion).endswith(
        "antes de guardar; solo agrupa la captura y los porcentajes."
    )


# --- Quitar, juntar, elegir de una vez y cambiar conceptos ----------------------------------

SE_VA_N2 = "20 viviendas dejan de contar: el nivel N2 ya no está en el prototipo."
FALTA_DECIR_CUANTAS = (
    "4 viviendas dejan de contar: el prototipo ya tiene niveles y falta decir cuántas hay en cada"
    " uno."
)


def _enviar(client, presupuesto, datos: dict) -> list[tuple[str, str]]:
    """Los mensajes, con su nivel, de ese envío en la rama modelo."""
    respuesta = client.post(pantalla_de_partidas(presupuesto), datos, follow=True)
    return mensajes_con_su_nivel(respuesta.text)


def _quitar(client, presupuesto, opus_id: int) -> list[tuple[str, str]]:
    return _enviar(client, presupuesto, {"quitar": partida_de_opus(opus_id).pk})


def test_quitar_la_unica_partida_de_n2_avisa_las_20_viviendas(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control)
    assert _cuantas(presupuesto) == 60

    avisos = _quitar(client, presupuesto, N2)

    assert _cuantas(presupuesto) == 40
    assert avisos == [
        ("10 partidas de control quitadas.", "success"),
        (SE_VA_N2, "warning"),
    ]


def test_quitar_avisa_hasta_que_se_va_la_ultima_partida_del_nivel(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, etiquetas=("PB", "N1", "N2", "N2"))
    assert _cuantas(presupuesto) == 60

    una = _quitar(client, presupuesto, N3)
    assert _cuantas(presupuesto) == 60
    la_otra = _quitar(client, presupuesto, N2)

    assert _cuantas(presupuesto) == 40
    quitadas = ("10 partidas de control quitadas.", "success")
    assert una == [quitadas]
    assert la_otra == [quitadas, (SE_VA_N2, "warning")]


def test_quitar_la_ultima_que_tenia_nivel_avisa_que_cada_lote_cuenta_como_una(
    client, obra, control
):
    presupuesto = _de_tres_niveles(obra, control, etiquetas=("", "", "N2"))
    assert _cuantas(presupuesto) == 20

    avisos = _quitar(client, presupuesto, N2)

    assert _cuantas(presupuesto) == 10
    assert avisos == [
        ("10 partidas de control quitadas.", "success"),
        (
            "El prototipo ya no tiene niveles: cada lote cuenta como una vivienda (10 en total).",
            "warning",
        ),
    ]


def test_quitar_una_elegida_a_mano_en_otro_lote_no_avisa(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control)
    # Control: la de la rama modelo sí avisa.
    assert _quitar(client, presupuesto, N2)[1:] == [(SE_VA_N2, "warning")]
    # A mano en el Edificio 3, con un nivel que tiene viviendas capturadas y ya no cuentan.
    assert _elegir_en(client, presupuesto, 3, 3030, "N2") == ["1 partida de control elegida."]
    assert _cuantas(presupuesto) == 40

    avisos = _quitar(client, presupuesto, 3030)

    assert avisos == [("1 partida de control quitada.", "success")]
    assert _cuantas(presupuesto) == 40


def test_si_no_se_puede_quitar_solo_sale_el_rechazo(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control)
    with usos_dobles("partidas", "avance") as cargadas:
        cargadas["avance"].add(partida_de_opus(N2).pk)

        avisos = _quitar(client, presupuesto, N2)

    assert avisos == [
        (
            "No se puede quitar «Muro N2 · Entrega de Edificio 1»: «Muro N2 · Entrega de Edificio"
            " 1» tiene avance.",
            "error",
        )
    ]
    assert _cuantas(presupuesto) == 60
    # Control: sin avance, la misma se quita y avisa.
    assert _quitar(client, presupuesto, N2)[1:] == [(SE_VA_N2, "warning")]


def _de_conceptos(obra, control):
    """Diez edificios de muros de varios conceptos con dos viviendas por nivel y una partida en cada
    uno: la «Cimentación» en PB, la cimbra del «MURO N1» en N1 y la malla del «MURO N2» en N2."""
    presupuesto = prototipo_de_muros(obra, 10, con_cimentacion=True)
    una_por_nivel = {
        cimentacion_del_edificio(1): "PB",
        concepto_del_muro(1, 1, CIMBRA): "N1",
        concepto_del_muro(1, 2, MALLA): "N2",
    }
    etiquetas = {renglon_de_opus(presupuesto, i): e for i, e in una_por_nivel.items()}
    partidas.elegir(control, presupuesto, list(etiquetas), etiquetas)
    viviendas.guardar_prototipo(control, presupuesto, dict.fromkeys(TRES, NORTE_Y_SUR))
    return presupuesto


def _al_juntar(presupuesto, nivel: int, cuales, etiqueta: str) -> dict:
    """Lo que manda «Juntar» esos conceptos del muro de ese nivel con esa etiqueta."""
    agrupador = renglon_de_opus(presupuesto, muro_de_conceptos(1, nivel)).pk
    return {
        "renglon": [
            renglon_de_opus(presupuesto, concepto_del_muro(1, nivel, cual)).pk for cual in cuales
        ],
        "juntar": agrupador,
        f"nombre-juntar-{agrupador}": "Relleno",
        f"etiqueta-juntar-{agrupador}": etiqueta,
    }


def _juntar(client, presupuesto, nivel: int, cuales, etiqueta: str) -> list[tuple[str, str]]:
    """Los mensajes de «Juntar» esos conceptos del muro de ese nivel con esa etiqueta."""
    return _enviar(client, presupuesto, _al_juntar(presupuesto, nivel, cuales, etiqueta))


def test_juntar_avisa_si_la_partida_que_sustituye_se_lleva_su_nivel(client, obra, control):
    presupuesto = _de_conceptos(obra, control)
    assert _cuantas(presupuesto) == 60

    # La malla ya es la partida de N2: la juntada la sustituye.
    avisos = _juntar(client, presupuesto, 2, (MALLA, CONCRETO), "N1")

    assert _cuantas(presupuesto) == 40
    assert avisos == [
        (
            "Partida de control «MURO N2 › Relleno» creada con 2 conceptos y 9 réplicas en los"
            " demás lotes.",
            "success",
        ),
        (SE_VA_N2, "warning"),
    ]


def test_juntar_con_el_mismo_nivel_que_sustituye_no_avisa(client, obra, control):
    presupuesto = _de_conceptos(obra, control)

    avisos = _juntar(client, presupuesto, 2, (MALLA, CONCRETO), "N2")

    # Control: sí se juntaron, y la malla dejó de ser partida.
    assert avisos == [
        (
            "Partida de control «MURO N2 › Relleno» creada con 2 conceptos y 9 réplicas en los"
            " demás lotes.",
            "success",
        )
    ]
    assert vigente.etiquetas(presupuesto) == ["N1", "N2", "PB"]
    assert _cuantas(presupuesto) == 60


def test_juntar_sin_partidas_todavia_avisa_que_falta_decir_cuantas_hay(client, obra, control):
    presupuesto = prototipo_de_muros(obra, 4)
    assert _cuantas(presupuesto) == 4

    avisos = _juntar(client, presupuesto, 1, (MALLA, CONCRETO), "N1")

    assert _cuantas(presupuesto) == 0
    assert avisos[1:] == [(FALTA_DECIR_CUANTAS, "warning")]


DE_UNA_VEZ = {"conceptos_sin_partida": ""}


def _elegir_de_una_vez(client, presupuesto) -> list[tuple[str, str]]:
    return _enviar(client, presupuesto, DE_UNA_VEZ)


def test_elegir_los_conceptos_sin_partida_avisa_si_sus_nombres_dicen_el_nivel(
    client, obra, control
):
    presupuesto = _sin_partidas(obra, 4)
    assert _cuantas(presupuesto) == 4

    avisos = _elegir_de_una_vez(client, presupuesto)

    assert _cuantas(presupuesto) == 0
    assert avisos == [
        ("3 partidas de control elegidas y 9 réplicas en los demás lotes.", "success"),
        (FALTA_DECIR_CUANTAS, "warning"),
    ]


def test_elegir_los_conceptos_sin_partida_con_nombres_sin_nivel_no_avisa(client, obra, control):
    formas = dict.fromkeys(range(1, 5), ("Escalera", "Azotea"))
    archivo = con_edificios(4, formas=formas)
    presupuesto = publicar_sintetico(obra, archivo, nivel_de_lotificacion=2).presupuesto

    avisos = _elegir_de_una_vez(client, presupuesto)

    assert avisos == [
        ("2 partidas de control elegidas y 6 réplicas en los demás lotes.", "success")
    ]
    assert _cuantas(presupuesto) == 4


def _con_dos_del_muro_n1_juntos(obra, control):
    """Diez edificios con la «Cimentación» en PB y, juntas en una partida de N1, la cimbra y la
    malla del «MURO N1»: (el presupuesto, esa partida, el concreto de ese muro, sin partida)."""
    presupuesto = prototipo_de_muros(obra, 10, con_cimentacion=True)
    cimentacion = renglon_de_opus(presupuesto, cimentacion_del_edificio(1))
    partidas.elegir(control, presupuesto, [cimentacion], {cimentacion: "PB"})
    cimbra, malla, concreto = (
        renglon_de_opus(presupuesto, concepto_del_muro(1, 1, cual))
        for cual in (CIMBRA, MALLA, CONCRETO)
    )
    juntada, *_ = partidas.juntar(
        control, presupuesto, [cimbra, malla], "Relleno", etiqueta="N1"
    ).creadas
    return presupuesto, juntada, concreto


def _al_guardar_sus_conceptos(juntada, *de_mas) -> dict:
    """Lo que manda «Guardar sus conceptos» con los que tiene y `de_mas`."""
    suyos = [*juntada.conceptos.values_list("renglon", flat=True), *(r.pk for r in de_mas)]
    return {"cambiar_conceptos": juntada.pk, f"conceptos-partida-{juntada.pk}": suyos}


def _guardar_sus_conceptos(client, presupuesto, juntada, *de_mas) -> list[tuple[str, str]]:
    """Los mensajes de «Guardar sus conceptos» con los que tiene y `de_mas`."""
    return _enviar(client, presupuesto, _al_guardar_sus_conceptos(juntada, *de_mas))


QUEDA_CON_TRES = (
    "«MURO N1 › Relleno» queda con 3 conceptos y 9 réplicas en los demás lotes.",
    "success",
)


def test_guardar_sus_conceptos_avisa_si_sustituye_a_la_unica_partida_de_un_nivel(
    client, obra, control
):
    presupuesto, juntada, concreto = _con_dos_del_muro_n1_juntos(obra, control)
    # La pantalla ya abierta ofrece el concreto, que después se elige en otra pestaña.
    abierta = elemento(
        client.get(pantalla_de_partidas(presupuesto)).text,
        f"[data-partida-de-varios-conceptos={juntada.pk}]",
    )
    assert f'name="conceptos-partida-{juntada.pk}" value="{concreto.pk}"' in abierta
    partidas.elegir(control, presupuesto, [concreto], {concreto: "N2"})
    viviendas.guardar_prototipo(control, presupuesto, dict.fromkeys(TRES, NORTE_Y_SUR))
    assert _cuantas(presupuesto) == 60

    avisos = _guardar_sus_conceptos(client, presupuesto, juntada, concreto)

    assert _cuantas(presupuesto) == 40
    assert avisos == [QUEDA_CON_TRES, (SE_VA_N2, "warning")]


def test_guardar_sus_conceptos_sin_sustituir_ninguna_no_avisa(client, obra, control):
    presupuesto, juntada, concreto = _con_dos_del_muro_n1_juntos(obra, control)
    viviendas.guardar_prototipo(control, presupuesto, dict.fromkeys(("PB", "N1"), NORTE_Y_SUR))

    avisos = _guardar_sus_conceptos(client, presupuesto, juntada, concreto)

    assert avisos == [QUEDA_CON_TRES]
    assert _cuantas(presupuesto) == 40


def test_en_urbanizacion_ninguna_de_las_cuatro_avisa(client, obra, control):
    presupuesto = publicar_sintetico(obra, con_muros_de_conceptos(2)).presupuesto

    juntar = _juntar(client, presupuesto, 1, (CIMBRA, MALLA), "Etapa 1")
    assert vigente.etiquetas(presupuesto) == ["Etapa 1"]
    (juntada,) = vigente.partidas(presupuesto)
    concreto = renglon_de_opus(presupuesto, concepto_del_muro(1, 1, CONCRETO))
    conceptos = _guardar_sus_conceptos(client, presupuesto, juntada, concreto)
    elegir = _elegir_de_una_vez(client, presupuesto)
    # Control: con las elegidas hay más áreas, y al quitar la juntada se va la suya.
    assert len(vigente.etiquetas(presupuesto)) > 1
    quitar = _enviar(client, presupuesto, {"quitar": juntada.pk})
    assert "Etapa 1" not in vigente.etiquetas(presupuesto)

    assert [juntar, conceptos, elegir, quitar] == [
        [("Partida de control «MURO N1 › Relleno» creada con 2 conceptos.", "success")],
        [("«MURO N1 › Relleno» queda con 3 conceptos.", "success")],
        [("9 partidas de control elegidas.", "success")],
        [("1 partida de control quitada.", "success")],
    ]


def test_los_niveles_de_antes_y_de_despues_se_leen_bajo_el_candado_de_la_operacion(
    client, obra, control, monkeypatch
):
    presupuesto = _de_tres_niveles(obra, control, edificios=2)
    pantalla, datos = pantalla_de_partidas(presupuesto), {"quitar": partida_de_opus(N2).pk}

    def falla(*_):
        raise RuntimeError("al contar")

    # En la misma transacción: si la cuenta falla, la partida no se quita.
    with monkeypatch.context() as m, pytest.raises(RuntimeError, match="al contar"):
        m.setattr(viviendas, "al_cambiar_los_niveles", falla)
        client.post(pantalla, datos)
    assert vigente.etiquetas(presupuesto) == ["PB", "N1", "N2"]

    with anotar_consultas() as consultas:
        client.post(pantalla, datos)
    antes, despues = alrededor_del_candado(consultas, de=Presupuesto)

    assert vigente.etiquetas(presupuesto) == ["PB", "N1"]
    assert partidas_leidas(antes) == 0
    assert partidas_leidas(despues) > 0


def _para_quitar(obra, control):
    presupuesto = _de_tres_niveles(obra, control)
    return presupuesto, {"quitar": partida_de_opus(N2).pk}


def _para_juntar(obra, control):
    presupuesto = _de_conceptos(obra, control)
    return presupuesto, _al_juntar(presupuesto, 2, (MALLA, CONCRETO), "N1")


def _para_elegir_de_una_vez(obra, control):
    return _sin_partidas(obra, 4), DE_UNA_VEZ


def _para_guardar_sus_conceptos(obra, control):
    presupuesto, juntada, concreto = _con_dos_del_muro_n1_juntos(obra, control)
    partidas.elegir(control, presupuesto, [concreto], {concreto: "N2"})
    viviendas.guardar_prototipo(control, presupuesto, dict.fromkeys(TRES, NORTE_Y_SUR))
    return presupuesto, _al_guardar_sus_conceptos(juntada, concreto)


def _guardadas(presupuesto) -> dict[int, tuple[str, list[int]]]:
    """Las partidas que hay en la base: {su pk: (su etiqueta, los renglones de sus conceptos)}."""
    return {
        p.pk: (p.etiqueta, sorted(p.conceptos.values_list("renglon", flat=True)))
        for p in PartidaDeControl.objects.filter(presupuesto=presupuesto)
    }


def _truena(*_):
    raise RuntimeError("después de hacer lo suyo")


@pytest.mark.parametrize(
    ("para", "sin_el_error"),
    [
        (
            _para_quitar,
            [("10 partidas de control quitadas.", "success"), (SE_VA_N2, "warning")],
        ),
        (
            _para_juntar,
            [
                (
                    "Partida de control «MURO N2 › Relleno» creada con 2 conceptos y 9 réplicas en"
                    " los demás lotes.",
                    "success",
                ),
                (SE_VA_N2, "warning"),
            ],
        ),
        (
            _para_elegir_de_una_vez,
            [
                ("3 partidas de control elegidas y 9 réplicas en los demás lotes.", "success"),
                (FALTA_DECIR_CUANTAS, "warning"),
            ],
        ),
        (_para_guardar_sus_conceptos, [QUEDA_CON_TRES, (SE_VA_N2, "warning")]),
    ],
    ids=["quitar", "juntar", "elegir de una vez", "guardar sus conceptos"],
)
def test_si_truena_la_cuenta_de_viviendas_la_base_se_deshace_y_no_queda_ningun_mensaje(
    client, obra, control, monkeypatch, para, sin_el_error
):
    presupuesto, datos = para(obra, control)
    pantalla, antes = pantalla_de_partidas(presupuesto), _guardadas(presupuesto)

    client.raise_request_exception = False  # contesta 500, como al navegador
    with monkeypatch.context() as m:
        m.setattr(viviendas, "al_cambiar_los_niveles", _truena)
        respuesta = client.post(pantalla, datos)
    siguiente = client.get(pantalla)

    assert (respuesta.status_code, siguiente.status_code) == (500, 200)
    assert _guardadas(presupuesto) == antes
    assert "data-mensaje" not in siguiente.text
    # Control: sin el error, lo mismo se guarda, lo dice y después sale el aviso de viviendas.
    assert _enviar(client, presupuesto, datos) == sin_el_error
    assert _guardadas(presupuesto) != antes


def test_en_urbanizacion_si_truena_al_contar_las_elegidas_tampoco_se_guardan(
    client, obra, control, monkeypatch
):
    presupuesto = publicar_sintetico(obra, con_muros_de_conceptos(2)).presupuesto
    pantalla = pantalla_de_partidas(presupuesto)

    client.raise_request_exception = False
    with monkeypatch.context() as m:
        # Cuántas de las elegidas son réplicas, para el mensaje.
        m.setattr(vigente.RamaModelo, "es_replica", _truena)
        respuesta = client.post(pantalla, DE_UNA_VEZ)
    siguiente = client.get(pantalla)

    assert (respuesta.status_code, siguiente.status_code) == (500, 200)
    assert _guardadas(presupuesto) == {}
    assert "data-mensaje" not in siguiente.text
    # Control: sin el error, se eligen y lo dice.
    assert _elegir_de_una_vez(client, presupuesto) == [
        ("12 partidas de control elegidas.", "success")
    ]
    assert len(_guardadas(presupuesto)) == 12


@pytest.mark.parametrize(
    ("que", "lecturas"),
    [("quitar", 1), ("juntar", 1), ("elegir de una vez", 3), ("guardar sus conceptos", 2)],
)
def test_en_urbanizacion_ninguna_de_las_cuatro_lee_de_mas(client, obra, control, que, lecturas):
    """Lo que cada una lee sin el aviso: sin lotes no hay viviendas que contar, y no compara."""
    presupuesto = publicar_sintetico(obra, con_muros_de_conceptos(2)).presupuesto
    # En dos áreas: la cimbra y la malla del «MURO N1», juntas, y la malla del «MURO N2».
    _juntar(client, presupuesto, 1, (CIMBRA, MALLA), "Etapa 1")
    malla = renglon_de_opus(presupuesto, concepto_del_muro(1, 2, MALLA))
    partidas.elegir(control, presupuesto, [malla], {malla: "Etapa 2"})
    juntada, _ = vigente.partidas(presupuesto)
    concreto = renglon_de_opus(presupuesto, concepto_del_muro(1, 1, CONCRETO))
    datos = {
        "quitar": {"quitar": juntada.pk},
        "juntar": _al_juntar(presupuesto, 2, (CIMBRA, CONCRETO), "Etapa 3"),
        "elegir de una vez": DE_UNA_VEZ,
        "guardar sus conceptos": _al_guardar_sus_conceptos(juntada, concreto),
    }[que]
    antes = _guardadas(presupuesto)

    with anotar_consultas() as consultas:
        client.post(pantalla_de_partidas(presupuesto), datos)

    assert _guardadas(presupuesto) != antes  # control: sí la hizo
    assert contar(consultas).lecturas == lecturas


def test_en_vivienda_quitar_lee_las_partidas_antes_y_despues_para_comparar(client, obra, control):
    """El control de urbanización: la lectura de `quitar`, y las de los niveles de antes y de
    después."""
    presupuesto, datos = _para_quitar(obra, control)

    with anotar_consultas() as consultas:
        client.post(pantalla_de_partidas(presupuesto), datos)

    assert contar(consultas).lecturas == 3


def test_si_los_lotes_llegan_mientras_se_abre_la_operacion_el_aviso_sale(
    client, obra, control, monkeypatch
):
    """Si hay viviendas lo dice el presupuesto ya bloqueado: le ponen su nivel de lotificación
    entre que la petición lo lee y que la operación lo bloquea."""
    presupuesto = _sin_partidas(obra, 4)
    nivel = presupuesto.nivel_de_lotificacion
    lotificacion.cambiar_nivel(control, presupuesto, None)
    leer_lo_elegido = views.enviados.elegido

    def mientras_llegan_los_lotes(*args, **kwargs):
        ahora = Presupuesto.objects.get(pk=presupuesto.pk)
        if ahora.nivel_de_lotificacion is None:
            lotificacion.cambiar_nivel(control, ahora, nivel)
        return leer_lo_elegido(*args, **kwargs)

    monkeypatch.setattr(views.enviados, "elegido", mientras_llegan_los_lotes)

    assert (FALTA_DECIR_CUANTAS, "warning") in _enviar(client, presupuesto, DE_UNA_VEZ)


# --- La ficha del lote y las viviendas del prototipo ----------------------------------------


def _ficha(client, presupuesto) -> str:
    lote = vigente.lotes(presupuesto)[1]
    return client.get(reverse("presupuesto:lote", args=[lote.pk])).text


def _del_prototipo(client, presupuesto) -> str:
    return client.get(reverse("presupuesto:viviendas", args=[presupuesto.pk])).text


def test_la_ficha_dice_como_hacer_que_cuenten_las_de_un_nivel_que_ya_no_esta(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, edificios=2)
    _guardar(client, presupuesto, {N2: "N3"})
    no_cuentan = "No cuentan, porque su nivel ya no está en el prototipo: N2 Norte, N2 Sur."

    de_control = texto(elemento(_ficha(client, presupuesto), "[data-no-cuentan]"))
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    client.force_login(residente)
    de_quien_consulta = texto(elemento(_ficha(client, presupuesto), "[data-no-cuentan]"))

    assert de_control == (
        f"{no_cuentan} Para que cuenten, vuelve a poner ese nivel a alguna partida en Partidas de"
        " control."
    )
    assert de_quien_consulta == no_cuentan


def test_sin_partidas_de_control_no_se_anuncia_como_horizontal(client, obra, control):
    presupuesto = _sin_partidas(obra, 4)

    assert texto(elemento(_ficha(client, presupuesto), "[data-sin-niveles]")) == (
        "El prototipo aún no tiene partidas de control: por ahora este lote cuenta como una"
        " vivienda."
    )
    html = _del_prototipo(client, presupuesto)
    assert texto(elemento(html, "[data-sin-niveles]")) == (
        "El prototipo aún no tiene partidas de control: por ahora cada lote cuenta como una"
        " vivienda. Su orientación se captura en la ficha de cada lote."
    )
    assert "4 viviendas en 4 lotes" in texto(elemento(html, "[data-cuantas-viviendas]"))


def test_con_partidas_y_sin_niveles_sigue_diciendo_vivienda_horizontal(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, edificios=4, etiquetas=("", "", ""))

    assert texto(elemento(_ficha(client, presupuesto), "[data-sin-niveles]")) == (
        "Vivienda horizontal: el lote es la vivienda (1 vivienda)."
    )
    assert texto(elemento(_del_prototipo(client, presupuesto), "[data-sin-niveles]")) == (
        "Vivienda horizontal: el prototipo no tiene niveles, así que cada lote es una vivienda. Su"
        " orientación se captura en la ficha de cada lote."
    )


def test_con_niveles_no_dice_ninguna_de_las_dos(client, obra, control):
    presupuesto = _de_tres_niveles(obra, control, edificios=2)

    for html in (_ficha(client, presupuesto), _del_prototipo(client, presupuesto)):
        assert elementos(html, "[data-sin-niveles]") == []
        assert elementos(html, "[data-cuantas-viviendas]") != []
