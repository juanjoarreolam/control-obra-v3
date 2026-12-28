"""Middleware de cuentas."""

from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from cuentas import enlaces, permisos


class PermisosDeLaPeticion:
    """Cada petición lee una vez los roles asignados de cada usuario por el que pregunta: abre el
    ámbito de `cuentas.permisos` alrededor de la vista y del pintado de su plantilla (la
    etiqueta del menú pregunta al pintar)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        with permisos.ambito():
            return self.get_response(request)


class SesionObligatoria(LoginRequiredMiddleware):
    """Toda vista pide sesión salvo las marcadas con `@login_not_required`. Sin ella, a la entrada,
    que después lleva a la página donde se estaba: la que se abría o, si se enviaba algo, la que
    tenía el botón (la ruta del botón suele contestar solo a POST). A lo que pide htmx, que cambia
    un pedazo de la página, le dice que lleve a la entrada la página completa."""

    def handle_no_permission(self, request, view_func):
        por_htmx = request.headers.get("HX-Request") == "true"
        if not por_htmx and request.method in ("GET", "HEAD"):
            return super().handle_no_permission(request, view_func)
        estaba_en = request.headers.get("HX-Current-URL" if por_htmx else "Referer", "")
        entrada = redirect_to_login(
            enlaces.de_la_app(request, estaba_en) or reverse("inicio"),
            self.get_login_url(view_func),
            self.get_redirect_field_name(view_func),
        )
        return HttpResponse(headers={"HX-Redirect": entrada.url}) if por_htmx else entrada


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
