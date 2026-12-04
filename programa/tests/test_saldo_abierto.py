"""Con el saldo inicial de avance abierto, el programa semanal lo avisa y la requisición propuesta
espera su cierre (spec #792, E6): el avance se lee en 0 hasta que control de obra lo cierre.

El caso base: Arboleda (`compras.tests.utiles.arboleda`) como obra en curso, con fecha de corte
el lunes 02/11/2026. Hoy es el martes 03/11/2026: la semana en curso es la del 02/11 y las
editables, las del 09/11 a la del 30/11. Muros del Edificio 1 está programada a 100 % el 09/11.
Control de obra abrió el saldo inicial y guardó Muros del Edificio 1 en 75 %; lo cierra el martes
10/11/2026. Por lote, Muros pide 4 bultos de cemento. Otra obra del mismo residente, sin saldo,
sirve de control."""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import saldo_inicial
from avance.models import SaldoInicialDeAvance
from compras import requisiciones
from compras.models import EstadoDeRequisicion, RenglonDeRequisicion, Requisicion
from compras.tests.utiles import Arboleda, arboleda
from obras.tests.utiles import asignar
from presupuesto import vigente
from programa import actividades, propuestas, semanas
from programa.models import ActividadProgramada
from programa.reglas import Cambio
from tests.a_la_hora import a_las
from tests.consultas import (
    Conteo,
    alrededor_del_candado,
    anotar_consultas,
    contar,
    lecturas_de,
    partidas_leidas,
)
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

AVISO = (
    "Control de obra está capturando el saldo inicial de avance: el avance se lee en 0 hasta "
    "que lo cierre."
)
MARTES_3 = datetime.date(2026, 11, 3)
FECHA_DE_CORTE = datetime.date(2026, 11, 2)
JUEVES_5 = datetime.date(2026, 11, 5)
MARTES_10 = datetime.date(2026, 11, 10)
DEL_9 = datetime.date(2026, 11, 9)
DEL_16 = datetime.date(2026, 11, 16)


def _programar(g: Arboleda, partida, semana: datetime.date, paso: int):
    actividades.guardar(g.residente, g.obra, [Cambio(partida, partida.lote, semana, paso)])


@dataclass
class Caso:
    g: Arboleda
    control: object
    otra: Arboleda  # otra obra del mismo residente, sin saldo


def _obra_en_curso(g: Arboleda) -> None:
    g.obra.fecha_de_corte = FECHA_DE_CORTE
    g.obra.save(update_fields=["fecha_de_corte"])
    _programar(g, g.muros(1), DEL_9, 100)


def _abrir_el_saldo(caso: Caso) -> None:
    saldo_inicial.abrir(caso.control, caso.g.obra)
    saldo_inicial.guardar(caso.g.presupuesto, caso.g.muros(1).lote, {caso.g.muros(1): 75})


@pytest.fixture
def sin_abrir(time_machine) -> Caso:
    """El caso base el martes 03/11, aún sin abrir el saldo."""
    a_las(time_machine, MARTES_3)
    g = arboleda()
    _obra_en_curso(g)
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    asignar(g.residente, "residente", otra.obra)
    otra.residente = g.residente
    _obra_en_curso(otra)
    return Caso(g, get_user_model().objects.get(username="control"), otra)


@pytest.fixture
def con_propuesta(sin_abrir) -> Requisicion:
    """La propuesta de la del 09/11, generada el 03/11 antes de abrir el saldo (pide 4 bultos de
    cemento por Muros del Edificio 1); después control de obra abre el saldo y guarda Muros en
    75 %."""
    g = sin_abrir.g
    propuesta = propuestas.generar(g.obra, semanas.de(g.obra, DEL_9))
    _abrir_el_saldo(sin_abrir)
    return propuesta


@pytest.fixture
def caso(sin_abrir) -> Caso:
    """El caso base: el saldo de Arboleda abierto, con Muros del Edificio 1 en 75 %."""
    _abrir_el_saldo(sin_abrir)
    return sin_abrir


def _cerrado(caso: Caso, time_machine) -> None:
    """Control de obra cierra el saldo el martes 10/11 y ese día sigue."""
    a_las(time_machine, MARTES_10)
    saldo_inicial.cerrar(caso.control, caso.g.obra)


def _get(client, quien, url: str) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _hoja(client, g: Arboleda, edificio: int = 1) -> str:
    lote = g.muros(edificio).lote
    return _get(client, g.residente, reverse("programa:lote", args=[g.presupuesto.pk, lote.pk]))


def _opciones(renglon: str, partida, semana: datetime.date) -> list[int]:
    campo = f"paso-{partida.pk}-{semana.isoformat()}"
    return [int(v) for v in re.findall(rf'name="{campo}" value="(\d+)"', renglon)]


# La hoja del lote.


def test_con_el_saldo_abierto_la_hoja_lo_avisa_y_funciona_como_hoy(client, caso):
    html = _hoja(client, caso.g)

    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    muros = elemento(html, f"#partida-{caso.g.muros(1).pk}")
    assert "real 0 %" in texto(muros)
    assert _opciones(muros, caso.g.muros(1), DEL_16) == [25, 50, 75, 100]


# «Programar en varios lotes».


def _en_masa(g: Arboleda) -> str:
    return reverse("programa:en_masa", args=[g.presupuesto.pk])


def test_con_el_saldo_abierto_programar_en_varios_lotes_lo_avisa_y_guarda(client, caso):
    g = caso.g
    lotes = list(vigente.lotes(g.presupuesto))
    assert len(lotes) == 3

    html = _get(client, g.residente, _en_masa(g))
    respuesta = client.post(
        _en_masa(g),
        {
            "semana": DEL_16.isoformat(),
            "lote": [lote.pk for lote in lotes],
            f"paso-{vigente.posicion(g.cimentacion(1)).clave}": "50",
        },
        follow=True,
    )

    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    assert mensajes(respuesta.text) == [
        "Programa guardado para la semana del 16/11/2026: 3 actividades de 1 partida."
    ]
    guardadas = ActividadProgramada.objects.filter(obra=g.obra, semana=DEL_16)
    assert sorted((a.partida_id, a.paso) for a in guardadas) == sorted(
        (g.cimentacion(n).pk, 50) for n in (1, 2, 3)
    )


# Programa de suministros.


def _suministros(g: Arboleda, semana: datetime.date = DEL_9) -> str:
    url = reverse("programa:suministros", args=[g.obra.pk])
    return f"{url}?semana={semana.isoformat()}"


def _cemento_de_muros(html: str, g: Arboleda) -> str:
    """Lo que pide Muros del Edificio 1 de cemento, en su lote."""
    fila = elemento(html, f"[data-insumo='{g.insumo('MAT-CEM').pk}']")
    del_lote = elemento(fila, f"[data-lote='{g.muros(1).lote_id}']")
    return texto(elemento(del_lote, "[data-cantidad-del-lote]"))


def test_con_el_saldo_abierto_suministros_lo_avisa_y_pide_desde_0(client, caso):
    html = _get(client, caso.g.residente, _suministros(caso.g))

    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    assert _cemento_de_muros(html, caso.g) == "4 bulto"


# Los controles: la otra obra y el saldo cerrado.


def test_la_hoja_de_la_otra_obra_no_lo_avisa(client, caso):
    html = _hoja(client, caso.otra)

    assert "data-saldo-abierto" not in html
    assert AVISO not in html
    assert "real 0 %" in texto(elemento(html, f"#partida-{caso.otra.muros(1).pk}"))  # sí la pinta


def test_cerrado_el_saldo_ninguna_lo_avisa_y_se_lee_el_avance_del_saldo(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g

    hoja = _hoja(client, g)
    en_masa = _get(client, g.residente, _en_masa(g))
    suministros = _get(client, g.residente, _suministros(g))

    for html in (hoja, en_masa, suministros):
        assert "data-saldo-abierto" not in html
        assert AVISO not in html
    assert "real 75 %" in texto(elemento(hoja, f"#partida-{g.muros(1).pk}"))
    assert _cemento_de_muros(suministros, g) == "1 bulto"
    # Control: la pantalla sí salió.
    assert "varias partidas, cada una a su paso" in texto(elemento(en_masa, "[data-subtitulo]"))


# La requisición propuesta no se genera.


def _generar(client, g: Arboleda, semana: datetime.date = DEL_9, **datos):
    client.force_login(g.residente)
    datos = {"semana": semana.isoformat(), **datos}
    url = reverse("programa:generar_propuesta", args=[g.obra.pk])
    return client.post(url, datos, follow=True)


def _propuestas(g: Arboleda):
    return Requisicion.objects.filter(obra=g.obra, estado=EstadoDeRequisicion.PROPUESTA)


def test_con_el_saldo_abierto_suministros_no_ofrece_generar_la_propuesta(client, caso):
    html = _get(client, caso.g.residente, _suministros(caso.g))

    assert "Generar requisición propuesta" not in html
    assert reverse("programa:generar_propuesta", args=[caso.g.obra.pk]) not in html
    assert "data-cabecera-acciones" not in html  # sin propuesta ni qué generar, sin caja vacía
    # Control: quien la genera ve la pantalla con lo que pide y el aviso.
    assert _cemento_de_muros(html, caso.g) == "4 bulto"
    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO


def test_con_el_saldo_abierto_la_peticion_de_generarla_se_rechaza_con_el_aviso(client, caso):
    respuesta = _generar(client, caso.g)

    assert not _propuestas(caso.g).exists()
    assert mensajes(respuesta.text) == [AVISO]
    assert respuesta.redirect_chain == [(_suministros(caso.g), 302)]


def _cemento(propuesta: Requisicion, g: Arboleda) -> RenglonDeRequisicion:
    return propuesta.renglones.get(insumo__clave="MAT-CEM", partida=g.muros(1))


def test_con_una_propuesta_generada_antes_no_se_genera_de_nuevo(client, sin_abrir, con_propuesta):
    g = sin_abrir.g
    cemento = _cemento(con_propuesta, g)
    requisiciones.editar_cantidades(g.residente, con_propuesta, cemento.insumo, {cemento.pk: D(3)})
    html = _get(client, g.residente, _suministros(g))
    assert "Ver la requisición propuesta" in texto(elemento(html, "[data-ver-propuesta]"))
    assert "Generarla de nuevo" not in html

    respuesta = _generar(client, g, reemplazar="1")

    assert mensajes(respuesta.text) == [AVISO]
    assert list(_propuestas(g)) == [con_propuesta]  # la de antes, con sus ediciones
    cemento.refresh_from_db()
    assert (cemento.cantidad, cemento.cantidad_propuesta) == (3, 4)


def test_con_una_propuesta_generada_antes_pedirla_sin_reemplazar_tambien_se_rechaza(
    client, sin_abrir, con_propuesta
):
    g = sin_abrir.g

    respuesta = _generar(client, g)

    assert mensajes(respuesta.text) == [AVISO]
    assert respuesta.redirect_chain == [(_suministros(g), 302)]
    assert "Ya hay una requisición propuesta" not in respuesta.text
    assert "Descartarla y generar otra" not in respuesta.text
    assert list(_propuestas(g)) == [con_propuesta]


def test_cerrado_el_saldo_se_genera_y_pide_lo_que_falta(client, caso, time_machine):
    _cerrado(caso, time_machine)
    g = caso.g
    suministros = _get(client, g.residente, _suministros(g))
    assert "Generar requisición propuesta" in texto(
        elemento(suministros, "[data-generar-propuesta]")
    )

    _generar(client, g)

    (propuesta,) = _propuestas(g)
    assert _cemento(propuesta, g).cantidad_propuesta == 1


def test_en_la_otra_obra_el_mismo_dia_se_genera(client, caso):
    otra = caso.otra
    suministros = _get(client, otra.residente, _suministros(otra))
    assert "Generar requisición propuesta" in texto(
        elemento(suministros, "[data-generar-propuesta]")
    )

    respuesta = _generar(client, otra)

    (propuesta,) = _propuestas(otra)
    assert _cemento(propuesta, otra).cantidad_propuesta == 4
    assert mensajes(respuesta.text) == [
        "Requisición propuesta generada: revísala y envíala a compras."
    ]
    assert not _propuestas(caso.g).exists()


# La requisición propuesta sin enviar que ya existía.


def _requisicion(client, quien, propuesta: Requisicion) -> str:
    return _get(client, quien, reverse("compras:requisicion", args=[propuesta.pk]))


def test_la_propuesta_de_antes_dice_el_aviso_y_no_se_genera_de_nuevo(
    client, sin_abrir, con_propuesta
):
    g = sin_abrir.g

    html = _requisicion(client, g.residente, con_propuesta)

    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    assert "Generarla de nuevo" not in html
    assert "data-aviso-del-programa" not in html  # el programa no cambió
    assert _cemento(con_propuesta, g).cantidad == 4
    client.post(reverse("compras:enviar", args=[con_propuesta.pk]))
    con_propuesta.refresh_from_db()
    assert con_propuesta.estado == EstadoDeRequisicion.ENVIADA
    assert _cemento(con_propuesta, g).cantidad == 4


def _de_muros(propuesta: Requisicion, g: Arboleda) -> set[int]:
    return set(propuesta.renglones.filter(partida=g.muros(1)).values_list("pk", flat=True))


def test_con_el_programa_cambiado_tambien_dice_el_aviso_del_programa_sin_generarla_de_nuevo(
    client, sin_abrir, con_propuesta
):
    g = sin_abrir.g
    _programar(g, g.muros(1), DEL_9, 75)
    client.force_login(g.residente)

    respuesta = client.get(reverse("compras:requisicion", args=[con_propuesta.pk]))

    html = respuesta.text
    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    assert texto(elemento(html, "[data-aviso-del-programa]")) == (
        "El programa de esta semana cambió desde que se generó la propuesta: los renglones "
        "marcados piden ahora otra cantidad."
    )
    assert "Generarla de nuevo" not in html
    assert "Su semana ya pasó" not in html
    marcados = respuesta.context["revision"].renglones
    assert marcados == _de_muros(con_propuesta, g)
    assert len(marcados) == 3


def test_la_propuesta_de_la_otra_obra_con_el_programa_cambiado_se_genera_de_nuevo(
    client, sin_abrir, con_propuesta
):
    otra = sin_abrir.otra
    suya = propuestas.generar(otra.obra, semanas.de(otra.obra, DEL_9))
    _programar(otra, otra.muros(1), DEL_9, 75)

    html = _requisicion(client, otra.residente, suya)

    assert "data-saldo-abierto" not in html
    assert AVISO not in html
    aviso = elemento(html, "[data-aviso-del-programa]")
    assert "Generarla de nuevo" in texto(aviso)
    assert _suministros(otra) in aviso


def test_enviada_el_05_11_la_requisicion_no_dice_el_aviso_del_saldo(
    client, sin_abrir, con_propuesta, time_machine
):
    g = sin_abrir.g
    a_las(time_machine, JUEVES_5)
    requisiciones.enviar(g.residente, con_propuesta)

    html = _requisicion(client, g.residente, con_propuesta)

    assert "data-saldo-abierto" not in html
    assert AVISO not in html
    assert "Requisición R-1" in texto(elemento(html, "[data-titulo]"))  # control: sí es ella


# El estado del saldo se lee una vez por pantalla.


def test_la_hoja_lee_el_saldo_una_vez(client, caso):
    client.force_login(caso.g.residente)
    lote = caso.g.muros(1).lote

    with anotar_consultas() as consultas:
        html = client.get(reverse("programa:lote", args=[caso.g.presupuesto.pk, lote.pk])).text

    assert lecturas_de(consultas, SaldoInicialDeAvance) == 1
    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO


def test_programar_en_varios_lotes_con_los_tres_lee_el_saldo_una_vez(client, caso):
    g = caso.g
    client.force_login(g.residente)
    lotes = list(vigente.lotes(g.presupuesto))
    marcados = "&".join(f"lote={lote.pk}" for lote in lotes)

    with anotar_consultas() as consultas:
        html = client.get(f"{_en_masa(g)}?{marcados}&semana={DEL_16.isoformat()}").text

    assert lecturas_de(consultas, SaldoInicialDeAvance) == 1
    assert texto(elemento(html, "[data-saldo-abierto]")) == AVISO
    for lote in lotes:  # control: llegó con los tres lotes marcados
        assert f'value="{lote.pk}" checked' in elemento(html, f"[data-lote='{lote.pk}']")


def test_suministros_y_la_propuesta_leen_el_saldo_una_vez(client, sin_abrir, con_propuesta):
    g = sin_abrir.g
    client.force_login(g.residente)

    with anotar_consultas() as de_suministros:
        client.get(_suministros(g))
    with anotar_consultas() as de_la_propuesta:
        client.get(reverse("compras:requisicion", args=[con_propuesta.pk]))

    assert lecturas_de(de_suministros, SaldoInicialDeAvance) == 1
    assert lecturas_de(de_la_propuesta, SaldoInicialDeAvance) == 1


def test_guardar_la_hoja_no_lee_el_presupuesto_bajo_el_candado(client, caso):
    g = caso.g
    muros = g.muros(1)
    client.force_login(g.residente)
    url = reverse("programa:lote", args=[g.presupuesto.pk, muros.lote.pk])

    with anotar_consultas() as consultas:
        client.post(url, {f"paso-{muros.pk}-{DEL_16.isoformat()}": "100"})

    antes, bajo = alrededor_del_candado(consultas)
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(bajo) == 0
    assert partidas_leidas(antes) > 0  # control: sí lo pregunta, antes
    assert lecturas_de(antes, SaldoInicialDeAvance) == 1
    assert lecturas_de(bajo, SaldoInicialDeAvance) == 0
    assert ActividadProgramada.objects.get(partida=muros, semana=DEL_16).paso == 100
