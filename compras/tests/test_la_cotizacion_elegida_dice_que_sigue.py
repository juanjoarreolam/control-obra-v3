"""Lo que dicen de la cotización elegida las pantallas por las que se arma un pedido: si venció, la
lista de Cotizaciones y el pedido nuevo lo avisan (y no lo impiden); si no, «Listo para pedir a …»
lleva al pedido nuevo de ese proveedor a quien edita pedidos."""

import datetime
from decimal import Decimal as D

import pytest
from django.template.defaultfilters import date as como_en_pantalla
from django.urls import reverse
from django.utils import timezone

from compras import cotizaciones, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import (
    ahora_solo_con,
    arboleda,
    clave_en_el_pedido_nuevo,
    constructora_robledo,
    requisitar,
)
from cuentas.acciones import Accion
from tests.elementos import elemento, elementos, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db


def _dia(dias: int) -> datetime.date:
    return timezone.localdate() + datetime.timedelta(days=dias)


def _ayer() -> str:
    return como_en_pantalla(_dia(-1), "j M Y")


@pytest.fixture
def g():
    """Por pedir, cemento y arena de Muros E1; Cemex los cotizó en dos cotizaciones: la del cemento
    venció ayer y la de la arena vale hasta hoy."""
    g = arboleda()
    requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.muros(1), "MAT-ARE", "0.8"))
    g.cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    for clave, precio, vigencia in (("MAT-CEM", "195", _dia(-1)), ("MAT-ARE", "380", _dia(0))):
        cotizaciones.capturar(
            g.compras,
            g.obra,
            g.cemex,
            [Precio(g.insumo(clave), D(precio))],
            fecha=_dia(-30),
            condiciones=Condiciones(vigencia=vigencia),
        )
    return g


def _del_proveedor(client, g) -> dict[str, str]:
    """La última columna de «Por pedir», por insumo."""
    pantalla = client.get(reverse("compras:cotizaciones", args=[g.obra.pk])).text
    return {
        nombre: elemento(renglon, "[data-del-proveedor]")
        for renglon in elementos(pantalla, "[data-pendiente]")
        for nombre in ("Cemento gris", "Arena")
        if nombre in renglon
    }


def _nuevo(g) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={g.cemex.pk}"


def test_la_lista_avisa_que_la_cotizacion_elegida_vencio_en_lugar_de_listo_para_pedir(client, g):
    client.force_login(g.compras)

    dice = _del_proveedor(client, g)

    assert texto(dice["Cemento gris"]) == f"Elegido: Cemex · venció el {_ayer()}"
    # Control: la que vale hasta hoy no ha vencido.
    assert texto(dice["Arena"]) == "Listo para pedir a Cemex"


def test_listo_para_pedir_lleva_al_pedido_nuevo_de_ese_proveedor(client, g):
    client.force_login(g.compras)
    liga = f'href="{_nuevo(g)}"'

    assert liga in _del_proveedor(client, g)["Arena"]
    comparativo = client.get(
        reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-ARE").pk])
    ).text
    assert liga in elemento(comparativo, "[data-listo-para-pedir]")
    assert "Pedido a Cemex" in client.get(_nuevo(g)).text


def test_quien_no_edita_pedidos_lee_listo_para_pedir_sin_liga(client, g):
    ahora_solo_con(g.compras, g.obra, Accion.VER_PEDIDOS)
    client.force_login(g.compras)

    en_la_lista = _del_proveedor(client, g)["Arena"]
    comparativo = elemento(
        client.get(reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-ARE").pk])).text,
        "[data-listo-para-pedir]",
    )

    for dice in (en_la_lista, comparativo):
        assert texto(dice) == "Listo para pedir a Cemex"
        assert "<a" not in dice


def test_sin_nada_por_pedir_el_comparativo_no_lleva_a_un_pedido_vacio(client, g):
    constructora_robledo()
    client.force_login(g.compras)
    comparativo = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-ARE").pk])
    # Control: con algo por pedir sí hay liga.
    assert "<a" in elemento(client.get(comparativo).text, "[data-listo-para-pedir]")
    _pedir_todo(client, g)

    assert "<a" not in elemento(client.get(comparativo).text, "[data-listo-para-pedir]")


def _pedir_todo(client, g) -> Pedido:
    pantalla = client.get(_nuevo(g)).text
    client.post(_nuevo(g), como_datos(lo_que_manda(pantalla, "[data-enviar-una-vez]")))
    return Pedido.objects.get()


def test_el_pedido_nuevo_avisa_bajo_el_insumo_que_su_cotizacion_vencio_y_no_lo_impide(client, g):
    constructora_robledo()
    client.force_login(g.compras)

    pantalla = client.get(_nuevo(g)).text

    def _del_insumo(clave: str) -> tuple[str, str]:
        en_el_formulario = clave_en_el_pedido_nuevo(g.insumo(clave))
        return (
            elemento(pantalla, f"[data-de-insumo={en_el_formulario}]"),
            elemento(pantalla, f"[data-insumo={en_el_formulario}]"),
        )

    detalle, en_la_lista = _del_insumo("MAT-CEM")
    assert texto(elemento(detalle, "[data-cotizacion-vencida]")) == (
        f"La cotización venció el {_ayer()}: confirma el precio con el proveedor."
    )
    assert texto(elemento(en_la_lista, "[data-vencio]")) == "Cotización vencida"
    # Control: la arena, con su cotización vigente hasta hoy, no avisa.
    detalle, en_la_lista = _del_insumo("MAT-ARE")
    assert "380.00" in en_la_lista
    assert "data-cotizacion-vencida" not in detalle
    assert "data-vencio" not in en_la_lista

    assert _pedir_todo(client, g).estado == EstadoDePedido.EMITIDO
