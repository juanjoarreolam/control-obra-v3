"""Datos del contratista (RFC, contacto, teléfono y notas) y los permisos de los contratos con
contratistas (#224): «ver» a dirección, control de obra, residente y contabilidad, «editar» a
control de obra y residente, y «autorizar» a dirección.

Como en `0008_estimaciones_al_cliente`, las claves van literales y se busca el rol por su
`clave`: si el administrador lo borró, no hay nada que agregar.
"""

import cuentas.models
import django.contrib.postgres.fields
from django.db import migrations, models


POR_ROL = {
    "direccion": ["subcontratos.ver", "subcontratos.autorizar"],
    "control-de-obra": ["subcontratos.ver", "subcontratos.editar"],
    "residente": ["subcontratos.ver", "subcontratos.editar"],
    "contabilidad": ["subcontratos.ver"],
}


def agregar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=POR_ROL):
        faltan = [p for p in POR_ROL[rol.clave] if p not in rol.permisos]
        if faltan:
            rol.permisos = sorted([*rol.permisos, *faltan])
            rol.save(update_fields=["permisos"])


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=POR_ROL):
        rol.permisos = [p for p in rol.permisos if p not in POR_ROL[rol.clave]]
        rol.save(update_fields=["permisos"])



class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0010_entregas'),
    ]

    operations = [
        migrations.AddField(
            model_name='contratista',
            name='contacto',
            field=models.CharField(blank=True, help_text='A quién buscar.', max_length=120),
        ),
        migrations.AddField(
            model_name='contratista',
            name='notas',
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name='contratista',
            name='rfc',
            field=models.CharField(blank=True, max_length=13, verbose_name='RFC'),
        ),
        migrations.AddField(
            model_name='contratista',
            name='telefono',
            field=models.CharField(blank=True, max_length=30, verbose_name='teléfono'),
        ),
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('firmantes.administrar', 'Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('costos.ver', 'Ver costos e importes'), ('precio_de_venta.ver', 'Ver precio de venta'), ('presupuestos.ver', 'Ver presupuestos, lotes, partidas de control y su avance'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo inicial de avance'), ('avance.capturar', 'Capturar avance'), ('estimaciones.ver', 'Ver los contratos con el cliente, sus montos y las estimaciones al cliente'), ('estimaciones.preparar', 'Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones al cliente'), ('programa.ver', 'Ver el programa semanal, su cumplimiento y el programa de suministros'), ('programa.capturar', 'Capturar el programa semanal'), ('entregas.editar', 'Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus entregas'), ('subcontratos.ver', 'Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios'), ('subcontratos.editar', 'Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios'), ('subcontratos.autorizar', 'Autorizar o rechazar contratos con contratistas y sus cambios'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir contra la bolsa de la obra'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
        migrations.RunPython(agregar, quitar),
    ]
