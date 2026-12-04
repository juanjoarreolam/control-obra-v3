"""Backend de autenticación que respeta el bloqueo por intentos fallidos."""

from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from cuentas import acceso


class BackendConBloqueo(ModelBackend):
    """ModelBackend que rechaza cualquier entrada bloqueada, también la del admin."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        if acceso.bloqueado(username, acceso.ip_del_cliente(request)):
            # authenticate() deja de probar backends y emite user_login_failed.
            raise PermissionDenied(acceso.MENSAJE_DE_BLOQUEO)
        return super().authenticate(request, username=username, password=password, **kwargs)
