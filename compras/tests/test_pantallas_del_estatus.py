"""Pantallas del estatus en el SAT (#459): el detalle de la bandeja y el bloque del cuadre dicen el
estatus de cada factura y lo revisan al momento («Revisar estatus»).

El SAT es el doble en memoria (`sat_en_memoria`): responde «Vigente» a todo, salvo lo que la
prueba le pide. El pedido es el de `test_cuadre` (4,056.79 con IVA), a María Rosales y a nombre
de la Constructora Obra Demo; liga quien hace las compras de la obra (`g.compras`).
"""

import re
from dataclasses import replace
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from cfdi.memoria import CANCELADO, VIGENTE
from compras import facturas, pedidos, requisiciones
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests import test_cuadre as base
from compras.tests import test_pantallas_del_cuadre as del_cuadre
from compras.tests.cfdis import egreso_por, factura_por, uuid_de_la_factura, uuid_del_egreso, xml
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

g, almacenista, admin, contabilidad, demo, rosales, auditor = (
    base.g,
    base.almacenista,
    base.admin,
    base.contabilidad,
    base.demo,
    base.rosales,
    del_cuadre.auditor,
)


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _uuid(folio: int) -> str:
    """El UUID de `cfdis.factura_por(folio, …)`."""
    return f"9C0E2B7A-1D4F-4E6A-8B3C-{folio:012d}"


def _subir(admin, *contenidos: bytes) -> list[Comprobante]:
    resultados = facturas.subir(admin, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return [r.comprobante for r in resultados]


def _detalle(client, quien, factura) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": factura.empresa_id, "pestana": "por_ligar", "factura": factura.pk},
    )
    return elemento(respuesta.text, "[data-detalle]")


# El detalle de la bandeja.


def test_el_detalle_dice_el_estatus_de_la_factura_si_no_es_vigente(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.responder(_uuid(2), CANCELADO)
    sat_en_memoria.sin_respuesta.add(_uuid(3))
    sat_en_memoria.responder(_uuid(4), replace(VIGENTE, estatus_cancelacion="En proceso"))
    vigente, cancelada, sin_consultar, en_proceso = _subir(
        admin, *(factura_por(folio, "100.00", "16.00") for folio in (1, 2, 3, 4))
    )

    def estatus(factura) -> list[str]:
        detalle = _detalle(client, g.compras, factura)
        assert _texto(elemento(detalle, "[data-dato=rfc]")) == "ROGM750312K45"  # es su detalle
        return [_texto(e) for e in elementos(detalle, "[data-dato=estatus]")]

    assert estatus(cancelada) == ["Cancelado"]
    assert estatus(sin_consultar) == ["Sin consultar"]
    assert estatus(en_proceso) == ["Vigente · cancelación: en proceso"]
    assert estatus(vigente) == []
    # Sin consultar cuenta como vigente en el cuadre, pero su estatus sí se muestra.
    assert [
        Comprobante.objects.get(pk=f.pk).estatus_sin_novedad
        for f in (vigente, cancelada, sin_consultar, en_proceso)
    ] == [True, False, False, False]

    # La etiqueta: gris la cancelada; ámbar la que espera algo.
    def etiqueta(factura) -> str:
        detalle = _detalle(client, g.compras, factura)
        return re.search(
            r'class="etiqueta (etiqueta--\w+)"', elemento(detalle, "[data-dato=estatus]")
        )[1]

    assert [etiqueta(f) for f in (cancelada, sin_consultar, en_proceso)] == [
        "etiqueta--cancelado",
        "etiqueta--pendiente",
        "etiqueta--pendiente",
    ]


def test_cada_egreso_y_complemento_de_pago_dice_su_estatus_si_no_es_vigente(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    (factura,) = _subir(admin, factura_por(1, "1000.00", "160.00"))
    sat_en_memoria.responder(uuid_del_egreso(88), CANCELADO)
    sat_en_memoria.sin_respuesta.add("F6C1A8E3-5D2B-4C9F-B7E0-9A4D3C2B1F85")  # el del pago
    _subir(
        admin,
        egreso_por(88, "100.00", "16.00", (("01", factura.uuid),)),
        egreso_por(89, "50.00", "8.00", (("01", factura.uuid),)),
        xml("pago"),
    )
    client.force_login(g.compras)

    html = client.get(
        reverse("compras:facturas"), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}
    ).text

    estatus = {
        _texto(elemento(r, "[data-folio]")): [_texto(e) for e in elementos(r, "[data-estatus]")]
        for r in elementos(html, "[data-egreso-o-pago]")
    }
    assert estatus == {"88": ["Cancelado"], "89": [], "P41": ["Sin consultar"]}


def test_el_detalle_dice_si_el_sat_lista_al_emisor_en_el_69b_y_con_un_emisor_limpio_no(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.responder(_uuid(1), replace(VIGENTE, validacion_efos="100"))
    en_la_lista, limpia = _subir(
        admin, factura_por(1, "100.00", "16.00"), factura_por(2, "100.00", "16.00")
    )

    aviso = elementos(_detalle(client, g.compras, en_la_lista), "[data-69b]")

    assert [_texto(a) for a in aviso] == [
        "El SAT reporta al emisor en la lista del artículo 69-B del Código Fiscal (empresas que "
        "facturan operaciones simuladas): si ya se le dieron efectos fiscales a esta factura, hay "
        "30 días desde que se publicó para acreditar la operación o corregirse."
    ]
    detalle = _detalle(client, g.compras, limpia)
    assert _texto(elemento(detalle, "[data-dato=rfc]")) == "ROGM750312K45"
    assert not elementos(detalle, "[data-69b]")


def test_una_cancelada_no_ofrece_ligarla_y_una_vigente_si(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    base._pedido(g, rosales, demo)  # el pedido que se le propondría
    sat_en_memoria.responder(_uuid(2), CANCELADO)
    vigente, cancelada = _subir(
        admin, factura_por(1, "100.00", "16.00"), factura_por(2, "100.00", "16.00")
    )

    detalle = _detalle(client, g.compras, cancelada)

    assert not elementos(detalle, "[data-a-ligar]")
    assert _texto(elemento(detalle, "[data-cancelada]")) == (
        "Cancelada en el SAT: ya no se liga a un pedido."
    )
    # Control: la vigente sí se liga.
    detalle = _detalle(client, g.compras, vigente)
    assert len(elementos(detalle, "[data-propuesto]")) == 1
    assert elementos(detalle, "[data-a-ligar]")
    assert not elementos(detalle, "[data-cancelada]")


def test_revisar_estatus_desde_el_detalle_lo_consulta_al_momento_y_vuelve_a_la_factura(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    _, factura = _subir(admin, factura_por(1, "100.00", "16.00"), factura_por(2, "100.00", "16.00"))
    sat_en_memoria.responder(factura.uuid, CANCELADO)
    sat_en_memoria.expresiones.clear()
    url = reverse("compras:revisar_estatus_de_la_factura", args=[factura.pk])
    client.force_login(g.compras)

    respuesta = client.post(url, follow=True)

    assert respuesta.redirect_chain[-1][0] == (
        f"{reverse('compras:facturas')}?empresa={demo.pk}&pestana=por_ligar&factura={factura.pk}#detalle"
    )
    detalle = elemento(respuesta.text, "[data-detalle]")
    assert _texto(elemento(detalle, "[data-dato=estatus]")) == "Cancelado"
    assert [e.split("&")[0] for e in sat_en_memoria.expresiones] == [f"?id={factura.uuid}"]
    assert "Estatus de la factura A2 en el SAT: Cancelado." in _texto(
        elemento(respuesta.text, "[data-mensajes]")
    )


# La cadena de sustituciones de una factura (#776): «Revisar estatus» en el detalle la consulta
# entera, en los dos sentidos.


def _pedido_de_1566(g, proveedor, empresa):
    """El pedido del caso base: 10 bultos de cemento a 135.00, más 16 % de IVA: 1,566.00."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("10"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    (renglon,) = requisicion.renglones.all()
    return pedidos.crear(
        g.compras, g.obra, proveedor, empresa, [pedidos.Renglon(renglon, D("10"), D("135"))]
    )


def _cadena(g, admin, pedido, cuantas: int = 3) -> list[Comprobante]:
    """La cadena de facturas del caso base: A1 (1,740.00), ligada a `pedido`, y `cuantas` - 1 más
    de 1,566.00, cada una emitida un día después de la anterior y que la sustituye (A2 a A1, A3 a
    A2…), ligadas solas. Todas vigentes en el SAT al subirlas."""
    (a1,) = base._ligar(
        g, admin, pedido, factura_por(1, "1500.00", "240.00", fecha="2026-10-20T10:00:00")
    )
    cadena = [a1]
    for folio in range(2, cuantas + 1):
        (siguiente,) = _subir(
            admin,
            factura_por(
                folio,
                "1350.00",
                "216.00",
                fecha=f"2026-10-{20 + folio}T10:00:00",
                relaciona=(("04", cadena[-1].uuid),),
            ),
        )
        cadena.append(siguiente)
    assert [Comprobante.objects.get(pk=f.pk).situacion for f in cadena] == [
        SituacionDeLaFactura.LIGADA
    ] * cuantas
    return cadena


def _revisar(client, quien, factura):
    """Pulsa «Revisar estatus» en el detalle de `factura` y sigue a donde lleva."""
    client.force_login(quien)
    return client.post(
        reverse("compras:revisar_estatus_de_la_factura", args=[factura.pk]), follow=True
    )


def _consultadas(sat_en_memoria) -> list[str]:
    """Los UUID que recibió el SAT, en orden."""
    return [e.split("&")[0].removeprefix("?id=") for e in sat_en_memoria.expresiones]


def _mensajes(respuesta) -> list[tuple[str, str]]:
    """Cada mensaje de la pantalla, con su clase (success, warning, error)."""
    return [
        (re.search(r"mensaje--(\w+)", m)[1], _texto(m))
        for m in elementos(elemento(respuesta.text, "[data-mensajes]"), "[data-mensaje]")
    ]


def _cuadre(client, quien, pedido) -> str:
    """El bloque «Cuadre» del pedido, como lo ve `quien`."""
    return elemento(_pantalla(client, quien, "compras:pedido", pedido), "[data-cuadre]")


def _facturado(cuadre: str) -> str:
    return _texto(elemento(cuadre, "[data-cifra=facturado]"))


def _sobre_el_pedido(cuadre: str) -> list[str]:
    return [_texto(d) for d in elementos(cuadre, "[data-diferencia=facturado_sobre_pedido]")]


def test_revisar_estatus_de_una_factura_en_cadena_consulta_las_de_su_cadena_y_la_cancelada_deja_de_contar(  # noqa: E501
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, a3 = _cadena(g, admin, pedido)
    for cancelada in (a1, a2):  # en el SAT; la app las tiene vigentes
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    sat_en_memoria.expresiones.clear()
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$1,566.00"

    respuesta = _revisar(client, g.compras, a2)

    assert respuesta.redirect_chain[-1][0] == (
        f"{reverse('compras:facturas')}?empresa={demo.pk}&pestana=ligadas&factura={a2.pk}#detalle"
    )
    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid, a3.uuid]
    cuadre = _cuadre(client, contabilidad, pedido)
    assert _facturado(cuadre) == "$1,566.00"
    assert _sobre_el_pedido(cuadre) == []


def test_con_la_sustituida_vigente_en_el_sat_vuelve_a_contar_y_la_diferencia_es_cierta(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    _, a2, _ = _cadena(g, admin, pedido)
    sat_en_memoria.responder(a2.uuid, CANCELADO)  # A1 sigue vigente en el SAT

    _revisar(client, g.compras, a2)

    cuadre = _cuadre(client, contabilidad, pedido)
    assert _facturado(cuadre) == "$3,306.00"
    assert _sobre_el_pedido(cuadre) == ["Facturado mayor que el pedido por $1,740.00"]


def test_revisar_estatus_desde_un_extremo_de_la_cadena_la_consulta_hasta_el_otro(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, a3 = _cadena(g, admin, pedido)
    sat_en_memoria.expresiones.clear()

    _revisar(client, g.compras, a1)

    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid, a3.uuid]


def test_con_dos_facturas_canceladas_el_pedido_queda_sin_factura(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2 = _cadena(g, admin, pedido, cuantas=2)
    for cancelada in (a1, a2):
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$1,566.00"

    _revisar(client, g.compras, a2)

    cuadre = _cuadre(client, contabilidad, pedido)
    assert _facturado(cuadre) == "sin factura"
    assert _sobre_el_pedido(cuadre) == []


def test_revisar_estatus_sigue_la_cadena_hacia_adelante_desde_la_que_sustituye(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """A2 y A2' (folio 22) sustituyen a A1: A2' es de la cadena de A2 por A1."""
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2 = _cadena(g, admin, pedido, cuantas=2)
    (a2_bis,) = _subir(
        admin,
        factura_por(
            22, "1350.00", "216.00", fecha="2026-10-23T10:00:00", relaciona=(("04", a1.uuid),)
        ),
    )
    a2_bis.refresh_from_db()
    # A1 ya la sustituye A2, ligada: A2' no se liga sola (ADR 0035); se liga a mano.
    assert a2_bis.situacion == SituacionDeLaFactura.POR_LIGAR
    facturas.ligar(g.compras, a2_bis, pedido)
    for cancelada in (a1, a2_bis):
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    sat_en_memoria.expresiones.clear()
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$3,132.00"

    _revisar(client, g.compras, a2)

    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid, a2_bis.uuid]
    cuadre = _cuadre(client, contabilidad, pedido)
    assert _facturado(cuadre) == "$1,566.00"
    assert _sobre_el_pedido(cuadre) == []


def test_una_cadena_que_da_la_vuelta_consulta_cada_factura_una_vez(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    a1, a2 = _subir(
        admin,
        factura_por(
            1,
            "1500.00",
            "240.00",
            fecha="2026-10-20T10:00:00",
            relaciona=(("04", uuid_de_la_factura(2)),),
        ),
        factura_por(
            2,
            "1350.00",
            "216.00",
            fecha="2026-10-22T10:00:00",
            relaciona=(("04", uuid_de_la_factura(1)),),
        ),
    )
    sat_en_memoria.expresiones.clear()

    _revisar(client, g.compras, a1)

    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid]


def test_el_mensaje_nombra_las_otras_facturas_de_la_cadena_que_se_revisaron(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, _ = _cadena(g, admin, pedido)
    for cancelada in (a1, a2):
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)

    assert _mensajes(_revisar(client, g.compras, a2)) == [
        (
            "success",
            "Estatus de la factura A2 en el SAT: Cancelado. También se revisaron A1 y A3, de su "
            "cadena de sustituciones.",
        )
    ]
    assert _mensajes(_revisar(client, g.compras, a1)) == [
        (
            "success",
            "Estatus de la factura A1 en el SAT: Cancelado. También se revisaron A2 y A3, de su "
            "cadena de sustituciones.",
        )
    ]


def test_con_tres_o_mas_en_la_cadena_el_mensaje_las_nombra_en_lista(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    _, a2, _, _ = _cadena(g, admin, pedido, cuantas=4)

    assert _mensajes(_revisar(client, g.compras, a2)) == [
        (
            "success",
            "Estatus de la factura A2 en el SAT: Vigente. También se revisaron A1, A3 y A4, de su "
            "cadena de sustituciones.",
        )
    ]


def test_con_una_sola_otra_en_la_cadena_el_mensaje_la_nombra_en_singular(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2 = _cadena(g, admin, pedido, cuantas=2)
    sat_en_memoria.responder(a1.uuid, CANCELADO)

    assert _mensajes(_revisar(client, g.compras, a2)) == [
        (
            "success",
            "Estatus de la factura A2 en el SAT: Vigente. También se revisó A1, de su cadena de "
            "sustituciones.",
        )
    ]
    assert _mensajes(_revisar(client, g.compras, a1)) == [
        (
            "success",
            "Estatus de la factura A1 en el SAT: Cancelado. También se revisó A2, de su cadena de "
            "sustituciones.",
        )
    ]


def test_el_sat_recibe_la_cadena_por_fecha_de_emision_y_no_como_se_subio(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """A3, del 24 oct, se sube primero; después A2, del 22, y A1, del 20: el orden en que se
    guardaron es el contrario al de sus fechas."""
    a3, a2, a1 = _subir(
        admin,
        *(
            factura_por(folio, "100.00", "16.00", fecha=fecha, relaciona=relaciona)
            for folio, fecha, relaciona in (
                (3, "2026-10-24T10:00:00", (("04", uuid_de_la_factura(2)),)),
                (2, "2026-10-22T10:00:00", (("04", uuid_de_la_factura(1)),)),
                (1, "2026-10-20T10:00:00", ()),
            )
        ),
    )
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar(client, g.compras, a2)

    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid, a3.uuid]
    assert _mensajes(respuesta) == [
        (
            "success",
            "Estatus de la factura A2 en el SAT: Vigente. También se revisaron A1 y A3, de su "
            "cadena de sustituciones.",
        )
    ]


def test_si_el_sat_no_responde_por_una_de_la_cadena_el_mensaje_lo_dice_y_esa_queda_como_estaba(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, a3 = _cadena(g, admin, pedido)
    for cancelada in (a1, a2, a3):
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    sat_en_memoria.sin_respuesta.add(a3.uuid)

    respuesta = _revisar(client, g.compras, a2)

    # Como la respuesta parcial del pedido: un error, no un aviso.
    assert _mensajes(respuesta) == [
        (
            "error",
            "El SAT respondió por 2 de las 3 facturas de la cadena de A2: las demás siguen como "
            "estaban.",
        )
    ]
    # A3 se queda vigente; las que respondieron sí cambian (control).
    assert [Comprobante.objects.get(pk=f.pk).estatus for f in (a1, a2, a3)] == [
        "Cancelado",
        "Cancelado",
        "Vigente",
    ]


def test_si_el_sat_no_responde_por_ninguna_de_la_cadena_nada_cambia(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, a3 = _cadena(g, admin, pedido)
    for cancelada in (a1, a2):
        sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    sat_en_memoria.caido = True
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar(client, g.compras, a2)

    assert _mensajes(respuesta) == [
        (
            "error",
            "El SAT no respondió: el estatus de la factura A2 y de su cadena sigue como estaba "
            "(Vigente).",
        )
    ]
    assert len(sat_en_memoria.expresiones) == 3  # sí se preguntó por las tres
    assert [Comprobante.objects.get(pk=f.pk).estatus for f in (a1, a2, a3)] == ["Vigente"] * 3
    cuadre = _cuadre(client, contabilidad, pedido)
    assert _facturado(cuadre) == "$1,566.00"


def test_una_factura_sin_cadena_se_consulta_sola_con_el_mensaje_de_siempre(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    _cadena(g, admin, pedido)  # otra cadena, que no es la suya
    a5, _ = _subir(admin, factura_por(5, "100.00", "16.00"), factura_por(6, "200.00", "32.00"))
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar(client, g.compras, a5)

    assert _consultadas(sat_en_memoria) == [a5.uuid]
    assert _mensajes(respuesta) == [("success", "Estatus de la factura A5 en el SAT: Vigente.")]


def test_si_el_sat_no_responde_por_una_factura_sin_cadena_el_mensaje_no_habla_de_cadena(
    client, g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    _cadena(g, admin, pedido)  # otra cadena, que no es la suya
    sat_en_memoria.responder(_uuid(5), CANCELADO)
    (a5,) = _subir(admin, factura_por(5, "100.00", "16.00"))  # cancelada desde que se subió
    sat_en_memoria.caido = True
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar(client, g.compras, a5)

    assert _mensajes(respuesta) == [
        (
            "error",
            "El SAT no respondió: el estatus de la factura A5 sigue como estaba (Cancelado).",
        )
    ]
    assert _consultadas(sat_en_memoria) == [a5.uuid]  # sí se preguntó, y solo por ella


def test_la_cadena_la_revisa_quien_abre_la_bandeja_de_facturas_y_el_almacenista_no(
    client, g, admin, almacenista, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = _pedido_de_1566(g, rosales, demo)
    a1, a2, a3 = _cadena(g, admin, pedido)
    sat_en_memoria.expresiones.clear()

    client.force_login(almacenista)
    assert (
        client.post(reverse("compras:revisar_estatus_de_la_factura", args=[a2.pk])).status_code
        == 403
    )
    assert sat_en_memoria.expresiones == []

    _revisar(client, g.compras, a2)  # control
    assert _consultadas(sat_en_memoria) == [a1.uuid, a2.uuid, a3.uuid]


def test_revisar_estatus_desde_el_detalle_lo_pulsa_quien_abre_la_bandeja(
    client, g, admin, almacenista, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    (factura,) = _subir(admin, factura_por(1, "100.00", "16.00"))
    sat_en_memoria.expresiones.clear()
    url = reverse("compras:revisar_estatus_de_la_factura", args=[factura.pk])

    client.force_login(almacenista)
    assert client.post(url).status_code == 403
    assert sat_en_memoria.expresiones == []

    for quien in (g.compras, admin):  # control: liga, o sube facturas
        client.force_login(quien)
        assert client.post(url).status_code == 302
    assert len(sat_en_memoria.expresiones) == 2


# El bloque del cuadre, en el pedido y en sus pagos.

PANTALLAS = del_cuadre.PANTALLAS


@pytest.fixture
def pedido(g, admin, demo, rosales, archivos_en_memoria, sat_en_memoria):
    """Con tres facturas ligadas: A1 vigente (116.00), A2 cancelada (232.00) y A3 sin consultar
    (348.00), que se subió con el SAT caído."""
    pedido = base._pedido(g, rosales, demo)
    _, cancelada = base._ligar(
        g, admin, pedido, factura_por(1, "100.00", "16.00"), factura_por(2, "200.00", "32.00")
    )
    sat_en_memoria.responder(cancelada.uuid, CANCELADO)
    facturas.revisar_estatus([cancelada])
    sat_en_memoria.caido = True
    base._ligar(g, admin, pedido, factura_por(3, "300.00", "48.00"))
    sat_en_memoria.caido = False
    return pedido


def _pantalla(client, quien, nombre: str, pedido) -> str:
    client.force_login(quien)
    return client.get(reverse(nombre, args=[pedido.pk])).text


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_el_cuadre_dice_el_estatus_de_cada_factura_y_la_cancelada_sigue_marcada_fuera_de_la_suma(
    client, contabilidad, pedido, nombre
):
    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido), "[data-cuadre]")

    assert [_texto(f) for f in elementos(cuadre, "[data-factura]")] == [
        "A1 · 31 Oct 2026 · $116.00 · Vigente",
        "A2 · 31 Oct 2026 · $232.00 · Cancelado",
        "A3 · 31 Oct 2026 · $348.00 · Sin consultar",
    ]
    assert [_texto(f).split(" ·")[0] for f in elementos(cuadre, "[data-cancelada]")] == ["A2"]
    assert _facturado(cuadre) == "$464.00"
    assert elementos(cuadre, "[data-revisar-estatus]")


@pytest.mark.parametrize(
    ("nombre", "sin_costos"),
    [("compras:pedido", "almacenista"), ("compras:pagos_del_pedido", "auditor")],
)
def test_sin_ver_costos_las_facturas_dicen_su_estatus_pero_no_se_revisa(
    client, request, contabilidad, pedido, nombre, sin_costos
):
    html = _pantalla(client, request.getfixturevalue(sin_costos), nombre, pedido)

    del_pedido = elemento(html, "[data-facturas-del-pedido]")
    assert [_texto(f) for f in elementos(del_pedido, "[data-factura]")] == [
        "A1 · 31 Oct 2026 · Vigente",
        "A2 · 31 Oct 2026 · Cancelado",
        "A3 · 31 Oct 2026 · Sin consultar",
    ]
    assert [_texto(f).split(" ·")[0] for f in elementos(del_pedido, "[data-cancelada]")] == ["A2"]
    assert not elementos(html, "[data-revisar-estatus]")
    # Control: quien ve costos sí lo revisa desde el cuadre.
    cuadre = elemento(_pantalla(client, contabilidad, nombre, pedido), "[data-cuadre]")
    assert elementos(cuadre, "[data-revisar-estatus]")


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_revisar_estatus_desde_el_cuadre_consulta_sus_facturas_y_vuelve_a_la_pantalla(
    client, contabilidad, pedido, sat_en_memoria, nombre
):
    sat_en_memoria.responder(_uuid(1), CANCELADO)
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar_desde(client, contabilidad, pedido, nombre)

    assert respuesta.redirect_chain[-1][0] == reverse(nombre, args=[pedido.pk])
    cuadre = elemento(respuesta.text, "[data-cuadre]")
    assert [_texto(f).split(" · ")[-1] for f in elementos(cuadre, "[data-factura]")] == [
        "Cancelado",
        "Cancelado",
        "Vigente",
    ]
    assert len(sat_en_memoria.expresiones) == 3
    assert "El SAT respondió por los 3 comprobantes del pedido." in _texto(
        elemento(respuesta.text, "[data-mensajes]")
    )


def test_un_egreso_cancelado_sigue_en_el_cuadre_marcado_y_ya_no_resta(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "1500.00", "240.00"))  # 1,740.00
    facturas.subir(
        admin, [("NC88.xml", egreso_por(88, "200.00", "32.00", (("01", factura.uuid),)))]
    )
    sat_en_memoria.responder(uuid_del_egreso(88), CANCELADO)
    facturas.revisar_estatus_del_pedido(pedido)

    cuadre = elemento(_pantalla(client, contabilidad, "compras:pedido", pedido), "[data-cuadre]")

    assert [_texto(e) for e in elementos(cuadre, "[data-egreso]")] == [
        "88 · 4 Nov 2026 · \N{MINUS SIGN}$232.00 no resta: está cancelado · Cancelado"
    ]
    # Marcado él, no la factura vigente.
    assert [_texto(c).split(" ·")[0] for c in elementos(cuadre, "[data-cancelada]")] == ["88"]
    assert _facturado(cuadre) == "$1,740.00"


def test_revisar_estatus_desde_el_cuadre_lo_pulsa_quien_ve_el_cuadre(
    client, g, almacenista, auditor, contabilidad, pedido, sat_en_memoria
):
    sat_en_memoria.expresiones.clear()
    url = reverse("compras:revisar_estatus_del_pedido", args=[pedido.pk])

    for sin_costos in (almacenista, auditor):  # abren el pedido o sus pagos, sin ver costos
        client.force_login(sin_costos)
        assert client.post(url, {"volver": "pedido"}).status_code == 403
    assert sat_en_memoria.expresiones == []

    for con_costos in (contabilidad, g.compras):  # control
        client.force_login(con_costos)
        assert client.post(url, {"volver": "pedido"}).status_code == 302
    assert len(sat_en_memoria.expresiones) == 6


# «Revisar estatus en el SAT» del pedido consulta todo lo que su cuadre lee (#775), por el SAT
# simulado: la cadena de egresos de `test_cuadre`. A1, de 2,900.00, ligada; el 88 (116.00)
# acredita A1; el 90 (23.20) solo sustituye al 88; el 92 (116.00) solo sustituye al 90. Todo se
# sube con el SAT vigente.


def _revisar_desde(client, quien, pedido, nombre: str = "compras:pedido"):
    """Pulsa «Revisar estatus en el SAT» en el cuadre de la pantalla `nombre`, sin recargarla, y
    sigue a donde lleva."""
    client.force_login(quien)
    return client.post(
        reverse("compras:revisar_estatus_del_pedido", args=[pedido.pk]),
        {"volver": nombre.removeprefix("compras:")},
        follow=True,
    )


def _revisar_el_pedido(client, quien, pedido) -> tuple[str, str]:
    """Pulsa «Revisar estatus en el SAT» en el cuadre del pedido: el mensaje y el bloque."""
    respuesta = _revisar_desde(client, quien, pedido)
    return (
        _texto(elemento(respuesta.text, "[data-mensajes]")),
        elemento(respuesta.text, "[data-cuadre]"),
    )


def _por_que_no_restan(cuadre: str) -> list[tuple[str, str | None]]:
    """Cada egreso del bloque, con su folio y por qué no resta (None: resta)."""
    return [
        (
            _texto(e).split(" · ")[0],
            _texto(motivo[0]) if (motivo := elementos(e, "[data-no-resta]")) else None,
        )
        for e in elementos(cuadre, "[data-egreso]")
    ]


SUSTITUIDO = "no resta: lo sustituye otro egreso"
ESTA_CANCELADO = "no resta: está cancelado"


def test_revisar_el_pedido_consulta_el_egreso_que_solo_sustituye_a_otro(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1), base._el_90())
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$2,876.80"  # control
    sat_en_memoria.responder(uuid_del_egreso(90), CANCELADO)

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == "El SAT respondió por los 3 comprobantes del pedido."
    assert _por_que_no_restan(cuadre) == [("88", None), ("90", ESTA_CANCELADO)]
    assert _facturado(cuadre) == "$2,784.00"


def test_revisar_el_pedido_consulta_toda_la_cadena_de_egresos(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1), base._el_90(), base._el_92())
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$2,784.00"  # control
    sat_en_memoria.responder(uuid_del_egreso(92), CANCELADO)
    sat_en_memoria.expresiones.clear()

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == "El SAT respondió por los 4 comprobantes del pedido."
    # Cada uno una vez, por fecha de emisión: A1, del 31 oct; el 88 y el 90, del 4 nov; el 92,
    # del 8 nov.
    assert _consultadas(sat_en_memoria) == [
        a1.uuid,
        uuid_del_egreso(88),
        uuid_del_egreso(90),
        uuid_del_egreso(92),
    ]
    assert _por_que_no_restan(cuadre) == [("88", SUSTITUIDO), ("90", None), ("92", ESTA_CANCELADO)]
    assert _facturado(cuadre) == "$2,876.80"


def test_si_el_sat_no_responde_por_un_egreso_de_la_cadena_se_queda_como_estaba(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    base._subir(admin, base._el_88(a1), base._el_90())
    sat_en_memoria.responder(uuid_del_egreso(90), CANCELADO)
    sat_en_memoria.sin_respuesta.add(uuid_del_egreso(90).upper())

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == (
        "El SAT respondió por 2 de los 3 comprobantes del pedido: los demás siguen como estaban."
    )
    assert _por_que_no_restan(cuadre) == [("88", SUSTITUIDO), ("90", None)]
    assert _facturado(cuadre) == "$2,876.80"


def test_revisar_el_pedido_consulta_al_de_despues_en_la_cadena_que_acredita_otra_factura(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """El 93 (40.00 + 6.40 = 46.40) acredita A5, por ligar, y sustituye al 88: no sale en el
    bloque, pero de él depende que el 88 no reste."""
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    (a5,) = base._subir(admin, factura_por(5, "500.00", "80.00"))  # 580.00
    base._subir(
        admin,
        base._el_88(a1),
        egreso_por(
            93,
            "40.00",
            "6.40",
            (("01", a5.uuid), ("04", uuid_del_egreso(88))),
            fecha="2026-11-09T10:15:00",
        ),
    )
    cuadre = _cuadre(client, contabilidad, pedido)
    assert _por_que_no_restan(cuadre) == [("88", SUSTITUIDO)]  # sin el 93
    assert _facturado(cuadre) == "$2,900.00"
    sat_en_memoria.responder(uuid_del_egreso(93), CANCELADO)

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == "El SAT respondió por los 3 comprobantes del pedido."
    assert _por_que_no_restan(cuadre) == [("88", None)]
    assert _facturado(cuadre) == "$2,784.00"


def _con_a2_desligada(g, admin, demo, rosales):
    """El pedido con A1 ligada; A2 (2,300.00 + 368.00 = 2,668.00) la sustituye, se liga sola y
    compras la desliga: A1 vuelve a contar mientras A2 sigue por ligar (ADR 0035)."""
    pedido, a1 = base._con_a1(g, admin, demo, rosales)
    (a2,) = base._subir(admin, factura_por(2, "2300.00", "368.00", relaciona=(("04", a1.uuid),)))
    a2.refresh_from_db()
    assert a2.pedido_id == pedido.pk  # control: se ligó sola
    facturas.desligar(g.compras, a2, pedido)
    return pedido, a1, a2


@pytest.mark.parametrize("en_el_sat", [CANCELADO, VIGENTE])
def test_revisar_el_pedido_consulta_la_factura_que_sustituye_a_una_ligada_sin_estar_ligada(
    client,
    g,
    admin,
    contabilidad,
    demo,
    rosales,
    archivos_en_memoria,
    sat_en_memoria,
    en_el_sat,
):
    """De A2, por ligar, depende que se ligue en lugar de A1: el pedido la consulta también, y A1
    cuenta lo diga como lo diga el SAT de A2."""
    pedido, _, a2 = _con_a2_desligada(g, admin, demo, rosales)
    assert _facturado(_cuadre(client, contabilidad, pedido)) == "$2,900.00"
    sat_en_memoria.responder(a2.uuid, en_el_sat)

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == "El SAT respondió por los 2 comprobantes del pedido."
    a2.refresh_from_db()
    assert a2.cancelado == (en_el_sat is CANCELADO)
    assert _facturado(cuadre) == "$2,900.00"


def test_revisar_el_pedido_no_consulta_la_sustituta_que_la_app_ya_tiene_por_cancelada(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido, a1, a2 = _con_a2_desligada(g, admin, demo, rosales)
    sat_en_memoria.responder(a2.uuid, CANCELADO)
    client.force_login(g.compras)  # la revisa en la bandeja de facturas
    client.post(reverse("compras:revisar_estatus_de_la_factura", args=[a2.pk]), follow=True)
    sat_en_memoria.expresiones.clear()

    mensaje, cuadre = _revisar_el_pedido(client, contabilidad, pedido)

    assert mensaje == "El SAT respondió por el comprobante del pedido."
    assert [e.split("&")[0] for e in sat_en_memoria.expresiones] == [f"?id={a1.uuid}"]
    assert _facturado(cuadre) == "$2,900.00"


# «Revisar estatus en el SAT» del pedido, cuando se le desligó su factura con la pantalla abierta
# (N2, #857): no había nada que consultar, y no es un éxito.


@pytest.mark.parametrize("nombre", PANTALLAS)
def test_sin_comprobantes_revisar_estatus_avisa_que_no_hay_nada_que_revisar_y_no_consulta(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria, nombre
):
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "100.00", "16.00"))
    facturas.desligar(g.compras, factura, pedido)  # otra persona, desde su pantalla
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar_desde(client, contabilidad, pedido, nombre)

    assert _mensajes(respuesta) == [
        ("info", "El pedido ya no tiene comprobantes: no hay nada que revisar en el SAT.")
    ]
    assert "El SAT respondió" not in respuesta.text
    assert sat_en_memoria.expresiones == []
    assert respuesta.redirect_chain[-1][0] == reverse(nombre, args=[pedido.pk])


def test_con_un_comprobante_revisar_estatus_dice_que_el_sat_respondio_por_el(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    base._ligar(g, admin, pedido, factura_por(1, "100.00", "16.00"))
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar_desde(client, contabilidad, pedido)

    assert _mensajes(respuesta) == [("success", "El SAT respondió por el comprobante del pedido.")]
    assert len(sat_en_memoria.expresiones) == 1


def test_con_dos_comprobantes_revisar_estatus_dice_que_el_sat_respondio_por_los_2(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    base._ligar(
        g, admin, pedido, factura_por(1, "100.00", "16.00"), factura_por(2, "200.00", "32.00")
    )

    respuesta = _revisar_desde(client, contabilidad, pedido)

    assert _mensajes(respuesta) == [
        ("success", "El SAT respondió por los 2 comprobantes del pedido.")
    ]


def test_con_dos_comprobantes_y_una_sola_respuesta_revisar_estatus_lo_dice_como_error(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    pedido = base._pedido(g, rosales, demo)
    _, segunda = base._ligar(
        g, admin, pedido, factura_por(1, "100.00", "16.00"), factura_por(2, "200.00", "32.00")
    )
    sat_en_memoria.sin_respuesta.add(segunda.uuid.upper())

    respuesta = _revisar_desde(client, contabilidad, pedido)

    assert _mensajes(respuesta) == [
        (
            "error",
            "El SAT respondió por 1 de los 2 comprobantes del pedido: los demás siguen como "
            "estaban.",
        )
    ]


@pytest.mark.parametrize(
    ("folios", "mensaje"),
    [
        (
            (1,),
            "El SAT respondió por 0 de los 1 comprobantes del pedido: los demás siguen como "
            "estaban.",
        ),
        (
            (1, 2),
            "El SAT respondió por 0 de los 2 comprobantes del pedido: los demás siguen como "
            "estaban.",
        ),
    ],
    ids=["uno", "dos"],
)
def test_con_comprobantes_y_ninguna_respuesta_revisar_estatus_lo_dice_como_error(
    client,
    g,
    admin,
    contabilidad,
    demo,
    rosales,
    archivos_en_memoria,
    sat_en_memoria,
    folios,
    mensaje,
):
    """Cero respuestas no es cero comprobantes: el pedido sí tiene qué revisar y el SAT no
    contestó."""
    pedido = base._pedido(g, rosales, demo)
    base._ligar(g, admin, pedido, *(factura_por(f, f"{f}00.00", f"{f * 16}.00") for f in folios))
    sat_en_memoria.caido = True
    sat_en_memoria.expresiones.clear()

    respuesta = _revisar_desde(client, contabilidad, pedido)

    assert _mensajes(respuesta) == [("error", mensaje)]
    assert "ya no tiene comprobantes" not in respuesta.text
    assert len(sat_en_memoria.expresiones) == len(folios)  # sí se preguntó por cada uno


def _icono(respuesta) -> str:
    """El icono del único mensaje de la pantalla."""
    (mensaje,) = elementos(elemento(respuesta.text, "[data-mensajes]"), "[data-mensaje]")
    return re.search(r"<svg.*?</svg>", mensaje, re.S)[0]


def test_sin_comprobantes_el_aviso_no_lleva_el_icono_del_exito_ni_el_del_error(
    client, g, admin, contabilidad, demo, rosales, archivos_en_memoria, sat_en_memoria
):
    """«Como aviso neutro: ni éxito ni error» (#857): tampoco su icono es el de uno o el del otro.
    El mismo pedido pasa por los tres mensajes."""
    pedido = base._pedido(g, rosales, demo)
    (factura,) = base._ligar(g, admin, pedido, factura_por(1, "100.00", "16.00"))
    exito = _revisar_desde(client, contabilidad, pedido)
    sat_en_memoria.caido = True
    error = _revisar_desde(client, contabilidad, pedido)
    sat_en_memoria.caido = False
    facturas.desligar(g.compras, factura, pedido)

    neutro = _revisar_desde(client, contabilidad, pedido)

    assert [_mensajes(r)[0][0] for r in (exito, error, neutro)] == ["success", "error", "info"]
    assert _icono(neutro) != _icono(exito)
    assert _icono(neutro) != _icono(error)
