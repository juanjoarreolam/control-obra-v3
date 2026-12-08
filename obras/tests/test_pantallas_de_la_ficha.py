"""La ficha de la obra: sus datos generales (el domicilio y la semana de la obra)."""

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.roles import crear_rol
from obras import ficha
from obras.asignaciones import asignar_rol
from obras.models import DiaDeLaSemana
from obras.tests.utiles import (
    asignar,
    crear_administrador,
    crear_obra,
    crear_usuario,
    nombrar,
)
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

DOMICILIO = "Av. Arboleda 1200, Fracc. Bosques, Durango, Dgo."


def como(client, usuario):
    client.force_login(usuario)
    return client


def datos(domicilio="", inicio=DiaDeLaSemana.LUNES):
    return {"domicilio": domicilio, "inicio_de_semana": inicio}


def test_control_de_obra_captura_el_domicilio_y_cualquiera_con_rol_en_la_obra_lo_consulta(client):
    arboleda = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", arboleda)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, control).post(url, datos(DOMICILIO))

    assert respuesta.status_code == 302
    assert DOMICILIO in como(client, almacenista).get(url).text


def test_la_ficha_se_abre_desde_la_obra_y_el_administrador_desde_la_lista_de_obras(client):
    arboleda = crear_obra()
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    liga = f'href="{reverse("obras:ficha", args=[arboleda.pk])}"'

    assert liga in como(client, almacenista).get(reverse("obras:obra", args=[arboleda.pk])).text
    assert liga in como(client, crear_administrador()).get(reverse("obras:lista")).text


def test_quien_no_tiene_rol_en_la_obra_no_ve_su_ficha(client):
    arboleda = crear_obra(domicilio=DOMICILIO)
    otra = crear_obra("Real del Valle")
    residente_de_otra = crear_usuario("residente")
    asignar(residente_de_otra, "residente", otra)
    url = reverse("obras:ficha", args=[arboleda.pk])

    assert como(client, residente_de_otra).get(url).status_code == 403
    assert como(client, residente_de_otra).post(url, datos("x")).status_code == 403
    arboleda.refresh_from_db()
    assert arboleda.domicilio == DOMICILIO


@pytest.mark.parametrize("clave", ["residente", "compras"])
def test_residente_y_compras_consultan_la_ficha_pero_no_la_editan(client, clave):
    arboleda = crear_obra(domicilio=DOMICILIO)
    usuario = crear_usuario(clave)
    asignar(usuario, clave, arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    pantalla = como(client, usuario).get(url)
    respuesta = client.post(url, datos("Otro domicilio"))

    assert DOMICILIO in pantalla.text
    assert 'name="domicilio"' not in pantalla.text
    assert respuesta.status_code == 403
    arboleda.refresh_from_db()
    assert arboleda.domicilio == DOMICILIO


def test_el_administrador_edita_la_ficha_aunque_no_tenga_rol_en_la_obra(client):
    arboleda = crear_obra()
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(url, datos(DOMICILIO))

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.domicilio == DOMICILIO
    assert client.get(url).status_code == 200


def test_quien_tenga_la_accion_nueva_en_un_rol_propio_edita_la_ficha(client):
    arboleda = crear_obra()
    rol = crear_rol(
        crear_administrador(), nombre="Gerencia de obra", permisos=[Accion.EDITAR_FICHA]
    )
    gerente = crear_usuario("gerente")
    asignar_rol(crear_administrador("otro-admin"), gerente, rol, arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    como(client, gerente).post(url, datos(DOMICILIO))

    arboleda.refresh_from_db()
    assert arboleda.domicilio == DOMICILIO


# La semana de la obra (#213): el día de inicio. Sin día definitivo desde #307.


@pytest.fixture
def con_actividades():
    """Doble de `programa`: el conjunto de pk de las obras con actividades programadas."""
    obras: set[int] = set()
    real = ficha.registrar_usos_de_la_semana(
        "actividades programadas", lambda obra: obra.pk in obras
    )
    yield obras
    ficha.registrar_usos_de_la_semana("actividades programadas", real)


def test_una_obra_nueva_empieza_la_semana_en_lunes():
    arboleda = crear_obra()

    assert arboleda.inicio_de_semana == DiaDeLaSemana.LUNES


def test_control_de_obra_elige_el_dia_de_inicio_en_la_ficha_y_ya_no_el_definitivo(
    client, con_actividades
):
    arboleda = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    pantalla = como(client, control).get(url).text
    respuesta = client.post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    assert 'name="inicio_de_semana"' in pantalla
    assert 'name="dia_definitivo"' not in pantalla and "definitiv" not in pantalla
    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.JUEVES


def test_con_actividades_programadas_el_dia_de_inicio_no_se_cambia(client, con_actividades):
    arboleda = crear_obra()
    con_actividades.add(arboleda.pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(
        url, datos(DOMICILIO, inicio=DiaDeLaSemana.JUEVES)
    )

    assert respuesta.status_code == 200
    assert "la obra ya tiene actividades programadas" in respuesta.text
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.LUNES
    assert arboleda.domicilio == ""


def test_con_actividades_programadas_el_domicilio_si_se_cambia(client, con_actividades):
    arboleda = crear_obra(inicio_de_semana=DiaDeLaSemana.JUEVES)
    con_actividades.add(arboleda.pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(
        url, datos(DOMICILIO, inicio=DiaDeLaSemana.JUEVES)
    )

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.domicilio == DOMICILIO


def test_las_actividades_de_otra_obra_no_impiden_cambiar_el_dia(client, con_actividades):
    arboleda = crear_obra()
    con_actividades.add(crear_obra("Real del Valle").pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    como(client, crear_administrador()).post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.JUEVES


def test_quien_no_edita_la_ficha_ve_el_dia_de_inicio_sin_el_definitivo_y_no_lo_cambia(client):
    arboleda = crear_obra(inicio_de_semana=DiaDeLaSemana.JUEVES)
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    pantalla = como(client, residente).get(url).text
    respuesta = client.post(url, datos(inicio=DiaDeLaSemana.LUNES))

    assert "Jueves" in elemento(pantalla, "[data-ficha-de-la-obra]")
    assert "definitiv" not in pantalla
    assert 'name="inicio_de_semana"' not in pantalla
    assert respuesta.status_code == 403
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.JUEVES


# Con nóminas semanales (#234): `nomina` registra «nóminas semanales» como `programa` registra
# sus actividades; la nómina previa no fija los días.


@pytest.fixture
def con_nominas():
    """Doble de `nomina`: el conjunto de pk de las obras con nóminas semanales."""
    obras: set[int] = set()
    real = ficha.registrar_usos_de_la_semana("nóminas semanales", lambda obra: obra.pk in obras)
    yield obras
    ficha.registrar_usos_de_la_semana("nóminas semanales", real)


def test_con_nominas_semanales_los_dias_no_se_cambian(client, con_actividades, con_nominas):
    arboleda = crear_obra()
    con_nominas.add(arboleda.pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    assert respuesta.status_code == 200
    assert "la obra ya tiene nóminas semanales" in respuesta.text
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.LUNES


def test_con_actividades_y_nominas_el_rechazo_nombra_las_dos(client, con_actividades, con_nominas):
    arboleda = crear_obra()
    con_actividades.add(arboleda.pk)
    con_nominas.add(arboleda.pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    assert "la obra ya tiene actividades programadas y nóminas semanales" in respuesta.text


def test_las_nominas_de_otra_obra_no_impiden_cambiar_los_dias(client, con_actividades, con_nominas):
    arboleda = crear_obra()
    con_nominas.add(crear_obra("Real del Valle").pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.JUEVES


# Con requisición propuesta viva (#409): `compras` la registra como los otros dos usos; con la
# propuesta de verdad se prueba en compras/tests/test_semana_de_la_obra.py.


@pytest.fixture
def con_propuesta():
    """Doble de `compras`: el conjunto de pk de las obras con requisición propuesta viva."""
    obras: set[int] = set()
    nombre = "una requisición propuesta"
    real = ficha.registrar_usos_de_la_semana(nombre, lambda obra: obra.pk in obras)
    yield obras
    ficha.registrar_usos_de_la_semana(nombre, real)


def test_con_los_tres_usos_el_rechazo_los_nombra_todos(
    client, con_actividades, con_nominas, con_propuesta
):
    arboleda = crear_obra()
    con_actividades.add(arboleda.pk)
    con_nominas.add(arboleda.pk)
    con_propuesta.add(arboleda.pk)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(url, datos(inicio=DiaDeLaSemana.JUEVES))

    rechazo = elemento(respuesta.text, "#id_inicio_de_semana_error")
    assert (
        ">No se cambia: la obra ya tiene actividades programadas, nóminas semanales y una "
        "requisición propuesta.<" in rechazo
    )
    arboleda.refresh_from_db()
    assert arboleda.inicio_de_semana == DiaDeLaSemana.LUNES


# El residente de la obra.


def _en_arboleda(clave, usuario, obra):
    nuevo = crear_usuario(usuario)
    asignar(nuevo, clave, obra)
    return nuevo


def test_control_de_obra_elige_al_residente_y_quien_consulta_ve_su_nombre_y_telefono(client):
    arboleda = crear_obra()
    control = _en_arboleda("control-de-obra", "control", arboleda)
    residente = _en_arboleda("residente", "lmora", arboleda)
    nombrar(residente, "Luis", "Mora Paz")
    residente.telefono = "618 555 1212"
    residente.save()
    almacenista = _en_arboleda("almacenista", "almacenista", arboleda)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, control).post(url, datos() | {"residente": residente.pk})

    assert respuesta.status_code == 302
    ficha_leida = elemento(como(client, almacenista).get(url).text, "[data-ficha-de-la-obra]")
    assert "Luis Mora Paz" in ficha_leida
    assert "618 555 1212" in ficha_leida


def test_solo_se_elige_a_quien_captura_el_programa_en_la_obra(client):
    arboleda = crear_obra()
    otra = crear_obra("Real del Valle")
    residente = _en_arboleda("residente", "residente", arboleda)
    de_compras = _en_arboleda("compras", "de-compras", arboleda)
    de_otra = _en_arboleda("residente", "de-otra", otra)
    url = reverse("obras:ficha", args=[arboleda.pk])
    como(client, crear_administrador())

    opciones = elemento(client.get(url).text, "#id_residente")

    assert f'value="{residente.pk}"' in opciones
    assert f'value="{de_compras.pk}"' not in opciones
    assert f'value="{de_otra.pk}"' not in opciones
    assert client.post(url, datos() | {"residente": de_otra.pk}).status_code == 200
    arboleda.refresh_from_db()
    assert arboleda.residente is None


def test_el_residente_que_ya_no_tiene_el_rol_no_estorba_al_guardar_la_ficha(client):
    anterior = crear_usuario("anterior")
    arboleda = crear_obra(residente=anterior)
    url = reverse("obras:ficha", args=[arboleda.pk])

    respuesta = como(client, crear_administrador()).post(
        url, datos(DOMICILIO) | {"residente": anterior.pk}
    )

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert (arboleda.domicilio, arboleda.residente) == (DOMICILIO, anterior)
