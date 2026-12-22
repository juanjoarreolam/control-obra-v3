"""«Agregar por insumo» sin restos que se lean «0» (#689, spec #688). La sugerencia de cada celda
es lo que le falta hacia abajo a 4 decimales: pedirla deja un resto menor a 0.0001 cuando lo que
falta trae más decimales. La celda con ese resto (menos de un paso de la captura en unidad de Opus)
ya no sale en «Las cantidades» y cuenta en «sin saldo», salvo la que llegó escrita en un envío; el
paso 1 dice «Agotado» del insumo al que le queda menos de 0.0001 en la obra y entonces se lee «0».

En la obra sintética (`arboleda()`), en cada «Entrega de Edificio n» la Cimentación pide 61.20204
bulto de cemento gris y los Muros 4; en la obra, 195.60612 bulto. La arena: 0.240008 m3 en cada
Cimentación y 0.8 en cada Muros; 3.120024 m3 en la obra. La Cimentación sugiere 61.202 (quedan
0.00004). Unidades del cemento: «kilo» (1 kilo = 0.02 bulto) y «caja» (1 caja = 7 bulto)."""

import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from almacen import unidades
from compras import requisiciones
from compras.tests.test_agregar_por_insumo import _continuar, _elegidos, _fila
from compras.tests.test_agregar_por_insumo import _paso as _paso_1
from compras.tests.test_agregar_por_insumo_cantidades import (
    _campo,
    _celdas,
    _de_insumo,
    _en_la_direccion,
    _enviada,
    _escrito,
    _falta_en_la_lista,
    _lotes,
    _no_se_agrego,
    _partidas_con_todos_los_lotes,
    _paso,
    _renglones,
    _sugiere,
    _tabla_de_lotes,
    _url,
)
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, etiqueta, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


def _sin_saldo(html: str) -> str:
    return texto(elemento(html, "[data-sin-saldo]"))


def _cuenta(html: str, insumo) -> str:
    fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-cuenta]"))


def _del_edificio(g, n) -> set[int]:
    return {g.cimentacion(n).pk, g.muros(n).pk}


# Criterio 1: la celda a la que le falta menos de 0.0001 bulto no sale.


def test_lo_ya_requisitado_con_su_sugerencia_no_deja_al_edificio_1_con_0_bulto(client, g, cemento):
    _enviada(g, (g.cimentacion(1), cemento, "61.202"), (g.muros(1), cemento, "4"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 2 · 130.4041 bulto",
        "Entrega de Edificio 2 · 65.202 bulto",
        "Entrega de Edificio 3 · 65.202 bulto",
    ]
    assert _sin_saldo(html) == "2 sin saldo no salen"
    assert _falta_en_la_lista(html, cemento) == "faltan 130.4041"
    assert _cuenta(html, cemento) == "2 lotes · 2 partidas"
    # Ninguna celda del Edificio 1; las de los otros dos, sí.
    assert _celdas(html, cemento) == _del_edificio(g, 2) | _del_edificio(g, 3)


def test_con_3_9999_en_los_muros_su_celda_sale_y_sugiere_0_0001(client, g, cemento):
    _enviada(g, (g.muros(1), cemento, "3.9999"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert g.muros(1).pk in _celdas(html, cemento)
    assert _sugiere(html, cemento, g.muros(1)) == "0.0001"
    assert "data-sin-saldo" not in html


def test_con_3_99991_en_los_muros_su_celda_no_sale_y_su_lote_no_suma_el_resto(client, g, cemento):
    _enviada(g, (g.muros(1), cemento, "3.99991"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert g.muros(1).pk not in _celdas(html, cemento)
    assert _sin_saldo(html) == "1 sin saldo no sale"
    assert "Entrega de Edificio 1 · 61.202 bulto" in _tabla_de_lotes(html, cemento)
    # Control: la Cimentación del mismo lote sí sale.
    assert g.cimentacion(1).pk in _celdas(html, cemento)


def test_se_mide_por_celda_aunque_los_restos_del_lote_sumen_0_0001(client, g, cemento):
    _enviada(g, (g.cimentacion(1), cemento, "61.202"), (g.muros(1), cemento, "3.99994"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _celdas(html, cemento) == _del_edificio(g, 2) | _del_edificio(g, 3)
    assert _tabla_de_lotes(html, cemento)[0] == "Todos los lotes 2 · 130.4041 bulto"
    assert "Entrega de Edificio 1" not in texto(elemento(_de_insumo(html, cemento), "[data-lotes]"))
    assert _sin_saldo(html) == "2 sin saldo no salen"


def _con_restos_en_caja(g, borrador, cemento, caja):
    """El borrador con 8.7431 caja en cada Cimentación y 0.5714 en cada Muros: quedan 0.00034 y
    0.0002 bulto en cada celda."""
    for n in (1, 2, 3):
        requisiciones.agregar(borrador, [g.cimentacion(n)], cemento, D("8.7431"), unidad=caja)
        requisiciones.agregar(borrador, [g.muros(n)], cemento, D("0.5714"), unidad=caja)


@pytest.fixture
def caja(g, cemento):
    unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def test_se_mide_en_bulto_y_no_en_la_unidad_elegida(client, g, borrador, cemento, caja):
    _con_restos_en_caja(g, borrador, cemento, caja)
    client.force_login(g.residente)
    seis = _del_edificio(g, 1) | _del_edificio(g, 2) | _del_edificio(g, 3)

    en_caja = _paso(client, borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})
    en_bulto = _paso(client, borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": ""})

    assert _celdas(en_caja.text, cemento) == seis
    for n in (1, 2, 3):
        assert _sugiere(en_caja.text, cemento, g.cimentacion(n)) == "0"
        assert _sugiere(en_caja.text, cemento, g.muros(n)) == "0"
    assert _celdas(en_bulto.text, cemento) == seis
    for n in (1, 2, 3):
        assert _sugiere(en_bulto.text, cemento, g.cimentacion(n)) == "0.0003"
        assert _sugiere(en_bulto.text, cemento, g.muros(n)) == "0.0002"
    assert "data-sin-saldo" not in en_caja.text
    assert "data-sin-saldo" not in en_bulto.text


def test_con_solo_el_edificio_1_y_su_resto_no_hay_que_agregar(client, g, cemento):
    _enviada(g, (g.cimentacion(1), cemento, "61.202"), (g.muros(1), cemento, "4"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador, [cemento], _lotes(g, 1)).text

    assert texto(elemento(html, "[data-vacio]")) == (
        "Ninguna partida con saldo pide esos insumos en esos lotes."
    )
    assert _sin_saldo(html) == "2 sin saldo no salen"
    assert "data-agregar" not in html
    assert "Agregar a la requisición" not in html
    # Enter no manda nada: el primer botón de envío está deshabilitado, y no pulsa «Agregar» otra
    # partida, que sí sale.
    formulario = elemento(html, "[data-captura-por-insumo]")
    assert " disabled" in etiqueta(formulario, "[data-al-pulsar-enter]")
    assert 0 < formulario.index("data-al-pulsar-enter") < formulario.index('name="agregar-otra"')
    # Control: con el Edificio 2 también marcado, salen sus dos celdas.
    con_el_2 = _paso(client, borrador, [cemento], _lotes(g, 1, 2)).text
    assert _celdas(con_el_2, cemento) == _del_edificio(g, 2)
    assert texto(elemento(con_el_2, "[data-agregar]")) == "Agregar a la requisición"


def test_la_cimentacion_con_su_resto_elegida_en_agregar_otra_partida_no_suma_el_resto(
    client, g, cemento
):
    """Ya requisitada con su sugerencia en los tres lotes, la Cimentación no sale; elegida con
    «Agregar otra partida», sale en cada lote sin sugerencia y sus 0.00004 cuentan como nada: en
    bulto y en kilo (0.002 kilo), porque se mide en la unidad de Opus."""
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    _enviada(g, *((g.cimentacion(n), cemento, "61.202") for n in (1, 2, 3)))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    otra = f"{cemento.pk}-{g.cimentacion(1).pk}"

    html = _paso(client, borrador, [cemento], _lotes(g), otra=otra).text
    en_kilo = _paso(
        client, borrador, [cemento], _lotes(g), otra=otra, **{f"unidad-{cemento.pk}": kilo.pk}
    ).text

    seis = _del_edificio(g, 1) | _del_edificio(g, 2) | _del_edificio(g, 3)
    assert _celdas(html, cemento) == seis
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 12 bulto",
        "Entrega de Edificio 1 · 4 bulto",
        "Entrega de Edificio 2 · 4 bulto",
        "Entrega de Edificio 3 · 4 bulto",
    ]
    assert _falta_en_la_lista(html, cemento) == "faltan 12"
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 3 lotes faltan 0 bulto",
        "Muros · 3 lotes faltan 12 bulto",
    ]
    assert _tabla_de_lotes(en_kilo, cemento)[:2] == [
        "Todos los lotes 3 · 600 kilo",
        "Entrega de Edificio 1 · 200 kilo",
    ]
    assert _partidas_con_todos_los_lotes(en_kilo, cemento) == [
        "Cimentación · 3 lotes faltan 0 kilo",
        "Muros · 3 lotes faltan 600 kilo",
    ]


# Criterio 2: lo escrito en una celda que se queda con un resto mientras se captura no se pierde.


def _abierto_y_otro_pide_la_cimentacion(client, g, borrador, cemento) -> tuple[str, list[str]]:
    """Abre el paso con todo el saldo y, antes de agregar, otra requisición se envía con 61.202 en
    la Cimentación del Edificio 1 (quedan 0.00004). La dirección del paso y sus campos."""
    client.force_login(g.residente)
    url = f"{_url(borrador)}?{urlencode(_en_la_direccion([cemento], _lotes(g)), doseq=True)}"
    campos = re.findall(r'name="(q-\d+-\d+)"', client.get(url).text)
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    enviada = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(enviada, [g.cimentacion(1)], cemento, D("61.202"))
    requisiciones.enviar(otro, enviada)
    return url, campos


def test_lo_escrito_en_la_celda_que_se_quedo_con_un_resto_sigue_y_pide_motivo(
    client, g, borrador, cemento
):
    url, campos = _abierto_y_otro_pide_la_cimentacion(client, g, borrador, cemento)
    escrito = {_campo(cemento, g.cimentacion(1)): "2"}

    respuesta = client.post(url, {c: escrito.get(c, "") for c in campos}, follow=True)

    _no_se_agrego(respuesta, borrador)
    html = respuesta.text
    assert texto(elemento(html, "[data-error-de-la-captura]")) == (
        "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
    )
    assert texto(elemento(_de_insumo(html, cemento), "[data-falta-motivo]")) == (
        "Rebasa el saldo por requisitar por 1.99996 bulto: escribe el motivo."
    )
    assert _escrito(html, cemento, g.cimentacion(1)) == "2"


def test_con_su_motivo_se_agrega_lo_escrito_en_la_celda_con_un_resto(client, g, borrador, cemento):
    url, campos = _abierto_y_otro_pide_la_cimentacion(client, g, borrador, cemento)
    escrito = {_campo(cemento, g.cimentacion(1)): "2"}
    client.post(url, {c: escrito.get(c, "") for c in campos})

    respuesta = client.post(
        url,
        {c: escrito.get(c, "") for c in campos} | {f"motivo-{cemento.pk}": "Colado extra"},
        follow=True,
    )

    assert respuesta.redirect_chain == [(reverse("compras:requisicion", args=[borrador.pk]), 302)]
    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    assert _renglones(borrador) == {
        ("MAT-CEM", "Cimentación", "Entrega de Edificio 1", D("2"), "bulto"),
    }
    assert borrador.renglones.get().motivo_de_exceso == "Colado extra"


def test_abierto_de_nuevo_sin_lo_escrito_la_celda_con_un_resto_ya_no_sale(
    client, g, borrador, cemento
):
    url, campos = _abierto_y_otro_pide_la_cimentacion(client, g, borrador, cemento)
    escrito = {_campo(cemento, g.cimentacion(1)): "2"}
    client.post(url, {c: escrito.get(c, "") for c in campos})

    html = client.get(url).text

    assert g.cimentacion(1).pk not in _celdas(html, cemento)
    assert _sin_saldo(html) == "1 sin saldo no sale"
    # Control: los Muros del mismo lote siguen saliendo.
    assert g.muros(1).pk in _celdas(html, cemento)


# Criterio 4: el paso 1 dice «Agotado» del insumo al que le queda menos de 0.0001 en la obra.


def _saldo_en_el_paso_1(html: str, insumo) -> str:
    """Lo que el paso 1 dice del saldo del insumo: «Por requisitar en la obra: 0 bulto ·
    Agotado»."""
    fila = _fila(html, insumo)
    saldo = texto(elemento(fila, "[data-saldo]"))
    if "data-agotado" in fila:
        return f"{saldo} · {texto(elemento(fila, '[data-agotado]'))}"
    return saldo


def _toda_la_obra(g, cemento, cimentacion_del_3):
    """4 bulto en cada Muros, 61.20204 en la Cimentación de los Edificios 1 y 2 y
    `cimentacion_del_3` en la del 3, en una requisición enviada."""
    _enviada(
        g,
        *((g.muros(n), cemento, "4") for n in (1, 2, 3)),
        (g.cimentacion(1), cemento, "61.20204"),
        (g.cimentacion(2), cemento, "61.20204"),
        (g.cimentacion(3), cemento, cimentacion_del_3),
    )


def test_con_0_00004_en_la_obra_el_cemento_se_lee_0_y_agotado(client, g, cemento):
    _toda_la_obra(g, cemento, "61.202")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_1(client, borrador).text

    assert _saldo_en_el_paso_1(html, cemento) == "Por requisitar en la obra: 0 bulto · Agotado"
    # Control: la arena, sin pedir.
    assert _saldo_en_el_paso_1(html, g.insumo("MAT-ARE")) == "Por requisitar en la obra: 3.12 m3"


@pytest.mark.parametrize(
    ("cimentacion_del_3", "se_lee"),
    [
        ("61.20194", "Por requisitar en la obra: 0.0001 bulto"),
        ("61.20195", "Por requisitar en la obra: 0 bulto · Agotado"),
    ],
)
def test_agotado_desde_menos_de_0_0001_en_la_obra(client, g, cemento, cimentacion_del_3, se_lee):
    _toda_la_obra(g, cemento, cimentacion_del_3)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == se_lee


def test_el_cemento_agotado_por_un_resto_se_sigue_marcando(client, g, cemento):
    _toda_la_obra(g, cemento, "61.202")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(client, borrador, cemento)

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _elegidos(respuesta.text) == ["MAT-CEM"]


def test_lo_rebasado_no_se_lee_0(client, g, cemento):
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("197.60612"), motivo="Toda la obra")
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_1(client, borrador).text

    assert _saldo_en_el_paso_1(html, cemento) == "Por requisitar en la obra: -2 bulto · Agotado"


def test_restos_en_varios_lotes_no_agotan_la_obra_pero_no_dejan_celdas(client, g, cemento):
    _enviada(
        g,
        *((g.cimentacion(n), cemento, "61.202") for n in (1, 2, 3)),
        *((g.muros(n), cemento, "4") for n in (1, 2, 3)),
    )
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_1(client, borrador).text
    cantidades = _paso(client, borrador, [cemento], _lotes(g)).text

    assert _saldo_en_el_paso_1(html, cemento) == "Por requisitar en la obra: 0.0001 bulto"
    assert texto(elemento(cantidades, "[data-vacio]")) == (
        "Ninguna partida con saldo pide esos insumos en esos lotes."
    )
    assert _sin_saldo(cantidades) == "6 sin saldo no salen"
