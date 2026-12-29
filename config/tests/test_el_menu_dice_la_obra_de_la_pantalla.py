"""El menú y la barra dicen la obra de la pantalla (spec #300, 9A): la que la vista ya resolvió,
aunque la sesión haya quedado en otra; sin ella, el respaldo de `config.navegacion`."""

from decimal import Decimal as D

import pytest
from django.test import RequestFactory
from django.urls import resolve, reverse

from almacen import conteos, traspasos
from almacen.tests.almacen_comun import cumbres
from compras import bolsa
from compras.tests.utiles import arboleda
from config import navegacion
from config.tests.utiles import requisitar
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra
from presupuesto import vigente
from tests.elementos import elemento, etiqueta

pytestmark = pytest.mark.django_db


def obra_del_menu(html: str) -> str:
    return elemento(elemento(html, "#menu"), "[data-obra-del-menu]")


def obra_de_la_barra(html: str) -> str:
    return elemento(html, "[data-obra-de-la-barra]")


def test_el_comparativo_dice_su_obra_aunque_la_sesion_este_en_otra(client):
    g = arboleda()  # la obra B
    real_de_minas = crear_obra("Real de Minas")  # la obra A
    asignar(g.compras, "compras", real_de_minas)
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    client.force_login(g.compras)

    for url in [
        reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk]),
        reverse("compras:comparativo_de_articulo", args=[guantes.pk]),
    ]:
        assert client.get(reverse("obras:obra", args=[real_de_minas.pk])).status_code == 200
        respuesta = client.get(url)

        assert respuesta.status_code == 200
        for obra in (obra_del_menu(respuesta.text), obra_de_la_barra(respuesta.text)):
            assert "Bosques Arboleda" in obra, url
            assert "Real de Minas" not in obra, url


def test_en_la_barra_la_obra_lleva_a_todas_mis_obras_solo_a_quien_ve_varias(client):
    g = arboleda()
    client.force_login(g.compras)
    existencias = reverse("almacen:existencias", args=[g.obra.pk])

    con_una = client.get(existencias).text
    asignar(g.compras, "compras", crear_obra("Real de Minas"))
    con_dos = client.get(existencias).text

    marca = "[data-obra-de-la-barra]"
    assert "Bosques Arboleda" in obra_de_la_barra(con_una)
    assert etiqueta(con_una, marca).startswith("<span ")
    assert "Bosques Arboleda" in obra_de_la_barra(con_dos)
    assert etiqueta(con_dos, marca).startswith("<a ")
    assert f'href="{reverse("obras:lista")}"' in etiqueta(con_dos, marca)
    assert 'aria-label="Bosques Arboleda: todas mis obras"' in etiqueta(con_dos, marca)


def _con_las_ligas_de_siempre(html: str, obra) -> None:
    """Control: el menú trae Pendientes y los módulos de `obra`."""
    ligas = elemento(html, "#menu")
    assert f'href="{reverse("inicio")}"' in ligas
    assert f'href="{reverse("compras:requisiciones", args=[obra.pk])}"' in ligas


def test_la_obra_de_una_pantalla_queda_en_la_sesion_para_pendientes(client):
    g = arboleda()
    real_de_minas = crear_obra("Real de Minas")
    asignar(g.compras, "compras", real_de_minas)
    client.force_login(g.compras)
    assert client.get(reverse("obras:obra", args=[real_de_minas.pk])).status_code == 200
    comparativo = reverse("compras:comparativo_de_insumo", args=[g.insumo("MAT-CEM").pk])
    assert client.get(comparativo).status_code == 200

    pendientes = client.get(reverse("inicio")).text

    assert "Bosques Arboleda" in obra_del_menu(pendientes)
    assert "Real de Minas" not in obra_del_menu(pendientes)
    assert "Bosques Arboleda" in obra_de_la_barra(pendientes)
    _con_las_ligas_de_siempre(pendientes, g.obra)


def test_la_obra_nueva_pinta_el_menu_de_la_obra_de_la_sesion(client):
    g = arboleda()
    real_de_minas = crear_obra("Real de Minas")
    admin = crear_administrador()
    for obra in (g.obra, real_de_minas):
        asignar(admin, "compras", obra)
    client.force_login(admin)
    assert client.get(reverse("obras:obra", args=[g.obra.pk])).status_code == 200

    respuesta = client.get(reverse("obras:nueva"))

    assert respuesta.status_code == 200
    assert respuesta.context["obra"] is None
    assert "Bosques Arboleda" in obra_del_menu(respuesta.text)
    assert "Bosques Arboleda" in obra_de_la_barra(respuesta.text)
    _con_las_ligas_de_siempre(respuesta.text, g.obra)


def test_con_una_sola_obra_una_pantalla_sin_obra_muestra_esa(client):
    g = arboleda()
    client.force_login(g.compras)  # sin abrir antes ninguna pantalla de la obra

    avisos = client.get(reverse("obras:avisos")).text

    assert "Bosques Arboleda" in obra_del_menu(avisos)
    assert "Bosques Arboleda" in obra_de_la_barra(avisos)
    _con_las_ligas_de_siempre(avisos, g.obra)


def test_la_obra_de_la_vista_que_el_usuario_no_ve_no_sale_en_el_menu():
    g = arboleda()
    real_de_minas = crear_obra("Real de Minas")  # compras no la ve
    url = reverse("obras:avisos")
    request = RequestFactory().get(url)
    request.user, request.session, request.resolver_match = g.compras, {}, resolve(url)

    nav = navegacion.contexto(request, obra_de_la_vista=real_de_minas)

    # No sale Real de Minas sino el respaldo: la única obra que compras ve.
    assert nav["nav_obra"] == g.obra


def _sin_la_obra_de_la_vista(quien, url, sesion_en):
    """La obra del menú si la vista no puso la suya: la del respaldo de `config.navegacion`."""
    request = RequestFactory().get(url)
    request.user, request.resolver_match = quien, resolve(url)
    request.session = {"obra_actual": sesion_en.pk}
    return navegacion.contexto(request)["nav_obra"]


@pytest.mark.parametrize("pantalla", ["avance:partida", "avance:posicion"])
def test_sin_la_obra_de_la_vista_el_avance_de_una_partida_dice_la_obra_de_la_partida(pantalla):
    """El respaldo de `config.navegacion` para las pantallas de avance de una partida: la obra
    de su presupuesto, aunque la sesión haya quedado en la otra."""
    g = arboleda()
    real_de_minas = arboleda(obra="Real de Minas", sufijo="-rm")
    asignar(g.residente, "residente", real_de_minas.obra)

    def obra_del_menu(de, sesion_en):
        url = reverse(pantalla, args=[vigente.partidas(de.presupuesto)[0].pk])
        return _sin_la_obra_de_la_vista(g.residente, url, sesion_en=sesion_en.obra)

    assert obra_del_menu(g, sesion_en=real_de_minas) == g.obra
    # Control: la partida de la otra obra dice la suya.
    assert obra_del_menu(real_de_minas, sesion_en=g) == real_de_minas.obra


def _consultas(client, url) -> int:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as consultas:
        assert client.get(url).status_code == 200
    return len(consultas)


@pytest.mark.parametrize("pantalla", ["compras:requisicion", "compras:comparativo_de_insumo"])
def test_el_menu_no_cuesta_mas_consultas_si_la_sesion_esta_en_otra_obra(client, pantalla):
    """Una pantalla de `_REGISTROS` y el comparativo, con la sesión en su obra, en otra y sin
    obra en la sesión."""
    g = arboleda()
    real_de_minas = crear_obra("Real de Minas")
    asignar(g.compras, "compras", real_de_minas)
    requisicion = requisitar(g)
    pk = requisicion.pk if pantalla == "compras:requisicion" else g.insumo("MAT-CEM").pk
    url = reverse(pantalla, args=[pk])
    client.force_login(g.compras)
    client.get(url)  # sin medir: llena las cachés del proceso

    def con_la_sesion_en(obra) -> int:
        if obra is None:
            sesion = client.session
            sesion.pop("obra_actual", None)
            sesion.save()
        else:
            assert client.get(reverse("obras:obra", args=[obra.pk])).status_code == 200
        return _consultas(client, url)

    en_la_suya = con_la_sesion_en(g.obra)
    assert con_la_sesion_en(real_de_minas) == en_la_suya
    assert con_la_sesion_en(None) == en_la_suya


def test_sin_la_obra_de_la_vista_un_conteo_dice_en_la_que_se_abrio_o_una_que_se_ve():
    """El respaldo de un conteo que se abrió en Cumbres Etapa 2: esa, aunque Etapa 1 vaya antes por
    nombre; para quien no la ve, otra de las que surte su almacén. Nunca la de la sesión, que quedó
    en una de otro almacén."""
    c = cumbres()
    for quien in (c.ana, c.raul):
        con_rol(c.admin, quien, c.fresnos.obra, Accion.VER_AJUSTES)
    url = reverse("almacen:conteo", args=[conteos.crear(c.rosa, c.etapa_2.obra).pk])

    def obra_del_menu(quien):
        return _sin_la_obra_de_la_vista(quien, url, sesion_en=c.fresnos.obra)

    assert obra_del_menu(c.raul) == c.etapa_2.obra  # ve las dos: en la que se abrió
    assert obra_del_menu(c.ana) == c.etapa_1.obra  # no ve la 2


def test_sin_la_obra_de_la_vista_un_traspaso_dice_una_de_su_destino_o_de_su_origen():
    """El respaldo de un traspaso: la primera obra que se ve de las del almacén a donde va y, si no
    se ve ninguna, de las del almacén de donde salió. Recibirlo es solo del destino. La sesión quedó
    en una obra de un tercer almacén."""
    c = cumbres()
    torre = crear_obra("Torre Arce")
    for quien in (c.raul, c.rosa):
        con_rol(c.admin, quien, torre, Accion.VER_AJUSTES)
    en_las_tres = c.raul
    con_rol(c.admin, en_las_tres, c.fresnos.obra, Accion.VER_AJUSTES)
    c.fresnos.entra("MAT-CEM", "15", costo="190")

    def envia(de, a):
        renglon = traspasos.PorEnviar(de.insumo("MAT-CEM"), D("5"))
        return traspasos.enviar(de.almacenista, de.obra, a.obra, [renglon])

    def obra_del_menu(quien, pantalla, traspaso):
        url = reverse(pantalla, args=[traspaso.pk])
        return _sin_la_obra_de_la_vista(quien, url, sesion_en=torre)

    a_fresnos, a_cumbres = envia(c.etapa_1, c.fresnos), envia(c.fresnos, c.etapa_1)
    ver, recibir = "almacen:traspaso", "almacen:recibir_traspaso"

    # «Los Fresnos» va después de «Cumbres …» por nombre: gana por ser el destino.
    assert obra_del_menu(en_las_tres, ver, a_fresnos) == c.fresnos.obra
    assert obra_del_menu(en_las_tres, recibir, a_fresnos) == c.fresnos.obra
    assert obra_del_menu(en_las_tres, ver, a_cumbres) == c.etapa_1.obra
    # Rosa solo ve Etapa 2: la otra obra del destino, o la otra del origen.
    assert obra_del_menu(c.rosa, ver, a_cumbres) == c.etapa_2.obra
    assert obra_del_menu(c.rosa, recibir, a_cumbres) == c.etapa_2.obra
    assert obra_del_menu(c.rosa, ver, a_fresnos) == c.etapa_2.obra
