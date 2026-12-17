"""El SKU recordado al renombrar una unidad del catálogo (#91): el SKU recordado reconoce la unidad
por su nombre (spec #86), así que renombrar un nombre del catálogo (`almacen.unidades.renombrar`)
lleva consigo los SKU recordados con él, en todas las obras y para todos los proveedores.

Caso base: en Bosques Arboleda la varilla corrugada (ACE-038) va en TON, con «1 Pieza = 0.00672 TON»
y «1 Saco = 0.05 TON». R-1 pide 10 Pieza de varilla para los muros del edificio 1 y el Proveedor A
la cotiza a 95 la Pieza.
"""

from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import cotizaciones, pedidos, proveedores, skus
from compras.cotizaciones import Precio
from compras.models import SkuRecordado
from compras.tests.utiles import arboleda, requisitar, varilla_y_cemento_del_sku
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db


def en_ton(insumo: Insumo) -> Insumo:
    Insumo.objects.filter(pk=insumo.pk).update(unidad="TON")
    insumo.refresh_from_db()
    return insumo


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def varilla(g):
    varilla, _ = varilla_y_cemento_del_sku(g)
    return en_ton(varilla)


@pytest.fixture
def pieza(g, varilla):
    return unidades.definir(g.compras, varilla, "Pieza", D("0.00672"))


@pytest.fixture
def saco(g, varilla):
    return unidades.definir(g.compras, varilla, "Saco", D("0.05"))


@pytest.fixture
def proveedor_a(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor A")


@pytest.fixture
def proveedor_b(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor B")


def test_el_siguiente_pedido_nuevo_trae_el_sku_con_el_nombre_nuevo(g, proveedor_a, varilla, pieza):
    requisitar(g, (g.muros(1), "ACE-038", "10", pieza))
    cotizaciones.capturar(g.compras, g.obra, proveedor_a, [Precio(varilla, D("95"), pieza)])
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    assert [r.sku for r in pedidos.propuesta(g.obra, proveedor_a)] == ["VAR-38"]

    unidades.renombrar(pieza.del_catalogo, "Pza")

    propuesta = pedidos.propuesta(g.obra, proveedor_a)
    assert [r.unidad for r in propuesta] == ["Pza"]
    assert [r.sku for r in propuesta] == ["VAR-38"]


def test_vale_desde_otra_obra_cuyo_insumo_tiene_la_clave(g, proveedor_a, varilla, pieza):
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    varilla_de_la_otra = en_ton(varilla_y_cemento_del_sku(otra)[0])

    unidades.renombrar(pieza.del_catalogo, "Pza")

    assert skus.recordado(proveedor_a, varilla_de_la_otra, "Pza") == "VAR-38"


def test_cada_proveedor_conserva_el_suyo(proveedor_a, proveedor_b, varilla, pieza):
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    skus.recordar(proveedor_b, varilla, "Pieza", "VB-1")

    unidades.renombrar(pieza.del_catalogo, "Pza")

    assert skus.recordado(proveedor_a, varilla, "Pza") == "VAR-38"
    assert skus.recordado(proveedor_b, varilla, "Pza") == "VB-1"


def test_otra_clave_en_la_misma_unidad_tambien_lo_conserva(g, proveedor_a, varilla, pieza):
    cemento = en_ton(g.insumo("CEM-50"))
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    skus.recordar(proveedor_a, cemento, "Pieza", "CEM-P")

    unidades.renombrar(pieza.del_catalogo, "Pza")

    assert skus.recordado(proveedor_a, cemento, "Pza") == "CEM-P"


def test_otra_unidad_y_la_de_opus_no_cambian(proveedor_a, varilla, pieza, saco):
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    skus.recordar(proveedor_a, varilla, "Saco", "VS-50")
    skus.recordar(proveedor_a, varilla, "TON", "VT-1")

    unidades.renombrar(pieza.del_catalogo, "Pza")

    assert skus.recordado(proveedor_a, varilla, "Pza") == "VAR-38"  # control positivo
    assert skus.recordado(proveedor_a, varilla, "Saco") == "VS-50"
    assert skus.recordado(proveedor_a, varilla, "TON") == "VT-1"
    assert skus.recordado(proveedor_a, varilla, "Pieza") == ""  # se movió, no se copió


def test_un_renombre_rechazado_no_toca_ningun_sku(proveedor_a, proveedor_b, varilla, pieza, saco):
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    skus.recordar(proveedor_b, varilla, "Pieza", "VB-1")
    skus.recordar(proveedor_a, varilla, "Saco", "VS-50")
    antes = sorted(SkuRecordado.objects.values_list("proveedor", "unidad_normalizada", "sku"))

    with pytest.raises(unidades.UnidadRechazada):
        unidades.renombrar(pieza.del_catalogo, "Saco")

    assert sorted(SkuRecordado.objects.values_list("proveedor", "unidad_normalizada", "sku")) == (
        antes
    )
    assert skus.recordado(proveedor_a, varilla, "Pieza") == "VAR-38"


def test_cambiar_solo_como_se_escribe_lo_conserva(proveedor_a, varilla, pieza):
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")

    unidades.renombrar(pieza.del_catalogo, "PIEZA")

    assert skus.recordado(proveedor_a, varilla, "PIEZA") == "VAR-38"


def _los_cuatro(g, proveedor_a, proveedor_b, varilla) -> Insumo:
    """Los recordados de los casos del aviso directo; devuelve el cemento, en TON."""
    cemento = en_ton(g.insumo("CEM-50"))
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    skus.recordar(proveedor_b, varilla, "Pieza", "VB-1")
    skus.recordar(proveedor_a, cemento, "Pieza", "CEM-P")
    skus.recordar(proveedor_a, varilla, "Saco", "VS-50")
    return cemento


def test_avisar_un_renombre_al_mismo_nombre_no_borra_ninguno(g, proveedor_a, proveedor_b, varilla):
    """La regla vive en el aviso y no en quien llama: hoy el catálogo solo avisa si cambia el
    nombre normalizado, pero un aviso de «PIEZA» a «PIEZA» no debe borrar nada."""
    cemento = _los_cuatro(g, proveedor_a, proveedor_b, varilla)

    skus.al_renombrar_la_unidad("PIEZA", "PIEZA")

    assert skus.recordado(proveedor_a, varilla, "Pieza") == "VAR-38"
    assert skus.recordado(proveedor_b, varilla, "Pieza") == "VB-1"
    assert skus.recordado(proveedor_a, cemento, "Pieza") == "CEM-P"
    assert skus.recordado(proveedor_a, varilla, "Saco") == "VS-50"
    assert SkuRecordado.objects.count() == 4


def test_avisar_un_renombre_a_otro_nombre_los_mueve(g, proveedor_a, proveedor_b, varilla):
    cemento = _los_cuatro(g, proveedor_a, proveedor_b, varilla)

    skus.al_renombrar_la_unidad("PIEZA", "PZA")

    assert skus.recordado(proveedor_a, varilla, "Pza") == "VAR-38"
    assert skus.recordado(proveedor_b, varilla, "Pza") == "VB-1"
    assert skus.recordado(proveedor_a, cemento, "Pza") == "CEM-P"
    assert skus.recordado(proveedor_a, varilla, "Pieza") == ""
    assert skus.recordado(proveedor_b, varilla, "Pieza") == ""
    assert skus.recordado(proveedor_a, cemento, "Pieza") == ""
    assert skus.recordado(proveedor_a, varilla, "Saco") == "VS-50"


def test_si_ya_hay_uno_con_el_nombre_nuevo_se_conserva_ese(g, proveedor_a, varilla, pieza):
    """Choque de la llave única: lo recordado en la unidad de Opus TON sigue guardado cuando la
    publicación cambia la unidad de Opus de la varilla (ningún insumo queda en TON), así que «Ton»
    sale del catálogo y renombrar «Pieza» a «Ton» se permite. Queda el que ya tenía el nombre."""
    skus.recordar(proveedor_a, varilla, "TON", "VT-1")
    skus.recordar(proveedor_a, varilla, "Pieza", "VAR-38")
    Insumo.objects.filter(unidad="TON").update(unidad="KG")

    unidades.renombrar(pieza.del_catalogo, "Ton")

    assert list(
        SkuRecordado.objects.filter(proveedor=proveedor_a, clave="ACE-038").values_list(
            "unidad_de_opus_normalizada", "unidad_normalizada", "sku"
        )
    ) == [("TON", "TON", "VT-1")]
