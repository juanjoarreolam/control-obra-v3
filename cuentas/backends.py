"""Backend de autenticación que respeta el bloqueo por intentos fallidos."""

from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

from cuentas import acceso


class BackendConBloqueo(ModelBackend):
    """ModelBackend que rechaza cualquier entrada bloqueada, también la del admin.

    Anota el intento antes de revisar la contraseña y lo borra si acierta, o si la base falla antes
    de que la revisión conteste (`cuentas.acceso`), en la cuenta del navegador de la petición si
    ese usuario ya entró desde él. Si ya hay bloqueo, lo deja dicho en la petición
    (`entrada_bloqueada`) para quien pinta el error. Sin petición, el navegador es desconocido."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        intento = acceso.anotar_intento(
            username,
            acceso.ip_del_cliente(request),
            navegador=acceso.navegador_conocido(request, username),
        )
        if intento is None:
            if request is not None:
                request.entrada_bloqueada = True
            # authenticate() deja de probar backends.
            raise PermissionDenied(acceso.MENSAJE_DE_BLOQUEO)
        with acceso.revision(intento):
            usuario = super().authenticate(request, username=username, password=password, **kwargs)
        if usuario is not None:
            acceso.borrar_intento(intento)
        return usuario
