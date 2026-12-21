"""Conecta la señal de entrada de `django.contrib.auth` con el registro de intentos, y la de guardar
un rol con los permisos leídos en la petición en curso (`cuentas.permisos.caducar`)."""

from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save
from django.dispatch import receiver

from cuentas import acceso, permisos
from cuentas.models import Rol


@receiver(user_logged_in, dispatch_uid="cuentas_registrar_exito")
def _registrar_exito(sender, request, user, **kwargs):
    # Solo los fallos de la cuenta donde acertó: la de su navegador conocido o la de los
    # desconocidos. Una petición sin cookies (`force_login`) es de un navegador desconocido.
    usuario = user.get_username()
    acceso.registrar_exito(usuario, navegador=acceso.navegador_conocido(request, usuario))


# Cambiar los permisos de un rol, por donde sea (también el admin de Django o `rol.save()`).
post_save.connect(permisos.caducar, sender=Rol, dispatch_uid="cuentas_caducar_al_guardar_un_rol")
