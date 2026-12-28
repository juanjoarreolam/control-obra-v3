"""Un cambio en el historial con lo que decía antes y lo que dice después
(`historial.registrar_cambio`): la frase lleva los dos valores y un monto va solo en el detalle,
marcado en «montos»."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from cuentas import historial
from cuentas.historial import Dato
from cuentas.models import Cambio

pytestmark = pytest.mark.django_db


@pytest.fixture
def quien():
    return get_user_model().objects.create_user(username="compras")


def test_la_frase_dice_antes_y_despues_de_lo_que_cambio_y_calla_lo_demas(quien):
    antes = {
        "nombre": Dato("nombre", "Uno"),
        "fecha": Dato("fecha de corte", datetime.date(2026, 10, 1)),
        "cantidad": Dato("cantidad", D("200.0000")),
        "referencia": Dato("referencia", "F-1"),
    }
    despues = {
        "nombre": Dato("nombre", "Uno"),
        "fecha": Dato("fecha de corte", datetime.date(2026, 9, 15)),
        "cantidad": Dato("cantidad", D("12.50")),
        "referencia": Dato("referencia", ""),
    }

    cambio = historial.registrar_cambio(quien, "Cambió algo", antes, despues, detalle={"algo": 7})

    assert (cambio.quien, cambio.descripcion) == (
        quien,
        "Cambió algo: fecha de corte 01/10/2026 → 15/09/2026; cantidad 200 → 12.5; "
        "referencia F-1 → vacío.",
    )
    cambio.refresh_from_db()
    assert cambio.detalle == {
        "algo": 7,
        "antes": {"fecha": "2026-10-01", "cantidad": "200", "referencia": "F-1"},
        "despues": {"fecha": "2026-09-15", "cantidad": "12.5", "referencia": ""},
    }


def test_un_monto_se_nombra_en_la_frase_y_sus_cifras_van_solo_en_el_detalle(quien):
    cambio = historial.registrar_cambio(
        quien,
        "Cambió algo",
        {"precio": Dato("precio", D("195.0000"), es_monto=True)},
        {"precio": Dato("precio", D("210.5"), es_monto=True)},
    )

    assert cambio.descripcion == "Cambió algo: precio."
    assert cambio.detalle == {
        "antes": {"precio": "195"},
        "despues": {"precio": "210.5"},
        "montos": {"precio": {"nombre": "precio", "en_pesos": True}},
    }


def test_sin_cambios_no_queda_renglon_aunque_el_numero_se_escriba_distinto(quien):
    antes = {"precio": Dato("precio", D("195.0000"), es_monto=True), "nota": Dato("nota", "x")}
    iguales = {"precio": Dato("precio", D("195"), es_monto=True), "nota": Dato("nota", "x")}

    assert historial.registrar_cambio(quien, "Cambió algo", antes, iguales) is None
    assert not Cambio.objects.exists()

    otra = iguales | {"nota": Dato("nota", "y")}
    assert historial.registrar_cambio(quien, "Cambió algo", antes, otra) is not None
    assert Cambio.objects.count() == 1


def test_un_dato_que_solo_esta_antes_o_solo_despues_cambio(quien):
    cambio = historial.registrar_cambio(
        quien, "Cambió algo", {"a": Dato("color", "rojo")}, {"b": Dato("talla", "9")}
    )

    assert cambio.descripcion == "Cambió algo: color rojo → vacío; talla vacío → 9."
    assert cambio.detalle == {
        "antes": {"a": "rojo", "b": None},
        "despues": {"a": None, "b": "9"},
    }


def test_dos_que_se_llaman_igual_son_distintos_por_su_pk(quien):
    cambio = historial.registrar_cambio(
        quien,
        "Cambió algo",
        {"partida": Dato("partida", "Muros", pk=1)},
        {"partida": Dato("partida", "Muros", pk=2)},
    )

    assert cambio is not None
