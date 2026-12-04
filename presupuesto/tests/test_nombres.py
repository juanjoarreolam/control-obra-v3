"""El nombre de una partida de control: un agrupador, el de Opus; un concepto, con su agrupador
(«Muros › Muro de block»), que el renglón guarda de la última versión que lo trajo (ADR 0018).

La partida sobre un concepto se crea directo, sin `partidas.elegir`, para probar solo el nombre."""

import importlib

import pytest
from django.apps import apps

from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Renglon
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_edificios,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
)

pytestmark = pytest.mark.django_db

EDIFICIO_1 = "Entrega de Edificio 1"


def _con_claves() -> bytes:
    """El sintético con claves de Opus en «Muros» (21), su concepto (22) y «Cimentación» (23)
    del Edificio 1."""
    claves = {21: "A-MUR", 22: "MUR-01", 23: "A-CIM"}
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in claves:
            renglon["ClaveDeRenglon"] = claves[renglon["RenglonDePresupuestoId"]]
    return archivo_sintetico(renglones=renglones)


def _muros_movidos_a_la_cimentacion(*conceptos: int) -> bytes:
    """El sintético tras mover en Opus el muro de esos edificios (22, 32 o 12) de su «Muros» a
    su «Cimentación» (el renglón siguiente al muro), después del Firme."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in conceptos:
            renglon.update(RenglonPadreId=renglon["RenglonDePresupuestoId"] + 1, Indice=2)
    return archivo_sintetico(renglones=renglones)


def _control():
    return crear_usuario("control")


def _partida_sobre(presupuesto, opus_id: int, lote_opus_id: int | None, quien):
    """Una partida creada directo sobre el renglón (un concepto), en el lote de ese renglón."""
    lote = None if lote_opus_id is None else renglon_de_opus(presupuesto, lote_opus_id).lote
    return PartidaDeControl.objects.create(
        renglon=renglon_de_opus(presupuesto, opus_id),
        presupuesto=presupuesto,
        lote=lote,
        creada_por=quien,
    )


def test_un_concepto_se_nombra_con_su_agrupador_y_sin_su_clave():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, _con_claves(), nivel_de_lotificacion=2).presupuesto
    control = _control()
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 23)])
    _partida_sobre(presupuesto, 22, 20, control)

    nombres = {p.renglon.opus_id: (p.nombre, str(p)) for p in vigente.partidas(presupuesto)}

    assert nombres[22] == ("Muros › Muro de block", f"Muros › Muro de block · {EDIFICIO_1}")
    # Un agrupador, como hoy: con su clave de Opus.
    assert nombres[23] == ("A-CIM Cimentación", f"A-CIM Cimentación · {EDIFICIO_1}")


def test_dos_conceptos_iguales_en_muros_distintos_se_nombran_distinto_sin_una_consulta_mas(
    django_assert_num_queries,
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, con_edificios(2), nivel_de_lotificacion=2).presupuesto
    control = _control()
    # El m2 de muro de «Muro N1» (1021) y el de «Muro N2» (1031), del Edificio 1 (1000).
    _partida_sobre(presupuesto, 1021, 1000, control)
    _partida_sobre(presupuesto, 1031, 1000, control)

    with django_assert_num_queries(2):  # la versión vigente y sus partidas
        nombres = [p.en(p.lote) for p in vigente.partidas(presupuesto)]

    assert nombres == [
        f"Muro N1 › Muro de block · {EDIFICIO_1}",
        f"Muro N2 › Muro de block · {EDIFICIO_1}",
    ]


def test_lo_que_trae_para_nombrar_nombra_un_concepto_sin_una_consulta_mas(
    django_assert_num_queries,
):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, con_edificios(2), nivel_de_lotificacion=2).presupuesto
    control = _control()
    for opus_id in (1021, 1031, 2021):
        _partida_sobre(presupuesto, opus_id, opus_id // 1000 * 1000, control)

    with django_assert_num_queries(1):
        nombres = sorted(str(p) for p in vigente.partidas_de_la_obra(obra))

    assert nombres == [
        f"Muro N1 › Muro de block · {EDIFICIO_1}",
        "Muro N1 › Muro de block · Entrega de Edificio 2",
        f"Muro N2 › Muro de block · {EDIFICIO_1}",
    ]


def test_una_version_que_mueve_el_concepto_a_otro_agrupador_cambia_su_nombre():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partida = _partida_sobre(presupuesto, 22, 20, _control())
    assert PartidaDeControl.objects.get(pk=partida.pk).nombre == "Muros › Muro de block"

    publicar_sintetico(obra, _muros_movidos_a_la_cimentacion(22))

    assert [p.nombre for p in vigente.partidas(presupuesto)] == ["Cimentación › Muro de block"]


def test_un_concepto_retirado_sigue_nombrandose_con_su_agrupador():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    control = _control()
    _partida_sobre(presupuesto, 32, 30, control)  # el muro de «Muros» del Edificio 3
    _partida_sobre(presupuesto, 22, 20, control)  # control: sigue vigente

    publicar_sintetico(obra, modificado_en_opus())  # el Edificio 3 pierde «Muros» (31 y 32)

    assert [str(p) for p in vigente.partidas_retiradas(presupuesto)] == [
        "Muros › Muro de block · Entrega de Edificio 3"
    ]
    assert [str(p) for p in vigente.partidas(presupuesto)] == [
        f"Muros › Muro de block · {EDIFICIO_1}"
    ]


def test_la_migracion_llena_el_agrupador_con_el_de_la_ultima_version_que_trajo_el_renglon():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    publicar_sintetico(obra, modificado_en_opus())  # se retiran 31 y 32
    # 22 y 32 pasan a su «Cimentación» (23 y 33); vuelven 31 y 32.
    publicar_sintetico(obra, _muros_movidos_a_la_cimentacion(22, 32))
    publicar_sintetico(obra, modificado_en_opus())  # 22 regresa a 21; se retiran 31 y 32
    Renglon.objects.filter(presupuesto=presupuesto).update(padre=None)  # una base de antes
    migracion = importlib.import_module("presupuesto.migrations.0008_agrupador_del_renglon")

    migracion.llenar_agrupadores(apps, None)

    padres = dict(
        Renglon.objects.filter(presupuesto=presupuesto).values_list("opus_id", "padre__opus_id")
    )
    assert {opus_id: padres[opus_id] for opus_id in (1, 2, 20, 22, 24, 32, 40)} == {
        1: None,
        2: 1,
        20: 3,
        22: 21,  # el de la última versión, no el de la tercera
        24: 23,
        32: 33,  # retirado: el de la última versión que lo trajo
        40: 21,
    }
