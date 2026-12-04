from django.apps import AppConfig


class ObrasConfig(AppConfig):
    name = "obras"
    verbose_name = "Obras"

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from cuentas.permisos import (
            caducar,
            registrar_fuente_de_asignaciones,
            registrar_fuente_de_candidatos,
        )
        from obras.asignaciones import asignaciones_de, candidatos_en
        from obras.models import Asignacion

        registrar_fuente_de_asignaciones(asignaciones_de)
        registrar_fuente_de_candidatos(candidatos_en)
        # Dar o quitar un rol, por donde sea (también el admin de Django), borra los permisos
        # leídos en la petición en curso (`cuentas.permisos`).
        post_save.connect(caducar, sender=Asignacion, dispatch_uid="obras_caducar_al_asignar")
        post_delete.connect(caducar, sender=Asignacion, dispatch_uid="obras_caducar_al_quitar")
