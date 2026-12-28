"""Cada pantalla lee una vez los roles asignados de quien la abre (spec #702, ticket #703): el
menú, la barra, los atajos, Pendientes, Avisos y la vista preguntan igual que antes, y
`cuentas.permisos` los contesta de memoria dentro de la petición.

Las lecturas se cuentan por lo que cada consulta trae (`tests.consultas.roles_leidos`). El caso
base: Arboleda (`compras.tests.utiles.arboleda`), con control de obra, residente, compras y
dirección, y Real de Minas, donde compras también tiene rol; R-1 es una requisición enviada del
residente (`config.tests.utiles.requisitar`)."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from compras import requisiciones
from compras.tests.utiles import arboleda
from config.tests.utiles import requisitar
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras import avisos
from obras.models import Asignacion, AvisoRecibido
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.tests.utiles import pantalla_de_partidas
from tests.consultas import anotar_consultas, roles_leidos
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    g.real_de_minas = crear_obra("Real de Minas")
    asignar(g.compras, "compras", g.real_de_minas)
    g.r1 = requisitar(g)
    return g


def obra_del_menu(html: str) -> str:
    return elemento(elemento(html, "#menu"), "[data-obra-del-menu]")


def _abrir(client, usuario, url, *, antes: str | None = None):
    """`usuario` abre `url` (antes, sin contar, `antes`): la respuesta y cuántas veces se
    leyeron sus roles al abrirla."""
    client.force_login(usuario)
    if antes:
        assert client.get(antes).status_code == 200
    with anotar_consultas() as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200, url
    return respuesta.text, roles_leidos(consultas, de=usuario)


def test_direccion_abre_el_inicio_y_sus_roles_se_leen_una_vez(client, g):
    html, leidas = _abrir(client, g.direccion, reverse("inicio"))

    assert leidas == 1
    assert "Bosques Arboleda" in obra_del_menu(html)  # control: el menú preguntó


def test_el_residente_abre_r1_y_sus_roles_se_leen_una_vez(client, g):
    html, leidas = _abrir(client, g.residente, reverse("compras:requisicion", args=[g.r1.pk]))

    assert leidas == 1
    assert "R-1" in elemento(html, "#contenido")
    assert "Bosques Arboleda" in obra_del_menu(html)


def test_el_residente_abre_partidas_de_control_y_sus_roles_se_leen_una_vez(client, g):
    html, leidas = _abrir(client, g.residente, pantalla_de_partidas(g.presupuesto))

    assert leidas == 1
    assert "Bosques Arboleda" in obra_del_menu(html)


@pytest.mark.parametrize("sesion_en", ["Bosques Arboleda", "Real de Minas"])
def test_compras_abre_el_comparativo_del_cemento_y_sus_roles_se_leen_una_vez(client, g, sesion_en):
    obra = g.obra if sesion_en == "Bosques Arboleda" else g.real_de_minas
    comparativo = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])

    html, leidas = _abrir(
        client, g.compras, comparativo, antes=reverse("obras:obra", args=[obra.pk])
    )

    assert leidas == 1
    # Control: el comparativo dice su obra, aunque la sesión esté en la otra.
    assert "Bosques Arboleda" in obra_del_menu(html)


def test_compras_abre_avisos_y_sus_roles_se_leen_una_vez(client, g):
    html, leidas = _abrir(client, g.compras, reverse("obras:avisos"))

    assert leidas == 1
    assert f'href="{reverse("obras:avisos")}"' in elemento(html, "#menu")


def test_la_barra_cuenta_los_avisos_sin_obra_con_las_mismas_consultas(client, g):
    """Los avisos que no son de una obra entran a la cuenta de la barra en la misma consulta."""
    antes = avisos.sin_leer(g.direccion)
    client.force_login(g.direccion)
    client.get(reverse("inicio"))
    with anotar_consultas() as sin_el:
        client.get(reverse("inicio"))
    avisos.avisar(None, "Se restableció una contraseña.", a=[g.direccion])

    html, leidas = _abrir(client, g.direccion, reverse("inicio"))
    with anotar_consultas() as con_el:
        client.get(reverse("inicio"))

    assert leidas == 1
    assert f'aria-label="Avisos: {antes + 1} sin leer"' in html  # control: la barra lo cuenta
    assert len(con_el) == len(sin_el)


def test_el_administrador_sin_roles_abre_usuarios_y_sus_roles_se_leen_una_vez(client, g):
    admin = crear_administrador()

    html, leidas = _abrir(client, admin, reverse("cuentas:usuarios"))

    assert leidas == 1
    assert f'data-usuario="{g.compras.pk}"' in elemento(html, "#contenido")  # control


def test_sin_sesion_la_pantalla_de_entrar_no_lee_roles(client, g):
    with anotar_consultas() as consultas:
        respuesta = client.get(reverse("cuentas:entrar"))

    assert respuesta.status_code == 200
    assert roles_leidos(consultas) == 0
    assert 'name="username"' in elemento(respuesta.text, "#contenido")  # control: es la de entrar


def test_el_residente_envia_r2_que_rebasa_y_cada_quien_se_lee_a_lo_mas_una_vez(client, g):
    r2 = requisiciones.crear(g.residente, g.obra)
    # La explosión del cemento en Muros del Edificio 1 es de 4 bultos y R-1 ya pidió 3.
    requisiciones.agregar(
        r2, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Rebasa la explosión"
    )
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.post(reverse("compras:enviar", args=[r2.pk]))

    assert respuesta.status_code == 302
    assert roles_leidos(consultas, de=g.residente) == 1
    assert roles_leidos(consultas, de=g.compras) <= 1
    assert roles_leidos(consultas, de=g.direccion) <= 1
    # Control: el aviso les llegó a los dos, así que sí se preguntó por ellos.
    avisados = set(AvisoRecibido.objects.values_list("usuario", flat=True))
    assert {g.compras.pk, g.direccion.pk} <= avisados
    assert g.residente.pk not in avisados


# --- El menú, los atajos y lo que cada quien abre son los de antes ---------------------------


def _ligas_del_menu(html: str) -> str:
    return elemento(html, "#menu")


def test_el_menu_de_un_rol_a_la_medida_trae_lo_que_abre_y_nada_mas(client, g):
    admin = crear_administrador()
    requisiciones_de_g = reverse("compras:requisiciones", args=[g.obra.pk])
    pedidos_de_g = reverse("compras:pedidos", args=[g.obra.pk])
    solo_ve = con_rol(admin, crear_usuario("solo-requisiciones"), g.obra, Accion.VER_REQUISICIONES)
    ve_los_dos = con_rol(
        admin,
        crear_usuario("requisiciones-y-pedidos"),
        g.obra,
        Accion.VER_REQUISICIONES,
        Accion.VER_PEDIDOS,
    )

    client.force_login(solo_ve)
    menu = _ligas_del_menu(client.get(reverse("inicio")).text)
    assert f'href="{requisiciones_de_g}"' in menu and "Requisiciones" in texto(menu)
    assert f'href="{pedidos_de_g}"' not in menu and "Pedidos" not in texto(menu)
    assert client.get(pedidos_de_g).status_code == 403

    client.force_login(ve_los_dos)
    menu = _ligas_del_menu(client.get(reverse("inicio")).text)
    assert f'href="{requisiciones_de_g}"' in menu and "Requisiciones" in texto(menu)
    assert f'href="{pedidos_de_g}"' in menu and "Pedidos" in texto(menu)
    assert client.get(pedidos_de_g).status_code == 200


@pytest.mark.parametrize(
    "rol, atajos",
    [
        ("residente", ["compras:requisiciones", "compras:bolsa"]),
        ("compras", ["compras:cotizaciones", "compras:pedidos"]),
    ],
)
def test_la_navegacion_inferior_trae_los_atajos_de_cada_rol(client, g, rol, atajos):
    client.force_login(getattr(g, rol))

    html = client.get(reverse("obras:obra", args=[g.obra.pk])).text

    abajo = elemento(html, "[data-navegacion-inferior]")
    ligas = [f'href="{reverse(ruta, args=[g.obra.pk])}"' for ruta in atajos]
    assert all(liga in abajo for liga in ligas), (rol, ligas)
    otros = {"compras:requisiciones", "compras:bolsa", "compras:cotizaciones", "compras:pedidos"}
    for ruta in otros - set(atajos):
        assert f'href="{reverse(ruta, args=[g.obra.pk])}"' not in abajo, ruta


def test_compras_solo_en_real_de_minas_no_abre_r1_de_arboleda(client, g):
    compras_rm = crear_usuario("compras-rm")
    asignar(compras_rm, "compras", g.real_de_minas)
    r1 = reverse("compras:requisicion", args=[g.r1.pk])

    client.force_login(compras_rm)
    assert client.get(r1).status_code == 403
    client.force_login(g.compras)  # control
    assert client.get(r1).status_code == 200


# --- Un cambio de roles se ve desde la siguiente pantalla ------------------------------------


@pytest.fixture
def administrador():
    """El cliente del administrador, aparte del de quien abre las pantallas."""
    admin = Client()
    admin.force_login(crear_administrador())
    return admin


def test_quitarle_el_rol_a_compras_desde_roles_por_usuario_se_ve_en_su_siguiente_pantalla(
    client, g, administrador
):
    pedidos_de_g = reverse("compras:pedidos", args=[g.obra.pk])
    client.force_login(g.compras)
    assert client.get(pedidos_de_g).status_code == 200
    suya = Asignacion.objects.get(usuario=g.compras, obra=g.obra)

    quitado = administrador.post(reverse("obras:quitar_rol", args=[suya.pk]))

    assert quitado.status_code == 302
    assert client.get(pedidos_de_g).status_code == 403
    menu = obra_del_menu(client.get(reverse("inicio")).text)
    assert "Real de Minas" in menu
    assert "Bosques Arboleda" not in menu


def test_quitarle_un_permiso_al_rol_desde_roles_y_permisos_se_ve_en_la_siguiente_pantalla(
    client, g, administrador
):
    usuario = con_rol(
        crear_administrador("otro-admin"),
        crear_usuario("solo-requisiciones"),
        g.obra,
        Accion.VER_REQUISICIONES,
    )
    rol = Rol.objects.get(asignaciones__usuario=usuario)
    lista = reverse("compras:requisiciones", args=[g.obra.pk])
    client.force_login(usuario)
    assert client.get(lista).status_code == 200

    guardado = administrador.post(
        reverse("cuentas:rol", args=[rol.pk]), {"nombre": rol.nombre, "permisos": []}
    )

    assert guardado.status_code == 302
    assert client.get(lista).status_code == 403


def test_darle_un_rol_a_quien_no_tenia_se_ve_en_su_siguiente_pantalla(client, g, administrador):
    nuevo = crear_usuario("sin-roles")
    client.force_login(nuevo)
    menu = elemento(client.get(reverse("inicio")).text, "#menu")
    assert "data-obra-del-menu" not in menu
    assert f'href="{reverse("obras:avisos")}"' in menu  # control: el menú sí se pintó

    dado = administrador.post(
        reverse("obras:roles_de_usuario", args=[nuevo.pk]),
        {"rol": Rol.objects.get(clave="residente").pk, "obra": g.obra.pk},
    )

    assert dado.status_code == 302
    assert "Bosques Arboleda" in obra_del_menu(client.get(reverse("inicio")).text)
