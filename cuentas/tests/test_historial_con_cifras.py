"""Las cifras de un cambio en el historial (`historial.cifras_del_cambio`): el detalle marca cada
monto que cambió con su nombre y si era un número (`en_pesos`), y de ahí salen las cifras que ve,
debajo de la frase, quien ve costos en la obra del renglón (la vista lo decide en
`obras/tests/test_historial_con_cifras.py`)."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from cuentas import historial
from cuentas.historial import Dato
from cuentas.models import Cambio
from cuentas.pesos import pesos_con_sus_decimales

pytestmark = pytest.mark.django_db


@pytest.fixture
def quien():
    return get_user_model().objects.create_user(username="compras")


def _cambio(quien, antes: dict, despues: dict, **detalle) -> Cambio:
    cambio = historial.registrar_cambio(quien, "Cambió algo", antes, despues, detalle=detalle)
    cambio.refresh_from_db()  # como lo lee la pantalla: del JSON guardado
    return cambio


def test_el_detalle_marca_cada_monto_que_cambio_con_su_nombre_y_si_era_un_numero(quien):
    cambio = _cambio(
        quien,
        {
            "umbral": Dato("umbral de autorización", D("50000.00"), es_monto=True),
            "otras": Dato("otras condiciones", "", es_monto=True),
            "precio": Dato("precio de Cemento gris", "195 por saco", es_monto=True),
            "igual": Dato("precio de Arena", D("290"), es_monto=True),
            "nombre": Dato("nombre", "Uno"),
        },
        {
            "umbral": Dato("umbral de autorización", D("80000"), es_monto=True),
            "otras": Dato("otras condiciones", "500", es_monto=True),
            "precio": Dato("precio de Cemento gris", "210.5 por saco (factor 1.2)", es_monto=True),
            "igual": Dato("precio de Arena", D("290.00"), es_monto=True),
            "nombre": Dato("nombre", "Dos"),
        },
        obra=7,
    )

    assert cambio.detalle["montos"] == {
        "umbral": {"nombre": "umbral de autorización", "en_pesos": True},
        "otras": {"nombre": "otras condiciones", "en_pesos": False},
        "precio": {"nombre": "precio de Cemento gris", "en_pesos": False},
    }
    assert cambio.detalle["obra"] == 7


def test_sin_un_monto_que_cambie_el_detalle_no_lleva_montos(quien):
    cambio = _cambio(
        quien,
        {"nombre": Dato("nombre", "Uno"), "precio": Dato("precio", D("195"), es_monto=True)},
        {"nombre": Dato("nombre", "Dos"), "precio": Dato("precio", D("195.0"), es_monto=True)},
    )

    assert "montos" not in cambio.detalle
    assert historial.cifras_del_cambio(cambio) == []


def test_un_numero_sale_en_pesos_y_un_texto_tal_cual(quien):
    cambio = _cambio(
        quien,
        {
            "otras": Dato("otras condiciones", "", es_monto=True),
            "precio": Dato("precio de Cemento gris", "195 por saco", es_monto=True),
            "umbral": Dato("umbral de autorización", D("50000"), es_monto=True),
        },
        {
            "otras": Dato("otras condiciones", "500", es_monto=True),
            "precio": Dato("precio de Cemento gris", "210.5 por saco (factor 1.2)", es_monto=True),
            "umbral": Dato("umbral de autorización", D("80000"), es_monto=True),
        },
    )

    assert sorted(historial.cifras_del_cambio(cambio)) == [
        "otras condiciones: vacío → 500",
        "precio de Cemento gris: 195 por saco → 210.5 por saco (factor 1.2)",
        "umbral de autorización: $50,000.00 → $80,000.00",
    ]


def test_las_cifras_van_en_el_orden_de_la_frase(quien):
    cambio = _cambio(
        quien,
        {
            "z": Dato("umbral de autorización", D("1"), es_monto=True),
            "a": Dato("precio de Arena", D("2"), es_monto=True),
        },
        {
            "z": Dato("umbral de autorización", D("3"), es_monto=True),
            "a": Dato("precio de Arena", D("4"), es_monto=True),
        },
    )

    assert cambio.descripcion == "Cambió algo: umbral de autorización; precio de Arena."
    assert historial.cifras_del_cambio(cambio) == [
        "umbral de autorización: $1.00 → $3.00",
        "precio de Arena: $2.00 → $4.00",
    ]


def test_las_cifras_van_en_el_orden_de_la_frase_aunque_un_nombre_contenga_a_otro(quien):
    """«precio de Arena» está dentro de «precio de Arena fina», que la frase nombra antes: cada
    cifra va donde la frase nombra su monto entero, no donde aparece primero su texto."""
    cambio = _cambio(
        quien,
        {
            "z": Dato("precio de Arena fina", D("1"), es_monto=True),
            "a": Dato("precio de Arena", D("2"), es_monto=True),
        },
        {
            "z": Dato("precio de Arena fina", D("3"), es_monto=True),
            "a": Dato("precio de Arena", D("4"), es_monto=True),
        },
    )

    assert cambio.descripcion == "Cambió algo: precio de Arena fina; precio de Arena."
    assert historial.cifras_del_cambio(cambio) == [
        "precio de Arena fina: $1.00 → $3.00",
        "precio de Arena: $2.00 → $4.00",
    ]


def test_lo_que_la_frase_no_nombra_va_al_final(quien):
    cambio = historial.registrar(
        quien,
        "Quitó algo: precio de Arena.",
        detalle={
            "antes": {"a": "1", "b": "2"},
            "montos": {
                "a": {"nombre": "importe", "en_pesos": True},
                "b": {"nombre": "precio de Arena", "en_pesos": True},
            },
        },
    )
    cambio.refresh_from_db()

    assert historial.cifras_del_cambio(cambio) == ["precio de Arena: $2.00", "importe: $1.00"]


def test_un_monto_que_falta_de_un_lado_sale_como_vacio(quien):
    cambio = _cambio(
        quien,
        {"precio": Dato("precio", D("195.1234"), es_monto=True)},
        {"otro": Dato("otro precio", D("7"), es_monto=True)},
    )

    assert historial.cifras_del_cambio(cambio) == [
        "precio: $195.1234 → vacío",
        "otro precio: vacío → $7.00",
    ]


def test_un_monto_vacio_antes_y_con_un_numero_despues_sale_en_pesos(quien):
    """La misma clave, sin valor antes y con 7 después: es un número porque lo es el después."""
    cambio = _cambio(
        quien,
        {"precio": Dato("precio de Arena", None, es_monto=True)},
        {"precio": Dato("precio de Arena", D("7"), es_monto=True)},
    )

    assert cambio.detalle["montos"] == {"precio": {"nombre": "precio de Arena", "en_pesos": True}}
    assert historial.cifras_del_cambio(cambio) == ["precio de Arena: vacío → $7.00"]


def test_lo_que_se_quita_lleva_sus_montos_y_sus_cifras_son_lo_que_tenia(quien):
    datos = {
        "precio": Dato("precio", D("210.5000"), es_monto=True),
        "cantidad": Dato("cantidad", D("10")),
    }
    cambio = historial.registrar(
        quien,
        "Quitó algo.",
        detalle={"antes": historial.en_el_detalle(datos), "montos": historial.montos(datos)},
    )
    cambio.refresh_from_db()

    assert cambio.detalle["montos"] == {"precio": {"nombre": "precio", "en_pesos": True}}
    assert historial.cifras_del_cambio(cambio) == ["precio: $210.50"]


def test_un_renglon_sin_montos_no_tiene_cifras(quien):
    cambio = historial.registrar(
        quien, "Cambió algo: precio.", detalle={"antes": {"p": "1"}, "despues": {"p": "2"}}
    )

    assert historial.cifras_del_cambio(cambio) == []


@pytest.mark.parametrize(
    ("monto", "escrito"),
    [
        (D("195.1234"), "$195.1234"),
        (D("195.1249"), "$195.1249"),
        ("210.5", "$210.50"),
        ("50000", "$50,000.00"),
        (D("80000.00"), "$80,000.00"),
        (D("1234567.891"), "$1,234,567.891"),
        (D("-250"), "\N{MINUS SIGN}$250.00"),
        (D("0"), "$0.00"),
        (12, "$12.00"),
    ],
)
def test_los_pesos_con_sus_decimales_llevan_al_menos_dos_y_todos_los_que_tenga(monto, escrito):
    assert pesos_con_sus_decimales(monto) == escrito


def test_sin_monto_los_pesos_con_sus_decimales_escriben_lo_que_se_pida():
    assert pesos_con_sus_decimales(None) == ""
    assert pesos_con_sus_decimales("", "vacío") == "vacío"
