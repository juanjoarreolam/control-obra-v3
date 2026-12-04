"""«Agregar por insumo» lee sus restos con la regla del paso 1 (#740, spec #739). Lo que le queda
al insumo en la obra a menos de 0.0001 de cero, de un lado o del otro, se lee «0» en el paso 1 (y
en el encabezado «Saldo de la obra» de #723, en cada unidad). En una unidad de compra, lo que falta
en la lista, en «Todos los lotes», en cada lote, en cada partida y en cada agrupador es lo que
suman las sugerencias de sus celdas en esa unidad; en la de Opus, como hoy. El aviso de que se
agota el saldo de la obra sale cuando el insumo deja de poder pedirse (`se_puede_pedir` antes y
después).

En la obra sintética (`arboleda()`), en cada «Entrega de Edificio n» la Cimentación pide 61.20204
bulto de cemento gris (sugiere 61.202) y los Muros 4; en la obra, 195.60612 bulto. La arena pide
3.12 m3 en la obra. Unidades del cemento: «kilo» (1 kilo = 0.02 bulto) y «caja» (1 caja = 7 bulto):
en caja, la Cimentación sugiere 8.7431 y los Muros 0.5714."""

import datetime
import json
import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from almacen import unidades
from compras import previas, requisiciones
from compras.tests.test_agregar_por_insumo import _continuar, _elegidos
from compras.tests.test_agregar_por_insumo import _paso as _paso_1
from compras.tests.test_agregar_por_insumo_cantidades import (
    _campo,
    _de_insumo,
    _en_la_direccion,
    _falta_en_la_lista,
    _lotes,
    _partidas_con_todos_los_lotes,
    _paso,
    _sugiere,
    _tabla_de_lotes,
    _url,
    _ya_lleva,
)
from compras.tests.test_agregar_por_insumo_restos import (
    _con_restos_en_caja,
    _saldo_en_el_paso_1,
)
from compras.tests.test_agregar_por_insumo_unidad import _agregar as _agregar_en_su_unidad
from compras.tests.utiles import arboleda
from tests.elementos import elemento, elementos, mensajes, texto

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
def caja(g, cemento, kilo):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _toda_la_obra(g, cemento, cimentacion_del_3, unidad=None):
    """Una requisición enviada con 4 bulto en cada Muros, 61.20204 en la Cimentación de los
    Edificios 1 y 2 y `cimentacion_del_3` (en `unidad`; sin ella, en bulto) en la del 3."""
    enviada = requisiciones.crear(g.residente, g.obra)
    for n in (1, 2, 3):
        requisiciones.agregar(enviada, [g.muros(n)], cemento, D("4"), motivo="Prueba")
    for n in (1, 2):
        requisiciones.agregar(enviada, [g.cimentacion(n)], cemento, D("61.20204"), motivo="Prueba")
    requisiciones.agregar(
        enviada, [g.cimentacion(3)], cemento, D(cimentacion_del_3), unidad=unidad, motivo="Prueba"
    )
    requisiciones.enviar(g.residente, enviada)


# Criterio 1: el paso 1 lee «0» lo que queda a menos de 0.0001 de cero, también si es rebase.


@pytest.mark.parametrize(
    ("en_kilo", "se_lee"),
    [
        # 61.20208 bulto: quedan -0.00004 (hoy «-0 bulto · Agotado»).
        ("3060.104", "Por requisitar en la obra: 0 bulto · Agotado"),
        # 61.20213 bulto: quedan -0.00009 (hoy «-0.0001 bulto · Agotado»).
        ("3060.1065", "Por requisitar en la obra: 0 bulto · Agotado"),
        # Borde: 61.20214 bulto, quedan -0.0001: se lee con su cifra, como hoy.
        ("3060.107", "Por requisitar en la obra: -0.0001 bulto · Agotado"),
    ],
)
def test_un_rebase_menor_a_0_0001_se_lee_0_y_agotado(client, g, cemento, kilo, en_kilo, se_lee):
    _toda_la_obra(g, cemento, en_kilo, unidad=kilo)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_1(client, borrador).text

    assert _saldo_en_el_paso_1(html, cemento) == se_lee
    # Control: la arena, sin pedir, en la misma pantalla.
    assert _saldo_en_el_paso_1(html, g.insumo("MAT-ARE")) == "Por requisitar en la obra: 3.12 m3"


@pytest.mark.parametrize(
    ("cimentacion_del_3", "se_lee"),
    [
        ("61.202", "Por requisitar en la obra: 0 bulto · Agotado"),
        ("61.20194", "Por requisitar en la obra: 0.0001 bulto"),
    ],
)
def test_del_otro_lado_como_hoy(client, g, cemento, cimentacion_del_3, se_lee):
    _toda_la_obra(g, cemento, cimentacion_del_3)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == se_lee


def test_un_rebase_de_2_bulto_se_lee_con_su_cifra(client, g, cemento):
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("197.60612"), motivo="Toda la obra")
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == (
        "Por requisitar en la obra: -2 bulto · Agotado"
    )


def test_el_cemento_con_un_rebase_menor_a_0_0001_se_sigue_marcando(client, g, cemento, kilo):
    _toda_la_obra(g, cemento, "3060.104", unidad=kilo)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(client, borrador, cemento)

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _elegidos(respuesta.text) == ["MAT-CEM"]


def _compra_previa(g, cantidad):
    """Una compra previa a la fecha de corte de `cantidad` bulto de cemento, sin partida."""
    return previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": D(cantidad),
            "unidad": "bulto",
            "precio": 200,
            "fecha": datetime.date(2026, 8, 1),
        },
    )


def _saldo_de_la_obra(html: str, insumo) -> str:
    """Lo que el encabezado del insumo en «Las cantidades» dice del saldo de la obra."""
    cab = elemento(_de_insumo(html, insumo), "[data-encabezado-del-insumo]")
    return texto(elemento(cab, "[data-saldo-de-la-obra]"))


def _por_unidad(html: str) -> dict:
    """El JSON de `data-por-unidad` del (único) elemento que lo lleva en `html`."""
    (en_cada_una,) = re.findall(r'data-por-unidad="([^"]*)"', html)
    return json.loads(unescape(en_cada_una))


def test_el_encabezado_de_la_obra_lee_0_el_rebase_menor_a_0_0001_en_cada_unidad(
    client, g, cemento, kilo, caja
):
    """195.60616 bulto de compras previas sin partida: el saldo de la obra queda en -0.00004."""
    _compra_previa(g, "195.60616")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    en_bulto = _paso(client, borrador, [cemento], _lotes(g)).text
    en_caja = _paso(client, borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == (
        "Por requisitar en la obra: 0 bulto · Agotado"
    )
    assert _saldo_de_la_obra(en_bulto, cemento) == "Saldo de la obra: 0 bulto · Agotado"
    # Hacia abajo, -0.00004 bulto sería «-0.0001 caja».
    assert _saldo_de_la_obra(en_caja.text, cemento) == "Saldo de la obra: 0 caja · Agotado"
    # Lo que la página en bulto ya trae para cada unidad del selector.
    cab = elemento(_de_insumo(en_bulto, cemento), "[data-saldo-de-la-obra]")
    assert _por_unidad(cab) == {"": "0 bulto", str(kilo.pk): "0 kilo", str(caja.pk): "0 caja"}


# Criterio 2: en una unidad de compra, lo que falta es lo que suman las sugerencias de sus celdas.


def _abierto(client, g, borrador, cemento, unidad, **mas) -> str:
    return _paso(
        client,
        borrador,
        [cemento],
        _lotes(g),
        **{f"unidad-{cemento.pk}": "" if unidad is None else unidad.pk},
        **mas,
    ).text


def _agrupadores(html: str, insumo, de: str) -> list[str]:
    """Los renglones de «Por agrupador» del insumo en «Todos los lotes» (`todos`) o en un lote."""
    tbody = elemento(_de_insumo(html, insumo), f"[data-agrupadores-de={de}]")
    return [texto(fila) for fila in elementos(tbody, "[data-agrupador]")]


def test_los_restos_en_caja_suman_0_caja_como_sus_celdas(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    _con_restos_en_caja(g, borrador, cemento, caja)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, caja)

    for n in (1, 2, 3):
        assert _sugiere(html, cemento, g.cimentacion(n)) == "0"
        assert _sugiere(html, cemento, g.muros(n)) == "0"
    # Hoy «0.0002 caja» y tres «0.0001 caja»; hacia abajo sobre la suma, «Todos los lotes» diría
    # «0.0002 caja».
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 0 caja",
        "Entrega de Edificio 1 · 0 caja",
        "Entrega de Edificio 2 · 0 caja",
        "Entrega de Edificio 3 · 0 caja",
    ]
    assert _falta_en_la_lista(html, cemento) == "faltan 0"
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 3 lotes faltan 0 caja",
        "Muros · 3 lotes faltan 0 caja",
    ]


def test_con_el_borrador_vacio_en_caja_cada_cifra_suma_las_sugerencias(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, caja)

    assert _sugiere(html, cemento, g.cimentacion(1)) == "8.7431"
    assert _sugiere(html, cemento, g.muros(1)) == "0.5714"
    # Hoy «27.9437 caja» (hacia abajo sobre la suma, también) y «9.3146 caja».
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 27.9435 caja",
        "Entrega de Edificio 1 · 9.3145 caja",
        "Entrega de Edificio 2 · 9.3145 caja",
        "Entrega de Edificio 3 · 9.3145 caja",
    ]
    assert _falta_en_la_lista(html, cemento) == "faltan 27.9435"
    # Hoy «26.2294» y «1.7143».
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 3 lotes faltan 26.2293 caja",
        "Muros · 3 lotes faltan 1.7142 caja",
    ]


def test_por_agrupador_en_caja_cada_agrupador_suma_las_sugerencias_de_sus_celdas(
    client, g, cemento, caja
):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    edificio_1 = g.cimentacion(1).lote

    todos = _abierto(client, g, borrador, cemento, caja, vista="agrupador")
    en_el_1 = _abierto(
        client, g, borrador, cemento, caja, vista="agrupador", ver=cemento.pk, en=edificio_1.pk
    )

    assert _agrupadores(todos, cemento, "todos") == [
        "Cimentación · 1 partida faltan 26.2293 caja",
        "Muros · 1 partida faltan 1.7142 caja",
    ]
    assert _agrupadores(en_el_1, cemento, str(edificio_1.pk)) == [
        "Cimentación · 1 partida faltan 8.7431 caja",
        "Muros · 1 partida faltan 0.5714 caja",
    ]


def _celdas_y_sugerencias(html: str, insumo) -> list[dict]:
    """La sugerencia de cada celda del insumo en cada unidad, como la escribe su campo
    (`data-sugerencia`): lo que «Lo que falta, en todos sus lotes» escribe."""
    return [
        json.loads(unescape(s))
        for s in re.findall(r'data-sugerencia="([^"]*)"', _de_insumo(html, insumo))
    ]


def test_abierto_en_bulto_trae_para_caja_lo_que_suman_sus_sugerencias(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, None)

    lotes = elemento(_de_insumo(html, cemento), "[data-lotes]")
    todos = elemento(elemento(lotes, "[data-lote=todos]"), "[data-falta]")
    edificio_1 = elemento(
        elemento(lotes, f"[data-lote='{g.cimentacion(1).lote.pk}']"), "[data-falta]"
    )
    assert _por_unidad(todos)[str(caja.pk)] == "27.9435 caja"
    assert _por_unidad(edificio_1)[str(caja.pk)] == "9.3145 caja"
    # Lo que «Lo que falta, en todos sus lotes» escribiría en caja: las seis celdas suman lo mismo.
    en_caja = [D(s[str(caja.pk)]) for s in _celdas_y_sugerencias(html, cemento)]
    assert sorted(en_caja) == [D("0.5714")] * 3 + [D("8.7431")] * 3
    assert sum(en_caja) == D("27.9435")


def test_con_1_bulto_ya_en_los_muros_del_1_su_lote_suma_su_sugerencia(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, caja)

    assert _sugiere(html, cemento, g.muros(1)) == "0.4285"
    # «ya lleva» no es una suma de sugerencias: 1 ÷ 7 = 0.142857…, redondeado, como hoy.
    assert _ya_lleva(html, cemento, g.muros(1)) == "ya lleva 0.1429 caja"
    # Hoy «9.1717 caja».
    assert "Entrega de Edificio 1 · 9.1716 caja" in _tabla_de_lotes(html, cemento)


# Criterio 3: en la unidad de Opus y en kilo, las cifras siguen como hoy.


def test_en_bulto_con_el_borrador_vacio_lo_que_falta_sigue_con_su_cifra(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, None)

    # 195.6061 y no 195.606, lo que suman las sugerencias (61.202 y 4 en cada lote).
    assert _tabla_de_lotes(html, cemento)[:2] == [
        "Todos los lotes 3 · 195.6061 bulto",
        "Entrega de Edificio 1 · 65.202 bulto",
    ]
    assert _falta_en_la_lista(html, cemento) == "faltan 195.6061"


def test_los_restos_en_caja_abiertos_en_bulto_siguen_como_hoy(client, g, cemento, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    _con_restos_en_caja(g, borrador, cemento, caja)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, None)

    assert _sugiere(html, cemento, g.cimentacion(1)) == "0.0003"
    assert _sugiere(html, cemento, g.muros(1)) == "0.0002"
    assert _tabla_de_lotes(html, cemento)[:2] == [
        "Todos los lotes 3 · 0.0016 bulto",
        "Entrega de Edificio 1 · 0.0005 bulto",
    ]


def test_en_kilo_lo_que_falta_sigue_como_hoy(client, g, cemento, kilo, caja):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _abierto(client, g, borrador, cemento, kilo)

    assert _sugiere(html, cemento, g.cimentacion(1)) == "3,060.102"
    assert _sugiere(html, cemento, g.muros(1)) == "200"
    assert _tabla_de_lotes(html, cemento)[:2] == [
        "Todos los lotes 3 · 9,780.306 kilo",
        "Entrega de Edificio 1 · 3,260.102 kilo",
    ]


# Criterio 4: el aviso de que se agota el saldo de la obra sale cuando el insumo deja de poder
# pedirse, en «Agregar por insumo» y en «Agregar por partida».

AGREGADO = "Cemento gris agregado."
SE_AGOTA = (
    "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha de "
    "corte ya cubren su explosión."
)


def _agregar_en_muros_1(client, g, borrador, insumo, cantidad, unidad=None):
    """«Agregar a la requisición» de «Agregar por insumo» con `cantidad` en los Muros del
    Edificio 1, en `unidad` (sin ella, en la de Opus): los mensajes de la requisición."""
    direccion = _en_la_direccion([insumo], _lotes(g))
    if unidad is not None:
        direccion[f"unidad-{insumo.pk}"] = unidad.pk
    url = f"{_url(borrador)}?{urlencode(direccion, doseq=True)}"
    respuesta = _agregar_en_su_unidad(client, url, {_campo(insumo, g.muros(1)): cantidad})
    assert respuesta.redirect_chain == [(reverse("compras:requisicion", args=[borrador.pk]), 302)]
    return mensajes(respuesta.text)


def test_agregar_por_insumo_lo_que_deja_0_00002_avisa_que_se_agota(client, g, cemento):
    """194 bulto de compras previas sin partida: el saldo de la obra queda en 1.60612."""
    _compra_previa(g, "194")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _agregar_en_muros_1(client, g, borrador, cemento, "1.6061") == [AGREGADO, SE_AGOTA]


def test_borde_lo_que_deja_0_00012_no_avisa(client, g, cemento):
    _compra_previa(g, "194")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _agregar_en_muros_1(client, g, borrador, cemento, "1.606") == [AGREGADO]


def test_en_kilo_lo_que_deja_0_00002_avisa_que_se_agota(client, g, cemento, kilo):
    """80.305 kilo son 1.6061 bulto."""
    _compra_previa(g, "194")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    mensajes_ = _agregar_en_muros_1(client, g, borrador, cemento, "80.305", unidad=kilo)

    assert mensajes_ == [AGREGADO, SE_AGOTA]
    assert [(r.cantidad.normalize(), r.unidad) for r in borrador.renglones.all()] == [
        (D("80.305"), "kilo")
    ]


@pytest.mark.parametrize(
    ("previas_", "paso_1", "avisos"),
    [
        # Saldo de la obra 0.00004: ya agotado, no se le avisa (hoy, sí).
        ("195.60608", "Por requisitar en la obra: 0 bulto · Agotado", [AGREGADO]),
        # Control: saldo 0.0001, todavía se puede pedir.
        ("195.60602", "Por requisitar en la obra: 0.0001 bulto", [AGREGADO, SE_AGOTA]),
    ],
)
def test_al_que_ya_estaba_agotado_no_se_le_avisa_que_se_agota(
    client, g, cemento, previas_, paso_1, avisos
):
    _compra_previa(g, previas_)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == paso_1
    assert _agregar_en_muros_1(client, g, borrador, cemento, "1") == avisos


def _agregar_por_partida(client, g, borrador, insumo, cantidad) -> list[str]:
    """«Agregar por partida» en los Muros del Edificio 1: los mensajes de la requisición."""
    url = f"{reverse('compras:agregar', args=[borrador.pk])}?p={g.muros(1).pk}&insumo={insumo.pk}"
    respuesta = client.post(url, {f"cantidad-{insumo.pk}": cantidad}, follow=True)
    assert respuesta.redirect_chain == [(reverse("compras:requisicion", args=[borrador.pk]), 302)]
    return mensajes(respuesta.text)


def test_agregar_por_partida_su_max_avisa_que_se_agota(client, g, cemento):
    _compra_previa(g, "194")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _agregar_por_partida(client, g, borrador, cemento, "1.6061") == [AGREGADO, SE_AGOTA]


def test_la_arena_sin_compras_previas_se_agrega_sin_el_aviso(client, g, cemento):
    _compra_previa(g, "194")
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _agregar_por_partida(client, g, borrador, g.insumo("MAT-ARE"), "0.8") == [
        "Arena agregado."
    ]
