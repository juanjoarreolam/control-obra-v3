"""Un concepto que es partida de control y que una versión nueva quita (ADR 0018, spec #320), o
todos los de una partida de varios conceptos (ADR 0020, spec #375): queda como partida retirada
con su avance, como cualquier partida (ADR 0005)."""

import pytest

from avance import capturas
from avance.tests.utiles import el_maistro
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    CONTRALIGAS,
    MALLA,
    con_cimentacion_y_losas,
    con_muros_de_conceptos,
    concepto_de_la_cimentacion,
    concepto_del_muro,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _partida(opus_id):
    return PartidaDeControl.objects.get(renglon__opus_id=opus_id)


def test_un_concepto_que_la_version_nueva_quita_queda_retirado_con_su_avance_y_su_agrupador(
    archivos_en_memoria,
):
    obra = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    presupuesto = prototipo_de_muros(obra)
    conceptos = [concepto_del_muro(1, 1, cual) for cual in (CIMBRA, MALLA, CONCRETO)]
    partidas.elegir(
        crear_usuario("control"), presupuesto, [renglon_de_opus(presupuesto, i) for i in conceptos]
    )
    malla_2, malla_3 = (_partida(concepto_del_muro(n, 1, MALLA)) for n in (2, 3))
    for partida, paso in ((malla_2, 50), (malla_3, 25)):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [partida], paso, maistro=el_maistro(obra)
        )

    # La versión nueva le quita la malla al «MURO N1» del Edificio 2.
    publicar_sintetico(obra, con_muros_de_conceptos(sin_malla_en=(2,)))

    assert [str(p) for p in vigente.partidas_retiradas(presupuesto)] == [
        "MURO N1 › Malla electrosoldada en muro · Entrega de Edificio 2"
    ]
    assert partidas.pendientes(presupuesto).retiradas == [malla_2]
    assert capturas.pasos([malla_2, malla_3]) == {
        (malla_2.pk, malla_2.lote_id): 50,
        (malla_3.pk, malla_3.lote_id): 25,
    }
    with pytest.raises(capturas.CapturaRechazada, match="ya no está en el presupuesto vigente"):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [malla_2], 75, maistro=el_maistro(obra)
        )
    # Control: la malla del Edificio 3 sigue vigente y admite captura.
    capturar_con_foto(archivos_en_memoria, residente, obra, [malla_3], 75, maistro=el_maistro(obra))
    assert capturas.pasos([malla_3]) == {(malla_3.pk, malla_3.lote_id): 75}


def test_la_partida_de_varios_conceptos_que_se_queda_sin_ellos_queda_retirada_con_su_avance(
    archivos_en_memoria,
):
    """ADR 0020: sin ninguno de sus conceptos en la vigente es una partida retirada."""
    obra = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    contraligas = [renglon_de_opus(presupuesto, i) for i in _contraligas(1)]
    del_1, del_2 = partidas.juntar(
        crear_usuario("control"), presupuesto, contraligas, "Contraligas"
    ).creadas
    for partida, paso in ((del_1, 25), (del_2, 50)):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [partida], paso, maistro=el_maistro(obra)
        )

    # La versión nueva retira las cuatro contraligas del Edificio 2.
    publicar_sintetico(obra, con_cimentacion_y_losas(sin_conceptos=_contraligas(2)))

    assert partidas.pendientes(presupuesto).retiradas == [del_2]
    assert capturas.pasos([del_1, del_2]) == {
        (del_1.pk, del_1.lote_id): 25,
        (del_2.pk, del_2.lote_id): 50,
    }
    with pytest.raises(capturas.CapturaRechazada, match="ya no está en el presupuesto vigente"):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, [del_2], 75, maistro=el_maistro(obra)
        )
    # Control: la del Edificio 1 sigue vigente y admite captura.
    capturar_con_foto(archivos_en_memoria, residente, obra, [del_1], 75, maistro=el_maistro(obra))
    assert capturas.pasos([del_1]) == {(del_1.pk, del_1.lote_id): 75}


def _contraligas(edificio):
    return [concepto_de_la_cimentacion(edificio, cual) for cual in CONTRALIGAS]
