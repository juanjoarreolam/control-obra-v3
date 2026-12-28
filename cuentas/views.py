"""Vistas de cuentas: entrada y salida, y las pantallas de usuarios, roles, contratistas e
historial del administrador."""

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy

from cuentas import acceso, roles, usuarios
from cuentas import historial as historial_de_cambios
from cuentas.acciones import Accion
from cuentas.forms import (
    FormularioDeAlta,
    FormularioDeCambioDeContrasena,
    FormularioDeContratista,
    FormularioDeEntrada,
    FormularioDeRestablecimiento,
    FormularioDeRol,
    FormularioDeUsuario,
)
from cuentas.lo_mostrado import Cambiaron
from cuentas.models import Cambio, Contratista, Rol, Usuario
from cuentas.permisos import exigir, puede


class _Entrar(auth_views.LoginView):
    """Al acertar la contraseña, recuerda el navegador para ese usuario
    (`acceso.recordar_navegador`): desde ahí sus fallos llevan su propia cuenta. Es el único lugar
    que da la cookie; una sesión que ya estaba abierta no la recibe."""

    template_name = "cuentas/entrar.html"
    authentication_form = FormularioDeEntrada
    redirect_authenticated_user = True

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        acceso.recordar_navegador(self.request, respuesta, form.get_user().get_username())
        return respuesta


entrar = _Entrar.as_view()


class _Salir(auth_views.LogoutView):
    """Al salir, pide al navegador olvidar las páginas que guardó, para que «Atrás» no regrese a
    una ya vista. Solo aquí y no `no-store` en cada página: hay capturas que vuelven con «Atrás»
    a lo escrito."""

    def post(self, request, *args, **kwargs):
        respuesta = super().post(request, *args, **kwargs)
        respuesta.headers["Clear-Site-Data"] = '"cache"'
        return respuesta


salir = _Salir.as_view()


class _CambiarContrasena(auth_views.PasswordChangeView):
    form_class = FormularioDeCambioDeContrasena
    template_name = "cuentas/cambiar_contrasena.html"
    success_url = reverse_lazy("inicio")

    def form_valid(self, form):
        respuesta = super().form_valid(form)
        messages.success(self.request, "Contraseña cambiada.")
        return respuesta


cambiar_contrasena = _CambiarContrasena.as_view()


def lista_de_usuarios(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    lista = list(Usuario.objects.all())
    for u in lista:
        u.editable = usuarios.puede_cambiar(request.user, u)
    return render(request, "cuentas/usuarios.html", {"usuarios": lista})


def usuario_nuevo(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    form = FormularioDeAlta(request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = dict(form.cleaned_data)
        try:
            nuevo = usuarios.dar_de_alta(request.user, **datos)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"Usuario {nuevo.username} dado de alta. Falta darle su rol.")
            return redirect(usuarios.pagina_de_roles(nuevo) or "cuentas:usuarios")
    return render(request, "cuentas/usuario_nuevo.html", {"form": form})


def usuario(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    elegido = get_object_or_404(Usuario, pk=pk)
    if not usuarios.puede_cambiar(request.user, elegido):
        return _no_se_puede_cambiar(request)
    form = FormularioDeUsuario(request.POST or None, instance=Usuario.objects.get(pk=pk))
    if request.method == "POST" and form.is_valid():
        try:
            cambio = usuarios.cambiar(
                request.user, elegido, mostrado=form.lo_mostrado(), **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        else:
            if cambio.get("is_active") == [True, False]:
                hecho = f"{elegido.username} quedó dado de baja: ya no puede entrar."
            else:
                hecho = f"Usuario {elegido.username} guardado."
            messages.success(request, hecho)
            return redirect("cuentas:usuarios")
    contexto = {"form": form, "elegido": elegido, "sus_roles": usuarios.pagina_de_roles(elegido)}
    return render(request, "cuentas/usuario.html", contexto)


def restablecer(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    elegido = get_object_or_404(Usuario, pk=pk)
    if not usuarios.puede_cambiar(request.user, elegido):
        return _no_se_puede_cambiar(request)
    form = FormularioDeRestablecimiento(request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuarios.restablecer_contrasena(request.user, elegido, form.cleaned_data["contrasena"])
        messages.success(request, f"Contraseña de {elegido.username} restablecida.")
        return redirect("cuentas:usuarios")
    return render(request, "cuentas/restablecer.html", {"form": form, "elegido": elegido})


def _no_se_puede_cambiar(request):
    messages.error(request, usuarios.SOLO_SUPERUSUARIOS)
    return redirect("cuentas:usuarios")


def lista_de_roles(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    return render(request, "cuentas/roles.html", {"roles": roles.con_sus_modulos()})


def rol_nuevo(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    form = FormularioDeRol(request.POST or None)
    if request.method == "POST" and form.is_valid():
        rol = roles.crear_rol(request.user, **form.cleaned_data)
        messages.success(request, f"Rol {rol} creado.")
        return redirect("cuentas:roles")
    return render(request, "cuentas/rol.html", {"form": form, "rol": None})


def rol(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    elegido = get_object_or_404(Rol, pk=pk)
    form = FormularioDeRol(request.POST or None, rol=elegido)
    if request.method == "POST" and form.is_valid():
        try:
            guardado = roles.cambiar_rol(
                request.user, elegido, mostrado=form.lo_mostrado(), **form.cleaned_data
            )
        except ValidationError as error:
            form.add_error(None, error)
        except Cambiaron as cambiaron:
            form.rechazar(cambiaron)
        else:
            messages.success(request, f"Rol {guardado} guardado.")
            return redirect("cuentas:roles")
    return render(request, "cuentas/rol.html", {"form": form, "rol": elegido})


def historial(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    cambios = Cambio.objects.select_related("quien", "usuario")
    pagina = Paginator(cambios, 100).get_page(request.GET.get("pagina"))
    for cambio in pagina:
        if historial_de_cambios.es_de_un_rol(cambio):
            cambio.titulo = historial_de_cambios.titulo_del_cambio(cambio)
            cambio.listas_por_grupo = historial_de_cambios.permisos_del_cambio(cambio)
        if _ve_sus_cifras(request.user, cambio):
            cambio.cifras = historial_de_cambios.cifras_del_cambio(cambio)
    return render(request, "cuentas/historial.html", {"pagina": pagina})


def _ve_sus_cifras(usuario, cambio: Cambio) -> bool:
    """¿Ve `usuario` las cifras del renglón? Solo si trae montos y dice de qué obra es (su pk), y
    él ve costos en esa obra. Las de quien no las ve no llegan a la plantilla."""
    detalle = cambio.detalle or {}
    obra = detalle.get("obra")
    return (
        "montos" in detalle
        and isinstance(obra, int)
        and not isinstance(obra, bool)
        and puede(usuario, Accion.VER_COSTOS, obra)
    )


def contratistas(request):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    form = FormularioDeContratista(request.POST or None)
    if request.method == "POST" and form.is_valid():
        contratista = form.save()
        messages.success(request, f"Contratista {contratista} dado de alta.")
        return redirect("cuentas:contratistas")
    lista = Contratista.objects.all()
    return render(request, "cuentas/contratistas.html", {"form": form, "contratistas": lista})


def contratista(request, pk):
    exigir(request.user, Accion.ADMINISTRAR_USUARIOS)
    elegido = get_object_or_404(Contratista, pk=pk)
    form = FormularioDeContratista(request.POST or None, instance=elegido)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Contratista {elegido} guardado.")
        return redirect("cuentas:contratistas")
    return render(request, "cuentas/contratista.html", {"form": form, "contratista": elegido})
