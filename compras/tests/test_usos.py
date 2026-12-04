"""Una partida o un lote con requisiciones ya no se quita ni se rehace (fuentes de usos)."""

import datetime
from decimal import Decimal as D

import pytest

from compras import previas, requisiciones
from compras.tests.utiles import arboleda
from presupuesto import lotificacion, partidas
from presupuesto.publicacion import revisar, subir
from presupuesto.tests.utiles import archivo_sintetico, recursos_con

pytestmark = pytest.mark.django_db


def test_presupuesto_sabe_que_lotes_y_partidas_tienen_requisiciones():
    g = arboleda()
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))

    assert partidas.usos(g.presupuesto) == {g.muros(3): ["requisiciones"]}
    assert lotificacion.usos(g.presupuesto) == {g.muros(3).lote: ["requisiciones"]}
    with pytest.raises(partidas.QuitarRechazado, match="tiene requisiciones"):
        partidas.quitar(g.residente, g.muros(3))


def test_una_partida_o_un_lote_con_compras_previas_tampoco_se_quita():
    g = arboleda()
    previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": 1,
            "unidad": "bulto",
            "precio": 200,
            "fecha": datetime.date(2026, 8, 1),
            "partida": g.muros(2),
        },
    )

    assert partidas.usos(g.presupuesto) == {g.muros(2): ["compras previas"]}
    assert lotificacion.usos(g.presupuesto) == {g.muros(2).lote: ["compras previas"]}
    with pytest.raises(partidas.QuitarRechazado, match="tiene compras previas"):
        partidas.quitar(g.residente, g.muros(2))


def test_la_unidad_de_un_insumo_requisitado_no_cambia_en_silencio_al_publicar():
    g = arboleda()
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))
    contenido = archivo_sintetico(recursos=recursos_con("MAT-CEM", UnidadMedida="saco"))
    archivo = subir(g.presupuesto.vigente.publicada_por, g.obra, "v2.json.gz", contenido)

    [conflicto] = revisar(archivo).conflictos

    assert (conflicto.clave, conflicto.unidad, conflicto.usos) == ("MAT-CEM", "saco", ["compras"])
