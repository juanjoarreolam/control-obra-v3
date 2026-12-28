"""El estado de «Pedidos por facturar» (ticket #197, spec #187), por HTTP: el pedido elegido, el
filtro, las marcadas, las desplegadas, la resaltada, la barra abierta y el «Tomar … como SKU» por
confirmar. Qué conserva cada acción, qué suelta y qué cambia, y lo que se ignora de lo que llega.
Lo lee, lo escribe y lo pinta `compras/estado_de_la_pestana.py`.

Cada prueba mira el estado entero (`_estado`), leído de lo que se pinta: así, una acción que olvida
una parte se nota aunque la prueba no la nombre.

Los datos son los comunes de la spec #150 (`compras.tests.ligar_en_facturas`), con las líneas 1 a 5
del PE-412 de Opus."""

import re
from dataclasses import dataclass, replace
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from cfdi import estatus
from cfdi.memoria import CANCELADO
from compras import pedidos
from compras.insumo_del_pedido import lineas_de_varios
from compras.models import Comprobante, RenglonDePedido, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import (
    PESTANA,
    Encinal,
    abrir_la_pestana,
    encinal,
    href_en,
    par_de_la_barra,
    pares_de_la_barra,
    pedir_las_marcadas,
)
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

CASILLAS = "[data-casillas]"
COMPARAR = "[data-comparar]"
REVISAR = "[data-revisar-marcadas]"
LIGAR = "[data-ligar-marcadas]"
CONFIRMAR = "[data-confirmar-tomar]"
BAJIO, NORTE = "Materiales del Bajío", "Aceros del Norte"
MOTIVO_DE_BV_2003 = "La factura BV-2003 está cancelada en el SAT: ya no se liga."


@pytest.fixture
def e() -> Encinal:
    return encinal(de_opus=True)


@dataclass(frozen=True)
class _Estado:
    """Lo que se ve de la pestaña: los folios, el nombre del proveedor del filtro («Todos» sin él)
    y la barra («desplegada», «plegada» o «», si no sale)."""

    pedido: str = "PE-412"
    filtro: str = "Todos"
    marcadas: tuple[str, ...] = ()
    desplegadas: tuple[str, ...] = ()
    resaltadas: tuple[str, ...] = ()
    barra: str = ""


# El estado de partida de Tomás en los casos del ticket.
PARTIDA = _Estado(
    filtro=BAJIO,
    marcadas=("BV-2001", "BV-2003"),
    desplegadas=("BV-2004",),
    resaltadas=("BV-2002",),
    barra="desplegada",
)
# El control: sin filtro, sin desplegadas, sin resaltada y con la barra plegada.
SIN_NADA_MAS = _Estado(marcadas=("BV-2001", "BV-2003"), barra="plegada")
CON_UNA = replace(PARTIDA, marcadas=("BV-2001",))
AL_TOMAR = replace(PARTIDA, marcadas=("BV-2001", "BV-2004"), desplegadas=("BV-2005",))


def _estado(html: str) -> _Estado:
    candidatas = {
        texto(elemento(li, "[data-folio]")): li
        for li in elementos(elemento(html, "[data-por-ligar]"), "[data-candidata]")
    }
    barra = elementos(html, "[data-barra]")
    filtro = elemento(html, "[data-filtro-de-proveedor]")
    nombres = dict(
        re.findall(r'<option value="([^"]*)"[^>]*>([^<·]*?)(?: ·[^<]*)?</option>', filtro)
    )
    return _Estado(
        pedido=_elegido(html),
        filtro=nombres[dict(lo_que_manda(html, "[data-filtro-de-proveedor]"))["proveedor"]],
        marcadas=_folios(candidatas, lambda li: " checked" in etiqueta(li, "[data-casilla]")),
        desplegadas=_folios(candidatas, lambda li: bool(elementos(li, "[data-cuerpo]"))),
        resaltadas=_folios(candidatas, lambda li: bool(elementos(li, "[data-resaltada]"))),
        barra=_estado_de_la_barra(barra[0]) if barra else "",
    )


def _folios(candidatas: dict[str, str], cumple) -> tuple[str, ...]:
    return tuple(sorted(folio for folio, li in candidatas.items() if cumple(li)))


def _estado_de_la_barra(barra: str) -> str:
    """El de su campo, que es el mismo con que se pinta abierta o cerrada."""
    estado = re.search(r'value="([^"]*)"', etiqueta(barra, "[data-estado-de-la-barra]"))[1]
    assert (" open" in etiqueta(barra, "[data-comparacion]")) == (estado == "desplegada")
    return estado


def _elegido(html: str) -> str:
    encabezado = elemento(elemento(html, "[data-pedido-elegido]"), "[data-encabezado]")
    return texto(elemento(encabezado, "[data-dato=folio]"))


def _mas(e: Encinal, estado: _Estado) -> dict:
    """Lo de `estado`, sin el pedido ni las marcadas, como viaja en la dirección."""
    mas: dict = {
        "desplegada": [e[f].pk for f in estado.desplegadas],
        "resaltada": [e[f].pk for f in estado.resaltadas],
    }
    if estado.filtro != "Todos":
        mas["proveedor"] = {BAJIO: e.bajio, NORTE: e.norte}[estado.filtro].pk
    if estado.barra == "desplegada":
        mas["barra"] = "desplegada"
    return mas


def _abrir(client, e: Encinal, estado: _Estado, quien=None) -> str:
    """La pestaña abierta en `estado` (por Tomás, si no se dice): sale justo así."""
    html = abrir_la_pestana(
        client, quien or e.tomas, e, *estado.marcadas, folio=estado.pedido, **_mas(e, estado)
    )
    assert _estado(html) == estado
    return html


def _pulsar(client, html: str, boton: str):
    """Pulsa `boton` del formulario de las casillas, sin JavaScript, y sigue a donde vuelve."""
    metodo, direccion = a_donde_envia(html, CASILLAS, boton)
    assert metodo == "post"
    return _abierta(
        client.post(direccion, como_datos(lo_que_manda(html, CASILLAS, boton)), follow=True)
    )


def _abierta(respuesta) -> str:
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _del_lado_derecho(html: str) -> list[str]:
    return mensajes(elemento(html, "[data-pedido-elegido]"))


def _candidata(html: str, e: Encinal, folio: str) -> str:
    return elemento(elemento(html, "[data-por-ligar]"), f"[data-candidata={e[folio].pk}]")


def _situaciones(e: Encinal, *folios: str) -> list[str]:
    return [Comprobante.objects.get(pk=e[f].pk).situacion for f in folios]


def _linea(e: Encinal, numero: int):
    pedido = e["PE-412"]
    return lineas_de_varios([pedido])[pedido.pk].lineas[numero - 1]


def _sku(e: Encinal, numero: int) -> set[str]:
    pks = [r.pk for r in _linea(e, numero).renglones]
    return set(RenglonDePedido.objects.filter(pk__in=pks).values_list("sku", flat=True))


# ───── Comparar, revisar, tomar un SKU y un rechazo regresan con todo el estado ─────


@pytest.mark.parametrize("estado", [PARTIDA, SIN_NADA_MAS], ids=["con todo", "sin nada más"])
@pytest.mark.parametrize("boton", [COMPARAR, REVISAR])
def test_comparar_y_revisar_estatus_regresan_con_el_mismo_estado(client, e, boton, estado):
    html = _pulsar(client, _abrir(client, e, estado), boton)

    assert _estado(html) == estado


def test_si_el_sat_responde_que_bv2003_esta_cancelada_sigue_marcada_y_lo_demas_igual(
    client, e, sat_en_memoria
):
    antes = _abrir(client, e, PARTIDA)
    assert texto(elemento(antes, LIGAR)) == "Ligar 2 facturas"
    sat_en_memoria.responder(e["BV-2003"].uuid, CANCELADO)

    html = _pulsar(client, antes, REVISAR)

    assert _estado(html) == PARTIDA
    assert (
        texto(elemento(_candidata(html, e, "BV-2003"), "[data-ya-no-se-liga]")) == MOTIVO_DE_BV_2003
    )
    assert texto(elemento(html, LIGAR)) == "Ligar 1 factura"  # la barra cuenta solo BV-2001


@pytest.mark.parametrize("estado", [PARTIDA, SIN_NADA_MAS], ids=["con todo", "sin nada más"])
def test_un_rechazo_al_ligar_regresa_con_el_mismo_estado_y_el_motivo(client, e, estado):
    antes = _abrir(client, e, estado)
    Comprobante.objects.filter(pk=e["BV-2003"].pk).update(estado=estatus.CANCELADO)

    html = _pulsar(client, antes, LIGAR)

    assert _estado(html) == estado
    motivos = elementos(elemento(html, "[data-no-se-ligo]"), "[data-motivo]")
    assert [texto(m) for m in motivos] == [MOTIVO_DE_BV_2003]
    assert _situaciones(e, "BV-2001", "BV-2003") == [SituacionDeLaFactura.POR_LIGAR] * 2


def _liga_de_peg_1l(html: str) -> str:
    """La de «Tomar PEG-1L como SKU» en el par de la línea 5."""
    par = par_de_la_barra(pares_de_la_barra(html), 5, "BV-2004")
    return href_en(par, "[data-tomar-sku=PEG-1L]")


def _pedir_peg_1l(client, html: str) -> str:
    """Pulsa «Tomar PEG-1L como SKU» en el par de la línea 5: la pestaña que pide confirmarlo."""
    return _abierta(client.get(_liga_de_peg_1l(html)))


def test_tomar_peg_1l_regresa_con_las_mismas_facturas_el_filtro_y_la_barra(client, e):
    por_confirmar = _pedir_peg_1l(client, _abrir(client, e, AL_TOMAR))

    html = _pulsar(client, por_confirmar, CONFIRMAR)

    assert _sku(e, 5) == {"PEG-1L"}
    assert _estado(html) == AL_TOMAR
    assert "data-confirmar-sku" not in html
    assert _del_lado_derecho(html) == ["SKU de «Pegamento PVC 1 L» corregido: PEG-1L."]


def test_tomar_peg_1l_con_la_barra_plegada_regresa_con_ella_abierta(client, e):
    por_confirmar = _pedir_peg_1l(client, _abrir(client, e, AL_TOMAR))
    _, direccion = a_donde_envia(por_confirmar, CASILLAS, CONFIRMAR)
    envio = como_datos(lo_que_manda(por_confirmar, CASILLAS, CONFIRMAR))
    assert envio["barra"] == ["desplegada"]

    html = _abierta(client.post(direccion, envio | {"barra": ["plegada"]}, follow=True))

    assert _sku(e, 5) == {"PEG-1L"}
    assert _estado(html) == AL_TOMAR


def test_si_la_linea_5_ya_tiene_peg_2_no_se_toma_y_regresa_con_el_mismo_estado(client, e):
    por_confirmar = _pedir_peg_1l(client, _abrir(client, e, AL_TOMAR))
    pedidos.corregir_sku(e.admin, e["PE-412"], _linea(e, 5).clave, "PEG-2")

    html = _pulsar(client, por_confirmar, CONFIRMAR)

    assert _sku(e, 5) == {"PEG-2"}
    assert _estado(html) == AL_TOMAR
    assert _del_lado_derecho(html) == [
        "No se tomó PEG-1L como SKU de «Pegamento PVC 1 L»: esa línea ya tiene SKU."
    ]


def _pulsado(html: str) -> dict:
    """Lo que lleva a la dirección «Tomar PEG-1L como SKU» en la línea 5: `tomar` y `en`."""
    consulta = parse_qs(urlsplit(_liga_de_peg_1l(html)).query)
    return {clave: consulta[clave] for clave in ("tomar", "en")}


def _enviar(client, html: str, boton: str, **mas):
    """Lo que manda `boton` del formulario de las casillas, con lo de `mas` en lugar de lo suyo o
    de más: lo que la pantalla no manda. Sin seguir a donde vuelve."""
    envio = como_datos(lo_que_manda(html, CASILLAS, boton)) | mas
    return client.post(a_donde_envia(html, CASILLAS, boton)[1], envio)


def test_revisar_estatus_suelta_el_tomar_por_confirmar(client, e):
    html = _abrir(client, e, AL_TOMAR)
    pulsado = _pulsado(html)

    # Control: «Comparar las marcadas», con lo mismo, sí lo pide confirmar.
    comparar = _enviar(client, html, COMPARAR, **pulsado)
    assert urlsplit(comparar.url).fragment == "tomar-sku"
    assert elementos(_abierta(client.get(comparar.url)), "[data-confirmar-sku]")

    revisar = _enviar(client, html, REVISAR, **pulsado)
    assert urlsplit(revisar.url).fragment == "detalle"
    revisada = _abierta(client.get(revisar.url))
    assert "data-confirmar-sku" not in revisada
    assert _estado(revisada) == AL_TOMAR


def test_un_rechazo_al_ligar_suelta_el_tomar_por_confirmar(client, e):
    html = _abrir(client, e, AL_TOMAR)
    pulsado = _pulsado(html)
    Comprobante.objects.filter(pk=e["BV-2001"].pk).update(estado=estatus.CANCELADO)

    rechazada = _abierta(_enviar(client, html, LIGAR, **pulsado))

    assert elementos(rechazada, "[data-no-se-ligo]")
    assert "data-confirmar-sku" not in rechazada
    assert _estado(rechazada) == AL_TOMAR
    # Control: la barra sigue ofreciéndolo.
    assert _pulsado(rechazada) == pulsado


def test_tomar_peg_1l_suelta_el_tomar_por_confirmar(client, e):
    html = _abrir(client, e, AL_TOMAR)

    respuesta = _enviar(client, _pedir_peg_1l(client, html), CONFIRMAR, **_pulsado(html))

    assert _sku(e, 5) == {"PEG-1L"}
    consulta = parse_qs(urlsplit(respuesta.url).query)
    assert consulta["barra"] == ["desplegada"]  # control: lo demás sí viaja
    assert not {"tomar", "en"} & set(consulta)


# ───── Ligar, desligar, elegir otro pedido y cambiar el filtro sueltan la selección ─────


def test_ligar_suelta_la_seleccion_y_conserva_el_pedido_y_el_filtro(client, e):
    partida = replace(PARTIDA, marcadas=("BV-2001", "BV-2002"))

    html = _pulsar(client, _abrir(client, e, partida), LIGAR)

    assert _estado(html) == _Estado(filtro=BAJIO)
    assert _del_lado_derecho(html) == [
        "Ligaste 2 facturas al PE-412: falta por facturar $67,384.40"
    ]


def test_desligar_suelta_la_seleccion_y_conserva_el_pedido_y_el_filtro(client, e):
    html = _abrir(client, e, CON_UNA)
    desligar = elemento(html, f"[data-desligar={e['BV-1990'].pk}]")
    envio = como_datos(lo_que_manda(desligar, "[data-formulario-de-desligar]"))
    direccion = reverse("compras:desligar_factura", args=[e["BV-1990"].pk])

    html = _abierta(client.post(direccion, envio, follow=True))

    assert _situaciones(e, "BV-1990") == [SituacionDeLaFactura.POR_LIGAR]
    assert _estado(html) == _Estado(filtro=BAJIO)


def test_elegir_otro_pedido_suelta_la_seleccion_y_conserva_el_filtro(client, e):
    html = _abrir(client, e, CON_UNA)
    (pe_98,) = elementos(html, "[data-pedido-por-facturar=PE-98]")

    html = _abierta(client.get(reverse("compras:facturas") + href_en(pe_98, "[data-elegir]")))

    assert _estado(html) == _Estado(pedido="PE-98", filtro=BAJIO)
    # Control: BV-2001 también se le puede ligar al PE-98; ahí está, sin marcar.
    assert _candidata(html, e, "BV-2001")


@pytest.mark.parametrize("filtro", [BAJIO, "Todos"])
def test_la_liga_de_otra_ligada_abre_su_pedido_sin_seleccion_y_con_el_filtro(client, e, filtro):
    html = _abrir(client, e, replace(CON_UNA, filtro=filtro))
    otras = elementos(elemento(html, "[data-otras-ligadas]"), "[data-otra-ligada]")
    (bv_1980,) = [liga for liga in otras if texto(liga) == "BV-1980"]

    html = _abierta(client.get(href_en(bv_1980, "[data-otra-ligada]")))

    assert _estado(html) == _Estado(pedido="PE-1003", filtro=filtro)


def test_cambiar_el_filtro_elige_el_primero_de_ese_proveedor_sin_marcadas(client, e):
    html = _abrir(client, e, CON_UNA)
    envio = dict(lo_que_manda(html, "[data-filtro-de-proveedor]")) | {"proveedor": e.norte.pk}

    html = _abierta(client.get(reverse("compras:facturas"), envio))

    assert _estado(html) == _Estado(pedido="PE-500", filtro=NORTE)


# ───── Marcar, desplegar o pulsar «Tomar» cambia solo esa parte ─────


def _marcar(client, e: Encinal, antes: _Estado, *marcadas: str) -> tuple[str, str]:
    """Deja marcadas esas en la pestaña que va en `antes`: la respuesta parcial y la dirección que
    deja en la página."""
    respuesta = pedir_las_marcadas(
        client, e.tomas, e, *marcadas, folio=antes.pedido, **_mas(e, antes)
    )
    return respuesta.content.decode(), respuesta["HX-Replace-Url"]


def test_marcar_bv2003_agrega_solo_esa_y_recargar_da_la_misma_pantalla(client, e):
    _abrir(client, e, CON_UNA)

    parcial, direccion = _marcar(client, e, CON_UNA, "BV-2001", "BV-2003")

    consulta = parse_qs(urlsplit(direccion).query)
    assert sorted(consulta.pop("marcada")) == sorted(str(e[f].pk) for f in PARTIDA.marcadas)
    assert consulta == {
        "empresa": [str(e.encinal.pk)],
        "pestana": [PESTANA],
        "pedido": [str(e["PE-412"].pk)],
        "proveedor": [str(e.bajio.pk)],
        "desplegada": [str(e["BV-2004"].pk)],
        "resaltada": [str(e["BV-2002"].pk)],
        "barra": ["desplegada"],
    }
    recargada = _abierta(client.get(direccion))
    assert _estado(recargada) == PARTIDA
    assert texto(elemento(recargada, "[data-barra]")) == texto(elemento(parcial, "[data-barra]"))


def test_al_desmarcar_las_dos_se_va_la_barra_y_lo_demas_sigue(client, e):
    _abrir(client, e, PARTIDA)

    parcial, direccion = _marcar(client, e, PARTIDA)

    assert not elementos(parcial, "[data-barra]")
    # Con la barra se va su estado: la próxima que se marque la saca plegada.
    assert "barra" not in parse_qs(urlsplit(direccion).query)
    assert _estado(_abierta(client.get(direccion))) == replace(PARTIDA, marcadas=(), barra="")


def _alternar(client, e: Encinal, html: str, folio: str, dice: str) -> str:
    liga = elemento(_candidata(html, e, folio), "[data-desplegar]")
    assert texto(liga) == dice
    return _abierta(client.get(href_en(liga, "[data-desplegar]")))


def test_ver_y_ocultar_los_conceptos_cambia_solo_lo_desplegado(client, e):
    html = _alternar(client, e, _abrir(client, e, CON_UNA), "BV-2003", "Ver sus conceptos")
    assert _estado(html) == replace(CON_UNA, desplegadas=("BV-2003", "BV-2004"))

    html = _alternar(client, e, html, "BV-2004", "Ocultar sus conceptos")
    assert _estado(html) == replace(CON_UNA, desplegadas=("BV-2003",))


def test_ver_los_conceptos_tras_marcar_lleva_las_marcadas_de_ahora(client, e):
    """La liga que manda la respuesta parcial, fuera de su lugar."""
    parcial, _ = _marcar(client, e, CON_UNA, "BV-2001", "BV-2003")

    liga = elemento(parcial, f"#desplegar-{e['BV-2003'].pk}")
    html = _abierta(client.get(href_en(liga, "[data-desplegar]")))

    assert _estado(html) == replace(PARTIDA, desplegadas=("BV-2003", "BV-2004"))


def test_pulsar_tomar_peg_1l_pide_confirmarlo_en_su_par_con_el_mismo_estado(client, e):
    partida = replace(PARTIDA, marcadas=("BV-2001", "BV-2004"))

    html = _pedir_peg_1l(client, _abrir(client, e, partida))

    assert _estado(html) == partida
    assert len(elementos(html, "[data-confirmar-sku]")) == 1
    par = par_de_la_barra(pares_de_la_barra(html), 5, "BV-2004")
    assert "PEG-1L" in texto(elemento(par, "[data-confirmar-sku]"))


def test_la_liga_de_tomar_peg_1l_baja_a_su_confirmacion(client, e):
    liga = _liga_de_peg_1l(_abrir(client, e, replace(PARTIDA, marcadas=("BV-2001", "BV-2004"))))

    par = par_de_la_barra(pares_de_la_barra(_abierta(client.get(liga))), 5, "BV-2004")

    confirmacion = elemento(par, f"#{urlsplit(liga).fragment}")
    assert "Tomar PEG-1L como SKU de «Pegamento PVC 1 L»" in texto(confirmacion)


def _elegir_la_linea_5_para_tor_1(client, e: Encinal, html: str) -> str:
    """En «TORNILLERÍA», elige la línea 5 y pulsa «Tomar TOR-1 como SKU», sin JavaScript."""
    boton = "[data-tomar-sku=TOR-1]"
    envio = como_datos(lo_que_manda(html, CASILLAS, boton))
    (tornilleria,) = e["BV-2012"].conceptos.all()
    envio[f"en-{tornilleria.pk}"] = [_linea(e, 5).clave]
    return _abierta(client.post(a_donde_envia(html, CASILLAS, boton)[1], envio, follow=True))


def test_elegir_la_linea_5_para_tor_1_pide_confirmarlo_con_el_mismo_estado(client, e):
    partida = replace(PARTIDA, marcadas=("BV-2001", "BV-2012"))

    html = _elegir_la_linea_5_para_tor_1(client, e, _abrir(client, e, partida))

    assert _estado(html) == partida
    (tornilleria,) = elementos(elemento(html, "[data-no-estan]"), "[data-no-esta]")
    assert "Tomar TOR-1 como SKU de «Pegamento PVC 1 L»" in texto(
        elemento(tornilleria, "[data-confirmar-sku]")
    )


def test_marcar_otra_cierra_el_tomar_por_confirmar_sin_guardar_ningun_sku(client, e):
    partida = replace(PARTIDA, marcadas=("BV-2004",))
    por_confirmar = _pedir_peg_1l(client, _abrir(client, e, partida))
    assert elementos(por_confirmar, "[data-confirmar-sku]")

    parcial, direccion = _marcar(client, e, partida, "BV-2001", "BV-2004")

    recargada = _abierta(client.get(direccion))
    for html in (parcial, recargada):
        assert "data-confirmar-sku" not in html
        # Control: el par sigue ofreciéndolo.
        par = par_de_la_barra(pares_de_la_barra(html), 5, "BV-2004")
        assert elementos(par, "[data-tomar-sku=PEG-1L]")
    assert _estado(recargada) == replace(partida, marcadas=("BV-2001", "BV-2004"))
    assert _sku(e, 5) == {""}


@pytest.mark.parametrize(
    ("folio", "dice", "desplegadas"),
    [
        ("BV-2003", "Ver sus conceptos", ("BV-2003", "BV-2004")),
        ("BV-2004", "Ocultar sus conceptos", ()),
    ],
)
def test_ver_u_ocultar_los_conceptos_cierra_el_tomar_por_confirmar(
    client, e, folio, dice, desplegadas
):
    partida = replace(PARTIDA, marcadas=("BV-2004",))
    por_confirmar = _pedir_peg_1l(client, _abrir(client, e, partida))
    assert elementos(por_confirmar, "[data-confirmar-sku]")

    html = _alternar(client, e, por_confirmar, folio, dice)

    assert "data-confirmar-sku" not in html
    assert _liga_de_peg_1l(html)  # control: el par sigue ofreciéndolo
    assert _estado(html) == replace(partida, desplegadas=desplegadas)


# ───── Lo que llega y no corresponde al pedido se ignora ─────


def _pedir(client, quien, e: Encinal, **mas):
    client.force_login(quien)
    return client.get(
        reverse("compras:facturas"), {"empresa": e.encinal.pk, "pestana": PESTANA, **mas}
    )


def test_una_marcada_de_otro_proveedor_se_ignora(client, e):
    marcadas = [e["AN-55"].pk, e["BV-2001"].pk]

    html = _abierta(_pedir(client, e.tomas, e, pedido=e["PE-412"].pk, marcada=marcadas))

    assert _estado(html) == _Estado(marcadas=("BV-2001",), barra="plegada")


def test_una_marcada_que_no_es_un_numero_se_ignora(client, e):
    html = _abierta(_pedir(client, e.tomas, e, pedido=e["PE-412"].pk, marcada="abc"))

    assert _estado(html) == _Estado()


def test_una_resaltada_de_otro_proveedor_se_ignora(client, e):
    del_norte = _pedir(client, e.tomas, e, pedido=e["PE-412"].pk, resaltada=e["AN-55"].pk)
    del_bajio = _pedir(client, e.tomas, e, pedido=e["PE-412"].pk, resaltada=e["BV-2002"].pk)

    assert _estado(_abierta(del_norte)) == _Estado()
    assert _estado(_abierta(del_bajio)) == _Estado(resaltadas=("BV-2002",))  # control


def test_un_pedido_que_no_se_lee_o_que_no_ve_es_404(client, e):
    assert _pedir(client, e.tomas, e, pedido="abc").status_code == 404
    assert _pedir(client, e.tomas, e, pedido=e["PE-600"].pk).status_code == 404
    # Control: el PE-412 abre.
    assert _elegido(_abierta(_pedir(client, e.tomas, e, pedido=e["PE-412"].pk))) == "PE-412"


# ───── La dirección de la pantalla vieja ─────


def test_la_direccion_vieja_lleva_a_la_pestana_con_cada_factura_como_venia(client, e):
    client.force_login(e.tomas)
    seleccion = {"marcada": "BV-2001", "desplegada": "BV-2003", "resaltada": "BV-2002"}

    respuesta = client.get(
        reverse("compras:ligar_facturas", args=[e["PE-412"].pk]),
        {clave: e[folio].pk for clave, folio in seleccion.items()},
    )

    assert respuesta.status_code == 302
    assert urlsplit(respuesta.url).fragment == f"candidata-{e['BV-2002'].pk}"
    assert _estado(_abierta(client.get(respuesta.url))) == _Estado(
        marcadas=("BV-2001",),
        desplegadas=("BV-2003",),
        resaltadas=("BV-2002",),
        barra="plegada",
    )


def test_la_direccion_vieja_con_una_resaltada_de_otro_proveedor_lleva_al_detalle(client, e):
    client.force_login(e.tomas)

    respuesta = client.get(
        reverse("compras:ligar_facturas", args=[e["PE-412"].pk]),
        {"marcada": e["BV-2001"].pk, "resaltada": e["AN-55"].pk},
    )

    # Control: con BV-2002, que sí es candidata, el ancla va en su renglón (las de arriba).
    assert urlsplit(respuesta.url).fragment == "detalle"
    assert _estado(_abierta(client.get(respuesta.url))) == _Estado(
        marcadas=("BV-2001",), barra="plegada"
    )


def test_la_direccion_vieja_sin_seleccion_lleva_al_pedido_sin_marcadas(client, e):
    client.force_login(e.tomas)

    respuesta = client.get(reverse("compras:ligar_facturas", args=[e["PE-412"].pk]), follow=True)

    assert _estado(_abierta(respuesta)) == _Estado()


def test_la_direccion_vieja_suelta_el_filtro_la_barra_y_el_tomar_por_confirmar(client, e):
    partida = replace(PARTIDA, marcadas=("BV-2004",))
    liga = _liga_de_peg_1l(_abrir(client, e, partida))
    todo = parse_qs(urlsplit(liga).query)
    assert {"proveedor", "barra", "tomar", "en"} <= todo.keys()
    assert "data-confirmar-sku" in _abierta(client.get(liga))  # control: en la pestaña, sí abre

    vieja = reverse("compras:ligar_facturas", args=[e["PE-412"].pk])
    html = _abierta(client.get(vieja, todo, follow=True))

    assert _estado(html) == replace(partida, filtro="Todos", barra="plegada")
    assert "data-confirmar-sku" not in html


# ───── Los números que se ofrecen tomar como SKU ─────


def test_un_concepto_sin_numero_que_no_esta_en_el_pedido_no_ofrece_tomar_ni_dice_motivo(client, e):
    for numero in (5, 8, 9, 10):
        pedidos.corregir_sku(e.admin, e["PE-412"], _linea(e, numero).clave, f"NUEVO-{numero}")

    html = _abrir(client, e, replace(PARTIDA, marcadas=("BV-2005", "BV-2012")))

    no_estan = elementos(elemento(html, "[data-no-estan]"), "[data-no-esta]")
    (flete,) = [li for li in no_estan if "FLETE" in texto(li)]
    assert not elementos(flete, "[data-tomar-sku]")
    assert not elementos(flete, "[data-sin-tomar]")
    # Control: la tornillería, que sí trae número, dice por qué no se toma.
    (tornilleria,) = [li for li in no_estan if "TORNILLERÍA" in texto(li)]
    assert texto(elemento(tornilleria, "[data-sin-tomar]")) == (
        "Todas las líneas del pedido ya tienen SKU: no se toma."
    )


# ───── Cada quien sigue pudiendo lo mismo ─────


def test_ines_compara_sin_ligar_ni_tomar(client, e):
    marcadas = _Estado(marcadas=("BV-2001", "BV-2004"), barra="desplegada")

    html = _pulsar(client, _abrir(client, e, marcadas, quien=e.ines), COMPARAR)

    assert _estado(html) == marcadas
    assert not elementos(html, LIGAR)
    par = par_de_la_barra(pares_de_la_barra(html), 5, "BV-2004")
    assert not elementos(par, "[data-tomar-sku]")
    # Control: Tomás, con las mismas dos.
    html = _pulsar(client, _abrir(client, e, marcadas), COMPARAR)
    assert texto(elemento(html, LIGAR)) == "Ligar 2 facturas"
    par = par_de_la_barra(pares_de_la_barra(html), 5, "BV-2004")
    assert texto(elemento(par, "[data-tomar-sku]")) == "Tomar PEG-1L como SKU"


@pytest.mark.parametrize(
    "accion", ["ligar_facturas", "revisar_estatus_de_las_marcadas", "tomar_sku"]
)
def test_beto_no_liga_ni_revisa_ni_toma_y_nada_cambia(client, e, sat_en_memoria, accion):
    html = _abrir(client, e, AL_TOMAR)
    envio = como_datos(lo_que_manda(html, CASILLAS, LIGAR))
    envio |= {"insumo": [_linea(e, 5).clave], "sku": ["PEG-1L"]}
    direccion = reverse(f"compras:{accion}", args=[e["PE-412"].pk])

    client.force_login(e.beto)
    assert client.post(direccion, envio).status_code == 403
    assert _situaciones(e, "BV-2001", "BV-2004") == [SituacionDeLaFactura.POR_LIGAR] * 2
    assert _sku(e, 5) == {""}
    assert sat_en_memoria.consultados == []

    # Control: a Tomás, el mismo envío sí lo deja.
    client.force_login(e.tomas)
    assert client.post(direccion, envio).status_code == 302


def test_rosa_que_no_abre_la_bandeja_no_compara(client, e):
    direccion = reverse("compras:comparar_las_marcadas", args=[e["PE-412"].pk])
    envio = {"marcada": [e["BV-2001"].pk]}

    client.force_login(e.rosa)
    assert client.post(direccion, envio).status_code == 403
    # Control: Beto, que abre la bandeja, sí.
    client.force_login(e.beto)
    assert client.post(direccion, envio).status_code == 302
