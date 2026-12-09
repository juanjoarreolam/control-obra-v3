"""En la página de pagos de un contrato, el documento que se paga se elige con su liga «Pagar»
en la tabla de lo que se le debe (P8 y P10 de la revisión de la spec #35): cada documento lleva
la suya a la página con él en la dirección (`?documento=`), menos el elegido, que se marca
(`aria-current`) y que nombra el encabezado del registro. Las ligas salen solo a quien registra,
también si no ve costos. No queda otro campo `documento` que el escondido del registro.

C-1 es el de `pagos.tests.casos_de_contratos`: debe $9,400.00 de su anticipo, $5,120.00 de su
estimación 1 y $4,060.00 de la 2.
"""

import re
from html import unescape

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_usuario
from pagos.tests.casos_de_contratos import AHORA, Base, Contratos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

ANTICIPO = "anticipo"


@pytest.fixture
def c(time_machine):
    time_machine.move_to(AHORA, tick=False)
    return Contratos(Base())


def _abrir(client, usuario, contrato, documento) -> str:
    client.force_login(usuario)
    respuesta = client.get(
        reverse("subcontratos:pagos", args=[contrato.pk]), {"documento": documento}
    )
    assert respuesta.status_code == 200
    return respuesta.text


def _que_se_le_debe(html: str) -> str:
    return elemento(html, "[data-que-se-le-debe]")


def _ligas(html: str) -> dict[str, str | None]:
    """Cada documento de la tabla (su valor) y a dónde lleva su liga «Pagar»; None sin liga."""
    ligas = {}
    for renglon in elementos(_que_se_le_debe(html), "[data-documento]"):
        valor = re.search(r'data-documento="([^"]*)"', renglon)[1]
        hallada = re.search(r'<a [^>]*href="([^"]*)"[^>]*>Pagar', elemento(renglon, "[data-pagar]"))
        ligas[valor] = unescape(hallada[1]) if hallada else None
    return ligas


def _marcados(html: str) -> list[str]:
    """Los documentos de la tabla marcados como el que se paga."""
    return [
        re.search(r'data-documento="([^"]*)"', renglon)[1]
        for renglon in elementos(_que_se_le_debe(html), "[data-documento]")
        if 'aria-current="true"' in renglon.split(">", 1)[0]
    ]


def test_cada_documento_liga_a_pagarlo_menos_la_estimacion_2_que_es_la_elegida(client, c):
    html = _abrir(client, c.contabilidad, c.c1, c.e2.pk)

    assert _ligas(html) == {
        ANTICIPO: f"?documento={ANTICIPO}#registrar",
        str(c.e1.pk): f"?documento={c.e1.pk}#registrar",
        str(c.e2.pk): None,
    }
    assert _marcados(html) == [str(c.e2.pk)]
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Estimación 2"
    # Lo que se paga lo dice solo el escondido del registro: ya no hay selector.
    assert html.count('name="documento"') == 1


def test_con_el_anticipo_elegido_el_encabezado_lo_nombra_y_liga_a_las_dos_estimaciones(client, c):
    html = _abrir(client, c.contabilidad, c.c1, ANTICIPO)

    assert _ligas(html) == {
        ANTICIPO: None,
        str(c.e1.pk): f"?documento={c.e1.pk}#registrar",
        str(c.e2.pk): f"?documento={c.e2.pk}#registrar",
    }
    assert _marcados(html) == [ANTICIPO]
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Anticipo"


def test_quien_registra_sin_ver_costos_tiene_las_ligas_sin_montos(client, c):
    sin_costos = con_rol(
        c.admin, crear_usuario("registra-sin-costos"), c.arboleda, Accion.REGISTRAR_PAGOS
    )

    html = _abrir(client, sin_costos, c.c1, c.e1.pk)

    assert _ligas(html) == {
        ANTICIPO: f"?documento={ANTICIPO}#registrar",
        str(c.e1.pk): None,
        str(c.e2.pk): f"?documento={c.e2.pk}#registrar",
    }
    assert "$" not in _que_se_le_debe(html)
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Estimación 1"


def test_direccion_que_no_registra_no_tiene_ninguna_liga_para_pagar(client, c):
    html = _abrir(client, c.direccion, c.c1, c.e2.pk)

    # Ve los tres documentos, sin liga ni marca, y sin el registro.
    assert len(elementos(_que_se_le_debe(html), "[data-documento]")) == 3
    assert "data-pagar" not in html
    assert ">Pagar" not in html
    assert "?documento=" not in html
    assert _marcados(html) == []
    # Control: contabilidad sí las tiene en la misma página.
    assert ">Pagar" in _abrir(client, c.contabilidad, c.c1, c.e2.pk)
