from django.apps import AppConfig


class ObrasConfig(AppConfig):
    name = "obras"
    verbose_name = "Obras"

    def ready(self):
        from django.db.models.signals import post_delete, post_save
        from django.urls import reverse

        from cuentas.permisos import (
            caducar,
            registrar_fuente_de_asignaciones,
            registrar_fuente_de_candidatos,
            registrar_fuente_de_titulares,
        )
        from cuentas.roles import autorizaciones_agregadas
        from cuentas.usuarios import (
            contrasena_restablecida,
            dado_de_baja,
            reactivado,
            registrar_pagina_de_roles,
        )
        from obras.asignaciones import (
            asignaciones_de,
            avisar_de_la_baja,
            avisar_de_la_reactivacion,
            avisar_de_las_autorizaciones,
            avisar_del_restablecimiento,
            candidatos_en,
            titulares_de,
        )
        from obras.models import Asignacion

        registrar_fuente_de_asignaciones(asignaciones_de)
        registrar_fuente_de_candidatos(candidatos_en)
        registrar_fuente_de_titulares(titulares_de)

        # Del alta de un usuario y de su ficha (`cuentas`) se llega a sus roles.
        def pagina_de_roles(usuario):
            return reverse("obras:roles_de_usuario", args=[usuario.pk])

        registrar_pagina_de_roles(pagina_de_roles)

        # Dar o quitar un rol, por donde sea (también el admin de Django), borra los permisos
        # leídos en la petición en curso (`cuentas.permisos`).
        post_save.connect(caducar, sender=Asignacion, dispatch_uid="obras_caducar_al_asignar")
        post_delete.connect(caducar, sender=Asignacion, dispatch_uid="obras_caducar_al_quitar")
        # Restablecer una contraseña, dar de baja a quien tiene Dirección, reactivar a quien
        # conserva un rol que autoriza y agregarle una autorización a un rol avisan a dirección
        # (`obras.asignaciones`).
        contrasena_restablecida.connect(
            avisar_del_restablecimiento, dispatch_uid="obras_avisar_del_restablecimiento"
        )
        dado_de_baja.connect(avisar_de_la_baja, dispatch_uid="obras_avisar_de_la_baja")
        reactivado.connect(
            avisar_de_la_reactivacion, dispatch_uid="obras_avisar_de_la_reactivacion"
        )
        autorizaciones_agregadas.connect(
            avisar_de_las_autorizaciones, dispatch_uid="obras_avisar_de_las_autorizaciones"
        )
