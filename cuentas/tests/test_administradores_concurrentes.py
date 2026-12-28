"""Dos cambios a la vez que dejarían la app sin administradores activos: uno se guarda y el otro
se rechaza con «Debe quedar al menos un administrador activo.» (ADR 0002).

`cuentas.usuarios.cambiar` cuenta a los demás administradores activos con ellos bloqueados,
tomados en orden de pk (ADR 0010): el segundo cambio espera al primero y cuenta lo que quedó.
El primero se detiene dentro de su transacción en cuanto registra su cambio en el historial
(`cuentas.historial.registrar`), con sus candados tomados."""

import re
import threading

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from cuentas import historial, usuarios
from cuentas.models import Cambio
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

Usuario = get_user_model()

SIN_PERMISO = {"es_administrador": False}
DESACTIVADO = {"is_active": False}
SIN_SU_PERMISO = "Cambió a beto: Administrador: sí → no."
SIN_ADMINISTRADOR = re.escape("Debe quedar al menos un administrador activo.")


def administrador(nombre):
    return Usuario.objects.create_user(nombre, password="x", es_administrador=True)


def activos():
    return list(
        Usuario.objects.filter(es_administrador=True, is_active=True).values_list(
            "username", flat=True
        )
    )


def cambios():
    return list(Cambio.objects.values_list("descripcion", flat=True))


@pytest.mark.parametrize(
    "a_beto, a_ana",
    [(SIN_PERMISO, SIN_PERMISO), (DESACTIVADO, DESACTIVADO), (SIN_PERMISO, DESACTIVADO)],
    ids=["sin-permiso", "desactivados", "cruzado"],
)
def test_de_dos_cambios_a_la_vez_que_dejarian_cero_administradores_uno_se_rechaza(
    monkeypatch, a_beto, a_ana
):
    ana, beto = administrador("ana"), administrador("beto")

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    primero, segundo = hilos.la_segunda_espera(
        detenida,
        lambda: usuarios.cambiar(ana, beto, **a_beto),
        lambda: usuarios.cambiar(beto, ana, **a_ana),
    )

    assert primero.resultado()  # Ana guardó su cambio a Beto.
    with pytest.raises(ValidationError, match=SIN_ADMINISTRADOR):
        segundo.resultado()
    assert activos() == ["ana"]
    (cambio,) = cambios()
    assert cambio == ("Dio de baja a beto." if a_beto == DESACTIVADO else SIN_SU_PERMISO)


def test_dos_cambios_a_la_vez_toman_los_candados_en_el_mismo_orden_y_los_dos_terminan():
    """La prueba tiene tomada la fila de Ana (la primera por pk) mientras llegan Beto→Ana y luego
    Ana→Beto. Si cada cambio bloqueara primero a quien cambia, Ana→Beto tendría a Beto mientras
    espera a Ana; al soltarla, Beto→Ana (la primera en la fila) tomaría a Ana y esperaría a
    Beto: Postgres abortaría uno por deadlock. En orden de pk, los dos esperan a Ana sin tener
    nada."""
    ana, beto = administrador("ana"), administrador("beto")
    tomada, soltar = threading.Event(), threading.Event()

    def tener_a_ana():
        with transaction.atomic():
            Usuario.objects.select_for_update().get(pk=ana.pk)
            tomada.set()
            soltar.wait(timeout=hilos.PAUSA)

    tiene = hilos.en_otro_hilo(tener_a_ana)
    try:
        assert tomada.wait(timeout=hilos.PAUSA)
        a_ana = hilos.en_otro_hilo(lambda: usuarios.cambiar(beto, ana, **SIN_PERMISO))
        hilos.esperan_un_candado(1)
        a_beto = hilos.en_otro_hilo(lambda: usuarios.cambiar(ana, beto, **SIN_PERMISO))
        hilos.esperan_un_candado(2)
    finally:
        soltar.set()
    tiene.resultado()

    resultados = []
    for hilo in (a_ana, a_beto):
        try:
            resultados.append(bool(hilo.resultado()))
        except ValidationError as error:
            assert error.messages == [usuarios.SIN_ADMINISTRADOR]
            resultados.append(False)
    assert sorted(resultados) == [False, True]
    assert len(activos()) == 1
    assert len(cambios()) == 1


def test_el_candado_de_un_cambio_va_en_una_consulta_por_pk_y_no_detiene_a_las_llaves_foraneas():
    """Lo que hace que dos cambios tomen sus candados en el mismo orden: una sola consulta los
    toma todos, ordenada por pk, que no cambia (sin ese orden irían por el del modelo, el nombre
    de usuario). Y FOR NO KEY UPDATE, solo de las filas de los usuarios."""
    ana = administrador("ana")
    administrador("beto")
    carla = Usuario.objects.create_user("carla", password="x")

    with CaptureQueriesContext(connection) as consultas:
        assert usuarios.cambiar(ana, carla, first_name="Carla")

    (candado,) = [c["sql"] for c in consultas if re.search(r"FOR (NO KEY )?UPDATE", c["sql"])]
    tabla = Usuario._meta.db_table
    assert candado.endswith(f'ORDER BY "{tabla}"."id" ASC FOR NO KEY UPDATE OF "{tabla}"')


def test_restablecer_una_contrasena_y_un_cambio_a_la_vez_no_se_traban(monkeypatch):
    """Ana restablece la contraseña de Beto (la fila de Beto ya actualizada, sin confirmar)
    mientras llega un cambio a Carla, que no es administradora: toma a Ana y espera a Beto. Al
    confirmar, la llave foránea del historial (quién lo hizo) pide la fila de Ana. Si el candado
    del cambio chocara con las llaves foráneas (FOR UPDATE), cada uno esperaría al otro y
    Postgres abortaría uno por deadlock; como no choca (FOR NO KEY UPDATE), los dos terminan."""
    ana, beto = administrador("ana"), administrador("beto")
    carla = Usuario.objects.create_user("carla", password="x")
    assert ana.pk < beto.pk  # el cambio toma a Ana antes de esperar a Beto

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    restablece, cambia = hilos.la_segunda_espera(
        detenida,
        lambda: usuarios.restablecer_contrasena(ana, beto, "Temporal-12345"),
        lambda: usuarios.cambiar(ana, carla, first_name="Carla"),
    )

    restablece.resultado()
    assert cambia.resultado() == {"first_name": ["", "Carla"]}
    beto.refresh_from_db()
    assert beto.check_password("Temporal-12345")
    assert beto.debe_cambiar_contrasena
    assert Usuario.objects.get(pk=carla.pk).first_name == "Carla"
    assert sorted(cambios()) == [
        "Cambió a carla: Nombre: (vacío) → Carla.",
        "Restableció la contraseña de beto.",
    ]


def test_con_un_tercer_administrador_los_dos_cambios_a_la_vez_se_guardan(monkeypatch):
    ana, beto = administrador("ana"), administrador("beto")
    administrador("carla")

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    primero = hilos.en_otro_hilo(lambda: usuarios.cambiar(ana, beto, **SIN_PERMISO))
    detenida.esperar()
    segundo = hilos.en_otro_hilo(lambda: usuarios.cambiar(beto, ana, **SIN_PERMISO))
    detenida.soltar()

    assert primero.resultado() == {"es_administrador": [True, False]}
    assert segundo.resultado() == {"es_administrador": [True, False]}
    assert activos() == ["carla"]
    assert len(cambios()) == 2


def test_uno_por_uno_el_segundo_cambio_que_dejaria_cero_administradores_se_rechaza():
    ana, beto = administrador("ana"), administrador("beto")

    assert usuarios.cambiar(ana, beto, **SIN_PERMISO) == {"es_administrador": [True, False]}
    with pytest.raises(ValidationError, match=SIN_ADMINISTRADOR):
        usuarios.cambiar(ana, ana, **SIN_PERMISO)

    assert activos() == ["ana"]
    (cambio,) = cambios()
    assert cambio == SIN_SU_PERMISO


def test_quien_recibe_el_permiso_mientras_otro_cambio_espera_cuenta_como_administrador(
    monkeypatch,
):
    """Ana, la única administradora, le da el permiso a Carla y, antes de que confirme, llega el
    cambio con que Ana se lo quita a sí misma: espera su fila. Su candado toma lo que había al
    empezar (solo a Ana), pero cuenta después, con otra consulta, y ya ve a Carla: se guarda.
    Contar las filas del candado lo rechazaría aunque Carla ya es administradora."""
    ana = administrador("ana")
    carla = Usuario.objects.create_user("carla", password="x")

    detenida = hilos.detener(monkeypatch, historial, "registrar")
    da, quita = hilos.la_segunda_espera(
        detenida,
        lambda: usuarios.cambiar(ana, carla, es_administrador=True),
        lambda: usuarios.cambiar(ana, ana, **SIN_PERMISO),
    )

    assert da.resultado() == {"es_administrador": [False, True]}
    assert quita.resultado() == {"es_administrador": [True, False]}
    assert activos() == ["carla"]
    assert len(cambios()) == 2
