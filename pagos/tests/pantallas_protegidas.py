"""Las pantallas de pagos protegidas contra el doble envío (`cuentas.doble_envio`, ADR 0032): la
guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen la marca
de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`).

La captura de un gasto indirecto pinta su formulario con la plantilla común de formularios
(`_formulario.html`), que lleva la marca solo cuando se la pide su parámetro (`enviar_una_vez`):
por eso la declara también. Corregir un gasto no se protege: fija un valor."""

from django.urls import reverse

from pagos.tests.casos_de_los_gastos_indirectos import Gastos
from tests.enviar_una_vez import Pantalla


def _gastos_indirectos(request):
    """Pagos › Gastos indirectos, con la captura, abierta por C1 (contabilidad en Arboleda y en
    Cumbres)."""
    client = request.getfixturevalue("client")
    c = Gastos(request.getfixturevalue("time_machine"), con_gastos=False)
    client.force_login(c.c1)
    return client.get(reverse("pagos:gastos_indirectos"))


PANTALLAS = [
    Pantalla(
        "la captura de un gasto indirecto",
        ("pagos/gastos_indirectos.html", "_formulario.html"),
        _gastos_indirectos,
    ),
]
