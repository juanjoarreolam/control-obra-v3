"""La explosión de un renglón que está en la versión y no trae insumos (spec #600, punto 3;
ticket #610): la de un concepto cuyo recurso de Opus no trae análisis, o la de un agrupador que
solo tiene conceptos así, dice que su explosión está vacía, no que el renglón no está en la
versión.

El caso se arma como `recurso-sin-explosion` de `test_lotificacion.py`: en la versión 2 los muros
de los edificios 2 y 3 (conceptos 12 y 32, en «Muros» 11 y 31) usan dos recursos sin matriz, en
cero para que la explosión cuadre. En la versión 1 son los del sintético, con insumos."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

MURO_DEL_1 = 22  # concepto con insumos
MUROS_DEL_1 = 21  # su agrupador
MURO_DEL_2 = 12  # concepto sin insumos en la versión 2
MUROS_DEL_2 = 11  # agrupador con solo ese concepto
MUROS_DEL_3 = 31  # la versión 2 de `modificado_en_opus` ya no lo trae

SIN_INSUMOS = (
    "Este renglón no trae insumos en Opus en la versión {}, así que su explosión está vacía."
)
NO_ESTA = "Este renglón no está en la versión {}, así que no tiene explosión."


def _sin_analisis() -> bytes:
    """El sintético con los muros de los edificios 2 y 3 sobre dos recursos sin matriz, en cero."""
    en_cero = {"Cantidad": D(0), "PrecioUnitario": D(0), "Total": D(0)}
    recurso = {12: 703, 32: 704}
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in recurso:
            renglon.update(en_cero, RecursoConceptoId=recurso[renglon["RenglonDePresupuestoId"]])
    muro = next(r for r in opus_sintetico.recursos() if r["RecursoId"] == 701)
    recursos = [
        *opus_sintetico.recursos(),
        {**muro, "RecursoId": 703, "Clave": "C-MURO-2"},
        {**muro, "RecursoId": 704, "Clave": "C-MURO-3"},
    ]
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("44618.40")}
    return archivo_sintetico(renglones=renglones, recursos=recursos, proyecto=proyecto)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def presupuesto(obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, _sin_analisis())
    return presupuesto


@pytest.fixture
def compras(client, obra):
    usuario = crear_usuario("compras-sin-insumos")
    asignar(usuario, "compras", obra)
    client.force_login(usuario)
    return client


def _url(nombre, presupuesto, opus_id) -> str:
    return reverse(
        f"presupuesto:{nombre}", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )


def _pantalla(client, presupuesto, opus_id, consulta="") -> str:
    respuesta = client.get(_url("explosion", presupuesto, opus_id) + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _impresa(client, presupuesto, opus_id, consulta="") -> str:
    respuesta = client.get(_url("explosion_impresa", presupuesto, opus_id) + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _sin_opciones_ni_acciones(html):
    for marca in ("data-opciones", "data-exportar-a-excel", "data-imprimir", "data-total"):
        assert marca not in html


@pytest.mark.parametrize("opus_id", [MURO_DEL_2, MUROS_DEL_2], ids=["concepto", "agrupador"])
def test_el_renglon_sin_insumos_dice_que_su_explosion_esta_vacia(compras, presupuesto, opus_id):
    html = _pantalla(compras, presupuesto, opus_id)

    assert texto(elemento(html, "[data-explosion-sin-insumos]")) == SIN_INSUMOS.format(2)
    assert "data-sin-explosion" not in html
    assert "no está en la versión" not in html
    _sin_opciones_ni_acciones(html)
    # El control: el muro del Edificio 1 sí trae insumos, con sus opciones, acciones y total.
    con_insumos = _pantalla(compras, presupuesto, MURO_DEL_1)
    assert "data-explosion-sin-insumos" not in con_insumos
    for marca in ("data-opciones", "data-exportar-a-excel", "data-imprimir"):
        assert marca in con_insumos
    assert muestra_monto(elemento(con_insumos, "[data-total-a-salario-real]"), "4536.00")


@pytest.mark.parametrize("opus_id", [MURO_DEL_2, MUROS_DEL_2], ids=["concepto", "agrupador"])
def test_la_hoja_de_impresion_dice_lo_mismo_y_el_excel_lleva_a_la_pantalla(
    compras, presupuesto, opus_id
):
    impresa = _impresa(compras, presupuesto, opus_id)
    excel = compras.get(_url("explosion_excel", presupuesto, opus_id) + "?tipos=2")

    assert texto(elemento(impresa, "[data-explosion-sin-insumos]")) == SIN_INSUMOS.format(2)
    assert "no está en la versión" not in impresa
    assert "data-total" not in impresa
    assert excel.status_code == 302
    assert excel["Location"] == _url("explosion", presupuesto, opus_id) + "?tipos=2"
    # El control: en la versión 1 el mismo renglón sí trae insumos, con su total.
    en_la_1 = _impresa(compras, presupuesto, opus_id, "?version=1")
    assert "data-explosion-sin-insumos" not in en_la_1
    assert "data-total" in en_la_1


def test_en_una_version_anterior_el_aviso_dice_su_numero(compras, presupuesto, obra):
    """La versión 3 regresa los muros del sintético, con insumos: vista en la versión 2, que ya no
    es la vigente, la explosión del muro sin análisis dice la 2."""
    publicar_sintetico(obra)

    html = _pantalla(compras, presupuesto, MURO_DEL_2, "?version=2")
    impresa = _impresa(compras, presupuesto, MURO_DEL_2, "?version=2")

    assert texto(elemento(html, "[data-explosion-sin-insumos]")) == SIN_INSUMOS.format(2)
    assert texto(elemento(impresa, "[data-explosion-sin-insumos]")) == SIN_INSUMOS.format(2)
    # El control: en la vigente, la 3, el mismo muro trae insumos.
    vigente = _pantalla(compras, presupuesto, MURO_DEL_2)
    assert "data-explosion-sin-insumos" not in vigente
    assert "data-total" in vigente


def test_el_renglon_sin_insumos_no_dice_de_que_partida_de_control_es(compras, presupuesto, obra):
    """Como la división, sin insumos se salta la marca de su partida de control: «Muros» del
    Edificio 2 (11) es partida, y su muro sin análisis no la nombra."""
    control = crear_usuario("control-sin-insumos")
    asignar(control, "control-de-obra", obra)
    elegidas = [renglon_de_opus(presupuesto, i) for i in (MUROS_DEL_2, MUROS_DEL_1)]
    partidas.elegir(control, presupuesto, elegidas)

    html = _pantalla(compras, presupuesto, MURO_DEL_2)

    assert texto(elemento(html, "[data-explosion-sin-insumos]")) == SIN_INSUMOS.format(2)
    assert "data-partida-de-la-explosion" not in html
    # El control: el muro del Edificio 1, con insumos, sí dice de qué partida es.
    con_insumos = _pantalla(compras, presupuesto, MURO_DEL_1)
    marca = texto(elemento(con_insumos, "[data-partida-de-la-explosion]"))
    assert marca.startswith("En la partida de control Muros")


def test_el_renglon_que_no_esta_en_la_version_sigue_diciendo_que_no_esta(compras, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())

    html = _pantalla(compras, presupuesto, MUROS_DEL_3)
    impresa = _impresa(compras, presupuesto, MUROS_DEL_3)
    excel = compras.get(_url("explosion_excel", presupuesto, MUROS_DEL_3))

    assert texto(elemento(html, "[data-sin-explosion]")) == NO_ESTA.format(2)
    assert texto(elemento(impresa, "[data-sin-explosion]")) == NO_ESTA.format(2)
    assert "data-explosion-sin-insumos" not in html + impresa
    _sin_opciones_ni_acciones(html)
    assert excel["Location"] == _url("explosion", presupuesto, MUROS_DEL_3)
    # El control: en la versión 1 sí está, con su total.
    en_la_1 = _pantalla(compras, presupuesto, MUROS_DEL_3, "?version=1")
    assert "data-sin-explosion" not in en_la_1
    assert "data-total" in en_la_1
