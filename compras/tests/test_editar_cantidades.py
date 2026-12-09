"""«Editar cantidades» corrige de una vez los renglones de un insumo (#633): en la requisición sin
enviar, los renglones del insumo elegido se vuelven campos y «Guardar este insumo» guarda lo que
cambió; vaciar un campo (o escribir 0) quita ese renglón. Todo o nada.

En el sintético, el borrador del residente: cemento gris (MAT-CEM) 2 bulto en «Muros» del
Edificio 1, 1 bulto en «Muros» del Edificio 2 y 3 bulto en «Cimentación» del Edificio 1; arena
(MAT-ARE) 0.1 m3 en «Muros» del Edificio 1. «Muros» pide 4 bulto de cemento por lote."""

import datetime
import html
import re
from decimal import Decimal as D
from urllib.parse import urlencode, urljoin

import pytest
from django.urls import reverse

from almacen import unidades
from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda, renglon_repetido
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


def _url(requisicion) -> str:
    return reverse("compras:requisicion", args=[requisicion.pk])


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    respuesta = client.get(_url(requisicion), en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _href(enlace: str) -> str:
    return html.unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def _editar(client, requisicion, insumo, lote=None) -> tuple[str, str]:
    """Abre la requisición en el insumo (y el lote) y sigue su «Editar cantidades»: la dirección
    de la edición y lo que pinta."""
    lugar = {"insumo": insumo.pk, **({"lote": lote} if lote is not None else {})}
    enlace = elemento(_pantalla(client, requisicion, **lugar), "[data-editar-insumo]")
    assert texto(enlace) == "Editar cantidades"
    url = f"{_url(requisicion)}{_href(enlace)}"
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return url, respuesta.text


def _campos(pantalla: str) -> dict[str, str]:
    """Los campos del formulario de la edición, con lo que traen escrito."""
    formulario = elemento(pantalla, "[data-edicion]")
    campos = {}
    for etiqueta in re.findall(r"<input[^>]*>", formulario):
        nombre = re.search(r'name="([^"]+)"', etiqueta)
        if nombre is None or nombre.group(1) == "csrfmiddlewaretoken":
            continue
        valor = re.search(r'value="([^"]*)"', etiqueta)
        campos[nombre.group(1)] = html.unescape(valor.group(1)) if valor else ""
    return campos


def _a_donde(url: str, pantalla: str) -> str:
    """A dónde manda «Guardar este insumo» la edición pintada en `url`: su `action` o, sin ella,
    la misma dirección."""
    etiqueta = elemento(pantalla, "[data-edicion]").split(">", 1)[0]
    accion = re.search(r'action="([^"]*)"', etiqueta)
    return urljoin(url, html.unescape(accion.group(1))) if accion else url


def _cantidad(renglon) -> str:
    return f"cantidad-{renglon.pk}"


def _insumos(pantalla: str) -> list[str]:
    return [
        texto(insumo) for insumo in elementos(elemento(pantalla, "[data-insumos]"), "[data-insumo]")
    ]


def _partidas(pantalla: str) -> list[tuple[str, str]]:
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(pantalla, "[data-partidas]"), "[data-partida]")
    ]


def test_editar_cantidades_vuelve_campos_sus_renglones_y_guardar_cambia_el_que_cambio(client, g):
    borrador = _borrador(g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    muros_1, muros_2, cimentacion_1 = (
        borrador.renglones.get(insumo=cemento, partida=p)
        for p in (g.muros(1), g.muros(2), g.cimentacion(1))
    )
    client.force_login(g.residente)

    url, edicion = _editar(client, borrador, cemento)

    # Con «Todos los lotes», los tres renglones del cemento, cada uno con lo suyo; la arena no.
    campos = _campos(edicion)
    cantidades = {
        nombre: valor for nombre, valor in campos.items() if nombre.startswith("cantidad-")
    }
    assert cantidades == {
        _cantidad(muros_1): "2",
        _cantidad(muros_2): "1",
        _cantidad(cimentacion_1): "3",
    }
    for renglon in (muros_1, muros_2, cimentacion_1):
        assert f'name="{_cantidad(renglon)}"' in elemento(edicion, f"#renglon-{renglon.pk}")
    # Lote por lote: cada uno es su grupo, con su banda (su nombre y cuántos renglones lleva).
    partidas = elemento(edicion, "[data-partidas]")
    assert [texto(banda) for banda in elementos(partidas, "[data-banda]")] == [
        "Entrega de Edificio 1 2",
        "Entrega de Edificio 2 1",
    ]
    del_2 = elemento(partidas, '[data-grupo="Entrega de Edificio 2"]')
    assert f'name="{_cantidad(muros_2)}"' in del_2 and _cantidad(muros_1) not in del_2

    campos[_cantidad(muros_1)] = "1.5"
    respuesta = client.post(url, campos, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert "Cemento gris MAT-CEM 5.5 bulto 2 lotes · 2 partidas" in _insumos(respuesta.text)
    en_el_1 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    en_el_2 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)
    assert _partidas(en_el_1) == [("Cimentación", "3 bulto"), ("Muros", "1.5 bulto")]
    assert _partidas(en_el_2) == [("Muros", "1 bulto")]
    # La arena sigue en 0.1 m3.
    assert _partidas(_pantalla(client, borrador, insumo=arena.pk)) == [("Muros · 1 lote", "0.1 m3")]


def _cantidades(requisicion) -> dict[tuple[str, str], D]:
    """{(clave del insumo, cargo): cantidad} de sus renglones."""
    return {
        (r.insumo.clave, r.cargado_a): r.cantidad
        for r in requisicion.renglones.select_related("insumo", "partida", "lote")
    }


def test_guardar_sin_cambiar_nada_lo_dice_y_no_cambia_nada(client, g):
    borrador = _borrador(g)
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, g.insumo("MAT-CEM"))

    respuesta = client.post(url, _campos(edicion), follow=True)

    assert mensajes(respuesta.text) == ["No cambiaste ninguna cantidad."]
    assert _cantidades(borrador) == antes
    # Control: hay qué cambiar, los tres renglones del cemento y el de la arena.
    assert len(antes) == 4


def test_guardando_con_un_lote_elegido_vuelve_al_insumo_con_ese_lote(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1 = borrador.renglones.get(insumo=cemento, partida=g.muros(1))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento, lote=g.muros(1).lote_id)
    campos = _campos(edicion)
    # Con el Edificio 1 elegido, solo sus dos renglones son campos.
    assert sorted(c for c in campos if c.startswith("cantidad-")) == sorted(
        _cantidad(r) for r in borrador.renglones.filter(insumo=cemento, lote=g.muros(1).lote)
    )
    campos[_cantidad(muros_1)] = "1.5"

    respuesta = client.post(url, campos)

    de_vuelta = f"{_url(borrador)}?insumo={cemento.pk}&lote={g.muros(1).lote_id}"
    assert respuesta.url == de_vuelta
    html = client.get(respuesta.url).text
    assert texto(elemento(html, "#insumo-elegido")) == "Cemento gris MAT-CEM"
    (marcado,) = [
        lote
        for lote in elementos(elemento(html, "[data-lotes]"), "[data-lote]")
        if 'aria-current="true"' in lote.split(">", 1)[0]
    ]
    assert texto(elemento(marcado, "[data-nombre]")) == "Entrega de Edificio 1"
    # Ya no se edita: la cantidad se lee.
    assert "data-edicion" not in html
    assert _partidas(html) == [("Cimentación", "3 bulto"), ("Muros", "1.5 bulto")]


@pytest.mark.parametrize("sin_el_insumo", ["?editar=1", "?insumo={revolvedora}&editar=1"])
def test_sin_el_insumo_en_la_direccion_se_edita_el_primero_y_se_guarda(client, g, sin_el_insumo):
    """Sin insumo en la dirección, o con uno que no está en la requisición (la revolvedora), la
    pantalla abre el primero por clave, la arena: es la que se edita y se guarda."""
    borrador = _borrador(g)
    arena = borrador.renglones.get(insumo__clave="MAT-ARE")
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url = _url(borrador) + sin_el_insumo.format(revolvedora=g.insumo("EQ-REV").pk)
    edicion = client.get(url).text
    assert texto(elemento(edicion, "#insumo-elegido")) == "Arena MAT-ARE"
    campos = _campos(edicion)
    campos[_cantidad(arena)] = "0.2"

    respuesta = client.post(_a_donde(url, edicion), campos, follow=True)

    assert mensajes(respuesta.text) == ["Arena: 1 cantidad cambiada."]
    assert _cantidades(borrador) == {
        **antes,
        ("MAT-ARE", "Muros · Entrega de Edificio 1"): D("0.2"),
    }
    assert texto(elemento(respuesta.text, "#insumo-elegido")) == "Arena MAT-ARE"


def test_si_el_insumo_ya_no_esta_y_algo_va_mal_escrito_lo_dice_y_no_edita_otro(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1 = borrador.renglones.get(insumo=cemento, partida=g.muros(1))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    campos = {**_campos(edicion), _cantidad(muros_1): "abc"}
    # Mientras tanto, en otra pestaña, quita el cemento.
    requisiciones.quitar_insumo(g.residente, borrador, cemento)

    respuesta = client.post(_a_donde(url, edicion), campos, follow=True)

    assert mensajes(respuesta.text) == ["Ese renglón ya no está en la requisición."]
    assert "data-edicion" not in respuesta.text
    assert texto(elemento(respuesta.text, "#insumo-elegido")) == "Arena MAT-ARE"
    assert _cantidades(borrador) == {("MAT-ARE", "Muros · Entrega de Edificio 1"): D("0.1")}


def test_dos_renglones_en_la_misma_partida_y_lote_se_editan_cada_uno(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    (primero,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    # Un repetido de antes del ADR 0026: agregar ya lo sumaría al primero.
    segundo = renglon_repetido(borrador, g.muros(1), cemento, D("0.5"))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    campos = _campos(edicion)
    assert (campos[_cantidad(primero)], campos[_cantidad(segundo)]) == ("2", "0.5")

    respuesta = client.post(url, {**campos, _cantidad(primero): "1"}, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    primero.refresh_from_db()
    segundo.refresh_from_db()
    assert (primero.cantidad, segundo.cantidad) == (D("1"), D("0.5"))
    # Y vaciar el segundo lo quita sin tocar el primero.
    _, edicion = _editar(client, borrador, cemento)
    client.post(url, {**_campos(edicion), _cantidad(segundo): ""})
    assert [r.cantidad for r in borrador.renglones.filter(insumo=cemento)] == [D("1")]


def test_mientras_se_edita_los_lotes_siguen_editando_y_cancelar_vuelve_a_leer(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    uno, dos = g.muros(1).lote_id, g.muros(2).lote_id
    client.force_login(g.residente)
    _, edicion = _editar(client, borrador, cemento, lote=uno)

    enlaces = {
        texto(elemento(lote, "[data-nombre]")): _href(lote)
        for lote in elementos(elemento(edicion, "[data-lotes]"), "[data-lote]")
    }
    cancelar = _href(elemento(edicion, "[data-cancelar-edicion]"))

    assert enlaces == {
        "Todos los lotes 2": f"?insumo={cemento.pk}&editar=1",
        "Entrega de Edificio 1": f"?insumo={cemento.pk}&lote={uno}&editar=1",
        "Entrega de Edificio 2": f"?insumo={cemento.pk}&lote={dos}&editar=1",
    }
    assert texto(elemento(edicion, "[data-cancelar-edicion]")) == "Cancelar"
    assert cancelar == f"?insumo={cemento.pk}&lote={uno}"
    # Mientras se edita no se ofrece «Quitar el insumo»: su formulario quedaría dentro del de la
    # edición.
    assert elemento(edicion, "[data-edicion]").count("<form") == 1
    assert "data-quitar-insumo" not in edicion and 'id="quitar-insumo"' not in edicion
    leyendo = client.get(f"{_url(borrador)}{cancelar}").text
    assert "data-edicion" not in leyendo and "data-editar-insumo" in leyendo
    # Control: leyendo, los lotes no editan y sí se ofrece «Quitar el insumo».
    assert "editar=1" not in elemento(leyendo, "[data-lotes]")
    assert texto(elemento(leyendo, "[data-quitar-insumo]")) == "Quitar el insumo"


def test_con_por_agrupador_se_editan_los_renglones_y_se_vuelve_a_esa_vista(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1 = borrador.renglones.get(insumo=cemento, partida=g.muros(1))
    client.force_login(g.residente)
    leyendo = _pantalla(client, borrador, insumo=cemento.pk, vista="agrupador")
    url = f"{_url(borrador)}{_href(elemento(leyendo, '[data-editar-insumo]'))}"
    edicion = client.get(url).text
    # En la edición, cada renglón es un campo aunque la vista sume por agrupador.
    assert "data-agrupador" not in elemento(edicion, "[data-partidas]")
    campos = _campos(edicion)
    assert sum(c.startswith("cantidad-") for c in campos) == 3
    campos[_cantidad(muros_1)] = "1.5"

    respuesta = client.post(url, campos)

    assert respuesta.url == f"{_url(borrador)}?insumo={cemento.pk}&vista=agrupador"
    html = client.get(respuesta.url).text
    assert "data-agrupador" in elemento(html, "[data-partidas]")
    assert "data-edicion" not in html
    assert borrador.renglones.get(pk=muros_1.pk).cantidad == D("1.5")


def _lotes(pantalla: str) -> list[tuple[str, str]]:
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(pantalla, "[data-lotes]"), "[data-lote]")
    ]


@pytest.mark.parametrize("vacio", ["", "0"])
def test_vaciar_un_campo_o_escribir_cero_quita_ese_renglon(client, g, vacio):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1, muros_2 = (borrador.renglones.get(insumo=cemento, partida=g.muros(n)) for n in (1, 2))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    campos = _campos(edicion)
    campos[_cantidad(muros_2)] = vacio
    campos[_cantidad(muros_1)] = "2.5"

    respuesta = client.post(url, campos, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada y 1 renglón quitado."]
    assert _cantidades(borrador) == {
        ("MAT-CEM", "Muros · Entrega de Edificio 1"): D("2.5"),
        ("MAT-CEM", "Cimentación · Entrega de Edificio 1"): D("3"),
        ("MAT-ARE", "Muros · Entrega de Edificio 1"): D("0.1"),
    }
    # El Edificio 2 ya no sale entre los lotes del cemento.
    assert _lotes(_pantalla(client, borrador, insumo=cemento.pk)) == [
        ("Todos los lotes 1", "5.5 bulto"),
        ("Entrega de Edificio 1", "5.5 bulto"),
    ]


def test_vaciar_todos_sus_campos_saca_al_insumo_y_la_pantalla_abre_el_primero(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    campos = {
        nombre: "" if nombre.startswith("cantidad-") else valor
        for nombre, valor in _campos(edicion).items()
    }

    respuesta = client.post(url, campos, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 3 renglones quitados."]
    assert _insumos(respuesta.text) == ["Arena MAT-ARE 0.1 m3 1 lote · 1 partida"]
    assert texto(elemento(respuesta.text, "#insumo-elegido")) == "Arena MAT-ARE"
    assert _cantidades(borrador) == {("MAT-ARE", "Muros · Entrega de Edificio 1"): D("0.1")}


@pytest.mark.parametrize(
    ("malo", "error"),
    [
        ("abc", "No es una cantidad."),
        ("-1", "No puede ser negativa."),
        ("1.23456", "Lleva más de 4 decimales."),
    ],
)
def test_lo_que_no_es_una_cantidad_no_guarda_nada_dice_cual_y_conserva_lo_escrito(
    client, g, malo, error
):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1, muros_2 = (borrador.renglones.get(insumo=cemento, partida=g.muros(n)) for n in (1, 2))
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    campos = _campos(edicion)
    campos[_cantidad(muros_1)] = "2.5"
    campos[_cantidad(muros_2)] = malo

    respuesta = client.post(url, campos)

    assert respuesta.status_code == 200
    assert _cantidades(borrador) == antes
    # Dice cuál está mal: en su renglón y arriba de la edición.
    assert texto(elemento(elemento(respuesta.text, f"#renglon-{muros_2.pk}"), "[data-error]")) == (
        error
    )
    assert "data-error" not in elemento(respuesta.text, f"#renglon-{muros_1.pk}")
    assert texto(elemento(respuesta.text, "[data-error-de-la-edicion]")) == (
        "No se guardó nada: revisa la cantidad de Muros · Entrega de Edificio 2."
    )
    # Sigue en la edición del cemento, con lo escrito en los dos.
    escritos = _campos(respuesta.text)
    assert (escritos[_cantidad(muros_1)], escritos[_cantidad(muros_2)]) == ("2.5", malo)
    assert texto(elemento(respuesta.text, "#insumo-elegido")) == "Cemento gris MAT-CEM"


# El motivo, si rebasa el saldo por requisitar: uno para el insumo.


def _motivos(requisicion) -> dict[str, tuple[D, str]]:
    """{cargo: (cantidad, motivo)} de los renglones del cemento."""
    return {
        r.cargado_a: (r.cantidad, r.motivo_de_exceso)
        for r in requisicion.renglones.filter(insumo__clave="MAT-CEM").select_related(
            "partida", "lote"
        )
    }


def _editar_el_cemento(client, g, borrador, **cantidades) -> tuple[str, dict]:
    """La edición del cemento con todos los lotes y, en sus campos, `cantidades`
    ({"muros_1": "5"}: «Muros» del Edificio 1)."""
    cemento = g.insumo("MAT-CEM")
    url, edicion = _editar(client, borrador, cemento)
    campos = _campos(edicion)
    for nombre, cantidad in cantidades.items():
        partida, edificio = nombre.split("_")
        partida = g.muros(int(edificio)) if partida == "muros" else g.cimentacion(int(edificio))
        campos[_cantidad(borrador.renglones.get(insumo=cemento, partida=partida))] = cantidad
    return url, campos


def test_subir_hasta_el_saldo_se_guarda_sin_motivo(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="4")

    respuesta = client.post(url, campos, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _motivos(borrador)["Muros · Entrega de Edificio 1"] == (D("4"), "")


def test_rebasar_el_saldo_sin_motivo_no_guarda_y_lo_pide_y_con_motivo_se_guarda(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="4.0001")

    sin_motivo = client.post(url, campos)

    assert sin_motivo.status_code == 200
    assert _motivos(borrador)["Muros · Entrega de Edificio 1"] == (D("2"), "")
    assert "Rebasa el saldo por requisitar por 0.0001 bulto: escribe el motivo." in texto(
        elemento(sin_motivo.text, "[data-motivo]")
    )
    escritos = _campos(sin_motivo.text)
    assert escritos[_cantidad(borrador.renglones.get(partida=g.muros(1), insumo=cemento))] == (
        "4.0001"
    )

    con_motivo = client.post(url, {**escritos, "motivo": "Merma"}, follow=True)

    assert mensajes(con_motivo.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _motivos(borrador)["Muros · Entrega de Edificio 1"] == (D("4.0001"), "Merma")
    # La línea del renglón dice por cuánto rebasa (#759), también al editarlo otra vez.
    en_el_1 = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    (muros_1,) = borrador.renglones.filter(partida=g.muros(1), insumo=cemento)
    linea = "Rebasa el saldo por 0.0001 bulto. Motivo: Merma"
    assert linea in texto(elemento(en_el_1, f"#renglon-{muros_1.pk}"))
    _, otra_vez = _editar(client, borrador, cemento, lote=g.muros(1).lote_id)
    assert _cantidad(muros_1) in elemento(otra_vez, f"#renglon-{muros_1.pk}")  # control: editando
    assert linea in texto(elemento(otra_vez, f"#renglon-{muros_1.pk}"))


def test_si_uno_rebasa_sin_motivo_no_se_guarda_ninguno(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="5", muros_2="2")

    respuesta = client.post(url, campos)

    assert "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo." in texto(
        elemento(respuesta.text, "[data-motivo]")
    )
    assert _motivos(borrador) == {
        "Muros · Entrega de Edificio 1": (D("2"), ""),
        "Muros · Entrega de Edificio 2": (D("1"), ""),
        "Cimentación · Entrega de Edificio 1": (D("3"), ""),
    }


def test_el_motivo_queda_en_los_que_cambian_y_rebasan_y_no_en_los_que_no(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="5", muros_2="2")

    client.post(url, {**campos, "motivo": "Merma"})

    assert _motivos(borrador) == {
        "Muros · Entrega de Edificio 1": (D("5"), "Merma"),
        "Muros · Entrega de Edificio 2": (D("2"), ""),
        "Cimentación · Entrega de Edificio 1": (D("3"), ""),
    }


def test_el_motivo_escrito_no_toca_el_del_renglon_que_no_cambia(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    client.force_login(g.residente)
    # El del Edificio 1 rebasa con su motivo y no cambia; el del 2 sube a 6 y rebasa.
    url, campos = _editar_el_cemento(client, g, borrador, muros_2="6")

    client.post(url, {**campos, "motivo": "Lluvia"})

    assert _motivos(borrador) == {
        "Muros · Entrega de Edificio 1": (D("5"), "Merma"),
        "Muros · Entrega de Edificio 2": (D("6"), "Lluvia"),
    }


def test_el_que_ya_rebasaba_con_su_motivo_y_sigue_rebasando_lo_conserva(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="6")

    respuesta = client.post(url, campos, follow=True)  # sin escribir otro motivo

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _motivos(borrador) == {"Muros · Entrega de Edificio 1": (D("6"), "Merma")}


def test_el_que_deja_de_rebasar_queda_sin_motivo(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("5"), motivo="Merma")
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    client.force_login(g.residente)
    # Control: rebasaba y tenía su motivo.
    assert _motivos(borrador)["Muros · Entrega de Edificio 1"] == (D("5"), "Merma")
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="3")

    client.post(url, campos)

    assert _motivos(borrador) == {
        "Muros · Entrega de Edificio 1": (D("3"), ""),
        "Muros · Entrega de Edificio 2": (D("1"), ""),
    }


# La coma de miles, como la leen las celdas de «Agregar por insumo».


@pytest.mark.parametrize("escrito", ["1,000", "1000"])
def test_con_la_coma_de_miles_rebasa_igual_y_pide_el_motivo(client, g, escrito):
    borrador = _borrador(g)
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1=escrito)

    respuesta = client.post(url, campos)

    assert respuesta.status_code == 200
    assert "Rebasa el saldo por requisitar por 996 bulto: escribe el motivo." in texto(
        elemento(respuesta.text, "[data-motivo]")
    )
    assert _cantidades(borrador) == antes


@pytest.mark.parametrize(("escrito", "queda"), [("1,000", D("1000")), ("1,000.5", D("1000.5"))])
def test_con_la_coma_de_miles_y_el_motivo_se_guarda(client, g, escrito, queda):
    borrador = _borrador(g)
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1=escrito)

    respuesta = client.post(url, {**campos, "motivo": "Bodega"}, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _motivos(borrador) == {
        "Muros · Entrega de Edificio 1": (queda, "Bodega"),
        "Muros · Entrega de Edificio 2": (D("1"), ""),
        "Cimentación · Entrega de Edificio 1": (D("3"), ""),
    }
    # Los demás renglones no cambian.
    clave = ("MAT-CEM", "Muros · Entrega de Edificio 1")
    assert {k: v for k, v in _cantidades(borrador).items() if k != clave} == {
        k: v for k, v in antes.items() if k != clave
    }


@pytest.mark.parametrize("malo", ["1,5", "1,20", "1.000,5"])
def test_la_coma_fuera_de_los_miles_no_es_una_cantidad(client, g, malo):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1 = borrador.renglones.get(insumo=cemento, partida=g.muros(1))
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1=malo)

    respuesta = client.post(url, campos)

    assert respuesta.status_code == 200
    assert _cantidades(borrador) == antes
    renglon = elemento(respuesta.text, f"#renglon-{muros_1.pk}")
    assert texto(elemento(renglon, "[data-error]")) == "No es una cantidad."
    assert texto(elemento(respuesta.text, "[data-error-de-la-edicion]")) == (
        "No se guardó nada: revisa la cantidad de Muros · Entrega de Edificio 1."
    )
    assert _campos(respuesta.text)[_cantidad(muros_1)] == malo


def test_con_el_punto_decimal_se_guarda_sin_motivo(client, g):
    """Control de la anterior: «1.5» sí es una cantidad."""
    borrador = _borrador(g)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="1.5")

    respuesta = client.post(url, campos, follow=True)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _motivos(borrador)["Muros · Entrega de Edificio 1"] == (D("1.5"), "")


# Solo cambia la cantidad.


def test_el_renglon_en_otra_unidad_cambia_su_cantidad_en_ella_sin_cambiar_su_cargo(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    (en_kilo,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("150"), unidad=kilo)
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("2"))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento, lote=g.muros(1).lote_id)
    # Su campo, con su cantidad y su unidad al lado.
    renglon = elemento(edicion, f"#renglon-{en_kilo.pk}")
    assert texto(elemento(renglon, "[data-cantidad]")) == "kilo"
    campos = _campos(edicion)
    assert campos[_cantidad(en_kilo)] == "150"
    campos[_cantidad(en_kilo)] = "200"

    respuesta = client.post(url, campos, follow=True)

    assert _partidas(respuesta.text) == [
        ("Cimentación", "2 bulto"),
        ("Muros", "200 kilo = 4 bulto"),
    ]
    en_kilo.refresh_from_db()
    assert (en_kilo.unidad_de_compra, en_kilo.unidad, en_kilo.factor) == (kilo, "kilo", D("0.02"))
    assert (en_kilo.partida, en_kilo.lote) == (g.muros(1), g.muros(1).lote)


# Quién edita y cuándo.


def test_el_borrador_de_otro_residente_no_se_edita(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="1.5")
    antes = _cantidades(borrador)

    client.force_login(otro)
    assert client.post(url, campos).status_code == 404
    assert _cantidades(borrador) == antes

    # Control: su dueño sí la guarda.
    client.force_login(g.residente)
    assert client.post(url, campos).status_code == 302
    assert borrador.renglones.get(insumo=cemento, partida=g.muros(1)).cantidad == D("1.5")


def test_la_edicion_de_un_insumo_de_otra_obra_responde_404(client, g):
    borrador = _borrador(g)
    muros_1 = borrador.renglones.get(insumo__clave="MAT-CEM", partida=g.muros(1))
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")  # las mismas claves, otra obra
    antes = _cantidades(borrador)
    client.force_login(g.residente)
    ajeno = f"{_url(borrador)}?insumo={fresnos.insumo('MAT-CEM').pk}&editar=1"

    assert client.post(ajeno, {_cantidad(muros_1): "1.5"}).status_code == 404
    assert _cantidades(borrador) == antes
    # Control: con el de su obra, sí.
    suyo = f"{_url(borrador)}?insumo={g.insumo('MAT-CEM').pk}&editar=1"
    assert client.post(suyo, {_cantidad(muros_1): "1.5"}).status_code == 302
    assert borrador.renglones.get(pk=muros_1.pk).cantidad == D("1.5")


def test_quien_no_edita_requisiciones_no_guarda_la_propuesta_y_quien_si_la_guarda(
    client, g, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento = g.insumo("MAT-CEM")
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("4"))],
        necesidades={},
    )
    (renglon,) = propuesta.renglones.all()
    client.force_login(g.residente)
    url, edicion = _editar(client, propuesta, cemento)
    campos = {**_campos(edicion), _cantidad(renglon): "3"}
    # Compras ve las requisiciones de la obra, pero no las arma.
    client.force_login(g.compras)

    assert client.post(url, campos).status_code == 403
    assert propuesta.renglones.get().cantidad == D("4")

    client.force_login(g.residente)
    assert client.post(url, campos).status_code == 302
    assert propuesta.renglones.get().cantidad == D("3")


def test_la_requisicion_enviada_no_ofrece_editar_y_la_edicion_a_mano_da_404(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)
    url, campos = _editar_el_cemento(client, g, borrador, muros_1="1.5")
    # Control: sin enviar la ofrece.
    assert "data-editar-insumo" in _pantalla(client, borrador, insumo=cemento.pk)
    requisiciones.enviar(g.residente, borrador)
    antes = _cantidades(borrador)

    enviada = _pantalla(client, borrador, insumo=cemento.pk)
    respuesta = client.post(url, campos)

    assert "Editar cantidades" not in enviada and "data-editar-insumo" not in enviada
    assert "data-edicion" not in _pantalla(client, borrador, insumo=cemento.pk, editar="1")
    assert respuesta.status_code == 404
    assert _cantidades(borrador) == antes


def test_si_otro_quito_un_renglon_no_se_guarda_ninguno_y_se_ve_lo_que_queda(
    client, g, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    cemento = g.insumo("MAT-CEM")
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("4")), Propuesto(cemento, g.muros(2), D("4"))],
        necesidades={},
    )
    muros_1, muros_2 = (propuesta.renglones.get(partida=g.muros(n)) for n in (1, 2))
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    client.force_login(g.residente)
    url, campos = _editar(client, propuesta, cemento)
    campos = _campos(campos)
    # Mientras tanto, el otro residente quita el del Edificio 2.
    client.force_login(otro)
    del_otro = _campos(_editar(client, propuesta, cemento)[1])
    quitado = client.post(url, {**del_otro, _cantidad(muros_2): ""}, follow=True)
    assert mensajes(quitado.text) == ["Cemento gris: 1 renglón quitado."]
    client.force_login(g.residente)

    respuesta = client.post(
        url, {**campos, _cantidad(muros_1): "3", _cantidad(muros_2): "2"}, follow=True
    )

    assert mensajes(respuesta.text) == ["Ese renglón ya no está en la requisición."]
    assert propuesta.renglones.get().cantidad == D("4")
    assert _lotes(respuesta.text) == [
        ("Todos los lotes 1", "4 bulto"),
        ("Entrega de Edificio 1", "4 bulto"),
    ]
    assert _partidas(respuesta.text) == [("Muros · 1 lote", "4 bulto")]


def test_la_cantidad_de_un_renglon_de_4301_cifras_se_ignora_como_el_campo_que_no_es_de_uno(
    client, g
):
    """`cantidad-<4,301 cifras>` (más cifras de las que `int` lee) daba error 500 al leerle el pk
    (tarjeta 10 de la revisión de arquitectura del 9 dic 2026): no se lee, así que no es la
    cantidad de un renglón; se ignora, como cualquier campo que no es de la edición, y lo demás
    se guarda. Va como lo manda el formulario, sin `enctype`."""
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    muros_1 = borrador.renglones.get(insumo=cemento, partida=g.muros(1))
    client.force_login(g.residente)
    url, edicion = _editar(client, borrador, cemento)
    datos = _campos(edicion) | {_cantidad(muros_1): "1.5", f"cantidad-{'1' * 4301}": "7"}

    respuesta = client.post(
        _a_donde(url, edicion),
        urlencode(datos),
        content_type="application/x-www-form-urlencoded",
        follow=True,
    )

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    muros_1.refresh_from_db()
    assert muros_1.cantidad == D("1.5")
