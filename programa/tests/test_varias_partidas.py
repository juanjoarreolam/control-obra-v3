"""«Programar en varios lotes» (spec #620, ticket #628): varias partidas de control, cada una a su
paso, en la misma semana y en los lotes marcados, con un solo guardado. Lo que existe sin
JavaScript: la lista de partidas con sus pasos, la semana, los lotes y guardar.

Los datos (`m`, de `utiles.muros_de_conceptos`): tres lotes, «Entrega de Edificio 1» (Manzana 2,
Primera etapa), «Entrega de Edificio 2» (Manzana 10, sin etapa) y «Entrega de Edificio 3»
(Manzana 2, sin etapa), y cuatro partidas de control en el orden del árbol: con etiqueta «N1»,
«MURO N1 › Cimbra de muro» (3 lotes), «MURO N1 › Malla electrosoldada en muro» (2: el Edificio 3
no la trae) y «MURO N1 › Concreto en muro» (3); con etiqueta «N2», «MURO N2», elegido entero
(3). Hoy es el martes 20/10/2026 (`conftest`): la semana en curso es la del 19/10 y las que se
programan, las del 26/10, 02/11, 09/11 y 16/11."""

import datetime
import re
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import (
    con_edificios,
    partida_de_opus,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from programa import actividades
from programa.models import ActividadProgramada
from programa.reglas import Cambio
from programa.tests.utiles import (
    Muros,
    de_un_contratista,
    escrituras,
    muros_de_conceptos,
    programado,
    programar,
    semana,
    una_escalera_entre_dos_muros,
)
from subcontratos.tests.utiles import BLOCK
from tests.consultas import anotar_consultas
from tests.elementos import elemento, elementos, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def m() -> Muros:
    return muros_de_conceptos()


def _partidas(html: str) -> str:
    return elemento(html, "[data-partidas]")


def _grupos(html: str) -> list[tuple[str, str]]:
    """(etiqueta, cuenta) de cada grupo de etiqueta de la lista de partidas, en su orden."""
    return [
        (texto(elemento(g, "[data-etiqueta]")), texto(elemento(g, "[data-cuenta]")))
        for g in elementos(_partidas(html), "[data-grupo]")
    ]


def _grupo(html: str, etiqueta: str) -> str:
    return elemento(_partidas(html), f'[data-grupo="{etiqueta}"]')


def _bloques(grupo: str) -> list[tuple[str | None, list[str]]]:
    """(encabezado del agrupador, None sin él; [cada partida como se lee]) de cada bloque."""
    resultado = []
    for bloque in elementos(grupo, "[data-bloque]"):
        encabezado = elementos(bloque, "[data-agrupador]")
        resultado.append(
            (
                texto(encabezado[0]) if encabezado else None,
                [texto(nombre) for nombre in elementos(bloque, "[data-nombre]")],
            )
        )
    return resultado


def test_la_lista_agrupa_por_etiqueta_y_dentro_por_su_agrupador(client, m):
    client.force_login(m.residente)

    html = client.get(m.url).text

    assert _grupos(html) == [("N1", "3"), ("N2", "1")]
    assert _bloques(_grupo(html, "N1")) == [
        (
            "MURO N1",
            [
                "Cimbra de muro · 3 lotes",
                "Malla electrosoldada en muro · 2 lotes",
                "Concreto en muro · 3 lotes",
            ],
        )
    ]
    assert _bloques(_grupo(html, "N2")) == [(None, ["MURO N2 · 3 lotes"])]


def test_si_otra_partida_se_mete_en_medio_el_agrupador_se_repite(client):
    """Solo se juntan las seguidas: la escalera parte en dos el «Muro N1». Con un solo lote, cada
    partida dice «· 1 lote»."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = una_escalera_entre_dos_muros(obra, control)
    client.force_login(control)

    html = client.get(reverse("programa:en_masa", args=[presupuesto.pk])).text

    assert _grupos(html) == [("N1", "3")]
    assert _bloques(_grupo(html, "N1")) == [
        ("Muro N1", ["Muro de block · 1 lote"]),
        ("Escalera N1", ["Muro de block · 1 lote"]),
        ("Muro N1", ["Muro de block · 1 lote"]),
    ]


def _pasos(renglon: str) -> list[tuple[str, str, bool]]:
    """(valor, cómo se lee, si va elegido) de cada paso del renglón de una partida."""
    return [
        (
            re.search(r'value="([^"]*)"', paso)[1],
            texto(paso),
            " checked>" in paso,
        )
        for paso in elementos(renglon, "[data-opcion]")
    ]


def test_cada_partida_trae_sus_cinco_pasos_con_el_de_sin_cambio_elegido(client, m):
    client.force_login(m.residente)

    lista = _partidas(client.get(m.url).text)

    renglones = elementos(lista, "[data-partida]")
    assert len(renglones) == 4
    for renglon in renglones:
        assert _pasos(renglon) == [
            ("", "— Sin cambio", True),
            ("25", "25", False),
            ("50", "50", False),
            ("75", "75", False),
            ("100", "100", False),
        ]
    cimbra = elemento(lista, f"[data-partida={m.clave(m.cimbra(1))}]")
    assert 'aria-label="Paso esperado de MURO N1 › Cimbra de muro"' in cimbra
    assert f'name="paso-{m.clave(m.cimbra(1))}"' in cimbra
    assert texto(elemento(lista, "[data-ayuda]")) == (
        "«—» deja la partida como está: no programa ni quita nada. Para quitar una actividad, "
        "abre la hoja de su lote."
    )


def test_los_textos_de_la_pantalla_palabra_por_palabra(client, m):
    """Los de «Los textos, palabra por palabra» de la spec que no dice otra prueba: el subtítulo,
    el título de la lista, el filtro, el control del agrupador, la cuenta de lotes y la ayuda
    junto al botón."""
    client.force_login(m.residente)

    html = client.get(m.url).text

    assert texto(elemento(html, "[data-subtitulo]")) == (
        f"{m.presupuesto.nombre} varias partidas, cada una a su paso, en la misma semana y en "
        "los lotes que marques"
    )
    assert texto(elemento(html, "#partidas")) == "Partidas y el paso de cada una"
    filtro = elemento(_partidas(html), "[data-filtro]")
    assert 'placeholder="Filtrar partidas"' in filtro and 'aria-label="Filtrar partidas"' in filtro
    poner = elemento(_partidas(html), '[data-poner="MURO N1"]')
    assert 'aria-label="Poner todas las de MURO N1 a"' in poner.split(">", 1)[0]
    assert [texto(boton) for boton in elementos(poner, "[data-paso]")] == [
        "— Sin cambio",
        "25",
        "50",
        "75",
        "100",
    ]
    assert texto(elemento(html, "#lotes")) == "Lotes 3"
    assert texto(elemento(html, "[data-ayuda-al-guardar]")) == (
        "El lote donde no se pueda (ya está al 100 %, el paso no supera su avance, dejaría otra "
        "semana por debajo…) se dice al guardar y no detiene a los demás."
    )


def _abiertos(html: str) -> dict[str, bool]:
    return {
        re.search(r'data-grupo="([^"]*)"', g)[1]: bool(re.match(r"<details[^>]* open[ >]", g))
        for g in elementos(_partidas(html), "[data-grupo]")
    }


def test_llega_abierto_el_primer_grupo_y_al_volver_con_un_error_tambien_el_que_trae_un_paso(
    client, m
):
    client.force_login(m.residente)

    al_llegar = client.get(m.url).text
    con_error = client.post(
        m.url, {"semana": semana(1).isoformat(), f"paso-{m.clave(m.muro_n2(1))}": "100"}
    ).text

    assert _abiertos(al_llegar) == {"N1": True, "N2": False}
    assert _abiertos(con_error) == {"N1": True, "N2": True}
    assert "Marca al menos un lote" in elemento(con_error, "[data-error]")


# ───────────── Los lotes ─────────────


def _lotes(html: str) -> list[tuple[str | None, list[str]]]:
    """(banda del grupo, None sin grupos; [cada lote como se lee]) de la lista de lotes."""
    lista = elemento(html, "[data-lotes]")
    grupos = elementos(lista, "[data-grupo]")
    if not grupos:
        return [(None, [texto(lote) for lote in elementos(lista, "[data-lote]")])]
    return [
        (
            re.search(r'data-grupo="([^"]*)"', grupo)[1],
            [texto(lote) for lote in elementos(grupo, "[data-lote]")],
        )
        for grupo in grupos
    ]


EDIFICIO = {n: f"Entrega de Edificio {n}" for n in (1, 2, 3)}


@pytest.mark.parametrize(
    ("agrupar", "esperados"),
    [
        ("manzana", [("Manzana 2", [EDIFICIO[1], EDIFICIO[3]]), ("Manzana 10", [EDIFICIO[2]])]),
        # Sin elegir: la obra tiene etapas.
        (None, [("Primera etapa", [EDIFICIO[1]]), ("Sin etapa", [EDIFICIO[2], EDIFICIO[3]])]),
        ("ninguno", [(None, [EDIFICIO[1], EDIFICIO[2], EDIFICIO[3]])]),
    ],
    ids=["por manzana", "por omisión, por etapa", "ninguno"],
)
def test_los_lotes_son_todos_los_del_presupuesto_agrupados_y_cada_uno_dice_solo_su_nombre(
    client, m, agrupar, esperados
):
    """El Edificio 3 sale aunque la malla no esté en él: los lotes no son los de una partida."""
    client.force_login(m.residente)

    html = client.get(m.url, {"agrupar": agrupar} if agrupar else {}).text

    assert _lotes(html) == esperados
    assert re.findall(r'name="lote" value="(\d+)"', elemento(html, "[data-lotes]")) == [
        str(m.lote(n).pk) for e in esperados for n in (int(t[-1]) for t in e[1])
    ]


def test_los_lotes_no_dicen_su_avance_ni_su_responsable(client, m, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria, m.residente, m.obra, [m.cimbra(2)], 50, maistro=el_maistro(m.obra)
    )
    de_un_contratista(m, BLOCK, m.cimbra(2))
    client.force_login(m.residente)

    lotes = elemento(client.get(m.url).text, "[data-lotes]")
    hoja = client.get(reverse("programa:lote", args=[m.presupuesto.pk, m.lote(2).pk])).text

    assert EDIFICIO[2] in lotes
    assert "avance" not in lotes and "50 %" not in lotes and BLOCK not in lotes
    # Control: la hoja del lote sí dice quién la tiene.
    assert BLOCK in elemento(hoja, f"#partida-{m.cimbra(2).pk}")


# ───────────── Guardar ─────────────


def _envio(m, lotes=(), semana_n: int | None = 1, **pasos) -> dict:
    """Lo que manda la pantalla sin JavaScript: el paso de cada partida («—» vacío), los lotes
    marcados y la semana. `pasos`: cimbra, malla, concreto o muro_n2 = el paso."""
    datos = {
        f"paso-{m.clave(getattr(m, cual)(1))}": str(pasos.get(cual, ""))
        for cual in ("cimbra", "malla", "concreto", "muro_n2")
    }
    datos["lote"] = [m.lote(n).pk for n in lotes]
    if semana_n is not None:
        datos["semana"] = semana(semana_n).isoformat()
    return datos


def test_cada_partida_con_paso_queda_a_ese_paso_en_cada_lote_marcado_y_en_la_semana(client, m):
    client.force_login(m.residente)

    respuesta = client.post(m.url, _envio(m, (1, 2), 1, cimbra=50, muro_n2=100))

    assert respuesta.status_code == 302
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 50}, {1: 50}, {}]
    assert [programado(m.muro_n2(n)) for n in (1, 2, 3)] == [{1: 100}, {1: 100}, {}]
    assert [programado(m.malla(n)) for n in (1, 2)] == [{}, {}]
    assert [programado(m.concreto(n)) for n in (1, 2, 3)] == [{}, {}, {}]
    assert ActividadProgramada.objects.count() == 4


def test_sin_cambio_no_toca_lo_que_ya_estaba_programado(client, m):
    programar(m.residente, m.obra, m.concreto(1), 1, 50)
    client.force_login(m.residente)

    client.post(m.url, _envio(m, (1, 2), 1, cimbra=50, muro_n2=100))

    assert programado(m.concreto(1)) == {1: 50}
    # Control: lo demás sí se programó.
    assert programado(m.cimbra(1)) == {1: 50}


def test_cambia_el_paso_de_la_que_ya_existe(client, m):
    programar(m.residente, m.obra, m.cimbra(1), 1, 50)
    client.force_login(m.residente)

    client.post(m.url, _envio(m, (1,), 1, cimbra=75))

    assert programado(m.cimbra(1)) == {1: 75}
    assert ActividadProgramada.objects.filter(partida=m.cimbra(1)).count() == 1


def test_lo_que_no_se_puede_en_un_lote_no_detiene_a_los_demas(client, m, archivos_en_memoria):
    capturar_con_foto(
        archivos_en_memoria, m.residente, m.obra, [m.cimbra(2)], 100, maistro=el_maistro(m.obra)
    )
    client.force_login(m.residente)

    respuesta = client.post(m.url, _envio(m, (1, 2, 3), 1, cimbra=75), follow=True)

    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 75}, {}, {1: 75}]
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida.",
        "«MURO N1 › Cimbra de muro»: no se programó en 1 de 3 lotes. Ya está al 100 %: Entrega "
        "de Edificio 2.",
    ]


def test_la_partida_que_no_esta_en_un_lote_se_programa_en_los_demas(client, m):
    client.force_login(m.residente)

    respuesta = client.post(m.url, _envio(m, (1, 2, 3), 1, malla=50), follow=True)

    assert respuesta.status_code == 200
    assert [programado(m.malla(n)) for n in (1, 2)] == [{1: 50}, {1: 50}]
    assert not ActividadProgramada.objects.filter(lote=m.lote(3)).exists()


def test_dos_partidas_de_la_misma_posicion_en_un_lote_reciben_las_dos_el_cambio(client):
    """Con los datos de `_una_replica_a_la_rama_modelo`: el «Muro N1» del Edificio 2 (2020) pasó
    al 1, que ya tenía el suyo (1020, la clave), y ese quedó pendiente."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, movidos={2020: 1000}))
    pendiente, llego, del_3 = (partida_de_opus(i) for i in (1020, 2020, 3020))
    lotes = vigente.lotes(presupuesto)
    muro_n1 = vigente.posicion(pendiente)
    url = reverse("programa:en_masa", args=[presupuesto.pk])
    client.force_login(residente)

    html = client.get(url).text
    respuesta = client.post(
        url,
        {
            "lote": [lote.pk for lote in lotes],
            "semana": semana(1).isoformat(),
            f"paso-{muro_n1.clave}": "50",
        },
        follow=True,
    )

    assert texto(elemento(elemento(html, f"[data-partida={muro_n1.clave}]"), "[data-nombre]")) == (
        "Muro N1 · 2 lotes"
    )
    assert llego.lote == lotes[0] and pendiente.lote == lotes[0]
    assert programado(llego) == {1: 50}
    assert programado(pendiente) == {}
    assert programado(del_3) == {1: 50}
    assert not ActividadProgramada.objects.filter(lote=lotes[1]).exists()
    # El Edificio 1, con una de las dos rechazada, cuenta como no programado (#629).
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida.",
        "«Muro N1»: no se programó en 2 de 3 lotes. No está en ese lote: Entrega de Edificio 2. "
        "Pendiente para control de obra: Entrega de Edificio 1.",
    ]


# ───────────── Lo que se escribe (spec #716, ticket #717) ─────────────
# Una escritura es una orden a la base que crea, cambia o quita actividades programadas: un
# INSERT, un UPDATE o un DELETE de su tabla (`utiles.escrituras`, con las filas de cada una).

MEXICO = ZoneInfo("America/Mexico_City")
# El aviso de siempre al mandar la malla a los tres lotes (`varios_lotes.resumen`): los casos del
# ticket solo citan el mensaje de lo guardado.
MALLA_NO_ESTA = (
    "«MURO N1 › Malla electrosoldada en muro»: no se programó en 1 de 3 lotes. No está en ese "
    "lote: Entrega de Edificio 3."
)


def _guardar(client, m, datos) -> tuple[list[str], list[tuple[str, int]]]:
    """Los mensajes con que vuelve la pantalla y las escrituras del guardado."""
    with anotar_consultas() as consultas:
        respuesta = client.post(m.url, datos, follow=True)
    assert respuesta.status_code == 200
    return mensajes(respuesta.text), escrituras(consultas)


def _las_11(m) -> list:
    """Cada partida en cada uno de sus lotes: la malla no está en el Edificio 3."""
    return [
        getattr(m, cual)(n)
        for cual in ("cimbra", "malla", "concreto", "muro_n2")
        for n in (1, 2, 3)
        if (cual, n) != ("malla", 3)
    ]


def _a_las(time_machine, *momento) -> None:
    """Ahora es `momento` (año, mes, día, hora, minuto) en México."""
    time_machine.move_to(datetime.datetime(*momento, tzinfo=MEXICO), tick=False)


def _quien_y_cuando(partida) -> tuple[int, str, str]:
    """(paso, quién, cuándo en México) de la actividad de la partida en su lote, la semana 1."""
    a = ActividadProgramada.objects.get(partida=partida, lote=partida.lote, semana=semana(1))
    return (
        a.paso,
        a.capturada_por.username,
        a.capturada_en.astimezone(MEXICO).strftime("%d/%m/%Y %H:%M"),
    )


def test_en_los_tres_lotes_crea_las_11_de_una_vez(client, m):
    client.force_login(m.residente)

    dicho, escrito = _guardar(
        client, m, _envio(m, (1, 2, 3), 1, cimbra=75, malla=50, concreto=25, muro_n2=100)
    )

    assert dicho == [
        "Programa guardado para la semana del 26/10/2026: 11 actividades de 4 partidas.",
        MALLA_NO_ESTA,
    ]
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 75}, {1: 75}, {1: 75}]
    assert [programado(m.malla(n)) for n in (1, 2)] == [{1: 50}, {1: 50}]
    assert [programado(m.concreto(n)) for n in (1, 2, 3)] == [{1: 25}, {1: 25}, {1: 25}]
    assert [programado(m.muro_n2(n)) for n in (1, 2, 3)] == [{1: 100}, {1: 100}, {1: 100}]
    assert escrito == [("INSERT", 11)]  # antes, una por actividad


def test_en_un_lote_crea_sus_4_de_una_vez(client, m):
    client.force_login(m.residente)

    dicho, escrito = _guardar(
        client, m, _envio(m, (1,), 1, cimbra=75, malla=50, concreto=25, muro_n2=100)
    )

    assert dicho == [
        "Programa guardado para la semana del 26/10/2026: 4 actividades de 4 partidas."
    ]
    assert ActividadProgramada.objects.filter(lote=m.lote(1)).count() == 4
    assert not ActividadProgramada.objects.exclude(lote=m.lote(1)).exists()
    assert escrito == [("INSERT", 4)]


def test_cada_creada_la_capturo_el_residente_y_es_del_presupuesto_de_su_partida(client, m):
    client.force_login(m.residente)

    _guardar(client, m, _envio(m, (1, 2, 3), 1, cimbra=75, malla=50, concreto=25, muro_n2=100))

    guardadas = ActividadProgramada.objects.select_related("partida")
    assert sorted(a.partida_id for a in guardadas) == sorted(p.pk for p in _las_11(m))
    assert {(a.capturada_por, a.presupuesto_id) for a in guardadas} == {
        (m.residente, m.presupuesto.pk)
    }
    assert all(a.presupuesto_id == a.partida.presupuesto_id for a in guardadas)


def _las_11_a_25_el_lunes(time_machine, m) -> None:
    """El residente programó el lunes 19/10 a las 10:00 las 11 a 25 % la semana del 26/10."""
    _a_las(time_machine, 2026, 10, 19, 10, 0)
    actividades.guardar(m.residente, m.obra, [Cambio(p, p.lote, semana(1), 25) for p in _las_11(m)])


def _control_el_martes_a_las_23_50(client, time_machine, m):
    """Control de obra, el martes 20/10 a las 23:50 en México (en UTC ya es el 21), pone cimbra a
    75, malla a 50 y MURO N2 a 100, con el concreto en «—», en los tres lotes."""
    _a_las(time_machine, 2026, 10, 20, 23, 50)
    client.force_login(m.control)
    return _guardar(client, m, _envio(m, (1, 2, 3), 1, cimbra=75, malla=50, muro_n2=100))


def test_lo_que_cambia_se_escribe_una_vez_por_paso(client, time_machine, m):
    _las_11_a_25_el_lunes(time_machine, m)

    dicho, escrito = _control_el_martes_a_las_23_50(client, time_machine, m)

    assert dicho == [
        "Programa guardado para la semana del 26/10/2026: 8 actividades de 3 partidas.",
        MALLA_NO_ESTA,
    ]
    # Una por paso: la malla a 50 (2), la cimbra a 75 (3) y el MURO N2 a 100 (3); ninguna crea.
    assert sorted(escrito) == [("UPDATE", 2), ("UPDATE", 3), ("UPDATE", 3)]
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 75}, {1: 75}, {1: 75}]
    assert [programado(m.malla(n)) for n in (1, 2)] == [{1: 50}, {1: 50}]
    assert [programado(m.muro_n2(n)) for n in (1, 2, 3)] == [{1: 100}, {1: 100}, {1: 100}]


def test_lo_que_cambia_dice_quien_y_cuando_de_ese_guardado_y_lo_demas_sigue_como_estaba(
    client, time_machine, m
):
    _las_11_a_25_el_lunes(time_machine, m)

    _control_el_martes_a_las_23_50(client, time_machine, m)

    cambiadas = [p for p in _las_11(m) if p.pk not in {m.concreto(n).pk for n in (1, 2, 3)}]
    assert len(cambiadas) == 8
    assert {_quien_y_cuando(p)[1:] for p in cambiadas} == {("control", "20/10/2026 23:50")}
    assert [_quien_y_cuando(m.concreto(n)) for n in (1, 2, 3)] == [
        (25, "residente", "19/10/2026 10:00")
    ] * 3


def test_crea_lo_nuevo_de_una_vez_y_cambia_lo_que_habia_en_otra(client, m):
    for n in (1, 2, 3):
        programar(m.residente, m.obra, m.cimbra(n), 1, 25)
    client.force_login(m.residente)

    dicho, escrito = _guardar(client, m, _envio(m, (1, 2, 3), 1, cimbra=75, malla=50))

    assert dicho == [
        "Programa guardado para la semana del 26/10/2026: 5 actividades de 2 partidas.",
        MALLA_NO_ESTA,
    ]
    assert sorted(escrito) == [("INSERT", 2), ("UPDATE", 3)]
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 75}, {1: 75}, {1: 75}]
    assert [programado(m.malla(n)) for n in (1, 2)] == [{1: 50}, {1: 50}]


def test_lo_que_ya_estaba_asi_no_se_escribe(client, m):
    for n in (1, 2, 3):
        programar(m.residente, m.obra, m.cimbra(n), 1, 25)
    client.force_login(m.residente)

    dicho, escrito = _guardar(client, m, _envio(m, (1, 2, 3), 1, cimbra=25))

    assert dicho == ["Ya estaba así en esos lotes: no cambió nada."]
    assert escrito == []
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 25}, {1: 25}, {1: 25}]


def test_lo_que_no_se_puede_en_un_lote_no_se_escribe_y_lo_demas_va_de_una_vez(
    client, m, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria, m.residente, m.obra, [m.cimbra(2)], 100, maistro=el_maistro(m.obra)
    )
    client.force_login(m.residente)

    dicho, escrito = _guardar(client, m, _envio(m, (1, 2, 3), 1, cimbra=75))

    assert dicho == [
        "Programa guardado para la semana del 26/10/2026: 2 actividades de 1 partida.",
        "«MURO N1 › Cimbra de muro»: no se programó en 1 de 3 lotes. Ya está al 100 %: Entrega "
        "de Edificio 2.",
    ]
    assert escrito == [("INSERT", 2)]
    assert not ActividadProgramada.objects.filter(lote=m.lote(2)).exists()
    assert [programado(m.cimbra(n)) for n in (1, 3)] == [{1: 75}, {1: 75}]


# ───────────── Lo que falta o no se acepta ─────────────

FALTA = "Marca al menos un lote, elige la semana y ponle paso a una partida."


def _elegidos(html: str, campo: str) -> list[str]:
    return re.findall(rf'name="{campo}" value="([^"]*)" checked>', html)


def test_sin_lote_no_guarda_y_vuelve_con_la_semana_y_los_pasos(client, m):
    client.force_login(m.residente)

    html = client.post(m.url, _envio(m, (), 1, cimbra=50)).text

    assert texto(elemento(html, "[data-error]")) == FALTA
    assert not ActividadProgramada.objects.exists()
    assert _elegidos(elemento(html, "[data-semanas]"), "semana") == [semana(1).isoformat()]
    cimbra = elemento(html, f"[data-partida={m.clave(m.cimbra(1))}]")
    assert _elegidos(cimbra, f"paso-{m.clave(m.cimbra(1))}") == ["50"]


def test_sin_semana_no_guarda_y_vuelve_con_los_lotes_y_los_pasos(client, m):
    client.force_login(m.residente)

    html = client.post(m.url, _envio(m, (1, 3), None, cimbra=50)).text

    assert texto(elemento(html, "[data-error]")) == FALTA
    assert not ActividadProgramada.objects.exists()
    assert _elegidos(elemento(html, "[data-lotes]"), "lote") == [
        str(m.lote(1).pk),
        str(m.lote(3).pk),
    ]
    assert _elegidos(elemento(html, "[data-semanas]"), "semana") == []
    cimbra = elemento(html, f"[data-partida={m.clave(m.cimbra(1))}]")
    assert _elegidos(cimbra, f"paso-{m.clave(m.cimbra(1))}") == ["50"]


def test_con_todas_sin_cambio_no_guarda(client, m):
    client.force_login(m.residente)

    html = client.post(m.url, _envio(m, (1,), 1)).text
    control = client.post(m.url, _envio(m, (1,), 1, concreto=50))

    assert texto(elemento(html, "[data-error]")) == FALTA
    # Control: con un lote, la semana y una partida a 50, guarda una actividad.
    assert control.status_code == 302
    assert list(ActividadProgramada.objects.values_list("partida", "paso")) == [
        (m.concreto(1).pk, 50)
    ]


def test_un_paso_fuera_de_los_pasos_no_guarda_nada_tampoco_lo_demas(client, m):
    client.force_login(m.residente)

    html = client.post(m.url, _envio(m, (1,), 1, cimbra=30, muro_n2=100)).text

    assert texto(elemento(html, "[data-error]")) == "El programa va por pasos: 25, 50, 75 o 100 %."
    assert not ActividadProgramada.objects.exists()


@pytest.mark.parametrize(
    "solo_la_cimbra", [False, True], ids=["con las cuatro, tres vacías", "solo la cimbra"]
)
def test_sin_javascript_las_de_sin_cambio_con_su_campo_vacio_guardan_lo_mismo(
    client, m, solo_la_cimbra
):
    """Sin JavaScript viaja el campo de cada partida, vacío en las de «—»; con él, solo el de
    las que tienen paso (ticket #630). El servidor lee igual las dos cosas."""
    client.force_login(m.residente)
    datos = _envio(m, (1, 2), 1, cimbra=50)
    if solo_la_cimbra:
        datos = {k: v for k, v in datos.items() if not k.startswith("paso-") or v}
    assert len([k for k in datos if k.startswith("paso-")]) == (1 if solo_la_cimbra else 4)

    respuesta = client.post(m.url, datos)

    assert respuesta.status_code == 302
    assert [programado(m.cimbra(n)) for n in (1, 2, 3)] == [{1: 50}, {1: 50}, {}]
    assert ActividadProgramada.objects.count() == 2


def _oculto(html: str) -> bool:
    """¿La etiqueta de apertura del elemento trae `hidden`?"""
    return re.search(r"\shidden[\s>]", html.split(">", 1)[0] + ">") is not None


def test_el_filtro_el_control_del_agrupador_los_botones_de_marcar_y_la_cuenta_llegan_ocultos(
    client, m
):
    """Mejora progresiva (ticket #630): lo que solo existe con JavaScript llega oculto, y el
    script lo muestra (`test_varias_partidas_con_javascript.py`). Por manzana, para que haya
    botones de grupo."""
    client.force_login(m.residente)

    html = client.get(m.url, {"agrupar": "manzana"}).text

    lotes = elemento(html, "[data-lotes]")
    solo_con_javascript = [
        elemento(_partidas(html), "[data-filtro]"),
        elemento(_partidas(html), "[data-poner]"),
        elemento(lotes, "[data-marcar-todos]"),
        *elementos(lotes, "[data-marcar-grupo]"),
        elemento(html, "[data-lo-que-se-programa]"),
    ]
    assert len(solo_con_javascript) == 6
    assert all(_oculto(e) for e in solo_con_javascript)
    # Control: lo que existe sin JavaScript llega a la vista.
    assert not _oculto(elemento(_partidas(html), f"[data-partida={m.clave(m.cimbra(1))}]"))
    assert not _oculto(elemento(html, "[data-semanas]"))


def test_un_lote_de_otro_presupuesto_se_ignora(client, m):
    otra = arboleda(obra="Otra obra", sufijo="-2")
    ajeno = vigente.lotes(otra.presupuesto)[0]
    client.force_login(m.residente)
    datos = _envio(m, (1,), 1, cimbra=50)

    respuesta = client.post(m.url, {**datos, "lote": [ajeno.pk, m.lote(1).pk]})

    assert respuesta.status_code == 302
    assert not ActividadProgramada.objects.filter(lote=ajeno).exists()
    assert programado(m.cimbra(1)) == {1: 50}


def test_el_paso_de_una_partida_de_otro_presupuesto_se_ignora(client, m):
    otra = arboleda(obra="Otra obra", sufijo="-2")
    ajena = vigente.posiciones(otra.presupuesto)[0]
    client.force_login(m.residente)
    solo_la_ajena = {
        "lote": [m.lote(1).pk],
        "semana": semana(1).isoformat(),
        f"paso-{ajena.clave}": "50",
    }

    html = client.post(m.url, solo_la_ajena).text
    con_la_cimbra = client.post(m.url, {**solo_la_ajena, f"paso-{m.clave(m.cimbra(1))}": "75"})

    # La ajena no es una partida con paso: falta ponérselo a una de las de aquí.
    assert texto(elemento(html, "[data-error]")) == FALTA
    # Control: con la cimbra, guarda la cimbra y nada de la ajena.
    assert con_la_cimbra.status_code == 302
    assert list(ActividadProgramada.objects.values_list("partida", "paso")) == [
        (m.cimbra(1).pk, 75)
    ]
