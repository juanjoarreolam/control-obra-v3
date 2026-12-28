"""Marcar en «Pedidos por facturar» una factura que sustituye (04) a una ligada a otro pedido: la
barra y el mensaje al ligar dicen cuál deja de contar, de qué pedido es y, si tiene algo pagado, que
se queda en ese pedido (ADR 0035, «Cómo quedaría»). También dicen de la que ya no contaba y tiene
pagos que se quedan en otro pedido: la que ya se desligó de él, y la que sigue ligada a él y el SAT
canceló o no encuentra. A quien no abre los pedidos de su obra no le nombran el pedido. Solo avisa:
se liga igual.

Los datos comunes están en `tests.pagos_por_factura`: F-501, de $3,000.00, ligada al PE-15 (Torre
Arce). F-502, de $3,200.00, la sustituye y queda por ligar, porque vale más. PE-11 (Bosque Sur), de
$8,000.00, con F-201 de $3,000.00 ligada: con F-502 le faltarían $1,800.00 por facturar.
"""

import datetime

import pytest
from django.urls import reverse

from cfdi.estatus import CANCELADO, NO_ENCONTRADO
from compras import cuadre, facturas
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import consultas_de, pedir_las_casillas, pestana_del_pedido
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir
from tests.pagos_por_factura import DatosComunes, en_el_sat, transferencia

pytestmark = pytest.mark.django_db

DIA = datetime.date(2026, 12, 9)
DEL_PE_15 = (
    "F-501, del PE-15, deja de contar: la sustituye F-502; lo pagado de F-501 se queda en el PE-15"
)
DE_OTRA_OBRA = (
    "F-501, de un pedido de otra obra, deja de contar: la sustituye F-502; lo pagado de F-501 se "
    "queda en ese pedido"
)
YA_DESLIGADA = (
    "F-501, por ligar, tiene pagos en el PE-15: la sustituye F-502 y lo pagado se queda en el PE-15"
)
YA_DESLIGADA_DE_OTRA_OBRA = (
    "F-501, por ligar, tiene pagos en un pedido de otra obra: la sustituye F-502 y lo pagado se "
    "queda en ese pedido"
)


@pytest.fixture
def c(archivos_en_memoria):
    """F-502 por ligar; Nora, de compras solo en Bosque Sur."""
    c = DatosComunes(archivos_en_memoria)
    f502 = c.otra_factura("502", "3200.00", dia=8, sustituye=c["F-501"])
    assert f502.situacion == SituacionDeLaFactura.POR_LIGAR
    c.nora = crear_usuario("nora")
    asignar(c.nora, "compras", c.bosque_sur)
    return c


def _pagar(c, *renglones) -> None:
    transferencia(c.rosa, *renglones, fecha=DIA)


def _avisos(client, c, quien, pedido: str, *marcadas: str) -> list[str]:
    """Lo que dice la barra que deja de contar, con `pedido` elegido y esas facturas marcadas."""
    respuesta = pedir_las_casillas(client, quien, c[pedido], [c[f].pk for f in marcadas])
    barra = elemento(respuesta.content.decode(), "[data-barra]")
    return [texto(d) for d in elementos(barra, "[data-deja-de-contar]")]


def _ligar(client, c, quien, pedido: str, *marcadas: str) -> list[tuple[str, str]]:
    """Marca esas facturas en la pestaña con `pedido` elegido, pulsa Ligar y da los mensajes."""
    client.force_login(quien)
    url = pestana_del_pedido(c[pedido], [("marcada", c[f].pk) for f in marcadas])
    envio = envio_al_abrir(client, url, boton="[data-ligar-marcadas]")
    destino = reverse("compras:ligar_facturas", args=[c[pedido].pk])
    respuesta = client.post(destino, envio, follow=True)
    return mensajes_con_su_nivel(respuesta.content.decode())


def _ligada_a(c, folio: str) -> str | None:
    pedido = Comprobante.objects.get(pk=c[folio].pk).pedido
    return pedido.folio if pedido else None


# La barra.


def test_la_barra_dice_cual_deja_de_contar_en_el_otro_pedido_y_donde_se_queda_lo_pagado(client, c):
    _pagar(c, (c["F-501"], "3000.00"))

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [DEL_PE_15]
    # Control: en su propio pedido lo dice como antes.
    assert _avisos(client, c, c.tomas, "PE-15", "F-502") == [
        "F-501 deja de contar: la sustituye F-502"
    ]


def test_la_pestana_abierta_con_ella_marcada_tambien_lo_dice(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    client.force_login(c.tomas)

    html = client.get(pestana_del_pedido(c["PE-11"], [("marcada", c["F-502"].pk)])).text

    avisos = elementos(elemento(html, "[data-barra]"), "[data-deja-de-contar]")
    assert [texto(a) for a in avisos] == [DEL_PE_15]


def test_sin_nada_pagado_no_dice_que_se_quede_lo_pagado(client, c):
    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [
        "F-501, del PE-15, deja de contar: la sustituye F-502"
    ]


def test_lo_que_un_pago_sin_factura_le_cubre_tambien_es_lo_pagado(client, c):
    """El pago es del PE-15 y no nombra ninguna factura: cubre F-501, su única factura."""
    _pagar(c, (c["PE-15"], "1000.00"))

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [DEL_PE_15]


def test_lo_pagado_se_dice_aunque_un_egreso_ya_la_haya_dejado_en_cero(client, c):
    """El egreso acredita F-501 completa: ya no cobra nada, y los $3,000.00 que la nombran siguen en
    el PE-15."""
    c.egreso(90, "3000.00", c["F-501"], dia=9)
    # Control: sin ningún pago, la que cobra cero no dice que se quede algo.
    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [
        "F-501, del PE-15, deja de contar: la sustituye F-502"
    ]
    _pagar(c, (c["F-501"], "3000.00"))

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [DEL_PE_15]


def test_a_quien_no_abre_los_pedidos_de_la_otra_obra_no_le_nombra_el_pedido(client, c):
    _pagar(c, (c["F-501"], "3000.00"))

    assert _avisos(client, c, c.nora, "PE-11", "F-502") == [DE_OTRA_OBRA]


def test_la_marcada_que_no_sustituye_a_nadie_no_avisa_y_junto_a_la_que_si_lo_dice_una_vez(
    client, c
):
    c.otra_factura("601", "580.00", dia=7)

    assert _avisos(client, c, c.tomas, "PE-11", "F-601") == []
    assert _avisos(client, c, c.tomas, "PE-11", "F-601", "F-502") == [  # control
        "F-501, del PE-15, deja de contar: la sustituye F-502"
    ]


def test_la_que_el_sat_ya_cancelo_en_su_pedido_sin_pagos_no_avisa(client, c):
    assert len(_avisos(client, c, c.tomas, "PE-11", "F-502")) == 1  # control
    en_el_sat(c["F-501"], CANCELADO)
    # Un pago sin factura del PE-15 no nombra a F-501.
    _pagar(c, (c["PE-15"], "1000.00"))

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == []


def test_la_vigente_y_pagada_que_ya_sustituye_otra_ligada_no_avisa(client, c):
    """F-505 sustituye a F-501 por lo mismo y se ligó sola al PE-15: F-501 ya no contaba, y lo
    pagado de ella ya cubre a F-505."""
    _pagar(c, (c["F-501"], "3000.00"))
    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [DEL_PE_15]  # control
    c.otra_factura("505", "3000.00", dia=6, sustituye=c["F-501"])
    assert (_ligada_a(c, "F-501"), _ligada_a(c, "F-505")) == ("PE-15", "PE-15")

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == []


def test_con_dos_de_dos_pedidos_dice_las_dos_en_las_mismas_consultas_que_con_una(client, c):
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])  # F-201, del PE-11
    pe12, una, dos = c["PE-12"], [c["F-502"].pk], [c["F-502"].pk, c["F-202"].pk]
    pedir_las_casillas(client, c.tomas, pe12, una)  # lo que la sesión lee una sola vez

    con_una = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, una))
    con_dos = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, dos))

    assert con_una == con_dos
    assert _avisos(client, c, c.tomas, "PE-12", "F-502", "F-202") == [
        "F-501, del PE-15, deja de contar: la sustituye F-502",
        "F-201, del PE-11, deja de contar: la sustituye F-202",
    ]


def test_con_una_del_propio_pedido_y_otra_de_otro_dice_las_dos(client, c):
    """F-202 sustituye a F-201, del PE-11, y F-502 a F-501, del PE-15: marcadas juntas para el
    PE-11, primero la suya."""
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])

    assert _avisos(client, c, c.tomas, "PE-11", "F-502", "F-202") == [
        "F-201 deja de contar: la sustituye F-202",
        "F-501, del PE-15, deja de contar: la sustituye F-502",
    ]


# La sustituida que ya se desligó con pagos: no contaba, y sus pagos se quedaron en su pedido.


def _desligar(c, folio: str, pedido: str) -> None:
    facturas.desligar(c.tomas, c[folio], c[pedido])
    c[folio].refresh_from_db()


def test_de_la_ya_desligada_con_pagos_dice_en_que_pedido_se_quedan(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [YA_DESLIGADA]
    assert _avisos(client, c, c.nora, "PE-11", "F-502") == [YA_DESLIGADA_DE_OTRA_OBRA]
    # Control: para el pedido donde están sus pagos no hay nada que avisar.
    assert _avisos(client, c, c.tomas, "PE-15", "F-502") == []


def test_la_ya_desligada_sin_pagos_no_avisa(client, c):
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    _pagar(c, (c["F-201"], "500.00"))
    _desligar(c, "F-201", "PE-11")
    _desligar(c, "F-501", "PE-15")

    assert _avisos(client, c, c.tomas, "PE-12", "F-502", "F-202") == [
        "F-201, por ligar, tiene pagos en el PE-11: la sustituye F-202 y lo pagado se queda en el "
        "PE-11"
    ]


def test_de_la_desligada_que_se_marco_no_es_de_pedido_dice_su_situacion(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")
    facturas.marcar(c.tomas, c["F-501"])

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [
        "F-501, marcada como «no es de pedido», tiene pagos en el PE-15: la sustituye F-502 y lo "
        "pagado se queda en el PE-15"
    ]


def test_de_la_ya_desligada_y_cancelada_en_el_sat_tambien_lo_dice(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")
    en_el_sat(c["F-501"], CANCELADO)

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [YA_DESLIGADA]


def test_con_dos_ya_desligadas_las_mismas_consultas_que_con_una(client, c):
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    _pagar(c, (c["F-501"], "3000.00"), (c["F-201"], "500.00"))
    _desligar(c, "F-501", "PE-15")
    _desligar(c, "F-201", "PE-11")
    pe12, una, dos = c["PE-12"], [c["F-502"].pk], [c["F-502"].pk, c["F-202"].pk]
    pedir_las_casillas(client, c.tomas, pe12, una)  # lo que la sesión lee una sola vez

    con_una = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, una))
    con_dos = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, dos))

    assert con_una == con_dos
    assert len(_avisos(client, c, c.tomas, "PE-12", "F-502", "F-202")) == 2  # control


def test_de_la_desligada_y_vuelta_a_ligar_a_otro_pedido_nombra_el_de_hoy(client, c):
    """F-201 pasó del PE-11 al PE-10 antes de que la sustituyera F-202."""
    _desligar(c, "F-201", "PE-11")
    facturas.ligar(c.tomas, c["F-201"], c["PE-10"])
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    assert (_ligada_a(c, "F-201"), _ligada_a(c, "F-202")) == ("PE-10", None)

    assert _avisos(client, c, c.tomas, "PE-12", "F-202") == [
        "F-201, del PE-10, deja de contar: la sustituye F-202"
    ]


# La sustituida que sigue ligada a su pedido y el SAT canceló o no encuentra: tampoco contaba, y sus
# pagos se quedan en ese pedido.

CANCELADA = (
    "F-501, cancelada en el SAT, tiene pagos en el PE-15: la sustituye F-502 y lo pagado se queda "
    "en el PE-15"
)


@pytest.mark.parametrize(
    ("estado", "esta"),
    [(CANCELADO, "cancelada en el SAT"), (NO_ENCONTRADO, "que el SAT no encuentra")],
    ids=["cancelada", "no_encontrada"],
)
def test_de_la_ligada_que_ya_no_cuenta_en_el_sat_con_pagos_dice_en_que_pedido_se_quedan(
    client, c, estado, esta
):
    _pagar(c, (c["F-501"], "3000.00"))
    en_el_sat(c["F-501"], estado)

    assert _avisos(client, c, c.tomas, "PE-11", "F-502") == [
        f"F-501, {esta}, tiene pagos en el PE-15: la sustituye F-502 y lo pagado se queda en el "
        "PE-15"
    ]
    assert _avisos(client, c, c.nora, "PE-11", "F-502") == [
        f"F-501, {esta}, tiene pagos en un pedido de otra obra: la sustituye F-502 y lo pagado se "
        "queda en ese pedido"
    ]
    # Control: para el pedido donde están sus pagos no hay nada que avisar.
    assert _avisos(client, c, c.tomas, "PE-15", "F-502") == []


def test_junto_a_una_que_deja_de_contar_cada_una_dice_lo_suyo(client, c):
    """F-201, del PE-11, sigue contando, con $500.00 pagados; F-501, del PE-15, ya no contaba."""
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    _pagar(c, (c["F-501"], "3000.00"), (c["F-201"], "500.00"))
    en_el_sat(c["F-501"], CANCELADO)

    assert _avisos(client, c, c.tomas, "PE-12", "F-502", "F-202") == [
        CANCELADA,
        "F-201, del PE-11, deja de contar: la sustituye F-202; lo pagado de F-201 se queda en el "
        "PE-11",
    ]


def test_con_dos_que_ya_no_cuentan_en_el_sat_las_mismas_consultas_que_con_una(client, c):
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])
    _pagar(c, (c["F-501"], "3000.00"), (c["F-201"], "500.00"))
    en_el_sat(c["F-501"], CANCELADO)
    en_el_sat(c["F-201"], NO_ENCONTRADO)
    pe12, una, dos = c["PE-12"], [c["F-502"].pk], [c["F-502"].pk, c["F-202"].pk]
    pedir_las_casillas(client, c.tomas, pe12, una)  # lo que la sesión lee una sola vez

    con_una = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, una))
    con_dos = consultas_de(lambda: pedir_las_casillas(client, c.tomas, pe12, dos))

    assert con_una == con_dos
    assert len(_avisos(client, c, c.tomas, "PE-12", "F-502", "F-202")) == 2  # control


# El mensaje al ligar. Solo avisa: la liga.


def test_el_mensaje_al_ligar_lo_dice_y_la_liga(client, c):
    _pagar(c, (c["F-501"], "3000.00"))

    assert _ligar(client, c, c.tomas, "PE-11", "F-502") == [
        (f"Ligaste 1 factura al PE-11: falta por facturar $1,800.00. {DEL_PE_15}", "success")
    ]
    assert _ligada_a(c, "F-502") == "PE-11"


def test_el_mensaje_no_le_nombra_el_pedido_a_quien_no_abre_los_de_la_otra_obra(client, c):
    _pagar(c, (c["F-501"], "3000.00"))

    assert _ligar(client, c, c.nora, "PE-11", "F-502") == [
        (f"Ligaste 1 factura al PE-11: falta por facturar $1,800.00. {DE_OTRA_OBRA}", "success")
    ]


def test_con_una_del_propio_pedido_y_otra_de_otro_el_mensaje_dice_solo_la_de_otro(client, c):
    c.otra_factura("202", "3100.00", dia=9, sustituye=c["F-201"])

    # $8,000.00 - ($3,100.00 + $3,200.00): F-201 ya no cuenta.
    assert _ligar(client, c, c.tomas, "PE-11", "F-502", "F-202") == [
        (
            "Ligaste 2 facturas al PE-11: falta por facturar $1,700.00. F-501, del PE-15, deja de "
            "contar: la sustituye F-502",
            "success",
        )
    ]


def test_el_mensaje_al_ligar_dice_la_ya_desligada_con_pagos_y_la_liga(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")

    assert _ligar(client, c, c.tomas, "PE-11", "F-502") == [
        (f"Ligaste 1 factura al PE-11: falta por facturar $1,800.00. {YA_DESLIGADA}", "success")
    ]
    assert _ligada_a(c, "F-502") == "PE-11"


def test_el_mensaje_al_ligar_dice_la_que_el_sat_cancelo_con_pagos_y_la_liga(client, c):
    _pagar(c, (c["F-501"], "3000.00"))
    en_el_sat(c["F-501"], CANCELADO)

    assert _ligar(client, c, c.tomas, "PE-11", "F-502") == [
        (f"Ligaste 1 factura al PE-11: falta por facturar $1,800.00. {CANCELADA}", "success")
    ]
    assert (_ligada_a(c, "F-502"), _ligada_a(c, "F-501")) == ("PE-11", "PE-15")


def test_ligada_al_pedido_de_la_que_sustituye_el_mensaje_no_agrega_nada(client, c):
    _pagar(c, (c["F-501"], "3000.00"))

    assert _ligar(client, c, c.tomas, "PE-15", "F-502") == [
        ("Ligaste 1 factura al PE-15: rebasa por $200.00", "success")
    ]
    assert _ligada_a(c, "F-502") == "PE-15"


# Cómo quedarían varios pedidos a la vez: cada supuesto dice solo lo suyo.


def test_cada_supuesto_dice_solo_las_que_sustituyen_sus_facturas_de_mas(c):
    otra = c.otra_factura("601", "580.00", dia=7)
    pe11, pe15 = c["PE-11"], c["PE-15"]
    a_pe11 = cuadre.Supuesto(pe11, mas=[c["F-502"]])
    a_pe15 = cuadre.Supuesto(pe15, mas=[c["F-502"]])
    sin_sustituta = cuadre.Supuesto(pe11, mas=[otra])

    quedarian = cuadre.como_quedarian([a_pe11, a_pe15, sin_sustituta])

    def dicen(supuesto) -> list[tuple[str, str, bool]]:
        return [
            (d.factura.folio_mostrado, d.sustituta.folio_mostrado, d.de_otro_pedido)
            for d in quedarian[supuesto].dejan_de_contar
        ]

    assert dicen(a_pe11) == [("F-501", "F-502", True)]
    assert dicen(a_pe15) == [("F-501", "F-502", False)]
    assert dicen(sin_sustituta) == []

    # Lo mismo si F-501 ya se desligó con pagos, que se quedaron en el PE-15.
    _pagar(c, (c["F-501"], "3000.00"))
    _desligar(c, "F-501", "PE-15")
    quedarian = cuadre.como_quedarian([a_pe11, a_pe15, sin_sustituta])

    assert dicen(a_pe11) == [("F-501", "F-502", True)]
    assert dicen(a_pe15) == []
    assert dicen(sin_sustituta) == []
