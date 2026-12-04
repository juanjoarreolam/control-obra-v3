"""Roles de serie con la matriz por defecto (resolución de #5) y primeros administradores.

La matriz va literal: una migración no debe cambiar si cambia el código. Para agregar una acción
nueva a los roles de serie, escribe otra migración que la añada por `clave` (si el rol existe).
"""

from django.db import migrations

VER_COSTOS = ["costos.ver"]
MONTOS = ["costos.ver", "precio_de_venta.ver"]

ROLES_DE_SERIE = {
    "direccion": (
        "Dirección",
        MONTOS
        + [
            "presupuestos.ver",
            "requisiciones.ver",
            "bolsa.ver",
            "pedidos.ver",
            "pedidos.autorizar",
            "almacen.ver",
            "ajustes.ver",
            "ajustes.autorizar",
            "pagos.ver",
        ],
    ),
    "control-de-obra": (
        "Control de obra",
        MONTOS
        + [
            "presupuestos.ver",
            "presupuestos.editar",
            "requisiciones.ver",
            "pedidos.ver",
            "almacen.ver",
            "ajustes.ver",
            "pagos.ver",
        ],
    ),
    "residente": (
        "Residente",
        VER_COSTOS
        + [
            "presupuestos.ver",
            "requisiciones.ver",
            "requisiciones.editar",
            "pedidos.ver",
            "almacen.ver",
            "ajustes.ver",
            "pagos.ver",
        ],
    ),
    "compras": (
        "Compras",
        MONTOS
        + [
            "presupuestos.ver",
            "requisiciones.ver",
            "requisiciones.rechazar",
            "bolsa.ver",
            "pedidos.ver",
            "pedidos.editar",
            "almacen.ver",
            "pagos.ver",
        ],
    ),
    "almacenista": (
        "Almacenista",
        [
            "presupuestos.ver",
            "requisiciones.ver",
            "pedidos.ver",
            "almacen.ver",
            "almacen.editar",
            "ajustes.ver",
            "ajustes.solicitar",
        ],
    ),
    "contabilidad": (
        "Contabilidad",
        MONTOS
        + [
            "presupuestos.ver",
            "pedidos.ver",
            "almacen.ver",
            "ajustes.ver",
            "pagos.ver",
            "pagos.registrar",
        ],
    ),
    # Externos: en los cortes 1 y 2 no hay nada de su contratista que ver.
    "subcontratista": ("Subcontratista", []),
    "destajista": ("Destajista", []),
}


def crear(apps, schema_editor):
    Rol = apps.get_model("cuentas", "Rol")
    Usuario = apps.get_model("cuentas", "Usuario")
    for clave, (nombre, permisos) in ROLES_DE_SERIE.items():
        Rol.objects.update_or_create(clave=clave, defaults={"nombre": nombre, "permisos": permisos})
    Usuario.objects.filter(is_superuser=True).update(es_administrador=True)


def quitar(apps, schema_editor):
    apps.get_model("cuentas", "Rol").objects.filter(clave__in=ROLES_DE_SERIE).delete()


class Migration(migrations.Migration):
    dependencies = [("cuentas", "0002_contratistas_roles_e_historial")]

    operations = [migrations.RunPython(crear, quitar)]
