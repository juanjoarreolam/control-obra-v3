"""Bandeja de avisos: a quién le llega un aviso y cómo se lee."""

import re

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from obras import avisos
from obras.models import Aviso
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.elementos import texto as lo_que_dice

pytestmark = pytest.mark.django_db


@pytest.fixture
def arboleda():
    return crear_obra()


def _con_rol(username, rol, obra):
    usuario = crear_usuario(username)
    asignar(usuario, rol, obra)
    return usuario


def _textos(usuario):
    return [recibido.aviso.texto for recibido in avisos.bandeja(usuario)]


def test_un_aviso_a_quienes_compran_y_autorizan_llega_a_compras_y_direccion(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion")  # en todas las obras
    residente = _con_rol("residente", "residente", arboleda)
    almacenista = _con_rol("almacenista", "almacenista", arboleda)  # ni compra ni autoriza
    de_otra_obra = _con_rol("compras-otra", "compras", crear_obra("Otra obra"))

    avisos.avisar(
        arboleda,
        "R-1 rebasa el saldo por requisitar",
        a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
        de=residente,
    )

    assert _textos(compras) == ["R-1 rebasa el saldo por requisitar"]
    assert _textos(direccion) == ["R-1 rebasa el saldo por requisitar"]
    assert _textos(residente) == []
    assert _textos(almacenista) == []
    assert _textos(de_otra_obra) == []


def test_quien_emite_el_aviso_no_se_lo_manda_a_si_mismo(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    otro = _con_rol("compras-2", "compras", arboleda)

    avisos.avisar(arboleda, "Algo", a_quienes_puedan=[Accion.EDITAR_PEDIDOS], de=compras)

    assert _textos(compras) == []
    assert _textos(otro) == ["Algo"]


def test_quien_emite_no_se_lo_manda_aunque_vaya_entre_las_personas_del_aviso(arboleda):
    """Un aviso a unas personas (`a`), como el del pedido a quien lo creó, que puede ser quien
    hizo el cambio: a quien emite no le llega; a las demás, sí."""
    compras = _con_rol("compras", "compras", arboleda)
    residente = _con_rol("residente", "residente", arboleda)

    avisos.avisar(arboleda, "P-2 cambió", a=[residente, compras], de=compras)

    assert _textos(compras) == []
    assert _textos(residente) == ["P-2 cambió"]


def test_un_aviso_a_una_persona_le_llega_solo_a_ella(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    otro = _con_rol("otro-residente", "residente", arboleda)

    avisos.avisar(
        arboleda,
        "Compras rechazó un renglón",
        a=[residente],
        enlace="/x/",
        abre=lambda usuario, obra: usuario == residente,
    )

    assert _textos(residente) == ["Compras rechazó un renglón"]
    assert _textos(otro) == []
    assert avisos.bandeja(residente)[0].aviso.enlace == "/x/"


def test_los_avisos_sin_leer_se_cuentan_hasta_que_se_leen(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    avisos.avisar(arboleda, "Uno", a=[residente])
    avisos.avisar(arboleda, "Dos", a=[residente])

    assert avisos.sin_leer(residente) == 2
    assert _textos(residente) == ["Dos", "Uno"]  # el más nuevo primero

    avisos.marcar_leido(residente, avisos.bandeja(residente)[0])
    assert avisos.sin_leer(residente) == 1

    avisos.marcar_leidos(residente)
    assert avisos.sin_leer(residente) == 0
    assert len(_textos(residente)) == 2  # leídos siguen en la bandeja


def test_un_aviso_con_asunto_reemplaza_al_anterior_que_cada_quien_no_ha_leido(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    control = _con_rol("control", "control-de-obra", arboleda)
    avisos.avisar(arboleda, "Falta el programa (1)", a=[residente, control], asunto="sin programa")
    avisos.marcar_leidos(control)

    avisos.avisar(arboleda, "Falta el programa (2)", a=[residente, control], asunto="sin programa")

    assert _textos(residente) == ["Falta el programa (2)"]
    assert _textos(control) == ["Falta el programa (2)", "Falta el programa (1)"]
    assert avisos.sin_leer(residente) == avisos.sin_leer(control) == 1


def test_un_aviso_nadie_lo_leyo_se_borra_al_reemplazarlo(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    primero = avisos.avisar(arboleda, "Uno", a=[residente], asunto="sin programa")

    avisos.avisar(arboleda, "Dos", a=[residente], asunto="sin programa")

    assert not Aviso.objects.filter(pk=primero.pk).exists()


def test_retirar_un_asunto_quita_lo_no_leido_de_esa_obra_y_deja_lo_leido_y_lo_demas(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    control = _con_rol("control", "control-de-obra", arboleda)
    otra = crear_obra("Real del Valle")
    asignar(residente, "residente", otra)
    nadie_lo_leyo = avisos.avisar(arboleda, "Falta (1)", a=[residente], asunto="sin programa")
    avisos.avisar(arboleda, "Falta (2)", a=[control], asunto="sin programa")
    avisos.marcar_leidos(control)
    avisos.avisar(arboleda, "Otro asunto", a=[residente], asunto="otro")
    avisos.avisar(otra, "De otra obra", a=[residente], asunto="sin programa")
    assert Aviso.objects.filter(pk=nadie_lo_leyo.pk).exists()  # el residente aún no lo lee

    avisos.retirar(arboleda, "sin programa")

    assert sorted(_textos(residente)) == ["De otra obra", "Otro asunto"]
    assert _textos(control) == ["Falta (2)"]
    assert not Aviso.objects.filter(pk=nadie_lo_leyo.pk).exists()


def test_sin_asunto_otro_asunto_u_otra_obra_no_se_reemplaza(arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    otra = crear_obra("Real del Valle")
    asignar(residente, "residente", otra)
    avisos.avisar(arboleda, "Sin asunto", a=[residente])
    avisos.avisar(arboleda, "Otro asunto", a=[residente], asunto="otro")
    avisos.avisar(otra, "De otra obra", a=[residente], asunto="sin programa")

    avisos.avisar(arboleda, "Falta el programa", a=[residente], asunto="sin programa")
    avisos.avisar(arboleda, "Otra vez sin asunto", a=[residente])

    assert sorted(_textos(residente)) == [
        "De otra obra",
        "Falta el programa",
        "Otra vez sin asunto",
        "Otro asunto",
        "Sin asunto",
    ]


def test_quien_ya_no_tiene_rol_en_la_obra_no_ve_sus_avisos(arboleda):
    compras = crear_usuario("compras")
    asignacion = asignar(compras, "compras", arboleda)
    avisos.avisar(arboleda, "Algo", a_quienes_puedan=[Accion.EDITAR_PEDIDOS])

    asignacion.delete()

    assert _textos(compras) == []
    assert avisos.sin_leer(compras) == 0


def test_la_barra_cuenta_los_avisos_sin_leer_y_abrir_uno_lo_marca_leido(client, arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    avisos.avisar(
        arboleda,
        "Compras rechazó «Cemento gris»",
        a=[residente],
        enlace="/destino/",
        abre=lambda usuario, obra: usuario == residente,
    )
    client.force_login(residente)

    menu = elemento(client.get(reverse("inicio")).text, "#menu")
    assert f'href="{reverse("obras:avisos")}" aria-label="Avisos: 1 sin leer"' in menu

    bandeja = client.get(reverse("obras:avisos")).text
    assert "Compras rechazó «Cemento gris»" in bandeja
    recibido = avisos.bandeja(residente)[0]
    respuesta = client.post(reverse("obras:aviso", args=[recibido.pk]))
    assert respuesta.status_code == 302
    assert respuesta.url == "/destino/"
    assert avisos.sin_leer(residente) == 0
    assert "sin leer" not in client.get(reverse("inicio")).text  # ni en el menú ni abajo


def test_nadie_abre_los_avisos_de_otro(client, arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    otro = _con_rol("otro", "residente", arboleda)
    avisos.avisar(arboleda, "Para el residente", a=[residente])
    client.force_login(otro)

    recibido = avisos.bandeja(residente)[0]
    assert client.post(reverse("obras:aviso", args=[recibido.pk])).status_code == 404
    assert "Para el residente" not in client.get(reverse("obras:avisos")).text


def test_marcar_todos_como_leidos(client, arboleda):
    residente = _con_rol("residente", "residente", arboleda)
    avisos.avisar(arboleda, "Uno", a=[residente])
    avisos.avisar(arboleda, "Dos", a=[residente])
    client.force_login(residente)

    client.post(reverse("obras:avisos_leidos"))

    assert avisos.sin_leer(residente) == 0


def test_la_bandeja_dice_con_palabras_cuales_avisos_estan_sin_leer(client, arboleda):
    """El velo, el punto y las negritas del aviso nuevo solo se ven: cada renglón sin leer lleva
    «Sin leer» para quien lo oye, fuera del botón (que se sigue llamando como el aviso) y como
    su descripción; y el título dice de qué es su cuenta."""
    residente = _con_rol("residente", "residente", arboleda)
    for aviso in ("Compras rechazó «Cemento gris»", "Llegó la varilla", "Se autorizó el conteo"):
        avisos.avisar(arboleda, aviso, a=[residente])
    client.force_login(residente)
    (abierto,) = [r for r in avisos.bandeja(residente) if r.aviso.texto == "Llegó la varilla"]
    client.post(reverse("obras:aviso", args=[abierto.pk]))  # abrirlo lo deja leído

    bandeja = client.get(reverse("obras:avisos")).text

    renglones = {
        lo_que_dice(elemento(renglon, "[data-texto-del-aviso]")): renglon
        for renglon in elementos(bandeja, "[data-aviso-recibido]")
    }
    marcas = []
    for aviso in ("Compras rechazó «Cemento gris»", "Se autorizó el conteo"):
        marca = elemento(renglones[aviso], "[data-sin-leer]")
        assert lo_que_dice(marca) == "Sin leer"
        (suya,) = re.findall(r' id="([^"]+)"', marca)
        boton, _, _ = elemento(renglones[aviso], "[data-texto-del-aviso]").partition(">")
        assert f'aria-describedby="{suya}"' in boton
        marcas.append(suya)
    assert len(set(marcas)) == 2  # cada renglón apunta a la suya
    # El leído sigue en la bandeja (control: `renglones` lo trae), sin la marca ni la descripción.
    assert elementos(renglones["Llegó la varilla"], "[data-sin-leer]") == []
    assert "aria-describedby" not in renglones["Llegó la varilla"]
    assert lo_que_dice(elemento(bandeja, "[data-avisos-sin-leer]")) == "2 sin leer"


def _textos_y_enlaces(usuario):
    return [(recibido.aviso.texto, recibido.aviso.enlace) for recibido in avisos.bandeja(usuario)]


def test_el_aviso_liga_solo_a_quien_el_emisor_dice_que_abre_la_pantalla(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)
    residente = _con_rol("residente", "residente", arboleda)

    aviso = avisos.avisar(
        arboleda,
        "R-3 rebasa el saldo",
        a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
        de=residente,
        enlace="/requisicion/3/",
        abre=lambda usuario, obra: usuario == direccion and obra == arboleda,
    )

    assert _textos_y_enlaces(direccion) == [("R-3 rebasa el saldo", "/requisicion/3/")]
    assert _textos_y_enlaces(compras) == [("R-3 rebasa el saldo", "")]
    assert _textos_y_enlaces(residente) == []
    # Devuelve el que lleva el enlace.
    assert aviso.enlace == "/requisicion/3/"
    assert _destinatarios(aviso) == {direccion.pk}


def _destinatarios(aviso) -> set[int]:
    return set(aviso.recibidos.values_list("usuario", flat=True))


def test_si_nadie_abre_la_pantalla_devuelve_el_aviso_sin_liga(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)

    aviso = avisos.avisar(
        arboleda,
        "R-5 rebasa",
        a=[compras, direccion],
        enlace="/requisicion/5/",
        abre=lambda usuario, obra: False,
    )

    assert (aviso.texto, aviso.enlace) == ("R-5 rebasa", "")
    assert _destinatarios(aviso) == {compras.pk, direccion.pk}
    assert Aviso.objects.filter(texto="R-5 rebasa").count() == 1


# Una liga sin pregunta no se emite (#823): es un error de programación del emisor, no un aviso
# que sale sin liga, y se pone rojo aunque no le quede a quién avisar.


def _solo_abre(usuario_que_abre, obra_que_abre):
    return lambda usuario, obra: usuario == usuario_que_abre and obra == obra_que_abre


def test_una_liga_sin_pregunta_no_se_emite(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)

    with pytest.raises(ValueError, match="pregunta"):
        avisos.avisar(arboleda, "R-4 rebasa", a=[compras, direccion], enlace="/requisicion/4/")

    assert not Aviso.objects.exists()
    assert _textos_y_enlaces(compras) == _textos_y_enlaces(direccion) == []
    # Control: el mismo aviso sin liga sí se emite, sin liga para los dos.
    avisos.avisar(arboleda, "R-4 rebasa", a=[compras, direccion])
    assert _textos_y_enlaces(compras) == [("R-4 rebasa", "")]
    assert _textos_y_enlaces(direccion) == [("R-4 rebasa", "")]


def test_con_la_liga_y_su_pregunta_se_emite_como_hoy(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)

    avisos.avisar(
        arboleda,
        "R-4 rebasa",
        a=[compras, direccion],
        enlace="/requisicion/4/",
        abre=_solo_abre(direccion, arboleda),
    )

    assert _textos_y_enlaces(direccion) == [("R-4 rebasa", "/requisicion/4/")]
    assert _textos_y_enlaces(compras) == [("R-4 rebasa", "")]


def test_una_liga_vacia_con_pregunta_llega_sin_liga(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)

    avisos.avisar(
        arboleda,
        "R-4 rebasa",
        a=[compras, direccion],
        enlace="",
        abre=_solo_abre(direccion, arboleda),
    )

    assert _textos_y_enlaces(direccion) == [("R-4 rebasa", "")]
    assert _textos_y_enlaces(compras) == [("R-4 rebasa", "")]


def test_una_liga_sin_pregunta_no_retira_lo_del_mismo_asunto(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)
    avisos.avisar(arboleda, "Rebasada (1)", a=[compras, direccion], asunto="bolsa rebasada")
    assert avisos.sin_leer(compras) == avisos.sin_leer(direccion) == 1

    with pytest.raises(ValueError, match="pregunta"):
        avisos.avisar(
            arboleda,
            "Rebasada (2)",
            a=[compras, direccion],
            enlace="/bolsa/",
            asunto="bolsa rebasada",
        )

    assert _textos_y_enlaces(compras) == [("Rebasada (1)", "")]
    assert _textos_y_enlaces(direccion) == [("Rebasada (1)", "")]


def test_una_liga_sin_pregunta_no_se_emite_aunque_no_quede_a_quien_avisar(arboleda):
    compras = _con_rol("compras", "compras", arboleda)

    with pytest.raises(ValueError, match="pregunta"):
        avisos.avisar(arboleda, "R-4 rebasa", a=[compras], de=compras, enlace="/requisicion/4/")

    # Control: sin liga, la pregunta no hace falta y, sin destinatarios, no se crea nada.
    assert avisos.avisar(arboleda, "R-4 rebasa", a=[compras], de=compras) is None
    assert not Aviso.objects.exists()


def test_el_asunto_reemplaza_lo_no_leido_tenga_liga_o_no(arboleda):
    compras = _con_rol("compras", "compras", arboleda)
    direccion = _con_rol("direccion", "direccion", arboleda)

    for texto in ("Rebasada (1)", "Rebasada (2)"):
        avisos.avisar(
            arboleda,
            texto,
            a=[compras, direccion],
            enlace="/bolsa/",
            asunto="bolsa rebasada",
            abre=lambda usuario, obra: usuario == direccion and obra == arboleda,
        )

    assert _textos_y_enlaces(direccion) == [("Rebasada (2)", "/bolsa/")]
    assert _textos_y_enlaces(compras) == [("Rebasada (2)", "")]
    assert not Aviso.objects.filter(texto="Rebasada (1)").exists()
