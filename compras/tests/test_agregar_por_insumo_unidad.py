"""«Agregar por insumo», paso 3 (#642): cada insumo se captura en una sola unidad, elegida en su
encabezado con el selector de las capturas (`almacen/_selector_de_unidad.html`): la de Opus y las
unidades de compra que le aplican, arrancando en la última con que se requisitó en la obra. Todo lo
del insumo va en ella: la sugerencia de cada celda (su saldo pasado a la unidad hacia abajo, a 4
decimales), «ya lleva», lo que falta por lote y en la lista. Lo escrito se agrega en ella y la deja
anotada. Sin JavaScript, «Ver» vuelve a abrir el paso en la unidad elegida; con él, el navegador
convierte (`test_agregar_por_insumo_unidad_en_navegador.py`).

En la obra sintética (`arboleda()`), «Muros» pide 4 bulto de cemento gris (MAT-CEM) por lote y
«Cimentación», 61.20204; «Muros» pide 0.8 m3 de arena (MAT-ARE). Unidades de compra del cemento:
«kilo» (1 kilo = 0.02 bulto) y «caja» (1 caja = 7 bulto)."""

import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from django.urls import reverse

from almacen import acceso, unidades
from almacen.models import TipoDeDocumento
from compras import requisiciones
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras.familias import Con
from tests.elementos import elegida, elemento, elementos, mensajes, opciones, texto

pytestmark = pytest.mark.django_db

REQUISICION = TipoDeDocumento.REQUISICION


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento, kilo):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


@pytest.fixture
def borrador(g):
    return requisiciones.crear(g.residente, g.obra)


def _lotes(g, *edificios):
    return [g.muros(n).lote for n in edificios or (1, 2, 3)]


def _url(requisicion, insumos, lotes, **mas) -> str:
    """El paso de cantidades como lo abre el paso 2: los insumos y los lotes marcados."""
    consulta = {
        "insumo": [i.pk for i in insumos],
        "lote": [lote.pk for lote in lotes],
        "cantidades": "1",
        **mas,
    }
    url = reverse("compras:agregar_por_insumo", args=[requisicion.pk])
    return f"{url}?{urlencode(consulta, doseq=True)}"


def _de_insumo(html: str, insumo) -> str:
    return elemento(html, f"[data-de-insumo={insumo.pk}]")


def _selector(html: str, insumo) -> str:
    return elemento(_de_insumo(html, insumo), f"[data-selector-de-unidad={insumo.pk}]")


def _opciones(html: str, insumo) -> list[str]:
    return [texto for _, texto in opciones(_selector(html, insumo))]


def _arranca_en(html: str, insumo) -> str:
    """El texto de la opción elegida en el selector del insumo."""
    return dict(opciones(_selector(html, insumo)))[elegida(_selector(html, insumo))]


def _href(enlace: str) -> str:
    return unescape(re.search(r'href="([^"]+)"', enlace).group(1))


# En qué unidad arranca y qué ofrece.


def test_el_cemento_requisitado_en_kilo_arranca_en_kilo_y_ofrece_las_tres(
    client, g, borrador, cemento, arena, kilo, caja
):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    html = client.get(_url(borrador, [arena, cemento], _lotes(g))).text

    assert _arranca_en(html, cemento) == "1 kilo = 0.02 bulto"
    assert _opciones(html, cemento) == [
        "bulto (de Opus)",
        "1 caja = 7 bulto",
        "1 kilo = 0.02 bulto",
    ]
    # La arena, que nunca se requisitó, arranca en su unidad de Opus.
    assert _arranca_en(html, arena) == "m3 (de Opus)"
    assert _opciones(html, arena) == ["m3 (de Opus)"]


def test_otra_unidad_solo_para_quien_da_de_alta_unidades_y_regresa_a_la_captura(
    client, g, borrador, cemento, arena, kilo, caja, monkeypatch
):
    client.force_login(g.residente)
    url = _url(borrador, [arena, cemento], _lotes(g, 1, 2), ver=cemento.pk)
    da_de_alta = client.get(url).text
    # Hoy quien edita requisiciones da de alta unidades: para el residente que no, la regla se
    # acota a quien edita pedidos o el almacén.
    monkeypatch.setattr(
        acceso, "DAN_DE_ALTA_UNIDADES", Con(Accion.EDITAR_PEDIDOS, Accion.EDITAR_ALMACEN)
    )
    assert not acceso.da_de_alta_unidades(g.residente, g.obra)
    no_da_de_alta = client.get(url).text

    otra = elemento(_selector(da_de_alta, cemento), "[data-otra-unidad]")
    assert texto(otra) == "Otra unidad…"
    pagina, _, regreso = _href(otra).partition("?")
    assert pagina == reverse("compras:unidades", args=[cemento.pk])
    assert parse_qs(regreso) == {"siguiente": [url]}
    # La de la arena lleva a la suya.
    de_la_arena = elemento(_selector(da_de_alta, arena), "[data-otra-unidad]")
    assert _href(de_la_arena).startswith(reverse("compras:unidades", args=[arena.pk]) + "?")
    # Sin la ventana: el enlace lleva a la página.
    assert "data-ventana-de-unidad" not in da_de_alta
    assert "otra-unidad.js" not in da_de_alta
    assert "data-otra-unidad" not in no_da_de_alta
    # Control: quien no da de alta ve el mismo selector.
    assert _opciones(no_da_de_alta, cemento) == [
        "bulto (de Opus)",
        "1 caja = 7 bulto",
        "1 kilo = 0.02 bulto",
    ]


# Todo lo del insumo va en su unidad.


def _celda(html: str, insumo, partida) -> str:
    return elemento(_de_insumo(html, insumo), f"[data-celda=q-{insumo.pk}-{partida.pk}]")


def _sugiere(html: str, insumo, partida) -> str:
    """La sugerencia de la celda: lo que su campo dice mientras está vacío."""
    (sugerencia,) = re.findall(r'placeholder="([^"]*)"', _celda(html, insumo, partida))
    return sugerencia


def _ya_lleva(html: str, insumo, partida) -> str | None:
    hallados = elementos(_celda(html, insumo, partida), "[data-ya-lleva]")
    return texto(hallados[0]) if hallados else None


def _junto_al_campo(html: str, insumo, partida) -> str:
    """La unidad que se nombra junto al campo de la celda."""
    return texto(elemento(_celda(html, insumo, partida), "[data-unidad-del-campo]"))


def test_en_kilo_cada_celda_sugiere_lo_que_le_falta_en_kilo(client, g, borrador, cemento, kilo):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    html = client.get(_url(borrador, [cemento], _lotes(g))).text

    assert _sugiere(html, cemento, g.muros(1)) == "200"
    assert _sugiere(html, cemento, g.cimentacion(1)) == "3,060.102"
    assert _junto_al_campo(html, cemento, g.muros(1)) == "kilo"


def test_en_kilo_lo_que_ya_lleva_la_celda_va_en_kilo(client, g, borrador, cemento, kilo):
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    html = client.get(_url(borrador, [cemento], _lotes(g))).text

    assert _sugiere(html, cemento, g.muros(1)) == "150"
    assert _ya_lleva(html, cemento, g.muros(1)) == "ya lleva 50 kilo"
    # Control: donde no lleva nada, sugiere lo de un lote entero y no lo dice.
    assert _sugiere(html, cemento, g.muros(2)) == "200"
    assert _ya_lleva(html, cemento, g.muros(2)) is None


def _falta_en_la_lista(html: str, insumo) -> str:
    fila = elemento(elemento(html, "[data-insumos]"), f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-total]"))


def _tabla_de_lotes(html: str, insumo) -> list[str]:
    tabla = elemento(_de_insumo(html, insumo), "[data-lotes]")
    return [
        f"{texto(elemento(fila, '[data-nombre]'))} · {texto(elemento(fila, '[data-falta]'))}"
        for fila in elementos(tabla, "[data-lote]")
    ]


def _partidas_con_todos_los_lotes(html: str, insumo) -> list[str]:
    tbody = elemento(_de_insumo(html, insumo), "[data-si-lote=todos]")
    return [
        f"{texto(elemento(fila, '[data-nombre]'))} {texto(elemento(fila, '[data-falta]'))}"
        for fila in elementos(tbody, "[data-partida]")
    ]


def test_en_kilo_lo_que_falta_por_lote_por_partida_y_en_la_lista_va_en_kilo(
    client, g, borrador, cemento, arena, kilo
):
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    html = client.get(_url(borrador, [arena, cemento], _lotes(g))).text

    # 195.60612 bulto menos el que ya lleva: 194.60612 bulto, 9,730.306 kilo.
    assert _falta_en_la_lista(html, cemento) == "faltan 9,730.306 kilo"
    assert _tabla_de_lotes(html, cemento) == [
        "Todos los lotes 3 · 9,730.306 kilo",
        "Entrega de Edificio 1 · 3,210.102 kilo",
        "Entrega de Edificio 2 · 3,260.102 kilo",
        "Entrega de Edificio 3 · 3,260.102 kilo",
    ]
    assert _partidas_con_todos_los_lotes(html, cemento) == [
        "Cimentación · 3 lotes faltan 9,180.306 kilo",
        "Muros · 3 lotes faltan 550 kilo",
    ]
    # Control: la arena, en su unidad de Opus.
    assert _falta_en_la_lista(html, arena) == "faltan 3.12 m3"
    assert _sugiere(html, arena, g.muros(1)) == "0.8"
    assert _junto_al_campo(html, arena, g.muros(1)) == "m3"


def test_ver_vuelve_a_abrir_el_paso_en_la_unidad_elegida_con_lo_marcado(
    client, g, borrador, cemento, arena, kilo, caja
):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)
    url = _url(borrador, [arena, cemento], _lotes(g, 1, 2), agrupar="etapa", ver=cemento.pk)
    html = client.get(url).text

    # «Ver» manda su formulario: lo que conserva y el selector, que va en él.
    formulario = elemento(html, f"#ver-unidad-{cemento.pk}")
    assert 'method="get"' in formulario
    conserva = re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)"', formulario)
    assert f'form="ver-unidad-{cemento.pk}"' in _selector(html, cemento)
    ver = elemento(_de_insumo(html, cemento), "[data-ver-en-la-unidad]")
    assert f'form="ver-unidad-{cemento.pk}"' in ver and texto(ver) == "Ver"
    consulta = {}
    for nombre, valor in [*conserva, (f"unidad-{cemento.pk}", str(caja.pk))]:
        consulta.setdefault(nombre, []).append(valor)
    en_caja = client.get(reverse("compras:agregar_por_insumo", args=[borrador.pk]), consulta).text

    assert parse_qs(urlsplit(url).query) == {
        k: v for k, v in consulta.items() if k != f"unidad-{cemento.pk}"
    }
    assert _arranca_en(en_caja, cemento) == "1 caja = 7 bulto"
    assert _sugiere(en_caja, cemento, g.muros(1)) == "0.5714"
    assert _junto_al_campo(en_caja, cemento, g.muros(1)) == "caja"
    # Control: la arena sigue en m3.
    assert _arranca_en(en_caja, arena) == "m3 (de Opus)"


def test_una_unidad_en_la_direccion_que_no_le_aplica_arranca_en_la_de_siempre(
    client, g, borrador, cemento, arena, kilo
):
    unidades.anotar(cemento, REQUISICION, kilo)
    lata = unidades.definir(g.compras, arena, "lata", D("0.019"))
    client.force_login(g.residente)

    html = client.get(
        _url(borrador, [arena, cemento], _lotes(g), **{f"unidad-{cemento.pk}": lata.pk})
    ).text

    assert _arranca_en(html, cemento) == "1 kilo = 0.02 bulto"
    # Control: la de Opus sí se pide en la dirección.
    en_bulto = client.get(
        _url(borrador, [arena, cemento], _lotes(g), **{f"unidad-{cemento.pk}": ""})
    ).text
    assert _arranca_en(en_bulto, cemento) == "bulto (de Opus)"
    assert _sugiere(en_bulto, cemento, g.muros(1)) == "4"


# «Agregar a la requisición», en la unidad de cada insumo.


def _campo(insumo, partida) -> str:
    return f"q-{insumo.pk}-{partida.pk}"


def _agregar(client, url: str, escrito: dict):
    """Manda el formulario de las celdas como lo manda el navegador sin JavaScript: todas sus
    celdas, vacías salvo las de `escrito` ({campo: lo escrito}), y la unidad de cada insumo, la
    del campo escondido."""
    formulario = elemento(client.get(url).text, "[data-captura-por-insumo]")
    campos = re.findall(r'name="(q-\d+-\d+)"', formulario)
    assert set(escrito) <= set(campos), "Lo escrito va en celdas que la pantalla trae"
    en_su_unidad = dict(
        re.findall(r'<input type="hidden" name="(unidad-\d+)" value="([^"]*)"', formulario)
    )
    datos = {**en_su_unidad, **{campo: escrito.get(campo, "") for campo in campos}}
    return client.post(url, datos, follow=True)


def _en_su_lote(client, requisicion, renglon) -> str:
    """Lo que dice la cantidad de `renglon`, con la requisición abierta en su insumo y su lote."""
    pantalla = client.get(
        reverse("compras:requisicion", args=[requisicion.pk]),
        {"insumo": renglon.insumo_id, "lote": renglon.lote_id},
    ).text
    return texto(elemento(elemento(pantalla, f"#renglon-{renglon.pk}"), "[data-cantidad]"))


def test_lo_escrito_en_kilo_se_agrega_en_kilo(client, g, borrador, cemento, kilo):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    respuesta = _agregar(
        client, _url(borrador, [cemento], _lotes(g)), {_campo(cemento, g.muros(1)): "100"}
    )

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    (renglon,) = borrador.renglones.all()
    assert (renglon.partida, renglon.unidad_de_compra) == (g.muros(1), kilo)
    assert _en_su_lote(client, borrador, renglon) == "100 kilo = 2 bulto"


def test_lo_escrito_en_kilo_se_suma_convertido_al_renglon_en_bulto(
    client, g, borrador, cemento, kilo
):
    (antes,) = requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    _agregar(client, _url(borrador, [cemento], _lotes(g)), {_campo(cemento, g.muros(1)): "50"})

    (renglon,) = borrador.renglones.all()
    assert renglon.pk == antes.pk
    assert (renglon.cantidad, renglon.unidad_de_compra) == (D("3"), None)
    assert _en_su_lote(client, borrador, renglon) == "3 bulto"


def test_cada_insumo_del_mismo_envio_queda_en_su_unidad(
    client, g, borrador, cemento, arena, kilo, caja
):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)

    respuesta = _agregar(
        client,
        _url(borrador, [arena, cemento], _lotes(g)),
        {_campo(cemento, g.muros(1)): "100", _campo(arena, g.muros(1)): "0.5"},
    )

    assert mensajes(respuesta.text) == ["2 insumos agregados."]
    del_cemento = borrador.renglones.get(insumo=cemento)
    de_la_arena = borrador.renglones.get(insumo=arena)
    assert _en_su_lote(client, borrador, del_cemento) == "100 kilo = 2 bulto"
    assert _en_su_lote(client, borrador, de_la_arena) == "0.5 m3"


@pytest.mark.parametrize(("escrito", "pide_motivo"), [("0.5714", False), ("0.5715", True)])
def test_en_caja_la_sugerencia_no_pide_motivo_y_una_diezmilesima_mas_si(
    client, g, borrador, cemento, kilo, caja, escrito, pide_motivo
):
    """4 bulto entre 7 son 0.571428… caja: la sugerencia va hacia abajo, 0.5714 (3.9998 bulto);
    0.5715 son 4.0005 bulto, que rebasa."""
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})
    assert _sugiere(client.get(url).text, cemento, g.muros(1)) == "0.5714"

    respuesta = _agregar(client, url, {_campo(cemento, g.muros(1)): escrito})

    if pide_motivo:
        assert respuesta.redirect_chain == []
        assert not borrador.renglones.exists()
        # Arriba, cuál rebasa; en su motivo (#643), por cuánto, en caja.
        assert texto(elemento(respuesta.text, "[data-error-de-la-captura]")) == (
            "Cemento gris rebasa el saldo por requisitar: escribe el motivo."
        )
        # 0.0005 bulto, en caja a los 10 decimales con que el dominio dice el exceso (`exacta`,
        # como en «Agregar por partida»).
        del_motivo = elemento(respuesta.text, f"[data-motivo-de={cemento.pk}]")
        assert texto(elemento(del_motivo, "[data-falta-motivo]")) == (
            "Rebasa el saldo por requisitar por 0.0000714286 caja: escribe el motivo."
        )
        # Lo escrito sigue en caja.
        assert _arranca_en(respuesta.text, cemento) == "1 caja = 7 bulto"
    else:
        assert mensajes(respuesta.text) == ["Cemento gris agregado."]
        (renglon,) = borrador.renglones.all()
        assert (renglon.cantidad, renglon.unidad_de_compra) == (D("0.5714"), caja)


def test_en_caja_la_sugerencia_de_3_bulto_va_hacia_abajo_y_agregarla_no_pide_motivo(
    client, g, borrador, cemento, kilo, caja
):
    """Con 1 bulto en el borrador, a los Muros del Edificio 1 les faltan 3: 0.428571… caja. Al medio
    hacia arriba serían 0.4286 (3.0002 bulto), que rebasa; la sugerencia es 0.4285."""
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})

    html = client.get(url).text
    respuesta = _agregar(client, url, {_campo(cemento, g.muros(1)): "0.4285"})

    assert _sugiere(html, cemento, g.muros(1)) == "0.4285"
    assert mensajes(respuesta.text) == ["Cemento gris agregado."]


def test_la_sugerencia_en_kilo_escrita_con_su_coma_de_miles_se_agrega_sin_motivo(
    client, g, borrador, cemento, kilo
):
    """En kilo, «Cimentación» sugiere 3,060.102 (61.20204 bulto entre 0.02, hacia abajo), con la
    coma de miles con que la pantalla escribe las cifras: escrita tal cual, vale lo mismo."""
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": kilo.pk})
    assert _sugiere(client.get(url).text, cemento, g.cimentacion(1)) == "3,060.102"

    respuesta = _agregar(client, url, {_campo(cemento, g.cimentacion(1)): "3,060.102"})

    assert mensajes(respuesta.text) == ["Cemento gris agregado."]
    (renglon,) = borrador.renglones.all()
    assert (renglon.cantidad, renglon.unidad_de_compra, renglon.motivo_de_exceso) == (
        D("3060.102"),
        kilo,
        "",
    )


@pytest.mark.parametrize("escrito", ["1,5", "3,06.1", "30,60.1", ",060"])
def test_una_coma_que_no_separa_miles_no_es_una_cantidad(client, g, borrador, cemento, escrito):
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    campo = _campo(cemento, g.cimentacion(1))

    respuesta = _agregar(client, url, {campo: escrito, _campo(cemento, g.muros(1)): "2"})

    assert respuesta.redirect_chain == []
    assert not borrador.renglones.exists()
    celda = elemento(_de_insumo(respuesta.text, cemento), f"[data-celda={campo}]")
    assert texto(elemento(celda, "[data-error]")) == "No es una cantidad."


def test_lo_escrito_va_en_la_unidad_que_llega_con_el_envio(
    client, g, borrador, cemento, kilo, caja
):
    """Con JavaScript, cambiar el selector cambia la unidad del campo escondido sin volver a abrir
    el paso: la dirección sigue en kilo y lo escrito llega en caja."""
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g))
    campos = re.findall(r'name="(q-\d+-\d+)"', client.get(url).text)
    envio = {campo: "" for campo in campos} | {f"unidad-{cemento.pk}": str(caja.pk)}

    mal_escrito = client.post(url, envio | {_campo(cemento, g.muros(1)): "abc"})
    client.post(url, envio | {_campo(cemento, g.muros(1)): "0.5"})

    # Si no se agrega, la pantalla vuelve en la unidad en que iba lo escrito.
    assert _arranca_en(mal_escrito.text, cemento) == "1 caja = 7 bulto"
    assert _sugiere(mal_escrito.text, cemento, g.muros(2)) == "0.5714"
    escondido = elemento(mal_escrito.text, "[data-captura-por-insumo]")
    assert f'name="unidad-{cemento.pk}" value="{caja.pk}"' in escondido
    (renglon,) = borrador.renglones.all()
    assert (renglon.cantidad, renglon.unidad_de_compra) == (D("0.5"), caja)


# La unidad queda anotada.


def test_lo_agregado_en_caja_deja_la_caja_como_la_ultima_en_los_dos_flujos(
    client, g, borrador, cemento, kilo, caja
):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)
    url = _url(borrador, [cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})

    _agregar(client, url, {_campo(cemento, g.muros(1)): "0.5"})

    de_nuevo = client.get(_url(borrador, [cemento], _lotes(g))).text
    assert _arranca_en(de_nuevo, cemento) == "1 caja = 7 bulto"
    por_partida = client.get(
        reverse("compras:agregar", args=[borrador.pk]),
        {"p": g.muros(2).pk, "insumo": cemento.pk},
    ).text
    bloque = elemento(por_partida, f"[data-insumo={cemento.pk}]")
    assert dict(opciones(bloque))[elegida(bloque)] == "1 caja = 7 bulto"


def test_elegir_caja_sin_escribir_cemento_no_cambia_con_cual_arranca(
    client, g, borrador, cemento, arena, kilo, caja
):
    unidades.anotar(cemento, REQUISICION, kilo)
    client.force_login(g.residente)
    url = _url(borrador, [arena, cemento], _lotes(g), **{f"unidad-{cemento.pk}": caja.pk})

    respuesta = _agregar(client, url, {_campo(arena, g.muros(1)): "0.5"})

    assert mensajes(respuesta.text) == [f"{arena.descripcion} agregado."]
    assert borrador.renglones.get().insumo == arena
    de_nuevo = client.get(_url(borrador, [arena, cemento], _lotes(g))).text
    assert _arranca_en(de_nuevo, cemento) == "1 kilo = 0.02 bulto"
