"""Los tokens del pedido nuevo y de Devolver al proveedor pasan al registro común de formularios
ya enviados (spec #61, ticket #66; ADR 0032), y el pedido y la devolución pierden su campo.

Cada token que ya existe se copia al registro con su formulario, lo que registró, y quién y cuándo:

- El de un pedido: el formulario es el pedido nuevo de su obra; lo registrado, el pedido (su
  segundo envío lleva a él); quién y cuándo, quien lo creó y cuándo lo creó, no quien lo autorizó.
- El de una devolución: el formulario es Devolver al proveedor de su recepción, que es a donde
  lleva su segundo envío, así que no anota nada; quién y cuándo, quien la registró y cuándo.

Los que no tienen token no se copian. Si un mismo token está en un pedido y en una devolución (solo
pasa con un envío armado a mano), se copia el más antiguo y el otro no: el registro lleva cada
token una vez. Las clases de formulario son las de `compras.pedidos.PEDIDO_NUEVO` y
`compras.devoluciones.DEVOLUCION_A_PROVEEDOR`, escritas aquí tal cual porque una migración no
cambia con el código.
"""

from django.db import migrations

PEDIDO_NUEVO = "pedido nuevo"
DEVOLUCION_A_PROVEEDOR = "devolución a proveedor"


def copiar(apps, schema_editor):
    Pedido = apps.get_model("compras", "Pedido")
    DevolucionAProveedor = apps.get_model("compras", "DevolucionAProveedor")
    FormularioEnviado = apps.get_model("cuentas", "FormularioEnviado")
    por_token = {}
    for token, obra, pk, quien, cuando in Pedido.objects.filter(token__isnull=False).values_list(
        "token", "obra_id", "pk", "creado_por_id", "creado_en"
    ):
        por_token[token] = FormularioEnviado(
            token=token,
            clase=PEDIDO_NUEVO,
            de=obra,
            registrado=pk,
            enviado_por_id=quien,
            enviado_en=cuando,
        )
    devoluciones = DevolucionAProveedor.objects.filter(token__isnull=False).values_list(
        "token", "recepcion_id", "devuelta_por_id", "devuelta_en"
    )
    for token, recepcion, quien, cuando in devoluciones:
        del_pedido = por_token.get(token)
        if del_pedido is None or cuando < del_pedido.enviado_en:
            por_token[token] = FormularioEnviado(
                token=token,
                clase=DEVOLUCION_A_PROVEEDOR,
                de=recepcion,
                registrado=None,
                enviado_por_id=quien,
                enviado_en=cuando,
            )
    FormularioEnviado.objects.bulk_create(por_token.values())


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0032_articulos_de_indirectos"),
        ("cuentas", "0023_formularios_enviados"),
    ]

    operations = [
        migrations.RunPython(copiar, migrations.RunPython.noop),
        migrations.RemoveField(model_name="pedido", name="token"),
        migrations.RemoveField(model_name="devolucionaproveedor", name="token"),
    ]
