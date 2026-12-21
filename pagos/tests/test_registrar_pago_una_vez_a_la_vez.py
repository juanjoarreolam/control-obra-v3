"""Dos envíos a la vez de «Registrar pago» (spec #172, ticket #177; ADR 0010 y 0032). El primero se
detiene dentro del registro, ya con los candados de sus pedidos (`pedidos.bloquear_varios`) y
antes de apartar su token; el segundo, en otro hilo con su propia conexión y su propio cliente,
espera el candado del pedido. Si son el mismo formulario, el segundo encuentra el token del
primero y ve el mensaje, no el rechazo del saldo; si son dos formularios, cada uno se juzga como
siempre: el segundo se rechaza por el saldo.

Los datos comunes y lo que dan están en `tests.pagos_por_factura`. El reloj se queda el 12 Dic
2026 a mediodía.
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import pedidos
from compras.models import Transferencia
from pagos import registrar_pago
from tests import hilos
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir
from tests.pagos_por_factura import DatosComunes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre el "
    "formulario de nuevo."
)


@pytest.fixture
def c(archivos_en_memoria, time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 12, 18, tzinfo=datetime.UTC), tick=False)
    return DatosComunes(archivos_en_memoria)


@pytest.fixture
def clientes(c):
    """Dos clientes de Rosa, cada uno con su sesión."""
    return hilos.dos_clientes(c.rosa)


def _url(c) -> str:
    return reverse("pagos:registrar_pago", args=[c.encinal.pk, c.bajio.pk])


def _abierto(cliente, c) -> dict[str, list[str]]:
    """Lo que manda «Registrar pago» abierto con F-102 marcada (y sus $4,000.00 propuestos), con
    la referencia «SPEI-881» y el monto $4,000.00."""
    envio = envio_al_abrir(cliente, registrar_pago.direccion(c.encinal, c.bajio, c["F-102"]))
    return envio | {"referencia": ["SPEI-881"], "monto": ["4000.00"]}


def test_el_mismo_formulario_desde_dos_clientes_a_la_vez_registra_un_solo_pago(
    monkeypatch, c, clientes
):
    envio = _abierto(clientes[0], c)
    detenido = hilos.detener(monkeypatch, pedidos, "bloquear_varios")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(_url(c), envio),
        lambda: clientes[1].post(_url(c), envio),
    )

    for respuesta in (primero.resultado(), segundo.resultado()):
        assert respuesta.status_code == 302
        assert respuesta["Location"] == reverse("pagos:lo_por_pagar")
    assert Transferencia.objects.count() == 1
    pantalla = clientes[1].get(reverse("pagos:lo_por_pagar")).content.decode()
    assert mensajes_con_su_nivel(pantalla) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "rebasa el saldo por pagar" not in pantalla


def test_dos_formularios_a_la_vez_se_juzgan_como_siempre(monkeypatch, c, clientes):
    envios = [_abierto(cliente, c) for cliente in clientes]
    detenido = hilos.detener(monkeypatch, pedidos, "bloquear_varios")

    primero, segundo = hilos.la_segunda_espera(
        detenido,
        lambda: clientes[0].post(_url(c), envios[0]),
        lambda: clientes[1].post(_url(c), envios[1]),
    )

    assert primero.resultado().status_code == 302
    rechazo = segundo.resultado()
    assert rechazo.status_code == 200
    # La lista se leyó al llegar el envío, con F-102 aún por pagar: el rechazo va en su renglón.
    renglon = elemento(rechazo.content.decode(), f"[data-documento=factura-{c['F-102'].pk}]")
    errores = re.findall(r"<li>(.*?)</li>", renglon)
    assert [texto(e) for e in errores] == [
        "El pago rebasa el saldo por pagar de la factura F-102: $0.00."
    ]
    assert list(Transferencia.objects.values_list("monto", flat=True)) == [D("4000.00")]
