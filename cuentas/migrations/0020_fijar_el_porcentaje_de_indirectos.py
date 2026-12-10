"""«Fijar el % de indirectos» (spec #36, ticket #50): el % de la bolsa de indirectos de la obra, que
se fija en la casa de la obra. De serie, solo dirección; se asigna como cualquier otro.

Como en `0014_ver_reportes`, la clave va literal y se busca el rol por su `clave`: si el
administrador lo borró, no hay nada que agregar.
"""

import cuentas.models
import django.contrib.postgres.fields
from django.db import migrations, models

FIJAR = "indirectos.fijar"
ROLES = ["direccion"]


def agregar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if FIJAR not in rol.permisos:
            rol.permisos = sorted([*rol.permisos, FIJAR])
            rol.save(update_fields=["permisos"])


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=ROLES):
        if FIJAR in rol.permisos:
            rol.permisos = [p for p in rol.permisos if p != FIJAR]
            rol.save(update_fields=["permisos"])


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0019_pagos_sale_de_compras'),
    ]

    operations = [
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('firmantes.administrar', 'Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma'), ('unidades.administrar', 'Autorizar, rechazar y corregir directo el factor de las unidades de compra, revisar las unidades y los nombres nuevos y renombrar o borrar nombres del catálogo de unidades'), ('facturas.subir', 'Subir facturas, ver los emisores sin registrar y manejar el token del script'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('indirectos.fijar', 'Fijar el % de indirectos'), ('costos.ver', 'Ver costos e importes'), ('precio_de_venta.ver', 'Ver precio de venta'), ('presupuestos.ver', 'Ver presupuestos, lotes, partidas de control y su avance'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo inicial de avance'), ('avance.capturar', 'Capturar avance'), ('estimaciones.ver', 'Ver los contratos con el cliente, sus montos y las estimaciones al cliente'), ('estimaciones.preparar', 'Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones al cliente'), ('programa.ver', 'Ver el programa semanal, su cumplimiento y el programa de suministros'), ('programa.capturar', 'Capturar el programa semanal'), ('entregas.editar', 'Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus entregas'), ('subcontratos.ver', 'Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios'), ('subcontratos.editar', 'Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios'), ('subcontratos.autorizar', 'Autorizar o rechazar contratos con contratistas y sus cambios'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir contra la bolsa de la obra'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos'), ('nomina.ver', 'Ver la nómina semanal y la nómina previa contra el valor ganado'), ('nomina.capturar', 'Capturar la nómina semanal y la nómina previa'), ('nomina.maistros', 'Dar de alta y de baja maistros mayores y decir en qué obras están'), ('reportes.ver', 'Ver el reporte de costo de la obra')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
        migrations.RunPython(agregar, quitar),
    ]
