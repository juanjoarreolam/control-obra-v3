"""Cambiar solo la unidad de un renglón ya contado no es volver a contar (spec #186): se ve en la
unidad nueva, conserva lo contado en la unidad de Opus y lo registrado, y no hace autor del conteo.
Con un cambio de unidad el navegador convierte la cifra; aquí se manda ya convertida, y que la
convierta está en `test_otra_unidad_en_ajustes_y_conteos_en_navegador.py`.

En Arboleda, Pedro contó 500 KG de cemento con 500 registrados («1 BULTO = 50 KG» y «1 TARIMA =
1,500 KG») y 30 m3 de arena con 30. Después entraron 100 KG de cemento: volver a contarlo toma 600.
Uriel y Ana también capturan, y autorizan si no son autores."""

import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from almacen import conteos, libro, unidades
from almacen.models import Conteo, EstadoDeConteo, TipoDeDocumento
from almacen.tests.captura_del_conteo import GUARDADO, Escenario, Pantalla, cambio
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_quien_es_el_autor_del_conteo import DEL_ALMACEN, NO_PUEDES
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

SIN_DIFERENCIAS = "El conteo no tuvo diferencias: se cerró sin ajustes."


@pytest.fixture
def direccion():
    return crear_usuario("direccion")


@pytest.fixture
def sin_contar(direccion) -> Escenario:
    """El conteo de Pedro, con 500 KG de cemento y 30 m3 de arena en existencia."""
    obra = crear_obra()
    asignar(direccion, "direccion", obra)
    gente = {
        nombre: con_rol(direccion, crear_usuario(nombre), obra, *DEL_ALMACEN)
        for nombre in ("pedro", "uriel", "ana")
    }
    pedro = gente["pedro"]
    cemento = _con_existencia(obra, pedro, "500", "4", "MAT-CEM", "KG", "Cemento")
    arena = _con_existencia(obra, pedro, "30", "300", "MAT-ARE", "m3", "Arena")
    bulto = unidades.definir(pedro, cemento, "BULTO", D("50"))
    unidades.definir(pedro, cemento, "TARIMA", D("1500"))
    conteo = conteos.crear(pedro, obra, todos=True)
    return Escenario(obra, conteo, {"Cemento": cemento, "Arena": arena}, gente, bulto)


def _contado(e: Escenario, cemento: str = "500", arena: str = "30", unidad=None) -> Escenario:
    """Pedro los cuenta (el cemento, en `unidad`) y después entran 100 KG de cemento."""
    e.cuenta("pedro", "Cemento", cemento, unidad)
    e.cuenta("pedro", "Arena", arena)
    libro.registrar_entrada(
        e.insumos["Cemento"],
        unidades.Cantidad(D("100")),
        costo_unitario=D("4"),
        origen=e.obra,
        quien=e.gente["pedro"],
    )
    return e


def _existencia(e: Escenario, insumo: str = "Cemento") -> D:
    return libro.existencia(e.insumos[insumo])


@pytest.fixture
def e(sin_contar) -> Escenario:
    return _contado(sin_contar)


def test_cambiar_solo_la_unidad_conserva_lo_contado_y_lo_registrado_y_no_hace_autor(e):
    contado_en = e.renglon("Cemento").contado_en

    vuelve = e.abre("uriel").manda({"Cemento": "10 BULTO"})

    assert vuelve.mensajes() == [GUARDADO]
    assert e.dice("Cemento") == (D("10"), "BULTO", D("500"), D("500"))
    renglon = e.renglon("Cemento")
    assert (renglon.unidad_de_compra, renglon.factor) == (e.bulto, D("50"))
    assert renglon.contado_en == contado_en
    assert not e.es_autor("uriel")
    # El siguiente conteo arranca en la última unidad usada, como siempre.
    cemento = e.insumos["Cemento"]
    assert unidades.por_omision([cemento], TipoDeDocumento.CONTEO) == {cemento.pk: e.bulto}

    enviado = e.abre("pedro").manda(accion="terminar")

    assert enviado.mensajes() == [SIN_DIFERENCIAS]
    assert not e.conteo.ajustes.exists()
    assert _existencia(e) == D("600")


def test_otra_cantidad_en_otra_unidad_es_volver_a_contar(e):
    e.abre("uriel").manda({"Cemento": "11 BULTO"})

    assert e.dice("Cemento") == (D("11"), "BULTO", D("550"), D("600"))
    assert e.es_autor("uriel")
    enviado = e.abre("pedro").manda(accion="terminar")
    assert "En menos 50 KG" in texto(enviado.renglon("Cemento"))


@pytest.mark.parametrize(
    ("escrito", "en_opus"),
    [
        ("10.00001 BULTO", "500.0005"),
        # Sin JavaScript la cifra no se convierte.
        ("500 BULTO", "25000"),
    ],
    ids=["por-poco", "sin-javascript"],
)
def test_la_cifra_que_no_es_la_conversion_es_volver_a_contar(e, escrito, en_opus):
    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice("Cemento") == (D(escrito.split()[0]), "BULTO", D(en_opus), D("600"))
    assert e.es_autor("uriel")


def test_ida_y_vuelta_de_unidad_conserva_la_diferencia_que_habia(sin_contar, direccion):
    e = _contado(sin_contar, cemento="480")

    ida = e.abre("uriel").manda({"Cemento": "9.6 BULTO"})
    assert e.dice("Cemento") == (D("9.6"), "BULTO", D("480"), D("500"))
    ida.manda({"Cemento": "480 KG"})
    assert e.dice("Cemento") == (D("480"), "KG", D("480"), D("500"))
    assert not e.es_autor("uriel")

    enviado = e.abre("pedro").manda(accion="terminar")
    assert "En menos 20 KG" in texto(enviado.renglon("Cemento"))
    conteos.autorizar(direccion, Conteo.objects.get(pk=e.conteo.pk))
    assert _existencia(e) == D("580")


def test_lo_contado_en_la_de_opus_no_se_recalcula_con_la_cifra_redondeada(e):
    vuelve = e.abre("uriel").manda({"Cemento": "0.3333333333 TARIMA"})

    # 0.3333333333 × 1,500 serían 499.99999995.
    assert e.dice("Cemento") == (D("0.3333333333"), "TARIMA", D("500"), D("500"))
    # De regreso, los 500 KG que se contaron siguen siendo los mismos aunque se escriban a mano.
    vuelve.manda({"Cemento": "500 KG"})
    assert e.dice("Cemento") == (D("500"), "KG", D("500"), D("500"))
    assert not e.es_autor("uriel")


def test_cambiar_la_unidad_de_un_renglon_sin_contar_no_lo_cuenta_ni_hace_autor(sin_contar):
    e = sin_contar

    uriel = e.abre("uriel").manda({"Cemento": " BULTO"})

    assert e.renglon("Cemento").contado is None
    assert not e.es_autor("uriel")
    # Control: con una cifra sí lo cuenta.
    uriel.manda({"Cemento": "10 BULTO"})
    assert e.dice("Cemento") == (D("10"), "BULTO", D("500"), D("500"))
    assert e.es_autor("uriel")


# Dos cambios de unidad antes de guardar acumulan el redondeo de la primera conversión.


@pytest.mark.parametrize(
    "escrito",
    ["9.999999999 BULTO", "499.99999995 KG"],
    ids=["tarima-y-bulto", "tarima-y-de-regreso"],
)
def test_dos_cambios_de_unidad_seguidos_tambien_son_solo_la_unidad(e, escrito):
    """500 KG son 0.3333333333 TARIMA, y eso, 9.999999999 BULTO o 499.99999995 KG."""
    cantidad, unidad = escrito.split()

    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice("Cemento") == (D(cantidad), unidad, D("500"), D("500"))
    assert not e.es_autor("uriel")


@pytest.mark.parametrize(
    ("escrito", "en_opus"),
    [("10.001 BULTO", "500.05"), ("9.999999998 BULTO", "499.9999999")],
    ids=["por-poco", "casi-la-conversion"],
)
def test_la_que_no_sale_de_convertir_dos_veces_es_volver_a_contar(e, escrito, en_opus):
    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice("Cemento") == (D(escrito.split()[0]), "BULTO", D(en_opus), D("600"))
    assert e.es_autor("uriel")


def test_tres_cambios_de_unidad_seguidos_tambien_son_solo_la_unidad(e):
    """500 KG son 0.3333333333 TARIMA; de ahí, 71.4285714214 CAJA de 7 KG y 499.9999999498 KG."""
    unidades.definir(e.gente["pedro"], e.insumos["Cemento"], "CAJA", D("7"))

    e.abre("uriel").manda({"Cemento": "499.9999999498 KG"})

    assert e.dice("Cemento") == (D("499.9999999498"), "KG", D("500"), D("500"))
    assert not e.es_autor("uriel")


def test_entre_dos_unidades_del_mismo_factor_la_cifra_es_la_misma(sin_contar):
    """No se convierte: 12.34567 PZA de 0.0067204301 KG son 12.34567 VARILLA. Pasando por la de Opus
    saldrían 12.3456700041."""
    e, pedro, cemento = sin_contar, sin_contar.gente["pedro"], sin_contar.insumos["Cemento"]
    pza = unidades.definir(pedro, cemento, "PZA", D("0.0067204301"))
    unidades.definir(pedro, cemento, "VARILLA", D("0.0067204301"))
    _contado(e, cemento="12.34567", unidad=pza)
    en_opus = D("0.0829682123")
    assert e.dice("Cemento") == (D("12.34567"), "PZA", en_opus, D("500"))

    uriel = e.abre("uriel").manda({"Cemento": "12.34567 VARILLA"})

    assert e.dice("Cemento") == (D("12.34567"), "VARILLA", en_opus, D("500"))
    assert not e.es_autor("uriel")
    # Control: otra cifra es volver a contar.
    uriel.manda({"Cemento": "12.34568 PZA"})
    assert e.dice("Cemento")[3] == D("600")
    assert e.es_autor("uriel")


# Con el factor corregido después de contar, el renglón se convierte con el que guarda (ADR 0019).


def _lo_que_convierte(pantalla: Pantalla, nombres: list[str]) -> str:
    """Lo que queda en la casilla del cemento al pasar su selector por esas unidades: cada vez, lo
    que contesta la dirección a la que la pantalla le pide la conversión."""
    valor_de = pantalla.e.valor_de
    direccion = unescape(re.search(r'data-convertir="([^"]+)"', pantalla.renglon("Cemento"))[1])
    escrito, de = pantalla.casilla("Cemento")
    for nombre in nombres:
        a = valor_de("Cemento", nombre)
        datos = urlencode({"cantidad": escrito, "de": de, "a": a, "decimales": "10"})
        respuesta = pantalla.cliente.get(f"{direccion}{'&' if '?' in direccion else '?'}{datos}")
        escrito, de = respuesta.json()["cantidad"], a
    return f"{escrito} {nombres[-1]}"


@pytest.fixture
def con_el_factor_corregido(sin_contar) -> Escenario:
    """Pedro contó 10 BULTO de 50 KG; después el BULTO se corrige a 40 KG."""
    e = _contado(sin_contar, cemento="10", unidad=sin_contar.bulto)
    unidades.cambiar_factor(e.gente["pedro"], e.bulto, D("40"), obra=e.obra)
    return e


@pytest.mark.parametrize(
    ("nombres", "queda"),
    [
        (["KG"], "500 KG"),
        (["TARIMA"], "0.3333333333 TARIMA"),
        (["KG", "BULTO"], "10 BULTO"),
        (["TARIMA", "BULTO"], "9.999999999 BULTO"),
    ],
    ids=["a-la-de-opus", "a-otra", "de-regreso", "por-otra-y-de-regreso"],
)
def test_cambiar_solo_la_unidad_convierte_con_el_factor_con_que_se_conto(
    con_el_factor_corregido, nombres, queda
):
    e = con_el_factor_corregido
    uriel = e.abre("uriel")

    escrito = _lo_que_convierte(uriel, nombres)

    assert escrito == queda
    uriel.manda({"Cemento": escrito})
    cantidad, unidad = queda.split()
    assert e.dice("Cemento") == (D(cantidad), unidad, D("500"), D("500"))
    assert not e.es_autor("uriel")


def test_ya_en_otra_unidad_el_factor_corregido_vale_para_lo_que_sigue(con_el_factor_corregido):
    e = con_el_factor_corregido
    uriel = e.abre("uriel").manda({"Cemento": "500 KG"})

    escrito = _lo_que_convierte(uriel, ["BULTO"])

    assert escrito == "12.5 BULTO"
    uriel.manda({"Cemento": escrito})
    assert e.dice("Cemento") == (D("12.5"), "BULTO", D("500"), D("500"))
    assert e.renglon("Cemento").factor == D("40")
    assert not e.es_autor("uriel")


def test_uno_sin_contar_se_convierte_con_el_factor_de_hoy(con_el_factor_corregido):
    """Vaciarlo le deja el nombre y el factor que tenía, pero contarlo de nuevo toma los de hoy."""
    e = con_el_factor_corregido
    e.abre("pedro").manda({"Cemento": ""})
    uriel = e.abre("uriel")
    assert uriel.casilla("Cemento") == ("", str(e.bulto.pk))
    direccion = reverse("almacen:convertir_unidad", args=[e.insumos["Cemento"].pk])

    def kilos(renglon) -> str:
        datos = {"cantidad": "10", "de": e.bulto.pk, "a": "", "decimales": "10", "renglon": renglon}
        return uriel.cliente.get(direccion, datos).json()["cantidad"]

    del_cemento = e.renglon("Cemento").pk
    # Tampoco cambia nada el de otro insumo, ni lo que no es un renglón.
    assert [kilos(r) for r in (del_cemento, e.renglon("Arena").pk, "0", "abc")] == ["400"] * 4
    # Control: contado antes de otra corrección, sí conserva el suyo.
    uriel.manda({"Cemento": "10"})
    unidades.cambiar_factor(e.gente["pedro"], e.bulto, D("30"), obra=e.obra)
    assert kilos(del_cemento) == "400"
    assert kilos("0") == "300"


def test_lo_que_darian_los_mismos_bultos_con_el_factor_corregido_es_volver_a_contar(
    con_el_factor_corregido,
):
    e = con_el_factor_corregido

    e.abre("uriel").manda({"Cemento": "400 KG"})

    assert e.dice("Cemento") == (D("400"), "KG", D("400"), D("600"))
    assert e.es_autor("uriel")


# Quien solo cambió la unidad lo autoriza.


@pytest.mark.parametrize("escrito", ["10 BULTO", "11 BULTO"], ids=["solo-la-unidad", "contado"])
def test_autoriza_el_conteo_quien_solo_cambio_la_unidad(sin_contar, escrito):
    e = _contado(sin_contar, arena="28")
    e.abre("uriel").manda({"Cemento": escrito})
    e.abre("pedro").manda(accion="terminar")

    de_uriel = e.abre("uriel")

    autorizar = reverse("almacen:autorizar_conteo", args=[e.conteo.pk])
    if escrito == "11 BULTO":
        assert "Autorizar el conteo completo" not in de_uriel.html
        assert texto(elemento(de_uriel.html, "[data-es-su-autor]")) == NO_PUEDES
        assert de_uriel.cliente.post(autorizar).status_code == 403
        return
    assert "data-es-su-autor" not in de_uriel.html
    boton = elemento(de_uriel.html, "[data-autorizar-conteo]")
    assert texto(boton) == "Autorizar el conteo completo"
    de_uriel.cliente.post(autorizar)
    e.conteo.refresh_from_db()
    assert e.conteo.estado == EstadoDeConteo.AUTORIZADO
    assert (_existencia(e), _existencia(e, "Arena")) == (D("600"), D("28"))


# Primero se compara con lo mostrado al abrir.


def test_el_cambio_de_unidad_no_pasa_por_encima_de_lo_que_otro_conto(e):
    uriel = e.abre("uriel")
    e.abre("ana").manda({"Cemento": "480 KG"})

    vuelve = uriel.manda({"Cemento": "10 BULTO", "Arena": "29 m3"})

    assert e.dice("Cemento") == (D("480"), "KG", D("480"), D("600"))
    assert vuelve.aviso("Cemento") == cambio("ahora dice 480 KG")
    assert e.contado("Arena") == "29 m3"


def test_reenviado_ya_no_es_la_conversion_de_lo_que_dice_ahora_y_es_contar(e):
    uriel = e.abre("uriel")
    e.abre("ana").manda({"Cemento": "480 KG"})
    vuelve = uriel.manda({"Cemento": "10 BULTO"})
    assert not e.es_autor("uriel")

    vuelve.manda()

    assert e.dice("Cemento") == (D("10"), "BULTO", D("500"), D("600"))
    assert e.es_autor("uriel")
