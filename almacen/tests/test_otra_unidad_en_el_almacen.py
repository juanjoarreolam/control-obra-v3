"""El selector de unidad con «Otra unidad…» (`almacen/_selector_de_unidad.html`) en la salida y el
envío de traspaso: ofrece la de Opus y las unidades que le aplican al insumo, arranca en la última
con que se capturó ese tipo de documento en la obra y, sin JavaScript, «Otra unidad…» lleva a la
página de unidades y regresa a la captura. Con JavaScript abre la ventana (las pruebas en
navegador: `test_otra_unidad_del_almacen_en_navegador.py`)."""

import html
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils.http import urlencode

from almacen import salidas, traspasos, unidades
from almacen.tests.test_salidas import obra_con_almacen
from tests.capturas import capturas
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return obra_con_almacen()


def _nueva_salida(g, insumo) -> str:
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return f"{url}?insumo={insumo.pk}&p={g.muros(1).pk}"


def _selector(pagina: str, insumo) -> str:
    return elemento(pagina, f"[data-selector-de-unidad={insumo.pk}]")


def _opciones(selector: str) -> list[str]:
    return re.findall(r"<option [^>]*>([^<]*)</option>", selector)


def _arranca_en(pagina: str, insumo) -> str:
    """El texto de la opción elegida en el selector de unidad del insumo."""
    (elegida,) = re.findall(r"<option [^>]*selected>([^<]*)</option>", _selector(pagina, insumo))
    return elegida


def _href(enlace: str) -> str:
    return _atributo(enlace, "href")


def _atributo(elemento_html: str, nombre: str) -> str:
    """El valor del atributo `nombre` de la primera etiqueta que lo trae."""
    return html.unescape(re.search(rf'{nombre}="([^"]*)"', elemento_html).group(1))


def _renglon(pagina: str, insumo) -> str:
    """La captura (`data-captura`) del insumo en una página con varias."""
    marca = f'data-selector-de-unidad="{insumo.pk}"'
    (renglon,) = [r for r in elementos(pagina, "[data-captura]") if marca in r]
    return renglon


def _convertir(client, captura: str, insumo, *, a, cantidad: str) -> dict:
    """Lo que static/js/capturas.js le pide al almacén al cambiar la captura del insumo, con
    `cantidad` escrita en la de Opus, a la unidad `a`, que la página aún no trae (la recién dada
    de alta en la ventana): la ruta y los decimales del selector, las cifras en la de Opus del
    molde y el máx de la de Opus."""
    selector = _selector(captura, insumo)
    molde = elemento(captura, "[data-molde-de-unidad]")
    (en_opus,) = [u for u in capturas(captura)[0] if u["opcion"] == ""]
    consulta = urlencode(
        {
            "a": a.pk,
            "decimales": _atributo(selector, "data-decimales"),
            "de": "",
            "cantidad": cantidad,
            "tope_de": en_opus["tope"],
        }
    )
    ruta = _atributo(selector, "data-convertir")
    respuesta = client.get(f"{ruta}?{_atributo(molde, 'data-en-opus')}&{consulta}")
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()


def test_la_salida_ofrece_las_que_aplican_y_otra_unidad_que_regresa_a_la_captura(client, g):
    cemento = g.entra("MAT-CEM", "10")
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    # Alameda da de alta el saco de su cemento: la misma clave y unidad de Opus, le aplica.
    alameda = obra_con_almacen("Alameda")
    unidades.definir(alameda.almacenista, alameda.insumo("MAT-CEM"), "saco", D("0.5"))
    captura = _nueva_salida(g, cemento)
    client.force_login(g.almacenista)

    selector = _selector(client.get(captura).text, cemento)
    assert _opciones(selector) == ["bulto (de Opus)", "1 kilo = 0.02 bulto", "1 saco = 0.5 bulto"]
    enlace = elemento(selector, "[data-otra-unidad]")
    assert "Otra unidad…" in enlace
    respuesta = client.post(_href(enlace), {"nombre": "costal", "factor": "0.04"})

    assert respuesta.status_code == 302
    assert respuesta.url == captura
    assert "1 costal = 0.04 bulto" in _selector(client.get(captura).text, cemento)


def test_la_salida_arranca_en_la_ultima_unidad_con_que_salio_el_insumo_en_la_obra(client, g):
    cemento = g.entra("MAT-CEM", "10")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    saco = unidades.definir(g.almacenista, cemento, "saco", D("0.5"))  # la última dada de alta
    alameda = obra_con_almacen("Alameda")
    cemento_alameda = alameda.entra("MAT-CEM", "10")
    captura = _nueva_salida(g, cemento)
    client.force_login(g.almacenista)
    # Sin ninguna salida, en la de Opus aunque tenga unidades de compra.
    assert _arranca_en(client.get(captura).text, cemento) == "bulto (de Opus)"

    salidas.registrar(g.almacenista, cemento, g.muros(1), D("4"), unidad=saco, recibe="Don Chuy")
    # Después, el cemento se envía en kilo (otro tipo de documento) y Alameda, que comparte la
    # clave, le da salida en kilo: ninguna de las dos cambia con cuál arranca la salida aquí.
    traspasos.enviar(
        g.almacenista, g.obra, alameda.obra, [traspasos.PorEnviar(cemento, D("50"), kilo)]
    )
    salidas.registrar(
        alameda.almacenista, cemento_alameda, alameda.muros(1), D("50"), unidad=kilo, recibe="Lalo"
    )

    assert _arranca_en(client.get(captura).text, cemento) == "1 saco = 0.5 bulto"


def test_el_envio_lleva_el_selector_con_otra_unidad_en_cada_renglon_aunque_no_tenga_unidades(
    client, g
):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    unidades.definir(g.almacenista, cemento, "saco", D("0.5"))
    envio = reverse("almacen:enviar_traspaso", args=[g.obra.pk])
    client.force_login(g.almacenista)

    pagina = client.get(envio).text
    del_cemento, de_la_arena = _selector(pagina, cemento), _selector(pagina, arena)
    assert _opciones(del_cemento) == [
        "bulto (de Opus)",
        "1 kilo = 0.02 bulto",
        "1 saco = 0.5 bulto",
    ]
    assert _opciones(de_la_arena) == ["m3 (de Opus)"]
    assert "Otra unidad…" in elemento(del_cemento, "[data-otra-unidad]")
    enlace = elemento(de_la_arena, "[data-otra-unidad]")
    assert "Otra unidad…" in enlace
    respuesta = client.post(_href(enlace), {"nombre": "PZA", "factor": "0.00672"})

    assert respuesta.url == envio
    de_vuelta = client.get(envio).text
    assert _opciones(_selector(de_vuelta, arena)) == ["m3 (de Opus)", "1 PZA = 0.00672 m3"]
    assert "PZA" not in _selector(de_vuelta, cemento)  # control: es de otra clave


def test_el_envio_arranca_cada_insumo_en_la_ultima_unidad_con_que_se_envio_de_la_obra(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    kilo = unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    saco = unidades.definir(g.almacenista, cemento, "saco", D("0.5"))
    unidades.definir(g.almacenista, arena, "lata", D("0.019"))
    alameda = obra_con_almacen("Alameda")
    envio = reverse("almacen:enviar_traspaso", args=[g.obra.pk])
    client.force_login(g.almacenista)
    assert _arranca_en(client.get(envio).text, cemento) == "bulto (de Opus)"

    por_enviar = [traspasos.PorEnviar(cemento, D("2"), saco), traspasos.PorEnviar(arena, D("0.5"))]
    traspasos.enviar(g.almacenista, g.obra, alameda.obra, por_enviar)
    # Después sale en kilo: es otro tipo de documento.
    salidas.registrar(g.almacenista, cemento, g.muros(1), D("50"), unidad=kilo, recibe="Don Chuy")

    pagina = client.get(envio).text
    assert _arranca_en(pagina, cemento) == "1 saco = 0.5 bulto"
    assert _arranca_en(pagina, arena) == "m3 (de Opus)"  # tiene lata, pero se envió en Opus


def test_la_salida_convierte_lo_escrito_a_la_que_se_da_de_alta_sin_pasar_de_la_existencia(
    client, g
):
    arena = g.entra("MAT-ARE", "1.5")
    client.force_login(g.almacenista)
    (captura,) = elementos(client.get(_nueva_salida(g, arena)).text, "[data-captura]")
    molde = elemento(captura, "[data-molde-de-unidad]")
    assert 'data-aviso="Rebasa la existencia: {acepta} {nombre} = 1.5 m3 de Opus."' in molde
    # La ventana da de alta PZA con la página abierta: la captura aún no la trae.
    pza = unidades.definir(g.almacenista, arena, "PZA", D("0.00672"))

    convertido = _convertir(client, captura, arena, a=pza, cantidad="1.5")

    # 1.5 m3 son 223.2142857142|857… PZA: a los 10 decimales del campo, 223.2142857143, que pasa
    # de la existencia; su máx, hacia abajo, es 223.2142857142. El almacén acepta hasta
    # 223.2143357142: lo que difiere de la existencia en menos de 0.00005 PZA (el tope del resto de
    # convertir) se la lleva toda.
    assert convertido == {
        "nombre": "PZA",
        "cifras": {"cifra": "223.2143"},
        "topes": {
            "tope": {"campo": "223.2142857142", "texto": "223.2143"},
            "acepta": {"campo": "223.2143357142", "texto": "223.2143"},
        },
        "cantidad": "223.2142857142",
    }


def test_la_que_se_da_de_alta_en_la_salida_avisa_contra_lo_que_acepta_el_almacen(client, g):
    """15 m3 de arena y «caja» (1 caja = 7 m3) dada de alta con la página abierta: 2.1428571428|57…
    caja. «Máx» escribe 2.1428571428; el aviso compara contra lo que acepta el almacén, que pasa
    de él por el residuo de convertir, y lo escribe hacia abajo: «2.1428», no «2.1429»."""
    arena = g.entra("MAT-ARE", "15")
    client.force_login(g.almacenista)
    (captura,) = elementos(client.get(_nueva_salida(g, arena)).text, "[data-captura]")
    molde = elemento(captura, "[data-molde-de-unidad]")
    caja = unidades.definir(g.almacenista, arena, "caja", D("7"))

    convertido = _convertir(client, captura, arena, a=caja, cantidad="2")

    assert 'data-aviso="Rebasa la existencia: {acepta} {nombre} = 15 m3 de Opus."' in molde
    assert convertido["topes"]["tope"] == {"campo": "2.1428571428", "texto": "2.1429"}
    acepta = convertido["topes"]["acepta"]
    assert acepta["texto"] == "2.1428"
    assert D("2.1428571428") < D(acepta["campo"]) < D("2.1429")


def test_cada_renglon_del_envio_convierte_con_la_existencia_de_su_insumo(client, g):
    cemento, arena = g.entra("MAT-CEM", "10"), g.entra("MAT-ARE", "1.5")
    unidades.definir(g.almacenista, cemento, "kilo", D("0.02"))
    client.force_login(g.almacenista)
    pagina = client.get(reverse("almacen:enviar_traspaso", args=[g.obra.pk])).text
    pza = unidades.definir(g.almacenista, arena, "PZA", D("0.00672"))
    costal = unidades.definir(g.almacenista, cemento, "costal", D("0.4"))

    de_la_arena = _convertir(client, _renglon(pagina, arena), arena, a=pza, cantidad="1.5")
    del_cemento = _convertir(client, _renglon(pagina, cemento), cemento, a=costal, cantidad="3")

    assert (de_la_arena["cifras"], de_la_arena["cantidad"]) == (
        {"cifra": "223.2143"},
        "223.2142857142",
    )
    # 10 bulto son 25 costal; lo escrito, 3 bulto, 7.5 costal, no llega al máx.
    assert (del_cemento["cifras"], del_cemento["topes"]["tope"]["campo"]) == ({"cifra": "25"}, "25")
    assert del_cemento["cantidad"] == "7.5"
