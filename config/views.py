"""Vistas que no pertenecen a ninguna app del dominio."""

from collections import Counter

from django.contrib.auth.decorators import login_not_required
from django.db import DatabaseError, connection
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from config import pendientes
from cuentas.acciones import Accion
from cuentas.permisos import filtrar, puede
from obras.models import Obra


def inicio(request):
    """Los pendientes del usuario y, debajo, sus obras. Los que no son de ninguna obra van primero,
    en la sección «General»; luego, una banda por obra, que liga a ella si el usuario la abre: los
    del administrador le llegan también de las obras donde no tiene rol."""
    por_atender = pendientes.de(request.user)
    sin_obra = [p for p in por_atender if p.obra is None]
    por_obra = Counter(p.obra.pk for p in por_atender if p.obra is not None)
    obras = [
        (obra, por_obra[obra.pk])
        for obra in filtrar(request.user, Accion.VER_OBRA, Obra.objects.all(), campo="pk")
    ]
    contexto = {
        "pendientes": por_atender,
        # La sección sin obra, con la forma de un grupo de `{% regroup %}` para su banda
        # (`_banda_de_grupo.html`: la etiqueta es su `grouper` y la cuenta, su `list`).
        "general": {"grouper": "General", "list": sin_obra},
        "de_las_obras": por_atender[len(sin_obra) :],
        "obras": obras,
        "abiertas": {obra.pk for obra, _ in obras},
        # Sin obras, al administrador se le dice que las administra él, no que pida un rol.
        "administra_obras": puede(request.user, Accion.ADMINISTRAR_OBRAS),
    }
    return render(request, "inicio.html", contexto)


@login_not_required
@require_safe
def salud(request):
    """Health check de Render (render.yaml): la app responde y alcanza la base."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        return HttpResponse("sin base de datos", status=503, content_type="text/plain")
    return HttpResponse("ok", content_type="text/plain")
