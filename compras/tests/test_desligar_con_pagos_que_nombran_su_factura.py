"""Una factura con pagos que la nombran se desliga y el pago se va con ella (spec #172, ticket
#179), salvo el de una que ya no cuenta, que se queda en su pedido: el aviso de desligar dice cuánto
de lo pagado la nombra y a dónde va; la bandeja dice de una factura por ligar que ya tiene pagos,
cuánto y dónde cuentan; ligada a otro pedido, sus pagos salen en los de ese pedido; y cancelar un
pedido deja sus facturas por ligar con sus pagos, y sus pagos sin factura a favor del pedido. Con
los datos comunes de los casos (`tests.pagos_por_factura`)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cfdi.estatus import NO_ENCONTRADO
from compras import facturas, pedidos
from compras.models import SituacionDeLaFactura
from compras.tests.ligar_en_facturas import pestana_del_pedido
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto
from tests.pagos_por_factura import DatosComunes, en_el_sat, saldos_de, transferencia

pytestmark = pytest.mark.django_db

DIA_DE_PAGO = datetime.date(2026, 12, 9)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


def _pagar(c, *renglones, referencia="TR-5"):
    return transferencia(c.rosa, *renglones, fecha=DIA_DE_PAGO, referencia=referencia)


def _aviso(client, c, pedido, factura) -> str:
    """El aviso de desligar `factura` en «Pedidos por facturar», con `pedido` elegido, que
    abre Tomás (liga en las dos obras)."""
    client.force_login(c.tomas)
    respuesta = client.get(pestana_del_pedido(pedido))
    assert respuesta.status_code == 200
    return elemento(
        elemento(respuesta.text, f"[data-desligar={factura.pk}]"), "[data-aviso-de-desligar]"
    )


def _documentos(aviso: str) -> dict[str, str]:
    """Cómo queda cada documento en el aviso: «F-102» → «sin pago.»."""
    return dict(texto(li).split(": ", 1) for li in elementos(aviso, "[data-documento]"))


# Criterio 1: el aviso de desligar dice cuánto de lo pagado nombra a esa factura.


@pytest.mark.parametrize(("monto", "dice"), [("4000.00", "$4,000.00"), ("1500.00", "$1,500.00")])
def test_el_aviso_de_desligar_f102_dice_lo_pagado_que_la_nombra_y_que_se_va_con_ella(
    client, c, monto, dice
):
    _pagar(c, (c["F-102"], monto))

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert texto(elemento(aviso, "[data-se-va]")) == (
        f"Lo pagado que nombra a F-102, {dice}, se va con ella: mientras esté por ligar, no "
        "cuenta en ninguna obra."
    )


def test_lo_pagado_que_se_va_con_f102_no_queda_en_las_demas_del_aviso(client, c):
    """Lo que nombra a F-102 se va con ella: no cae a la bolsa de PE-10 ni paga F-101."""
    _pagar(c, (c["F-102"], "4000.00"))

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert _documentos(aviso) == {
        "F-101": "sin pago.",
        "Lo pedido aún sin factura ($14,000.00)": "sin pago.",
    }
    assert texto(elemento(aviso, "[data-a-favor]")) == "Saldo a favor: $0.00."


def test_el_aviso_de_desligar_f101_sin_pagos_que_la_nombren_no_lo_dice(client, c):
    _pagar(c, (c["PE-10"], "2000.00"))

    aviso = _aviso(client, c, c["PE-10"], c["F-101"])

    assert not elementos(aviso, "[data-se-va]")
    assert "se va con ella" not in aviso
    # Control: el aviso sí cuenta el pago sin factura, que pasa a F-102.
    assert _documentos(aviso)["F-102"] == "pagada en parte por $2,000.00 (hoy, sin pago)."


def test_en_la_misma_pantalla_solo_el_aviso_de_la_que_nombra_el_pago_lo_dice(client, c):
    _pagar(c, (c["PE-10"], "2000.00"), (c["F-102"], "1500.00"))

    assert not elementos(_aviso(client, c, c["PE-10"], c["F-101"]), "[data-se-va]")
    assert "$1,500.00, se va con ella" in texto(_aviso(client, c, c["PE-10"], c["F-102"]))


@pytest.mark.parametrize("como", ["cancelada", "sustituida"])
def test_el_aviso_de_desligar_una_que_ya_no_se_liga_dice_que_su_pago_se_queda_en_el_pedido(
    client, c, como
):
    _pagar(c, (c["F-102"], "4000.00"), (c["F-101"], "1500.00"))
    _ya_no_se_liga(c, "F-102", como)

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert texto(elemento(aviso, "[data-se-queda]")) == (
        "Lo pagado que nombra a F-102, $4,000.00, se queda en el pedido PE-10: F-102 ya no se liga."
    )
    assert not elementos(aviso, "[data-se-va]")
    # Control: el de F-101, que sí se vuelve a ligar, dice lo de siempre.
    de_f101 = _aviso(client, c, c["PE-10"], c["F-101"])
    assert texto(elemento(de_f101, "[data-se-va]")) == (
        "Lo pagado que nombra a F-101, $1,500.00, se va con ella: mientras esté por ligar, no "
        "cuenta en ninguna obra."
    )
    assert not elementos(de_f101, "[data-se-queda]")


def test_el_aviso_de_desligar_f102_cuya_sustituta_sigue_por_ligar_dice_que_su_pago_se_queda(
    client, c
):
    """F-103, de $9,000.00, sustituye a F-102 y sigue por ligar. Ligada, F-102 cuenta; por ligar, ya
    no: al desligarla su pago se queda en PE-10 y paga F-101, y así lo dice el aviso."""
    _pagar(c, (c["F-102"], "4000.00"))
    f103 = c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"])
    assert f103.situacion == SituacionDeLaFactura.POR_LIGAR
    assert saldos_de(c["PE-10"])["F-102"] == D("0.00")  # control: ligada, cuenta con su pago

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert texto(elemento(aviso, "[data-se-queda]")) == (
        "Lo pagado que nombra a F-102, $4,000.00, se queda en el pedido PE-10: F-102 ya no se liga."
    )
    assert not elementos(aviso, "[data-se-va]")
    assert _documentos(aviso) == {
        "F-101": "pagada en parte por $4,000.00 (hoy, sin pago).",
        "Lo pedido aún sin factura ($14,000.00)": "sin pago.",
    }
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("2000.00"),
        "por facturar": D("14000.00"),
        "a favor": D("0.00"),
    }


def test_si_el_sat_cancela_la_que_sustituye_a_f102_su_pago_se_va_con_ella(client, c):
    """F-103, cancelada, no sustituye a nadie: F-102 se vuelve a ligar, y se lleva su pago."""
    _pagar(c, (c["F-102"], "4000.00"))
    en_el_sat(c.otra_factura("103", "9000.00", dia=6, sustituye=c["F-102"]))

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert "$4,000.00, se va con ella" in texto(elemento(aviso, "[data-se-va]"))
    assert not elementos(aviso, "[data-se-queda]")
    assert _documentos(aviso)["F-101"] == "sin pago."
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    assert saldos_de(c["PE-10"])["F-101"] == D("6000.00")


def test_el_aviso_de_desligar_una_que_el_sat_no_encuentra_dice_que_su_pago_se_queda(client, c):
    """No cuenta ni se liga, pero solo hasta que el SAT la reconozca: el aviso no dice que ya no se
    liga."""
    _pagar(c, (c["F-102"], "4000.00"), (c["F-101"], "1500.00"))
    en_el_sat(c["F-102"], NO_ENCONTRADO)

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert texto(elemento(aviso, "[data-se-queda]")) == (
        "Lo pagado que nombra a F-102, $4,000.00, se queda en el pedido PE-10: F-102 no se liga "
        "hasta que el SAT la reconozca."
    )
    assert not elementos(aviso, "[data-se-va]")
    # Control: el de F-101, que el SAT sí encuentra, se va con ella.
    de_f101 = _aviso(client, c, c["PE-10"], c["F-101"])
    assert "$1,500.00, se va con ella" in texto(elemento(de_f101, "[data-se-va]"))
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    assert saldos_de(c["PE-10"])["F-101"] == D("500.00")


def test_los_4000_de_f102_cancelada_siguen_en_las_demas_de_su_aviso_y_asi_quedan(client, c):
    """El pago que se queda sigue cubriendo a F-101, y lo de $17,000.00 sin factura que no le cabe a
    PE-10 sigue a favor: el aviso no quita los $4,000.00, y desligarla deja lo que dijo."""
    _pagar(c, (c["F-102"], "4000.00"), (c["PE-10"], "17000.00"))
    en_el_sat(c["F-102"])

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert _documentos(aviso) == {
        "F-101": "pagada.",
        "Lo pedido aún sin factura ($14,000.00)": "pagado.",
    }
    assert texto(elemento(aviso, "[data-a-favor]")) == "Saldo a favor: $1,000.00."
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    assert saldos_de(c["PE-10"]) == {
        "F-101": D("0.00"),
        "por facturar": D("0.00"),
        "a favor": D("1000.00"),
    }


def test_el_aviso_de_desligar_una_cancelada_sin_pagos_que_la_nombren_no_dice_que_se_queden(
    client, c
):
    _pagar(c, (c["PE-10"], "2000.00"))
    en_el_sat(c["F-102"])

    aviso = _aviso(client, c, c["PE-10"], c["F-102"])

    assert not elementos(aviso, "[data-se-queda]")
    assert not elementos(aviso, "[data-se-va]")
    # Control: el aviso sí cuenta el pago sin factura.
    assert _documentos(aviso)["F-101"] == "pagada en parte por $2,000.00."


# Criterio 2: la bandeja dice de una factura por ligar que ya tiene pagos.


def _ya_no_se_liga(c, folio: str, como: str) -> None:
    """La factura `folio` deja de poder ligarse: el SAT la cancela, o F-102B la sustituye."""
    if como == "cancelada":
        en_el_sat(c[folio])
    else:
        c.otra_factura("102B", "4060.00", dia=8, sustituye=c[folio])


def _por_ligar(client, quien, c, *, pestana="por_ligar", **mas) -> str:
    """La bandeja de Encinal en su pestaña de por ligar, o en otra."""
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"), {"empresa": c.encinal.pk, "pestana": pestana, **mas}
    )
    assert respuesta.status_code == 200
    return respuesta.text


def _de_la_lista(html: str, folio: str) -> str:
    (suya,) = [
        f
        for f in elementos(elemento(html, "[data-lista]"), "[data-factura]")
        if texto(elemento(f, "[data-folio]")) == folio
    ]
    return suya


@pytest.fixture
def f102_desligada(c):
    """F-102, con un pago de $4,000.00 que la nombra, desligada por Tomás; y F-103, otra
    factura por ligar, sin pagos."""
    _pagar(c, (c["F-102"], "4000.00"))
    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    return c.otra_factura("103", "1160.00", dia=7)


def test_la_bandeja_dice_que_f102_desligada_ya_tiene_4000_pagados(client, c, f102_desligada):
    html = _por_ligar(client, c.tomas, c)

    assert texto(elemento(_de_la_lista(html, "F-102"), "[data-con-pagos]")) == (
        "Con pagos de $4,000.00"
    )
    # Control: F-103, por ligar y sin pagos, sale en la lista y no lo dice.
    assert not elementos(_de_la_lista(html, "F-103"), "[data-con-pagos]")


def test_el_detalle_de_f102_dice_sus_pagos_y_el_de_f103_no(client, c, f102_desligada):
    detalle = elemento(_por_ligar(client, c.tomas, c, factura=c["F-102"].pk), "[data-detalle]")
    assert texto(elemento(detalle, "[data-con-pagos]")) == (
        "Con pagos de $4,000.00: al ligarla, se van con ella a su pedido."
    )

    detalle = elemento(_por_ligar(client, c.tomas, c, factura=f102_desligada.pk), "[data-detalle]")
    assert "F-103" in texto(
        elemento(detalle, "#factura-elegida")
    )  # control: es el detalle de F-103
    assert not elementos(detalle, "[data-con-pagos]")


@pytest.mark.parametrize("como", ["cancelada", "sustituida"])
def test_el_detalle_de_f102_que_ya_no_se_liga_dice_que_sus_pagos_cuentan_en_pe10(
    client, c, f102_desligada, como
):
    _ya_no_se_liga(c, "F-102", como)

    html = _por_ligar(client, c.tomas, c, factura=c["F-102"].pk)

    detalle = elemento(html, "[data-detalle]")
    # Control: es la que ya no se liga, y lo dice.
    assert "ya no se liga a un pedido" in texto(elemento(detalle, f"[data-{como}]"))
    assert texto(elemento(detalle, "[data-con-pagos]")) == (
        "Con pagos de $4,000.00: cuentan en el pedido PE-10, como pago sin factura."
    )
    assert "al ligarla" not in texto(detalle)
    assert texto(elemento(_de_la_lista(html, "F-102"), "[data-con-pagos]")) == (
        "Con pagos de $4,000.00"
    )


def test_a_quien_no_abre_los_pedidos_de_torre_arce_el_detalle_de_f102_no_le_nombra_el_pedido(
    client, c, f102_desligada
):
    """Nora liga solo en Bosque Sur: ve F-102, del proveedor de PE-11, pero no los pedidos de
    Torre Arce, como PE-10."""
    nora = crear_usuario("nora")
    asignar(nora, "compras", c.bosque_sur)
    en_el_sat(c["F-102"])

    html = _por_ligar(client, nora, c, factura=c["F-102"].pk)

    detalle = elemento(html, "[data-detalle]")
    assert "F-102" in texto(elemento(detalle, "#factura-elegida"))  # control: es su detalle
    assert texto(elemento(detalle, "[data-con-pagos]")) == (
        "Con pagos de $4,000.00: cuentan en un pedido de otra obra, como pago sin factura."
    )
    assert "PE-10" not in html
    assert "Torre Arce" not in html


def test_marcada_no_es_de_pedido_y_cancelada_f102_dice_que_sus_pagos_cuentan_en_pe10(
    client, c, f102_desligada
):
    facturas.marcar(c.tomas, c["F-102"])
    en_el_sat(c["F-102"])

    html = _por_ligar(client, c.tomas, c, pestana="no_son_de_pedido", factura=c["F-102"].pk)

    assert texto(elemento(elemento(html, "[data-detalle]"), "[data-con-pagos]")) == (
        "Con pagos de $4,000.00: cuentan en el pedido PE-10, como pago sin factura."
    )


def test_marcada_no_es_de_pedido_f102_sigue_diciendo_que_tiene_pagos(client, c, f102_desligada):
    facturas.marcar(c.tomas, c["F-102"])
    facturas.marcar(c.tomas, f102_desligada)

    html = _por_ligar(client, c.tomas, c, pestana="no_son_de_pedido", factura=c["F-102"].pk)

    assert texto(elemento(_de_la_lista(html, "F-102"), "[data-con-pagos]")) == (
        "Con pagos de $4,000.00"
    )
    assert texto(elemento(elemento(html, "[data-detalle]"), "[data-con-pagos]")) == (
        "Con pagos de $4,000.00: no cuentan en ningún pedido."
    )
    # Control: F-103, marcada igual y sin pagos, no lo dice.
    assert not elementos(_de_la_lista(html, "F-103"), "[data-con-pagos]")


def test_ligada_f102_no_dice_en_la_bandeja_que_sus_pagos_se_van_al_ligarla(client, c):
    _pagar(c, (c["F-102"], "4000.00"))

    html = _por_ligar(client, c.tomas, c, pestana="ligadas", factura=c["F-102"].pk)

    assert "$4,060.00" in texto(_de_la_lista(html, "F-102"))  # control: sale en la lista
    assert not elementos(_de_la_lista(html, "F-102"), "[data-con-pagos]")
    detalle = elemento(html, "[data-detalle]")
    assert "PE-10" in texto(elemento(detalle, "[data-ligada]"))  # control: es su detalle
    assert not elementos(detalle, "[data-con-pagos]")


def test_entre_las_por_ligar_del_pedido_elegido_f102_dice_sus_pagos(client, c, f102_desligada):
    client.force_login(c.tomas)
    html = client.get(pestana_del_pedido(c["PE-11"])).text

    f102 = elemento(html, f"[data-candidata={c['F-102'].pk}]")
    assert texto(elemento(f102, "[data-con-pagos]")) == "con pagos de $4,000.00"
    f103 = elemento(html, f"[data-candidata={f102_desligada.pk}]")
    assert not elementos(f103, "[data-con-pagos]")


# Criterio 3: el pago aparece en el pedido donde se vuelve a ligar.


def _pagos_del_pedido(client, c, pedido) -> list[str]:
    """Cada pago registrado de la página de pagos de `pedido`, que abre Rosa, en texto."""
    client.force_login(c.rosa)
    respuesta = client.get(reverse("compras:pagos_del_pedido", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return [texto(fila) for fila in elementos(respuesta.text, "[data-pago]")]


def test_tomas_liga_f102_a_pe11_y_su_pago_sale_en_los_de_pe11_y_ya_no_en_los_de_pe10(client, c):
    _pagar(c, (c["F-102"], "4000.00"))
    # Control: antes de desligarla, el pago sale en los de PE-10.
    (en_pe10,) = _pagos_del_pedido(client, c, c["PE-10"])
    assert "F-102" in en_pe10 and "$4,000.00" in en_pe10

    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])
    facturas.ligar(c.tomas, c["F-102"], c["PE-11"])

    (en_pe11,) = _pagos_del_pedido(client, c, c["PE-11"])
    assert "TR-5" in en_pe11 and "F-102" in en_pe11 and "$4,000.00" in en_pe11
    assert _pagos_del_pedido(client, c, c["PE-10"]) == []


def test_mientras_f102_esta_por_ligar_su_pago_no_sale_en_ningun_pedido(client, c):
    _pagar(c, (c["F-102"], "4000.00"))
    _pagar(c, (c["PE-11"], "500.00"), referencia="TR-6")  # control: PE-11 sí lista los suyos

    facturas.desligar(c.tomas, c["F-102"], c["PE-10"])

    assert _pagos_del_pedido(client, c, c["PE-10"]) == []
    (en_pe11,) = _pagos_del_pedido(client, c, c["PE-11"])
    assert "TR-6" in en_pe11 and "F-102" not in en_pe11


# Criterio 4: cancelar un pedido no pierde pagos.


def test_cancelar_pe11_deja_f201_por_ligar_con_3000_pagados_y_1000_a_favor(client, c):
    _pagar(c, (c["F-201"], "3000.00"), (c["PE-11"], "1000.00"))

    pedidos.cancelar(c.g_bosque.compras, c["PE-11"], "Ya no se ocupa")

    html = _por_ligar(client, c.tomas, c)
    assert texto(elemento(_de_la_lista(html, "F-201"), "[data-con-pagos]")) == (
        "Con pagos de $3,000.00"
    )
    client.force_login(c.rosa)
    pagina = client.get(reverse("compras:pagos_del_pedido", args=[c["PE-11"].pk])).text
    cuenta = texto(elemento(pagina, "[data-cuenta-del-pedido]"))
    assert "Pagado $1,000.00" in cuenta
    assert "Saldo a favor $1,000.00" in cuenta
    (pago,) = [texto(f) for f in elementos(pagina, "[data-pago]")]
    assert "$1,000.00" in pago and "F-201" not in pago
