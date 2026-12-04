"""La hoja del programa pide solo las partidas de su lote, y `actividades.guardar` y «aceptar la
sugerencia» revisan el presupuesto antes del candado de la obra: bajo él no se arma el árbol ni
se lee ninguna partida (spec #581, ticket #586; spec #599, #604 y #606). Cada una pregunta por sus
partidas qué está pendiente, sin pasarse la respuesta. Y dicen lo mismo que antes: la pendiente,
con y sin programa, la movida a otro lote y la que quedó fuera de los lotes.

En la obra sintética (`compras.tests.utiles.arboleda`) cada «Entrega de Edificio n» es un lote
con «Cimentación» y «Muros» como partidas de control. Hoy es el martes 20/10/2026 (`conftest`)."""

import pytest
from django.urls import reverse

from avance.models import CapturaDeAvance
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    cimentacion_fuera_de_los_lotes,
    edificio,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    obra_de_dos_presupuestos,
    publicar_sintetico,
    renglon_de_opus,
)
from programa import actividades, sugerencia
from programa.actividades import ProgramaRechazado
from programa.models import ActividadProgramada
from programa.reglas import Cambio
from programa.tests.en_el_tiempo import DEL_12, programada_antes
from programa.tests.utiles import escrituras, programado, programar, semana
from tests.consultas import Conteo, alrededor_del_candado, anotar_consultas, contar, partidas_leidas
from tests.elementos import elemento, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

PENDIENTE_SIN_PROGRAMA = "Pendiente para control de obra: no se programa."
PENDIENTE_CON_PROGRAMA = (
    "Pendiente para control de obra: su programa se conserva, pero no se edita ni cuenta."
)


@pytest.fixture
def g():
    return arboleda()


def _url_del_lote(presupuesto, lote) -> str:
    return reverse("programa:lote", args=[presupuesto.pk, lote.pk])


def _campo(partida, n: int) -> str:
    return f"paso-{partida.pk}-{semana(n).isoformat()}"


def _renglon(html: str, partida) -> str:
    return elemento(html, f"#partida-{partida.pk}")


def _campos(renglon: str, partida) -> list[int]:
    """Las semanas (1 a 4) con campo de paso en el renglón."""
    return [n for n in range(5) if f'name="{_campo(partida, n)}"' in renglon]


def _cambios_del_edificio(g, edificio: int) -> list[Cambio]:
    """Fuera de lo contado: `g.muros` lee todas las partidas."""
    muros, cimentacion = g.muros(edificio), g.cimentacion(edificio)
    return [
        Cambio(muros, muros.lote, semana(1), 25),
        Cambio(cimentacion, cimentacion.lote, semana(2), 50),
    ]


def test_bajo_el_candado_de_la_obra_guardar_no_lee_el_presupuesto(g):
    """Lo que revisa del presupuesto (si cada partida se programa en su lote, pendientes
    incluidas) lo pregunta antes del candado, una vez para todos los cambios y solo por sus
    partidas (#604). Bajo él no lee ninguna partida, ni acotada: el presupuesto de cada
    actividad nueva es el de su partida, que el cambio ya trae (#606)."""
    cambios = _cambios_del_edificio(g, 1)

    with anotar_consultas() as consultas:
        guardado = actividades.guardar(g.residente, g.obra, cambios)

    assert len(guardado.guardadas) == 2
    antes, bajo = alrededor_del_candado(consultas)
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(antes) > 0  # control: sí lo pregunta, antes
    assert partidas_leidas(bajo) == 0
    # Lo que el candado protege sí se lee bajo él.
    despues = " ".join(c.sql for c in bajo)
    assert CapturaDeAvance._meta.db_table in despues
    assert f'FROM "{ActividadProgramada._meta.db_table}"' in despues


def test_la_actividad_nueva_es_del_presupuesto_de_su_partida():
    """En una obra con vivienda y urbanización, cada actividad nueva lleva el presupuesto de su
    partida, que el cambio ya trae (#606), y no el primero de la obra."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    partidas.elegir(control, vivienda, [renglon_de_opus(vivienda, edificio(1) + 100)])
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 10)])
    de_vivienda, de_urbanizacion = vigente.partidas(vivienda)[0], vigente.partidas(urbanizacion)[0]

    guardado = actividades.guardar(
        control,
        obra,
        [
            Cambio(de_vivienda, de_vivienda.lote, semana(1), 25),
            Cambio(de_urbanizacion, None, semana(1), 50),
        ],
    )

    assert sorted((a.partida.pk, a.presupuesto.pk) for a in guardado.guardadas) == sorted(
        [(de_vivienda.pk, vivienda.pk), (de_urbanizacion.pk, urbanizacion.pk)]
    )


def test_bajo_el_candado_de_la_obra_aceptar_la_sugerencia_no_lee_el_presupuesto(time_machine, g):
    """Lo del presupuesto (qué está pendiente, para la sugerencia y para lo que guarda) lo
    pregunta antes del candado, solo por las partidas del lote, sin leer todas (#606)."""
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)

    with anotar_consultas() as consultas:
        guardado = sugerencia.aceptar(g.residente, g.presupuesto, muros.lote)

    assert [(a.partida, a.paso) for a in guardado.guardadas] == [(muros, 50)]
    assert programado(muros) == {-1: 50, 1: 50}  # la de la semana pasada y la aceptada
    antes, bajo = alrededor_del_candado(consultas)
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(antes) > 0  # control: sí lo pregunta, antes
    assert partidas_leidas(bajo) == 0


def test_bajo_el_candado_de_la_obra_guardar_crea_de_una_vez(g):
    """Los dos cambios de la prueba de arriba, los dos nuevos: una escritura que crea los dos, bajo
    el candado de la obra, y ninguna antes (spec #716, ticket #717)."""
    cambios = _cambios_del_edificio(g, 1)

    with anotar_consultas() as consultas:
        actividades.guardar(g.residente, g.obra, cambios)

    antes, bajo = alrededor_del_candado(consultas)
    assert escrituras(antes) == []
    assert escrituras(bajo) == [("INSERT", 2)]  # antes, una por actividad
    assert partidas_leidas(bajo) == 0
    assert programado(g.muros(1)) == {1: 25}
    assert programado(g.cimentacion(1)) == {2: 50}


def test_aceptar_la_sugerencia_escribe_una_vez(client, time_machine, g):
    """«Muros» del Edificio 1, programada a 50 % la semana del 12/10 y sin cumplir (#717)."""
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    client.force_login(g.residente)
    url = reverse("programa:sugerencia_del_lote", args=[g.presupuesto.pk, muros.lote_id])

    with anotar_consultas() as consultas:
        respuesta = client.post(url, {"sugerencia": "aceptar"}, follow=True)

    assert mensajes(respuesta.text) == [
        "Sugerencia aceptada: 1 actividad programada en la semana del 26/10/2026."
    ]
    assert escrituras(consultas) == [("INSERT", 1)]
    assert programado(muros) == {-1: 50, 1: 50}


def _programa_75_la_siguiente(g, muros, _):
    actividades.guardar(g.residente, g.obra, [Cambio(muros, muros.lote, semana(1), 75)])


def _captura_hoy_al_50(g, muros, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )


@pytest.mark.parametrize(
    ("en_medio", "queda"),
    [
        (_programa_75_la_siguiente, {-1: 50, 1: 75}),  # lo ya programado después no se sugiere
        (_captura_hoy_al_50, {-1: 50}),  # lo que ya alcanzó su paso a hoy, tampoco
    ],
)
def test_aceptar_vuelve_a_revisar_bajo_el_candado_lo_que_otro_guardo_despues_de_sugerir(
    time_machine, g, monkeypatch, archivos_en_memoria, en_medio, queda
):
    """Otro guarda entre que `aceptar` calcula la sugerencia y `guardar` toma el candado de la
    obra: bajo él se vuelve a revisar lo que el candado protege (lo programado y el avance), y
    se acepta lo mismo que si la sugerencia se hubiera calculado después."""
    muros = g.muros(1)
    programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    guardar, hecho = actividades.guardar, []

    def con_otro_en_medio(quien, obra, cambios, **opciones):
        if not hecho:  # el de en medio también guarda por aquí
            hecho.append(True)
            en_medio(g, muros, archivos_en_memoria)
        return guardar(quien, obra, cambios, **opciones)

    monkeypatch.setattr(actividades, "guardar", con_otro_en_medio)
    guardado = sugerencia.aceptar(g.residente, g.presupuesto, muros.lote)

    assert (guardado.guardadas, guardado.rechazos) == ([], [])
    assert programado(muros) == queda
    # Control: calculada después, la sugerencia tampoco lo trae (sin carrera, la otra prueba de
    # aceptar guarda los Muros al 50 en la siguiente).
    assert sugerencia.de(g.presupuesto, muros.lote) is None


def test_la_sugerencia_de_la_hoja_no_sugiere_la_pendiente(client, time_machine, g):
    """«Muros» de los Edificios 1 y 2, sin cumplir la semana pasada; la del 1 queda pendiente."""
    pendiente, otra = g.muros(1), g.muros(2)
    for muros in (pendiente, otra):
        programada_antes(time_machine, g.residente, g.obra, muros, DEL_12, 50)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g.presupuesto, pendiente.lote)).text
    del_otro = client.get(_url_del_lote(g.presupuesto, otra.lote)).text

    assert "data-sugerencia" not in html
    # Control: la pendiente está en la hoja, y la del otro lote, que no lo está, se sugiere.
    assert PENDIENTE_SIN_PROGRAMA in texto(_renglon(html, pendiente))
    assert "Muros Alcanzó 0 % al 18/10 50 %" in texto(elemento(del_otro, "[data-sugerencia]"))


def test_la_hoja_rechaza_la_pendiente_mandada_a_mano(client, g):
    """«Cimentación» y «Muros» del Edificio 1 quedan pendientes (una dentro de la otra): la hoja
    no ofrece sus campos, pero nada impide teclear el envío."""
    cimentacion = g.cimentacion(1)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    respuesta = client.post(
        _url_del_lote(g.presupuesto, cimentacion.lote), {_campo(cimentacion, 1): "25"}
    )

    assert respuesta.status_code == 200
    assert "está pendiente para control de obra: no se programa." in texto(
        elemento(respuesta.text, "[data-rechazo]")
    )
    assert programado(cimentacion) == {}
    # Control: la del Edificio 2 no está pendiente y se guarda.
    otra = g.cimentacion(2)
    client.post(_url_del_lote(g.presupuesto, otra.lote), {_campo(otra, 1): "25"})
    assert programado(otra) == {1: 25}


def test_la_hoja_dice_de_la_pendiente_lo_mismo_con_y_sin_programa(client, g):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    programar(g.residente, g.obra, muros, 2, 50)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g.presupuesto, muros.lote)).text
    otro = client.get(_url_del_lote(g.presupuesto, g.muros(2).lote)).text

    sin_programa = _renglon(html, cimentacion)
    assert PENDIENTE_SIN_PROGRAMA in texto(sin_programa)
    assert _campos(sin_programa, cimentacion) == []
    con_programa = _renglon(html, muros)
    assert PENDIENTE_CON_PROGRAMA in texto(con_programa)
    assert "50 %" in texto(con_programa)
    assert _campos(con_programa, muros) == []
    # Control: la de otro lote se programa, con los campos de sus 4 semanas.
    assert _campos(_renglon(otro, g.muros(2)), g.muros(2)) == [1, 2, 3, 4]
    assert "Pendiente" not in texto(_renglon(otro, g.muros(2)))


def test_la_que_una_version_movio_a_otro_lote_sale_aparte_con_su_programa(client, g):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    lote_de_antes = muros.lote
    programar(g.residente, g.obra, muros, 1, 75)
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g.presupuesto, lote_de_antes)).text

    otras = elemento(html, "[data-otras]")
    assert "Muros" in texto(_renglon(otras, muros))
    assert "75 %" in texto(_renglon(otras, muros))
    assert _campos(_renglon(html, muros), muros) == []
    # Control: la que sigue en el lote se programa, con los campos de sus 4 semanas.
    hoja = elemento(html, "#hoja-del-programa")
    assert _campos(_renglon(hoja, cimentacion), cimentacion) == [1, 2, 3, 4]
    assert f"partida-{muros.pk}" not in hoja


def test_la_que_quedo_fuera_de_los_lotes_se_rechaza_por_eso(g):
    """Mandada a mano: dice que está fuera de los lotes, no que está pendiente, y lo demás se
    guarda."""
    fuera, en_sus_lotes = cimentacion_fuera_de_los_lotes(g.obra, 2)
    cambios = [Cambio(p, p.lote, semana(1), 50) for p in [fuera, *en_sus_lotes]]

    guardado = actividades.guardar(g.residente, g.obra, cambios, parcial=True)

    assert [r.porque for r in guardado.rechazos] == [
        "«Cimentación» está fuera de los lotes: no se programa."
    ]
    assert programado(fuera, lote=None) == {}
    assert [programado(p) for p in en_sus_lotes] == [{1: 50}, {1: 50}]
    with pytest.raises(ProgramaRechazado, match="está fuera de los lotes: no se programa"):
        actividades.guardar(g.residente, g.obra, cambios[:1])
