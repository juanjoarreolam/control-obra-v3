"""Rol de serie «Recursos humanos» y las acciones de la nómina de la mano de obra propia (#233,
ADR 0015).

«Ver la nómina» va a dirección, control de obra, contabilidad y recursos humanos; «capturar la
nómina», a recursos humanos; «mantener los maistros», a recursos humanos y control de obra.
Recursos humanos no ve costos: ve lo pagado que captura, no el valor ganado.

Como en `0009_programa_semanal`, las claves van literales y se busca el rol por su `clave`: si
el administrador lo borró, no hay nada que agregar. El rol nuevo se crea como en
`0003_roles_de_serie`.
"""

import cuentas.models
import django.contrib.postgres.fields
from django.db import migrations, models

VER = "nomina.ver"
CAPTURAR = "nomina.capturar"
MAISTROS = "nomina.maistros"

RECURSOS_HUMANOS = "recursos-humanos"
POR_ROL = {
    "direccion": [VER],
    "control-de-obra": [VER, MAISTROS],
    "contabilidad": [VER],
}


def agregar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    Rol.objects.update_or_create(
        clave=RECURSOS_HUMANOS,
        defaults={"nombre": "Recursos humanos", "permisos": sorted([VER, CAPTURAR, MAISTROS])},
    )
    for rol in Rol.objects.filter(clave__in=POR_ROL):
        faltan = [p for p in POR_ROL[rol.clave] if p not in rol.permisos]
        if faltan:
            rol.permisos = sorted([*rol.permisos, *faltan])
            rol.save(update_fields=["permisos"])


def quitar(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    Rol.objects.filter(clave=RECURSOS_HUMANOS).delete()
    for rol in Rol.objects.filter(clave__in=POR_ROL):
        rol.permisos = [p for p in rol.permisos if p not in POR_ROL[rol.clave]]
        rol.save(update_fields=["permisos"])


class Migration(migrations.Migration):

    dependencies = [
        ('cuentas', '0012_validar_avance'),
    ]

    operations = [
        migrations.AlterField(
            model_name='rol',
            name='permisos',
            field=django.contrib.postgres.fields.ArrayField(base_field=models.CharField(choices=[('usuarios.administrar', 'Dar de alta usuarios, contratistas y roles, asignar roles y restablecer contraseñas'), ('obras.administrar', 'Dar de alta y editar obras'), ('empresas.administrar', 'Dar de alta y editar empresas'), ('presupuestos.publicar', 'Publicar versiones de presupuesto y elegir su nivel de lotificación'), ('firmantes.administrar', 'Dar de alta y cambiar los firmantes de los contratos y sus imágenes de firma'), ('obra.ver', 'Ver la obra'), ('ficha.editar', 'Editar la ficha de la obra'), ('costos.ver', 'Ver costos e importes'), ('precio_de_venta.ver', 'Ver precio de venta'), ('presupuestos.ver', 'Ver presupuestos, lotes, partidas de control y su avance'), ('presupuestos.editar', 'Elegir partidas de control'), ('lotes.editar', 'Completar la ficha de los lotes, dar de alta manzanas y etapas y capturar el saldo inicial de avance'), ('avance.capturar', 'Capturar avance'), ('avance.validar', 'Validar el avance reportado por los contratistas: aceptarlo o ajustarlo'), ('estimaciones.ver', 'Ver los contratos con el cliente, sus montos y las estimaciones al cliente'), ('estimaciones.preparar', 'Capturar contratos, catálogos, convenios y planos, y preparar y emitir estimaciones al cliente'), ('programa.ver', 'Ver el programa semanal, su cumplimiento y el programa de suministros'), ('programa.capturar', 'Capturar el programa semanal'), ('entregas.editar', 'Capturar las fechas comprometidas de entrega de los lotes del contrato y registrar sus entregas'), ('subcontratos.ver', 'Ver los contratos con contratistas (subcontratos y destajos), su alcance y sus cambios'), ('subcontratos.editar', 'Dar de alta contratos con contratistas, editarlos en borrador y proponer cambios'), ('subcontratos.autorizar', 'Autorizar o rechazar contratos con contratistas y sus cambios'), ('requisiciones.ver', 'Ver requisiciones'), ('requisiciones.editar', 'Crear, enviar y cancelar requisiciones y pedir contra la bolsa de la obra'), ('requisiciones.rechazar', 'Rechazar renglones de requisiciones'), ('bolsa.ver', 'Ver los montos de la bolsa de la obra'), ('pedidos.ver', 'Ver proveedores, cotizaciones, comparativos y pedidos'), ('pedidos.editar', 'Dar de alta proveedores, capturar cotizaciones y compras previas, y emitir, cerrar o cancelar pedidos'), ('pedidos.autorizar', 'Autorizar pedidos sobre el umbral de la obra'), ('almacen.ver', 'Ver recepciones, existencias, salidas y traspasos'), ('almacen.editar', 'Registrar recepciones, salidas, devoluciones, traspasos e inventario inicial'), ('ajustes.ver', 'Ver ajustes de inventario y conteos físicos'), ('ajustes.solicitar', 'Solicitar ajustes de inventario y capturar conteos físicos'), ('ajustes.autorizar', 'Autorizar ajustes de inventario y conteos físicos'), ('pagos.ver', 'Ver pagos'), ('pagos.registrar', 'Registrar pagos'), ('nomina.ver', 'Ver la nómina semanal y la nómina previa contra el valor ganado'), ('nomina.capturar', 'Capturar la nómina semanal y la nómina previa'), ('nomina.maistros', 'Dar de alta y de baja maistros mayores y decir en qué obras están')], max_length=40), blank=True, default=list, validators=[cuentas.models._validar_permisos]),
        ),
        migrations.RunPython(agregar, quitar),
    ]
