"""Lo que llega de una requisición lo valúa el almacén (`almacen.libro`, ADR 0016): lo comprado de
su cuadre es lo recibido menos lo devuelto al proveedor, a la cantidad por el precio del pedido
sin IVA convertido a la unidad de Opus, sin redondear a centavos. Lo recibido valuado de compras
(`recepciones.valuado`) no lo lleva (spec #94).

Mismo pedido que en `test_recepciones`: cemento requisitado para «Muros» del Edificio 1 y pedido
en kilos («1 kilo = 0.02 bulto»).
"""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from almacen import libro
from compras import devoluciones, recepciones
from compras.tests import test_recepciones as base
from compras.tests.utiles import pedido_de_cemento_en_kilos

pytestmark = pytest.mark.django_db

g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)


def test_lo_comprado_es_lo_recibido_menos_lo_devuelto_al_precio_del_pedido(
    g, almacenista, cemex, robledo, foto
):
    cemento = pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.10")
    (kilos,) = cemento.renglones.all()
    recepcion = recepciones.recibir(
        almacenista, cemento, {kilos: D("500")}, ficha_de_la_foto=foto(cemento)
    )
    devoluciones.devolver(
        almacenista, recepcion, {recepcion.renglones.get(): D("100")}, motivo="Rotos"
    )

    assert libro.cuadre(g.obra, timezone.localdate()).comprado == D("1640")


def test_lo_comprado_no_se_redondea_a_centavos(g, almacenista, cemex, robledo, foto):
    # 3 kilos son 0.06 bultos, a 206.17 el bulto (4.1234 el kilo): 12.3702.
    cemento = pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4.1234")
    (kilos,) = cemento.renglones.all()
    recepciones.recibir(almacenista, cemento, {kilos: D("3")}, ficha_de_la_foto=foto(cemento))

    assert libro.cuadre(g.obra, timezone.localdate()).comprado == D("12.3702")
