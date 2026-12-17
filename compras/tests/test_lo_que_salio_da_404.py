"""Un comprobante que salió de la app (ADR 0033, spec #110, ticket #121: su proveedor perdió la
validación) ya no está para nadie: ligarlo, marcarlo «no es de pedido», regresarlo a por ligar,
desligarlo y revisar su estatus contestan 404, como lo que no hay, y no cambian nada. Si salió
mientras la acción esperaba su candado, también: lo vigila
`test_lo_que_sale_mientras_espera_su_candado`. Revisar el estatus no toma candado: si sale
mientras se consulta el SAT, la respuesta no se guarda y tampoco truena.

Los datos son los de `compras.tests.validacion` (`escenario` y `con_comprobantes`): Luis Mora
liga en «Torre Norte», donde están los pedidos de «Cementos del Valle» y de «Aceros del Norte».
"""

import pytest
from django.urls import reverse

from cfdi.memoria import CANCELADO
from compras import facturas, proveedores
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.validacion import con_comprobantes, escenario
from cuentas.models import Cambio

pytestmark = pytest.mark.django_db


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.c = con_comprobantes(g)
    return g


# La pestaña de la bandeja de cada situación: sin pestaña, la bandeja abre en «Pedidos por
# facturar», sin detalle de ninguna factura.
_PESTANAS = {
    SituacionDeLaFactura.POR_LIGAR: "por_ligar",
    SituacionDeLaFactura.LIGADA: "ligadas",
    SituacionDeLaFactura.NO_ES_DE_PEDIDO: "no_son_de_pedido",
}


def _abre_la_factura(client, g, factura) -> None:
    """Luis Mora tiene abierta la factura en la bandeja, en la pestaña de su situación."""
    client.force_login(g.luis)
    factura.refresh_from_db()
    respuesta = client.get(
        reverse("compras:facturas"),
        {
            "empresa": factura.empresa_id,
            "pestana": _PESTANAS[factura.situacion],
            "factura": factura.pk,
        },
    )
    assert respuesta.status_code == 200
    assert respuesta.context["elegida"] == factura


def _sale(g) -> None:
    """Ana Ruiz le quita la validación a «Cementos del Valle»: sus comprobantes salen."""
    assert proveedores.quitar_la_validacion(g.ana, g.cementos) is not None
    assert not Comprobante.objects.filter(rfc_emisor=g.cementos.rfc).exists()


def _accion(client, nombre: str, factura, **datos):
    return client.post(reverse(f"compras:{nombre}", args=[factura.pk]), datos)


def _ligo_algo() -> bool:
    return Cambio.objects.filter(descripcion__startswith="Ligó").exists()


def test_ligar_una_factura_que_salio_mientras_la_tenia_abierta_da_404(client, g):
    _abre_la_factura(client, g, g.c.a1)
    _sale(g)

    respuesta = _accion(client, "ligar_factura", g.c.a1, pedido=g.c.pedido_de_alfa.pk)

    assert respuesta.status_code == 404
    assert not _ligo_algo()
    # Control: la de Aceros del Norte, que sigue en la app, se liga como siempre.
    otra = _accion(client, "ligar_factura", g.c.a21, pedido=g.c.pedido_de_aceros.pk)
    assert otra.status_code == 302
    g.c.a21.refresh_from_db()
    assert (g.c.a21.situacion, g.c.a21.pedido) == (
        SituacionDeLaFactura.LIGADA,
        g.c.pedido_de_aceros,
    )


def test_marcar_no_es_de_pedido_una_factura_que_salio_da_404(client, g):
    _abre_la_factura(client, g, g.c.a1)
    _sale(g)

    assert _accion(client, "marcar_factura", g.c.a1).status_code == 404
    # Control: la de Aceros del Norte se marca.
    assert _accion(client, "marcar_factura", g.c.a22).status_code == 302
    g.c.a22.refresh_from_db()
    assert g.c.a22.situacion == SituacionDeLaFactura.NO_ES_DE_PEDIDO


def test_regresar_a_por_ligar_una_marcada_que_salio_da_404(client, g):
    _abre_la_factura(client, g, g.c.a2)
    facturas.marcar(g.luis, g.c.a22)
    _sale(g)

    assert _accion(client, "regresar_factura", g.c.a2).status_code == 404
    # Control: la de Aceros del Norte, marcada, regresa.
    assert _accion(client, "regresar_factura", g.c.a22).status_code == 302
    g.c.a22.refresh_from_db()
    assert g.c.a22.situacion == SituacionDeLaFactura.POR_LIGAR


def test_desligar_una_que_otra_persona_desligo_y_luego_salio_da_404(client, g):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    _abre_la_factura(client, g, g.c.a1)
    facturas.desligar(g.luis, g.c.a1, g.c.pedido_de_alfa)  # otra ventana la desliga
    _sale(g)

    alfa = g.c.pedido_de_alfa.pk
    assert _accion(client, "desligar_factura", g.c.a1, pedido=alfa).status_code == 404
    # Control: la de Aceros del Norte, ligada, se desliga.
    facturas.ligar(g.luis, g.c.a21, g.c.pedido_de_aceros)
    aceros = g.c.pedido_de_aceros.pk
    assert _accion(client, "desligar_factura", g.c.a21, pedido=aceros).status_code == 302
    g.c.a21.refresh_from_db()
    assert g.c.a21.situacion == SituacionDeLaFactura.POR_LIGAR


def test_revisar_el_estatus_de_una_factura_que_salio_da_404(client, g):
    _abre_la_factura(client, g, g.c.a1)
    _sale(g)

    assert _accion(client, "revisar_estatus_de_la_factura", g.c.a1).status_code == 404
    # Control: la de Aceros del Norte se revisa.
    assert _accion(client, "revisar_estatus_de_la_factura", g.c.a21).status_code == 302


def test_revisar_el_estatus_de_una_que_sale_mientras_se_consulta_el_sat_no_truena(
    client, g, sat_en_memoria, monkeypatch
):
    _abre_la_factura(client, g, g.c.a1)
    consultas = len(sat_en_memoria.expresiones)
    consultar = sat_en_memoria.consultar

    def sale_y_responde(expresion, tiempo_limite):
        _sale(g)  # mientras el SAT contesta, Ana Ruiz quita la validación
        return consultar(expresion, tiempo_limite)

    monkeypatch.setattr(sat_en_memoria, "consultar", sale_y_responde)

    respuesta = _accion(client, "revisar_estatus_de_la_factura", g.c.a1)

    # La respuesta del SAT ya no tiene dónde guardarse y no es un error: vuelve a la bandeja,
    # donde la factura ya no está.
    assert respuesta.status_code == 302
    assert client.get(respuesta.url).status_code == 404
    assert len(sat_en_memoria.expresiones) == consultas + 1
    assert not Comprobante.objects.filter(rfc_emisor=g.cementos.rfc).exists()
    # Control: la de Aceros del Norte, que sigue en la app, guarda lo que el SAT contesta.
    monkeypatch.setattr(sat_en_memoria, "consultar", consultar)
    sat_en_memoria.responder(g.c.a21.uuid, CANCELADO)
    assert _accion(client, "revisar_estatus_de_la_factura", g.c.a21).status_code == 302
    g.c.a21.refresh_from_db()
    assert g.c.a21.estado == "Cancelado"
