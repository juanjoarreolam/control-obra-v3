"""La unidad de compra se cambia por insumo, al editar sus cantidades (#637): «Editar cantidades»
trae en el encabezado del insumo el selector «Unidad» (`almacen/_selector_de_unidad.html`), una
para todos sus renglones. Lo que hace el navegador al cambiarlo (convierte lo escrito) está en
`test_unidad_al_editar_en_navegador.py`; la unidad que ya no aplica, en
`test_unidad_que_ya_no_aplica.py`, y la propuesta, en
`programa/tests/test_pantallas_de_propuestas.py`.

En el sintético, la unidad de compra «kilo» del cemento gris (1 kilo = 0.02 bulto) y el borrador
del residente con cemento 2 bulto en «Muros» del Edificio 1 y 1 bulto en «Muros» del Edificio 2."""

import datetime
import html
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import acceso, unidades
from almacen.models import TipoDeDocumento
from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import (
    arboleda,
    cantidad_en_su_lote,
    editar_el_insumo,
    envio_de_la_edicion,
    selector_del_insumo,
)
from cuentas.acciones import Accion
from obras.familias import Con
from obras.tests.utiles import crear_administrador
from tests.elementos import elegida, elemento, mensajes, opciones, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def borrador(g, cemento, kilo):
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    return borrador


def _url(requisicion) -> str:
    return reverse("compras:requisicion", args=[requisicion.pk])


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def test_al_editar_el_encabezado_ofrece_la_de_opus_y_las_que_le_aplican_con_la_de_sus_renglones(
    client, g, borrador, cemento, kilo
):
    client.force_login(g.residente)
    leyendo = client.get(_url(borrador), {"insumo": cemento.pk}).text

    _, edicion = editar_el_insumo(client, borrador, cemento)

    selector = selector_del_insumo(edicion, cemento)
    assert ">Unidad</label>" in selector
    assert opciones(selector) == [("", "bulto (de Opus)"), (str(kilo.pk), "1 kilo = 0.02 bulto")]
    assert elegida(selector) == ""
    # Al leer, el encabezado no lo trae (control: es el mismo insumo).
    assert "data-selector-de-unidad" not in leyendo
    assert "Cemento gris" in texto(elemento(leyendo, "[data-insumo-elegido]"))


def test_otra_unidad_solo_para_quien_da_de_alta_unidades(
    client, g, borrador, cemento, kilo, monkeypatch
):
    client.force_login(g.residente)
    _, da_de_alta = editar_el_insumo(client, borrador, cemento)
    # Hoy quien edita requisiciones da de alta unidades: para el residente que no, la regla se
    # acota a quien edita pedidos o el almacén.
    monkeypatch.setattr(
        acceso, "DAN_DE_ALTA_UNIDADES", Con(Accion.EDITAR_PEDIDOS, Accion.EDITAR_ALMACEN)
    )
    assert not acceso.da_de_alta_unidades(g.residente, g.obra)
    _, no_da_de_alta = editar_el_insumo(client, borrador, cemento)

    otra = elemento(selector_del_insumo(da_de_alta, cemento), "[data-otra-unidad]")
    assert texto(otra) == "Otra unidad…"
    assert _href(otra).startswith(reverse("compras:unidades", args=[cemento.pk]) + "?")
    # Una sola ventana, fuera del formulario de la edición.
    assert da_de_alta.count("data-ventana-de-unidad") == 1
    assert "data-ventana-de-unidad" not in elemento(da_de_alta, "[data-edicion]")
    assert "data-otra-unidad" not in no_da_de_alta and "data-ventana-de-unidad" not in no_da_de_alta
    # Control: el que no da de alta ve el mismo selector.
    assert opciones(selector_del_insumo(no_da_de_alta, cemento)) == [
        ("", "bulto (de Opus)"),
        (str(kilo.pk), "1 kilo = 0.02 bulto"),
    ]


def test_sin_javascript_otra_unidad_da_de_alta_en_la_pagina_y_regresa_a_la_edicion(
    client, g, borrador, cemento
):
    arena = g.insumo("MAT-ARE")
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.5"))
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    enlace = elemento(selector_del_insumo(edicion, cemento), "[data-otra-unidad]")

    respuesta = client.post(_href(enlace), {"nombre": "costal", "factor": "0.5"})

    # Regresa a la edición del mismo insumo, que ya ofrece la nueva.
    assert respuesta.url == url
    assert [texto for _, texto in opciones(selector_del_insumo(client.get(url).text, cemento))] == [
        "bulto (de Opus)",
        "1 costal = 0.5 bulto",
        "1 kilo = 0.02 bulto",
    ]
    # Control: la arena es de otra clave.
    _, de_la_arena = editar_el_insumo(client, borrador, arena)
    assert opciones(selector_del_insumo(de_la_arena, arena)) == [("", "m3 (de Opus)")]


def _renglones(requisicion, insumo) -> dict[str, tuple]:
    """{cargo: (cantidad, unidad, factor, unidad de compra)} de los renglones de `insumo`."""
    return {
        r.cargado_a: (r.cantidad, r.unidad, r.factor, r.unidad_de_compra)
        for r in requisicion.renglones.filter(insumo=insumo).select_related("partida", "lote")
    }


def _cantidad(requisicion, insumo, partida) -> str:
    return f"cantidad-{requisicion.renglones.get(insumo=insumo, partida=partida).pk}"


def test_con_renglones_en_unidades_distintas_arranca_en_la_de_cada_renglon_y_cada_uno_la_conserva(
    client, g, cemento, kilo
):
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("50"), unidad=kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    selector = selector_del_insumo(edicion, cemento)
    assert opciones(selector) == [
        ("cada", "La de cada renglón"),
        ("", "bulto (de Opus)"),
        (str(kilo.pk), "1 kilo = 0.02 bulto"),
    ]
    assert elegida(selector) == "cada"

    client.post(
        url, envio_de_la_edicion(edicion, **{_cantidad(borrador, cemento, g.muros(1)): "1.5"})
    )

    assert _renglones(borrador, cemento) == {
        "Muros · Entrega de Edificio 1": (D("1.5"), "bulto", D("1"), None),
        "Muros · Entrega de Edificio 2": (D("50"), "kilo", D("0.02"), kilo),
    }


def test_sin_tocar_el_selector_lo_que_otro_agrego_en_otra_unidad_conserva_la_suya(
    client, g, cemento, kilo, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("4"))],
        necesidades={},
    )
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, propuesta, cemento)
    assert (
        elegida(selector_del_insumo(edicion, cemento)) == ""
    )  # arranca en bulto, la de su renglón
    envio = envio_de_la_edicion(edicion, **{_cantidad(propuesta, cemento, g.muros(1)): "3"})
    # Mientras tanto, otro residente agrega 50 kilo en «Muros» del Edificio 2.
    requisiciones.agregar(propuesta, [g.muros(2)], cemento, D("50"), unidad=kilo)

    respuesta = client.post(url, envio, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _renglones(propuesta, cemento) == {
        "Muros · Entrega de Edificio 1": (D("3"), "bulto", D("1"), None),
        "Muros · Entrega de Edificio 2": (D("50"), "kilo", D("0.02"), kilo),
    }
    # Control: elegir bulto sí los pasa a todos, con lo escrito (1 en el de kilo).
    _, edicion = editar_el_insumo(client, propuesta, cemento)
    assert elegida(selector_del_insumo(edicion, cemento)) == "cada"
    client.post(
        url,
        envio_de_la_edicion(edicion, unidad="", **{_cantidad(propuesta, cemento, g.muros(2)): "1"}),
    )
    assert _renglones(propuesta, cemento) == {
        "Muros · Entrega de Edificio 1": (D("3"), "bulto", D("1"), None),
        "Muros · Entrega de Edificio 2": (D("1"), "bulto", D("1"), None),
    }


def test_una_unidad_que_no_es_del_insumo_no_se_guarda(client, g, borrador, cemento, kilo):
    cubeta = unidades.definir(g.compras, g.insumo("MAT-ARE"), "cubeta", D("0.003"))
    antes = _renglones(borrador, cemento)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    respuesta = client.post(url, envio_de_la_edicion(edicion, unidad=str(cubeta.pk)))

    # Se pinta la edición de nuevo, con el error en el selector.
    assert respuesta.status_code == 200
    assert "errorlist" in selector_del_insumo(respuesta.text, cemento)
    assert _renglones(borrador, cemento) == antes
    # Control: una que sí es suya se guarda.
    client.post(url, envio_de_la_edicion(edicion, unidad=str(kilo.pk)))
    assert {u for *_, u in _renglones(borrador, cemento).values()} == {kilo}


def test_si_la_unidad_no_es_una_opcion_cada_campo_dice_la_de_su_renglon(client, g, cemento, kilo):
    cubeta = unidades.definir(g.compras, g.insumo("MAT-ARE"), "cubeta", D("0.003"))
    borrador = requisiciones.crear(g.residente, g.obra)
    (en_kilo,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    respuesta = client.post(url, envio_de_la_edicion(edicion, unidad=str(cubeta.pk)))

    assert respuesta.status_code == 200
    campo = elemento(respuesta.text, f"#renglon-{en_kilo.pk}")
    assert texto(elemento(campo, "[data-unidad-del-campo]")) == "kilo"


def test_la_suya_conserva_el_nombre_y_el_factor_guardados_aunque_hoy_sean_otros(
    client, g, cemento, kilo
):
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("50"), unidad=kilo)
    unidades.cambiar_factor(crear_administrador("admin-2"), kilo, D("0.025"), obra=g.obra)
    unidades.renombrar(kilo.del_catalogo, "kilogramo")
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    # Aplica: se ofrece como las demás, con el nombre y el factor de hoy, sin rótulo ni marca.
    selector = selector_del_insumo(edicion, cemento)
    assert opciones(selector) == [
        ("", "bulto (de Opus)"),
        (str(kilo.pk), "1 kilogramo = 0.025 bulto"),
    ]
    assert elegida(selector) == str(kilo.pk)
    assert "data-ya-no-aplica" not in selector

    client.post(url, envio_de_la_edicion(edicion, **{f"cantidad-{del_1.pk}": "120"}))

    assert _renglones(borrador, cemento) == {
        "Muros · Entrega de Edificio 1": (D("120"), "kilo", D("0.02"), kilo),
        "Muros · Entrega de Edificio 2": (D("50"), "kilo", D("0.02"), kilo),
    }


def test_sin_javascript_lo_escrito_se_guarda_tal_cual_en_la_unidad_elegida(
    client, g, borrador, cemento, kilo
):
    del_1, del_2 = (borrador.renglones.get(partida=p) for p in (g.muros(1), g.muros(2)))
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    respuesta = client.post(url, envio_de_la_edicion(edicion, unidad=str(kilo.pk)), follow=True)

    assert (
        cantidad_en_su_lote(client, borrador, del_1),
        cantidad_en_su_lote(client, borrador, del_2),
    ) == (
        "2 kilo = 0.04 bulto",
        "1 kilo = 0.02 bulto",
    )
    assert mensajes(respuesta.text) == ["Cemento gris: 2 cantidades cambiadas."]


def test_si_en_la_otra_unidad_rebasa_el_saldo_pide_el_motivo_y_conserva_la_unidad_elegida(
    client, g, borrador, cemento, kilo
):
    del_1, del_2 = (borrador.renglones.get(partida=p) for p in (g.muros(1), g.muros(2)))
    antes = _renglones(borrador, cemento)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    # «Muros» pide 4 bulto por lote: 300 kilo son 6.
    envio = envio_de_la_edicion(edicion, unidad=str(kilo.pk), **{f"cantidad-{del_1.pk}": "300"})

    respuesta = client.post(url, {**envio, f"cantidad-{del_2.pk}": "50"})

    assert respuesta.status_code == 200
    assert "Rebasa el saldo por requisitar por 100 kilo: escribe el motivo." in texto(
        elemento(respuesta.text, "[data-motivo]")
    )
    assert elegida(selector_del_insumo(respuesta.text, cemento)) == str(kilo.pk)
    de_nuevo = elemento(respuesta.text, f"#renglon-{del_1.pk}")
    assert 'value="300"' in de_nuevo
    assert texto(elemento(de_nuevo, "[data-unidad-del-campo]")) == "kilo"
    assert _renglones(borrador, cemento) == antes

    client.post(url, {**envio, f"cantidad-{del_2.pk}": "50", "motivo": "Merma"})

    assert cantidad_en_su_lote(client, borrador, del_1) == "300 kilo = 6 bulto"
    assert cantidad_en_su_lote(client, borrador, del_2) == "50 kilo = 1 bulto"


def test_con_un_lote_elegido_los_renglones_de_los_demas_lotes_pasan_a_ella_con_la_misma_cantidad(
    client, g, borrador, cemento, kilo
):
    del_1, del_2 = (borrador.renglones.get(partida=p) for p in (g.muros(1), g.muros(2)))
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento, lote=del_1.lote_id)
    # Solo trae el campo del Edificio 1.
    assert f"cantidad-{del_2.pk}" not in elemento(edicion, "[data-edicion]")

    client.post(
        url, envio_de_la_edicion(edicion, unidad=str(kilo.pk), **{f"cantidad-{del_1.pk}": "100"})
    )

    # El del Edificio 2, que no se vio, sigue en 1 bulto: 50 kilo.
    assert (
        cantidad_en_su_lote(client, borrador, del_1),
        cantidad_en_su_lote(client, borrador, del_2),
    ) == (
        "100 kilo = 2 bulto",
        "50 kilo = 1 bulto",
    )


def test_lo_que_no_se_vio_y_en_la_unidad_elegida_quedaria_en_cero_no_se_guarda(
    client, g, cemento, kilo
):
    borrador = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("0.0001"), unidad=kilo)
    antes = _renglones(borrador, cemento)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento, lote=del_1.lote_id)

    # 0.0001 kilo son 0.000002 bulto: a los 4 decimales de la captura, 0.
    respuesta = client.post(
        url, envio_de_la_edicion(edicion, unidad="", **{f"cantidad-{del_1.pk}": "3"})
    )

    # No se guarda: la edición se pinta de nuevo, con lo escrito y el porqué en el selector.
    assert respuesta.status_code == 200
    assert "En bulto, Muros · Entrega de Edificio 2 queda en 0: escribe su cantidad." in texto(
        selector_del_insumo(respuesta.text, cemento)
    )
    assert elegida(selector_del_insumo(respuesta.text, cemento)) == ""
    assert 'value="3"' in elemento(respuesta.text, f"#renglon-{del_1.pk}")
    assert _renglones(borrador, cemento) == antes
    # Control: con algo que sí se convierte, se guarda.
    client.post(
        url, envio_de_la_edicion(edicion, unidad=str(kilo.pk), **{f"cantidad-{del_1.pk}": "150"})
    )
    assert cantidad_en_su_lote(client, borrador, del_1) == "150 kilo = 3 bulto"


def _arranca(client, g, requisicion, insumo) -> str:
    """En qué unidad arranca `insumo` en el paso de cantidades de «Agregar por partida»."""
    url = reverse("compras:agregar", args=[requisicion.pk])
    pantalla = client.get(url, {"p": g.cimentacion(3).pk, "insumo": insumo.pk}).text
    return elegida(elemento(pantalla, f"#id_unidad-{insumo.pk}"))


def test_la_unidad_elegida_queda_como_la_ultima_y_la_siguiente_captura_arranca_en_ella(
    client, g, borrador, cemento, kilo
):
    client.force_login(g.residente)
    # Control: antes, el cemento arranca en la de Opus.
    assert _arranca(client, g, borrador, cemento) == ""
    url, edicion = editar_el_insumo(client, borrador, cemento)

    client.post(
        url,
        envio_de_la_edicion(
            edicion,
            unidad=str(kilo.pk),
            **{
                _cantidad(borrador, cemento, g.muros(1)): "100",
                _cantidad(borrador, cemento, g.muros(2)): "50",
            },
        ),
    )

    assert _arranca(client, g, borrador, cemento) == str(kilo.pk)


def test_guardar_solo_otra_cantidad_no_cambia_con_cual_arranca_la_arena(client, g, borrador):
    arena = g.insumo("MAT-ARE")
    cubeta = unidades.definir(g.compras, arena, "cubeta", D("0.003"))
    (en_m3,) = requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.5"))
    unidades.anotar(arena, TipoDeDocumento.REQUISICION, cubeta)
    client.force_login(g.residente)
    assert _arranca(client, g, borrador, arena) == str(cubeta.pk)
    url, edicion = editar_el_insumo(client, borrador, arena)
    assert elegida(selector_del_insumo(edicion, arena)) == ""  # en m3, la de Opus

    respuesta = client.post(
        url, envio_de_la_edicion(edicion, **{f"cantidad-{en_m3.pk}": "0.4"}), follow=True
    )

    assert mensajes(respuesta.text) == ["Arena: 1 cantidad cambiada."]
    assert _arranca(client, g, borrador, arena) == str(cubeta.pk)
