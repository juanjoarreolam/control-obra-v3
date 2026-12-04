"""Los contratistas no tienen usuario (ADR 0017, #307): se borran `Usuario.contratista`, los
roles de serie subcontratista y destajista con sus asignaciones, y «Validar el avance reportado»
de todo rol, que sale del catálogo de acciones.

Como en `0006_capturar_avance` y `0012_validar_avance`, a la inversa: las claves van literales y
los roles se buscan por su `clave`. Si el administrador ya los borró, no hay nada que borrar.
`cuentas` no conoce `obras` (la capa de arriba): las asignaciones de esos roles se borran por la
relación inversa de `Rol`, sin nombrar su modelo. Al revertir se recrean los dos roles vacíos,
como los dejó `0003_roles_de_serie`, pero no sus asignaciones ni el permiso quitado.
"""

import cuentas.models
import django.contrib.postgres.fields
from django.db import migrations, models


VALIDAR_AVANCE = "avance.validar"
ROLES_DE_CONTRATISTAS = {"subcontratista": "Subcontratista", "destajista": "Destajista"}


def borrar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    roles = Rol.objects.filter(clave__in=ROLES_DE_CONTRATISTAS)
    for relacion in Rol._meta.related_objects:  # Las asignaciones de `obras`, con PROTECT.
        relacion.related_model.objects.filter(**{f"{relacion.field.name}__in": roles}).delete()
    roles.delete()
    for rol in Rol.objects.filter(permisos__contains=[VALIDAR_AVANCE]):
        rol.permisos = [p for p in rol.permisos if p != VALIDAR_AVANCE]
        rol.save(update_fields=["permisos"])


def recrear(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for clave, nombre in ROLES_DE_CONTRATISTAS.items():
        Rol.objects.get_or_create(clave=clave, defaults={"nombre": nombre, "permisos": []})


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0014_ver_reportes'),
    ]

    operations = [
        migrations.RunPython(borrar, recrear),
        migrations.RemoveField(
            model_name='usuario',
            name='contratista',
        ),
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('firmantes.administrar', 'Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('costos.ver', 'Ver costos e importes'), ('precio_de_venta.ver', 'Ver precio de venta'), ('presupuestos.ver', 'Ver presupuestos, lotes, partidas de control y su avance'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo inicial de avance'), ('avance.capturar', 'Capturar avance'), ('estimaciones.ver', 'Ver los contratos con el cliente, sus montos y las estimaciones al cliente'), ('estimaciones.preparar', 'Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones al cliente'), ('programa.ver', 'Ver el programa semanal, su cumplimiento y el programa de suministros'), ('programa.capturar', 'Capturar el programa semanal'), ('entregas.editar', 'Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus entregas'), ('subcontratos.ver', 'Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios'), ('subcontratos.editar', 'Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios'), ('subcontratos.autorizar', 'Autorizar o rechazar contratos con contratistas y sus cambios'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir contra la bolsa de la obra'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos'), ('nomina.ver', 'Ver la nómina semanal y la nómina previa contra el valor ganado'), ('nomina.capturar', 'Capturar la nómina semanal y la nómina previa'), ('nomina.maistros', 'Dar de alta y de baja maistros mayores y decir en qué obras están'), ('reportes.ver', 'Ver el reporte de costo de la obra')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
    ]
