"""Vistas de mentira para `config.cortes`: las que tardan de más antes de guardar o de consultar."""

import time
from functools import partial

from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.http import HttpResponse
from django.urls import path

from archivos import turno


def _tardar(request) -> None:
    time.sleep(float(request.GET.get("tarda", 0)))


@login_not_required
def guarda_y_confirma(request):
    """Ya no consulta nada después de tardar: solo falta confirmar la transacción."""
    with transaction.atomic():
        Group.objects.create(name="en la transacción")
        _tardar(request)
    return HttpResponse("guardado")


@login_not_required
def guarda_dos_veces(request):
    Group.objects.create(name="antes")
    _tardar(request)
    Group.objects.create(name="después")
    return HttpResponse("guardado")


@login_not_required
def lee_tarde(request):
    _tardar(request)
    return HttpResponse(str(Group.objects.count()))


def _avisar_tarde(request):
    _tardar(request)
    Group.objects.create(name="el aviso")


@login_not_required
def avisa_despues_de_confirmar(request):
    with transaction.atomic():
        Group.objects.create(name="lo publicado")
        transaction.on_commit(partial(_avisar_tarde, request))
    return HttpResponse("publicado")


@login_not_required
def solo_la_sesion(request):
    request.session["visto"] = True
    _tardar(request)
    return HttpResponse("visto")


def _confirma():
    with transaction.atomic():
        Group.objects.create(name="confirmado")


def _deshace():
    with transaction.atomic():
        Group.objects.create(name="deshecho")
        transaction.set_rollback(True)


def _suelta():
    Group.objects.create(name="suelto")


@login_not_required
def lee_tarde_con_candado(request):
    {"confirma": _confirma, "deshace": _deshace, "suelta": _suelta}[request.GET["antes"]]()
    _tardar(request)
    with transaction.atomic():
        cuantos = len(Group.objects.select_for_update())
    return HttpResponse(str(cuantos))


@login_not_required
def lo_corta_postgres(request):
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = '50ms'")
        cursor.execute("SELECT pg_sleep(5)")
    return HttpResponse("terminó")


@login_not_required
def pesada(request):
    with turno.de_uno_en_uno():
        return HttpResponse("hecho")


urlpatterns = [
    path("guarda-y-confirma/", guarda_y_confirma),
    path("guarda-dos-veces/", guarda_dos_veces),
    path("lee-tarde/", lee_tarde),
    path("lee-tarde-con-candado/", lee_tarde_con_candado),
    path("avisa-despues-de-confirmar/", avisa_despues_de_confirmar),
    path("solo-la-sesion/", solo_la_sesion),
    path("lo-corta-postgres/", lo_corta_postgres),
    path("pesada/", pesada),
]
