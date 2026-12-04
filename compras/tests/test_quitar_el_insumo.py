"""«Quitar el insumo» (#636): desde el encabezado del insumo elegido, una confirmación dice cuántos
renglones se van y de cuántos lotes; al confirmar se quitan todos los del insumo, sin motivo, y se
vuelve a la requisición en el primer insumo que quede.

El borrador: cemento gris (MAT-CEM) 2 bulto en «Muros» del Edificio 1, 1 bulto en «Muros» del
Edificio 2 y 3 bulto en «Cimentación» del Edificio 1; arena (MAT-ARE) 0.1 m3 en «Muros» del
Edificio 1."""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from compras import propuestas, requisiciones
from compras.models import Requisicion
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _borrador(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("3"))
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.1"))
    return borrador


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    respuesta = client.get(reverse("compras:requisicion", args=[requisicion.pk]), en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _url(requisicion, insumo) -> str:
    return reverse("compras:quitar_insumo", args=[requisicion.pk, insumo.pk])


def _confirmacion(html: str) -> str:
    return elemento(html, "#quitar-insumo")


def _insumos(html: str) -> list[str]:
    return [
        texto(insumo) for insumo in elementos(elemento(html, "[data-insumos]"), "[data-insumo]")
    ]


def _partidas(html: str) -> list[tuple[str, str]]:
    """(nombre, cantidad) de cada partida de la tabla de partidas, como se leen."""
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(html, "[data-partidas]"), "[data-partida]")
    ]


def test_la_confirmacion_del_cemento_dice_sus_3_renglones_de_2_lotes(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk)

    # El encabezado del insumo abre la confirmación.
    detalle = elemento(html, "[data-insumo-elegido]")
    boton = elemento(detalle, "[data-quitar-insumo]")
    assert texto(boton) == "Quitar el insumo" and 'popovertarget="quitar-insumo"' in boton
    confirmacion = _confirmacion(html)
    assert "popover" in confirmacion.split(">", 1)[0]
    cuanto = texto(elemento(confirmacion, "[data-cuanto]"))
    assert cuanto == "Se quitan sus 3 renglones, de 2 lotes."
    assert f'action="{_url(borrador, cemento)}"' in confirmacion
    confirmar = elemento(confirmacion, "[data-confirmar]")
    assert texto(confirmar) == "Quitar el insumo" and 'type="submit"' in confirmar


def test_al_confirmar_quita_los_3_renglones_del_cemento_y_abre_la_arena(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    respuesta = client.post(_url(borrador, cemento), follow=True)

    html = respuesta.text
    assert mensajes(html) == ["Cemento gris quitado: 3 renglones."]
    assert _insumos(html) == ["Arena MAT-ARE 0.1 m3 1 lote · 1 partida"]
    assert texto(elemento(html, "#insumo-elegido")) == "Arena MAT-ARE"
    assert [(r.insumo.clave, r.cantidad) for r in borrador.renglones.all()] == [
        ("MAT-ARE", D("0.1"))
    ]


def test_la_arena_dice_su_renglon_de_1_lote_y_al_quitarla_el_cemento_sigue(client, g):
    borrador = _borrador(g)
    arena = g.insumo("MAT-ARE")
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=arena.pk)
    assert texto(elemento(_confirmacion(html), "[data-cuanto]")) == (
        "Se quita su renglón, de 1 lote."
    )

    html = client.post(_url(borrador, arena), follow=True).text

    assert mensajes(html) == ["Arena quitado: 1 renglón."]
    assert _insumos(html) == ["Cemento gris MAT-CEM 6 bulto 2 lotes · 2 partidas"]
    assert sorted(borrador.renglones.values_list("insumo__clave", "cantidad")) == [
        ("MAT-CEM", D("1")),
        ("MAT-CEM", D("2")),
        ("MAT-CEM", D("3")),
    ]


def _accion(html: str) -> str:
    """A dónde manda la confirmación de «Quitar el insumo»."""
    return unescape(re.search(r'action="([^"]+)"', _confirmacion(html)).group(1))


def test_desde_por_agrupador_se_vuelve_a_por_agrupador(client, g):
    borrador = _borrador(g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    client.force_login(g.residente)
    html = _pantalla(client, borrador, insumo=cemento.pk, vista="agrupador")

    respuesta = client.post(_accion(html))

    lista = reverse("compras:requisicion", args=[borrador.pk])
    assert respuesta.url == f"{lista}?vista=agrupador"
    html = client.get(respuesta.url).text
    assert texto(elemento(html, "#insumo-elegido")) == "Arena MAT-ARE"
    assert "data-agrupador" in elemento(html, "[data-partidas]")
    # Control: desde «Cada partida», a la requisición sin más.
    html = _pantalla(client, borrador, insumo=arena.pk)
    assert client.post(_accion(html)).url == lista


def test_al_quitar_el_unico_insumo_la_requisicion_queda_vacia_como_borrador(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    arena = g.insumo("MAT-ARE")
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.1"))
    client.force_login(g.residente)
    # Control: con la arena, ofrece enviarla.
    assert "Enviar a compras" in elemento(_pantalla(client, borrador), "[data-enviar]")

    html = client.post(_url(borrador, arena), follow=True).text

    assert mensajes(html) == ["Arena quitado: 1 renglón."]
    assert texto(elemento(html, "[data-vacio]")) == "Agrega el primer insumo."
    assert "Enviar a compras" not in html
    borrador.refresh_from_db()
    assert borrador.es_borrador and not borrador.renglones.exists()
    assert requisiciones.borrador_de(g.residente, g.obra) == borrador


def _propuesta(g, time_machine):
    """«Muros» de los Edificios 1 y 2 al 100 %: 4 bulto de cemento y 0.8 m3 de arena en cada uno."""
    # Hoy es el martes 20/10/2026, como en las pruebas del programa: la del 26/10 es la siguiente.
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    return propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [
            Propuesto(cemento, g.muros(1), D("4")),
            Propuesto(cemento, g.muros(2), D("4")),
            Propuesto(arena, g.muros(1), D("0.8")),
            Propuesto(arena, g.muros(2), D("0.8")),
        ],
        necesidades={},
    )


def test_en_la_propuesta_quita_lo_propuesto_y_deja_la_arena_con_lo_suyo(client, g, time_machine):
    propuesta = _propuesta(g, time_machine)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    client.force_login(g.residente)
    assert "Se quitan sus 2 renglones, de 2 lotes." in _confirmacion(
        _pantalla(client, propuesta, insumo=cemento.pk)
    )

    html = client.post(_url(propuesta, cemento), follow=True).text

    assert mensajes(html) == ["Cemento gris quitado: 2 renglones."]
    assert _insumos(html) == ["Arena MAT-ARE 1.6 m3 2 lotes · 1 partida Propuesto: 1.6"]
    for edificio in (1, 2):
        en_el_lote = _pantalla(client, propuesta, insumo=arena.pk, lote=g.muros(edificio).lote_id)
        assert _partidas(en_el_lote) == [("Muros Propuesto: 0.8 m3", "0.8 m3")]
    propuesta.refresh_from_db()
    assert propuesta.es_propuesta


def test_otro_residente_no_quita_del_borrador_ajeno_y_su_dueno_si(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    client.force_login(otro)

    assert client.post(_url(borrador, cemento)).status_code == 404
    assert borrador.renglones.filter(insumo=cemento).count() == 3

    client.force_login(g.residente)
    client.post(_url(borrador, cemento))
    assert not borrador.renglones.filter(insumo=cemento).exists()


def test_quien_no_edita_requisiciones_no_quita_de_la_propuesta_y_quien_si_quita(
    client, g, time_machine
):
    propuesta = _propuesta(g, time_machine)
    cemento = g.insumo("MAT-CEM")
    # Compras ve las requisiciones de la obra, pero no las arma.
    client.force_login(g.compras)

    assert client.post(_url(propuesta, cemento)).status_code == 403
    assert propuesta.renglones.filter(insumo=cemento).count() == 2

    client.force_login(g.residente)
    assert client.post(_url(propuesta, cemento)).status_code == 302
    assert not propuesta.renglones.filter(insumo=cemento).exists()


def test_el_insumo_de_otra_obra_responde_404_sin_quitar_nada(client, g):
    borrador = _borrador(g)
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")  # las mismas claves, otra obra
    client.force_login(g.residente)

    assert client.post(_url(borrador, fresnos.insumo("MAT-CEM"))).status_code == 404
    assert borrador.renglones.count() == 4
    # Control: el de su obra sí.
    assert client.post(_url(borrador, g.insumo("MAT-CEM"))).status_code == 302
    assert borrador.renglones.count() == 1


def test_la_operacion_rechaza_a_quien_no_arma_el_borrador(g):
    borrador = _borrador(g)
    arena = g.insumo("MAT-ARE")
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)

    with pytest.raises(requisiciones.RequisicionRechazada, match="Solo quien arma el borrador"):
        requisiciones.quitar_insumo(otro, borrador, arena)
    assert borrador.renglones.filter(insumo=arena).exists()
    # Control: su dueño sí.
    assert requisiciones.quitar_insumo(g.residente, borrador, arena) == 1


def test_la_enviada_no_ofrece_quitar_el_insumo_y_a_mano_responde_404(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)
    # Control: sin enviar, lo ofrece.
    assert "Quitar el insumo" in elemento(_pantalla(client, borrador), "[data-insumo-elegido]")

    requisiciones.enviar(g.residente, borrador)

    assert "Quitar el insumo" not in _pantalla(client, borrador)
    assert client.post(_url(borrador, cemento)).status_code == 404
    assert borrador.renglones.filter(insumo=cemento).count() == 3


def test_sobre_la_propuesta_que_otro_acaba_de_enviar_la_rechaza_sin_quitar_nada(g, time_machine):
    propuesta = _propuesta(g, time_machine)
    cemento = g.insumo("MAT-CEM")
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    vista_por_el_otro = Requisicion.objects.get(pk=propuesta.pk)

    requisiciones.enviar(g.residente, Requisicion.objects.get(pk=propuesta.pk))

    with pytest.raises(requisiciones.RequisicionRechazada, match=r"^R-1 ya se envió\.$"):
        requisiciones.quitar_insumo(otro, vista_por_el_otro, cemento)
    assert propuesta.renglones.filter(insumo=cemento).count() == 2
