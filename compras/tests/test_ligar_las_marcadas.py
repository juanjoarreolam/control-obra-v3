"""Ligar las marcadas de un golpe desde la barra de «Pedidos por facturar» (ticket #137 de la spec
#129; ahí desde el ticket #161 de la spec #150):
el mensaje de cómo quedó la falta por facturar, la misma hora para toda la tanda, todo o nada con
el motivo de cada factura, la sustituta de una marcada, la que ya no está disponible, la huella de
las cifras y quién liga. Los datos son los comunes del ticket (`compras.tests.ligar_varias`):
salvo que la prueba diga otra cosa, Tomás abre la pestaña con PE-412, marca BV-1311, BV-1310 y
BV-1312 y pulsa el botón de ligar. Lo de dos envíos a la vez está en
`test_ligar_las_marcadas_a_la_vez.py`, y el doble envío en `test_ligar_las_marcadas_una_vez.py`."""

import re

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cfdi import memoria
from compras import cuadre, facturas, recepciones
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.ligar_varias import dia, escenario, subir, uuid_de
from compras.views_facturas import LAS_CIFRAS_CAMBIARON, LO_MARCADO_CAMBIO
from cuentas.models import Cambio
from tests.elementos import elemento, elementos, etiqueta, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, a_donde_envia, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

POR_LIGAR = SituacionDeLaFactura.POR_LIGAR
LIGADA = SituacionDeLaFactura.LIGADA
LAS_TRES = ("BV-1311", "BV-1310", "BV-1312")
NO_DISPONIBLE = "Una factura que marcaste ya no está disponible."


@pytest.fixture
def e():
    return escenario()


def _url(pedido) -> str:
    """La dirección del envío de ligar, bajo el pedido: la misma desde el ticket #161."""
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def _en_la_pestana(pedido, *pks) -> str:
    """«Pedidos por facturar» con `pedido` elegido y las facturas de `pks` marcadas."""
    return pestana_del_pedido(pedido, [("marcada", pk) for pk in pks])


def _de_vuelta(pedido) -> str:
    """La pestaña a la que se vuelve tras ligar: el pedido elegido, sin selección."""
    return pestana_del_pedido(pedido, ancla="detalle")


BOTON = "[data-ligar-marcadas]"  # el de la suma: el único que liga


def _abierta(client, e, quien, pedido, *folios) -> dict[str, list[str]]:
    """Lo que manda el formulario de ligar de la pantalla de `pedido` que abre `quien` con las
    facturas de `folios` marcadas, al pulsar el botón de la suma (que sale con marcadas que se
    liguen): un envío listo, con su token, su huella y las marcadas con que se pintó el botón."""
    client.force_login(quien)
    url = _en_la_pestana(pedido, *(e.facturas[f].pk for f in folios))
    return envio_al_abrir(client, url, boton=BOTON if folios else None)


def _marcar_tambien(envio: dict[str, list[str]], pk) -> None:
    """Suma `pk` a las marcadas de `envio` y a las del botón que se pulsa: el envío de quien
    tenía esa casilla marcada cuando se pintó el botón."""
    envio["marcada"].append(str(pk))
    envio["del_boton"] = [",".join([*envio["del_boton"], str(pk)])]


def _ligar(client, pedido, envio):
    """Manda `envio` a ligar las marcadas de `pedido` y sigue a donde lleve."""
    return client.post(_url(pedido), envio, follow=True)


def _boton(client, e, quien, pedido, *folios) -> str:
    """El texto del botón de ligar (#136) en la pantalla de `pedido` que abre `quien` con las
    facturas de `folios` marcadas: el que se pulsa. El mensaje después de ligar dice lo mismo."""
    client.force_login(quien)
    html = client.get(_en_la_pestana(pedido, *(e.facturas[f].pk for f in folios))).content.decode()
    return texto(elemento(html, "[data-ligar-marcadas]"))


def _ligadas_al(e, pedido, *folios) -> dict[str, tuple[str, int | None]]:
    """La situación y el pedido de cada factura de `folios`."""
    situaciones = {}
    for folio in folios:
        factura = Comprobante.objects.get(pk=e.facturas[folio].pk)
        situaciones[folio] = (factura.situacion, factura.pedido_id)
    return situaciones


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _motivos(respuesta) -> list[str]:
    """Los motivos de las facturas que no se ligaron, como se leen."""
    html = respuesta.content.decode()
    if not elementos(html, "[data-no-se-ligo]"):
        return []
    return [texto(m) for m in elementos(elemento(html, "[data-no-se-ligo]"), "[data-motivo]")]


def _ligo(**como) -> list[str]:
    """Los renglones del historial de cambios de ligar, en el orden en que se escribieron."""
    return list(
        Cambio.objects.filter(descripcion__startswith="Ligó", **como)
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )


def _ligo_la(folio: str, pedido: str = "PE-412", obra: str = "Torre Arce") -> str:
    return f"Ligó la factura {folio} de Materiales del Bajío al pedido {pedido} de {obra}."


def _candidata(respuesta, factura) -> str:
    return elemento(respuesta.content.decode(), f"[data-candidata={factura.pk}]")


def _marcada(respuesta, factura) -> bool:
    return " checked" in etiqueta(_candidata(respuesta, factura), "[data-casilla]")


def _pks(e, *folios) -> list[str]:
    """Los pk de las facturas de `folios`, como viajan en el formulario y en orden: el de las
    candidatas en la pantalla no importa aquí."""
    return sorted(str(e.facturas[f].pk) for f in folios)


def _lo_que_manda(respuesta) -> dict[str, list[str]]:
    """Lo que manda el formulario de ligar que pintó `respuesta`, como lo dejó la pantalla, al
    pulsar su botón de ligar."""
    return como_datos(lo_que_manda(respuesta.content.decode(), PROTEGIDO, BOTON))


def _marcadas_que_viajan(respuesta) -> list[str]:
    """Los pk de las marcadas que lleva el formulario de ligar repintado."""
    return _lo_que_manda(respuesta).get("marcada", [])


def _dato(respuesta, dato: str) -> str:
    """Una cifra del pedido elegido en la pestaña: `falta` (la falta por facturar), `recibido` o
    `facturado` (lo ya facturado, en sus cifras: «Total … · Recibido … · Ya facturado …»)."""
    html = elemento(respuesta.content.decode(), "[data-pedido-elegido]")
    if dato == "falta":
        return texto(elemento(html, "[data-dato=falta]")).removeprefix("Falta por facturar ")
    cifras = texto(elemento(html, "[data-cifras]"))
    rotulo = {"recibido": "Recibido", "facturado": "Ya facturado"}[dato]
    return re.search(rf"{rotulo} (-?\$[\d,.]+)", cifras)[1]


# Las marcadas se ligan juntas con un solo botón, y quien liga se queda en el pedido con el
# mensaje de cómo quedó la falta por facturar.


def test_las_tres_quedan_ligadas_y_el_mensaje_dice_lo_que_falta_por_facturar(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    # Sin «igual» ni «rebasan», como el mensaje no dice ni «igual» ni «rebasa».
    assert _boton(client, e, e.tomas, e.pe412, *LAS_TRES) == "Ligar 3 facturas"

    respuesta = _ligar(client, e.pe412, envio)

    assert respuesta.redirect_chain == [(_de_vuelta(e.pe412), 302)]
    assert _ligadas_al(e, e.pe412, *LAS_TRES) == {f: (LIGADA, e.pe412.pk) for f in LAS_TRES}
    # Con el total de BV-1312 ($3,450.00) y no su importe con IVA saldría $2,350.00.
    assert _mensajes(respuesta) == [
        ("Ligaste 3 facturas al PE-412: falta por facturar $2,320.00", "success")
    ]
    assert _dato(respuesta, "facturado") == "$20,880.00"


@pytest.mark.parametrize(
    "cuarta, boton, queda",
    [
        ("BV-1324", "Ligar 4 facturas (igual)", "igual"),  # falta $0.00
        ("BV-1322", "Ligar 4 facturas (igual)", "igual"),  # falta $0.50
        # Falta $1.00, y no «falta por facturar $1.00».
        ("BV-1317", "Ligar 4 facturas (igual)", "igual"),
        # Sin «igual» ni «rebasan».
        ("BV-1318", "Ligar 4 facturas", "falta por facturar $1.01"),
        ("BV-1323", "Ligar 4 facturas (igual)", "igual"),  # falta -$0.50
        # Falta -$1.00, y no «rebasa por $1.00».
        ("BV-1320", "Ligar 4 facturas (igual)", "igual"),
        ("BV-1321", "Ligar 4 facturas (rebasan por $1.01)", "rebasa por $1.01"),
    ],
)
def test_en_los_bordes_del_peso_el_boton_y_el_mensaje_dicen_lo_mismo(
    client, e, cuarta, boton, queda
):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES, cuarta)
    assert _boton(client, e, e.tomas, e.pe412, *LAS_TRES, cuarta) == boton

    respuesta = _ligar(client, e.pe412, envio)

    assert _mensajes(respuesta) == [(f"Ligaste 4 facturas al PE-412: {queda}", "success")]
    assert _ligadas_al(e, e.pe412, cuarta) == {cuarta: (LIGADA, e.pe412.pk)}


def test_una_seleccion_que_rebasa_la_falta_se_liga_igual(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES, "BV-1316")
    assert _boton(client, e, e.tomas, e.pe412, *LAS_TRES, "BV-1316") == (
        "Ligar 4 facturas (rebasan por $2,320.00)"
    )

    respuesta = _ligar(client, e.pe412, envio)

    assert _mensajes(respuesta) == [
        ("Ligaste 4 facturas al PE-412: rebasa por $2,320.00", "success")
    ]
    assert _ligadas_al(e, e.pe412, "BV-1316") == {"BV-1316": (LIGADA, e.pe412.pk)}


def test_con_una_sola_el_mensaje_dice_una_factura(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    assert _boton(client, e, e.tomas, e.pe412, "BV-1311") == "Ligar 1 factura"

    respuesta = _ligar(client, e.pe412, envio)

    assert _mensajes(respuesta) == [
        ("Ligaste 1 factura al PE-412: falta por facturar $12,760.00", "success")
    ]


def test_una_sola_en_la_banda_dice_igual(client, e):
    pe415 = e.pedidos["PE-415"]
    envio = _abierta(client, e, e.tomas, pe415, "BV-1325")
    assert _boton(client, e, e.tomas, pe415, "BV-1325") == "Ligar 1 factura (igual)"

    respuesta = _ligar(client, pe415, envio)

    assert respuesta.redirect_chain == [(_de_vuelta(pe415), 302)]
    assert _mensajes(respuesta) == [("Ligaste 1 factura al PE-415: igual", "success")]


def test_la_de_otra_moneda_se_liga_con_el_mismo_boton_y_no_resta_de_la_falta(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311", "BV-1313")
    assert _boton(client, e, e.tomas, e.pe412, "BV-1311", "BV-1313") == (
        "Ligar 2 facturas (1 en USD, que no se suma)"
    )

    respuesta = _ligar(client, e.pe412, envio)

    assert _ligadas_al(e, e.pe412, "BV-1311", "BV-1313") == {
        "BV-1311": (LIGADA, e.pe412.pk),
        "BV-1313": (LIGADA, e.pe412.pk),
    }
    assert _mensajes(respuesta) == [
        ("Ligaste 2 facturas al PE-412: falta por facturar $12,760.00", "success")
    ]


def test_la_que_no_se_parece_a_ninguna_linea_se_liga_sin_pedir_confirmacion(client, e):
    """BV-1312 trae un solo concepto, «Flete local»: un solo envío la liga."""
    respuesta = _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1312"))

    assert _ligadas_al(e, e.pe412, "BV-1312") == {"BV-1312": (LIGADA, e.pe412.pk)}
    assert _mensajes(respuesta) == [
        ("Ligaste 1 factura al PE-412: falta por facturar $13,920.00", "success")
    ]


# Ligar no consulta al SAT.


def test_ligar_no_consulta_al_sat(client, e, sat_en_memoria):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)

    _ligar(client, e.pe412, envio)

    assert sat_en_memoria.expresiones == []
    bv_1311 = Comprobante.objects.get(pk=e.facturas["BV-1311"].pk)
    assert (bv_1311.situacion, bv_1311.consultado_en) == (LIGADA, None)  # sigue «sin consultar»


# Toda la tanda queda ligada a la misma hora, en el orden de su fecha de emisión (luego de
# subida y luego pk), con un renglón de historial por factura.


def test_la_tanda_queda_ligada_a_la_misma_hora_y_el_historial_va_por_fecha_de_emision(client, e):
    bv_1310, bv_1311 = e.facturas["BV-1310"], e.facturas["BV-1311"]
    assert bv_1310.pk < bv_1311.pk  # los pk van al revés de su fecha de emisión

    _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1310", "BV-1311"))

    bv_1310.refresh_from_db()
    bv_1311.refresh_from_db()
    assert bv_1310.decidida_en == bv_1311.decidida_en
    assert _ligo() == [_ligo_la("BV-1311"), _ligo_la("BV-1310")]


def test_las_ligadas_quedan_por_hora_de_ligar_y_dentro_de_la_tanda_por_fecha_de_emision(client, e):
    _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1310", "BV-1311"))

    pantalla = client.get(_en_la_pestana(e.pe412)).content.decode()
    ligadas = elementos(elemento(pantalla, "[data-ligadas]"), "[data-ligada]")
    assert [texto(elemento(f, "[data-folio]")) for f in ligadas] == [
        "BV-1300",
        "BV-1311",
        "BV-1310",
    ]


def test_con_la_misma_fecha_de_emision_va_primero_la_que_se_subio_antes(client, e):
    """BV-1350 se subió el 9 Dic y BV-1351 el 8 Dic, las dos emitidas el 8 Dic."""
    _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1350", "BV-1351"))

    assert _ligo() == [_ligo_la("BV-1351"), _ligo_la("BV-1350")]


def test_con_la_misma_fecha_de_emision_y_de_subida_va_primero_la_de_pk_menor(client, e):
    bv_1350, bv_1351 = e.facturas["BV-1350"], e.facturas["BV-1351"]
    Comprobante.objects.filter(pk=bv_1351.pk).update(subido_en=bv_1350.subido_en)
    assert bv_1350.pk < bv_1351.pk

    _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1351", "BV-1350"))

    assert _ligo() == [_ligo_la("BV-1350"), _ligo_la("BV-1351")]


def test_la_sustituta_que_se_liga_sola_despues_queda_con_su_propia_hora(
    client, e, archivos_en_memoria
):
    _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, *LAS_TRES))
    tanda = Comprobante.objects.get(pk=e.facturas["BV-1311"].pk).decidida_en

    bv_1302 = subir(e, "BV-1302", "5000.00", "800.00", dia(9), sustituye=("BV-1300",))

    bv_1302.refresh_from_db()
    assert (bv_1302.situacion, bv_1302.pedido_id) == (LIGADA, e.pe412.pk)
    assert bv_1302.decidida_en > tanda


# Todo o nada: si una marcada ya no se puede ligar, no se liga ninguna, y la pantalla vuelve con
# la selección y el motivo de cada factura.


def test_una_cancelada_entre_pintar_y_ligar_no_deja_ligar_ninguna(client, e, sat_en_memoria):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    sat_en_memoria.responder(uuid_de("BV-1312"), memoria.CANCELADO)
    facturas.revisar_estatus([e.facturas["BV-1312"]])

    respuesta = _ligar(client, e.pe412, envio)

    assert respuesta.status_code == 200
    assert respuesta.redirect_chain == []
    assert _ligadas_al(e, e.pe412, *LAS_TRES) == {f: (POR_LIGAR, None) for f in LAS_TRES}
    assert _motivos(respuesta) == ["La factura BV-1312 está cancelada en el SAT: ya no se liga."]
    assert _marcada(respuesta, e.facturas["BV-1311"])
    assert _marcada(respuesta, e.facturas["BV-1310"])
    # La pestaña la deja marcada, con su motivo en su renglón (ticket #156): se desmarca a mano.
    assert _marcada(respuesta, e.facturas["BV-1312"])
    assert elementos(_candidata(respuesta, e.facturas["BV-1312"]), "[data-ya-no-se-liga]")
    assert sorted(_marcadas_que_viajan(respuesta)) == _pks(e, *LAS_TRES)
    assert _ligo() == []
    # Las ligadas de PE-412 no cambiaron.
    assert "las cifras cambiaron" not in respuesta.content.decode().lower()


def test_una_ligada_a_otro_pedido_entre_pintar_y_ligar_no_deja_ligar_ninguna(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    facturas.ligar(e.renata, e.facturas["BV-1310"], e.pedidos["PE-415"])

    respuesta = _ligar(client, e.pe412, envio)

    assert _motivos(respuesta) == ["La factura BV-1310 ya está ligada al pedido PE-415."]
    assert _ligadas_al(e, e.pe412, "BV-1311", "BV-1312") == {
        "BV-1311": (POR_LIGAR, None),
        "BV-1312": (POR_LIGAR, None),
    }
    assert _marcada(respuesta, e.facturas["BV-1311"])
    assert _marcada(respuesta, e.facturas["BV-1312"])


def test_la_ligada_a_un_pedido_de_otra_obra_no_lo_nombra(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    facturas.ligar(e.renata, e.facturas["BV-1310"], e.pedidos["PE-416"])

    respuesta = _ligar(client, e.pe412, envio)

    assert _motivos(respuesta) == ["La factura BV-1310 ya está ligada a un pedido de otra obra."]
    assert "PE-416" not in respuesta.content.decode()
    assert "Casa Olmo" not in respuesta.content.decode()
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}


def test_a_quien_liga_en_la_otra_obra_si_le_nombra_el_pedido(client, e):
    envio = _abierta(client, e, e.renata, e.pe412, *LAS_TRES)
    facturas.ligar(e.ximena, e.facturas["BV-1310"], e.pedidos["PE-416"])

    respuesta = _ligar(client, e.pe412, envio)

    assert _motivos(respuesta) == ["La factura BV-1310 ya está ligada al pedido PE-416."]


def test_una_marcada_no_es_de_pedido_entre_pintar_y_ligar_no_deja_ligar_ninguna(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    facturas.marcar(e.renata, e.facturas["BV-1312"])

    respuesta = _ligar(client, e.pe412, envio)

    assert _motivos(respuesta) == [
        "La factura BV-1312 está marcada como «no es de pedido»: regrésala a por ligar para "
        "ligarla."
    ]
    assert _ligadas_al(e, e.pe412, "BV-1311", "BV-1310") == {
        "BV-1311": (POR_LIGAR, None),
        "BV-1310": (POR_LIGAR, None),
    }


# Una marcada que quedó sustituida trae a su sustituta, sin marcar y con un aviso.


def test_la_marcada_sustituida_trae_a_su_sustituta_sin_marcar_y_con_aviso(
    client, e, archivos_en_memoria
):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    bv_1319 = subir(e, "BV-1319", "4000.00", "640.00", dia(9), sustituye=("BV-1311",))

    respuesta = _ligar(client, e.pe412, envio)

    assert _ligadas_al(e, e.pe412, *LAS_TRES) == {f: (POR_LIGAR, None) for f in LAS_TRES}
    assert _motivos(respuesta) == [
        "La factura BV-1311 está sustituida por BV-1319: ya no se liga. Liga BV-1319 en su lugar."
    ]
    # La sustituta sale entre las por ligar, sin marcar: el motivo dice que se ligue en su lugar.
    assert not _marcada(respuesta, bv_1319)
    assert _marcada(respuesta, e.facturas["BV-1310"])
    assert _marcada(respuesta, e.facturas["BV-1312"])


# Una factura que quien liga ya no puede ver, o que salió de la app, dice solo «ya no está
# disponible», sin folio, UUID, pedido ni obra, y sin un 404.


def test_la_que_quien_liga_no_ve_dice_solo_que_ya_no_esta_disponible(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    _marcar_tambien(envio, e.facturas["AS-0090"].pk)

    respuesta = client.post(_url(e.pe412), envio)

    assert respuesta.status_code == 200
    assert _motivos(respuesta) == [NO_DISPONIBLE]
    html = respuesta.content.decode()
    for delata in ("AS-0090", uuid_de("AS-0090"), "Aceros de la Sierra", "PE-430", "Casa Olmo"):
        assert delata not in html
    # Control: BV-1311, en la misma respuesta, sí sale con su folio.
    assert "BV-1311" in _candidata(respuesta, e.facturas["BV-1311"])
    assert _ligadas_al(e, e.pe412, "BV-1311", "AS-0090") == {
        "BV-1311": (POR_LIGAR, None),
        "AS-0090": (POR_LIGAR, None),
    }


def test_la_que_no_existe_dice_lo_mismo(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    _marcar_tambien(envio, 999999)

    respuesta = client.post(_url(e.pe412), envio)

    assert respuesta.status_code == 200
    assert _motivos(respuesta) == [NO_DISPONIBLE]
    assert "BV-1311" in _candidata(respuesta, e.facturas["BV-1311"])
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}


# El envío se rechaza, sin ligar, si cambió lo facturado del pedido, su total o el conjunto de sus
# ligadas, aunque se compense; no si solo cambió lo recibido.


def _se_rechazo_por_las_cifras(e, respuesta) -> bool:
    return (
        respuesta.status_code == 200
        and (LAS_CIFRAS_CAMBIARON, "warning") in _mensajes(respuesta)
        and _ligadas_al(e, e.pe412, *LAS_TRES) == {f: (POR_LIGAR, None) for f in LAS_TRES}
    )


def test_desligar_y_ligar_lo_mismo_se_rechaza_aunque_lo_facturado_no_cambie(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    facturas.desligar(e.renata, e.facturas["BV-1300"], e.pe412)
    facturas.ligar(e.renata, e.facturas["BV-1301"], e.pe412)

    respuesta = _ligar(client, e.pe412, envio)

    assert _se_rechazo_por_las_cifras(e, respuesta)
    assert _dato(respuesta, "facturado") == "$5,800.00"
    ligadas = elemento(respuesta.content.decode(), "[data-ligadas]")
    assert "BV-1301" in ligadas
    assert all(_marcada(respuesta, e.facturas[f]) for f in LAS_TRES)
    assert _motivos(respuesta) == []


def test_cerrar_con_faltante_cambia_el_total_y_se_rechaza(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    al_pintar = client.get(_en_la_pestana(e.pe412))
    assert _dato(al_pintar, "falta") == "$17,400.00"
    recepciones.cerrar_con_faltante(e.renata, e.pe412, "No llegó lo demás")

    respuesta = _ligar(client, e.pe412, envio)

    assert _se_rechazo_por_las_cifras(e, respuesta)
    assert _dato(respuesta, "falta") == "$5,800.00"


def test_un_egreso_que_empieza_a_restar_se_rechaza(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    e.egreso("NC-7", "580.00", dia(9), acredita=("BV-1300",))

    respuesta = _ligar(client, e.pe412, envio)

    assert _se_rechazo_por_las_cifras(e, respuesta)
    assert _dato(respuesta, "facturado") == "$5,220.00"


def test_la_sustituta_de_una_ligada_que_se_liga_sola_rechaza_el_envio(
    client, e, archivos_en_memoria
):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    subir(e, "BV-1302", "5000.00", "800.00", dia(9), sustituye=("BV-1300",))

    respuesta = _ligar(client, e.pe412, envio)

    assert _se_rechazo_por_las_cifras(e, respuesta)
    assert _dato(respuesta, "facturado") == "$5,800.00"  # con BV-1302 en lugar de BV-1300


def test_una_recepcion_entre_pintar_y_ligar_no_rechaza(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311", "BV-1310")
    e.recibir(e.pe412, "4")  # lo recibido neto pasa de $11,600.00 a $16,240.00

    respuesta = _ligar(client, e.pe412, envio)

    assert _mensajes(respuesta) == [
        ("Ligaste 2 facturas al PE-412: falta por facturar $5,800.00", "success")
    ]
    assert _dato(respuesta, "recibido") == "$16,240.00"


def test_ligar_otra_a_otro_pedido_no_rechaza(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    facturas.ligar(e.renata, e.facturas["BV-1316"], e.pedidos["PE-415"])

    respuesta = _ligar(client, e.pe412, envio)

    assert _ligadas_al(e, e.pe412, *LAS_TRES) == {f: (LIGADA, e.pe412.pk) for f in LAS_TRES}
    assert _mensajes(respuesta) == [
        ("Ligaste 3 facturas al PE-412: falta por facturar $2,320.00", "success")
    ]


@pytest.mark.parametrize("huella", [None, "", "facturas:;egresos:;total:23200.00", "no-se-lee"])
def test_sin_huella_o_con_una_que_no_es_la_se_rechaza_como_si_cambiaran_las_cifras(
    client, e, huella
):
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    assert envio["huella"] != [huella]  # control: la que se pintó es otra
    if huella is None:
        del envio["huella"]
    else:
        envio["huella"] = [huella]

    respuesta = _ligar(client, e.pe412, envio)

    assert _se_rechazo_por_las_cifras(e, respuesta)
    assert _ligo() == []


def test_tras_el_rechazo_por_las_cifras_la_pantalla_repintada_si_liga(client, e):
    """La huella repintada es la de ahora: el mismo formulario, mandado otra vez, liga."""
    envio = _abierta(client, e, e.tomas, e.pe412, *LAS_TRES)
    e.egreso("NC-7", "580.00", dia(9), acredita=("BV-1300",))
    rechazo = _ligar(client, e.pe412, envio)
    otra_vez = _lo_que_manda(rechazo)

    respuesta = _ligar(client, e.pe412, otra_vez)

    assert otra_vez["token"] == envio["token"]
    assert otra_vez["huella"] != envio["huella"]
    # $23,200.00 - ($5,800.00 - $580.00 + $15,080.00)
    assert _mensajes(respuesta) == [
        ("Ligaste 3 facturas al PE-412: falta por facturar $2,900.00", "success")
    ]


# Solo liga quien edita pedidos y ve costos en la obra del pedido; a los demás el envío les
# contesta como hoy a quien no puede.


def test_quien_ve_el_cuadre_sin_editar_pedidos_recibe_403(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    client.force_login(e.paula)

    assert client.post(_url(e.pe412), envio).status_code == 403
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}
    # Control: Tomás, con el mismo envío, la liga.
    client.force_login(e.tomas)
    assert client.post(_url(e.pe412), envio).status_code == 302
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (LIGADA, e.pe412.pk)}


def test_el_administrador_sin_rol_recibe_403(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    client.force_login(e.ines)

    assert client.post(_url(e.pe412), envio).status_code == 403
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}
    assert _ligo() == []


def test_quien_no_ve_el_pedido_recibe_404(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    client.force_login(e.ximena)

    assert client.post(_url(e.pe412), envio).status_code == 404
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}
    # Control: en su obra, Ximena liga.
    pe416 = e.pedidos["PE-416"]
    respuesta = _ligar(client, pe416, _abierta(client, e, e.ximena, pe416, "BV-1316"))
    assert respuesta.redirect_chain == [(_de_vuelta(pe416), 302)]
    assert _ligadas_al(e, pe416, "BV-1316") == {"BV-1316": (LIGADA, pe416.pk)}


def test_ligar_varias_rechaza_a_quien_no_liga_en_la_obra_del_pedido(e):
    """La regla es del dominio, no solo de la vista (que contesta 403 antes): Paula ve costos en
    Torre Arce sin editar pedidos, y Ximena liga, pero en Casa Olmo."""
    marcadas = [e.facturas["BV-1311"].pk, e.facturas["BV-1310"].pk]
    vista = facturas.huella(cuadre.de(e.pe412))

    for quien in (e.paula, e.ximena, e.ines):
        with pytest.raises(facturas.FacturaRechazada) as rechazo:
            facturas.ligar_varias(quien, e.pe412, marcadas, vista)
        assert str(rechazo.value) == "No puedes ligar facturas a los pedidos de Torre Arce."
    assert _ligadas_al(e, e.pe412, "BV-1311", "BV-1310") == {
        "BV-1311": (POR_LIGAR, None),
        "BV-1310": (POR_LIGAR, None),
    }
    assert _ligo() == []
    # Control: Tomás, que liga en Torre Arce, las liga con lo mismo.
    ligadas = facturas.ligar_varias(e.tomas, e.pe412, marcadas, vista)
    assert [f.folio_mostrado for f in ligadas.facturas] == ["BV-1311", "BV-1310"]
    assert _ligo() == [_ligo_la("BV-1311"), _ligo_la("BV-1310")]


def test_ligar_una_sola_sigue_las_reglas_de_ligar_varias(e, sat_en_memoria):
    """`facturas.ligar` es el caso de uno: pregunta lo mismo y dice lo mismo que la tanda."""
    bv1311, bv1312 = e.facturas["BV-1311"], e.facturas["BV-1312"]
    sat_en_memoria.responder(uuid_de("BV-1312"), memoria.CANCELADO)
    facturas.revisar_estatus([bv1312])

    for quien, factura, motivo in (
        (e.paula, bv1311, "No puedes ligar facturas a los pedidos de Torre Arce."),
        (e.tomas, bv1312, "La factura BV-1312 está cancelada en el SAT: ya no se liga."),
    ):
        with pytest.raises(facturas.FacturaRechazada) as de_una:
            facturas.ligar(quien, factura, e.pe412)
        assert str(de_una.value) == motivo
        vista = facturas.huella(cuadre.de(e.pe412))
        with pytest.raises((facturas.FacturaRechazada, facturas.NoSeLigoNinguna)) as de_varias:
            facturas.ligar_varias(quien, e.pe412, [factura.pk], vista)
        assert str(de_varias.value) == motivo
    assert _ligo() == []
    # Control: la que sí se liga queda igual por los dos caminos.
    facturas.ligar(e.tomas, bv1311, e.pe412)
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (LIGADA, e.pe412.pk)}
    assert _ligo() == [_ligo_la("BV-1311")]


# El formulario de ligar es solo de quien liga.


def test_el_formulario_de_ligar_lleva_la_seleccion_la_huella_y_el_token(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311", "BV-1310")

    assert sorted(envio["marcada"]) == _pks(e, "BV-1311", "BV-1310")
    assert envio["huella"] == [f"facturas:{e.facturas['BV-1300'].pk};egresos:;total:23200.00"]
    assert len(envio["token"]) == 1


def test_quien_ve_en_solo_lectura_no_recibe_el_formulario_de_ligar(client, e):
    """En la pestaña, quien solo compara tiene casillas y su barra (ticket #155), sin el botón de
    ligar ni el registro del doble envío."""
    bv1311 = e.facturas["BV-1311"].pk
    # Inés, administradora sin rol en la obra, solo compara.
    client.force_login(e.ines)
    respuesta = client.get(_en_la_pestana(e.pe412, bv1311))
    assert respuesta.status_code == 200
    html = respuesta.content.decode()
    assert "data-ligar-marcadas" not in html
    assert "enviar-una-vez" not in html
    # Control: sí tiene su casilla, marcada, y su barra de quien solo compara.
    casilla = etiqueta(elemento(html, f"[data-candidata={bv1311}]"), "[data-casilla]")
    assert " checked" in casilla
    barra = elemento(html, "[data-barra]")
    assert texto(elemento(barra, "[data-solo-compara]")) == "Solo lectura: comparas, no ligas"
    # Paula, que ve pagos y costos en la obra, no abre la bandeja: tampoco recibe el formulario.
    client.force_login(e.paula)
    assert client.get(_en_la_pestana(e.pe412, bv1311)).status_code == 403
    client.force_login(e.tomas)  # control
    html = client.get(_en_la_pestana(e.pe412, bv1311)).content.decode()
    assert elementos(html, "[data-ligar-marcadas]")
    assert "data-enviar-una-vez" in etiqueta(html, "[data-casillas]")


# El botón de la suma es el único que liga, y liga solo el conjunto que decía.


def _pantalla_con(client, e, *folios) -> str:
    """La pestaña con PE-412 elegido que abre Tomás con `folios` marcadas."""
    client.force_login(e.tomas)
    return client.get(_en_la_pestana(e.pe412, *(e.facturas[f].pk for f in folios))).content.decode()


def test_el_boton_de_la_suma_envia_el_formulario_de_las_casillas_a_ligar(client, e):
    html = _pantalla_con(client, e, "BV-1311")

    assert a_donde_envia(html, "[data-casillas]", BOTON) == ("post", _url(e.pe412))


def test_el_primer_boton_del_formulario_el_de_enter_en_una_casilla_compara_y_no_liga(client, e):
    """Enter con el foco en una casilla envía el formulario con su primer botón de envío: uno que
    no se ve, antes del de ligar, y que manda a «Comparar las marcadas». En el navegador:
    `test_ligar_las_marcadas_en_navegador.py`."""
    html = _pantalla_con(client, e, "BV-1311")
    botones = re.findall(r"<button\b[^>]*>", elemento(html, "[data-casillas]"))

    assert "data-al-pulsar-enter" in botones[0] and " hidden" in botones[0]
    assert a_donde_envia(html, "[data-casillas]", "[data-al-pulsar-enter]") == (
        "post",
        reverse("compras:comparar_las_marcadas", args=[e.pe412.pk]),
    )
    assert any("data-ligar-marcadas" in boton for boton in botones[1:])  # control: va después


def test_el_boton_lleva_las_marcadas_con_que_se_pinto(client, e):
    """En la pantalla y en la respuesta parcial de las casillas, que lo repinta: las casillas
    marcadas en ese momento, como van en la pantalla."""
    bv1311 = e.facturas["BV-1311"]
    pantalla = _pantalla_con(client, e, "BV-1310", "BV-1311")
    parcial = client.get(
        reverse("compras:marcadas_al_ligar", args=[e.pe412.pk]), {"marcada": [bv1311.pk]}
    ).content.decode()

    al_ligar = como_datos(lo_que_manda(pantalla, PROTEGIDO, BOTON))
    assert sorted(al_ligar["marcada"]) == _pks(e, "BV-1311", "BV-1310")
    assert al_ligar["del_boton"] == [",".join(al_ligar["marcada"])]
    assert f'name="del_boton" value="{bv1311.pk}"' in etiqueta(parcial, BOTON)
    # Sin pulsarlo no viaja: los otros botones del formulario no dicen qué se liga.
    assert "del_boton" not in como_datos(lo_que_manda(pantalla, PROTEGIDO, "[data-comparar]"))


def _decia_otra_cosa(respuesta) -> bool:
    """Si el envío se rechazó porque sus casillas no eran las del botón que se pulsó."""
    html = respuesta.content.decode()
    return bool(elementos(html, "[data-mensajes]")) and (
        LO_MARCADO_CAMBIO,
        "warning",
    ) in mensajes_con_su_nivel(html)


def test_si_se_marco_otra_despues_de_pintar_el_boton_no_se_liga_ninguna(client, e):
    """Tomás abre PE-412 con BV-1311 marcada: el botón dice «Ligar 1 factura». Marca además
    BV-1310 y, sin que nada repinte el botón (sin JavaScript, o con la respuesta parcial fallida o
    en camino), lo pulsa: llegan dos casillas y el botón decía una."""
    bv1311, bv1310 = e.facturas["BV-1311"], e.facturas["BV-1310"]
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    envio["marcada"].append(str(bv1310.pk))

    respuesta = client.post(_url(e.pe412), envio)

    assert respuesta.status_code == 200
    assert _decia_otra_cosa(respuesta)
    assert _ligadas_al(e, e.pe412, "BV-1311", "BV-1310") == {
        "BV-1311": (POR_LIGAR, None),
        "BV-1310": (POR_LIGAR, None),
    }
    assert _ligo() == []
    # Se repinta con la selección que llegó, su suma y su botón.
    html = respuesta.content.decode()
    assert _marcada(respuesta, bv1311) and _marcada(respuesta, bv1310)
    assert texto(elemento(html, "[data-renglon=falta]")) == "falta por facturar $5,800.00"
    assert texto(elemento(html, BOTON)) == "Ligar 2 facturas"
    # El rechazo no gasta el envío: el botón repintado liga las dos.
    otra_vez = _lo_que_manda(respuesta)
    assert otra_vez["token"] == envio["token"]
    assert _mensajes(_ligar(client, e.pe412, otra_vez)) == [
        ("Ligaste 2 facturas al PE-412: falta por facturar $5,800.00", "success")
    ]


def test_si_se_desmarco_una_despues_de_pintar_el_boton_no_se_liga_ninguna(client, e):
    """El botón decía «Ligar 2 facturas»; al pulsarlo solo queda marcada BV-1311."""
    bv1311, bv1310 = e.facturas["BV-1311"], e.facturas["BV-1310"]
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311", "BV-1310")
    envio["marcada"] = [str(bv1311.pk)]

    respuesta = client.post(_url(e.pe412), envio)

    assert respuesta.status_code == 200
    assert _decia_otra_cosa(respuesta)
    assert _ligo() == []
    assert _marcada(respuesta, bv1311) and not _marcada(respuesta, bv1310)
    assert texto(elemento(respuesta.content.decode(), BOTON)) == "Ligar 1 factura"


def test_si_llegan_otras_tantas_que_no_son_las_del_boton_no_se_liga_ninguna(client, e):
    """Se desmarcó una y se marcó otra: la cuenta es la misma, el conjunto no."""
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    envio["marcada"] = [str(e.facturas["BV-1310"].pk)]

    respuesta = client.post(_url(e.pe412), envio)

    assert _decia_otra_cosa(respuesta)
    assert _ligo() == []


def test_un_envio_sin_el_boton_de_ligar_no_liga(client, e):
    """Las casillas mandadas a la dirección de ligar sin el par del botón de la suma (un envío
    que no lo pulsó) no ligan nada. Control: con el botón, el mismo envío liga."""
    envio = _abierta(client, e, e.tomas, e.pe412, "BV-1311")
    sin_boton = {campo: valor for campo, valor in envio.items() if campo != "del_boton"}

    respuesta = client.post(_url(e.pe412), sin_boton)

    assert respuesta.status_code == 200
    assert _decia_otra_cosa(respuesta)
    assert _ligadas_al(e, e.pe412, "BV-1311") == {"BV-1311": (POR_LIGAR, None)}
    assert _mensajes(_ligar(client, e.pe412, envio)) == [
        ("Ligaste 1 factura al PE-412: falta por facturar $12,760.00", "success")
    ]


def test_la_marcada_que_ya_no_se_liga_cuenta_entre_las_del_boton(client, e, sat_en_memoria):
    """El botón lleva todas las casillas marcadas, también la de la que ya no se liga, que no
    entra a su suma: al pulsarlo, el rechazo es el de esa factura, con su motivo (#139)."""
    bv1312 = e.facturas["BV-1312"]
    sat_en_memoria.responder(uuid_de("BV-1312"), memoria.CANCELADO)
    facturas.revisar_estatus([bv1312])

    respuesta = _ligar(client, e.pe412, _abierta(client, e, e.tomas, e.pe412, "BV-1311", "BV-1312"))

    assert not _decia_otra_cosa(respuesta)
    assert _motivos(respuesta) == ["La factura BV-1312 está cancelada en el SAT: ya no se liga."]


def test_sin_marcadas_no_liga_nada_y_lo_dice(client, e):
    envio = _abierta(client, e, e.tomas, e.pe412)
    assert "marcada" not in envio

    respuesta = _ligar(client, e.pe412, envio)

    assert respuesta.status_code == 200
    errores = elemento(respuesta.content.decode(), "[data-errores-de-ligar]")
    assert texto(errores) == "Marca las facturas que vas a ligar."
    assert _ligo() == []


# El repintado tras un rechazo corre en un número fijo de consultas, sean cuantas sean las marcadas.


def _rechazado(client, e, folios):
    """Envía `folios` marcadas con una huella que no se lee, que se rechaza como si cambiaran las
    cifras: el repintado de la pantalla, y sus consultas."""
    envio = _abierta(client, e, e.tomas, e.pe412, *folios)
    envio["huella"] = ["no-se-lee"]
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.post(_url(e.pe412), envio)
    assert respuesta.status_code == 200  # el repintado, no la redirección
    return respuesta, len(consultas)


def test_el_repintado_tras_un_rechazo_corre_en_un_numero_fijo_de_consultas(client, e):
    """Con 2 y con 12 marcadas, cada una con un concepto y un egreso propio que empezaría a
    restar."""
    propias = []
    for n in range(12):
        folio = f"BV-14{n:02d}"
        e.factura(folio, "116.00", dia(9), conceptos=(("Flete", "100.00"),))
        e.egreso(f"NC-4{n:02d}", "11.60", dia(10), acredita=(folio,))
        propias.append(folio)

    _, con_2 = _rechazado(client, e, propias[:2])
    respuesta, con_12 = _rechazado(client, e, propias)

    assert con_12 == con_2
    # Control: el rechazo repintó la pantalla con las 12 marcadas.
    assert sorted(_marcadas_que_viajan(respuesta)) == _pks(e, *propias)
    assert ("Las cifras cambiaron: se reordenaron las candidatas.", "warning") in _mensajes(
        respuesta
    )
