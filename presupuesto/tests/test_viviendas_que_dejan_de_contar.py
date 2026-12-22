"""«Guardar» en Partidas de control avisa si cambia cuántas viviendas cuentan: los niveles del
prototipo son las etiquetas de sus partidas, y una vivienda de un nivel que ya no está no cuenta.
Y lo que dicen después la ficha del lote y las viviendas del prototipo, también antes de elegir
las partidas de control."""

import pytest
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente, viviendas
from presupuesto.tests.utiles import (
    con_edificios,
    pantalla_de_partidas,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

PB, N1, N2 = 1010, 1020, 1030  # los muros del Edificio 1, la rama modelo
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


def _sin_partidas(obra, edificios: int):
    return publicar_sintetico(
        obra, con_edificios(edificios, niveles=TRES), nivel_de_lotificacion=2
    ).presupuesto


def _de_tres_niveles(obra, control, edificios: int = 10, etiquetas=TRES, por_nivel=None):
    """Los tres muros del Edificio 1 elegidos con esas etiquetas y réplica en los demás, y dos
    viviendas en cada nivel (o las de `por_nivel`)."""
    presupuesto = _sin_partidas(obra, edificios)
    muros = [renglon_de_opus(presupuesto, i) for i in (PB, N1, N2)]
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
