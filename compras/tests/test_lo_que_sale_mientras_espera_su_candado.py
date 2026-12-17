"""Lo que sale de la app mientras una acción espera su candado (ADR 0033 y 0010, spec #110,
ticket #121): quitar la validación toma el proveedor y luego sus facturas, y las borra. Si Luis Mora
pulsa «Ligar», «No es de pedido», «Regresar a por ligar» o «Desligar» sobre una de ellas en ese
momento, su petición espera el candado de la factura; cuando quitar termina, la factura ya no está
y la petición contesta 404, no 500, sin cambiar nada.

Quitar se detiene ya con todo hecho, dentro de su transacción, en su renglón del historial de
cambios (`historial.registrar`); la petición de Luis corre en otro hilo con su propia conexión.
"""

import pytest
from django.test import Client
from django.urls import reverse

from compras import facturas, proveedores
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.validacion import con_comprobantes, escenario
from cuentas import historial
from cuentas.models import Cambio
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.c = con_comprobantes(g)
    return g


def _de_luis(g) -> Client:
    cliente = Client()
    cliente.force_login(g.luis)
    return cliente


def _mientras_sale(monkeypatch, g, peticion):
    """Corre `peticion` mientras quitar la validación a «Cementos del Valle» tiene tomadas sus
    facturas, ya borradas sin confirmar; la suelta cuando la petición espera su candado. Devuelve
    su respuesta."""
    detenida = hilos.detener(monkeypatch, historial, "registrar")
    quita, pide = hilos.la_segunda_espera(
        detenida, lambda: proveedores.quitar_la_validacion(g.ana, g.cementos), peticion
    )
    assert quita.resultado() == 4
    return pide.resultado()


def test_ligar_mientras_quitar_la_validacion_la_saca_contesta_404_sin_ligar_nada(monkeypatch, g):
    luis = _de_luis(g)
    ligar = reverse("compras:ligar_factura", args=[g.c.a1.pk])

    respuesta = _mientras_sale(
        monkeypatch, g, lambda: luis.post(ligar, {"pedido": g.c.pedido_de_alfa.pk})
    )

    assert respuesta.status_code == 404
    assert not Comprobante.objects.filter(pk=g.c.a1.pk).exists()
    assert not Cambio.objects.filter(descripcion__startswith="Ligó").exists()
    # Control: la de Aceros del Norte, que sigue en la app, se liga como siempre.
    otra = luis.post(
        reverse("compras:ligar_factura", args=[g.c.a21.pk]), {"pedido": g.c.pedido_de_aceros.pk}
    )
    assert otra.status_code == 302
    g.c.a21.refresh_from_db()
    assert g.c.a21.situacion == SituacionDeLaFactura.LIGADA


def test_marcar_mientras_quitar_la_validacion_la_saca_contesta_404(monkeypatch, g):
    luis = _de_luis(g)
    marcar = reverse("compras:marcar_factura", args=[g.c.a1.pk])

    respuesta = _mientras_sale(monkeypatch, g, lambda: luis.post(marcar))

    assert respuesta.status_code == 404
    assert not Cambio.objects.filter(descripcion__startswith="Marcó la factura A1").exists()


def test_regresar_mientras_quitar_la_validacion_la_saca_contesta_404(monkeypatch, g):
    luis = _de_luis(g)
    regresar = reverse("compras:regresar_factura", args=[g.c.a2.pk])

    respuesta = _mientras_sale(monkeypatch, g, lambda: luis.post(regresar))

    assert respuesta.status_code == 404
    assert not Cambio.objects.filter(descripcion__startswith="Regresó").exists()


def test_desligar_mientras_quitar_la_validacion_la_saca_contesta_404(monkeypatch, g):
    # Con una ligada no se quita la validación: la A1 estuvo ligada y otra ventana ya la desligó;
    # Luis pulsa «Desligar» en la suya, que todavía la muestra ligada.
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    facturas.desligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    luis = _de_luis(g)
    desligar = reverse("compras:desligar_factura", args=[g.c.a1.pk])

    respuesta = _mientras_sale(
        monkeypatch, g, lambda: luis.post(desligar, {"pedido": g.c.pedido_de_alfa.pk})
    )

    assert respuesta.status_code == 404
    assert not Comprobante.objects.filter(pk=g.c.a1.pk).exists()
    # Solo el renglón de la otra ventana.
    assert Cambio.objects.filter(descripcion__startswith="Desligó").count() == 1
    # Control: la de Aceros del Norte, ligada, se desliga como siempre.
    facturas.ligar(g.luis, g.c.a21, g.c.pedido_de_aceros)
    otra = luis.post(
        reverse("compras:desligar_factura", args=[g.c.a21.pk]),
        {"pedido": g.c.pedido_de_aceros.pk},
    )
    assert otra.status_code == 302
    g.c.a21.refresh_from_db()
    assert g.c.a21.situacion == SituacionDeLaFactura.POR_LIGAR
