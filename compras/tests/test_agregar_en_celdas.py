"""`requisiciones.agregar_en_celdas`, la operación de «Agregar por insumo» (#641): las reglas del
cargo de hoy y la requisición sin enviar, en la operación misma y no solo en la pantalla que la
llama (que las repite antes: `test_agregar_otra_partida.py`). Todo o nada: si una celda no se
puede cargar, no se agrega ninguna. El candado lo prueba `test_requisiciones_concurrentes.py`.

En la obra sintética «Muros» pide por lote 4 bulto de cemento gris (MAT-CEM) y «Cimentación»,
61.20204."""

from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import requisiciones
from compras.requisiciones import EnCeldas
from compras.tests.utiles import arboleda
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _renglones(requisicion) -> list[tuple]:
    return sorted(
        (r.insumo.clave, r.partida_id, r.cantidad.normalize()) for r in requisicion.renglones.all()
    )


def test_una_requisicion_enviada_no_acepta_celdas_y_no_cambia(g):
    cemento = g.insumo("MAT-CEM")
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("1"))
    requisiciones.enviar(g.residente, enviada)
    celdas = [EnCeldas(cemento, {g.muros(2): D("2")})]

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya se envió"):
        requisiciones.agregar_en_celdas(enviada, celdas)

    assert _renglones(enviada) == [("MAT-CEM", g.muros(1).pk, D("1"))]
    # Control: un borrador acepta las mismas celdas.
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar_en_celdas(borrador, celdas)
    assert _renglones(borrador) == [("MAT-CEM", g.muros(2).pk, D("2"))]


def test_el_exceso_cuenta_lo_que_el_borrador_ya_lleva(g):
    """Con 1 bulto en el borrador, a «Muros» del Edificio 1 (que pide 4) le faltan 3: 3.0001 más
    rebasa y pide motivo; 3, no."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))

    with pytest.raises(requisiciones.FaltaMotivo):
        requisiciones.agregar_en_celdas(borrador, [EnCeldas(cemento, {g.muros(1): D("3.0001")})])

    assert _renglones(borrador) == [("MAT-CEM", g.muros(1).pk, D("1"))]
    requisiciones.agregar_en_celdas(borrador, [EnCeldas(cemento, {g.muros(1): D("3")})])
    assert _renglones(borrador) == [("MAT-CEM", g.muros(1).pk, D("4"))]


def _de_otra_obra(g):
    otra = arboleda(obra="Otra obra", sufijo="-otra")
    return (
        {otra.cimentacion(1): D("2")},
        None,
        "«Cimentación · Entrega de Edificio 1» es de otra obra.",
    )


def _retirada(g):
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())
    return (
        {muros_del_3: D("2")},
        None,
        "«Muros · Entrega de Edificio 3» ya no está en el presupuesto vigente: no admite "
        "requisiciones.",
    )


def _unidad_de_otro_insumo(g):
    lata = unidades.definir(g.compras, g.insumo("MAT-ARE"), "lata", D("0.019"))
    return {}, lata, "«lata» no es una unidad de «MAT-CEM Cemento gris»."


def _una_en_cero(g):
    return {g.muros(2): D("0")}, None, "La cantidad debe ser mayor que cero."


@pytest.mark.parametrize("cual", [_de_otra_obra, _retirada, _unidad_de_otro_insumo, _una_en_cero])
def test_una_celda_que_no_se_puede_cargar_no_deja_agregar_ninguna(g, cual):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    mala, unidad, dice = cual(g)
    bien = {g.cimentacion(1): D("2")}

    with pytest.raises(requisiciones.RequisicionRechazada) as error:
        requisiciones.agregar_en_celdas(borrador, [EnCeldas(cemento, bien | mala, unidad)])

    assert str(error.value) == dice
    assert _renglones(borrador) == []
    # Control: la buena sola, en la unidad de Opus, sí se agrega.
    requisiciones.agregar_en_celdas(borrador, [EnCeldas(cemento, bien)])
    assert _renglones(borrador) == [("MAT-CEM", g.cimentacion(1).pk, D("2"))]
