"""Compras liga a mano una factura que sustituye a una ligada justo cuando, al subirla, se liga
sola (#457): las dos toman los candados en el orden del ADR 0010, el pedido y luego la factura,
así que la segunda espera a la primera y ya no la encuentra por ligar.

La subida se detiene ya consultado el estatus en el SAT (`facturas.revisar_estatus`), con la
factura guardada y por ligar; ligar se detiene con el candado del pedido ya tomado
(`pedidos.bloquear`). Al soltar la subida, espera ese candado; al soltar ligar, liga y termina, y
la subida ya no la liga sola.
"""

import pytest

from compras import facturas, pedidos
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests import test_cuadre as base
from compras.tests.cfdis import factura_por, uuid_de_la_factura
from cuentas.models import Cambio
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

g, admin, demo, rosales = base.g, base.admin, base.demo, base.rosales


def test_ligarla_a_mano_mientras_se_liga_sola_la_deja_ligada_una_vez_sin_deadlock(
    monkeypatch, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (vieja,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))
    sustituta = factura_por(2, "1400.00", "224.00", relaciona=(("04", vieja.uuid),))

    ya_consultada = hilos.detener(monkeypatch, facturas, "revisar_estatus")
    con_el_pedido = hilos.detener(monkeypatch, pedidos, "bloquear")

    sube = hilos.en_otro_hilo(lambda: facturas.subir(admin, [("A2.xml", sustituta)]))
    ya_consultada.esperar()  # guardada y por ligar; aún no se liga sola
    nueva = Comprobante.objects.get(uuid=uuid_de_la_factura(2))
    assert nueva.situacion == SituacionDeLaFactura.POR_LIGAR

    liga = hilos.en_otro_hilo(lambda: facturas.ligar(g.compras, nueva, pedido))
    con_el_pedido.esperar()  # ligar ya tiene el candado del pedido
    ya_consultada.soltar()
    hilos.esperan_un_candado(1)  # la subida espera el candado del pedido
    con_el_pedido.soltar()

    (resultado,) = sube.resultado()
    liga.resultado()  # sin error: ninguna de las dos se aborta

    nueva.refresh_from_db()
    assert (nueva.situacion, nueva.pedido, nueva.decidida_por) == (
        SituacionDeLaFactura.LIGADA,
        pedido,
        g.compras,
    )
    assert resultado.motivo == ""  # ya la había ligado compras: no se ligó sola
    descripciones = list(
        Cambio.objects.filter(detalle__factura=nueva.pk).values_list("descripcion", flat=True)
    )
    assert descripciones == [
        "Ligó la factura A2 de María Rosales Gómez al pedido COD-1 de Bosques Arboleda."
    ]
