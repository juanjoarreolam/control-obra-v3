"""Actividades programadas y sus reglas (#214): partida de control × lote × semana con paso
esperado acumulado, solo en las 4 semanas siguientes a la en curso, por encima del avance
validado y sin bajar de una semana a otra.

En la obra sintética (`compras.tests.utiles.arboleda`) cada «Entrega de Edificio n» es un lote
con «Muros» y «Cimentación». Hoy es el martes 20/10/2026 (`conftest`): la semana en curso es la
del 19/10 y las editables, de la 1 (26/10) a la 4 (16/11)."""

import datetime
import itertools

import pytest
from django.urls import reverse
from django.utils import timezone

from avance import capturas
from avance.tests.utiles import el_maistro, publicar_la_version_de_barda_y_losa
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, vigente
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from programa import actividades
from programa.actividades import ProgramaRechazado
from programa.hoja import nombre_del_campo
from programa.models import ActividadProgramada
from programa.reglas import Cambio, Marca, Porque
from programa.semanas import Semana
from programa.tests.test_suministros import _congelada
from programa.tests.utiles import (
    barda_y_losa_programadas,
    escrituras,
    muros_de_conceptos,
    programado,
    programar,
    semana,
)
from tests.consultas import anotar_consultas
from tests.elementos import elemento, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_una_actividad_guarda_el_paso_la_semana_y_quien_la_capturo(g):
    muros = g.muros(1)

    (actividad,) = programar(g.residente, g.obra, muros, 1, 50).guardadas

    assert (actividad.partida, actividad.lote, actividad.semana) == (muros, muros.lote, semana(1))
    assert (actividad.paso, actividad.capturada_por) == (50, g.residente)
    assert (actividad.obra, actividad.presupuesto) == (g.obra, g.presupuesto)


def test_cambiarla_cambia_quien_la_capturo_y_borrarla_la_quita_sin_historial(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    otro = crear_administrador()

    (actividad,) = programar(otro, g.obra, muros, 1, 75).guardadas
    assert (actividad.paso, actividad.capturada_por) == (75, otro)
    assert ActividadProgramada.objects.count() == 1

    assert programar(g.residente, g.obra, muros, 1, None).borradas == 1
    assert programado(muros) == {}


def test_el_mismo_paso_no_es_un_cambio(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)

    hecho = programar(crear_administrador(), g.obra, muros, 1, 50)

    assert hecho.guardadas == [] and hecho.borradas == 0
    assert ActividadProgramada.objects.get().capturada_por == g.residente


def test_las_semanas_de_una_partida_no_bajan(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 2, 50)

    with pytest.raises(ProgramaRechazado, match="por debajo de los 50 %"):
        programar(g.residente, g.obra, muros, 3, 25)
    programar(g.residente, g.obra, muros, 3, 75)

    assert programado(muros) == {2: 50, 3: 75}


def test_bajar_una_semana_que_deja_otra_posterior_por_debajo_se_rechaza(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 2, 75)

    with pytest.raises(ProgramaRechazado, match="no baja"):
        programar(g.residente, g.obra, muros, 1, 100)
    # Juntos, en el orden que sea, sí: la serie que queda no baja.
    actividades.guardar(
        g.residente,
        g.obra,
        [Cambio(muros, muros.lote, semana(1), 100), Cambio(muros, muros.lote, semana(2), 100)],
    )

    assert programado(muros) == {1: 100, 2: 100}


def test_otro_lote_es_otra_serie(g):
    # La misma partida en dos lotes: una versión pasa «Muros» del Edificio 3 al 4, y su actividad
    # en el 3 conserva su lote. En el 4 empieza otra serie, que puede ir por debajo.
    muros = g.muros(3)
    lote_anterior = muros.lote
    programar(g.residente, g.obra, muros, 2, 75)
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())
    muros.refresh_from_db()

    programar(g.residente, g.obra, muros, 3, 25)

    assert muros.lote.nombre == "Entrega de Edificio 4"
    assert programado(muros, lote=lote_anterior) == {2: 75}
    assert programado(muros) == {3: 25}


def test_el_paso_esperado_supera_el_avance_capturado(g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )

    with pytest.raises(ProgramaRechazado, match=r"superar su avance \(50 %\)"):
        programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 1, 75)

    assert programado(muros) == {1: 75}


def test_el_avance_que_rebasa_lo_programado_no_cambia_lo_que_se_programa(g, archivos_en_memoria):
    """La necesidad parte del avance que rebasa la semana anterior; las reglas, igual que antes."""
    muros = g.muros(1)
    _congelada(g, muros, 0, 25)
    programar(g.residente, g.obra, muros, 1, 100)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
    )

    with pytest.raises(ProgramaRechazado) as rechazo:
        programar(g.residente, g.obra, muros, 2, 75)
    assert str(rechazo.value) == (
        "El paso esperado de «Muros · Entrega de Edificio 1» debe superar su avance (75 %)."
    )
    programar(g.residente, g.obra, muros, 2, 100)

    assert programado(muros) == {0: 25, 1: 100, 2: 100}


def test_una_partida_al_100_no_se_programa(g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 100, maistro=el_maistro(g.obra)
    )

    with pytest.raises(ProgramaRechazado, match="ya está al 100 %"):
        programar(g.residente, g.obra, muros, 1, 100)


def test_borrar_no_pide_superar_el_avance(g, archivos_en_memoria):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    # el avance ya rebasó lo programado
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
    )

    assert programar(g.residente, g.obra, muros, 1, None).borradas == 1


@pytest.mark.parametrize("n", [0, -1, 5])
def test_solo_se_programan_las_4_semanas_siguientes_a_la_en_curso(g, n):
    with pytest.raises(ProgramaRechazado, match="solo las 4 siguientes a la en curso"):
        programar(g.residente, g.obra, g.muros(1), n, 50)

    assert not ActividadProgramada.objects.exists()


def test_una_fecha_que_no_es_el_inicio_de_una_semana_se_rechaza(g):
    martes = semana(1).replace(day=semana(1).day + 1)

    with pytest.raises(ProgramaRechazado, match="no se programa"):
        actividades.guardar(g.residente, g.obra, [Cambio(g.muros(1), g.muros(1).lote, martes, 50)])


@pytest.mark.parametrize("paso", [0, 30, 125])
def test_solo_pasos_de_25(g, paso):
    with pytest.raises(ProgramaRechazado, match="25, 50, 75 o 100"):
        programar(g.residente, g.obra, g.muros(1), 1, paso)


def test_programar_al_40_se_rechaza_y_capturar_el_avance_al_40_si_se_registra(
    g, archivos_en_memoria
):
    """El programa sigue en pasos aunque el avance ya sea un % libre (#22): en la misma obra y la
    misma partida, programar al 40 % se rechaza y capturar su avance al 40 % se registra."""
    muros = g.muros(1)

    with pytest.raises(ProgramaRechazado) as rechazo:
        programar(g.residente, g.obra, muros, 1, 40)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 40, maistro=el_maistro(g.obra)
    )

    assert "El programa va por pasos: 25, 50, 75 o 100 %." in str(rechazo.value)
    assert programado(muros) == {}
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 40}


def test_la_actividad_programada_al_50_se_nombra_con_su_paso(g):
    (actividad,) = programar(g.residente, g.obra, g.muros(1), 1, 50).guardadas

    assert str(actividad).endswith(": 50 %")


def test_todo_o_nada_salvo_en_parcial(g, archivos_en_memoria):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [cimentacion], 100, maistro=el_maistro(g.obra)
    )
    cambios = [
        Cambio(muros, muros.lote, semana(1), 50),
        Cambio(cimentacion, cimentacion.lote, semana(1), 100),
    ]

    with pytest.raises(ProgramaRechazado) as rechazo:
        actividades.guardar(g.residente, g.obra, cambios)
    assert rechazo.value.porques == [
        "«Cimentación · Entrega de Edificio 1» ya está al 100 %: no se programa."
    ]
    assert not ActividadProgramada.objects.exists()

    hecho = actividades.guardar(g.residente, g.obra, cambios, parcial=True)

    assert [a.partida for a in hecho.guardadas] == [muros]
    assert [(r.partida, r.lote) for r in hecho.rechazos] == [(cimentacion, cimentacion.lote)]


def test_en_urbanizacion_se_programa_en_el_presupuesto():
    g = arboleda(nivel_de_lotificacion=None)
    edificio = vigente.partidas(g.presupuesto)[0]

    programar(g.residente, g.obra, edificio, 1, 25)
    programar(g.residente, g.obra, edificio, 2, 50)

    assert programado(edificio, lote=None) == {1: 25, 2: 50}
    with pytest.raises(ProgramaRechazado, match="no baja"):
        programar(g.residente, g.obra, edificio, 1, 75)


def test_en_masa_lo_que_se_rechaza_en_un_lote_no_detiene_a_los_demas(archivos_en_memoria):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=10)
    muro_pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    terminado = muro_pb.partidas[6]
    capturar_con_foto(
        archivos_en_memoria, control, obra, [terminado], 100, maistro=el_maistro(obra)
    )

    hecho = actividades.guardar(
        control,
        obra,
        [Cambio(p, p.lote, semana(1), 100) for p in muro_pb.partidas],
        parcial=True,
    )

    assert len(hecho.guardadas) == 9
    (rechazo,) = hecho.rechazos
    assert (rechazo.partida, rechazo.lote) == (terminado, terminado.lote)
    assert "ya está al 100 %" in rechazo.porque
    assert programado(terminado) == {}


def test_una_partida_que_una_version_deja_pendiente_conserva_su_actividad_marcada(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)

    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())

    (actividad,) = actividades.de_la_obra(g.obra)
    assert actividades.con_marca(g.obra, [actividad]) == [(actividad, Marca.PENDIENTE)]
    assert actividades.que_cuentan(g.obra, [actividad]) == []
    with pytest.raises(ProgramaRechazado, match="pendiente para control de obra"):
        programar(g.residente, g.obra, muros, 1, 75)
    with pytest.raises(ProgramaRechazado, match="pendiente para control de obra"):
        programar(g.residente, g.obra, muros, 1, None)
    assert programado(muros) == {1: 50}


@pytest.mark.parametrize(
    ("archivo", "edificio_que_sale", "edificio_que_queda", "porque"),
    [
        # Edificio 3 pierde «Muros».
        (modificado_en_opus, 3, 1, "ya no está en el presupuesto vigente"),
        # «Muros» del Edificio 1 pasa al 2; el lote del 1 sigue vigente.
        (muros_del_edificio_1_al_2, 1, 3, "ya es de otro lote"),
    ],
    ids=["retirada", "movida"],
)
def test_una_partida_retirada_o_movida_conserva_su_actividad_marcada(
    g, archivo, edificio_que_sale, edificio_que_queda, porque
):
    sale, queda = g.muros(edificio_que_sale), g.muros(edificio_que_queda)
    lote_anterior = sale.lote
    programar(g.residente, g.obra, sale, 1, 50)
    programar(g.residente, g.obra, queda, 1, 50)

    publicar_sintetico(g.obra, archivo())
    sale.refresh_from_db()

    marcas = dict(actividades.con_marca(g.obra, actividades.de_la_obra(g.obra)))
    assert {a.partida: m for a, m in marcas.items()} == {sale: Marca.RETIRADA, queda: None}
    assert [a.partida for a in actividades.que_cuentan(g.obra, list(marcas))] == [queda]
    with pytest.raises(ProgramaRechazado, match=porque):
        programar(g.residente, g.obra, sale, 2, 75, lote=lote_anterior)


def test_el_rechazo_de_la_que_quedo_fuera_es_de_su_clase_tambien_desde_su_lote_viejo():
    """Caso base de #853 (`barda_y_losa_programadas`), tras la versión."""
    g = barda_y_losa_programadas()
    publicar_la_version_de_barda_y_losa(g)
    cambios = [Cambio(p, g.e1, semana(1), 75) for p in (g.muros_1, g.cimentacion_1, g.losa)]

    hecho = actividades.guardar(g.residente, g.obra, cambios, parcial=True)

    assert [(r.partida, r.porque, r.clase) for r in hecho.rechazos] == [
        (
            g.muros_1,
            "«Muros · Entrega de Edificio 1» ya es de otro lote: se programa donde está hoy.",
            Porque.RETIRADA,
        ),
        (
            g.cimentacion_1,
            "«Cimentación» está fuera de los lotes: no se programa.",
            Porque.FUERA_DE_LOS_LOTES,
        ),
    ]
    # Control: «Losa», en el mismo guardado, se programa.
    assert [a.partida for a in hecho.guardadas] == [g.losa]
    # El cambio que llega sin lote dice lo mismo, como antes.
    with pytest.raises(ProgramaRechazado) as sin_lote:
        programar(g.residente, g.obra, g.cimentacion_1, 2, 75, lote=None)
    assert sin_lote.value.porques == ["«Cimentación» está fuera de los lotes: no se programa."]


def test_lo_movido_o_dejado_fuera_de_los_lotes_conserva_su_marca_y_no_cuenta():
    """Caso base de #853: la marca no cambia de clase, y ni el cumplimiento ni los suministros
    (`que_cuentan`) cuentan lo que ya no es del lote."""
    g = barda_y_losa_programadas()
    publicar_la_version_de_barda_y_losa(g)

    marcas = dict(actividades.con_marca(g.obra, actividades.de_la_obra(g.obra)))

    assert {a.partida: m for a, m in marcas.items()} == {
        g.muros_1: Marca.RETIRADA,
        g.cimentacion_1: Marca.RETIRADA,
        g.barda: Marca.RETIRADA,
        g.losa: None,
    }
    assert [a.partida for a in actividades.que_cuentan(g.obra, list(marcas))] == [g.losa]


def test_un_lote_retirado_conserva_su_actividad_marcada(g):
    muros = g.muros(3)
    programar(g.residente, g.obra, muros, 1, 50)

    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va

    (actividad,) = actividades.de_la_obra(g.obra)
    assert actividades.con_marca(g.obra, [actividad]) == [(actividad, Marca.RETIRADA)]
    with pytest.raises(ProgramaRechazado, match="lote retirado"):
        programar(g.residente, g.obra, muros, 1, 75, lote=actividad.lote)


def test_una_partida_o_un_lote_programados_ya_no_se_quitan(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 25)

    with pytest.raises(partidas.QuitarRechazado, match="programa"):
        partidas.quitar(g.residente, muros)
    assert lotificacion.usos(g.presupuesto)[muros.lote] == ["programa"]


def test_con_una_actividad_programada_la_ficha_no_cambia_los_dias_de_la_semana(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    client.force_login(crear_administrador())

    respuesta = client.post(
        reverse("obras:ficha", args=[g.obra.pk]),
        {"domicilio": "", "inicio_de_semana": "3"},
    )

    assert respuesta.status_code == 200
    assert "la obra ya tiene actividades programadas" in respuesta.text
    g.obra.refresh_from_db()
    assert g.obra.inicio_de_semana == 0


# ───────────── La hoja del lote escribe en bloque (spec #716, ticket #717) ─────────────
# Con `m` (`utiles.muros_de_conceptos`), la hoja del Edificio 1: la cimbra, la malla y el
# concreto del «MURO N1» y el «MURO N2». Una escritura es un INSERT, un UPDATE o un DELETE de las
# actividades programadas (`utiles.escrituras`, con las filas de cada una).


@pytest.fixture
def m():
    return muros_de_conceptos()


def _campo(partida, n: int) -> str:
    return nombre_del_campo(partida, Semana(semana(n)))


def _mandar_la_hoja(client, m, datos):
    """La respuesta (siguiendo a donde vuelve) y las escrituras al mandar la hoja del Edificio 1."""
    url = reverse("programa:lote", args=[m.presupuesto.pk, m.lote(1).pk])
    client.force_login(m.residente)
    with anotar_consultas() as consultas:
        respuesta = client.post(url, datos, follow=True)
    return respuesta, escrituras(consultas)


def _las_cuatro(m) -> list:
    return [m.cimbra(1), m.malla(1), m.concreto(1), m.muro_n2(1)]


def test_la_hoja_quita_de_una_vez(client, m):
    for partida in _las_cuatro(m):
        programar(m.residente, m.obra, partida, 1, 25)
        programar(m.residente, m.obra, partida, 2, 50)
    assert ActividadProgramada.objects.filter(lote=m.lote(1)).count() == 8

    respuesta, escrito = _mandar_la_hoja(
        client, m, {_campo(p, n): "" for p in _las_cuatro(m) for n in (1, 2)}
    )

    assert mensajes(respuesta.text) == ["Programa guardado: 8 quitadas."]
    assert escrito == [("DELETE", 8)]  # antes, una por actividad
    assert not ActividadProgramada.objects.filter(lote=m.lote(1)).exists()


def _la_hoja_de_antes(m) -> None:
    """La cimbra el 26/10 a 25 % y el 02/11 a 50 %, la malla el 26/10 a 50 % y el concreto el
    26/10 a 25 %."""
    programar(m.residente, m.obra, m.cimbra(1), 1, 25)
    programar(m.residente, m.obra, m.cimbra(1), 2, 50)
    programar(m.residente, m.obra, m.malla(1), 1, 50)
    programar(m.residente, m.obra, m.concreto(1), 1, 25)


def test_la_hoja_crea_cambia_y_quita_cada_grupo_de_una_vez(client, m):
    _la_hoja_de_antes(m)

    respuesta, escrito = _mandar_la_hoja(
        client,
        m,
        {
            _campo(m.cimbra(1), 1): "50",
            _campo(m.malla(1), 1): "",
            _campo(m.concreto(1), 1): "25",
            _campo(m.muro_n2(1), 1): "75",
            _campo(m.muro_n2(1), 2): "100",
        },
    )

    assert mensajes(respuesta.text) == ["Programa guardado: 3 actividades programadas y 1 quitada."]
    # Una crea las 2 del MURO N2, otra cambia la cimbra y otra quita la malla.
    assert sorted(escrito) == [("DELETE", 1), ("INSERT", 2), ("UPDATE", 1)]
    assert programado(m.cimbra(1)) == {1: 50, 2: 50}
    assert programado(m.malla(1)) == {}
    assert programado(m.concreto(1)) == {1: 25}
    assert programado(m.muro_n2(1)) == {1: 75, 2: 100}


def test_lo_que_la_hoja_rechaza_no_se_escribe(client, m):
    _la_hoja_de_antes(m)

    respuesta, escrito = _mandar_la_hoja(
        client, m, {_campo(m.cimbra(1), 1): "75", _campo(m.muro_n2(1), 1): "75"}
    )

    assert respuesta.status_code == 200
    assert (
        "quedaría en 50 % la semana del 02/11/2026, por debajo de los 75 % de la del 26/10/2026: "
        "el programa no baja de una semana a otra."
    ) in texto(elemento(respuesta.text, "[data-rechazo]"))
    assert escrito == []
    assert programado(m.muro_n2(1)) == {}
    assert programado(m.cimbra(1)) == {1: 25, 2: 50}
    # Control: sin la cimbra, el MURO N2 a 75 se guarda, con una escritura.
    respuesta, escrito = _mandar_la_hoja(client, m, {_campo(m.muro_n2(1), 1): "75"})
    assert mensajes(respuesta.text) == ["Programa guardado: 1 actividad programada."]
    assert escrito == [("INSERT", 1)]
    assert programado(m.muro_n2(1)) == {1: 75}


# ───────────── Lo que `guardar` devuelve (spec #716, ticket #717) ─────────────


def test_lo_guardado_vuelve_como_quedo_en_la_base_con_su_pk_y_un_solo_instante(monkeypatch, m):
    """`Guardado.guardadas`: las creadas y las cambiadas, en el orden de los cambios, cada una ya
    con su pk y como quedó en la base. La cimbra y la malla cambian a dos pasos (dos escrituras) y
    llevan el mismo instante, el del guardado: con un reloj que avanza un milisegundo cada vez que
    se lee, otra lectura del reloj para cada escritura daría otro."""
    programar(m.residente, m.obra, m.cimbra(1), 1, 25)
    programar(m.residente, m.obra, m.malla(1), 1, 25)
    inicio = timezone.now()
    lecturas = itertools.count(1)
    monkeypatch.setattr(
        timezone, "now", lambda: inicio + datetime.timedelta(milliseconds=next(lecturas))
    )
    cambios = [
        Cambio(p, p.lote, semana(1), paso)
        for p, paso in (
            (m.cimbra(1), 75),
            (m.malla(1), 50),
            (m.concreto(1), 25),
            (m.muro_n2(1), 100),
        )
    ]

    guardado = actividades.guardar(m.control, m.obra, cambios)

    def como_quedo(a) -> tuple:
        return (a.pk, a.partida_id, a.lote_id, a.semana, a.paso, a.capturada_por_id, a.capturada_en)

    guardadas = guardado.guardadas
    assert [(a.partida_id, a.paso) for a in guardadas] == [(c.partida.pk, c.paso) for c in cambios]
    assert None not in [a.pk for a in guardadas]
    en_la_base = [como_quedo(ActividadProgramada.objects.get(pk=a.pk)) for a in guardadas]
    assert [como_quedo(a) for a in guardadas] == en_la_base
    cimbra, malla = guardadas[:2]
    assert cimbra.capturada_en == malla.capturada_en > inicio
    assert {a.capturada_por for a in guardadas} == {m.control}
