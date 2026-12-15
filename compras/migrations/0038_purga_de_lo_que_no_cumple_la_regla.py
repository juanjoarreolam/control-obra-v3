"""La purga al desplegar el ADR 0033 (spec #110, ticket #120): la app queda como si siempre hubiera
filtrado lo que llega. Se borra de la base y del bucket todo comprobante (factura, egreso o
complemento de pago) que no cumple la regla de `compras.proveedores`: de un emisor llegan
comprobantes a una empresa si es un proveedor validado, con RFC, al que esa empresa le emitió algún
pedido con fecha de emisión. Es la única que repite la regla en su propia consulta (`_permitido`):
una migración usa los modelos de su época y no llama a `compras.proveedores`. Su prueba la compara
con `pares_permitidos()` para que no se separen.

En este orden:

1. Valida a cada proveedor sin validar con alguna factura ligada (el proveedor de una factura es el
   que tiene el RFC de su emisor), con la hora del despliegue y sin «por quién», y deja un renglón
   por cada uno en el historial de cambios a nombre del administrador activo de menor número: así no
   se borran las facturas que sostienen el cuadre, lo por pagar y los pagos. Si hay a quién validar
   y ningún administrador activo, se detiene con su motivo sin cambiar nada.
2. Cuenta los egresos y las sustitutas (facturas con relación 04) que se van a borrar y que
   relacionan una factura ligada: si la purga movió algún cuadre.
3. Borra todo comprobante cuyo par (RFC de la empresa, RFC del emisor) no está permitido, con sus
   conceptos, impuestos, relacionados y documentos pagados en cascada, y, al confirmarse la
   transacción, sus XML del bucket (`archivos.borrar`): si el bucket falla queda el aviso en la
   bitácora y las filas no vuelven; un XML que ya no estaba no truena.
4. Escribe en su salida, que se ve en el registro del despliegue, las tres cifras.

No se deshace: lo borrado solo vuelve de los respaldos de la base (`docs/respaldos.md`); los XML
del bucket no tienen respaldo y de ellos solo queda la copia del equipo del script (ADR 0025).
"""

import functools

from django.core.management.base import CommandError
from django.db import migrations, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

import archivos

# Los valores de `TipoDeComprobante` y `SituacionDeLaFactura`, escritos aquí tal cual porque una
# migración no cambia con el código.
FACTURA, EGRESO = "I", "E"
LIGADA = "ligada"
SUSTITUCION = "04"  # el tipo de relación de la factura que sustituye a otra

SIN_ADMINISTRADOR = (
    "No hay un administrador activo al que ponerle la validación automática del ADR 0033: "
    "reactiva a uno y vuelve a desplegar."
)


def purgar(apps, schema_editor):
    Comprobante = apps.get_model("compras", "Comprobante")
    validados = _validar_a_los_de_facturas_ligadas(apps)
    fuera = Comprobante.objects.filter(~_permitido(apps))
    movidos = _egresos_y_sustitutas_de_ligadas(apps, fuera)
    xml_por_pk = dict(fuera.values_list("pk", "xml"))
    Comprobante.objects.filter(pk__in=xml_por_pk.keys()).delete()
    for clave in filter(None, xml_por_pk.values()):
        transaction.on_commit(functools.partial(archivos.borrar, clave))
    print()  # el «Applying …» de migrate no termina su renglón
    print(f"Proveedores validados al desplegar el ADR 0033: {validados}")
    print(f"Comprobantes borrados: {len(xml_por_pk)}")
    print(f"De los borrados, egresos y sustitutas que relacionaban una factura ligada: {movidos}")


def _validar_a_los_de_facturas_ligadas(apps) -> int:
    """Valida a los proveedores sin validar que tienen alguna factura ligada, cada uno con su
    renglón en el historial; cuántos. `CommandError`, sin cambiar nada, si hay alguno y ningún
    administrador activo."""
    Comprobante = apps.get_model("compras", "Comprobante")
    Proveedor = apps.get_model("compras", "Proveedor")
    Usuario = apps.get_model("cuentas", "Usuario")
    Cambio = apps.get_model("cuentas", "Cambio")
    ligadas = Comprobante.objects.filter(tipo=FACTURA, situacion=LIGADA)
    por_validar = list(
        Proveedor.objects.filter(validado_en=None, rfc__in=ligadas.values("rfc_emisor"))
        .exclude(rfc="")
        .order_by("nombre", "pk")
    )
    if not por_validar:
        return 0
    administrador = (
        Usuario.objects.filter(es_administrador=True, is_active=True).order_by("pk").first()
    )
    if administrador is None:
        raise CommandError(SIN_ADMINISTRADOR)
    Proveedor.objects.filter(pk__in=[p.pk for p in por_validar]).update(validado_en=timezone.now())
    for proveedor in por_validar:
        Cambio.objects.create(
            quien=administrador,
            descripcion=f"Validó al proveedor «{proveedor.nombre}» (RFC {proveedor.rfc}) de forma "
            "automática al desplegar el ADR 0033, por tener facturas ligadas.",
        )
    return len(por_validar)


def _egresos_y_sustitutas_de_ligadas(apps, fuera) -> int:
    """De `fuera`, cuántos egresos relacionan una factura ligada, y cuántas facturas la sustituyen:
    si la purga movió algún cuadre. Cada uno una vez, aunque relacione a varias."""
    Comprobante = apps.get_model("compras", "Comprobante")
    CfdiRelacionado = apps.get_model("compras", "CfdiRelacionado")
    ligadas = Comprobante.objects.filter(tipo=FACTURA, situacion=LIGADA).values("uuid")
    relacionan = CfdiRelacionado.objects.filter(uuid__in=ligadas).filter(
        Q(comprobante__tipo=EGRESO) | Q(comprobante__tipo=FACTURA, tipo_relacion=SUSTITUCION)
    )
    return fuera.filter(pk__in=relacionan.values("comprobante")).count()


def _permitido(apps) -> Exists:
    """¿Cumple el comprobante la regla del ADR 0033? La de `compras.proveedores.permite`, en su
    propia consulta: hay un pedido con fecha de emisión de su empresa (por RFC) a un proveedor
    validado con el RFC de su emisor."""
    Pedido = apps.get_model("compras", "Pedido")
    return Exists(
        Pedido.objects.exclude(emitido_en=None)
        .exclude(proveedor__validado_en=None)
        .exclude(proveedor__rfc="")
        .exclude(empresa__rfc="")
        .filter(empresa__rfc=OuterRef("empresa__rfc"), proveedor__rfc=OuterRef("rfc_emisor"))
    )


class Migration(migrations.Migration):
    dependencies = [
        ("compras", "0037_validacion_del_proveedor"),
        ("cuentas", "0023_formularios_enviados"),
    ]

    operations = [
        migrations.RunPython(purgar, migrations.RunPython.noop),
    ]
