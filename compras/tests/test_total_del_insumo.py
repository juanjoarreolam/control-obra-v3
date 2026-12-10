"""El total del insumo en el pedido nuevo (spec #667, ticket #670): si difiere de la suma de sus
lotes, manda el total y el servidor lo reparte en orden (`compras.reparto`); si coincide, mandan los
lotes. Tiene su «Máx», la suma de lo por pedir; pasar de él es el excedente del pedido (spec #78),
que pide un motivo.

El caso base es `cemento_en_tres_lotes`: el cemento se reparte en el orden R-1 E1 (4), R-1 E2 (6),
R-2 E3 (5), aunque R-1 se capturó con el E2 primero; la arena, 0.8 m3 en R-2 Muros E1. Cemex cotiza
el cemento a $195 el bulto y la arena a $380 el m3. Sin JavaScript el total llega vacío y mandan los
lotes."""

from decimal import Decimal as D

import pytest

from compras.models import Pedido
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests.utiles import cantidad_en_el_pedido_nuevo, clave_en_el_pedido_nuevo
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Las fixtures y los ayudantes de `test_pedido_nuevo_por_insumo`: Arboleda con el caso base, la
# empresa y Cemex; la dirección del pedido nuevo, sus renglones de requisición y lo que manda el
# formulario recién abierto.
g, robledo, cemex, caso = nuevo.g, nuevo.robledo, nuevo.cemex, nuevo.caso
_url, _renglon, _muros, _envio, _pedido = (
    nuevo._url,
    nuevo._renglon,
    nuevo._muros,
    nuevo._envio,
    nuevo._pedido,
)


def _cemento(caso) -> str:
    """La clave del cemento en el formulario: la de su «Total» y su «Quitar del pedido»."""
    return clave_en_el_pedido_nuevo(caso.insumo("MAT-CEM"))


def _lotes(caso, e1: str, e2: str, e3: str) -> dict:
    """Los campos de los tres lotes del cemento, en el orden del reparto."""
    return {
        cantidad_en_el_pedido_nuevo(_renglon(caso, 1, 1, "MAT-CEM")): e1,
        cantidad_en_el_pedido_nuevo(_renglon(caso, 1, 2, "MAT-CEM")): e2,
        cantidad_en_el_pedido_nuevo(_renglon(caso, 2, 3, "MAT-CEM")): e3,
    }


def _del_cemento(html: str) -> str:
    [seccion] = [s for s in elementos(html, "[data-de-insumo]") if "Cemento gris" in texto(s)]
    return elemento(seccion, "[data-total-a-pedir]")


# Quién manda.


def test_si_el_total_no_coincide_con_los_lotes_manda_el_total_y_se_reparte_en_orden(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(
        url,
        _envio(client, url, robledo, **{f"total-{cemento}": "7"}, **_lotes(caso, "4", "6", "5")),
    )

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [
        ("Arena", _muros(caso, 1), D("0.8")),
        ("Cemento gris", _muros(caso, 1), D("4")),
        ("Cemento gris", _muros(caso, 2), D("3")),
    ]
    assert _renglon(caso, 1, 2, "MAT-CEM").por_pedir == D("3")
    assert _renglon(caso, 2, 3, "MAT-CEM").por_pedir == D("5")


def test_si_el_total_coincide_con_los_lotes_mandan_los_lotes(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(
        url,
        _envio(client, url, robledo, **{f"total-{cemento}": "13"}, **_lotes(caso, "2", "6", "5")),
    )

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [
        ("Arena", _muros(caso, 1), D("0.8")),
        ("Cemento gris", _muros(caso, 1), D("2")),
        ("Cemento gris", _muros(caso, 2), D("6")),
        ("Cemento gris", _muros(caso, 3), D("5")),
    ]


def test_sin_javascript_el_total_llega_vacio_y_mandan_los_lotes(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)
    datos = _envio(client, url, robledo, **_lotes(caso, "2", "6", "5"))
    assert datos[f"total-{cemento}"] == ""  # así lo pinta el servidor

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 302
    assert [c for d, _, c in _pedido(Pedido.objects.get()) if d == "Cemento gris"] == [
        D("2"),
        D("6"),
        D("5"),
    ]


def test_un_total_en_cero_deja_fuera_el_insumo(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(url, _envio(client, url, robledo, **{f"total-{cemento}": "0"}))

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [("Arena", _muros(caso, 1), D("0.8"))]


# El «Máx» del total.


def test_el_total_tiene_su_maximo_la_suma_de_lo_por_pedir(client, caso, cemex):
    client.force_login(caso.compras)

    total = _del_cemento(client.get(_url(caso, cemex)).text)

    assert 'data-tope="15"' in total
    assert "Máx" in texto(total)
    assert "Por pedir 15 bulto" in texto(total)


def test_un_total_de_mas_sin_motivo_no_crea_ningun_pedido(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(url, _envio(client, url, robledo, **{f"total-{cemento}": "16"}))

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    total = _del_cemento(respuesta.text)
    assert "Pides más de lo por pedir: escribe por qué." in texto(
        elemento(total, "[data-motivo-del-excedente]")
    )
    assert 'value="16"' in total  # regresa con lo escrito


def test_el_total_justo_en_su_maximo_si_se_pide(client, caso, cemex, robledo):
    """El control del de arriba: 15 sí se pide, con los tres lotes completos."""
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(
        url,
        _envio(client, url, robledo, **{f"total-{cemento}": "15"}, **_lotes(caso, "1", "1", "1")),
    )

    assert respuesta.status_code == 302
    assert [c for d, _, c in _pedido(Pedido.objects.get()) if d == "Cemento gris"] == [
        D("4"),
        D("6"),
        D("5"),
    ]


def test_un_total_de_mas_en_un_insumo_quitado_no_estorba(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)

    respuesta = client.post(
        url,
        _envio(client, url, robledo, **{f"total-{cemento}": "16", f"quitar-{cemento}": "on"}),
    )

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [("Arena", _muros(caso, 1), D("0.8"))]


# Un envío con error.


def test_con_un_error_la_lista_dice_lo_que_reparte_el_total(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = _cemento(caso)
    datos = _envio(client, url, robledo, **{f"total-{cemento}": "7"})
    datos["empresa"] = ""

    html = client.post(url, datos).text

    [renglon] = [
        r
        for r in elementos(elemento(html, "[data-insumos]"), "[data-renglon-de-insumo]")
        if "Cemento gris" in texto(r)
    ]
    assert "7 bulto" in texto(renglon)
    assert "$1,365.00" in texto(renglon)
    # 7 × 195 = 1,365 y la arena, 304, ambos al 16 %.
    assert texto(elemento(elemento(html, "[data-total-del-pedido]"), "[data-total]")) == "$1,936.04"
