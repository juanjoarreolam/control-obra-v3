"""El ayudante de la prueba de montos encuentra el monto en cualquier formato."""

from decimal import Decimal

import pytest

from cuentas.tests.montos import muestra_monto

MONTO = Decimal("987654.32")
# Un token CSRF de 64 letras y dígitos al azar: este trae «111» entre letras.
TOKEN = "xK3vQ9aBcD111eFgHiJ2kLmNoPqRsTuVwXyZ0aBcDeFgHiJkLmNoPqRsTuVwXyZ4"


@pytest.mark.parametrize(
    "html",
    ["<td>987654.32</td>", "$987,654.32", "987 654,32", "987\u00a0654.32", "<b>$ 987,654.32 </b>"],
)
def test_encuentra_el_monto_con_cualquier_formato(html):
    assert muestra_monto(html, MONTO)


@pytest.mark.parametrize("html", ["<td>87654.32</td>", "1987654.32", "987654.3", "Sin montos"])
def test_no_confunde_otros_numeros(html):
    assert not muestra_monto(html, MONTO)


def test_un_monto_entero_se_encuentra_con_o_sin_centavos():
    assert muestra_monto("$50,000", Decimal("50000.00"))
    assert muestra_monto("$50,000.00", Decimal("50000"))


@pytest.mark.parametrize("html", ["$4.10", "4,10", "<td>$ 4.10</td>", "4.1"])
def test_encuentra_un_monto_con_centavos_con_su_separador_decimal(html):
    assert muestra_monto(html, Decimal("4.10"))


@pytest.mark.parametrize(
    "html",
    [
        '<input name="cantidad-41" value="100">',  # la pk de un renglón
        "Pedido CA-41",  # un folio
        "<td>410</td>",  # sin separador decimal no son 4.10
        "4.105",
        "4.1005",
    ],
)
def test_los_digitos_de_un_monto_con_centavos_sin_su_separador_no_cuentan(html):
    assert not muestra_monto(html, Decimal("4.10"))


@pytest.mark.parametrize(
    ("html", "monto"),
    [
        ("<td>123456.7800</td>", "123456.78"),  # un `_monto` de compras: 4 decimales
        ("4.1000", "4.10"),
        ("<td>13360.800000</td>", "13360.80"),  # un importe de Opus: 6 decimales
        ('<td data-costo="98765.4300000000">', "98765.43"),  # un costo del almacén: 10
        ('<span data-importe="2378.0000">', "2378.00"),
    ],
)
def test_encuentra_un_decimal_pintado_en_crudo_con_sus_ceros_de_relleno(html, monto):
    assert muestra_monto(html, Decimal(monto))


@pytest.mark.parametrize(
    ("html", "monto"),
    [
        ("<td>4,100</td>", "4.10"),
        ("$111,000.00", "111.00"),
        ("$4,440,000", "4440.00"),
        ("123,456,780", "123456.78"),
    ],
)
def test_tras_una_coma_los_ceros_no_son_de_relleno_sino_miles(html, monto):
    assert not muestra_monto(html, Decimal(monto))


@pytest.mark.parametrize(
    ("html", "monto"),
    [
        ('<li id="insumo-201">Cemento</li>', "201"),
        ('<label for="u-201">saco</label>', "201"),
        ('<option value="4020">saco</option>', "4020"),
        ('<input name="4020-nombre">', "4020"),
        ('<input name="etiqueta-renglon-4440">', "4440.00"),
        (f'<input type="hidden" name="csrfmiddlewaretoken" value="{TOKEN}">', "111.00"),
        (f'<body hx-headers=\'{{"X-CSRFToken": "{TOKEN}"}}\'>', "111.00"),
        ("Pedido CA-4020", "4020"),
    ],
)
def test_un_monto_sin_centavos_no_se_toma_de_una_pk_un_folio_ni_el_token(html, monto):
    assert not muestra_monto(html, Decimal(monto))


def test_un_monto_sin_centavos_se_encuentra_en_el_texto_que_se_ve():
    assert muestra_monto('<td id="insumo-7">$4,020 / ton</td>', Decimal("4020"))
    assert muestra_monto("<td>Costo</td><td>4020</td>", Decimal("4020.00"))


@pytest.mark.parametrize("html", ["23.78", "2,37.8", "<td>2.378,5</td>"])
def test_los_separadores_de_miles_van_cada_tres_digitos(html):
    assert not muestra_monto(html, Decimal("2378.00"))


@pytest.mark.parametrize("html", ["$2,378", "2 378,00", "2.378,00", "2378.00", "2378"])
def test_un_monto_de_miles_se_encuentra_con_o_sin_separador_de_miles(html):
    assert muestra_monto(html, Decimal("2378.00"))
