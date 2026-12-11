"""El SKU al crear el pedido (spec #86, ticket #88), en la operación (`pedidos.crear`): copia el
SKU de cada renglón, sin espacios a los lados, y lo vuelve el recordado de su proveedor, su insumo y
su unidad (`compras.skus`) si no está vacío; uno vacío no lo borra y un artículo de la bolsa no se
recuerda. La propuesta (`pedidos.propuesta`) lo trae ya escrito. Todos los renglones de un insumo
del pedido llevan el mismo, de 60 caracteres a lo más.

Caso base: en Bosques Arboleda la varilla corrugada (ACE-038) va en TON, con «1 PZA = 0.00672 TON».
R-1 y R-2 piden 10 PZA de varilla cada una, para los muros de los edificios 1 y 2; Cemex la cotiza a
95 la PZA.
"""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, skus
from compras.cotizaciones import Precio
from compras.models import Pedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    requisitar,
    varilla_en_ton_con_pza,
)
from obras.tests.utiles import crear_administrador

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    return g


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def varilla(g, cemex):
    varilla, _, pza = varilla_en_ton_con_pza(g)
    requisitar(g, (g.muros(1), "ACE-038", "10", pza))
    requisitar(g, (g.muros(2), "ACE-038", "10", pza))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(varilla, D("95"), pza)])
    return varilla


def _con_sku(propuesta, sku: str | None) -> list:
    return [replace(renglon, sku=sku) for renglon in propuesta]


def _crear(g, cemex, robledo, renglones, **opciones) -> Pedido:
    return pedidos.crear(g.compras, g.obra, cemex, robledo, renglones, **opciones)


def test_copia_el_sku_sin_espacios_a_cada_renglon_y_lo_recuerda(g, cemex, robledo, varilla):
    propuesta = pedidos.propuesta(g.obra, cemex)
    assert [r.sku for r in propuesta] == ["", ""]  # nada recordado aún

    pedido = _crear(g, cemex, robledo, _con_sku(propuesta, "  VAR-38 "))

    assert sorted(pedido.renglones.values_list("sku", flat=True)) == ["VAR-38", "VAR-38"]
    assert skus.recordado(cemex, varilla, "PZA") == "VAR-38"


def test_la_propuesta_trae_el_recordado(g, cemex, robledo, varilla):
    skus.recordar(cemex, varilla, "PZA", "VAR-38")

    assert [r.sku for r in pedidos.propuesta(g.obra, cemex)] == ["VAR-38", "VAR-38"]


def test_otro_sku_reemplaza_el_recordado(g, cemex, robledo, varilla):
    skus.recordar(cemex, varilla, "PZA", "VAR-38")

    _crear(g, cemex, robledo, _con_sku(pedidos.propuesta(g.obra, cemex), "VAR-038"))

    assert skus.recordado(cemex, varilla, "PZA") == "VAR-038"


def test_un_sku_vacio_no_borra_el_recordado(g, cemex, robledo, varilla):
    skus.recordar(cemex, varilla, "PZA", "VAR-38")

    pedido = _crear(g, cemex, robledo, _con_sku(pedidos.propuesta(g.obra, cemex), " "))

    assert set(pedido.renglones.values_list("sku", flat=True)) == {""}
    assert skus.recordado(cemex, varilla, "PZA") == "VAR-38"


def test_un_sku_none_es_vacio_y_no_borra_el_recordado(g, cemex, robledo, varilla):
    """Como el motivo del excedente, un SKU None (solo por la operación: el formulario manda
    texto) se lee vacío: el pedido sale sin SKU y lo recordado sigue."""
    skus.recordar(cemex, varilla, "PZA", "VAR-38")

    pedido = _crear(g, cemex, robledo, _con_sku(pedidos.propuesta(g.obra, cemex), None))

    assert set(pedido.renglones.values_list("sku", flat=True)) == {""}
    assert skus.recordado(cemex, varilla, "PZA") == "VAR-38"


def test_un_articulo_de_la_bolsa_lleva_su_sku_y_no_se_recuerda(g, cemex, robledo, varilla):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    renglon = pedidos.Renglon(guantes, D("1"), D("85"), sku="GU-10")

    pedido = _crear(g, cemex, robledo, [renglon])

    assert list(pedido.renglones.values_list("sku", flat=True)) == ["GU-10"]
    de_los_guantes = [r for r in pedidos.propuesta(g.obra, cemex) if r.fila == guantes]
    assert [r.sku for r in de_los_guantes] == [""]


def test_un_sku_de_61_caracteres_se_rechaza_sin_dejar_nada(g, cemex, robledo, varilla):
    propuesta = _con_sku(pedidos.propuesta(g.obra, cemex), "V" * 61)

    with pytest.raises(pedidos.PedidoRechazado, match="a lo más 60 caracteres"):
        _crear(g, cemex, robledo, propuesta)

    assert not Pedido.objects.exists()
    assert skus.recordado(cemex, varilla, "PZA") == ""
    # Control: con 60 se crea.
    assert _crear(g, cemex, robledo, _con_sku(propuesta, "V" * 60)).renglones.count() == 2


def test_dos_sku_en_el_mismo_insumo_del_pedido_se_rechazan(g, cemex, robledo, varilla):
    primero, segundo = pedidos.propuesta(g.obra, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="un solo SKU"):
        _crear(g, cemex, robledo, [replace(primero, sku="VAR-38"), replace(segundo, sku="VAR-038")])

    assert not Pedido.objects.exists()
    # Control: los dos con el mismo (uno con espacios) se crean.
    pedido = _crear(
        g, cemex, robledo, [replace(primero, sku="VAR-38"), replace(segundo, sku=" VAR-38")]
    )
    assert set(pedido.renglones.values_list("sku", flat=True)) == {"VAR-38"}


def test_un_pedido_que_se_rechaza_por_falta_de_motivo_no_cambia_el_recordado(
    g, cemex, robledo, varilla
):
    skus.recordar(cemex, varilla, "PZA", "VAR-38")
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    propuesta = _con_sku(pedidos.propuesta(g.obra, cemex), "VAR-038")

    with pytest.raises(pedidos.SinMotivo):
        _crear(g, cemex, robledo, propuesta)

    assert skus.recordado(cemex, varilla, "PZA") == "VAR-38"
    # Control: con el motivo queda por autorizar y sí lo cambia.
    _crear(g, cemex, robledo, propuesta, motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION)
    assert skus.recordado(cemex, varilla, "PZA") == "VAR-038"
