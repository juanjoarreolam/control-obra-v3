"""El aviso diario de obra sin programa (#214): si la semana siguiente a la en curso o la de
después no tienen ninguna actividad, avisa a quienes capturan el programa, a control de obra y a
dirección; el nuevo reemplaza al anterior sin leer. Hoy es el martes 20/10/2026 (`conftest`)."""

import io

import pytest
from django.core.management import call_command
from django.urls import reverse

from compras.tests.utiles import arboleda
from obras import avisos
from obras.models import Aviso, AvisoRecibido
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
    enlaces_de_la_bandeja,
)
from presupuesto.tests.utiles import modificado_en_opus, publicar_sintetico
from programa.avisos import avisar_sin_programa
from programa.tests.utiles import programar

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    """Arboleda con residente, compras y dirección (de `arboleda`), su control de obra y un
    almacenista."""
    obra = arboleda()
    obra.almacenista = crear_usuario("almacenista")
    asignar(obra.almacenista, "almacenista", obra.obra)
    obra.control = obra.obra.asignaciones.get(rol__clave="control-de-obra").usuario
    return obra


def _textos(usuario) -> list[str]:
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


def _autoriza(obra, nombre, *permisos):
    """Un usuario con un rol configurado que autoriza pedidos en `obra`, más esos permisos."""
    admin = crear_administrador(f"admin-{nombre}")
    return con_rol(admin, crear_usuario(nombre), obra, "pedidos.autorizar", *permisos)


@pytest.fixture
def configurados(g):
    """Dos roles configurados que autorizan pedidos en Arboleda: uno sin ver el programa y otro
    que también lo ve."""
    sin_programa = _autoriza(g.obra, "autoriza")
    con_programa = _autoriza(g.obra, "autoriza-y-ve", "programa.ver")
    return sin_programa, con_programa


def test_una_obra_sin_programa_avisa_a_residente_control_de_obra_y_direccion(g):
    (aviso,) = avisar_sin_programa()

    texto = "Falta el programa semanal de las semanas del 26/10/2026 y del 02/11/2026."
    for usuario in (g.residente, g.control, g.direccion):
        assert _textos(usuario) == [texto]
    assert _textos(g.compras) == _textos(g.almacenista) == []
    assert aviso.enlace == reverse("programa:obra", args=[g.obra.pk])
    assert aviso.de is None
    # Los roles de serie abren el programa: a todos les llega con su liga.
    for usuario in (g.residente, g.control, g.direccion):
        assert enlaces_de_la_bandeja(usuario) == [aviso.enlace]


def test_liga_al_programa_solo_a_quien_lo_abre(client, g, configurados):
    sin_programa, con_programa = configurados

    avisar_sin_programa()

    texto = "Falta el programa semanal de las semanas del 26/10/2026 y del 02/11/2026."
    assert _textos(sin_programa) == _textos(con_programa) == [texto]
    assert enlaces_de_la_bandeja(sin_programa) == [""]
    liga = reverse("programa:obra", args=[g.obra.pk])
    assert enlaces_de_la_bandeja(con_programa) == [liga]
    client.force_login(con_programa)
    assert client.get(liga).status_code == 200
    client.force_login(sin_programa)
    assert client.get(liga).status_code == 403


def test_dos_veces_el_mismo_dia_deja_uno_sin_leer_con_liga_o_sin_ella(g, configurados):
    sin_programa, con_programa = configurados

    avisar_sin_programa()
    avisar_sin_programa()

    for usuario in (sin_programa, con_programa, g.residente):
        assert avisos.sin_leer(usuario) == 1
    assert enlaces_de_la_bandeja(sin_programa) == [""]
    assert enlaces_de_la_bandeja(con_programa) == [reverse("programa:obra", args=[g.obra.pk])]


def test_con_programa_se_retira_el_sin_leer_con_liga_o_sin_ella(g, configurados):
    sin_programa, con_programa = configurados
    otro_sin_programa = _autoriza(g.obra, "autoriza-2")
    avisar_sin_programa()
    avisos.marcar_leidos(otro_sin_programa)
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    programar(g.residente, g.obra, g.cimentacion(2), 2, 50)

    assert avisar_sin_programa() == []

    for usuario in (sin_programa, con_programa, g.residente):
        assert _textos(usuario) == []
    assert len(_textos(otro_sin_programa)) == 1 and avisos.sin_leer(otro_sin_programa) == 0


def test_correrlo_dos_veces_deja_un_solo_aviso_sin_leer_por_usuario(g):
    avisar_sin_programa()
    avisar_sin_programa()

    assert Aviso.objects.count() == 1
    for usuario in (g.residente, g.control, g.direccion):
        assert avisos.sin_leer(usuario) == 1


def test_lo_ya_leido_se_queda_y_el_nuevo_llega(g):
    avisar_sin_programa()
    avisos.marcar_leidos(g.residente)

    avisar_sin_programa()

    assert len(_textos(g.residente)) == 2
    assert avisos.sin_leer(g.residente) == avisos.sin_leer(g.control) == 1


def test_con_actividades_en_las_dos_semanas_no_avisa(g):
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    programar(g.residente, g.obra, g.cimentacion(2), 2, 50)

    assert avisar_sin_programa() == []
    assert not AvisoRecibido.objects.exists()


def test_cuando_ya_tiene_programa_se_retira_el_aviso_sin_leer_y_lo_leido_se_queda(g):
    avisar_sin_programa()
    avisos.marcar_leidos(g.control)
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    programar(g.residente, g.obra, g.cimentacion(2), 2, 50)

    assert avisar_sin_programa() == []

    for usuario in (g.residente, g.direccion):
        assert _textos(usuario) == []
    assert len(_textos(g.control)) == 1 and avisos.sin_leer(g.control) == 0


def test_falta_solo_la_semana_de_despues(g):
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    programar(g.residente, g.obra, g.muros(1), 3, 50)  # la tercera no cuenta

    (aviso,) = avisar_sin_programa()

    assert aviso.texto == "Falta el programa semanal de la semana del 02/11/2026."


def test_las_actividades_retiradas_no_cuentan(g):
    programar(g.residente, g.obra, g.muros(3), 1, 25)
    programar(g.residente, g.obra, g.muros(3), 2, 50)
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    (aviso,) = avisar_sin_programa()

    assert "26/10/2026 y del 02/11/2026" in aviso.texto


def test_una_obra_sin_partidas_de_control_no_se_avisa():
    crear_obra("Sin presupuesto")
    arboleda(obra="Sin partidas", con_partidas=False)

    assert avisar_sin_programa() == []


def test_el_comando_lo_corre(g):
    salida = io.StringIO()

    call_command("avisar_sin_programa", stdout=salida)
    call_command("avisar_sin_programa", stdout=salida)

    assert salida.getvalue().count("Bosques Arboleda: Falta el programa semanal") == 2
    assert avisos.sin_leer(g.residente) == 1


def test_el_aviso_diario_lee_los_roles_de_hoy_en_cada_corrida_del_mismo_proceso(g):
    """Fuera de una petición no hay memoria de los permisos (spec #702): quien gana el rol entre
    una corrida y otra recibe el aviso de la segunda."""
    nuevo = crear_usuario("control-nuevo")
    avisar_sin_programa()
    assert _textos(nuevo) == []

    asignar(nuevo, "control-de-obra", g.obra)
    (aviso,) = avisar_sin_programa()

    assert _textos(nuevo) == [aviso.texto]
    assert _textos(g.control) == [aviso.texto]  # control: el de antes lo sigue teniendo, uno
