"""El SKU recordado (spec #86, ticket #87): el último SKU escrito para un proveedor, una clave de
insumo, su unidad de Opus y el nombre de la unidad en que se pide, sin su factor. Vale en todas las
obras cuyo insumo tiene esa clave.

Caso base: en Bosques Arboleda la arena del sintético es varilla (ACE-038) en TON, con «1 PZA =
0.00672 TON». Proveedor A y Proveedor B.
"""

from decimal import Decimal as D

import pytest

from almacen import unidades
from compras import proveedores, skus
from compras.models import SkuRecordado
from compras.tests.utiles import arboleda, corregir_el_factor
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db


def con_clave(g, del_sintetico: str, clave: str) -> Insumo:
    """El insumo `del_sintetico` de la obra de `g`, ahora con `clave` y en TON."""
    Insumo.objects.filter(obra=g.obra, clave=del_sintetico).update(clave=clave, unidad="TON")
    return g.insumo(clave)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def varilla(g):
    return con_clave(g, "MAT-ARE", "ACE-038")


@pytest.fixture
def pza(g, varilla):
    return unidades.definir(g.compras, varilla, "PZA", D("0.00672"))


@pytest.fixture
def proveedor_a(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor A")


@pytest.fixture
def proveedor_b(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Proveedor B")


def test_se_lee_por_proveedor_clave_y_unidad(proveedor_a, proveedor_b, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"
    assert skus.recordado(proveedor_a, varilla, "TON") == ""
    assert skus.recordado(proveedor_b, varilla, "PZA") == ""


def test_vale_en_otra_obra_cuyo_insumo_tiene_la_clave(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    varilla_de_la_otra = con_clave(otra, "MAT-ARE", "ACE-038")

    assert skus.recordado(proveedor_a, varilla_de_la_otra, "PZA") == "VAR-38"


def test_en_la_otra_obra_otra_clave_no_lo_lee(proveedor_a, varilla, pza):
    # Control de la prueba anterior: lo que la otra obra lee sale de la clave, no de la obra.
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    otra = arboleda(obra="Bosques Encino", sufijo="-encino")
    cemento_de_la_otra = con_clave(otra, "MAT-CEM", "CEM-50")

    assert skus.recordado(proveedor_a, cemento_de_la_otra, "PZA") == ""


def test_se_lee_con_el_nombre_como_lo_toma_el_catalogo(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    assert skus.recordado(proveedor_a, varilla, "pza.") == "VAR-38"


def test_corregir_el_factor_de_la_unidad_no_lo_pierde(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    corregir_el_factor(pza, "0.0068")

    assert pza.factor == D("0.0068")
    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"


def test_guardar_otro_encima_lo_reemplaza_y_queda_uno_solo(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    skus.recordar(proveedor_a, varilla, "PZA", "VAR-038")

    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-038"
    assert SkuRecordado.objects.filter(proveedor=proveedor_a).count() == 1


def test_el_mismo_sku_en_dos_claves_del_mismo_proveedor(g, proveedor_a, varilla, pza):
    varilla_b = con_clave(g, "MAT-CEM", "ACE-038B")

    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")
    skus.recordar(proveedor_a, varilla_b, "PZA", "VAR-38")

    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"
    assert skus.recordado(proveedor_a, varilla_b, "PZA") == "VAR-38"


def test_en_la_unidad_de_opus_tambien_se_recuerda(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "TON", "VAR-38-T")
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    assert skus.recordado(proveedor_a, varilla, "TON") == "VAR-38-T"
    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"


def test_un_sku_vacio_no_borra_el_recordado(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "VAR-38")

    skus.recordar(proveedor_a, varilla, "PZA", "  ")

    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"


def test_se_guarda_sin_los_espacios_de_los_lados(proveedor_a, varilla, pza):
    skus.recordar(proveedor_a, varilla, "PZA", "  VAR-38 ")

    assert skus.recordado(proveedor_a, varilla, "PZA") == "VAR-38"
