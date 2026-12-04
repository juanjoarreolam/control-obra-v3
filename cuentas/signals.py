"""Conecta las señales de `django.contrib.auth` con el registro de intentos, y la de guardar un
rol con los permisos leídos en la petición en curso (`cuentas.permisos.caducar`)."""

from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db.models.signals import post_save
from django.dispatch import receiver

from cuentas import acceso, permisos
from cuentas.models import Rol


@receiver(user_login_failed, dispatch_uid="cuentas_registrar_fallo")
def _registrar_fallo(sender, credentials, request=None, **kwargs):
    acceso.registrar_fallo(credentials.get("username"), acceso.ip_del_cliente(request))


@receiver(user_logged_in, dispatch_uid="cuentas_registrar_exito")
def _registrar_exito(sender, request, user, **kwargs):
    acceso.registrar_exito(user.get_username())


# Cambiar los permisos de un rol, por donde sea (también el admin de Django o `rol.save()`).
post_save.connect(permisos.caducar, sender=Rol, dispatch_uid="cuentas_caducar_al_guardar_un_rol")
