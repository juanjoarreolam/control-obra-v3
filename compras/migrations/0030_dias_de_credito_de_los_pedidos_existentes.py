"""Los pedidos que ya existían toman los días de crédito con que vencen sus facturas (spec #35,
ticket #38), con las cotizaciones de sus renglones tal como están hoy: los menores de ellas. Un
renglón de contado, sin cotización o con una cotización que no dice los días (a crédito sin días,
o sin forma de pago) cuenta como cero. Vale para todos, sea cual sea su estado; uno sin renglones
queda en cero. Es la regla de `compras.pedidos._dias_de_credito`, que los pedidos nuevos aplican
al crearse.
"""

from django.db import migrations

CREDITO = "credito"


def llenar(apps, schema_editor):
    RenglonDePedido = apps.get_model("compras", "RenglonDePedido")
    Pedido = apps.get_model("compras", "Pedido")
    dias_por_pedido: dict[int, int] = {}
    for pedido, forma_de_pago, dias in RenglonDePedido.objects.values_list(
        "pedido", "cotizacion__forma_de_pago", "cotizacion__dias_de_credito"
    ):
        suyos = (dias or 0) if forma_de_pago == CREDITO else 0
        dias_por_pedido[pedido] = min(dias_por_pedido.get(pedido, suyos), suyos)
    por_dias: dict[int, list[int]] = {}
    for pedido, dias in dias_por_pedido.items():
        por_dias.setdefault(dias, []).append(pedido)
    for dias, pks in por_dias.items():
        Pedido.objects.filter(pk__in=pks).update(dias_de_credito=dias)


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0029_dias_de_credito_del_pedido"),
    ]

    operations = [
        migrations.RunPython(llenar, migrations.RunPython.noop),
    ]
