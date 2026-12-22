"""Las pantallas de pagos protegidas contra el doble envío (`cuentas.doble_envio`, ADR 0032): la
guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen la marca
de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`).

La captura de un gasto indirecto pinta su formulario con la plantilla común de formularios
(`_formulario.html`), que lleva la marca solo cuando se la pide su parámetro (`enviar_una_vez`):
por eso la declara también. Corregir un gasto no se protege: fija un valor.

«Registrar pago» (spec #172, ticket #177) pinta su propio formulario, con la marca en él: la
declara su plantilla sola."""

from django.urls import reverse

from pagos.tests.casos_de_los_gastos_indirectos import Gastos
from tests.enviar_una_vez import Pantalla
from tests.pagos_por_factura import DatosComunes


def _gastos_indirectos(request):
    """Pagos › Gastos indirectos, con la captura, abierta por C1 (contabilidad en Arboleda y en
    Cumbres)."""
    client = request.getfixturevalue("client")
    c = Gastos(request.getfixturevalue("time_machine"), con_gastos=False)
    client.force_login(c.c1)
    return client.get(reverse("pagos:gastos_indirectos"))


def _registrar_pago(request):
    """«Registrar pago» de Constructora Encinal a Materiales del Bajío, abierta por Rosa
    (registra pagos y ve costos en las dos obras), con F-102 marcada."""
    client = request.getfixturevalue("client")
    c = DatosComunes(request.getfixturevalue("archivos_en_memoria"))
    client.force_login(c.rosa)
    return client.get(
        reverse("pagos:registrar_pago", args=[c.encinal.pk, c.bajio.pk]),
        {"documento": f"factura-{c['F-102'].pk}"},
    )


PANTALLAS = [
    Pantalla(
        "la captura de un gasto indirecto",
        ("pagos/gastos_indirectos.html", "_formulario.html"),
        _gastos_indirectos,
    ),
    Pantalla("registrar pago", ("pagos/registrar_pago.html",), _registrar_pago),
]
