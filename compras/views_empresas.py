"""Pantallas de las empresas del grupo, solo del administrador (`ADMINISTRAR_EMPRESAS`).

    lista_de_empresas -> las razones sociales y el alta (con su uso habitual del CFDI)
    empresa           -> sus datos, su logo y su firma de autorización
    logo_de_la_empresa, quitar_el_logo
    subida_del_logo   -> la URL firmada para subir el logo (static/js/adjunto.js)
    firma_de_la_empresa, quitar_la_firma
    subida_de_la_firma

El logo y la firma se suben directo al bucket con `archivos` y se capturan en la pantalla de la
empresa ya dada de alta: la ficha de la subida necesita la empresa. La pantalla muestra la copia
reducida que imprimen los PDF.
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

import archivos
from compras import empresas
from compras.forms_pedidos import FormularioDeEmpresa, FormularioDeFirma, FormularioDeLogo
from compras.models import Empresa
from cuentas.acciones import Accion
from cuentas.permisos import exigir

# Los que el formulario de la empresa captura y `empresas.dar_de_alta` y `cambiar` reciben.
_DATOS_DE_LA_EMPRESA = ("nombre", "clave", "rfc", "domicilio", "uso_del_cfdi")


def lista_de_empresas(request):
    exigir(request.user, Accion.ADMINISTRAR_EMPRESAS)
    form = FormularioDeEmpresa(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            empresa = empresas.dar_de_alta(request.user, **_datos_de_empresa(form))
        except empresas.EmpresaRechazada as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{empresa} dada de alta.")
            return redirect("compras:empresas")
    return render(request, "compras/empresas.html", {"empresas": empresas.todas(), "form": form})


def empresa(request, pk):
    elegida = _elegida(request, pk)
    form = _formulario_de_datos(elegida, request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = _datos_de_empresa(form)
        try:
            empresas.cambiar(request.user, elegida, datos.pop("nombre"), **datos)
        except empresas.EmpresaRechazada as error:
            form.add_error(error.campo, str(error))
        else:
            messages.success(request, f"{elegida} guardada.")
            return redirect("compras:empresas")
    return _pantalla(request, elegida, form=form)


@require_POST
def logo_de_la_empresa(request, pk):
    elegida = _elegida(request, pk)
    form = FormularioDeLogo(request.POST)
    if form.is_valid():
        try:
            empresas.poner_logo(request.user, elegida, form.cleaned_data["logo"])
        except empresas.EmpresaRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Logo de {elegida} guardado.")
            return redirect("compras:empresa", elegida.pk)
    return _pantalla(request, elegida, form_del_logo=form)


@require_POST
def quitar_el_logo(request, pk):
    elegida = _elegida(request, pk)
    empresas.quitar_logo(request.user, elegida)
    messages.success(request, f"{elegida} quedó sin logo: sus PDF llevan la razón social.")
    return redirect("compras:empresa", elegida.pk)


@require_POST
def subida_del_logo(request, pk):
    """La ficha solo sirve para el logo de esta empresa."""
    elegida = _elegida(request, pk)
    return _subida(request, empresas.prefijo_del_logo(elegida), empresas.LOGOS)


@require_POST
def firma_de_la_empresa(request, pk):
    elegida = _elegida(request, pk)
    form = FormularioDeFirma(request.POST)
    if form.is_valid():
        datos = form.cleaned_data
        try:
            empresas.guardar_firma(
                request.user,
                elegida,
                cargo=datos["cargo"],
                nombre=datos["nombre"],
                ficha=datos["firma"],
            )
        except empresas.EmpresaRechazada as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, f"Firma de autorización de {elegida} guardada.")
            return redirect("compras:empresa", elegida.pk)
    return _pantalla(request, elegida, form_de_la_firma=form)


@require_POST
def quitar_la_firma(request, pk):
    elegida = _elegida(request, pk)
    empresas.quitar_firma(request.user, elegida)
    messages.success(request, f"{elegida} quedó sin firma: sus pedidos nuevos salen sin ella.")
    return redirect("compras:empresa", elegida.pk)


@require_POST
def subida_de_la_firma(request, pk):
    """La ficha solo sirve para la firma de esta empresa."""
    elegida = _elegida(request, pk)
    return _subida(request, empresas.prefijo_de_la_firma(elegida), archivos.FIRMAS)


def _elegida(request, pk) -> Empresa:
    exigir(request.user, Accion.ADMINISTRAR_EMPRESAS)
    return get_object_or_404(Empresa, pk=pk)


def _formulario_de_datos(elegida: Empresa, datos=None) -> FormularioDeEmpresa:
    return FormularioDeEmpresa(
        datos, initial={campo: getattr(elegida, campo) for campo in _DATOS_DE_LA_EMPRESA}
    )


def _pantalla(request, elegida: Empresa, *, form=None, form_del_logo=None, form_de_la_firma=None):
    """La pantalla con sus formularios; el que llega es el que se envió, con sus errores."""
    if form_de_la_firma is None:
        form_de_la_firma = FormularioDeFirma(
            initial={"cargo": elegida.cargo_de_la_firma, "nombre": elegida.nombre_de_la_firma}
        )
    contexto = {
        "empresa": elegida,
        "form": _formulario_de_datos(elegida) if form is None else form,
        "form_del_logo": FormularioDeLogo() if form_del_logo is None else form_del_logo,
        "form_de_la_firma": form_de_la_firma,
        "logo": _url_para_verla(elegida.logo),
        "firma": _url_para_verla(elegida.firma),
    }
    return render(request, "compras/empresa.html", contexto)


def _url_para_verla(clave: str) -> str:
    """La URL para ver la imagen; vacía si no la hay o si el bucket no responde (la pantalla lo
    dice)."""
    if not clave:
        return ""
    try:
        return archivos.url(clave)
    except archivos.ArchivoRechazado:
        return ""


def _subida(request, prefijo: str, formato: archivos.Formato) -> JsonResponse:
    """Para static/js/adjunto.js: la URL firmada para subir la imagen y la vista de lo subido. Si
    el bucket falla, 503 con el mensaje."""
    try:
        tamano = int(request.POST.get("tamano", ""))
    except ValueError:
        tamano = 0
    try:
        hecha = archivos.subida(prefijo, request.POST.get("tipo", ""), tamano, formato=formato)
        vista = archivos.url(hecha.clave)
    except archivos.ArchivoRechazado as error:
        estado = 503 if isinstance(error, archivos.AlmacenamientoNoDisponible) else 400
        return JsonResponse({"error": str(error)}, status=estado)
    return JsonResponse(
        {"url": hecha.url, "cabeceras": hecha.cabeceras, "ficha": hecha.ficha, "ver": vista}
    )


def _datos_de_empresa(form) -> dict:
    return {campo: form.cleaned_data[campo] for campo in _DATOS_DE_LA_EMPRESA}
