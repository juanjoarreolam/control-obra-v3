"""El barrido de permisos sin sesión (`config.tests.barrido`): toda ruta de la app, con GET y con
POST vacío, lleva a «Entrar» y de ahí a donde se estaba (302 a `/entrar/?next=…`). Solo las de
`ABIERTAS_A_PROPOSITO` contestan sin sesión, cada una por su razón.

Aquí vive también la cobertura del barrido: cada ruta del resolvedor la alcanza el recorrido o está
en `NO_ALCANZADAS` con su razón. Una ruta nueva sin ninguna de las dos sale roja con su nombre.
"""

import pytest
from django.urls import reverse

from config.tests.barrido import (
    ABIERTAS_A_PROPOSITO,
    NO_ALCANZADAS,
    faltan_en_la_cobertura,
    pedir,
    rutas,
)

pytestmark = pytest.mark.django_db


def _lleva_a_entrar(respuesta) -> bool:
    return respuesta.estado == 302 and respuesta.location.startswith("/entrar/?next=")


@pytest.mark.parametrize("ruta", [r for r in rutas() if r not in ABIERTAS_A_PROPOSITO])
def test_sin_sesion_cada_ruta_lleva_a_entrar(barrido, ruta):
    anonimo = barrido.cliente()
    fallas = [
        f"{metodo} {url}: {respuesta.estado} {respuesta.location}"
        for metodo, url in barrido.peticiones(ruta)
        if not _lleva_a_entrar(respuesta := pedir(anonimo, metodo, url))
    ]

    assert not fallas, fallas


def test_sin_sesion_la_casa_de_arboleda_lleva_a_entrar(barrido):
    casa = reverse("obras:obra", args=[barrido.b.pk])

    respuesta = pedir(barrido.cliente(), "GET", casa)

    assert (respuesta.estado, respuesta.location) == (302, f"/entrar/?next={casa}")
    assert casa in barrido.paginas["obras:obra"]  # control: el recorrido sí la abrió


def test_sin_sesion_la_salud_contesta_ok(barrido):
    respuesta = pedir(barrido.cliente(), "GET", reverse("salud"))

    assert (respuesta.estado, respuesta.texto) == (200, "ok")


def test_sin_sesion_la_entrada_abre(barrido):
    assert pedir(barrido.cliente(), "GET", reverse("cuentas:entrar")).estado == 200


def test_sin_token_la_entrada_del_script_contesta_401(barrido):
    url = reverse("compras:entrada_del_script")

    respuesta = pedir(barrido.cliente(), "POST", url, contar=True)

    assert (respuesta.estado, respuesta.autenticar) == (401, "Bearer")
    assert not respuesta.escribio


@pytest.mark.parametrize("ruta", rutas())
def test_cada_ruta_la_alcanza_el_recorrido_o_dice_por_que_no(barrido, ruta):
    assert not faltan_en_la_cobertura([ruta], barrido.alcanzadas, NO_ALCANZADAS)


def test_una_ruta_que_nadie_alcanza_ni_explica_sale_con_su_nombre():
    alcanzadas = {"compras:pedido"}

    assert faltan_en_la_cobertura(["compras:pedido", "compras:ruta_nueva"], alcanzadas, {}) == [
        "compras:ruta_nueva: el recorrido no la alcanza y no está en NO_ALCANZADAS"
    ]
    assert (
        faltan_en_la_cobertura(["compras:ruta_nueva"], alcanzadas, {"compras:ruta_nueva": "…"})
        == []
    )


def test_las_rutas_sin_alcanzar_existen_y_el_recorrido_no_las_alcanza(barrido):
    assert set(NO_ALCANZADAS) <= set(rutas())
    ya_alcanzadas = sorted(set(NO_ALCANZADAS) & barrido.alcanzadas)
    assert not ya_alcanzadas, ya_alcanzadas
    assert len(barrido.alcanzadas) > 200  # control: el recorrido sí anduvo
