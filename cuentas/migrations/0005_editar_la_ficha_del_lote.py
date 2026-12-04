"""Agrega «Completar la ficha de los lotes…» al rol de serie de control de obra (#192).

Como en `0003_roles_de_serie`, la clave va literal y se busca el rol por su `clave`: si el
administrador lo borró, no hay nada que agregar.
"""

import cuentas.models
import django.contrib.postgres.fields
from django.db import migrations, models


EDITAR_LOTES = "lotes.editar"
ROLES = ["control-de-obra"]


def agregar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if EDITAR_LOTES not in rol.permisos:
            rol.permisos = sorted([*rol.permisos, EDITAR_LOTES])
            rol.save(update_fields=["permisos"])


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if EDITAR_LOTES in rol.permisos:
            rol.permisos = [p for p in rol.permisos if p != EDITAR_LOTES]
            rol.save(update_fields=["permisos"])


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0004_editar_la_ficha_de_la_obra'),
    ]

    operations = [
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('costos.ver', 'Ver costos e importes'), ('precio_de_venta.ver', 'Ver precio de venta'), ('presupuestos.ver', 'Ver presupuestos, lotes y partidas de control'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes y dar de alta manzanas y etapas'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir contra la bolsa de la obra'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
        migrations.RunPython(agregar, quitar),
    ]
