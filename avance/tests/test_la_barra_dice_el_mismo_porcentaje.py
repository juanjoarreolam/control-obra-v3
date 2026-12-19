"""La barra de avance lleva en su `value` el mismo % que dice el texto de al lado, redondeado a un
decimal: ni más cifras que las que se leen, en las cinco plantillas que la pintan.

Los datos (`importes_redondos`): el Edificio 1, con Muros de 100 y Cimentación de 300, y los
Edificios 2 y 3, de 17,896.80 cada uno. Muros va al 100 en los edificios 1 y 2, así que el único %
exacto es el del Edificio 1 (25 %)."""

import re

import pytest
from django.urls import reverse

from avance.tests.utiles import con_importes_redondos, el_maistro
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from tests.elementos import elemento
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_BARRA_Y_TEXTO = re.compile(
    r'<meter class="avance__barra"[^>]* value="([^"]*)"[^>]*></meter>\s*<strong[^>]*>([^<]*) %<'
)
_RESUMEN = re.compile(
    r'<p class="cifra" data-avance-fisico>([^<]*) %<.*?'
    r'<meter class="resumen-de-avance__barra"[^>]* value="([^"]*)"',
    re.DOTALL,
)


@pytest.fixture
def redondos(archivos_en_memoria):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = con_importes_redondos(obra, control)
    muros = [p for p in vigente.partidas(presupuesto) if p.nombre == "Muros"][:2]
    capturar_con_foto(archivos_en_memoria, control, obra, muros, 100, maistro=el_maistro(obra))
    return presupuesto


@pytest.fixture
def sin_costos(redondos):
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", redondos.obra)
    return usuario


def _pantallas(presupuesto) -> dict[str, str]:
    edificio_2 = vigente.lotes(presupuesto)[1]
    del_presupuesto = reverse("avance:presupuesto", args=[presupuesto.pk])
    return {
        "obra": reverse("avance:obra", args=[presupuesto.obra_id]),
        "obra agrupada": reverse("avance:obra", args=[presupuesto.obra_id]) + "?agrupar=etapa",
        "presupuesto": f"{del_presupuesto}?agrupar=ninguno",
        "posiciones": reverse("avance:posiciones", args=[presupuesto.pk]),
        "lote": reverse("avance:lote", args=[presupuesto.pk, edificio_2.pk]),
    }


@pytest.mark.parametrize("cual", ["obra", "obra agrupada", "presupuesto", "posiciones", "lote"])
def test_cada_barra_lleva_el_mismo_porcentaje_que_su_texto(client, redondos, sin_costos, cual):
    client.force_login(sin_costos)

    html = elemento(client.get(_pantallas(redondos)[cual]).text, "#contenido")
    pares = [*_BARRA_Y_TEXTO.findall(html), *((b, t) for t, b in _RESUMEN.findall(html))]

    # Todas las barras de la página, y alguna con su decimal.
    assert len(pares) == html.count("<meter") > 0
    assert [barra for barra, _ in pares] == [dice for _, dice in pares]
    assert any(re.fullmatch(r"\d+\.\d", barra) for barra, _ in pares)


def test_el_25_exacto_va_sin_decimal_y_el_24_98_redondeado_a_uno(client, redondos, sin_costos):
    client.force_login(sin_costos)

    html = client.get(_pantallas(redondos)["presupuesto"]).text

    pares = _BARRA_Y_TEXTO.findall(html)
    # Muros entre lo del Edificio 2, sin la bolsa: 4,440 / 17,772.44; el 3, sin avance.
    assert pares == [("25", "25"), ("25.0", "25.0"), ("0", "0")]
