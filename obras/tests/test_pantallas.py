"""Pantallas de obras y de roles por usuario."""

from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.models import Cambio, Rol
from cuentas.permisos import puede
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol, quitar_rol
from obras.models import Asignacion, Obra
from obras.tests.utiles import (
    asignar,
    crear_administrador,
    crear_obra,
    crear_usuario,
)
from tests.elementos import elegida, elemento, elementos, etiqueta, mensajes, opciones

pytestmark = pytest.mark.django_db

UMBRAL = Decimal("987654.32")


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def como_admin(client, admin):
    client.force_login(admin)
    return client


def como(client, usuario):
    client.force_login(usuario)
    return client


def test_un_residente_asignado_solo_a_arboleda_solo_ve_arboleda(client):
    arboleda = crear_obra("Bosques Arboleda")
    otra = crear_obra("Real del Valle")
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    como(client, residente)

    lista = client.get(reverse("obras:lista")).text

    renglon = elemento(lista, f"[data-obra={arboleda.pk}]")
    assert f'href="{reverse("obras:obra", args=[arboleda.pk])}">Bosques Arboleda</a>' in renglon
    assert "Real del Valle" not in lista
    assert client.get(reverse("obras:obra", args=[arboleda.pk])).status_code == 200
    assert client.get(reverse("obras:obra", args=[otra.pk])).status_code == 403


def test_quien_no_debe_ver_montos_no_ve_el_umbral_de_la_obra(client):
    arboleda = crear_obra(umbral_de_autorizacion=UMBRAL)
    directora = crear_usuario("directora")
    asignar(directora, "direccion", arboleda)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", arboleda)
    url = reverse("obras:obra", args=[arboleda.pk])

    assert muestra_monto(como(client, directora).get(url), UMBRAL)
    assert not muestra_monto(como(client, almacenista).get(url), UMBRAL)
    assert not muestra_monto(client.get(reverse("obras:lista")), UMBRAL)


def test_el_administrador_da_de_alta_y_edita_obras(como_admin, client):
    respuesta = como_admin.post(
        reverse("obras:nueva"),
        {
            "nombre": "Bosques Arboleda",
            "fecha_de_corte": "2026-10-01",
            "umbral_de_autorizacion": "50000",
        },
    )
    assert respuesta.status_code == 302
    obra = Obra.objects.get(nombre="Bosques Arboleda")
    assert mensajes(como_admin.get(respuesta.url).text) == [
        "Obra Bosques Arboleda dada de alta. Sigue: publicar su presupuesto y dar los roles."
    ]

    como_admin.post(
        reverse("obras:editar", args=[obra.pk]),
        {
            "nombre": "Bosques Arboleda",
            "fecha_de_corte": "2026-10-01",
            "umbral_de_autorizacion": "75000",
        },
    )

    obra.refresh_from_db()
    assert obra.umbral_de_autorizacion == Decimal("75000")
    lista = como_admin.get(reverse("obras:lista")).text  # con los avisos de alta y edición
    renglon = elemento(lista, f"[data-obra={obra.pk}]")
    assert "Bosques Arboleda" in renglon
    assert f'href="{reverse("obras:editar", args=[obra.pk])}"' in renglon

    como(client, crear_usuario("residente"))
    assert client.get(reverse("obras:nueva")).status_code == 403
    assert client.get(reverse("obras:editar", args=[obra.pk])).status_code == 403


def test_del_alta_de_un_usuario_se_pasa_a_darle_su_rol(como_admin):
    rol = Rol.objects.get(clave="residente")

    alta = como_admin.post(
        reverse("cuentas:usuario_nuevo"),
        {"username": "jperez", "contrasena": "temporal-de-obra-31"},
        follow=True,
    )

    nuevo = get_user_model().objects.get(username="jperez")
    sus_roles = reverse("obras:roles_de_usuario", args=[nuevo.pk])
    assert alta.redirect_chain == [(sus_roles, 302)]
    assert mensajes(alta.text) == ["Usuario jperez dado de alta. Falta darle su rol."]
    assert f'<option value="{rol.pk}">Residente</option>' in elemento(alta.text, "#id_rol")


def test_de_la_ficha_de_un_usuario_se_llega_a_sus_roles(como_admin):
    residente, otra = crear_usuario("residente"), crear_usuario("otra")

    for usuario in (residente, otra):
        ficha = como_admin.get(reverse("cuentas:usuario", args=[usuario.pk])).text
        sus_roles = reverse("obras:roles_de_usuario", args=[usuario.pk])
        assert f'href="{sus_roles}"' in etiqueta(ficha, "[data-sus-roles]")


def test_la_lista_de_obras_lleva_a_publicar_a_quien_publica_aunque_no_tenga_rol(client, admin):
    arboleda, otra = crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")
    directora = crear_usuario("directora")
    asignar(directora, "direccion", arboleda)

    def en_la_lista(usuario, obra):
        return elemento(
            como(client, usuario).get(reverse("obras:lista")).text, f"[data-obra={obra.pk}]"
        )

    for obra in (arboleda, otra):
        publicar = f'href="{reverse("presupuesto:subir", args=[obra.pk])}">Publicar versión</a>'
        assert publicar in en_la_lista(admin, obra)
        assert client.get(reverse("presupuesto:subir", args=[obra.pk])).status_code == 200
    # Dirección ve su obra, sin la liga: no publica.
    de_la_directora = en_la_lista(directora, arboleda)
    assert reverse("obras:obra", args=[arboleda.pk]) in de_la_directora
    assert "Publicar versión" not in de_la_directora


def test_el_administrador_asigna_y_quita_roles_y_queda_en_el_historial(como_admin, admin):
    arboleda = crear_obra()
    residente = crear_usuario("residente")
    rol = Rol.objects.get(clave="residente")
    url = reverse("obras:roles_de_usuario", args=[residente.pk])

    como_admin.post(url, {"rol": rol.pk, "obra": arboleda.pk})

    assert puede(residente, Accion.EDITAR_REQUISICIONES, arboleda)
    cambio = Cambio.objects.first()
    assert (cambio.quien, cambio.usuario) == (admin, residente)
    assert cambio.descripcion == "Dio a residente el rol Residente en Bosques Arboleda."
    en_arboleda = elemento(como_admin.get(url).text, f"[data-obra-de-la-asignacion={arboleda.pk}]")
    assert "Bosques Arboleda" in en_arboleda and "Residente" in en_arboleda

    asignacion = Asignacion.objects.get(usuario=residente)
    como_admin.post(reverse("obras:quitar_rol", args=[asignacion.pk]))

    assert not puede(residente, Accion.EDITAR_REQUISICIONES, arboleda)
    assert Cambio.objects.first().descripcion == (
        "Quitó a residente el rol Residente en Bosques Arboleda."
    )


def test_un_rol_en_todas_las_obras_se_elige_a_proposito(como_admin):
    directora = crear_usuario("directora")
    rol = Rol.objects.get(clave="direccion")
    url = reverse("obras:roles_de_usuario", args=[directora.pk])

    sin_obra = como_admin.post(url, {"rol": rol.pk, "obra": ""})

    assert sin_obra.status_code == 200
    assert elementos(sin_obra.text, "#id_obra_error")
    assert not directora.asignaciones.exists()

    como_admin.post(url, {"rol": rol.pk, "obra": "todas"})

    assert puede(directora, Accion.VER_COSTOS, crear_obra("Obra futura"))
    assert "todas las obras" in Cambio.objects.first().descripcion


def test_dar_un_rol_abre_sin_obra_elegida_y_ofrece_todas_y_cada_una(como_admin):
    arboleda, otra = crear_obra("Bosques Arboleda"), crear_obra("Real del Valle")
    residente = crear_usuario("residente")

    pagina = como_admin.get(reverse("obras:roles_de_usuario", args=[residente.pk])).text

    campo = elemento(pagina, "#id_obra")
    assert elegida(campo) == ""
    assert opciones(campo) == [
        ("", "Elige una obra"),
        ("todas", "Todas las obras (incluidas las futuras)"),
        (str(arboleda.pk), "Bosques Arboleda"),
        (str(otra.pk), "Real del Valle"),
    ]


def test_al_dar_un_rol_dice_cual_y_en_donde_tambien_si_ya_lo_tenia(como_admin):
    arboleda = crear_obra("Bosques Arboleda")
    residente = crear_usuario("vero.prueba")
    rol = Rol.objects.get(clave="residente")
    url = reverse("obras:roles_de_usuario", args=[residente.pk])

    def dar(obra):
        respuesta = como_admin.post(url, {"rol": rol.pk, "obra": obra}, follow=True)
        return mensajes(respuesta.text)

    en_arboleda = ["vero.prueba ya es Residente en Bosques Arboleda."]
    assert dar(arboleda.pk) == en_arboleda
    assert dar(arboleda.pk) == en_arboleda
    assert dar("todas") == ["vero.prueba ya es Residente en todas las obras, también las futuras."]


def test_asignar_el_mismo_rol_dos_veces_no_duplica(como_admin):
    arboleda = crear_obra()
    residente = crear_usuario("residente")
    rol = Rol.objects.get(clave="residente")
    url = reverse("obras:roles_de_usuario", args=[residente.pk])

    como_admin.post(url, {"rol": rol.pk, "obra": arboleda.pk})
    como_admin.post(url, {"rol": rol.pk, "obra": arboleda.pk})

    assert Asignacion.objects.filter(usuario=residente).count() == 1


def test_solo_el_administrador_asigna_roles(client):
    arboleda = crear_obra()
    residente = crear_usuario("residente")
    asignacion = asignar(residente, "residente", arboleda)
    direccion = Rol.objects.get(clave="direccion")
    url = reverse("obras:roles_de_usuario", args=[residente.pk])
    como(client, residente)

    assert client.get(reverse("obras:roles")).status_code == 403
    assert client.get(url).status_code == 403
    assert client.post(url, {"rol": direccion.pk, "obra": arboleda.pk}).status_code == 403
    assert client.post(reverse("obras:quitar_rol", args=[asignacion.pk])).status_code == 403
    assert list(Asignacion.objects.filter(usuario=residente)) == [asignacion]


# A un superusuario y a un usuario staff, sus roles también se los cambia solo un superusuario: la
# regla de `cuentas.usuarios` (ADR 0004).

TECNICOS = [{"is_superuser": True}, {"is_staff": True}]
SOLO_SUPERUSUARIOS = "solo los cambia un superusuario"


@pytest.mark.parametrize("tecnico", TECNICOS, ids=["superusuario", "staff"])
def test_un_administrador_no_da_ni_quita_roles_a_un_superusuario_ni_a_staff(como_admin, tecnico):
    arboleda = crear_obra()
    soporte = crear_usuario("soporte", **tecnico)
    residente = crear_usuario("residente")
    # Directo, porque el administrador no puede dárselo.
    suya = Asignacion.objects.create(usuario=soporte, rol=Rol.objects.get(clave="direccion"))
    del_residente = asignar(residente, "residente", arboleda)
    almacenista = Rol.objects.get(clave="almacenista")
    antes = Cambio.objects.count()
    url = reverse("obras:roles_de_usuario", args=[soporte.pk])

    da = como_admin.post(url, {"rol": almacenista.pk, "obra": arboleda.pk}, follow=True)
    quita = como_admin.post(reverse("obras:quitar_rol", args=[suya.pk]), follow=True)

    for respuesta in (da, quita):
        assert respuesta.redirect_chain == [(url, 302)]
        assert SOLO_SUPERUSUARIOS in elemento(respuesta.text, "[data-mensajes]")
    assert list(soporte.asignaciones.all()) == [suya]
    assert Cambio.objects.count() == antes

    # Control: al residente sí se los da y se los quita.
    url = reverse("obras:roles_de_usuario", args=[residente.pk])
    como_admin.post(url, {"rol": almacenista.pk, "obra": arboleda.pk})
    como_admin.post(reverse("obras:quitar_rol", args=[del_residente.pk]))
    assert [asignacion.rol for asignacion in residente.asignaciones.all()] == [almacenista]


@pytest.mark.parametrize("tecnico", TECNICOS, ids=["superusuario", "staff"])
def test_los_roles_de_un_superusuario_o_de_staff_se_ven_sin_controles(como_admin, tecnico):
    soporte = crear_usuario("soporte", **tecnico)
    residente = crear_usuario("residente")
    # Directo, porque el administrador no puede dárselo.
    suya = Asignacion.objects.create(usuario=soporte, rol=Rol.objects.get(clave="direccion"))
    del_residente = asignar(residente, "residente", crear_obra())

    def pantalla(usuario):
        url = reverse("obras:roles_de_usuario", args=[usuario.pk])
        return elemento(como_admin.get(url).text, "#contenido")

    del_tecnico = pantalla(soporte)
    assert "Dirección" in elemento(del_tecnico, f"[data-rol-asignado={suya.pk}]")
    assert SOLO_SUPERUSUARIOS in del_tecnico
    assert "<form" not in del_tecnico and "<button" not in del_tecnico

    # Control: los del residente sí traen los dos formularios.
    del_otro = pantalla(residente)
    assert reverse("obras:quitar_rol", args=[del_residente.pk]) in del_otro
    assert 'name="rol"' in del_otro
    assert SOLO_SUPERUSUARIOS not in del_otro


def test_un_superusuario_da_y_quita_roles_a_otro_superusuario(client):
    jefe = crear_usuario("jefe", is_superuser=True, es_administrador=True)
    soporte = crear_usuario("soporte", is_superuser=True)
    direccion = Rol.objects.get(clave="direccion")
    url = reverse("obras:roles_de_usuario", args=[soporte.pk])
    como(client, jefe)

    assert 'name="rol"' in elemento(client.get(url).text, "#contenido")
    client.post(url, {"rol": direccion.pk, "obra": "todas"})
    suya = soporte.asignaciones.get()
    assert (suya.rol, suya.obra) == (direccion, None)

    client.post(reverse("obras:quitar_rol", args=[suya.pk]))
    assert not soporte.asignaciones.exists()


def test_asignar_y_quitar_un_rol_preguntan_la_regla_tambien_fuera_de_la_pantalla(admin):
    """`asignar_rol` y `quitar_rol` la preguntan solas: no dependen de quien las llame."""
    soporte = crear_usuario("soporte", is_superuser=True)
    direccion = Rol.objects.get(clave="direccion")
    suya = Asignacion.objects.create(usuario=soporte, rol=direccion)

    with pytest.raises(ValidationError, match=SOLO_SUPERUSUARIOS):
        asignar_rol(admin, soporte, Rol.objects.get(clave="residente"), crear_obra())
    with pytest.raises(ValidationError, match=SOLO_SUPERUSUARIOS):
        quitar_rol(admin, suya)

    assert list(soporte.asignaciones.all()) == [suya]


def test_cambiar_los_permisos_de_un_rol_cambia_lo_que_puede_quien_lo_tiene(como_admin):
    arboleda = crear_obra()
    residente = crear_usuario("residente")
    asignar(residente, "residente", arboleda)
    rol = Rol.objects.get(clave="residente")
    assert puede(residente, Accion.VER_COSTOS, arboleda)

    sin_costos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]), {"nombre": rol.nombre, "permisos": sin_costos}
    )

    assert not puede(residente, Accion.VER_COSTOS, arboleda)
