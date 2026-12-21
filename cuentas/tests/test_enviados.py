"""El lector de lo que manda el navegador (`cuentas.enviados`): el entero, el texto, la fecha y el
decimal contestan igual para todas las pantallas."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import models

from cuentas import enviados

PK_MAS_GRANDE = 9223372036854775807  # el pk más grande de un BigAutoField
CUATRO_MIL_TRESCIENTAS_UNA = "1" * 4301


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("12", 12),
        ("0", 0),
        ("007", 7),
        ("9223372036854775807", PK_MAS_GRANDE),
        # Los espacios alrededor se toleran: el selector de maistro ya los toleraba.
        (" 12 ", 12),
        ("\t12\n", 12),
        # Ceros a la izquierda de más de 19 cifras: sigue siendo un pk que cabe.
        ("0" * 30 + "12", 12),
    ],
)
def test_lee_los_digitos_ascii_que_caben_en_un_pk(texto, esperado):
    assert enviados.entero(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "²",
        "٣",  # dígito arábigo-índico: `int` lo lee, pero no es un pk de la dirección
        "abc",
        "1.5",
        "-1",
        "+1",
        "1e3",
        "12 abc",
        "1 2",
        "",
        "   ",
        None,
        "9223372036854775808",
        CUATRO_MIL_TRESCIENTAS_UNA,
    ],
    ids=lambda texto: repr(texto)[:24],
)
def test_lo_demas_no_es_un_entero(texto):
    assert enviados.entero(texto) is None


def test_los_ceros_a_la_izquierda_no_cuentan_para_el_tope():
    """4,301 ceros valen 0, que cabe; `int` no los leería (más de 4,300 cifras): no revienta."""
    assert enviados.entero("0" * 4301) == 0
    assert enviados.entero("0" * 4300 + "5") == 5
    assert enviados.entero("0" * 4300 + "9223372036854775808") is None


@pytest.mark.parametrize(("numero", "esperado"), [(12, 12), (0, 0), (PK_MAS_GRANDE, PK_MAS_GRANDE)])
def test_un_numero_ya_leido_que_cabe_es_el_mismo(numero, esperado):
    """El selector de maistro recibe también el pk de la última captura, ya como número."""
    assert enviados.entero(numero) == esperado


@pytest.mark.parametrize("numero", [-1, PK_MAS_GRANDE + 1, True, False, 1.0, 12.5])
def test_un_numero_fuera_de_rango_o_que_no_es_entero_no_es(numero):
    assert enviados.entero(numero) is None


def test_de_una_lista_quedan_los_que_se_leen_en_su_orden():
    valores = ["12", "²", "007", "abc", CUATRO_MIL_TRESCIENTAS_UNA, "3", "12"]

    assert enviados.enteros(valores) == [12, 7, 3, 12]


def test_de_una_lista_vacia_no_queda_nada():
    assert enviados.enteros([]) == []
    assert enviados.enteros(["²", "-1"]) == []


@pytest.mark.django_db
def test_el_elegido_es_el_de_la_consulta_con_el_pk_que_se_mando(django_assert_num_queries):
    usuarios = get_user_model().objects
    ana, beto = usuarios.create_user("ana"), usuarios.create_user("beto", is_active=False)
    de_alta = usuarios.filter(is_active=True)

    assert enviados.elegido(de_alta, str(ana.pk)) == ana
    assert enviados.elegido(de_alta, f" {ana.pk} ") == ana
    assert enviados.elegido(de_alta, ana.pk) == ana
    # Uno que se lee pero no está en la consulta, o no existe: ninguno.
    assert enviados.elegido(de_alta, str(beto.pk)) is None
    assert enviados.elegido(de_alta, "999999999") is None
    # Lo que no se lee no llega a la base.
    with django_assert_num_queries(0):
        for valor in ("", None, "²", "abc", CUATRO_MIL_TRESCIENTAS_UNA):
            assert enviados.elegido(de_alta, valor) is None


# El texto, sin el carácter nulo, que la base no guarda ni busca.


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("Merma", "Merma"),
        ("Mer\0ma", "Merma"),
        ("\0\0", ""),
        # Lo demás se queda como llegó: los espacios, los renglones y los acentos.
        (" Llegó\troto\r\nayer ", " Llegó\troto\r\nayer "),
        ("", ""),
        (None, ""),
    ],
)
def test_el_texto_llega_sin_el_caracter_nulo(valor, esperado):
    assert enviados.texto(valor) == esperado


# La fecha, de 2000 a 2100.


@pytest.mark.parametrize(
    ("valor", "esperada"),
    [
        ("2026-10-20", datetime.date(2026, 10, 20)),
        ("2000-01-01", datetime.date(2000, 1, 1)),
        ("2100-12-31", datetime.date(2100, 12, 31)),
        ("1999-12-31", None),
        ("2101-01-01", None),
        ("0001-01-01", None),
        ("9999-12-31", None),
        ("2026-02-30", None),
        ("2026-10", None),
        ("20/10/2026", None),
        ("2026-10-\0", None),
        ("ayer", None),
        ("", None),
        (None, None),
    ],
)
def test_la_fecha_va_de_2000_a_2100(valor, esperada):
    assert enviados.fecha(valor) == esperada


# El decimal, si cabe en su columna.

COLUMNA = models.DecimalField(max_digits=6, decimal_places=2)  # hasta 9999.99


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("5", D("5")),
        (" 12.50 ", D("12.50")),
        ("-3", D("-3")),
        ("0", D("0")),
        ("9999.99", D("9999.99")),
        ("-9999.99", D("-9999.99")),
        ("1e3", D("1000")),
        # Más decimales que los de la columna: llega ya redondeado, la mitad hacia arriba.
        ("1.23456", D("1.23")),
        ("1.005", D("1.01")),
        ("-1.005", D("-1.01")),
        ("0.0049", D("0")),
        ("9999.994", D("9999.99")),
        ("-9999.994", D("-9999.99")),
        # Redondeado a la columna sería 10000.00, que no cabe.
        ("9999.995", None),
        ("-9999.995", None),
        ("10000", None),
        ("-10000", None),
        ("1e4", None),
        ("1e50", None),
        ("1e999999", None),
        ("NaN", None),
        ("sNaN", None),
        ("Infinity", None),
        ("-Infinity", None),
        ("1,5", None),
        ("doce", None),
        ("5\0", None),
        ("", None),
        (None, None),
    ],
)
def test_el_decimal_es_una_cifra_que_cabe_en_su_columna(valor, esperado):
    assert enviados.decimal(valor, COLUMNA) == esperado


def test_el_tope_del_decimal_es_el_de_cada_columna_aunque_tenga_mas_de_28_cifras():
    """28 son las que `Decimal` conserva al operar: el tope de una columna de 40 va exacto."""
    ancha = models.DecimalField(max_digits=40, decimal_places=20)

    assert enviados.decimal("9" * 20 + "." + "9" * 20, ancha) == D("9" * 20 + "." + "9" * 20)
    assert enviados.decimal("9" * 20 + "." + "9" * 20 + "4", ancha) == D("9" * 20 + "." + "9" * 20)
    assert enviados.decimal("9" * 20 + "." + "9" * 20 + "5", ancha) is None
    assert enviados.decimal("1" + "0" * 20, ancha) is None


@pytest.mark.parametrize(
    ("cifra", "redondeada"),
    [
        ("7", "7.00"),
        ("12.345", "12.35"),
        ("999.994", "999.99"),
        ("-999.994", "-999.99"),
        ("999.995", None),
        ("1E+999999", None),
        ("NaN", None),
        ("sNaN", None),
        ("-Infinity", None),
    ],
)
def test_en_su_columna_la_cifra_queda_con_sus_decimales_o_no_cabe(cifra, redondeada):
    """La columna, por sus dígitos y sus decimales: 5 y 2, hasta 999.99."""
    en_la_columna = enviados.en_su_columna(D(cifra), 5, 2)

    assert (None if en_la_columna is None else str(en_la_columna)) == redondeada
