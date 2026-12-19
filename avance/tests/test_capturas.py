"""Captura de avance por pasos (#194): partida de control × lote, con la fecha de hoy, inmutable.

En la obra sintética (`compras.tests.utiles.arboleda`) cada «Entrega de Edificio n» es un lote
con «Muros» y «Cimentación» como partidas de control."""

import builtins
import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext

from avance import capturas, reglas, saldo_inicial
from avance.models import CapturaDeAvance
from avance.tests.utiles import alcance_falso, edificio_1_con_diez, el_maistro, muro_partido
from compras.tests.utiles import arboleda
from obras.models import Obra
from obras.tests.utiles import (
    asignar,
    crear_maistro,
    crear_obra,
    crear_usuario,
)
from presupuesto import lotificacion, partidas, vigente
from presupuesto.models import PartidaDeControl, RenglonDeVersion
from presupuesto.tests.utiles import (
    con_edificios,
    edificio_3_dentro_del_1,
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
    sucesor_sin_muro_n3,
)
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def test_una_captura_lleva_el_paso_la_fecha_de_hoy_y_quien_la_hizo(g, el_dia, archivos_en_memoria):
    el_dia(20)  # a las 21:00 de México: en UTC ya es el 21
    muros = g.muros(1)

    (captura,) = capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [muros],
        50,
        comentario="Primera hilada",
        maistro=el_maistro(g.obra),
    )

    assert (captura.partida, captura.lote, captura.paso) == (muros, muros.lote, 50)
    assert captura.fecha == datetime.date(2026, 10, 20)
    assert captura.capturada_por == g.residente
    assert captura.comentario == "Primera hilada"
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}


def test_el_paso_a_una_fecha_es_el_de_la_ultima_captura_de_ese_dia_o_antes(
    g, time_machine, archivos_en_memoria
):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    for dia, paso in ((14, 75), (17, 100), (20, 50)):
        time_machine.move_to(datetime.datetime(2026, 10, dia, 15, tzinfo=datetime.UTC), tick=False)
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [muros],
            paso,
            motivo="Se cayó un muro",
            maistro=el_maistro(g.obra),
        )

    def al(dia):
        return capturas.pasos([muros, cimentacion], al=datetime.date(2026, 10, dia))

    assert al(13) == {(muros.pk, muros.lote_id): 0, (cimentacion.pk, cimentacion.lote_id): 0}
    assert al(14)[(muros.pk, muros.lote_id)] == 75
    assert al(19)[(muros.pk, muros.lote_id)] == 100  # terminada el día 17
    assert al(20)[(muros.pk, muros.lote_id)] == 50
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}  # el de hoy


def test_una_captura_a_las_23_59_cuenta_ese_dia_y_no_el_anterior(
    g, time_machine, archivos_en_memoria
):
    """Muros 1 sube a 50 el 19 a mediodía y a 75 el 20 a las 23:59 de México (en UTC ya es el
    21); cimentación 1 sube a 25 el 21 a las 00:01. La captura tiene una sola fecha, la del día
    en que se captura, y todo corta por ella."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    chuy = el_maistro(g.obra)
    mexico = datetime.timezone(datetime.timedelta(hours=-6))
    for cuando, partida, paso in (
        (datetime.datetime(2026, 10, 19, 12, tzinfo=mexico), muros, 50),
        (datetime.datetime(2026, 10, 20, 23, 59, tzinfo=mexico), muros, 75),
        (datetime.datetime(2026, 10, 21, 0, 1, tzinfo=mexico), cimentacion, 25),
    ):
        time_machine.move_to(cuando, tick=False)
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [partida], paso, maistro=chuy)
    de_muros, de_cimentacion = (muros.pk, muros.lote_id), (cimentacion.pk, cimentacion.lote_id)

    def al(dia):
        return capturas.pasos([muros, cimentacion], al=datetime.date(2026, 10, dia))

    assert al(19) == {de_muros: 50, de_cimentacion: 0}
    assert al(20) == {de_muros: 75, de_cimentacion: 0}
    assert al(21) == {de_muros: 75, de_cimentacion: 25}
    hasta_el_20 = capturas.cambios_de_paso([muros, cimentacion], al=datetime.date(2026, 10, 20))
    captura = capturas.Origen.CAPTURA
    assert hasta_el_20 == {
        de_muros: [
            capturas.CambioDePaso(datetime.date(2026, 10, 19), 50, 50, chuy, captura),
            capturas.CambioDePaso(datetime.date(2026, 10, 20), 75, 25, chuy, captura),
        ]
    }
    hasta_el_19 = capturas.cambios_de_paso([muros, cimentacion], al=datetime.date(2026, 10, 19))
    assert [c.paso for c in hasta_el_19[de_muros]] == [50]


def test_los_cambios_de_paso_con_sus_maistros_salen_en_una_consulta(
    g, el_dia, django_assert_num_queries, archivos_en_memoria
):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    chuy, pedro = el_maistro(g.obra), crear_maistro(g.obra, nombre="Pedro Soto")
    el_dia(17)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 50, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 75, maistro=pedro)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=pedro)

    with django_assert_num_queries(1):
        cambios = capturas.cambios_de_paso([muros, cimentacion])
        nombres = [c.maistro.nombre for cambio in cambios.values() for c in cambio]

    assert sorted(nombres) == sorted(["Pedro Soto", "Pedro Soto", chuy.nombre])


def test_cada_captura_es_un_cambio_de_paso_con_su_origen(g, alcance, el_dia, archivos_en_memoria):
    """Muros 1 (de un contratista): saldo al 25 el día de corte (1 de octubre), al 50 el 16 y al
    75 el 20. Cimentación 1 (propia): Chuy la sube a 50 y Pedro a 75 el 17; Chuy la baja a 50
    el 22. Lo capturado de Muros 1 lleva la marca de que era de un contratista; su saldo
    inicial, no."""
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    alcance.dar(muros)
    chuy, pedro = el_maistro(g.obra), crear_maistro(g.obra, nombre="Pedro Soto")
    control = crear_usuario("control-del-saldo")
    asignar(control, "control-de-obra", g.obra)
    el_dia(2)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, muros.lote, {muros.pk: 25})
    saldo_inicial.cerrar(control, g.obra)
    el_dia(16)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 50)
    el_dia(17)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 50, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 75, maistro=pedro)
    el_dia(20)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75)
    el_dia(22)
    capturas.capturar(g.residente, g.obra, [cimentacion], 50, motivo="Se cayó", maistro=chuy)

    cambios = capturas.cambios_de_paso([muros, cimentacion, g.muros(3)])

    captura = capturas.Origen.CAPTURA
    de_muros, de_cimentacion = (muros.pk, muros.lote_id), (cimentacion.pk, cimentacion.lote_id)
    assert cambios == {
        de_muros: [
            capturas.CambioDePaso(
                datetime.date(2026, 10, 1), 25, 25, None, capturas.Origen.SALDO_INICIAL
            ),
            capturas.CambioDePaso(
                datetime.date(2026, 10, 16), 50, 25, None, captura, de_contratista=True
            ),
            capturas.CambioDePaso(
                datetime.date(2026, 10, 20), 75, 25, None, captura, de_contratista=True
            ),
        ],
        de_cimentacion: [
            capturas.CambioDePaso(datetime.date(2026, 10, 17), 50, 50, chuy, captura),
            capturas.CambioDePaso(datetime.date(2026, 10, 17), 75, 25, pedro, captura),
            capturas.CambioDePaso(datetime.date(2026, 10, 22), 50, -25, chuy, captura),
        ],
    }
    assert [c.origen.cuenta for c in cambios[de_muros]] == [False, True, True]
    assert all(c.origen.cuenta for c in cambios[de_cimentacion])
    hasta_el_17 = capturas.cambios_de_paso([muros, cimentacion], al=datetime.date(2026, 10, 17))
    assert [c.paso for c in hasta_el_17[de_muros]] == [25, 50]
    assert [c.paso for c in hasta_el_17[de_cimentacion]] == [50, 75]
    # Lo del 16 cuenta desde que se capturó, no antes.
    hasta_el_15 = capturas.cambios_de_paso([muros, cimentacion], al=datetime.date(2026, 10, 15))
    assert hasta_el_15 == {de_muros: [cambios[de_muros][0]]}
    for dia in range(1, 32):
        fecha = datetime.date(2026, 10, dia)
        al_dia = capturas.pasos([muros, cimentacion], al=fecha)
        for par in (de_muros, de_cimentacion):
            hasta_ese_dia = [c.paso for c in cambios[par] if c.fecha <= fecha]
            assert (hasta_ese_dia or [0])[-1] == al_dia[par], (par, dia)


def test_bajar_sin_motivo_se_rechaza_y_con_motivo_queda_en_el_historial(g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
    )

    with pytest.raises(capturas.CapturaRechazada, match="motivo"):
        capturas.capturar(g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra))
    capturas.capturar(
        g.residente, g.obra, [muros], 50, motivo="  Se cayó un muro  ", maistro=el_maistro(g.obra)
    )

    historial = capturas.historial(muros, muros.lote)
    assert [(c.paso, c.motivo) for c in historial] == [(50, "Se cayó un muro"), (75, "")]
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}


def test_bajar_el_fierro_de_un_muro_partido_pide_motivo_como_cualquier_partida(
    archivos_en_memoria,
):
    obra = crear_obra()
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    asignar(residente, "residente", obra)
    muro = muro_partido(obra, control)
    fierro, colado = muro.en(muro.fierro, 1), muro.en(muro.colado, 1)
    maistro = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, residente, obra, [fierro, colado], 75, maistro=maistro)

    with pytest.raises(capturas.CapturaRechazada, match="motivo"):
        capturas.capturar(residente, obra, [fierro], 50, maistro=maistro)
    # Subir el colado, el concepto hermano, no pide motivo.
    capturar_con_foto(archivos_en_memoria, residente, obra, [colado], 100, maistro=maistro)
    capturas.capturar(residente, obra, [fierro], 50, motivo="Se movió la malla", maistro=maistro)

    assert [(c.paso, c.motivo) for c in capturas.historial(fierro, fierro.lote)] == [
        (50, "Se movió la malla"),
        (75, ""),
    ]
    assert [(c.paso, c.motivo) for c in capturas.historial(colado, colado.lote)] == [
        (100, ""),
        (75, ""),
    ]
    assert capturas.pasos([fierro, colado]) == {
        (fierro.pk, fierro.lote_id): 50,
        (colado.pk, colado.lote_id): 100,
    }


def test_diez_partidas_al_100_crean_una_captura_por_cada_una_que_no_estaba_en_100(
    time_machine,
    archivos_en_memoria,
):
    time_machine.move_to(datetime.datetime(2026, 10, 21, 18, tzinfo=datetime.UTC), tick=False)
    obra = crear_obra()
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    diez = edificio_1_con_diez(obra, control)
    assert len(diez) == 10
    capturar_con_foto(archivos_en_memoria, residente, obra, diez[:3], 100, maistro=el_maistro(obra))
    capturar_con_foto(archivos_en_memoria, residente, obra, diez[3:5], 50, maistro=el_maistro(obra))

    creadas = capturar_con_foto(
        archivos_en_memoria, control, obra, diez, 100, maistro=el_maistro(obra)
    )

    assert sorted(c.partida_id for c in creadas) == sorted(p.pk for p in diez[3:])
    assert {(c.fecha, c.capturada_por_id) for c in creadas} == {
        (datetime.date(2026, 10, 21), control.pk)
    }
    assert set(capturas.pasos(diez).values()) == {100}


def test_capturar_el_paso_que_ya_tiene_no_crea_nada(g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )

    assert (
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [muros],
            25,
            comentario="Otra vez",
            maistro=el_maistro(g.obra),
        )
        == []
    )
    assert len(capturas.historial(muros, muros.lote)) == 1
    assert (
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [g.cimentacion(1)],
            0,
            maistro=el_maistro(g.obra),
        )
        == []
    )  # arranca en 0


def test_una_partida_retirada_no_admite_captura_y_conserva_su_ultimo_avance(g, archivos_en_memoria):
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    with pytest.raises(capturas.CapturaRechazada, match="ya no está en el presupuesto vigente"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
        )
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}


def test_en_un_lote_retirado_no_se_captura(g, archivos_en_memoria):
    muros = g.muros(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    # El Edificio 3 se vuelve el 4: su lote se retira y «Muros» sigue vigente, en el lote nuevo.
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())

    with pytest.raises(capturas.CapturaRechazada, match="lote retirado"):
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [(muros, muros.lote)],
            50,
            maistro=el_maistro(g.obra),
        )
    # Lo nuevo va al lote de hoy, que arranca en 0; lo del lote retirado se conserva.
    muros.refresh_from_db()
    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    assert captura.lote.nombre == "Entrega de Edificio 4"
    assert capturas.historial(muros, captura.lote) == [captura]


@pytest.mark.parametrize("archivo", [muros_dentro_de_la_cimentacion, muros_del_edificio_1_al_2])
def test_una_partida_pendiente_tras_una_version_nueva_no_admite_captura(
    g, archivo, archivos_en_memoria
):
    # Dentro de otra (las dos quedan pendientes: con avance, ya no se podría quitar ninguna) o
    # de la rama modelo y movida a otro lote con sus réplicas.
    antes = g.muros(1)
    publicar_sintetico(g.obra, archivo())
    muros = PartidaDeControl.objects.get(pk=antes.pk)

    with pytest.raises(capturas.CapturaRechazada, match="pendiente"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
        )
    assert capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=el_maistro(g.obra)
    )  # las demás, sí


def test_una_posicion_sin_partida_en_la_rama_modelo_se_sigue_capturando_en_todos_sus_lotes(
    archivos_en_memoria,
):
    """«Por revisar» la señala, pero es solo un aviso: «Muro N3» se edita en el Edificio 2, y se
    captura ahí y en los demás lotes que la tienen."""
    obra = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    presupuesto = sucesor_sin_muro_n3(obra, crear_usuario("control"))
    assert partidas.pendientes(presupuesto).sin_partida_en_la_rama
    del_2, del_4, del_5 = (
        PartidaDeControl.objects.get(renglon__opus_id=opus_id) for opus_id in (2040, 4040, 5040)
    )

    capturadas = capturar_con_foto(
        archivos_en_memoria, residente, obra, [del_2, del_4, del_5], 25, maistro=el_maistro(obra)
    )

    assert [c.lote.renglon.opus_id for c in capturadas] == [2000, 4000, 5000]


def test_el_lote_que_vuelve_se_captura_hasta_el_100_y_una_clave_movida_de_verdad_no(
    archivos_en_memoria,
):
    """El Edificio 1, la rama modelo, se retira con 25 % en «Muro N1», y una versión lo trae de
    vuelta: lo sucedió el 2 y sus partidas quedan de réplica. Solo «Muro N2» vuelve al 3, que ya
    tiene el suyo: se movió de verdad."""
    obra = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    prototipo_de_cuatro_niveles(obra, crear_usuario("control"), edificios=3)
    volvio = PartidaDeControl.objects.get(renglon__opus_id=1020)
    capturar_con_foto(archivos_en_memoria, residente, obra, [volvio], 25, maistro=el_maistro(obra))
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))

    publicar_sintetico(obra, con_edificios(3, movidos={1030: 3000}))

    volvio, movida = (
        PartidaDeControl.objects.get(renglon__opus_id=opus_id) for opus_id in (1020, 1030)
    )
    par, par_movida = (volvio, volvio.lote_id), (movida, movida.lote_id)
    assert reglas.por_que_no(obra, [par, par_movida]) == {
        par: None,
        par_movida: reglas.NoSeCaptura.PENDIENTE,
    }
    (captura,) = capturar_con_foto(
        archivos_en_memoria, residente, obra, [volvio], 100, maistro=el_maistro(obra)
    )
    assert (captura.partida, captura.lote.renglon.opus_id) == (volvio, 1000)
    assert capturas.pasos([volvio]) == {(volvio.pk, volvio.lote_id): 100}
    with pytest.raises(capturas.CapturaRechazada, match="pendiente"):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [movida], 25, maistro=el_maistro(obra)
        )


def test_la_partida_que_llega_con_su_lote_no_admite_captura_y_la_replica_que_ya_estaba_si(
    archivos_en_memoria,
):
    """El Edificio 3, la rama modelo, entra al 1, que lo sucede: «Muros» queda dos veces en el
    lote. La que llegó con el lote queda pendiente, también si su lote es el de la rama modelo."""
    obra = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(
        crear_usuario("control"),
        presupuesto,
        [renglon_de_opus(presupuesto, opus_id) for opus_id in (31, 33)],
    )
    publicar_sintetico(obra, edificio_3_dentro_del_1())
    llego, ya_estaba = (
        PartidaDeControl.objects.get(renglon__opus_id=opus_id) for opus_id in (31, 21)
    )

    with pytest.raises(capturas.CapturaRechazada, match="pendiente"):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [llego], 25, maistro=el_maistro(obra)
        )
    assert capturar_con_foto(
        archivos_en_memoria, residente, obra, [ya_estaba], 25, maistro=el_maistro(obra)
    )


def test_la_cimentacion_que_contiene_a_otra_partida_tambien_queda_pendiente(g):
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())

    with pytest.raises(capturas.CapturaRechazada, match="pendiente"):
        capturas.capturar(g.residente, g.obra, [g.cimentacion(1)], 25, maistro=el_maistro(g.obra))


def test_una_partida_que_una_version_movio_no_se_captura_en_el_lote_de_antes(
    g, archivos_en_memoria
):
    antes = g.muros(1)
    lote_de_antes = antes.lote
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # el lote del 1 sigue vigente
    muros = PartidaDeControl.objects.get(pk=antes.pk)

    with pytest.raises(
        capturas.CapturaRechazada, match="ya es de otro lote: Entrega de Edificio 2"
    ):
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [(muros, lote_de_antes)],
            25,
            maistro=el_maistro(g.obra),
        )
    assert capturas.pasos([(muros, lote_de_antes)]) == {(muros.pk, lote_de_antes.pk): 0}
    assert capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=el_maistro(g.obra)
    )  # las demás, sí


def test_bajo_el_candado_de_la_obra_una_captura_no_vuelve_a_leer_el_arbol(g, archivos_en_memoria):
    """Lo que se captura se valida antes del candado: armar el árbol no deja esperando a las demás
    capturas de la obra."""
    cargos = [g.muros(1), g.cimentacion(1)]
    chuy = el_maistro(g.obra)
    ficha = foto_de_avance(archivos_en_memoria, g.obra)

    with CaptureQueriesContext(connection) as consultas:
        creadas = capturas.capturar(g.residente, g.obra, cargos, 50, fotos=[ficha], maistro=chuy)

    assert len(creadas) == 2
    sql = [consulta["sql"] for consulta in consultas]
    (candado,) = [i for i, una in enumerate(sql) if "FOR UPDATE" in una]
    assert Obra._meta.db_table in sql[candado]  # control: sí toma el de la obra
    for tabla in (RenglonDeVersion._meta.db_table, PartidaDeControl._meta.db_table):
        assert any(tabla in una for una in sql[:candado])  # control: sí valida, antes
        assert not any(tabla in una for una in sql[candado + 1 :])


def test_en_urbanizacion_el_avance_es_de_la_partida_en_el_presupuesto(archivos_en_memoria):
    g = arboleda(nivel_de_lotificacion=None)  # sin lotes: los edificios son partidas
    (edificio, *_) = vigente.partidas(g.presupuesto)

    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [edificio], 25, maistro=el_maistro(g.obra)
    )

    assert captura.lote is None
    assert capturas.pasos([(edificio, None)]) == {(edificio.pk, None): 25}


def test_una_partida_o_un_lote_con_avance_ya_no_se_quitan(g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )

    with pytest.raises(partidas.QuitarRechazado, match="avance"):
        partidas.quitar(g.residente, muros)
    assert lotificacion.usos(g.presupuesto)[muros.lote] == ["avance"]


def test_hasta_cinco_fotos_y_de_esta_obra(g, archivos_en_memoria):
    muros = g.muros(1)
    fichas = [foto_de_avance(archivos_en_memoria, g.obra) for _ in range(6)]

    with pytest.raises(capturas.CapturaRechazada, match="a lo más 5 fotos"):
        capturas.capturar(
            g.residente, g.obra, [muros], 100, fotos=fichas, maistro=el_maistro(g.obra)
        )
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    with pytest.raises(capturas.CapturaRechazada, match="no es válida"):  # de otra obra
        capturas.capturar(
            g.residente,
            g.obra,
            [muros],
            100,
            fotos=[foto_de_avance(archivos_en_memoria, otra.obra)],
            maistro=el_maistro(g.obra),
        )
    (captura,) = capturas.capturar(
        g.residente, g.obra, [muros], 100, fotos=fichas[:5], maistro=el_maistro(g.obra)
    )

    (en_el_historial,) = capturas.historial(muros, muros.lote)
    assert en_el_historial == captura
    assert len(en_el_historial.fotos.all()) == 5


def test_las_fotos_de_varias_partidas_quedan_en_cada_captura(time_machine, archivos_en_memoria):
    time_machine.move_to(datetime.datetime(2026, 10, 21, 18, tzinfo=datetime.UTC), tick=False)
    obra = crear_obra()
    control, residente = crear_usuario("control"), crear_usuario("residente")
    asignar(control, "control-de-obra", obra)
    diez = edificio_1_con_diez(obra, control)
    marcadas, sin_marcar = diez[2:5], diez[5]
    capturar_con_foto(
        archivos_en_memoria, residente, obra, [sin_marcar], 50, maistro=el_maistro(obra)
    )
    fichas = [foto_de_avance(archivos_en_memoria, obra) for _ in range(2)]

    creadas = capturas.capturar(
        residente, obra, marcadas, 75, fotos=fichas, maistro=el_maistro(obra)
    )

    assert len(creadas) == 3
    claves = [{f.clave for f in c.fotos.all()} for c in creadas]
    assert len(claves[0]) == 2 and claves == [claves[0]] * 3
    for partida in marcadas:
        (en_el_historial,) = capturas.historial(partida, partida.lote)
        assert {f.clave for f in en_el_historial.fotos.all()} == claves[0]
    (de_la_sin_marcar,) = capturas.historial(sin_marcar, sin_marcar.lote)
    (suya,) = {f.clave for f in de_la_sin_marcar.fotos.all()}  # solo la de su propia captura
    assert suya not in claves[0]


def test_las_fotos_a_un_dia_cortan_por_la_fecha_de_la_captura(g, time_machine, archivos_en_memoria):
    muros, chuy = g.muros(1), el_maistro(g.obra)
    time_machine.move_to(datetime.datetime(2026, 10, 13, 18, tzinfo=datetime.UTC), tick=False)
    (del_13,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=chuy
    )
    # El 14 a las 23:59 en la zona de la app (ya el 15 en UTC).
    time_machine.move_to(datetime.datetime(2026, 10, 15, 5, 59, tzinfo=datetime.UTC), tick=False)
    (del_14,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy
    )

    def de_las_capturas(al):
        return [foto.captura_id for foto in capturas.fotos([muros], al=al)]

    assert de_las_capturas(datetime.date(2026, 10, 14)) == [del_14.pk, del_13.pk]
    assert de_las_capturas(datetime.date(2026, 10, 13)) == [del_13.pk]


def test_la_misma_foto_dos_veces_en_una_captura_se_rechaza_con_su_propio_mensaje(
    g, archivos_en_memoria
):
    muros = g.muros(1)
    ficha = foto_de_avance(archivos_en_memoria, g.obra)

    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        capturas.capturar(
            g.residente, g.obra, [muros], 50, fotos=[ficha, ficha], maistro=el_maistro(g.obra)
        )

    assert str(rechazo.value) == "Esa foto va dos veces: quita una."
    assert capturas.historial(muros, muros.lote) == []
    # Control positivo: la misma foto, una sola vez, sí se captura.
    capturas.capturar(g.residente, g.obra, [muros], 50, fotos=[ficha], maistro=el_maistro(g.obra))
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}


def test_una_foto_ya_usada_en_otra_captura_se_rechaza(g, archivos_en_memoria):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    ficha = foto_de_avance(archivos_en_memoria, g.obra)
    capturas.capturar(
        g.residente, g.obra, [muros, cimentacion], 50, fotos=[ficha], maistro=el_maistro(g.obra)
    )

    with pytest.raises(capturas.CapturaRechazada, match="ya se usó en otra captura: toma una"):
        capturas.capturar(
            g.residente, g.obra, [g.muros(2)], 50, fotos=[ficha], maistro=el_maistro(g.obra)
        )
    assert capturas.pasos([g.muros(2)]) == {(g.muros(2).pk, g.muros(2).lote_id): 0}


def test_solo_un_porcentaje_de_0_a_100_y_partidas_de_la_obra(g):
    with pytest.raises(capturas.CapturaRechazada, match="entero de 0 a 100"):
        capturas.capturar(g.residente, g.obra, [g.muros(1)], 130, maistro=el_maistro(g.obra))
    valle = crear_obra("Real del Valle")
    with pytest.raises(capturas.CapturaRechazada, match="no es de esta obra"):
        capturas.capturar(g.residente, valle, [g.muros(1)], 25, maistro=el_maistro(valle))
    with pytest.raises(capturas.CapturaRechazada, match="Elige"):
        capturas.capturar(g.residente, g.obra, [], 25, maistro=el_maistro(g.obra))


# De qué contratista es cada partida lo da una fuente falsa (`alcance_falso`): `avance` no
# conoce los contratos.


@pytest.fixture
def alcance():
    with alcance_falso() as falso:
        yield falso


@pytest.fixture
def el_dia(time_machine):
    """Lleva el reloj al día `dia` de octubre de 2026, a las 21:00 en la Ciudad de México: en
    UTC ya es el día siguiente, así que una fecha tomada en UTC no sería la de la obra."""

    def el_dia(dia):
        noche = datetime.datetime(2026, 10, dia, 3, tzinfo=datetime.UTC) + datetime.timedelta(
            days=1
        )
        time_machine.move_to(noche, tick=False)

    return el_dia


# Maistro mayor en la captura (#233, ADR 0015): lo que no es de un contratista lleva el maistro
# que hizo el trabajo, también al bajar. Sin contratos autorizados (la fuente real de
# `subcontratos`) o sin `dar` (la falsa), todo es mano de obra propia.


@pytest.fixture
def chuy(g):
    return crear_maistro(g.obra, nombre="Chuy Ibarra")


def test_sin_contratista_capturar_sin_maistro_se_rechaza_y_con_uno_de_la_obra_se_guarda(
    g, chuy, archivos_en_memoria
):
    muros = g.muros(1)

    with pytest.raises(capturas.CapturaRechazada, match="maistro"):
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 50)
    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy
    )

    assert captura.maistro == chuy
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 50}


def test_bajar_el_paso_sin_maistro_se_rechaza_aunque_lleve_motivo(g, chuy, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=chuy)

    with pytest.raises(capturas.CapturaRechazada, match="maistro"):
        capturas.capturar(g.residente, g.obra, [muros], 50, motivo="Se cayó un muro")
    (bajada,) = capturas.capturar(
        g.residente, g.obra, [muros], 50, motivo="Se cayó un muro", maistro=chuy
    )

    assert (bajada.paso, bajada.maistro) == (50, chuy)


def test_un_maistro_dado_de_baja_o_de_otra_obra_se_rechaza(g, chuy):
    valle = crear_obra("Real del Valle")
    de_otra = crear_maistro(valle, nombre="Pedro Soto")
    de_otra_y_de_baja = crear_maistro(valle, nombre="Efraín Luna")
    for maistro in (chuy, de_otra_y_de_baja):
        maistro.activo = False
        maistro.save()

    with pytest.raises(capturas.CapturaRechazada, match="«Chuy Ibarra» está dado de baja"):
        capturas.capturar(g.residente, g.obra, [g.muros(1)], 50, maistro=chuy)
    for ajeno in (de_otra, de_otra_y_de_baja):
        with pytest.raises(capturas.CapturaRechazada) as rechazo:
            capturas.capturar(g.residente, g.obra, [g.muros(1)], 50, maistro=ajeno)
        # Sin su nombre: quien captura no tiene por qué ver a los de otra obra.
        assert str(rechazo.value) == "Ese maistro no está en esta obra: elige otro."
    assert capturas.pasos([g.muros(1)]) == {(g.muros(1).pk, g.muros(1).lote_id): 0}


def test_lo_de_un_contratista_se_captura_sin_maistro_y_en_una_mixta_queda_sin_el(
    g, chuy, archivos_en_memoria
):
    with alcance_falso() as alcance:
        alcance.dar(g.muros(1))

        (del_contratista,) = capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50
        )
        with pytest.raises(capturas.CapturaRechazada, match="maistro"):
            capturar_con_foto(
                archivos_en_memoria, g.residente, g.obra, [g.muros(1), g.cimentacion(1)], 75
            )
        mixta = capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [g.muros(1), g.cimentacion(1)],
            75,
            maistro=chuy,
        )

    assert del_contratista.maistro is None
    assert {(c.partida, c.maistro) for c in mixta} == {
        (g.muros(1), None),
        (g.cimentacion(1), chuy),
    }
    # Quién hizo cada cambio queda escrito al capturar: el maistro o la marca del contratista.
    cambios = capturas.cambios_de_paso([g.muros(1), g.cimentacion(1)])
    de_muros = (g.muros(1).pk, g.muros(1).lote_id)
    de_cimentacion = (g.cimentacion(1).pk, g.cimentacion(1).lote_id)
    assert [(c.paso, c.maistro, c.de_contratista) for c in cambios[de_muros]] == [
        (50, None, True),
        (75, None, True),
    ]
    assert [(c.paso, c.maistro, c.de_contratista) for c in cambios[de_cimentacion]] == [
        (75, chuy, False)
    ]


def test_el_saldo_inicial_no_pide_maistro(g, chuy):
    control = crear_usuario("control-del-saldo")
    asignar(control, "control-de-obra", g.obra)
    saldo_inicial.abrir(control, g.obra)
    muros = g.muros(1)
    saldo_inicial.guardar(g.presupuesto, muros.lote, {muros.pk: 75})

    (captura,) = saldo_inicial.cerrar(control, g.obra).capturas

    assert (captura.paso, captura.saldo_inicial, captura.maistro) == (75, True, None)


def test_el_ultimo_maistro_del_lote_es_el_de_la_ultima_captura_con_maistro(
    g, chuy, archivos_en_memoria
):
    pedro = crear_maistro(g.obra, nombre="Pedro Soto")
    lote = g.muros(1).lote
    assert capturas.ultimo_maistro(lote) is None

    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=chuy)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=pedro
    )
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 50, maistro=chuy
    )  # otro lote
    with alcance_falso() as alcance:
        alcance.dar(g.muros(1))
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 75
        )  # del contratista, sin maistro

    assert capturas.ultimo_maistro(lote) == pedro
    assert capturas.ultimo_maistro(g.muros(2).lote) == chuy
    assert capturas.ultimo_maistro(g.muros(3).lote) is None


def test_en_urbanizacion_el_ultimo_maistro_es_el_del_presupuesto(archivos_en_memoria):
    g = arboleda(nivel_de_lotificacion=None)
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    (edificio, *_) = vigente.partidas(g.presupuesto)
    assert capturas.ultimo_maistro(g.presupuesto) is None

    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [(edificio, None)], 25, maistro=chuy
    )

    assert capturas.ultimo_maistro(g.presupuesto) == chuy


def test_en_urbanizacion_el_ultimo_maistro_es_el_de_una_partida_vigente(archivos_en_memoria):
    """Cuentan las capturas de las partidas vigentes del presupuesto: la última, la de la entrega
    del Edificio 3, deja de contar cuando una versión la retira."""
    g = arboleda(nivel_de_lotificacion=None)
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    pedro = crear_maistro(g.obra, nombre="Pedro Soto")
    uno, _, tres = vigente.partidas(g.presupuesto)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [(uno, None)], 25, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [(tres, None)], 50, maistro=pedro)
    assert capturas.ultimo_maistro(g.presupuesto) == pedro  # control: la de la vigente cuenta

    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())

    assert tres.pk in vigente.partidas_retiradas(g.presupuesto).values_list("pk", flat=True)
    assert capturas.ultimo_maistro(g.presupuesto) == chuy


# Subir el avance pide foto (#314): de una a cinco, en lo propio y en lo de un contratista; bajar
# pide motivo y no foto, y una captura que sube unas y baja otras pide las dos cosas.


def test_subir_el_paso_sin_foto_se_rechaza_y_con_una_se_guarda(g, chuy, archivos_en_memoria):
    muros = g.muros(1)

    with pytest.raises(capturas.CapturaRechazada, match="Subir el avance pide al menos una foto"):
        capturas.capturar(g.residente, g.obra, [muros], 50, maistro=chuy)
    assert capturas.pasos([muros]) == {(muros.pk, muros.lote_id): 0}
    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy
    )

    assert captura.paso == 50 and len(captura.fotos.all()) == 1


def test_lo_de_un_contratista_tambien_pide_foto_al_subir(g, archivos_en_memoria):
    with alcance_falso() as alcance:
        alcance.dar(g.muros(1))

        with pytest.raises(capturas.CapturaRechazada, match="foto"):
            capturas.capturar(g.residente, g.obra, [g.muros(1)], 75)
        (captura,) = capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 75)

    assert (captura.paso, captura.maistro) == (75, None)


def test_bajar_con_motivo_se_guarda_sin_foto(g, chuy, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=chuy)

    (bajada,) = capturas.capturar(
        g.residente, g.obra, [muros], 25, motivo="Se cayó un muro", maistro=chuy
    )

    assert (bajada.paso, bajada.motivo, len(bajada.fotos.all())) == (25, "Se cayó un muro", 0)


def test_una_captura_que_sube_unas_y_baja_otras_pide_motivo_y_foto(g, chuy, archivos_en_memoria):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=chuy)

    with pytest.raises(capturas.CapturaRechazada, match="motivo"):
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [muros, cimentacion], 50, maistro=chuy
        )
    with pytest.raises(capturas.CapturaRechazada, match="foto"):
        capturas.capturar(
            g.residente, g.obra, [muros, cimentacion], 50, motivo="Se cayó un muro", maistro=chuy
        )
    assert capturas.pasos([muros, cimentacion]) == {
        (muros.pk, muros.lote_id): 75,
        (cimentacion.pk, cimentacion.lote_id): 0,
    }
    creadas = capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [muros, cimentacion],
        50,
        cuantas_fotos=2,
        motivo="Se cayó un muro",
        maistro=chuy,
    )

    assert {(c.partida, c.motivo, len(c.fotos.all())) for c in creadas} == {
        (muros, "Se cayó un muro", 2),
        (cimentacion, "", 2),
    }


# % libre de 0 a 100 (#22, spec #20): las reglas dan los atajos y validan el %; la base no guarda
# nada fuera de 0 a 100; la captura de hoy acepta cualquier % válido con sus mismas reglas.


def test_las_reglas_dan_los_atajos_en_orden():
    assert reglas.ATAJOS == (0, 25, 50, 75, 100)


@pytest.mark.parametrize("valor", [0, 40, 99, 100])
def test_un_porcentaje_entero_de_0_a_100_es_valido(valor):
    assert reglas.es_porcentaje(valor)
    assert reglas.porcentaje_escrito(str(valor)) == valor


@pytest.mark.parametrize("escrito", ["-1", "101", "40.5", "abc", "", "1e3", "1e1000000"])
def test_lo_que_no_es_un_porcentaje_entero_de_0_a_100_se_rechaza_con_su_porque(escrito):
    with pytest.raises(reglas.PorcentajeInvalido) as rechazo:
        reglas.porcentaje_escrito(escrito)

    assert str(rechazo.value) == reglas.POR_PORCENTAJE == "El avance es un % entero de 0 a 100."


@pytest.mark.parametrize(("escrito", "valor"), [("40", 40), ("100", 100), ("1e2", 100)])
def test_el_porcentaje_escrito_se_lee_con_su_exponente(escrito, valor):
    assert reglas.porcentaje_escrito(escrito) == valor


def test_un_exponente_absurdo_se_rechaza_antes_de_convertirlo_a_entero(monkeypatch):
    """«1e1000000» vale un entero de un millón de cifras: convertirlo tarda unos 20 s. El rechazo
    sale antes de pedirle a `int` el entero (un espía que se comporta como `int`)."""
    convertidos = []

    class _ComoInt(type):
        def __instancecheck__(cls, valor):
            return isinstance(valor, builtins.int)

        def __call__(cls, valor, *demas):
            convertidos.append(valor)
            return builtins.int(valor, *demas)

    monkeypatch.setattr(reglas, "int", _ComoInt("int", (), {}), raising=False)

    with pytest.raises(reglas.PorcentajeInvalido):
        reglas.porcentaje_escrito("1e1000000")

    assert convertidos == []
    # Control: el espía sí ve la conversión de un % que vale.
    assert reglas.porcentaje_escrito("1e2") == 100
    assert convertidos == [D("1e2")]


@pytest.mark.parametrize("valor", [-1, 101, 40.5, "40", None])
def test_solo_un_entero_de_0_a_100_es_un_porcentaje(valor):
    assert not reglas.es_porcentaje(valor)


def _captura_directa(g, paso):
    muros = g.muros(1)
    return CapturaDeAvance.objects.create(
        obra=g.obra,
        partida=muros,
        lote=muros.lote,
        paso=paso,
        fecha=datetime.date(2026, 10, 1),
        capturada_por=g.residente,
    )


@pytest.mark.parametrize("paso", [0, 100])
def test_la_base_guarda_una_captura_de_0_y_de_100(g, paso):
    _captura_directa(g, paso)

    assert list(CapturaDeAvance.objects.values_list("paso", flat=True)) == [paso]


@pytest.mark.parametrize("paso", [101, -1])
def test_la_base_rechaza_una_captura_fuera_de_0_a_100_y_no_queda_nada(g, paso):
    with pytest.raises(IntegrityError), transaction.atomic():
        _captura_directa(g, paso)

    assert not CapturaDeAvance.objects.exists()


def test_capturas_al_40_y_al_33_quedan_en_40_y_33(g, archivos_en_memoria):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    chuy = el_maistro(g.obra)

    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 40, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 33, maistro=chuy)

    assert capturas.pasos([muros, cimentacion]) == {
        (muros.pk, muros.lote_id): 40,
        (cimentacion.pk, cimentacion.lote_id): 33,
    }


def test_la_representacion_de_texto_de_una_captura_al_40_dice_40_por_ciento(g, archivos_en_memoria):
    (captura,) = capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 40, maistro=el_maistro(g.obra)
    )

    assert str(captura).endswith(": 40 %")


def test_dos_partidas_en_0_y_en_25_capturadas_al_40_quedan_en_40(g, archivos_en_memoria):
    a, b = g.muros(1), g.cimentacion(1)
    chuy = el_maistro(g.obra)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [b], 25, maistro=chuy)

    creadas = capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [a, b], 40, maistro=chuy)

    assert sorted((c.partida_id, c.paso) for c in creadas) == sorted([(a.pk, 40), (b.pk, 40)])
    assert set(capturas.pasos([a, b]).values()) == {40}


@pytest.fixture
def a_en_50_y_b_en_25(g, archivos_en_memoria):
    a, b = g.muros(1), g.cimentacion(1)
    chuy = el_maistro(g.obra)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [a], 50, maistro=chuy)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [b], 25, maistro=chuy)
    return a, b


def test_al_40_una_que_baja_de_50_sin_motivo_rechaza_el_envio_aunque_la_otra_suba(
    g, a_en_50_y_b_en_25, archivos_en_memoria
):
    a, b = a_en_50_y_b_en_25
    antes = CapturaDeAvance.objects.count()

    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [a, b], 40, maistro=el_maistro(g.obra)
        )

    assert str(rechazo.value) == f"Para bajar «{a}» de 50 a 40 % escribe el motivo."
    assert CapturaDeAvance.objects.count() == antes


def test_al_40_con_motivo_y_sin_foto_se_rechaza_porque_la_otra_sube(g, a_en_50_y_b_en_25):
    a, b = a_en_50_y_b_en_25
    antes = CapturaDeAvance.objects.count()

    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        capturas.capturar(
            g.residente, g.obra, [a, b], 40, motivo="Se demolió", maistro=el_maistro(g.obra)
        )

    assert str(rechazo.value) == "Subir el avance pide al menos una foto (hasta 5) de cómo quedó."
    assert CapturaDeAvance.objects.count() == antes


def test_al_40_con_motivo_y_una_foto_quedan_las_dos_y_solo_la_que_baja_lleva_el_motivo(
    g, a_en_50_y_b_en_25, archivos_en_memoria
):
    a, b = a_en_50_y_b_en_25

    creadas = capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [a, b],
        40,
        motivo="Se demolió",
        maistro=el_maistro(g.obra),
    )

    assert sorted((c.partida_id, c.paso, c.motivo) for c in creadas) == sorted(
        [(a.pk, 40, "Se demolió"), (b.pk, 40, "")]
    )


def test_capturar_al_101_se_rechaza_con_el_porque_del_porcentaje_y_no_crea_nada(
    g, archivos_en_memoria
):
    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        capturar_con_foto(
            archivos_en_memoria,
            g.residente,
            g.obra,
            [g.muros(1), g.cimentacion(1)],
            101,
            maistro=el_maistro(g.obra),
        )

    assert str(rechazo.value) == reglas.POR_PORCENTAJE
    assert "por pasos" not in str(rechazo.value)
    assert not CapturaDeAvance.objects.exists()
