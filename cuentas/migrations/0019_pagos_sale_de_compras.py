"""Pagos sale de Compras (spec #35, ticket #46): los roles de serie compras, control de obra y
residente pierden «Ver pagos». Dirección y contabilidad quedan como están. Compras deja así de ver
Pagos y de generar «Por pagar a contratistas»; control de obra y residente lo siguen generando por
sus contratos, y siguen viendo los pagos de cada contrato desde el contrato.

Como en `0014_ver_reportes`, la clave va literal y se busca el rol por su `clave`: si el
administrador lo borró, no hay nada que quitar. Un rol propio con «Ver pagos» lo conserva. No
cambia el catálogo de permisos: no lleva `AlterField`.
"""

from django.db import migrations

VER = "pagos.ver"
ROLES = ["compras", "control-de-obra", "residente"]


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if VER in rol.permisos:
            rol.permisos = [p for p in rol.permisos if p != VER]
            rol.save(update_fields=["permisos"])


def regresar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if VER not in rol.permisos:
            rol.permisos = sorted([*rol.permisos, VER])
            rol.save(update_fields=["permisos"])


class Migration(migrations.Migration):
    dependencies = [
        ("cuentas", "0018_telefono_del_usuario"),
    ]

    operations = [
        migrations.RunPython(quitar, regresar),
    ]
