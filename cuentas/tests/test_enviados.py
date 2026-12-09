"""El lector del entero que manda el navegador (`cuentas.enviados`): contesta igual para todas
las pantallas."""

import pytest
from django.contrib.auth import get_user_model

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
