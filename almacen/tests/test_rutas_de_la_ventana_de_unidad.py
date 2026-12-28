"""Las rutas JSON de la ventana «Otra unidad…» (static/js/otra-unidad.js): buscar en el catálogo
de unidades y dar de alta una unidad para un insumo. Las usa quien da de alta unidades en la obra
del insumo; los demás reciben 403. La de convertir lo escrito al cambiar de unidad
(static/js/capturas.js), quien abre ahí una captura con el selector, aunque no dé de alta.

Arboleda y Fresnos tienen el cemento MAT-CEM en ton; la arena MAT-ARE de Arboleda es de otra
clave."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils.http import urlencode

from almacen import topes, unidades
from almacen.tests.test_libro import _insumo
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


@dataclass
class _Obras:
    residente: object  # de Arboleda
    direccion: object  # de Arboleda: ve las requisiciones, pero no da de alta unidades
    compras: object
    cemento: object  # de Arboleda
    cemento_fresnos: object
    arena: object  # de Arboleda


@pytest.fixture
def o():
    arboleda, fresnos = crear_obra("Arboleda"), crear_obra("Fresnos")
    usuarios = {rol: crear_usuario(rol) for rol in ("residente", "direccion", "compras")}
    for rol, usuario in usuarios.items():
        asignar(usuario, rol, arboleda)
    return _Obras(
        **usuarios,
        cemento=_insumo(arboleda, "MAT-CEM", "ton"),
        cemento_fresnos=_insumo(fresnos, "MAT-CEM", "ton"),
        arena=_insumo(arboleda, "MAT-ARE", "m3"),
    )


def _url(nombre, insumo):
    return reverse(f"almacen:{nombre}", args=[insumo.pk])


def test_la_busqueda_dice_si_el_insumo_ya_tiene_cada_unidad(client, o):
    pza = unidades.definir(o.compras, o.cemento_fresnos, "PZA", D("0.00672"))
    unidades.definir(o.compras, o.arena, "PAQUETE", D("0.25"))
    client.force_login(o.residente)

    respuesta = client.get(_url("catalogo_de_unidades", o.cemento), {"q": "p"})

    assert respuesta.json() == {
        "unidades": [
            {"nombre": "PAQUETE", "ya_la_tiene": None},
            {
                "nombre": "PZA",
                "ya_la_tiene": {"valor": str(pza.pk), "etiqueta": "1 PZA = 0.00672 ton"},
            },
        ]
    }
    # La unidad de Opus del insumo también la tiene: es la primera opción del selector.
    respuesta = client.get(_url("catalogo_de_unidades", o.cemento), {"q": "To."})
    assert respuesta.json() == {
        "unidades": [{"nombre": "ton", "ya_la_tiene": {"valor": "", "etiqueta": "ton (de Opus)"}}]
    }


def test_quien_no_da_de_alta_unidades_en_la_obra_del_insumo_recibe_403(client, o):
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", o.cemento_fresnos.obra)
    alta = {"nombre": "PZA", "factor": "0.00672"}

    # Dirección ve las requisiciones de Arboleda, pero no da de alta unidades.
    client.force_login(o.direccion)
    assert client.get(_url("catalogo_de_unidades", o.cemento), {"q": "t"}).status_code == 403
    assert client.post(_url("alta_de_unidad", o.cemento), alta).status_code == 403
    # El almacenista de Fresnos las da de alta en Fresnos, no en Arboleda.
    client.force_login(almacenista)
    assert client.get(_url("catalogo_de_unidades", o.cemento), {"q": "t"}).status_code == 403
    assert client.post(_url("alta_de_unidad", o.cemento), alta).status_code == 403
    assert unidades.de(o.cemento) == []

    # Control: el mismo almacenista, desde el cemento de Fresnos, sí.
    assert client.get(_url("catalogo_de_unidades", o.cemento_fresnos), {"q": "t"}).json() == {
        "unidades": [{"nombre": "ton", "ya_la_tiene": {"valor": "", "etiqueta": "ton (de Opus)"}}]
    }
    assert client.post(_url("alta_de_unidad", o.cemento_fresnos), alta).status_code == 201
    assert [u.nombre for u in unidades.de(o.cemento)] == ["PZA"]


def test_el_alta_responde_la_unidad_como_opcion_del_selector(client, o):
    client.force_login(o.residente)

    respuesta = client.post(
        _url("alta_de_unidad", o.cemento), {"nombre": "PZA", "factor": "0.00672"}
    )

    assert respuesta.status_code == 201
    (pza,) = unidades.de(o.cemento)
    assert respuesta.json() == {"unidad": {"valor": str(pza.pk), "etiqueta": "1 PZA = 0.00672 ton"}}
    assert (pza.dada_de_alta_por, pza.obra) == (o.residente, o.cemento.obra)
    assert unidades.de(o.cemento_fresnos) == [pza]


def test_la_equivalencia_escrita_al_reves_se_guarda_como_uno_entre_lo_escrito(client, o):
    client.force_login(o.residente)

    # «1 ton = 148.8 PZA»: 1/148.8 = 0.006720430107…, a diez decimales.
    respuesta = client.post(
        _url("alta_de_unidad", o.cemento),
        {"nombre": "PZA", "factor": "148.8", "sentido": "al_reves"},
    )

    assert respuesta.status_code == 201
    assert respuesta.json()["unidad"]["etiqueta"] == "1 PZA = 0.0067204301 ton"
    assert [(u.nombre, u.factor) for u in unidades.de(o.cemento)] == [("PZA", D("0.0067204301"))]
    # Control: escrita al derecho, se guarda tal cual.
    client.post(_url("alta_de_unidad", o.arena), {"nombre": "PZA", "factor": "148.8"})
    assert [(u.nombre, u.factor) for u in unidades.de(o.arena)] == [("PZA", D("148.8"))]


@pytest.mark.parametrize(
    ("datos", "lectura"),
    [
        ({"nombre": "PZA", "factor": "0.00672"}, "1 ton = 148.8095238095 PZA"),
        ({"nombre": "PZA", "factor": "148.8", "sentido": "al_reves"}, "1 PZA = 0.0067204301 ton"),
        # Lo que aún no se puede leer: sin factor, factor cero o sin nombre.
        ({"nombre": "PZA", "factor": ""}, ""),
        ({"nombre": "PZA", "factor": "0"}, ""),
        ({"nombre": "", "factor": "148.8", "sentido": "al_reves"}, ""),
    ],
)
def test_la_ventana_lee_la_equivalencia_al_reves_antes_de_guardar(client, o, datos, lectura):
    client.force_login(o.residente)

    respuesta = client.get(_url("equivalencia_de_unidad", o.cemento), datos)

    assert respuesta.json() == {"lectura": lectura}
    assert unidades.de(o.cemento) == []


def test_quien_no_da_de_alta_unidades_no_lee_la_equivalencia(client, o):
    datos = {"nombre": "PZA", "factor": "0.00672"}
    client.force_login(o.direccion)
    assert client.get(_url("equivalencia_de_unidad", o.cemento), datos).status_code == 403
    # Control: el residente de la misma obra, sí.
    client.force_login(o.residente)
    assert client.get(_url("equivalencia_de_unidad", o.cemento), datos).status_code == 200


def test_un_nombre_nuevo_que_se_parece_a_otro_pide_confirmarlo(client, o):
    unidades.definir(o.compras, o.arena, "PZA", D("0.001"))
    client.force_login(o.residente)
    url = _url("alta_de_unidad", o.cemento)

    respuesta = client.post(url, {"nombre": "pzas", "factor": "0.0134"})

    assert (respuesta.status_code, respuesta.json()) == (200, {"parecidos": ["PZA"]})
    assert unidades.de(o.cemento) == []
    # Confirmado, se agrega de todos modos.
    respuesta = client.post(url, {"nombre": "pzas", "factor": "0.0134", "confirmar": "1"})
    assert respuesta.status_code == 201
    assert [(u.nombre, u.factor) for u in unidades.de(o.cemento)] == [("pzas", D("0.0134"))]


def test_un_nombre_que_ya_esta_en_el_catalogo_se_agrega_sin_preguntar(client, o):
    unidades.definir(o.compras, o.arena, "PZA", D("0.001"))
    unidades.definir(o.compras, o.arena, "PZAS", D("0.002"))
    client.force_login(o.residente)

    respuesta = client.post(
        _url("alta_de_unidad", o.cemento), {"nombre": "Pza.", "factor": "0.00672"}
    )

    assert respuesta.status_code == 201
    assert [(u.nombre, u.factor) for u in unidades.de(o.cemento)] == [("PZA", D("0.00672"))]


def test_si_la_clave_ya_tiene_la_unidad_responde_la_que_tiene(client, o):
    pza = unidades.definir(o.compras, o.cemento_fresnos, "PZA", D("0.00672"))
    client.force_login(o.residente)

    respuesta = client.post(
        _url("alta_de_unidad", o.cemento), {"nombre": "pza.", "factor": "0.007"}
    )

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "ya_existe": {"valor": str(pza.pk), "etiqueta": "1 PZA = 0.00672 ton"},
        "mensaje": "La unidad «PZA» ya existe para la clave MAT-CEM: 1 PZA = 0.00672 ton.",
    }
    assert [(u.nombre, u.factor) for u in unidades.de(o.cemento)] == [("PZA", D("0.00672"))]


@pytest.mark.parametrize(
    ("datos", "error"),
    [
        (
            {"nombre": "Ton.", "factor": "2"},
            "«Ton.» es la unidad de Opus de «MAT-CEM Insumo MAT-CEM».",
        ),
        (
            {"nombre": "PZA", "factor": "0"},
            "Escribe el nombre de la unidad y un factor mayor que cero.",
        ),
        (
            {"nombre": " ", "factor": "2"},
            "Escribe el nombre de la unidad y un factor mayor que cero.",
        ),
    ],
)
def test_lo_que_no_se_puede_dar_de_alta_responde_el_error(client, o, datos, error):
    client.force_login(o.residente)

    respuesta = client.post(_url("alta_de_unidad", o.cemento), datos)

    assert (respuesta.status_code, respuesta.json()) == (400, {"error": error})
    assert unidades.de(o.cemento) == []


def test_convertir_pasa_lo_escrito_a_la_otra_unidad_sin_pasar_del_max(client, o):
    pza = unidades.definir(o.compras, o.cemento_fresnos, "PZA", D("0.00672"))
    cubeta = unidades.definir(o.compras, o.cemento, "cubeta", D("0.003"))
    client.force_login(o.residente)
    url = _url("convertir_unidad", o.cemento)

    def convertida(de, a, cantidad, **topes):
        datos = {"de": de, "a": a, "decimales": "4", "cantidad": cantidad, **topes}
        respuesta = client.get(url, datos)
        assert respuesta.status_code == 200
        return respuesta.json()["cantidad"]

    # 1.5 ton rebasan el máx de 0.8: pasan tal cual, a los 4 decimales del campo.
    assert convertida("", pza.pk, "1.5", tope_de="0.8", tope_a="119.0476") == "223.2143"
    assert convertida(pza.pk, "", "223.2143") == "1.5"
    # En el máx de 0.8 ton se queda en el de la cubeta: 0.8 / 0.003 = 266.666…, HALF_UP 266.6667.
    assert convertida("", cubeta.pk, "0.8", tope_de="0.8", tope_a="266.6666") == "266.6666"
    assert convertida("", cubeta.pk, "0.8") == "266.6667"


def test_convertir_lee_la_coma_de_miles_como_la_captura_del_conteo(client, o):
    """El conteo guarda «1,500» como 1500 (`almacen.cifras.sin_coma_de_miles`, la regla de la
    requisición): al cambiar de unidad, la ruta lo lee igual, en lugar de rechazarlo y regresar el
    selector a la unidad anterior."""
    cubeta = unidades.definir(o.compras, o.cemento, "cubeta", D("0.003"))
    client.force_login(o.residente)

    respuesta = client.get(
        _url("convertir_unidad", o.cemento),
        {"de": cubeta.pk, "a": "", "decimales": "4", "cantidad": "1,500", "tope_de": "2,000"},
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["cantidad"] == "4.5"  # 1500 cubetas de 0.003 ton


def test_convertir_no_lee_como_cifra_una_coma_que_no_es_de_miles(client, o):
    """«12,5» en el conteo no es una cantidad: al cambiar de unidad, la ruta tampoco la convierte
    (el selector regresa)."""
    kilo = unidades.definir(o.compras, o.cemento, "kilo", D("0.001"))
    client.force_login(o.residente)
    url = _url("convertir_unidad", o.cemento)

    respuesta = client.get(url, {"de": "", "a": kilo.pk, "decimales": "10", "cantidad": "12,5"})

    assert respuesta.status_code == 400
    assert respuesta.json() == {"error": "«12,5» no es una cifra."}
    # Control: «12.5» ton son 12500 kilo.
    control = client.get(url, {"de": "", "a": kilo.pk, "decimales": "10", "cantidad": "12.5"})
    assert control.json() == {"nombre": "kilo", "cantidad": "12500"}


def test_convertir_pasa_el_precio_escrito_al_que_vale_lo_mismo_en_la_otra_unidad(client, o):
    pza = unidades.definir(o.compras, o.cemento_fresnos, "PZA", D("0.00672"))
    cubeta = unidades.definir(o.compras, o.cemento, "cubeta", D("0.003"))
    client.force_login(o.compras)
    url = _url("convertir_unidad", o.cemento)

    def convertido(de, a, precio, **otros):
        datos = {"de": de, "a": a, "decimales_del_precio": "4", "precio": precio, **otros}
        respuesta = client.get(url, datos)
        assert respuesta.status_code == 200
        return respuesta.json()

    # $3,500 la ton son 3500 × 0.00672 = $23.52 la PZA (un precio va al revés que una cantidad);
    # la cotización no tiene campo de cantidad: no manda sus decimales.
    assert convertido("", pza.pk, "3500") == {
        "nombre": "PZA",
        "precio": "23.52",
        "el_precio_era": "$3,500.00",
        "se_convirtio": "Convertimos $3,500.00 por ton a $23.52 por PZA.",
    }
    # $100 la PZA son 14,880.95238… la ton, HALF_UP a los 4 decimales del campo.
    assert convertido(pza.pk, "", "100") == {
        "nombre": "ton",
        "precio": "14880.9524",
        "el_precio_era": "$100.00",
        "se_convirtio": "Convertimos $100.00 por PZA a $14,880.9524 por ton.",
    }
    # De la cubeta a la PZA: 2 / 0.003 × 0.00672.
    assert convertido(cubeta.pk, pza.pk, "2")["precio"] == "4.48"
    # Con la cantidad (compras previas), cada una a los decimales de su campo: 1.5 / 0.00672 a
    # diez y 100 × 0.00672 = 0.672 a dos.
    los_dos = convertido(
        "", pza.pk, "100", cantidad="1.5", decimales="10", decimales_del_precio="2"
    )
    assert (los_dos["cantidad"], los_dos["precio"]) == ("223.2142857143", "0.67")


def test_convertir_no_dice_que_convirtio_un_precio_que_quedo_igual(client, o):
    """Una unidad que vale lo mismo que la de Opus no cambia el precio: no hay nada que avisar."""
    tonelada = unidades.definir(o.compras, o.cemento, "tonelada", D("1"))
    client.force_login(o.compras)

    respuesta = client.get(
        _url("convertir_unidad", o.cemento),
        {"de": "", "a": tonelada.pk, "decimales_del_precio": "4", "precio": "3500"},
    )

    assert respuesta.json() == {"nombre": "tonelada", "precio": "3500"}


def _con_el_molde(client, insumo, molde, **datos) -> dict:
    """Lo que static/js/capturas.js le pide al almacén con la consulta de un molde."""
    url = f"{_url('convertir_unidad', insumo)}?{molde.en_opus}&{urlencode(datos)}"
    respuesta = client.get(url)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def test_convertir_da_las_cifras_de_la_unidad_recien_dada_de_alta(client, o):
    """La unidad que se acaba de dar de alta no trae sus cifras en la página: se convierten las
    de la de Opus. Las cifras (lo por requisitar, la existencia…) van HALF_UP y los máx hacia
    abajo, a los decimales del campo: escritos para el campo y para leerse."""
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    client.force_login(o.residente)
    molde = topes.molde(
        o.cemento,
        cifra_en_opus=D("0.8"),
        medida_en_opus=D("10"),
        partes_en_opus=[D("10")],
        de_la_obra_en_opus=D("0.5"),
        de_motivo="Rebasa lo por requisitar.",
    )

    assert _con_el_molde(client, o.cemento, molde, a=pza.pk, decimales="4") == {
        "nombre": "PZA",
        "cifras": {"cifra": "119.0476", "medida": "1,488.0952"},
        "topes": {
            # 0.5 / 0.00672 = 74.40476…: hacia abajo, no 74.4048.
            "tope": {"campo": "74.4047", "texto": "74.4047"},
            "sin-motivo": {"campo": "1488.0952", "texto": "1,488.0952"},
        },
    }


def test_el_max_de_un_molde_de_dos_partes_baja_cada_parte_y_las_suma(client, o):
    """Dos lotes de 0.33335 ton, el campo a 4 decimales y PZA = 0.00672 ton: 0.33335 / 0.00672 es
    49.60565…, que baja a 49.6056. La suma bajada de una vez daría 99.2113; los máx en ton ya
    bajados a 4 decimales (0.3333 cada uno), 99.1964."""
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    client.force_login(o.residente)
    molde = topes.molde(
        o.cemento,
        cifra_en_opus=D("0.6667"),
        partes_en_opus=[D("0.33335"), D("0.33335")],
        de_motivo="Rebasa lo por requisitar.",
    )

    maximos = _con_el_molde(client, o.cemento, molde, a=pza.pk, decimales="4")["topes"]

    assert maximos == {
        "tope": {"campo": "99.2112", "texto": "99.2112"},
        "sin-motivo": {"campo": "99.2112", "texto": "99.2112"},
    }
    # 99.2 no pide motivo; control: 99.22 sí lo pide.
    assert D("99.2") <= D(maximos["sin-motivo"]["campo"]) < D("99.22")


def test_el_molde_de_una_parte_no_trae_umbral_de_motivo(client, o):
    """La salida y el envío de traspaso: su único máx es la existencia, y no piden motivo."""
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    client.force_login(o.residente)
    molde = topes.molde(o.cemento, cifra_en_opus=D("0.8"), partes_en_opus=[D("0.8")])

    assert _con_el_molde(client, o.cemento, molde, a=pza.pk, decimales="4") == {
        "nombre": "PZA",
        "cifras": {"cifra": "119.0476"},
        "topes": {"tope": {"campo": "119.0476", "texto": "119.0476"}},
    }


@pytest.mark.parametrize("de_la_obra", [D("0"), D("-1.5")])
def test_sin_saldo_de_la_obra_no_hay_max_pero_el_umbral_del_motivo_sigue(client, o, de_la_obra):
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    client.force_login(o.residente)
    molde = topes.molde(
        o.cemento,
        cifra_en_opus=D("0.8"),
        partes_en_opus=[D("0.8")],
        de_la_obra_en_opus=de_la_obra,
        de_motivo="Rebasa lo por requisitar.",
    )

    assert _con_el_molde(client, o.cemento, molde, a=pza.pk, decimales="4")["topes"] == {
        "tope": {"campo": "0", "texto": "0"},
        "sin-motivo": {"campo": "119.0476", "texto": "119.0476"},
    }


def test_lo_escrito_en_la_recien_dada_de_alta_no_pasa_de_su_max(client, o):
    cubeta = unidades.definir(o.compras, o.cemento, "cubeta", D("0.003"))
    client.force_login(o.residente)
    molde = topes.molde(o.cemento, cifra_en_opus=D("0.8"), partes_en_opus=[D("0.8")])

    convertido = _con_el_molde(
        client, o.cemento, molde, de="", a=cubeta.pk, decimales="4", cantidad="0.8", tope_de="0.8"
    )

    assert convertido["cantidad"] == "266.6666"
    assert convertido["topes"]["tope"]["campo"] == "266.6666"


def test_convertir_solo_a_las_unidades_del_insumo(client, o):
    paquete = unidades.definir(o.compras, o.arena, "PAQUETE", D("0.25"))
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    client.force_login(o.residente)
    url = _url("convertir_unidad", o.cemento)

    # El paquete es de la arena, otra clave.
    respuesta = client.get(url, {"de": "", "a": paquete.pk, "decimales": "4", "cantidad": "1"})
    assert (respuesta.status_code, respuesta.json()) == (
        400,
        {"error": "Esa unidad no es de «MAT-CEM Insumo MAT-CEM»."},
    )
    respuesta = client.get(url, {"de": paquete.pk, "a": "", "decimales": "4", "cantidad": "1"})
    assert respuesta.status_code == 400
    # Control: la PZA del cemento, sí.
    respuesta = client.get(url, {"de": "", "a": pza.pk, "decimales": "4", "cantidad": "1"})
    assert respuesta.json() == {"nombre": "PZA", "cantidad": "148.8095"}


@pytest.mark.parametrize(
    "datos",
    [
        {"decimales": "x", "cantidad": "1"},
        {"decimales": "11", "cantidad": "1"},
        {"decimales": "4", "cantidad": "uno"},
        {"decimales": "4", "cantidad": "NaN"},
        {"decimales": "4", "cifra.cifra": "Infinity"},
        {"decimales": "4", "parte": "uno"},
        {"decimales": "x", "parte": "1"},
        {"decimales": "4", "parte": "1", "de_la_obra": "uno"},
        {"decimales": "4", "decimales_del_precio": "4", "precio": "uno"},
        {"decimales": "4", "decimales_del_precio": "x", "precio": "3500"},
        # El precio, a los decimales de su campo: sin ellos no se sabe a cuántos.
        {"decimales": "4", "precio": "3500"},
    ],
)
def test_convertir_rechaza_lo_que_no_es_una_cifra(client, o, datos):
    client.force_login(o.residente)

    respuesta = client.get(_url("convertir_unidad", o.cemento), {"de": "", "a": "", **datos})

    assert respuesta.status_code == 400
    # Control: con cifras, convierte.
    respuesta = client.get(
        _url("convertir_unidad", o.cemento), {"de": "", "a": "", "decimales": "4", "cantidad": "2"}
    )
    assert respuesta.json() == {"nombre": "ton", "cantidad": "2"}


def test_quien_no_abre_ninguna_captura_con_el_selector_no_convierte(client, o):
    datos = {"de": "", "a": "", "decimales": "4", "cantidad": "2"}
    # Dirección ve requisiciones y autoriza ajustes, pero no captura nada con el selector.
    client.force_login(o.direccion)
    assert client.get(_url("convertir_unidad", o.cemento), datos).status_code == 403
    # Control: el residente de la misma obra, sí.
    client.force_login(o.residente)
    assert client.get(_url("convertir_unidad", o.cemento), datos).status_code == 200


def test_quien_solo_solicita_ajustes_convierte_pero_no_busca_ni_da_de_alta(client, o):
    solicita = con_rol(
        crear_administrador(), crear_usuario("solicita"), o.cemento.obra, Accion.SOLICITAR_AJUSTES
    )
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))
    alta = {"nombre": "SACO", "factor": "0.05"}
    client.force_login(solicita)

    # El ajuste y el conteo físico convierten lo escrito al cambiar de unidad.
    convertido = client.get(
        _url("convertir_unidad", o.cemento),
        {"de": "", "a": pza.pk, "decimales": "4", "cantidad": "1.5"},
    )
    assert convertido.json() == {"nombre": "PZA", "cantidad": "223.2143"}
    # La ventana, no: es de quien da de alta unidades.
    assert client.get(_url("catalogo_de_unidades", o.cemento), {"q": "s"}).status_code == 403
    assert client.get(_url("equivalencia_de_unidad", o.cemento), alta).status_code == 403
    assert client.post(_url("alta_de_unidad", o.cemento), alta).status_code == 403
    # Ni en otra obra: la regla es de la obra del insumo.
    assert (
        client.get(
            _url("convertir_unidad", o.cemento_fresnos),
            {"de": "", "a": "", "decimales": "4", "cantidad": "2"},
        ).status_code
        == 403
    )
    assert [u.nombre for u in unidades.de(o.cemento)] == ["PZA"]
