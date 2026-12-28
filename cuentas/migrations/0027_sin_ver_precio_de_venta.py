"""«Ver precio de venta» deja de existir (ADR 0002): ninguna pantalla lo preguntaba, y los montos
del cliente los abre «Ver estimaciones al cliente». Sale del catálogo (`AlterField`) y de todos los
roles guardados, de serie o propios, conservando el orden de los demás permisos.

A diferencia de `0019_pagos_sale_de_compras`, que solo tocaba roles de serie, esta limpia también
los propios: un rol que conservara el valor ya no se podría guardar, porque `Rol.full_clean`
rechaza un permiso fuera del catálogo. Un rol que solo traía este permiso queda vacío y no se
borra. No deja renglón en el historial de cambios: no quita nada que hiciera algo, y no hay una
persona que haga el cambio.

Corre antes de arrancar la versión nueva, y la anterior funciona sin el valor. Al regresar, lo
devuelve solo a los roles de serie que lo traían desde `0003_roles_de_serie` (dirección, control de
obra, compras y contabilidad), justo después de «Ver costos e importes»; los propios no lo
recuperan. La clave va literal y los roles de serie se buscan por su `clave`.
"""

import django.contrib.postgres.fields
from django.db import migrations, models

import cuentas.models

PRECIO = "precio_de_venta.ver"
LO_TRAIAN = ["direccion", "control-de-obra", "compras", "contabilidad"]


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(permisos__contains=[PRECIO]):
        rol.permisos = [p for p in rol.permisos if p != PRECIO]
        rol.save(update_fields=["permisos"])


def regresar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    for rol in Rol.objects.filter(clave__in=LO_TRAIAN).exclude(permisos__contains=[PRECIO]):
        despues = rol.permisos.index("costos.ver") + 1 if "costos.ver" in rol.permisos else 0
        rol.permisos = [*rol.permisos[:despues], PRECIO, *rol.permisos[despues:]]
        rol.save(update_fields=["permisos"])


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0026_el_navegador_de_cada_intento'),
    ]

    operations = [
        migrations.RunPython(quitar, regresar),
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('firmantes.administrar', 'Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma'), ('unidades.administrar', 'Autorizar, rechazar y corregir directo el factor de las unidades de compra, revisar las unidades y los nombres nuevos y renombrar o borrar nombres del catálogo de unidades'), ('facturas.subir', 'Subir facturas, validar proveedores y manejar el token del script'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('indirectos.fijar', 'Fijar el % de indirectos'), ('costos.ver', 'Ver costos e importes'), ('presupuestos.ver', 'Ver presupuestos, lotes, partidas de control y su avance'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo inicial de avance'), ('avance.capturar', 'Capturar avance'), ('estimaciones.ver', 'Ver los contratos con el cliente, sus montos y las estimaciones al cliente'), ('estimaciones.preparar', 'Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones al cliente'), ('programa.ver', 'Ver el programa semanal, su cumplimiento y el programa de suministros'), ('programa.capturar', 'Capturar el programa semanal'), ('entregas.editar', 'Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus entregas'), ('subcontratos.ver', 'Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios'), ('subcontratos.editar', 'Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios'), ('subcontratos.autorizar', 'Autorizar o rechazar contratos con contratistas y sus cambios'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir artículos de la bolsa de la obra y de la bolsa de indirectos'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos'), ('nomina.ver', 'Ver la nómina semanal y la nómina previa contra el valor ganado, y las cuotas de mano de obra'), ('nomina.capturar', 'Capturar la nómina semanal, la nómina previa y las cuotas de mano de obra'), ('nomina.maistros', 'Dar de alta y de baja maistros mayores y decir en qué obras están'), ('reportes.ver', 'Ver el reporte de costo de la obra')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
    ]
