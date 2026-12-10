"""La salida del almacén por concepto y lote (spec #667, ticket 667I): elegido el insumo, salen
los conceptos de las requisiciones con que llegó, cada uno con su campo, y un envío registra una
salida por cada campo con cantidad, con un solo «quién recibe» y una sola unidad, todo o nada.

Caso base: Bosques Arboleda. R-1, la más antigua, se capturó con el Edificio 2 primero: cemento
gris 6 bultos en Muros E2 (rebasa su explosión de 4) y 4 en Muros E1. R-2 pide cemento 5 bultos
en Muros E3 y arena 0.8 m3 en Muros E1. Cemex cotiza el cemento a $195 el bulto y la arena a $380
el m3, y el cemento llega completo al almacén: la existencia es de 15 bultos.
"""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from almacen import libro, salidas, unidades
from almacen.unidades import Cantidad
from compras import pedidos, recepciones
from compras.tests import test_recepciones as base
from compras.tests.utiles import cemento_en_tres_lotes
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

# Las fixtures de `test_recepciones`: la obra, el almacenista, Cemex, la empresa y la foto.
g, almacenista, cemex, robledo, foto = (
    base.g,
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
)

MUROS = [
    "Muros · Entrega de Edificio 1",
    "Muros · Entrega de Edificio 2",
    "Muros · Entrega de Edificio 3",
]


@pytest.fixture
def cemento(g, almacenista, cemex, robledo, foto):
    """El caso base, con el cemento recibido completo al almacén (15 bultos)."""
    cemento = g.insumo("MAT-CEM")
    cemento_en_tres_lotes(g, cemex)
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    del_cemento = {r: r.comprometida for r in pedido.renglones.all() if r.insumo == cemento}
    recepciones.recibir(almacenista, pedido, del_cemento, ficha_de_la_foto=foto(pedido))
    assert libro.existencia(cemento) == D("15")
    return cemento


def _nueva(g, **consulta) -> str:
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in consulta.items()) if consulta else "")


def _conceptos(html: str) -> list[str]:
    return [texto(elemento(r, "[data-nombre]")) for r in elementos(html, "[data-concepto]")]


def test_elegido_el_insumo_salen_los_conceptos_de_sus_requisiciones_cada_uno_con_su_campo(
    client, g, almacenista, cemento
):
    client.force_login(almacenista)

    html = client.get(_nueva(g, insumo=cemento.pk)).content.decode()

    # En el orden del árbol, no en el de captura ni en el de las requisiciones.
    assert _conceptos(html) == MUROS
    for edificio in (1, 2, 3):
        renglon = elemento(html, f"[data-concepto={g.muros(edificio).pk}]")
        assert f'name="cantidad-{g.muros(edificio).pk}"' in renglon
    assert len(elementos(html, "[data-quien-recibe]")) == 1
    assert len(elementos(html, "[data-selector-de-unidad]")) == 1


def test_la_captura_dice_partida_y_no_concepto(client, g, almacenista, cemento):
    """En la app, lo que recibe cargos es la partida de control («partida»); un concepto es un
    renglón del presupuesto de Opus (decisión del 21 nov 2026)."""
    client.force_login(almacenista)

    contenido = texto(elemento(client.get(_nueva(g, insumo=cemento.pk)).text, "#contenido"))

    assert "Cemento gris: ¿cuánto a cada partida?" in contenido
    assert "Partida y lote" in contenido
    assert "Agregar otra partida" in contenido
    assert "«Le toca» es lo recibido al almacén para esa partida" in contenido
    assert "concepto" not in contenido.lower()


def test_un_insumo_con_existencia_y_sin_requisiciones_sigue_los_pasos_de_hoy(
    client, g, almacenista, cemento
):
    revolvedora = g.insumo("EQ-REV")
    libro.registrar_entrada(
        revolvedora, Cantidad(D("7")), costo_unitario=D("10"), origen=g.obra, quien=almacenista
    )
    client.force_login(almacenista)

    sin_requisiciones = client.get(_nueva(g, insumo=revolvedora.pk))
    con_requisiciones = client.get(_nueva(g, insumo=cemento.pk))

    assert "almacen/salida_partida.html" in [t.name for t in sin_requisiciones.templates]
    assert not elementos(sin_requisiciones.content.decode(), "[data-concepto]")
    # Control: el cemento, que sí llegó con requisiciones, abre la captura por concepto.
    assert _conceptos(con_requisiciones.content.decode()) == MUROS

    # Los pasos que siguen, los de hoy: el lote y la captura de una salida a una partida.
    lotes = client.get(_nueva(g, insumo=revolvedora.pk, posicion=g.cimentacion(1).pk))
    captura = _nueva(g, insumo=revolvedora.pk, p=g.cimentacion(1).pk)
    respuesta = client.post(
        captura,
        {**envio_al_abrir(client, captura), "cantidad": "3", "unidad": "", "otro": "Juan Pérez"},
    )

    assert "almacen/salida_lote.html" in [t.name for t in lotes.templates]
    (salida,) = salidas.de_la_obra(g.obra)
    assert respuesta.url == reverse("almacen:salida", args=[salida.pk])
    assert (salida.insumo, salida.partida, salida.cantidad) == (
        revolvedora,
        g.cimentacion(1),
        D("3"),
    )
    assert libro.existencia(revolvedora) == D("4")


def _envio(client, g, cemento, cantidades: dict, *, otro="Juan Pérez", unidad="", follow=False):
    """Un envío desde la pantalla que abre: cada uno es un formulario nuevo (spec #61)."""
    url = _nueva(g, insumo=cemento.pk)
    datos = envio_al_abrir(client, url) | {f"cantidad-{p.pk}": c for p, c in cantidades.items()}
    datos |= {"unidad": unidad, "recibe": "", "otro": otro, "nota": ""}
    return client.post(url, datos, follow=follow)


def test_un_envio_registra_una_salida_por_cada_campo_con_cantidad_con_un_solo_quien_recibe(
    client, g, almacenista, cemento
):
    client.force_login(almacenista)

    respuesta = _envio(client, g, cemento, {g.muros(1): "4", g.muros(3): "2"})

    assert respuesta.status_code == 302
    assert respuesta.url == reverse("almacen:salidas", args=[g.obra.pk])
    registradas = sorted(salidas.de_la_obra(g.obra), key=lambda s: s.cantidad)
    assert [(s.partida, s.lote, s.cantidad) for s in registradas] == [
        (g.muros(3), g.muros(3).lote, D("2")),
        (g.muros(1), g.muros(1).lote, D("4")),
    ]
    assert [s.recibe for s in registradas] == ["Juan Pérez", "Juan Pérez"]
    assert libro.existencia(cemento) == D("9")


def test_el_envio_va_en_una_sola_unidad(client, g, almacenista, cemento):
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    client.force_login(almacenista)

    _envio(client, g, cemento, {g.muros(1): "100", g.muros(2): "50"}, unidad=kilo.pk)

    registradas = sorted(salidas.de_la_obra(g.obra), key=lambda s: s.cantidad)
    assert [(s.partida, s.cantidad, s.unidad_de_compra) for s in registradas] == [
        (g.muros(2), D("50"), kilo),
        (g.muros(1), D("100"), kilo),
    ]
    assert libro.cargado([g.muros(1), g.muros(2)], [cemento]) == {
        (g.muros(1).pk, cemento.pk): D("2"),
        (g.muros(2).pk, cemento.pk): D("1"),
    }
    assert libro.existencia(cemento) == D("12")


def test_la_suma_no_rebasa_la_existencia_y_no_se_registra_ninguna(client, g, almacenista, cemento):
    client.force_login(almacenista)

    rechazado = _envio(client, g, cemento, {g.muros(1): "10", g.muros(2): "6"})  # 16 contra 15

    assert rechazado.status_code == 200
    formulario = texto(elemento(rechazado.content.decode(), "[data-salida-por-concepto]"))
    assert "salen 16 bulto y hay 15 bulto en el almacén: no se registró ninguna" in formulario
    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("15")

    # Control: 9 y 6 son justo la existencia.
    _envio(client, g, cemento, {g.muros(1): "9", g.muros(2): "6"})

    assert salidas.de_la_obra(g.obra).count() == 2
    assert libro.existencia(cemento) == D("0")


def test_si_una_salida_del_envio_se_rechaza_no_queda_ninguna(g, almacenista, cemento):
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    with pytest.raises(salidas.SalidaRechazada, match="ya no está en el presupuesto vigente"):
        salidas.registrar_envio(
            almacenista, cemento, {g.muros(1): D("4"), muros_del_3: D("2")}, recibe="Juan Pérez"
        )

    assert not salidas.de_la_obra(g.obra).exists()
    assert libro.existencia(cemento) == D("15")


def test_un_concepto_que_se_dejo_de_proponer_rechaza_todo_el_envio(client, g, almacenista, cemento):
    muros_del_3 = g.muros(3)
    client.force_login(almacenista)
    assert f"cantidad-{muros_del_3.pk}" in client.get(_nueva(g, insumo=cemento.pk)).content.decode()
    publicar_sintetico(g.obra, modificado_en_opus())  # entre la pantalla y el envío

    respuesta = _envio(client, g, cemento, {g.muros(1): "4", muros_del_3: "2"})

    formulario = texto(elemento(respuesta.content.decode(), "[data-salida-por-concepto]"))
    assert "La lista de partidas cambió" in formulario
    assert not salidas.de_la_obra(g.obra).exists()
    # Control: sin él, el envío pasa.
    _envio(client, g, cemento, {g.muros(1): "4"})
    assert [s.partida for s in salidas.de_la_obra(g.obra)] == [g.muros(1)]


def test_un_envio_sin_ninguna_cantidad_se_rechaza(client, g, almacenista, cemento):
    client.force_login(almacenista)

    respuesta = _envio(client, g, cemento, {g.muros(1): "", g.muros(2): ""})

    formulario = texto(elemento(respuesta.content.decode(), "[data-salida-por-concepto]"))
    assert "Escribe cuánto sale a al menos una partida." in formulario
    assert not salidas.de_la_obra(g.obra).exists()


def test_agregar_otro_concepto_lleva_a_los_pasos_de_hoy(client, g, almacenista, cemento):
    client.force_login(almacenista)
    captura = client.get(_nueva(g, insumo=cemento.pk)).content.decode()
    (enlace,) = re.findall(r'href="([^"]+)"', elemento(captura, "[data-otro-concepto]"))
    enlace = unescape(enlace)

    partidas = client.get(enlace)
    volver = elemento(partidas.content.decode(), "[data-por-concepto]")
    assert texto(volver) == "Volver a las partidas de sus requisiciones"
    lotes = client.get(_nueva(g, insumo=cemento.pk, posicion=g.cimentacion(1).pk))
    captura = _nueva(g, insumo=cemento.pk, p=g.cimentacion(1).pk)
    respuesta = client.post(
        captura,
        {**envio_al_abrir(client, captura), "cantidad": "3", "unidad": "", "otro": "Juan Pérez"},
    )

    assert "almacen/salida_partida.html" in [t.name for t in partidas.templates]
    assert "almacen/salida_lote.html" in [t.name for t in lotes.templates]
    (salida,) = salidas.de_la_obra(g.obra)
    assert respuesta.url == reverse("almacen:salida", args=[salida.pk])
    assert (salida.partida, salida.lote, salida.cantidad) == (
        g.cimentacion(1),
        g.cimentacion(1).lote,
        D("3"),
    )
    assert libro.existencia(cemento) == D("12")


@pytest.mark.parametrize(("cantidad", "marcada"), [("5", True), ("4", False)])
def test_lo_que_rebasa_la_explosion_del_concepto_se_marca_fuera_de_explosion(
    client, g, almacenista, cemento, cantidad, marcada
):
    """Muros E1 explota 4 bultos de cemento."""
    client.force_login(almacenista)

    respuesta = _envio(client, g, cemento, {g.muros(1): cantidad, g.muros(2): "1"}, follow=True)

    por_partida = {s.partida: s.fuera_de_explosion for s in salidas.de_la_obra(g.obra)}
    assert por_partida == {g.muros(1): marcada, g.muros(2): False}
    avisos = [m for m in mensajes(respuesta.content.decode()) if "fuera de explosión" in m]
    if marcada:
        assert len(avisos) == 1
        assert "«Muros · Entrega de Edificio 1»" in avisos[0]
        assert "Edificio 2" not in avisos[0]
    else:
        assert avisos == []


def test_sin_javascript_la_existencia_y_le_toca_se_leen_en_la_de_opus_como_hoy(
    client, g, almacenista, cemento
):
    """Con JavaScript siguen a la unidad elegida (`test_salida_por_concepto_en_navegador.py`)."""
    unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    unidades.definir(g.compras, cemento, "caja", D("7"))
    client.force_login(almacenista)

    contenido = elemento(client.get(_nueva(g, insumo=cemento.pk)).content.decode(), "#contenido")

    assert texto(elemento(contenido, "[data-existencia]")) == "hay 15 bulto"
    assert [texto(e) for e in elementos(contenido, "[data-equivale]")] == [
        "= 2.1429 caja",
        "= 750 kilo",
    ]
    # Su equivalente en la de Opus solo se ve con JavaScript, con otra unidad elegida.
    assert re.search(r"<span [^>]*data-existencia-en-opus hidden>", contenido)
    le_toca = [
        texto(elemento(r, "[data-referencia]")) for r in elementos(contenido, "[data-concepto]")
    ]
    assert le_toca == ["4 bulto", "6 bulto", "5 bulto"]
