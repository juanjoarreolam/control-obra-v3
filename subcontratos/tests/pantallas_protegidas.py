"""Las pantallas de subcontratos protegidas contra el doble envío (`cuentas.doble_envio`, ADR
0032): la guarda `tests/test_un_solo_registro_del_doble_envio.py` las pinta y comprueba que traen
la marca de enviar una vez, el campo del registro y el script del botón (`tests.enviar_una_vez`).

Los pagos de un contrato pintan su formulario con la plantilla común de formularios
(`_formulario.html`), que lleva la marca solo cuando se la pide su parámetro (`enviar_una_vez`):
por eso la declaran también."""

import datetime
from decimal import Decimal as D

from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos import contratos
from subcontratos.tests.utiles import autorizado, con_alcance, contrato
from tests.enviar_una_vez import Pantalla


def _pagos_del_contrato(request):
    """Los pagos del C-1, autorizado con su anticipo de 30 000 por pagar, abiertos por
    contabilidad."""
    client = request.getfixturevalue("client")
    obra = crear_obra()
    usuarios = {}
    for rol in ("control-de-obra", "direccion", "contabilidad"):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], rol, obra)
    control, direccion = usuarios["control-de-obra"], usuarios["direccion"]
    muros = {
        p.nombre: p
        for p in vigente.posiciones(prototipo_de_cuatro_niveles(obra, control, edificios=1))
    }
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("40000"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("30000"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)
    client.force_login(usuarios["contabilidad"])
    return client.get(reverse("subcontratos:pagos", args=[elegido.pk]))


PANTALLAS = [
    Pantalla(
        "los pagos de un contrato",
        ("subcontratos/pagos.html", "_formulario.html"),
        _pagos_del_contrato,
    ),
]
