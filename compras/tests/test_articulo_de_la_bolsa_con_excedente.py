"""Pedir de más un artículo de la bolsa (spec #78, ticket #83): la misma regla que un insumo, en
la bolsa de la obra y en la de indirectos. El artículo es un solo renglón: su total no tiene tope,
pero lo que pasa de lo por pedir es excedente y pide un motivo. Al cancelar el pedido, el
artículo vuelve a quedar por pedir solo con lo que se pidió en él; lo comprometido de la bolsa
cuenta todo lo pedido.

El caso: el residente pide 10 PZA de «Conectores de cobre», que Cemex cotiza a $100.00; compras
pide 12."""

import dataclasses
from decimal import Decimal as D

import pytest

from compras import bolsa, comprometido, cotizaciones, pedidos
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo, EstadoDeRenglon, Pedido
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, clave_en_el_pedido_nuevo

pytestmark = pytest.mark.django_db

g, robledo, cemex = nuevo.g, nuevo.robledo, nuevo.cemex

MOTIVO = "Se venden en caja de 12"

BOLSAS = pytest.mark.parametrize("de", [BolsaDelArticulo.OBRA, BolsaDelArticulo.INDIRECTOS])


def _articulo(g, cemex, de: str = BolsaDelArticulo.OBRA) -> ArticuloDeLaBolsa:
    """10 PZA por pedir en la bolsa `de`, cotizadas por Cemex a $100."""
    articulo = bolsa.pedir(g.residente, g.obra, "Conectores de cobre", "PZA", D("10"), bolsa=de)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(articulo, D("100"))])
    return articulo


def _pedir(client, g, cemex, robledo, articulo, total: str, motivo: str = ""):
    """Compras manda el pedido nuevo a Cemex con `total` y `motivo` en los campos del artículo."""
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    clave = clave_en_el_pedido_nuevo(articulo)
    envio = nuevo._envio(
        client,
        url,
        robledo,
        **{f"total-{clave}": total, f"motivo-{clave}": motivo},
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    return client.post(url, envio)


@BOLSAS
def test_se_piden_12_de_10_con_motivo_se_crea_y_el_articulo_queda_pedido(
    client, g, cemex, robledo, de
):
    articulo = _articulo(g, cemex, de)

    respuesta = _pedir(client, g, cemex, robledo, articulo, "12", MOTIVO)

    assert respuesta.status_code == 302
    [renglon] = Pedido.objects.get().renglones.all()
    assert (renglon.cantidad, renglon.excedente, renglon.motivo_del_excedente) == (
        D("12"),
        D("2"),
        MOTIVO,
    )
    articulo.refresh_from_db()
    assert (articulo.estado, articulo.por_pedir) == (EstadoDeRenglon.PEDIDO, D("0"))
    assert articulo.cantidad_pedida == D("10")  # lo pedido en él, no 12


@BOLSAS
def test_se_piden_12_de_10_sin_motivo_se_rechaza(client, g, cemex, robledo, de):
    articulo = _articulo(g, cemex, de)

    respuesta = _pedir(client, g, cemex, robledo, articulo, "12")

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    motivo = f"motivo-{clave_en_el_pedido_nuevo(articulo)}"
    assert list(respuesta.context["form"].errors) == [motivo]
    articulo.refresh_from_db()
    assert (articulo.estado, articulo.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("10"))


def test_se_piden_exactamente_10_sin_motivo_se_crea(client, g, cemex, robledo):
    """El control del de arriba: sin excedente no hace falta motivo."""
    articulo = _articulo(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, articulo, "10")

    assert respuesta.status_code == 302
    [renglon] = Pedido.objects.get().renglones.all()
    assert (renglon.cantidad, renglon.excedente, renglon.motivo_del_excedente) == (
        D("10"),
        D("0"),
        "",
    )


@BOLSAS
def test_crear_con_un_excedente_sin_completar_el_articulo_se_rechaza(g, cemex, robledo, de):
    """El excedente solo va sobre todo lo que falta: 9 PZA con 2 de excedente apartan 7 de las 10
    y el artículo se quedaría corto. El control es el de arriba: 12 con 2 de excedente se crea."""
    articulo = _articulo(g, cemex, de)
    [propuesto] = pedidos.propuesta(g.obra, cemex)
    de_menos = dataclasses.replace(
        propuesto, cantidad=D("9"), excedente=D("2"), motivo_del_excedente=MOTIVO
    )

    with pytest.raises(pedidos.PedidoRechazado, match="excedente sin completar lo por pedir"):
        pedidos.crear(
            g.compras,
            g.obra,
            cemex,
            robledo,
            [de_menos],
            motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
        )

    assert not Pedido.objects.exists()
    articulo.refresh_from_db()
    assert (articulo.estado, articulo.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("10"))


@BOLSAS
def test_al_cancelar_el_pedido_quedan_por_pedir_10_no_12(client, g, cemex, robledo, de):
    articulo = _articulo(g, cemex, de)
    _pedir(client, g, cemex, robledo, articulo, "12", MOTIVO)

    pedidos.cancelar(g.compras, Pedido.objects.get(), "El proveedor ya no lo surte")

    articulo.refresh_from_db()
    assert (articulo.estado, articulo.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("10"))
    assert articulo.cantidad_pedida == D("0")


def test_lo_comprometido_de_la_bolsa_cuenta_los_12_pedidos(client, g, cemex, robledo):
    """12 PZA a $100: $1,200.00 sin IVA; lo apartado del artículo daría $1,000.00."""
    articulo = _articulo(g, cemex)

    _pedir(client, g, cemex, robledo, articulo, "12", MOTIVO)

    assert comprometido.de_la_bolsa_por_articulo(g.obra) == {articulo.pk: D("1200.00")}
    assert bolsa.de(g.obra).comprometido == D("1200.00")


def test_lo_pedido_de_mas_de_indirectos_tampoco_compromete_la_bolsa_de_la_obra(
    client, g, cemex, robledo
):
    """Su lista por artículo sí cuenta los 12; la bolsa de la obra, nada."""
    articulo = _articulo(g, cemex, BolsaDelArticulo.INDIRECTOS)

    _pedir(client, g, cemex, robledo, articulo, "12", MOTIVO)

    por_articulo = comprometido.de_la_bolsa_por_articulo(g.obra, bolsa=BolsaDelArticulo.INDIRECTOS)
    assert por_articulo == {articulo.pk: D("1200.00")}
    assert bolsa.de(g.obra).comprometido == D("0")
