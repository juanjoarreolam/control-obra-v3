"""El detalle del contrato con contratista lee su alcance una sola vez, vea o no costos: el
importe de Opus de cada renglón sale del alcance que la pantalla ya leyó (ticket r5 de la
revisión de arquitectura del 9 dic). Las lecturas se cuentan por lo que traen, no por el total
de la página."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from subcontratos import contratos
from subcontratos.models import PartidaDelAlcance, RenglonDelAlcance
from subcontratos.tests.utiles import autorizado, con_alcance, con_rol, contrato
from tests.consultas import anotar_consultas, lecturas_de, superficie
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

# Dos posiciones en dos lotes cada una, a precios distintos entre sí.
ALCANCE = (("Muro PB", D("1000"), (1, 2)), ("Muro N1", D("30"), (1, 2)))


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _pesos(cifra: D) -> str:
    return f"${cifra:,.2f}"


def _lugares_de_los_lotes(consultas, lotes) -> int:
    """Las consultas que traen el lugar en el árbol de los lotes del contrato
    (`vigente.lugares_de_los_lotes`): leen las filas de versión acotadas a esos lotes."""
    acotada = re.compile(r'"presupuesto_lote"\."id" IN \(([\d, ]+)\)')
    return sum(
        'FROM "presupuesto_renglondeversion"' in (vista := superficie(c.sql))
        and any({int(pk) for pk in m[1].split(",")} == lotes for m in acotada.finditer(vista))
        for c in consultas
    )


def _lecturas_del_alcance(client, quien, elegido) -> tuple[dict[str, int], str]:
    """Cuántas veces la pantalla del contrato lee cada parte de su alcance, y su HTML."""
    from avance.models import CapturaDeAvance

    lotes = set(
        PartidaDelAlcance.objects.filter(renglon__contrato=elegido).values_list("lote", flat=True)
    )
    client.force_login(quien)
    url = reverse("subcontratos:contrato", args=[elegido.pk])
    client.get(url)  # lo que se queda en la sesión
    with anotar_consultas() as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return {
        "partidas × lote": lecturas_de(consultas, PartidaDelAlcance),
        "renglones": lecturas_de(consultas, RenglonDelAlcance),
        "lugares de los lotes": _lugares_de_los_lotes(consultas, lotes),
        "pasos de las capturas": lecturas_de(consultas, CapturaDeAvance),
    }, respuesta.text


@pytest.fixture
def en_borrador(obra, control, muros):
    elegido = contrato(obra, control)
    for nombre, precio, lotes in ALCANCE:
        con_alcance(elegido, muros[nombre], precio, *lotes)
    return elegido


@pytest.fixture
def sin_costos(obra, direccion):
    return con_rol(obra, direccion, "Supervisor", "subcontratos.ver")


def test_en_borrador_quien_ve_costos_lee_el_alcance_una_vez(client, direccion, en_borrador):
    lecturas, html = _lecturas_del_alcance(client, direccion, en_borrador)

    assert lecturas == {
        "partidas × lote": 1,
        "renglones": 1,
        "lugares de los lotes": 1,
        "pasos de las capturas": 1,
    }
    assert len(elementos(html, "[data-opus-del-renglon]")) == 2  # sí pintó el Opus


def test_autorizado_quien_ve_costos_lee_el_alcance_una_vez(client, control, direccion, en_borrador):
    elegido = autorizado(en_borrador, control, direccion)

    lecturas, html = _lecturas_del_alcance(client, direccion, elegido)

    del lecturas["pasos de las capturas"]  # con paso base no hace falta el de hoy
    assert lecturas == {"partidas × lote": 1, "renglones": 1, "lugares de los lotes": 1}
    assert len(elementos(html, "[data-opus-del-renglon]")) == 2


@pytest.mark.parametrize("autorizar", [False, True], ids=["en borrador", "autorizado"])
def test_sin_ver_costos_lee_lo_mismo_una_vez_y_no_ve_importes(
    client, control, direccion, sin_costos, en_borrador, autorizar
):
    elegido = autorizado(en_borrador, control, direccion) if autorizar else en_borrador

    lecturas, html = _lecturas_del_alcance(client, sin_costos, elegido)

    esperadas = {"partidas × lote": 1, "renglones": 1, "lugares de los lotes": 1}
    if not autorizar:
        esperadas["pasos de las capturas"] = 1
    else:
        del lecturas["pasos de las capturas"]
    assert lecturas == esperadas
    assert "data-opus-del-renglon" not in html and "data-opus-del-total" not in html
    # Control: ve los renglones del alcance.
    assert len(elementos(html, "[data-renglon]")) == 2


def test_quien_ve_costos_lee_los_mismos_importes_de_opus_por_renglon_y_el_mismo_total(
    client, obra, control, direccion, muros
):
    # En el prototipo cada muro tiene el mismo Opus por lote: en tres lotes y en dos, distintos.
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1, 2, 3)
    con_alcance(elegido, muros["Muro N1"], D("30"), 1, 2)
    opus = contratos.importes_de_opus(elegido, sin_porcentaje=False)
    por_nombre = {r.nombre: opus[r.renglon.pk] for r in contratos.alcance(elegido)}
    assert len(set(por_nombre.values())) == 2 and contratos.CERO not in por_nombre.values()

    _, html = _lecturas_del_alcance(client, direccion, elegido)

    en_pantalla = {
        _texto(elemento(r, "[data-posicion]")): _texto(elemento(r, "[data-opus-del-renglon]"))
        for r in elementos(html, "[data-renglon]")
    }
    assert en_pantalla == {nombre: _pesos(cifra) for nombre, cifra in por_nombre.items()}
    total = elemento(html, "[data-total-del-alcance]")
    assert _texto(elemento(total, "[data-opus-del-total]")) == _pesos(sum(opus.values()))


@pytest.mark.parametrize("sin_porcentaje", [False, True])
def test_con_el_alcance_ya_leido_da_lo_mismo_sin_volver_a_leerlo(en_borrador, sin_porcentaje):
    sin_alcance = contratos.importes_de_opus(en_borrador, sin_porcentaje=sin_porcentaje)
    renglones = contratos.alcance(en_borrador)

    with anotar_consultas() as consultas:
        con_alcance_leido = contratos.importes_de_opus(
            en_borrador, sin_porcentaje=sin_porcentaje, renglones=renglones
        )

    assert con_alcance_leido == sin_alcance
    assert contratos.CERO not in sin_alcance.values() and len(sin_alcance) == 2
    assert lecturas_de(consultas, PartidaDelAlcance) == 0
    assert lecturas_de(consultas, RenglonDelAlcance) == 0
