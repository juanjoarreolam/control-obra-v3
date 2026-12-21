"""El pago a un proveedor es una transferencia con renglones (spec #172, ticket #173): cada
renglón nombra una factura o un pedido, nunca los dos ni ninguno, y la página de pagos del pedido
sigue registrando como antes, ahora como una transferencia de un renglón sin factura de ese pedido.

Con los datos comunes de la spec (`tests.pagos_por_factura`). PE-10 lleva los dos pagos de los
casos: $5,000.00 del 6 Dic 2026, «TR-1», con el folio de factura «F-101», y $2,500.00 del 8 Dic,
«TR-2», sin folio. Con ellos, PE-10 queda en $12,440.00 por pagar (F-101 pagada, F-102 con
$2,500.00 y $9,940.00 por facturar).
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from compras import pagos, por_pagar
from compras.models import RenglonDeTransferencia, Transferencia
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db

DIC_6, DIC_8 = datetime.date(2026, 12, 6), datetime.date(2026, 12, 8)


@pytest.fixture
def c(archivos_en_memoria):
    return DatosComunes(archivos_en_memoria)


@pytest.fixture
def con_los_dos_pagos(c):
    """Los dos pagos de PE-10, registrados por Rosa desde la operación de siempre."""
    pe10 = c["PE-10"]
    pagos.registrar(
        c.rosa, pe10, fecha=DIC_6, monto=D("5000.00"), referencia="TR-1", folio_de_factura="F-101"
    )
    pagos.registrar(c.rosa, pe10, fecha=DIC_8, monto=D("2500.00"), referencia="TR-2")
    return c


def _de_pe10(c) -> list[tuple]:
    """Cada transferencia con un renglón de PE-10: su empresa, su proveedor, su referencia, su
    monto y sus renglones (factura, pedido, monto)."""
    return [
        (
            t.empresa,
            t.proveedor,
            t.referencia,
            t.monto,
            [(r.factura, r.pedido, r.monto) for r in t.renglones.all()],
        )
        for t in Transferencia.objects.filter(renglones__pedido=c["PE-10"]).order_by("pk")
    ]


# ───── Un renglón nombra una factura o un pedido, nunca los dos ni ninguno ─────


def _renglon(c, *, factura=None, pedido=None) -> RenglonDeTransferencia:
    t = Transferencia.objects.create(
        empresa=c.encinal,
        proveedor=c.bajio,
        fecha=DIC_6,
        monto=D("100.00"),
        referencia="TR-9",
        registrado_por=c.rosa,
    )
    return RenglonDeTransferencia.objects.create(
        transferencia=t, factura=factura, pedido=pedido, monto=D("100.00")
    )


def test_un_renglon_con_la_factura_y_el_pedido_lo_rechaza_la_base(c):
    with (
        pytest.raises(IntegrityError, match="renglon_de_transferencia_de_una_factura_o_de"),
        transaction.atomic(),
    ):
        _renglon(c, factura=c["F-101"], pedido=c["PE-10"])

    assert not RenglonDeTransferencia.objects.exists()


def test_un_renglon_sin_factura_ni_pedido_lo_rechaza_la_base(c):
    with (
        pytest.raises(IntegrityError, match="renglon_de_transferencia_de_una_factura_o_de"),
        transaction.atomic(),
    ):
        _renglon(c)

    assert not RenglonDeTransferencia.objects.exists()


def test_un_renglon_con_solo_la_factura_o_solo_el_pedido_se_guarda(c):
    de_factura = _renglon(c, factura=c["F-101"])
    de_pedido = _renglon(c, pedido=c["PE-10"])

    assert [(r.factura, r.pedido) for r in RenglonDeTransferencia.objects.order_by("pk")] == [
        (c["F-101"], None),
        (None, c["PE-10"]),
    ]
    assert c["F-101"].pagos.get() == de_factura
    assert c["PE-10"].pagos_sin_factura.get() == de_pedido


# ───── Registrar desde la página del pedido sigue igual, guardado en la forma nueva ─────


def _pagar_desde_la_pagina(client, quien, pedido, monto: str):
    url = reverse("compras:pagos_del_pedido", args=[pedido.pk])
    client.force_login(quien)
    datos = {"fecha": "2026-12-10", "monto": monto, "referencia": "TR-3"}
    return client.post(url, envio_al_abrir(client, url) | {k: [v] for k, v in datos.items()})


def test_los_dos_pagos_quedan_como_transferencias_de_un_renglon_sin_factura(con_los_dos_pagos):
    c = con_los_dos_pagos

    assert _de_pe10(c) == [
        (c.encinal, c.bajio, "TR-1", D("5000.00"), [(None, c["PE-10"], D("5000.00"))]),
        (c.encinal, c.bajio, "TR-2", D("2500.00"), [(None, c["PE-10"], D("2500.00"))]),
    ]
    assert pagos.saldo_por_pagar(c["PE-10"]) == D("12440.00")


def test_rosa_paga_los_12_440_de_pe10_desde_su_pagina(client, con_los_dos_pagos):
    c = con_los_dos_pagos

    respuesta = _pagar_desde_la_pagina(client, c.rosa, c["PE-10"], "12440.00")

    assert respuesta.status_code == 302
    (tercera,) = _de_pe10(c)[2:]
    assert tercera == (
        c.encinal,
        c.bajio,
        "TR-3",
        D("12440.00"),
        [(None, c["PE-10"], D("12440.00"))],
    )
    assert pagos.saldo_por_pagar(c["PE-10"]) == D("0.00")


def test_rosa_no_paga_12_440_01_a_pe10_y_no_queda_nada(client, con_los_dos_pagos):
    c = con_los_dos_pagos

    respuesta = _pagar_desde_la_pagina(client, c.rosa, c["PE-10"], "12440.01")

    assert respuesta.status_code == 200
    assert "El pago rebasa el saldo por pagar del pedido PE-10: $12,440.00." in texto(
        elemento(respuesta.text, "[data-registrar-pago]")
    )
    assert [t[2] for t in _de_pe10(c)] == ["TR-1", "TR-2"]
    assert Transferencia.objects.count() == 2
    assert RenglonDeTransferencia.objects.count() == 2


# ───── El folio de factura capturado se conserva y se muestra ─────


def test_en_los_pagos_de_pe10_tr1_dice_f101_y_tr2_no_dice_folio(client, con_los_dos_pagos):
    c = con_los_dos_pagos
    client.force_login(c.rosa)

    html = client.get(reverse("compras:pagos_del_pedido", args=[c["PE-10"].pk])).text

    filas = {
        texto(elemento(fila, "[data-etiqueta=Referencia]")): texto(
            elemento(fila, "[data-etiqueta=Factura]")
        )
        for fila in elementos(html, "[data-pago]")
    }
    assert filas == {"TR-1": "F-101", "TR-2": ""}


# ───── Lo que se lee de lo pagado ─────


def test_lo_pagado_de_pe10_es_lo_de_sus_pagos_sin_factura(con_los_dos_pagos):
    """Las lecturas de lo pagado (`pagos.pagado`, `pagos.de`, `por_pagar`) leen los renglones
    sin factura del pedido. Un pago a PE-11 (de Bosque Sur) no entra en las cifras de PE-10."""
    c = con_los_dos_pagos
    transferencia(c.rosa, (c["PE-11"], "1000.00"), fecha=DIC_8, referencia="TR-4")

    assert pagos.pagado(c["PE-10"]) == D("7500.00")
    assert [(p.transferencia.referencia, p.monto) for p in pagos.de(c["PE-10"])] == [
        ("TR-1", D("5000.00")),
        ("TR-2", D("2500.00")),
    ]
    lectura = por_pagar.de(c["PE-10"])
    assert [(d.factura, d.saldo) for d in lectura.documentos] == [
        (c["F-101"], D("0.00")),
        (c["F-102"], D("2500.00")),
        (None, D("9940.00")),
    ]
    assert lectura.saldo == D("12440.00")
    assert pagos.pagado_en_la_obra(c.torre_arce, DIC_8) == D("7500.00")
    assert pagos.pagado_en_la_obra(c.torre_arce, DIC_6) == D("5000.00")
    # Control: lo de PE-11 sí cuenta en el suyo y en su obra.
    assert pagos.pagado(c["PE-11"]) == D("1000.00")
    assert pagos.pagado_en_la_obra(c.bosque_sur, DIC_8) == D("1000.00")
