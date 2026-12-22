"""La migración de los pagos de antes (spec #172, ticket #173: `0041`): cada pago pasa a una
transferencia de la empresa de su pedido a su proveedor, con un solo renglón sin factura de ese
pedido, y da las mismas cifras; revertirla deja los pagos como estaban, los que nombran una factura
en el pedido al que está ligada, y se detiene si alguna no está ligada a ninguno.

La prueba regresa la base a `0039`, guarda los pagos con el modelo de entonces y migra otra vez
hasta hoy (`tests.migraciones.como_antes`). Con los datos comunes de la spec
(`tests.pagos_por_factura`): PE-10 con dos pagos, $5,000.00 del 6 Dic 2026, «TR-1», con el folio
de factura «F-101», y $2,500.00 del 8 Dic, «TR-2», sin folio; PE-12 sin pagos. Mueve la estructura
de la base: es transaccional y, al terminar, la base queda migrada aunque falle.
"""

import datetime
from decimal import Decimal as D

import pytest

from compras import facturas, pagos, por_pagar
from compras.models import RenglonDeTransferencia, Transferencia
from tests.migraciones import como_antes
from tests.pagos_por_factura import DatosComunes, transferencia

ANTES = ("compras", "0039_vigencia_de_la_cotizacion_en_el_renglon_de_pedido")

DIC_6, DIC_8 = datetime.date(2026, 12, 6), datetime.date(2026, 12, 8)
# Cuándo se registró cada pago: lo conserva su transferencia.
REGISTRADO_TR1 = datetime.datetime(2026, 12, 6, 23, 50, tzinfo=datetime.UTC)
REGISTRADO_TR2 = datetime.datetime(2026, 12, 9, 0, 10, tzinfo=datetime.UTC)

transaccional = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _los_dos_pagos(apps, c) -> None:
    """Los dos pagos de PE-10, guardados con el modelo de antes, con quién y cuándo."""
    pago = apps.get_model("compras", "Pago")
    pe10 = c["PE-10"]
    for referencia, dia, monto, folio, registrado_en, quien in (
        ("TR-1", DIC_6, "5000.00", "F-101", REGISTRADO_TR1, c.rosa),
        ("TR-2", DIC_8, "2500.00", "", REGISTRADO_TR2, c.lupe),
    ):
        guardado = pago.objects.create(
            pedido_id=pe10.pk,
            fecha=dia,
            monto=D(monto),
            referencia=referencia,
            folio_de_factura=folio,
            registrado_por_id=quien.pk,
        )
        pago.objects.filter(pk=guardado.pk).update(registrado_en=registrado_en)


def _pagos_de_antes(apps) -> list[tuple]:
    pago = apps.get_model("compras", "Pago")
    return list(
        pago.objects.order_by("pk").values_list(
            "pedido",
            "fecha",
            "monto",
            "referencia",
            "folio_de_factura",
            "registrado_por",
            "registrado_en",
        )
    )


@transaccional
def test_los_dos_pagos_de_pe10_pasan_a_dos_transferencias_de_un_renglon_sin_factura(
    archivos_en_memoria,
):
    c = DatosComunes(archivos_en_memoria)
    with como_antes(ANTES) as apps:
        _los_dos_pagos(apps, c)

    assert [
        (
            t.empresa_id,
            t.proveedor_id,
            t.fecha,
            t.monto,
            t.referencia,
            t.registrado_por_id,
            t.registrado_en,
            [(r.factura_id, r.pedido_id, r.monto, r.folio_de_factura) for r in t.renglones.all()],
        )
        for t in Transferencia.objects.order_by("pk")
    ] == [
        (
            c.encinal.pk,
            c.bajio.pk,
            DIC_6,
            D("5000.00"),
            "TR-1",
            c.rosa.pk,
            REGISTRADO_TR1,
            [(None, c["PE-10"].pk, D("5000.00"), "F-101")],
        ),
        (
            c.encinal.pk,
            c.bajio.pk,
            DIC_8,
            D("2500.00"),
            "TR-2",
            c.lupe.pk,
            REGISTRADO_TR2,
            [(None, c["PE-10"].pk, D("2500.00"), "")],
        ),
    ]


@transaccional
def test_despues_de_migrar_pe10_da_las_mismas_cifras_y_pe12_no_tiene_transferencias(
    archivos_en_memoria,
):
    c = DatosComunes(archivos_en_memoria)
    with como_antes(ANTES) as apps:
        _los_dos_pagos(apps, c)

    pe10 = c["PE-10"]
    lectura = por_pagar.de(pe10)
    assert lectura.pagado == pagos.pagado(pe10) == D("7500.00")
    assert [(d.factura, d.saldo) for d in lectura.documentos] == [
        (c["F-101"], D("0.00")),
        (c["F-102"], D("2500.00")),
        (None, D("9940.00")),
    ]
    assert lectura.saldo == D("12440.00")
    assert pagos.saldo_por_pagar(c["PE-12"]) == D("2500.00")
    assert not Transferencia.objects.filter(renglones__pedido=c["PE-12"]).exists()
    # Control: las transferencias de PE-10 sí están.
    assert Transferencia.objects.filter(renglones__pedido=pe10).count() == 2


@transaccional
def test_revertir_la_migracion_deja_los_dos_pagos_con_sus_mismos_datos(archivos_en_memoria):
    c = DatosComunes(archivos_en_memoria)
    with como_antes(ANTES) as apps:
        _los_dos_pagos(apps, c)
        antes = _pagos_de_antes(apps)
    assert RenglonDeTransferencia.objects.count() == 2  # control: la ida sí los pasó

    with como_antes(ANTES) as apps:
        despues = _pagos_de_antes(apps)

    assert (
        despues
        == antes
        == [
            (c["PE-10"].pk, DIC_6, D("5000.00"), "TR-1", "F-101", c.rosa.pk, REGISTRADO_TR1),
            (c["PE-10"].pk, DIC_8, D("2500.00"), "TR-2", "", c.lupe.pk, REGISTRADO_TR2),
        ]
    )


@transaccional
def test_revertir_regresa_el_renglon_de_una_factura_al_pedido_de_su_liga(archivos_en_memoria):
    c = DatosComunes(archivos_en_memoria)
    # Una transferencia con facturas de dos pedidos, y un pago sin factura de otro.
    de_dos = transferencia(
        c.rosa,
        (c["F-201"], "800.00"),
        (c["F-101"], "1200.00"),
        fecha=DIC_6,
        referencia="SPEI-1",
    )
    de_pe12 = transferencia(c.lupe, (c["PE-12"], "500.00"), fecha=DIC_8, referencia="SPEI-2")

    with como_antes(ANTES) as apps:
        despues = [
            (pedido, fecha, monto, referencia, quien, cuando)
            for pedido, fecha, monto, referencia, _, quien, cuando in _pagos_de_antes(apps)
        ]

    rosa, lupe = c.rosa.pk, c.lupe.pk
    assert despues == [
        (c["PE-11"].pk, DIC_6, D("800.00"), "SPEI-1", rosa, de_dos.registrado_en),
        (c["PE-10"].pk, DIC_6, D("1200.00"), "SPEI-1", rosa, de_dos.registrado_en),
        (c["PE-12"].pk, DIC_8, D("500.00"), "SPEI-2", lupe, de_pe12.registrado_en),
    ]


@transaccional
def test_revertir_se_detiene_sin_cambiar_nada_si_una_factura_pagada_no_esta_ligada(
    archivos_en_memoria,
):
    c = DatosComunes(archivos_en_memoria)
    f103 = c.otra_factura("103", "900.00", dia=4)  # por ligar
    transferencia(c.rosa, (c["F-101"], "1200.00"), (f103, "900.00"), fecha=DIC_6)
    renglones = list(RenglonDeTransferencia.objects.order_by("pk").values())
    assert [(r["factura_id"], r["monto"]) for r in renglones] == [
        (c["F-101"].pk, D("1200.00")),
        (f103.pk, D("900.00")),
    ]

    with (
        pytest.raises(RuntimeError, match=r"^1 renglones .* una factura sin ligar"),
        como_antes(ANTES),
    ):
        pytest.fail("la migración se revirtió con una factura sin ligar")

    assert list(RenglonDeTransferencia.objects.order_by("pk").values()) == renglones

    # Control: ya ligada, como pide el mensaje, sí se revierte.
    facturas.ligar(c.tomas, f103, c["PE-10"])
    with como_antes(ANTES) as apps:
        despues = [(pedido, monto) for pedido, _, monto, *_ in _pagos_de_antes(apps)]
    assert despues == [(c["PE-10"].pk, D("1200.00")), (c["PE-10"].pk, D("900.00"))]
