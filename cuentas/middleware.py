"""Middleware de cuentas."""

from django.shortcuts import redirect
from django.urls import reverse

from cuentas import permisos


class PermisosDeLaPeticion:
    """Cada petición lee una vez los roles asignados de cada usuario por el que pregunta: abre el
    ámbito de `cuentas.permisos` alrededor de la vista y del pintado de su plantilla (la
    etiqueta del menú pregunta al pintar)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with permisos.ambito():
            return self.get_response(request)


class CambioDeContrasenaObligatorio:
    """Quien entra con una contraseña temporal solo puede cambiarla (o salir)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = request.user
        if usuario.is_authenticated and usuario.debe_cambiar_contrasena:
            permitidas = {reverse("cuentas:cambiar_contrasena"), reverse("cuentas:salir")}
            if request.path not in permitidas:
                return redirect("cuentas:cambiar_contrasena")
        return self.get_response(request)
