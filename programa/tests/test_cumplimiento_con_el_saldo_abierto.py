"""Con el saldo inicial de avance abierto, el cumplimiento de una semana espera al cierre (spec
#792, E7): ninguna semana tiene cifra ni se sugiere lo no cumplido. Al cerrarse se calcula con las
capturas del saldo, que llevan la fecha de corte, y desde entonces queda fijo.

El caso base: Arboleda (`compras.tests.utiles.arboleda`) como obra en curso, con fecha de corte
el lunes 02/11/2026. Para la semana del 02/11 al 08/11 el residente programó cinco actividades:
Muros del Edificio 1 a 25 %, Cimentación del Edificio 1 a 50 %, Muros del Edificio 2 a 75 %,
Cimentación del Edificio 2 a 100 % y Muros del Edificio 3 a 100 %. Control de obra abrió el saldo
el miércoles 28/10/2026 y guardó esas cinco partidas en 75 %; lo cierra el martes 10/11/2026. Se
mira el lunes 09/11 (abierto) y el martes 10/11 (cerrado): la semana en curso es la del 09/11 y la
pasada, la del 02/11. Otra obra sin saldo, con las mismas cinco actividades y sin capturas, sirve
de control."""

import datetime
import re
from dataclasses import dataclass

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import capturas, saldo_inicial
from avance.models import SaldoInicialDeAvance
from avance.tests.utiles import el_maistro
from compras.tests.utiles import Arboleda, arboleda
from presupuesto import ficha_del_lote
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico
from programa import actividades, cumplimiento, reglas, semanas, sugerencia
from programa.models import ActividadProgramada, SugerenciaDescartada
from programa.reglas import Cambio, Marca
from tests.a_la_hora import a_las
from tests.consultas import anotar_consultas, lecturas_de
from tests.elementos import elegida, elemento, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

AVISO = "Su cumplimiento se conoce cuando control de obra cierre el saldo inicial de avance."
# Lo que dice, en lugar de su «N de M», el renglón de un presupuesto o de un lote que espera.
ESPERA = "se conoce al cierre del saldo"
NINGUNA_CUENTA = "ninguna cuenta: retiradas o pendientes"
FECHA_DE_CORTE = datetime.date(2026, 11, 2)
DEL_26 = datetime.date(2026, 10, 26)
DEL_2 = FECHA_DE_CORTE
DEL_9 = datetime.date(2026, 11, 9)
DEL_16 = datetime.date(2026, 11, 16)
MARTES_20 = datetime.date(2026, 10, 20)
MIERCOLES_28 = datetime.date(2026, 10, 28)
LUNES_9 = DEL_9
MARTES_10 = datetime.date(2026, 11, 10)
MIERCOLES_11 = datetime.date(2026, 11, 11)


def _cinco(g: Arboleda) -> list[tuple]:
    """Las cinco actividades de la semana del 02/11, con su paso esperado."""
    return [
        (g.muros(1), 25),
        (g.cimentacion(1), 50),
        (g.muros(2), 75),
        (g.cimentacion(2), 100),
        (g.muros(3), 100),
    ]


def _programar(g: Arboleda, semana: datetime.date, pasos: list[tuple]) -> None:
    actividades.guardar(
        g.residente,
        g.obra,
        [Cambio(partida, partida.lote, semana, paso) for partida, paso in pasos],
    )


@dataclass
class Caso:
    g: Arboleda
    control: object
    otra: Arboleda  # otra obra del mismo caso, sin saldo y sin capturas


def _armar(time_machine, *, con_la_del_26: bool = False) -> Caso:
    """El caso base, el miércoles 28/10 con el saldo ya abierto y guardado. Con `con_la_del_26`,
    Muros del Edificio 3 y Cimentación del Edificio 2 también a 50 % en la semana del 26/10."""
    a_las(time_machine, MARTES_20)  # las del 26/10 y del 02/11 aún son editables
    g = arboleda()
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    for obra in (g, otra):
        obra.obra.fecha_de_corte = FECHA_DE_CORTE
        obra.obra.save(update_fields=["fecha_de_corte"])
        if con_la_del_26 and obra is g:
            _programar(g, DEL_26, [(g.muros(3), 50), (g.cimentacion(2), 50)])
        _programar(obra, DEL_2, _cinco(obra))
    a_las(time_machine, MIERCOLES_28)
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    for partida, _ in _cinco(g):
        saldo_inicial.guardar(g.presupuesto, partida.lote, {partida: 75})
    return Caso(g, control, otra)


@pytest.fixture
def caso(time_machine) -> Caso:
    return _armar(time_machine)


def _abierto(caso: Caso, time_machine) -> None:
    """El lunes 09/11, con el saldo aún abierto."""
    a_las(time_machine, LUNES_9)


def _cerrado(caso: Caso, time_machine) -> None:
    """Control de obra cierra el saldo el martes 10/11 y ese día sigue."""
    a_las(time_machine, MARTES_10)
    saldo_inicial.cerrar(caso.control, caso.g.obra)


def _get(client, quien, url: str) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.text


def _de_la_obra(g: Arboleda, semana: datetime.date = DEL_2) -> str:
    return f"{reverse('programa:cumplimiento', args=[g.obra.pk])}?semana={semana.isoformat()}"


def _del_presupuesto(g: Arboleda, **consulta) -> str:
    url = reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk])
    consulta = {"semana": DEL_2.isoformat(), **consulta}
    return url + "?" + "&".join(f"{k}={v}" for k, v in consulta.items())


def _del_lote(g: Arboleda, edificio: int) -> str:
    lote = g.muros(edificio).lote
    url = reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, lote.pk])
    return f"{url}?semana={DEL_2.isoformat()}"


def _hoja(g: Arboleda, edificio: int) -> str:
    return reverse("programa:lote", args=[g.presupuesto.pk, g.muros(edificio).lote_id])


def _sugerencia(g: Arboleda, edificio: int) -> str:
    return reverse(
        "programa:sugerencia_del_lote", args=[g.presupuesto.pk, g.muros(edificio).lote_id]
    )


def _sin_cifra(html: str) -> bool:
    """Ni «N de M» ni porcentaje."""
    return not re.search(r"\d+ de \d+", texto(html)) and "%" not in html


# Mientras el saldo esté abierto, Cumplimiento semanal no da cifra.


def test_abierto_la_obra_dice_el_aviso_en_lugar_de_su_cifra(client, caso, time_machine):
    _abierto(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _de_la_obra(g))

    resumen = elemento(html, "[data-cifra-de=vivienda]")
    assert AVISO in texto(resumen)
    assert "0 %" not in resumen and "0 de 5" not in resumen
    assert "<meter" not in resumen and "cumplida" not in resumen
    renglon = elemento(html, f"[data-presupuesto={g.presupuesto.pk}]")
    assert "Arboleda sintético" in renglon  # control: es su renglón
    assert _sin_cifra(renglon)
    assert ESPERA in texto(renglon)
    assert "sin actividades" not in renglon  # las tiene: esperan
    assert elegida(elemento(html, "#semana")) == "2026-11-02"


def test_abierto_el_presupuesto_dice_el_aviso_y_sus_lotes_y_grupos_no_dan_cifra(
    client, caso, time_machine
):
    g = caso.g
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera etapa")
    segunda = ficha_del_lote.nueva_etapa(g.obra, "Segunda etapa")
    for edificio, etapa in [(1, primera), (2, segunda), (3, segunda)]:
        ficha_del_lote.cambiar(g.muros(edificio).lote, manzana=None, etapa=etapa)
    _abierto(caso, time_machine)

    plana = _get(client, g.residente, _del_presupuesto(g, agrupar="ninguno"))
    por_etapa = _get(client, g.residente, _del_presupuesto(g, agrupar="etapa"))

    assert AVISO in texto(elemento(plana, "[data-resumen-del-cumplimiento]"))
    for edificio in (1, 2, 3):
        renglon = elemento(plana, f"[data-lote={g.muros(edificio).lote_id}]")
        assert f"Entrega de Edificio {edificio}" in renglon  # control: es su renglón
        assert _sin_cifra(renglon), edificio
        assert ESPERA in texto(renglon), edificio
        assert "ninguna cuenta" not in renglon, edificio  # las suyas cuentan: esperan
    primera_etapa = elemento(por_etapa, '[data-grupo="Primera etapa"]')
    assert f'data-lote="{g.muros(1).lote_id}"' in primera_etapa  # control: es su grupo
    banda = elemento(primera_etapa, "[data-banda]")
    assert "Primera etapa" in banda
    assert "0 de 2" not in banda and _sin_cifra(banda)
    assert AVISO in texto(elemento(por_etapa, "[data-resumen-del-cumplimiento]"))


def test_abierto_el_lote_dice_el_paso_esperado_sin_el_alcanzado_ni_si_se_cumplio(
    client, caso, time_machine
):
    _abierto(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _del_lote(g, 2))

    assert AVISO in texto(elemento(html, "[data-resumen-del-cumplimiento]"))
    muros = elemento(html, f"[data-partida={g.muros(2).pk}]")
    cimentacion = elemento(html, f"[data-partida={g.cimentacion(2).pk}]")
    assert "Esperado 75 %" in texto(muros)
    assert "Esperado 100 %" in texto(cimentacion)
    for renglon in (muros, cimentacion):
        assert "alcanzado" not in texto(renglon)
        assert "Cumplida" not in renglon and "No cumplida" not in renglon


def test_abierto_la_semana_en_curso_dice_el_aviso_y_no_que_es_provisional(
    client, caso, time_machine
):
    g = caso.g
    _programar(g, DEL_9, [(g.muros(1), 100)])  # el 28/10, la del 09/11 aún es editable
    _abierto(caso, time_machine)

    html = _get(client, g.residente, _de_la_obra(g, DEL_9))

    assert elegida(elemento(html, "#semana")) == "2026-11-09"  # control: es la en curso
    assert AVISO in texto(elemento(html, "[data-cifra-de=vivienda]"))
    assert "provisional" not in html
    assert "La semana está en curso" not in html


def test_la_otra_obra_sin_saldo_da_su_cifra_como_hoy(client, caso, time_machine):
    _abierto(caso, time_machine)
    otra = caso.otra

    html = _get(client, otra.residente, _de_la_obra(otra))

    resumen = elemento(html, "[data-cifra-de=vivienda]")
    assert "0 %" in resumen and "0 de 5 actividades cumplidas" in texto(resumen)
    assert "<meter" in resumen
    assert AVISO not in html


def test_abierto_cada_actividad_espera_sin_alcanzado_y_no_suma(caso, time_machine):
    _abierto(caso, time_machine)
    g = caso.g

    del_lote = cumplimiento.del_lote(g.presupuesto, g.muros(2).lote, semanas.de(g.obra, DEL_2))

    assert [(e.partida, e.alcanzado, e.cumplida) for e in del_lote.actividades] == [
        (g.cimentacion(2), None, False),  # en el orden del presupuesto
        (g.muros(2), None, False),
    ]
    assert del_lote.cumplimiento == cumplimiento.Cumplimiento(0, 0, espera=True)
    assert del_lote.cumplimiento.porcentaje is None


def test_abierto_la_actividad_retirada_no_espera_y_su_lote_dice_que_ninguna_cuenta(
    client, caso, time_machine
):
    """Espera lo que cuenta. El Edificio 3 solo tenía programados sus Muros, que una versión
    nueva retira: su renglón no dice que se conoce al cierre, porque no hay nada que conocer."""
    g = caso.g
    muros_3 = g.muros(3)
    edificio_3 = muros_3.lote
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    _abierto(caso, time_machine)

    del_lote = cumplimiento.del_lote(g.presupuesto, edificio_3, semanas.de(g.obra, DEL_2))
    html = _get(client, g.residente, _del_presupuesto(g, agrupar="ninguno"))

    assert [(e.partida, e.marca, e.alcanzado) for e in del_lote.actividades] == [
        (muros_3, Marca.RETIRADA, None)
    ]
    assert del_lote.cumplimiento == cumplimiento.Cumplimiento()
    renglon = elemento(html, f"[data-lote={edificio_3.pk}]")
    assert NINGUNA_CUENTA in texto(renglon)
    assert ESPERA not in renglon
    # Control: en la misma pantalla, el Edificio 2 sí espera.
    assert ESPERA in texto(elemento(html, f"[data-lote={g.muros(2).lote_id}]"))


def test_abierto_el_lote_sin_actividades_que_cuenten_dice_el_aviso_y_no_0_de_0(
    client, caso, time_machine
):
    """Con el saldo abierto ninguna semana tiene cifra, tampoco la de un lote cuyas actividades
    no cuentan: su resumen dice el aviso, no «0 de 0» (revisión de #792, P12)."""
    g = caso.g
    muros_3 = g.muros(3)
    url = _del_lote(g, 3)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    _abierto(caso, time_machine)

    abierto = _get(client, g.residente, url)
    _cerrado(caso, time_machine)
    cerrado = _get(client, g.residente, url)

    resumen = elemento(abierto, "[data-resumen-del-cumplimiento]")
    assert AVISO in texto(resumen)
    assert "0 de 0" not in texto(resumen) and "<meter" not in resumen
    # Control: la actividad sí sale, marcada, y con el saldo cerrado el resumen da su cuenta.
    assert "No cuenta en el cumplimiento." in texto(
        elemento(abierto, f"[data-partida={muros_3.pk}]")
    )
    assert "0 de 0 actividades cumplidas" in texto(
        elemento(cerrado, "[data-resumen-del-cumplimiento]")
    )


# Mientras el saldo esté abierto, la hoja no sugiere lo no cumplido.


def test_abierto_la_hoja_no_sugiere_lo_no_cumplido(client, caso, time_machine):
    _abierto(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _hoja(g, 2))

    assert "No se cumplió en la semana del 02/11/2026" not in html
    assert "data-sugerencia" not in html
    # Control: es la hoja del lote.
    assert "Cimentación" in texto(elemento(html, f"#partida-{g.cimentacion(2).pk}"))


def test_abierto_aceptar_la_sugerencia_por_una_peticion_armada_no_programa_nada(
    client, caso, time_machine
):
    _abierto(caso, time_machine)
    g = caso.g
    antes = ActividadProgramada.objects.filter(obra=g.obra).count()
    client.force_login(g.residente)

    respuesta = client.post(_sugerencia(g, 2), {"sugerencia": "aceptar"}, follow=True)

    assert respuesta.redirect_chain == [(_hoja(g, 2), 302)]
    assert not ActividadProgramada.objects.filter(obra=g.obra, semana=DEL_16).exists()
    assert ActividadProgramada.objects.filter(obra=g.obra).count() == antes
    # Dice por qué, no «Ya no hay nada que sugerir» (revisión de #792, P17).
    assert mensajes(respuesta.text) == [reglas.SALDO_ABIERTO]


def test_abierto_descartar_la_sugerencia_por_una_peticion_armada_no_la_descarta(
    client, caso, time_machine
):
    """Al cierre, la hoja la sugiere (historia 13; revisión de #792, P15)."""
    _abierto(caso, time_machine)
    g = caso.g
    client.force_login(g.residente)

    respuesta = client.post(_sugerencia(g, 2), {"sugerencia": "descartar"}, follow=True)
    sugerencia.descartar(g.residente, g.presupuesto, g.muros(2).lote)  # sin pasar por la vista
    _cerrado(caso, time_machine)
    html = _get(client, g.residente, _hoja(g, 2))

    assert mensajes(respuesta.text) == [reglas.SALDO_ABIERTO]
    assert not SugerenciaDescartada.objects.filter(presupuesto=g.presupuesto).exists()
    assert "No se cumplió en la semana del 02/11/2026" in texto(elemento(html, "[data-sugerencia]"))


def test_la_hoja_de_la_otra_obra_sugiere_y_aceptarla_programa(client, caso, time_machine):
    _abierto(caso, time_machine)
    otra = caso.otra

    html = _get(client, otra.residente, _hoja(otra, 2))
    client.post(_sugerencia(otra, 2), {"sugerencia": "aceptar"})

    sugerencia = elemento(html, "[data-sugerencia]")
    assert "No se cumplió en la semana del 02/11/2026" in texto(sugerencia)
    programadas = ActividadProgramada.objects.filter(obra=otra.obra, semana=DEL_16)
    assert sorted((a.partida_id, a.paso) for a in programadas) == sorted(
        [(otra.muros(2).pk, 75), (otra.cimentacion(2).pk, 100)]
    )


# Al cerrarse el saldo, se calcula con sus capturas y queda fijo.


def test_cerrado_la_obra_da_su_cifra_con_las_capturas_del_saldo(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _de_la_obra(g))

    resumen = elemento(html, "[data-cifra-de=vivienda]")
    assert "60 %" in resumen
    assert "3 de 5 actividades cumplidas" in texto(resumen)
    assert AVISO not in html
    renglon = elemento(html, f"[data-presupuesto={g.presupuesto.pk}]")
    assert ">3 de 5<" in renglon and "60 %" in renglon


def test_cerrado_el_presupuesto_da_la_cifra_de_cada_lote(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _del_presupuesto(g, agrupar="ninguno"))

    for edificio, cuenta, porcentaje in [
        (1, "2 de 2", "100 %"),
        (2, "1 de 2", "50 %"),
        (3, "0 de 1", "0 %"),
    ]:
        renglon = elemento(html, f"[data-lote={g.muros(edificio).lote_id}]")
        assert f">{cuenta}<" in renglon, edificio
        assert f">{porcentaje}<" in renglon, edificio
    assert AVISO not in html


def test_cerrado_el_lote_dice_el_alcanzado_y_si_se_cumplio(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g

    html = _get(client, g.residente, _del_lote(g, 2))

    muros = elemento(html, f"[data-partida={g.muros(2).pk}]")
    cimentacion = elemento(html, f"[data-partida={g.cimentacion(2).pk}]")
    assert ">Cumplida<" in muros
    assert "Esperado 100 % · alcanzado 75 %" in texto(cimentacion)
    assert ">No cumplida<" in cimentacion


def test_cerrado_la_hoja_sugiere_lo_no_cumplido(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g

    edificio_2 = _get(client, g.residente, _hoja(g, 2))
    edificio_1 = _get(client, g.residente, _hoja(g, 1))

    sugerencia = elemento(edificio_2, "[data-sugerencia]")
    assert "No se cumplió en la semana del 02/11/2026" in texto(sugerencia)
    (sugerida,) = re.findall(r"<li>.*?</li>", sugerencia, re.S)
    assert "Cimentación" in sugerida
    assert "Alcanzó 75 % al 08/11" in texto(sugerida)
    assert "100 %" in texto(sugerida)
    assert "data-sugerencia" not in edificio_1
    # Control: es la hoja del lote.
    assert "Cimentación" in texto(elemento(edificio_1, f"#partida-{g.cimentacion(1).pk}"))


def test_cerrado_una_captura_posterior_no_cambia_la_semana(
    client, caso, time_machine, archivos_en_memoria
):
    _cerrado(caso, time_machine)
    g = caso.g
    muros = g.muros(3)
    a_las(time_machine, MIERCOLES_11)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 100, maistro=el_maistro(g.obra)
    )

    html = _get(client, g.residente, _de_la_obra(g))

    assert capturas.pasos([(muros, muros.lote_id)], al=MIERCOLES_11) == {
        (muros.pk, muros.lote_id): 100
    }  # control: la captura entró
    assert "3 de 5 actividades cumplidas" in texto(elemento(html, "[data-cifra-de=vivienda]"))


def test_cerrado_el_domingo_08_11_a_las_23_30_la_semana_del_02_11_sigue_en_curso(
    client, caso, time_machine
):
    """Cerca de medianoche: el domingo 08/11 a las 23:30 de la obra ya es lunes 09/11 en UTC. La
    semana del 02/11 sigue en curso: con el saldo cerrado a esa hora, su cumplimiento es
    provisional y ya cuenta las capturas del saldo (revisión de #792, S4)."""
    a_las(time_machine, datetime.date(2026, 11, 8), 23, 30)
    saldo_inicial.cerrar(caso.control, caso.g.obra)
    g = caso.g

    html = _get(client, g.residente, _de_la_obra(g))

    assert elegida(elemento(html, "#semana")) == "2026-11-02"
    assert "La semana está en curso" in texto(elemento(html, "[data-estado-de-la-semana]"))
    assert "3 de 5 actividades cumplidas" in texto(elemento(html, "[data-cifra-de=vivienda]"))


def test_la_semana_que_termino_antes_de_la_fecha_de_corte_espera_y_al_cierre_queda_en_0(
    client, time_machine
):
    caso = _armar(time_machine, con_la_del_26=True)
    g = caso.g

    _abierto(caso, time_machine)
    abierto = _get(client, g.residente, _de_la_obra(g, DEL_26))
    _cerrado(caso, time_machine)
    cerrado = _get(client, g.residente, _de_la_obra(g, DEL_26))

    assert elegida(elemento(abierto, "#semana")) == "2026-10-26"  # control: es la del 26/10
    assert AVISO in texto(elemento(abierto, "[data-cifra-de=vivienda]"))
    resumen = elemento(cerrado, "[data-cifra-de=vivienda]")
    assert "0 %" in resumen
    assert "0 de 2 actividades cumplidas" in texto(resumen)


# El estado del saldo se lee una vez por pantalla.


@pytest.mark.parametrize("abierto", [True, False])
def test_cada_pantalla_lee_el_saldo_una_vez(client, caso, time_machine, abierto):
    if abierto:
        _abierto(caso, time_machine)
    else:
        _cerrado(caso, time_machine)
    g = caso.g
    client.force_login(g.residente)

    for url in [_de_la_obra(g), _del_presupuesto(g), _del_lote(g, 2), _hoja(g, 2)]:
        with anotar_consultas() as consultas:
            html = client.get(url).text
        assert lecturas_de(consultas, SaldoInicialDeAvance) == 1, url
        assert (AVISO in html) == (abierto and url != _hoja(g, 2)), url
