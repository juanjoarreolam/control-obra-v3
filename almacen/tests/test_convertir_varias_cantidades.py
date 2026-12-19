"""La ruta que convierte, en una sola petición, varias cantidades escritas de un insumo al cambiar
de unidad (`almacen:convertir_cantidades`): la usan las capturas de muchos campos con un solo
selector («Editar cantidades», «Agregar por insumo», la salida por partida). Cada cantidad se
convierte como en la ruta de una cantidad; si una no se puede, no se convierte ninguna.

Arboleda tiene el cemento MAT-CEM en bulto, con «1 kilo = 0.02 bulto» y «1 caja = 7 bulto», y la
arena MAT-ARE en m3 con «1 paquete = 0.25 m3»; Fresnos, su propio cemento MAT-CEM en bulto."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django import forms
from django.db import connection
from django.template.loader import render_to_string
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import unidades
from almacen.tests.test_libro import _insumo
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import etiqueta
from tests.enviados import IDS, NO_SE_LEEN

pytestmark = pytest.mark.django_db

BULTO = ""  # la de Opus del cemento: la opción vacía del selector


@dataclass
class _Arboleda:
    residente: object
    direccion: object
    compras: object
    cemento: object
    cemento_fresnos: object
    kilo: str  # el valor de su opción en el selector
    caja: str
    paquete: str  # de la arena


@pytest.fixture
def g():
    arboleda, fresnos = crear_obra("Arboleda"), crear_obra("Fresnos")
    usuarios = {rol: crear_usuario(rol) for rol in ("residente", "direccion", "compras")}
    for rol, usuario in usuarios.items():
        asignar(usuario, rol, arboleda)
    cemento, arena = _insumo(arboleda, "MAT-CEM", "bulto"), _insumo(arboleda, "MAT-ARE", "m3")
    definir = unidades.definir
    return _Arboleda(
        **usuarios,
        cemento=cemento,
        cemento_fresnos=_insumo(fresnos, "MAT-CEM", "bulto"),
        kilo=str(definir(usuarios["compras"], cemento, "kilo", D("0.02")).pk),
        caja=str(definir(usuarios["compras"], cemento, "caja", D("7")).pk),
        paquete=str(definir(usuarios["compras"], arena, "paquete", D("0.25")).pk),
    )


def _entrada(de, a, cantidad=None, **topes):
    entrada = {"de": de, "a": a, **topes}
    if cantidad is not None:
        entrada["cantidad"] = cantidad
    return entrada


def _pide(client, insumo, entradas, decimales="4"):
    return client.post(
        reverse("almacen:convertir_cantidades", args=[insumo.pk]),
        {"decimales": decimales, "entradas": entradas},
        content_type="application/json",
    )


def _convertidas(client, insumo, entradas, decimales="4") -> list[dict]:
    respuesta = _pide(client, insumo, entradas, decimales)
    assert respuesta.status_code == 200, respuesta.content
    return respuesta.json()["entradas"]


def _exactas(convertidas) -> list[str]:
    return [c["exacta"] for c in convertidas]


def _cinco(g):
    """2 de bulto a kilo; 150 de kilo a bulto; 3 de bulto a caja sin topes; 3 y 5 de bulto a caja
    con tope 3 en bulto y 0.4285 en caja."""
    topes = {"tope_de": "3", "tope_a": "0.4285"}
    return [
        _entrada(BULTO, g.kilo, "2"),
        _entrada(g.kilo, BULTO, "150"),
        _entrada(BULTO, g.caja, "3"),
        _entrada(BULTO, g.caja, "3", **topes),
        _entrada(BULTO, g.caja, "5", **topes),
    ]


def test_convierte_varias_cantidades_en_el_mismo_orden_con_el_nombre_de_su_unidad(client, g):
    client.force_login(g.residente)

    convertidas = _convertidas(client, g.cemento, _cinco(g))

    assert convertidas == [
        {"nombre": "kilo", "exacta": "100", "cifra": "100"},
        {"nombre": "bulto", "exacta": "3", "cifra": "3"},
        {"nombre": "caja", "exacta": "0.4286", "cifra": "0.4286"},
        # En el tope en bulto: no pasa del tope en caja.
        {"nombre": "caja", "exacta": "0.4285", "cifra": "0.4285"},
        # Ya rebasaba el tope en bulto: tal cual.
        {"nombre": "caja", "exacta": "0.7143", "cifra": "0.7143"},
    ]


def test_el_max_en_la_de_opus_se_baja_a_la_de_origen_y_a_la_de_destino(client, g):
    client.force_login(g.residente)

    convertidas = _convertidas(
        client,
        g.cemento,
        [
            # El máx de 3 bulto son 150 kilo y 0.4285 caja (hacia abajo): no pasa de él.
            _entrada(g.kilo, g.caja, "150", tope_en_opus="3"),
            # Control: 151 kilo ya lo rebasaban: tal cual.
            _entrada(g.kilo, g.caja, "151", tope_en_opus="3"),
        ],
    )

    assert _exactas(convertidas) == ["0.4285", "0.4314"]


def test_una_entrada_sin_cantidad_solo_pide_el_nombre_y_cero_es_una_cantidad(client, g):
    client.force_login(g.residente)

    convertidas = _convertidas(
        client,
        g.cemento,
        [_entrada(BULTO, g.caja), _entrada(BULTO, g.kilo, "2"), _entrada(BULTO, g.kilo, "0")],
    )

    assert convertidas == [
        {"nombre": "caja"},
        {"nombre": "kilo", "exacta": "100", "cifra": "100"},
        {"nombre": "kilo", "exacta": "0", "cifra": "0"},
    ]


def test_lee_la_coma_de_miles_en_grupos_de_tres(client, g):
    client.force_login(g.residente)

    convertidas = _convertidas(
        client, g.cemento, [_entrada(g.kilo, BULTO, "1,500"), _entrada(g.kilo, BULTO, "1,000.5")]
    )

    assert _exactas(convertidas) == ["30", "20.01"]


def test_cada_cantidad_tambien_como_se_lee(client, g):
    client.force_login(g.residente)

    (en_kilo,) = _convertidas(client, g.cemento, [_entrada(BULTO, g.kilo, "21")])
    (en_caja,) = _convertidas(client, g.cemento, [_entrada(BULTO, g.caja, "15")], decimales="10")

    assert (en_kilo["exacta"], en_kilo["cifra"]) == ("1050", "1,050")
    assert (en_caja["exacta"], en_caja["cifra"]) == ("2.1428571429", "2.1429")


@pytest.mark.parametrize(("decimales", "exacta"), [("0", "0"), ("10", "0.4285714286")])
def test_cada_cantidad_a_los_decimales_del_campo(client, g, decimales, exacta):
    client.force_login(g.residente)

    (convertida,) = _convertidas(
        client, g.cemento, [_entrada(BULTO, g.caja, "3")], decimales=decimales
    )

    assert convertida["exacta"] == exacta


def _rechazada(client, insumo, entradas, decimales="4") -> dict:
    respuesta = _pide(client, insumo, entradas, decimales)
    assert respuesta.status_code == 400, respuesta.content
    return respuesta.json()


# ───── Lo escrito que no llega al mínimo del campo en la unidad nueva ─────


def _que_llegue(de, a, cantidad):
    """Una entrada que pide que lo escrito, si es mayor que cero, llegue al mínimo del campo en
    `a` («Agregar por insumo»: sus celdas no aceptan cero)."""
    return _entrada(de, a, cantidad, que_llegue="1")


def test_lo_escrito_que_no_llega_al_minimo_del_campo_no_se_convierte_si_se_pide(client, g):
    client.force_login(g.residente)

    # 0.0003 bulto ÷ 7 = 0.0000428… caja.
    rechazada = _rechazada(client, g.cemento, [_que_llegue(BULTO, g.caja, "0.0003")])

    assert rechazada == {
        "error": "0.0003 bulto no llega a 0.0001 caja: escribe más o elige otra unidad.",
        "no_llega": True,
    }
    # Control: sin pedirlo, como hoy: «0».
    (convertida,) = _convertidas(client, g.cemento, [_entrada(BULTO, g.caja, "0.0003")])
    assert convertida["exacta"] == "0"


def test_el_minimo_se_mide_con_lo_exacto_y_no_con_lo_redondeado(client, g):
    """0.0007 bulto son 0.0001 caja justos; 0.0006, 0.0000857… caja, que redondeado sería
    0.0001 pero no llega."""
    client.force_login(g.residente)

    (justa,) = _convertidas(client, g.cemento, [_que_llegue(BULTO, g.caja, "0.0007")])
    rechazada = _rechazada(client, g.cemento, [_que_llegue(BULTO, g.caja, "0.0006")])

    assert justa["exacta"] == "0.0001"
    assert rechazada["error"] == (
        "0.0006 bulto no llega a 0.0001 caja: escribe más o elige otra unidad."
    )


def test_si_una_no_llega_no_se_convierte_ninguna_y_dice_cual(client, g):
    client.force_login(g.residente)
    entradas = [
        _que_llegue(BULTO, g.caja, "2"),
        _que_llegue(BULTO, g.caja, "0.0003"),
        _que_llegue(BULTO, g.caja, "3"),
    ]

    rechazada = _rechazada(client, g.cemento, entradas)

    assert rechazada == {
        "error": "0.0003 bulto no llega a 0.0001 caja: escribe más o elige otra unidad.",
        "no_llega": True,
    }
    # Control: sin ella, las otras dos.
    assert _exactas(_convertidas(client, g.cemento, [entradas[0], entradas[2]])) == [
        "0.2857",
        "0.4286",
    ]


def test_lo_que_si_llega_y_el_cero_se_convierten_como_siempre(client, g):
    client.force_login(g.residente)

    convertidas = _convertidas(
        client,
        g.cemento,
        [
            # 0.0003 bulto son 0.015 kilo: sí llega.
            _que_llegue(BULTO, g.kilo, "0.0003"),
            # Cero es una cantidad, no algo que no llega.
            _que_llegue(BULTO, g.caja, "0"),
            # Sin cantidad, solo el nombre.
            {"a": g.caja, "que_llegue": "1"},
        ],
    )

    assert convertidas == [
        {"nombre": "kilo", "exacta": "0.015", "cifra": "0.015"},
        {"nombre": "caja", "exacta": "0", "cifra": "0"},
        {"nombre": "caja"},
    ]


def test_el_minimo_va_a_los_decimales_del_campo(client, g):
    client.force_login(g.residente)

    # Con 0 decimales, el mínimo es 1: 3 bulto son 0.43 caja.
    rechazada = _rechazada(client, g.cemento, [_que_llegue(BULTO, g.caja, "3")], decimales="0")
    (con_10,) = _convertidas(
        client, g.cemento, [_que_llegue(BULTO, g.caja, "0.0003")], decimales="10"
    )

    assert rechazada["error"] == "3 bulto no llega a 1 caja: escribe más o elige otra unidad."
    assert con_10["exacta"] == "0.0000428571"


def test_si_una_unidad_no_es_del_insumo_no_se_convierte_ninguna(client, g):
    client.force_login(g.residente)

    rechazada = _rechazada(client, g.cemento, [*_cinco(g), _entrada(g.paquete, BULTO, "2")])

    assert rechazada == {"error": "Esa unidad no es de «MAT-CEM Insumo MAT-CEM»."}
    # Control: sin el paquete, las cinco.
    assert len(_convertidas(client, g.cemento, _cinco(g))) == 5


def test_si_una_cantidad_o_un_tope_no_es_una_cifra_no_se_convierte_ninguna(client, g):
    client.force_login(g.residente)
    buenas = [_entrada(BULTO, g.kilo, "2"), _entrada(BULTO, g.caja, "3")]

    con_cantidad = [buenas[0], _entrada(BULTO, g.kilo, "uno"), buenas[1]]
    con_tope = [buenas[0], _entrada(BULTO, g.caja, "3", tope_de="uno", tope_a="0.4285"), buenas[1]]

    assert _rechazada(client, g.cemento, con_cantidad) == {"error": "«uno» no es una cifra."}
    assert _rechazada(client, g.cemento, con_tope) == {"error": "«uno» no es una cifra."}
    # Control: las dos buenas, solas.
    assert _exactas(_convertidas(client, g.cemento, buenas)) == ["100", "0.4286"]


@pytest.mark.parametrize("tope", ["tope_de", "tope_a", "tope_en_opus"])
@pytest.mark.parametrize("cantidad", [None, ""])
def test_un_tope_que_no_es_una_cifra_se_rechaza_tambien_sin_cantidad(client, g, tope, cantidad):
    client.force_login(g.residente)
    buena = _entrada(BULTO, g.kilo, "2")

    rechazada = _rechazada(
        client, g.cemento, [_entrada(BULTO, g.caja, cantidad, **{tope: "uno"}), buena]
    )

    assert rechazada == {"error": "«uno» no es una cifra."}
    # Control: sin ese tope, la misma entrada sin cantidad solo pide el nombre.
    assert _convertidas(client, g.cemento, [_entrada(BULTO, g.caja, cantidad), buena]) == [
        {"nombre": "caja"},
        {"nombre": "kilo", "exacta": "100", "cifra": "100"},
    ]


@pytest.mark.parametrize(
    "escrita", ["1,5", "1,20", "1.000,5", "3,06.1", ",060", "1,5000", "1234,567"]
)
def test_la_coma_de_miles_va_en_toda_la_cifra_en_grupos_de_tres(client, g, escrita):
    client.force_login(g.residente)
    buenas = [_entrada(BULTO, g.kilo, "2"), _entrada(BULTO, g.caja, "3")]

    rechazada = _rechazada(
        client, g.cemento, [buenas[0], _entrada(BULTO, g.kilo, escrita), buenas[1]]
    )

    assert rechazada == {"error": f"«{escrita}» no es una cifra."}
    # Control: con punto decimal, sí.
    assert _exactas(_convertidas(client, g.cemento, [_entrada(BULTO, g.kilo, "1.5")])) == ["75"]


@pytest.mark.parametrize("tope", ["tope_de", "tope_a", "tope_en_opus"])
def test_un_tope_con_la_coma_fuera_de_los_grupos_de_tres_no_es_una_cifra(client, g, tope):
    client.force_login(g.residente)
    topes = {"tope_de": "3", "tope_a": "0.4285", tope: "1,5"}

    rechazada = _rechazada(
        client, g.cemento, [_entrada(BULTO, g.kilo, "2"), _entrada(BULTO, g.caja, "3", **topes)]
    )

    assert rechazada == {"error": "«1,5» no es una cifra."}
    # Control: el tope con la coma de miles en grupos de tres, sí: 1,500 kilo de máx son 30 bulto.
    (convertida,) = _convertidas(
        client, g.cemento, [_entrada(g.kilo, BULTO, "1500", tope_de="1,500", tope_a="29.5")]
    )
    assert convertida["exacta"] == "29.5"


def test_la_ruta_de_una_cantidad_lee_la_coma_como_esta(client, g):
    """«1,5» no es una cifra (antes quitaba todas las comas y la convertía como 15)."""
    client.force_login(g.residente)
    url = reverse("almacen:convertir_unidad", args=[g.cemento.pk])

    respuesta = client.get(url, {"de": BULTO, "a": g.kilo, "decimales": "4", "cantidad": "1,5"})

    assert respuesta.status_code == 400
    assert respuesta.json() == {"error": "«1,5» no es una cifra."}
    # Control: «1.5» sí, 75 kilo.
    control = client.get(url, {"de": BULTO, "a": g.kilo, "decimales": "4", "cantidad": "1.5"})
    assert control.json() == {"nombre": "kilo", "cantidad": "75"}


def test_los_decimales_del_campo_van_de_0_a_10(client, g):
    client.force_login(g.residente)
    entradas = [_entrada(BULTO, g.caja, "3")]

    rechazada = _rechazada(client, g.cemento, entradas, decimales="11")

    assert rechazada == {"error": "Los decimales del campo van de 0 a 10."}
    # Control: con 10, sí.
    assert _pide(client, g.cemento, entradas, decimales="10").status_code == 200


@pytest.mark.parametrize("decimales", NO_SE_LEEN, ids=IDS)
def test_la_ruta_de_una_cantidad_con_decimales_que_no_son_un_entero_es_400(client, g, decimales):
    """Antes, «²» y 4,301 cifras daban error 500 (`isdigit` y luego `int`)."""
    client.force_login(g.residente)
    url = reverse("almacen:convertir_unidad", args=[g.cemento.pk])
    pedido = {"de": BULTO, "a": g.kilo, "cantidad": "1.5"}

    respuesta = client.get(url, {**pedido, "decimales": decimales})

    assert respuesta.status_code == 400
    assert respuesta.json() == {"error": "Los decimales del campo van de 0 a 10."}
    # Control: con 4, convierte.
    assert client.get(url, {**pedido, "decimales": "4"}).json() == {
        "nombre": "kilo",
        "cantidad": "75",
    }


@pytest.mark.parametrize(
    "cuerpo",
    [
        "no es JSON",
        '["una", "lista"]',
        "{}",
        '{"decimales": "4", "entradas": "2"}',
        '{"decimales": "4", "entradas": ["2"]}',
        '{"entradas":' + "[" * 200_000 + "]" * 200_000 + "}",
    ],
    ids=["no-json", "no-objeto", "sin-entradas", "entradas-no-lista", "entrada-no-objeto", "hondo"],
)
def test_un_cuerpo_sin_la_lista_de_entradas_es_400(client, g, cuerpo):
    client.force_login(g.residente)
    url = reverse("almacen:convertir_cantidades", args=[g.cemento.pk])

    respuesta = client.post(url, cuerpo, content_type="application/json")

    assert respuesta.status_code == 400
    assert respuesta.json()["error"]
    # Control: con la lista, convierte.
    bueno = '{"decimales": "4", "entradas": [{"de": "", "a": "", "cantidad": "2"}]}'
    respuesta = client.post(url, bueno, content_type="application/json")
    assert respuesta.json() == {"entradas": [{"nombre": "bulto", "exacta": "2", "cifra": "2"}]}


@pytest.mark.parametrize(
    ("entrada", "decimales", "error"),
    [
        ({"a": "", "cantidad": 2}, "4", "«2» no es una cifra."),
        ({"a": "", "cantidad": "2", "tope_a": 3}, "4", "«3» no es una cifra."),
        ({"a": 5, "cantidad": "2"}, "4", "Esa unidad no es de «MAT-CEM Insumo MAT-CEM»."),
        ({"a": "", "cantidad": "2"}, True, "Los decimales del campo van de 0 a 10."),
        ({"a": "", "cantidad": "2"}, None, "Los decimales del campo van de 0 a 10."),
        ({"a": "", "cantidad": "2"}, "²", "Los decimales del campo van de 0 a 10."),
        ({"a": "", "cantidad": "NaN"}, "4", "«NaN» no es una cifra."),
    ],
)
def test_lo_que_no_va_como_texto_es_400_y_no_un_error_del_servidor(
    client, g, entrada, decimales, error
):
    client.force_login(g.residente)

    assert _rechazada(client, g.cemento, [entrada], decimales=decimales) == {"error": error}
    # Control: los decimales como entero, sí.
    (convertida,) = _convertidas(client, g.cemento, [_entrada(BULTO, g.kilo, "2")], decimales=4)
    assert convertida["exacta"] == "100"


def test_quien_no_convierte_en_la_obra_del_insumo_recibe_403(client, g):
    entradas = _cinco(g)
    # Dirección ve las requisiciones de Arboleda, pero no captura nada con el selector.
    client.force_login(g.direccion)
    assert _pide(client, g.cemento, entradas).status_code == 403
    # Control: el residente de Arboleda, con la misma petición.
    client.force_login(g.residente)
    assert _pide(client, g.cemento, entradas).status_code == 200


def test_quien_solo_solicita_ajustes_convierte_en_su_obra_y_no_en_otra(client, g):
    solicita = con_rol(
        crear_administrador(), crear_usuario("solicita"), g.cemento.obra, Accion.SOLICITAR_AJUSTES
    )
    client.force_login(solicita)
    entradas = [_entrada(BULTO, g.kilo, "2")]

    # El kilo le aplica también al cemento de Fresnos: misma clave y unidad de Opus.
    assert _pide(client, g.cemento_fresnos, entradas).status_code == 403
    assert _exactas(_convertidas(client, g.cemento, entradas)) == ["100"]


def test_la_misma_peticion_por_get_es_405(client, g):
    client.force_login(g.residente)
    url = reverse("almacen:convertir_cantidades", args=[g.cemento.pk])

    assert client.get(url, {"decimales": "4"}).status_code == 405
    # Control: por POST, sí.
    assert _pide(client, g.cemento, _cinco(g)).status_code == 200


def test_un_insumo_que_no_existe_es_404(client, g):
    client.force_login(g.residente)
    otro = g.cemento.pk + g.cemento_fresnos.pk + 1000

    respuesta = client.post(
        reverse("almacen:convertir_cantidades", args=[otro]),
        {"decimales": "4", "entradas": [_entrada(BULTO, BULTO, "2")]},
        content_type="application/json",
    )

    assert respuesta.status_code == 404
    # Control: el cemento, sí.
    assert _pide(client, g.cemento, [_entrada(BULTO, BULTO, "2")]).status_code == 200


def _consultas(client, insumo, entradas) -> tuple[int, list[dict]]:
    with CaptureQueriesContext(connection) as consultas:
        convertidas = _convertidas(client, insumo, entradas)
    return len(consultas.captured_queries), convertidas


def test_una_sola_busqueda_del_insumo_y_sus_unidades_sin_importar_cuantas_entradas(client, g):
    client.force_login(g.residente)
    _convertidas(client, g.cemento, [_entrada(BULTO, g.kilo, "2")])  # la sesión, ya cargada

    con_una, _ = _consultas(client, g.cemento, [_entrada(BULTO, g.kilo, "2")])
    con_188, iguales = _consultas(client, g.cemento, [_entrada(BULTO, g.kilo, "2")] * 188)
    alternadas = [_entrada(BULTO, g.kilo if i % 2 == 0 else g.caja, "2") for i in range(188)]
    con_188_alternadas, convertidas = _consultas(client, g.cemento, alternadas)

    assert con_188 == con_188_alternadas == con_una
    assert _exactas(iguales) == ["100"] * 188
    assert _exactas(convertidas) == ["100", "0.2857"] * 94


class _ConSelector(forms.Form):
    unidad = forms.ChoiceField(choices=[("", "bulto (de Opus)")])


def _selector(g, **decimales) -> str:
    html = render_to_string(
        "almacen/_selector_de_unidad.html",
        {
            "campo": _ConSelector()["unidad"],
            "insumo": g.cemento,
            "otra_unidad": "",
            "decimales": None,
            "decimales_del_precio": None,
            **decimales,
        },
    )
    return etiqueta(html, "[data-selector-de-unidad]")


def test_el_selector_trae_la_ruta_de_varias_cantidades_cuando_convierte_cantidades(g):
    ruta = reverse("almacen:convertir_cantidades", args=[g.cemento.pk])

    con_cantidad = _selector(g, decimales=4)
    solo_precio = _selector(g, decimales_del_precio=2)

    assert f'data-convertir-cantidades="{ruta}"' in con_cantidad
    # Sin campo de cantidad (la cotización: solo el precio), no; la de una cantidad, sí.
    assert "data-convertir-cantidades" not in solo_precio
    assert "data-convertir=" in solo_precio
