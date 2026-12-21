"""Los pagos que ya existían (spec #172, ticket #173) pasan, cada uno, a una transferencia de la
empresa de su pedido al proveedor de su pedido, con su fecha, su referencia, su monto, quién lo
registró y cuándo, y un solo renglón sin factura, de su pedido y por su monto, con el folio de
factura que se le capturó como texto. Lo pagado de cada pedido da lo mismo antes y después.

De regreso, cada renglón vuelve a ser un pago de su pedido con los datos de su transferencia: el
de una factura, del pedido al que está ligada. Si la factura no está ligada a ningún pedido, no hay
a qué pedido regresarlo, y se detiene sin cambiar nada.
"""

from django.db import migrations


def a_transferencias(apps, schema_editor):
    Pago = apps.get_model("compras", "Pago")
    Transferencia = apps.get_model("compras", "Transferencia")
    RenglonDeTransferencia = apps.get_model("compras", "RenglonDeTransferencia")
    pagos = list(Pago.objects.select_related("pedido").order_by("pk"))
    transferencias = Transferencia.objects.bulk_create(
        Transferencia(
            empresa_id=p.pedido.empresa_id,
            proveedor_id=p.pedido.proveedor_id,
            fecha=p.fecha,
            monto=p.monto,
            referencia=p.referencia,
            registrado_por_id=p.registrado_por_id,
        )
        for p in pagos
    )
    # `registrado_en` se llena solo al crear: lleva el del pago.
    for transferencia, pago in zip(transferencias, pagos, strict=True):
        transferencia.registrado_en = pago.registrado_en
    Transferencia.objects.bulk_update(transferencias, ["registrado_en"])
    RenglonDeTransferencia.objects.bulk_create(
        RenglonDeTransferencia(
            transferencia=transferencia,
            pedido_id=pago.pedido_id,
            monto=pago.monto,
            folio_de_factura=pago.folio_de_factura,
        )
        for transferencia, pago in zip(transferencias, pagos, strict=True)
    )
    Pago.objects.all().delete()


def a_pagos(apps, schema_editor):
    Pago = apps.get_model("compras", "Pago")
    Transferencia = apps.get_model("compras", "Transferencia")
    RenglonDeTransferencia = apps.get_model("compras", "RenglonDeTransferencia")
    renglones = list(
        RenglonDeTransferencia.objects.select_related("transferencia", "factura").order_by(
            "transferencia", "pk"
        )
    )
    sin_pedido = [r for r in renglones if r.pedido_id is None and r.factura.pedido_id is None]
    if sin_pedido:
        raise RuntimeError(
            f"{len(sin_pedido)} renglones de transferencia pagan una factura sin ligar: no hay a "
            "qué pedido regresarlos como pagos. Ligar sus facturas antes de revertir."
        )
    pagos = Pago.objects.bulk_create(
        Pago(
            pedido_id=r.pedido_id or r.factura.pedido_id,
            fecha=r.transferencia.fecha,
            monto=r.monto,
            referencia=r.transferencia.referencia,
            folio_de_factura=r.folio_de_factura,
            registrado_por_id=r.transferencia.registrado_por_id,
        )
        for r in renglones
    )
    for pago, renglon in zip(pagos, renglones, strict=True):
        pago.registrado_en = renglon.transferencia.registrado_en
    Pago.objects.bulk_update(pagos, ["registrado_en"])
    RenglonDeTransferencia.objects.all().delete()
    Transferencia.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0039_transferencias"),
    ]

    operations = [
        migrations.RunPython(a_transferencias, a_pagos),
    ]
