"""Pantallas de salidas y devoluciones al almacén, pensadas para el celular del almacenista:
insumo → partida (y lote) → cantidad y quién recibe."""

import re
import uuid
from decimal import Decimal as D

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import libro, salidas, unidades
from almacen.tests.test_salidas import (
    _con_piso_en_la_explosion,
    _piso,
    _varilla,
    obra_con_almacen,
)
from almacen.unidades import Cantidad
from cuentas.models import Contratista
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
)
from tests.capturas import botones_de_maximo, capturas, topes
from tests.elementos import elemento
from tests.enviados import IDS, NO_EXISTE, NO_SE_LEEN
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _nueva(g, **consulta) -> str:
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return url + ("?" + "&".join(f"{k}={v}" for k, v in consulta.items()) if consulta else "")


def test_el_almacenista_da_salida_eligiendo_insumo_partida_y_lote(client, g):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    cabo = crear_usuario("cabo")
    asignar(cabo, "residente", g.obra)
    client.force_login(g.almacenista)

    insumos = client.get(_nueva(g)).content.decode()
    partidas = client.get(_nueva(g, insumo=cemento.pk)).content.decode()
    lotes = client.get(_nueva(g, insumo=cemento.pk, posicion=g.muros(1).pk)).content.decode()
    captura = client.get(_nueva(g, insumo=cemento.pk, p=g.muros(2).pk))
    respuesta = client.post(
        _nueva(g, insumo=cemento.pk, p=g.muros(2).pk),
        {
            **como_datos(lo_que_manda(captura.content.decode(), PROTEGIDO)),
            "cantidad": "150",
            "unidad": kilo.pk,
            "recibe": f"u{cabo.pk}",
            "otro": "",
        },
    )

    assert "Cemento gris" in insumos and "10 bulto" in insumos
    assert "Muros" in partidas and "Cimentación" in partidas
    assert "Entrega de Edificio 2" in lotes and "Entrega de Edificio 3" in lotes
    assert "Muros · Entrega de Edificio 2" in captura.content.decode()
    (salida,) = salidas.de_la_obra(g.obra)
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("almacen:salida", args=[salida.pk])
    assert (salida.partida, salida.recibe, salida.cantidad) == (g.muros(2), cabo, D("150"))
    assert libro.existencia(cemento) == D("7")


def test_el_lote_de_una_posicion_retirada_regresa_a_elegir_la_partida(client, g):
    cemento = g.entra("MAT-CEM", "10")
    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.almacenista)

    respuesta = client.get(_nueva(g, insumo=cemento.pk, posicion=muros_del_3.pk), follow=True)

    assert respuesta.redirect_chain == [(_nueva(g, insumo=cemento.pk), 302)]
    assert "ya no está en el presupuesto vigente" in respuesta.content.decode()


# El pk que manda el navegador (tarjeta 10 de la revisión del 9 dic 2026): lo que no es un pk
# contesta lo mismo que un pk que no existe, nunca un error 500.


def _paso(respuesta) -> str:
    """El paso que pinta la pantalla (`#contenido`, sin el menú ni el encabezado), sin la ficha
    CSRF de su formulario, que cambia en cada respuesta."""
    contenido = elemento(respuesta.content.decode(), "#contenido")
    return re.sub(r'<input type="hidden" name="csrfmiddlewaretoken" value="[^"]*">', "", contenido)


@pytest.mark.parametrize("malo", NO_SE_LEEN, ids=IDS)
@pytest.mark.parametrize("nombre", ["insumo", "p", "posicion"])
def test_cada_paso_de_la_salida_con_un_pk_que_no_se_lee_es_como_uno_que_no_existe(
    client, g, nombre, malo
):
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    antes = {} if nombre == "insumo" else {"insumo": cemento.pk}

    respuesta = client.get(url, {**antes, nombre: malo})
    no_existe = client.get(url, {**antes, nombre: NO_EXISTE})

    assert respuesta.status_code == no_existe.status_code == 200
    assert _paso(respuesta) == _paso(no_existe)
    # Control: con el pk bueno la página es otra.
    bueno = {"insumo": cemento.pk, "p": g.muros(1).pk, "posicion": g.muros(1).pk}[nombre]
    assert _paso(client.get(url, {**antes, nombre: bueno})) != _paso(no_existe)


def test_recibe_un_contratista_o_alguien_por_su_nombre(client, g):
    cemento = g.entra("MAT-CEM", "10")
    yesos = Contratista.objects.create(nombre="Yesos del Norte")
    client.force_login(g.almacenista)
    url = _nueva(g, insumo=cemento.pk, p=g.muros(1).pk)

    assert "Yesos del Norte" in client.get(url).content.decode()
    # Cada salida, desde su formulario abierto: el mismo formulario se registra una vez (spec #61).
    abierta = {"cantidad": "1", "unidad": "", "recibe": "", "otro": ""}
    client.post(url, {**envio_al_abrir(client, url), **abierta, "recibe": f"c{yesos.pk}"})
    client.post(url, {**envio_al_abrir(client, url), **abierta, "otro": "Don Chuy"})
    sin_nadie = client.post(url, {**envio_al_abrir(client, url), **abierta})

    assert [s.recibe for s in salidas.de_la_obra(g.obra)] == ["Don Chuy", yesos]
    # El mensaje, no la etiqueta «O escribe quién recibe» del campo, que siempre se pinta.
    assert "Anota quién recibe el material." in sin_nadie.content.decode()


def test_una_salida_mayor_que_la_existencia_se_rechaza_en_la_pantalla(client, g):
    cemento = g.entra("MAT-CEM", "2")
    client.force_login(g.almacenista)

    url = _nueva(g, insumo=cemento.pk, p=g.muros(1).pk)
    respuesta = client.post(
        url,
        {**envio_al_abrir(client, url), "cantidad": "3", "unidad": "", "otro": "Don Chuy"},
    )

    assert respuesta.status_code == 200
    assert (
        f"{cemento.descripcion}: Sale más de la existencia: hay 2 bulto."
        in respuesta.content.decode()
    )
    assert not salidas.de_la_obra(g.obra).exists()


def test_la_captura_muestra_la_explosion_de_la_partida_sin_lo_de_sus_anidadas(client, g):
    cemento = g.entra("MAT-CEM", "10")
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros dentro de Cimentación
    client.force_login(g.almacenista)

    cimentacion = client.get(_nueva(g, insumo=cemento.pk, p=g.cimentacion(1).pk))
    muros = client.get(_nueva(g, insumo=cemento.pk, p=g.muros(1).pk))

    # La de «fuera de explosión»: sin los 4 bultos de Muros (con ellos serían 65.20204).
    assert cimentacion.context["explosion"] == D("61.20204")
    assert muros.context["explosion"] == D("4")


def test_la_salida_fuera_de_explosion_se_marca_en_la_lista(client, g):
    cemento = g.entra("MAT-CEM", "10")
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("5"), recibe="Don Chuy")
    client.force_login(g.almacenista)

    texto = client.get(reverse("almacen:salidas", args=[g.obra.pk])).content.decode()

    assert "Muros · Entrega de Edificio 1" in texto
    assert "Fuera de explosión" in texto


def test_el_almacenista_registra_una_devolucion_al_almacen(client, g):
    cemento = g.entra("MAT-CEM", "10")
    salida = salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), recibe="Don Chuy")
    client.force_login(g.almacenista)

    detalle = client.get(reverse("almacen:salida", args=[salida.pk])).content.decode()
    # Cada devolución, con la salida abierta de nuevo: un mismo formulario devuelve una vez.
    devolver = reverse("almacen:devolver", args=[salida.pk])
    client.post(devolver, {**_devolucion_abierta(client, salida), "cantidad": "1.5"})
    de_mas = client.post(
        devolver, {**_devolucion_abierta(client, salida), "cantidad": "3"}, follow=True
    )

    assert "Devolver al almacén" in detalle
    assert libro.existencia(cemento) == D("7.5")
    assert libro.cargado([g.muros(1)]) == {(g.muros(1).pk, cemento.pk): D("2.5")}
    # El mensaje del rechazo, no el párrafo del formulario, que siempre dice lo que queda.
    rechazo = "No se devuelve más de lo que salió. Quedan 2.5 bulto por devolver."
    assert rechazo in " ".join(de_mas.content.decode().split())


def _devolucion_abierta(client, salida) -> dict[str, list[str]]:
    """Lo que manda el formulario de la devolución al almacén de una apertura de la salida, con
    su token."""
    return envio_al_abrir(client, reverse("almacen:salida", args=[salida.pk]))


def test_una_devolucion_que_el_almacen_rechaza_se_explica_en_la_salida(client, g):
    """Una diezmillonésima de gramo son 2E-12 bultos: en el almacén (diez decimales) no entra
    nada."""
    cemento = g.entra("MAT-CEM", "10")
    gramo = unidades.definir(g.almacenista, cemento, "gramo", D("0.00002"))
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("100"), unidad=gramo, recibe="Don Chuy"
    )
    client.force_login(g.almacenista)

    respuesta = client.post(
        reverse("almacen:devolver", args=[salida.pk]),
        {**_devolucion_abierta(client, salida), "cantidad": "0.0000001"},
        follow=True,
    )

    assert respuesta.status_code == 200
    assert f"{cemento.descripcion}: La cantidad que entra debe ser mayor que cero." in (
        respuesta.content.decode()
    )
    assert not salida.devoluciones.exists()


def test_quien_solo_ve_el_almacen_no_da_salidas_ni_devoluciones(client, g):
    cemento = g.entra("MAT-CEM", "10")
    token = uuid.uuid4()  # el del formulario con que el almacenista la registró
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("4"), recibe="Don Chuy", token=token
    )
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    client.force_login(contabilidad)

    lista = client.get(reverse("almacen:salidas", args=[g.obra.pk]))
    detalle = client.get(reverse("almacen:salida", args=[salida.pk]))

    assert lista.status_code == 200 and "Nueva salida" not in lista.content.decode()
    assert detalle.status_code == 200 and "Devolver al almacén" not in detalle.content.decode()
    assert client.get(_nueva(g)).status_code == 403
    # Ni con el token de una salida ya registrada: el permiso va antes que la pregunta por el
    # token, así que no llega al mensaje de ya enviado (spec #61).
    nueva = _nueva(g, insumo=cemento.pk, p=g.muros(1).pk)
    envio = {"token": str(token), "cantidad": "4", "unidad": "", "recibe": "", "otro": "Don Chuy"}
    assert client.post(nueva, envio).status_code == 403
    devolver = reverse("almacen:devolver", args=[salida.pk])
    assert client.post(devolver, {"cantidad": "1"}).status_code == 403
    assert list(salidas.de_la_obra(g.obra)) == [salida]


def test_la_salida_trae_la_existencia_y_el_maximo_en_cada_unidad(client, g):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    client.force_login(g.almacenista)

    captura = client.get(_nueva(g, insumo=cemento.pk, p=g.muros(1).pk)).content.decode()

    (unidades_de_la_captura,) = capturas(captura)
    assert [(u["opcion"], u["tope"], u["cifra"], u["opus"]) for u in unidades_de_la_captura] == [
        ("", "10", "10", ""),
        (str(kilo.pk), "500", "500", "= 10 bulto de Opus"),
    ]
    aviso = unidades_de_la_captura[1]["aviso"]
    assert aviso == "Rebasa la existencia: 500 kilo = 10 bulto de Opus."
    assert botones_de_maximo(captura) == 1


def _en_cada_unidad(client, g, insumo) -> dict[str, dict[str, str]]:
    """Los datos de cada unidad de la captura de la salida del insumo a Muros del Edificio 1, por
    su nombre."""
    pagina = client.get(_nueva(g, insumo=insumo.pk, p=g.muros(1).pk)).content.decode()
    (en_unidades,) = capturas(pagina)
    return {u["nombre"]: u for u in en_unidades}


def test_el_aviso_de_la_salida_dice_su_max_hacia_abajo_y_el_max_no_cambia(client, g):
    """15 bulto de cemento: en caja (1 caja = 7 bulto) son 2.1428571428|57… caja; «Máx» escribe
    2.1428571428 y el aviso, a 4 decimales, 2.1428 (redondeado sería 2.1429, que rebasa)."""
    cemento = g.entra("MAT-CEM", "15")
    unidades.definir(g.almacenista, cemento, "caja", D("7"))
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    client.force_login(g.almacenista)

    en_cada = _en_cada_unidad(client, g, cemento)

    assert {n: (u["tope"], u["aviso"]) for n, u in en_cada.items()} == {
        "bulto": ("15", "Rebasa la existencia: 15 bulto."),
        "caja": ("2.1428571428", "Rebasa la existencia: 2.1428 caja = 15 bulto de Opus."),
        "kilo": ("750", "Rebasa la existencia: 750 kilo = 15 bulto de Opus."),
    }


@pytest.mark.parametrize("historia", [False, True], ids=["sin-historia", "con-59940-pza-salidas"])
def test_la_salida_avisa_contra_lo_que_acepta_el_almacen_en_cada_unidad(client, g, historia):
    """Con 10 M2 de piso, 60 PZA (10.000000002 M2) se llevan la existencia: lo que acepta el
    almacén en PZA, a los 10 decimales del campo, es 60.000049988, aunque «Máx» escriba
    59.999999988. Con historia (entran 10,000.000001998 M2 y salen 59,940 PZA en piezas), lo mismo.
    En la de Opus acepta la existencia."""
    piso, pza = _piso(g, existencia="10000.000001998" if historia else "10")
    if historia:
        salidas.registrar(g.almacenista, piso, g.muros(2), D("59940"), unidad=pza, recibe="Don")
    assert libro.existencia(piso) == D("10")
    client.force_login(g.almacenista)

    en_cada = _en_cada_unidad(client, g, piso)

    assert en_cada["M2"]["acepta"] == "10"
    assert en_cada["PZA"]["tope"] == "59.999999988"
    assert en_cada["PZA"]["acepta"] == "60.000049988"
    assert en_cada["PZA"]["aviso"] == "Rebasa la existencia: 60 PZA = 10 M2 de Opus."


@pytest.mark.parametrize(
    ("llegan", "maximo", "fuera"),
    [("60", "10.000000002", False), ("61", "10.1666666687", True)],
    ids=["60-pza", "control-61-pza"],
)
def test_sacar_el_max_de_60_piezas_que_llegaron_no_queda_fuera_de_explosion(
    client, llegan, maximo, fuera
):
    """La explosión de Muros trae 10 M2 y llegan 60 PZA de «1 M2 = 6 PZA»: «Máx» escribe en M2 los
    10.000000002 que hay. Control: con 61 PZA, lo que escribe sí la rebasa."""
    g = obra_con_almacen(contenido=_con_piso_en_la_explosion())
    piso = g.insumo("MAT-PIS")
    pza = unidades.definir(g.almacenista, piso, "PZA", D("0.1666666667"))
    libro.registrar_entrada(
        piso,
        Cantidad.en(D(llegan), pza),
        costo_unitario=D("80"),
        origen=g.obra,
        quien=g.almacenista,
    )
    client.force_login(g.almacenista)
    en_m2 = _en_cada_unidad(client, g, piso)["M2"]
    assert en_m2["tope"] == maximo

    url = _nueva(g, insumo=piso.pk, p=g.muros(1).pk)
    client.post(
        url,
        {
            **envio_al_abrir(client, url),
            "cantidad": en_m2["tope"],
            "unidad": en_m2["opcion"],
            "otro": "Don Chuy",
        },
    )

    (salida,) = salidas.de_la_obra(g.obra)
    assert (salida.cantidad_en_opus, salida.fuera_de_explosion) == (D(maximo), fuera)


def test_con_un_factor_minimo_la_captura_de_la_salida_abre(client, g):
    """«1 mg = 0.000000001 TON», un error de dedo, con 10 TON de varilla: la captura de su salida
    abre: en mg, su máx son los 10,000,000,000 mg de la existencia, y lo que acepta el almacén, a
    los 10 decimales del campo, 0.0000499999 mg más."""
    varilla, _ = _varilla(g, "10")
    client.force_login(g.almacenista)

    respuesta = client.get(_nueva(g, insumo=varilla.pk, p=g.muros(1).pk))

    assert respuesta.status_code == 200
    (en_unidades,) = capturas(respuesta.content.decode())
    assert [(u["nombre"], u["tope"], u["acepta"]) for u in en_unidades] == [
        ("TON", "10", "10"),
        ("mg", "10000000000", "10000000000.0000499999"),
    ]


def test_la_captura_de_la_salida_consulta_lo_mismo_con_una_unidad_que_con_tres(client, g):
    """Lo que acepta el almacén en cada unidad (el tope del aviso) es una cuenta, sin consultas:
    con una unidad y con tres, la captura consulta lo mismo (revisión de #781, S7)."""
    cemento = g.entra("MAT-CEM", "10")
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    client.force_login(g.almacenista)
    url = _nueva(g, insumo=cemento.pk, p=g.muros(1).pk)

    def consultas() -> tuple[int, str]:
        ContentType.objects.clear_cache()
        with CaptureQueriesContext(connection) as capturadas:
            respuesta = client.get(url)
        return len(capturadas.captured_queries), respuesta.content.decode()

    con_una, _ = consultas()
    unidades.definir(g.almacenista, cemento, "caja", D("7"))
    unidades.definir(g.almacenista, cemento, "bolsa", D("0.6666666667"))
    con_tres, captura = consultas()

    assert con_tres == con_una
    # Control: la captura sí trae las tres, además de la de Opus.
    (en_unidades,) = capturas(captura)
    assert [u["nombre"] for u in en_unidades] == ["bulto", "bolsa", "caja", "kilo"]


@pytest.mark.parametrize("factor", ["7", "0.3333333333", "3", "0.0166666667"])
def test_sacar_el_maximo_no_se_rechaza(client, g, factor):
    cemento = g.entra("MAT-CEM", "10.3")
    caja = unidades.definir(g.almacenista, cemento, "caja", D(factor))
    client.force_login(g.almacenista)
    url = _nueva(g, insumo=cemento.pk, p=g.muros(1).pk)

    pagina = client.get(url).content.decode()
    (maximos,) = topes(pagina)
    respuesta = client.post(
        url,
        {
            **como_datos(lo_que_manda(pagina, PROTEGIDO)),
            "cantidad": maximos[str(caja.pk)],
            "unidad": caja.pk,
            "recibe": "",
            "otro": "Don",
        },
    )

    assert respuesta.status_code == 302
    assert D(0) <= libro.existencia(cemento) < D(factor)


def test_la_devolucion_al_almacen_trae_lo_por_devolver_como_maximo(client, g):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    salida = salidas.registrar(
        g.almacenista, cemento, g.muros(1), D("200"), unidad=kilo, recibe="Don Chuy"
    )
    salidas.devolver(g.almacenista, salida, D("50"))
    client.force_login(g.almacenista)

    detalle = client.get(reverse("almacen:salida", args=[salida.pk])).content.decode()
    (captura,) = capturas(detalle)
    assert [(u["tope"], u["cifra"], u["opus"]) for u in captura] == [
        ("150", "150", "= 3 bulto de Opus")
    ]
    envio = como_datos(lo_que_manda(detalle, PROTEGIDO))
    client.post(reverse("almacen:devolver", args=[salida.pk]), {**envio, "cantidad": "150"})

    assert salidas.por_devolver(salida) == 0
    assert libro.existencia(cemento) == D("10")


def test_quien_no_tiene_rol_en_la_obra_no_ve_sus_salidas(client, g):
    otra = obra_con_almacen("Alameda")
    client.force_login(otra.almacenista)

    assert client.get(reverse("almacen:salidas", args=[g.obra.pk])).status_code == 403
