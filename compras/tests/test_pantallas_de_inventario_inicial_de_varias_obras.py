"""Las pantallas del inventario inicial de un almacén que surte a varias obras (#216): dicen para
qué obras es y cómo se reparte cada diferencia, y Existencias ofrece hacer otro solo por una obra en
curso que se conectó después. En un almacén de una sola obra no se nota nada de eso.

«Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a Los Fresnos."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import conteos, unidades
from almacen.models import Conteo
from almacen.tests.inventario_inicial import direccion_de
from compras.tests.cumbres import (
    ARENA,
    CEMENTO,
    Etapa,
    conectar,
    contar_y_enviar,
    cumbres,
    enviar,
    etapa,
    hacer,
)
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

DE_LAS_DOS = "Cumbres Etapa 1 y Cumbres Etapa 2"
ANTES_DE_AUTORIZAR = "se capturan antes de autorizarlo"


def _existencias(client, e: Etapa) -> str:
    client.force_login(e.almacenista)
    respuesta = client.get(reverse("almacen:existencias", args=[e.obra.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _ofrece(client, e: Etapa) -> str:
    """Lo que dice Existencias junto al botón de abrir un inventario inicial; vacío si no lo hay."""
    return " ".join(
        texto(forma) for forma in elementos(_existencias(client, e), "[data-abrir-inventario]")
    )


def _pantalla(client, e: Etapa, conteo: Conteo) -> str:
    client.force_login(e.almacenista)
    respuesta = client.get(conteos.enlace(conteo, e.obra))
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(html: str, e: Etapa, clave: str) -> str:
    return elemento(html, f"#insumo-{e.insumo(clave).pk}")


def _reparto(renglon: str) -> list[str]:
    """Lo que toca a cada obra, una por línea."""
    return [
        texto(parte) for parte in elementos(elemento(renglon, "[data-reparto]"), "[data-parte]")
    ]


def test_el_conteo_dice_para_que_obras_es_y_que_parte_toca_a_cada_una(client):
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    assert "¿Alguna de las obras que surte ya estaba en curso" in _ofrece(client, otra)
    client.post(reverse("almacen:inventario_inicial", args=[otra.obra.pk]))
    conteo = conteos.inventario_inicial(una.obra)

    captura = _pantalla(client, una, conteo)

    assert DE_LAS_DOS in texto(elemento(captura, "[data-obras-del-inventario]"))
    instrucciones = texto(elemento(captura, "[data-instrucciones-del-conteo]"))
    assert "se reparte entre las obras según lo que cada una compró antes" in instrucciones
    assert f"Las compras previas de {DE_LAS_DOS} {ANTES_DE_AUTORIZAR}" in instrucciones

    contar_y_enviar(una, conteo, {CEMENTO: "40", ARENA: "5"})
    por_autorizar = _pantalla(client, otra, conteo)
    conteos.autorizar(direccion_de(una.obra), conteo)
    autorizado = _pantalla(client, otra, conteo)

    for html in (por_autorizar, autorizado):
        cemento = _renglon(html, una, CEMENTO)
        assert "Sobrante 40 bulto" in texto(cemento)
        assert _reparto(cemento) == ["30 bulto de Cumbres Etapa 1", "10 bulto de Cumbres Etapa 2"]
        # Nadie compró arena antes: el sobrante es del almacén.
        arena = _renglon(html, una, ARENA)
        assert texto(elemento(arena, "[data-reparto]")) == "No es de ninguna obra"


def test_contado_en_una_unidad_de_compra_el_reparto_va_en_la_de_opus(client):
    """2 toneladas de 20 bulto: lo que toca a cada obra son bultos, no toneladas."""
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    cemento = una.insumo(CEMENTO)
    tonelada = unidades.definir(una.almacenista, cemento, "tonelada", D("20"))
    conteo = conteos.crear_inventario_inicial(una.almacenista, una.obra)
    renglon = conteos.agregar(una.almacenista, conteo, cemento)
    conteos.contar(una.almacenista, renglon, D("2"), unidad=tonelada)
    conteos.terminar(una.almacenista, conteo)

    dice = _renglon(_pantalla(client, una, conteo), una, CEMENTO)

    assert "2 tonelada (40 bulto)" in texto(dice)
    assert _reparto(dice) == ["30 bulto de Cumbres Etapa 1", "10 bulto de Cumbres Etapa 2"]


def test_uno_rechazado_no_reparte_nada(client):
    una, otra = cumbres()
    una.compro(300, 190)
    conteo = enviar(una, {CEMENTO: "40"})
    assert elementos(_pantalla(client, otra, conteo), "[data-reparto]")

    conteos.rechazar(direccion_de(una.obra), conteo, "Falta el segundo patio")

    html = _pantalla(client, otra, conteo)
    assert "Sobrante 40 bulto" in texto(_renglon(html, una, CEMENTO))
    assert elementos(html, "[data-reparto]") == []
    assert "Hacer el inventario inicial" in _ofrece(client, otra)


@pytest.fixture
def con_el_primero():
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    una.compro(100, 195)
    hacer(una, {CEMENTO: "20", ARENA: "8"})
    return una, otra


def test_existencias_ofrece_otro_por_la_obra_en_curso_que_se_conecto_despues(
    client, con_el_primero
):
    una, otra = con_el_primero
    otra.compro(50, 210)
    assert _ofrece(client, una) == ""
    conectar(una, otra)

    for e in (una, otra):
        dice = _ofrece(client, e)
        assert "Sin inventario inicial: Cumbres Etapa 2." in dice
        assert "Hacer otro inventario inicial" in dice

    client.force_login(una.almacenista)  # desde Etapa 1, que abrió el primero
    client.post(reverse("almacen:inventario_inicial", args=[una.obra.pk]))
    segundo = conteos.inventario_inicial(otra.obra)
    captura = _pantalla(client, una, segundo)
    assert "Es el inventario inicial de Cumbres Etapa 2." in texto(
        elemento(captura, "[data-obras-del-inventario]")
    )
    instrucciones = texto(elemento(captura, "[data-instrucciones-del-conteo]"))
    assert "es un ajuste del almacén y no es costo de ninguna obra" in instrucciones
    assert "consumo previo" not in instrucciones
    assert f"Las compras previas de Cumbres Etapa 2 {ANTES_DE_AUTORIZAR}" in instrucciones

    contar_y_enviar(una, segundo, {CEMENTO: "26", ARENA: "7"})
    html = _pantalla(client, otra, segundo)
    cemento, arena = (_renglon(html, una, clave) for clave in (CEMENTO, ARENA))
    assert _reparto(cemento) == ["6 bulto de Cumbres Etapa 2"]
    assert "En menos 1 m3" in texto(arena) and "Consumo previo" not in texto(arena)
    assert texto(elemento(arena, "[data-reparto]")) == "No es de ninguna obra"

    conteos.autorizar(direccion_de(una.obra), segundo)
    hecho = texto(elemento(_existencias(client, una), "[data-inventario-hecho]"))
    assert "Inventario inicial del" in hecho
    assert _ofrece(client, una) == _ofrece(client, otra) == ""


@pytest.mark.parametrize("rol", ["direccion", "residente"])
def test_a_quien_solo_consulta_el_almacen_no_se_le_ofrece_hacer_otro(client, con_el_primero, rol):
    una, otra = con_el_primero
    otra.compro(50, 210)
    conectar(una, otra)
    assert "Hacer otro inventario inicial" in _ofrece(client, una)  # control: hay otro por hacer

    client.force_login(getattr(una, rol))
    existencias = client.get(reverse("almacen:existencias", args=[una.obra.pk]))
    abrir = client.post(reverse("almacen:inventario_inicial", args=[una.obra.pk]))

    assert existencias.status_code == 200
    assert elemento(existencias.text, "[data-inventario-hecho]")
    assert elementos(existencias.text, "[data-abrir-inventario]") == []
    assert abrir.status_code == 403
    assert Conteo.objects.filter(inicial=True).count() == 1


def test_existencias_no_ofrece_otro_por_una_obra_sin_compras_previas(client, con_el_primero):
    una, otra = con_el_primero
    conectar(una, otra)
    abrir = reverse("almacen:inventario_inicial", args=[otra.obra.pk])

    assert _ofrece(client, una) == _ofrece(client, otra) == ""
    respuesta = client.post(abrir)
    existencias = reverse("almacen:existencias", args=[otra.obra.pk])
    assert (respuesta.status_code, respuesta.url) == (302, existencias)
    (rechazo,) = mensajes(client.get(existencias).text)
    assert rechazo.startswith("El almacén ya tiene su inventario inicial")
    assert Conteo.objects.filter(inicial=True).count() == 1

    # Control: con sus compras previas, la misma persona sí lo abre.
    otra.compro(50, 210)
    assert "Sin inventario inicial: Cumbres Etapa 2." in _ofrece(client, otra)
    respuesta = client.post(abrir)
    segundo = conteos.inventario_inicial(otra.obra)
    assert (respuesta.status_code, respuesta.url) == (302, conteos.enlace(segundo, otra.obra))
    assert Conteo.objects.filter(inicial=True).count() == 2


def test_en_un_almacen_de_una_sola_obra_no_se_habla_de_reparto(client):
    fresnos = etapa("Los Fresnos")
    fresnos.compro(40, 375, ARENA)
    dice = _ofrece(client, fresnos)
    assert "¿La obra ya estaba en curso en su fecha de corte? Cuenta una sola vez" in dice
    conteo = conteos.crear_inventario_inicial(fresnos.almacenista, fresnos.obra)
    captura = _pantalla(client, fresnos, conteo)
    contar_y_enviar(fresnos, conteo, {ARENA: "8"})
    por_autorizar = _pantalla(client, fresnos, conteo)
    conteos.autorizar(direccion_de(fresnos.obra), conteo)

    for html in (captura, por_autorizar, _pantalla(client, fresnos, conteo)):
        assert elementos(html, "[data-obras-del-inventario]") == []
        assert elementos(html, "[data-reparto]") == []
    assert "Sobrante 8 m3" in texto(_renglon(por_autorizar, fresnos, ARENA))
    instrucciones = texto(elemento(captura, "[data-instrucciones-del-conteo]"))
    assert "Cuenta lo que hay en el almacén" in instrucciones
    assert "se reparte" not in instrucciones
    # En una sola obra, las que se capturen después sí descuentan el sobrante.
    assert ANTES_DE_AUTORIZAR not in instrucciones
    assert _ofrece(client, fresnos) == ""
