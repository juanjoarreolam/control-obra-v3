"""El PDF del pedido en varias hojas: cada una dice en cuál va y cuántas son, y ni los totales ni la
firma pasan solos a otra hoja: se llevan por lo menos un insumo.

Los insumos son artículos de la bolsa (uno por renglón, cada uno con su «bolsa de la obra» debajo).
Para recorrer todos los bordes de la hoja con un mismo pedido, se alarga el domicilio de la obra,
que el PDF lee al descargarlo: cada renglón de más empuja la tabla hacia abajo."""

import io
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from pypdf import PdfReader

from compras import bolsa, cotizaciones, empresas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador, nombrar

pytestmark = pytest.mark.django_db

DIRECTORA = "Daniela Reyes Luna"


def _pedido_de(articulos: int, *, condiciones: str = ""):
    """Un pedido autorizado (con su «Autorizó») de `articulos` renglones."""
    g = arboleda()
    nombrar(g.direccion, "Daniela", "Reyes Luna")
    g.obra.umbral_de_autorizacion = D("1")
    g.obra.save()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )
    pedidos_a_la_bolsa = [
        bolsa.pedir(g.residente, g.obra, f"Guante {n}", "par", D("1")) for n in range(articulos)
    ]
    cotizaciones.capturar(
        g.compras, g.obra, cemex, [Precio(a, D("40")) for a in pedidos_a_la_bolsa]
    )
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        condiciones=condiciones,
        motivo_de_autorizacion="Prueba",
    )
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    return pedido


def _hojas(pedido) -> list[str]:
    """El texto de cada hoja, con sus espacios juntos."""
    lector = PdfReader(io.BytesIO(pedidos.pdf(pedido)))
    return [" ".join(hoja.extract_text().split()) for hoja in lector.pages]


def _con_domicilio_de(pedido, renglones: int):
    pedido.obra.domicilio = "\n".join(f"Calle {n}" for n in range(renglones))
    pedido.obra.save()
    return pedido


def test_un_pedido_de_una_hoja_no_dice_pagina():
    (hoja,) = _hojas(_pedido_de(3))

    assert "Página" not in hoja
    assert "Subtotal" in hoja  # control: salió completo


def test_de_la_segunda_hoja_en_adelante_arriba_se_lee_de_que_pedido_es():
    pedido = _pedido_de(60)
    identifica = f"Pedido {pedido.folio} Cemex · entregar en Bosques Arboleda"

    primera, *demas = _hojas(pedido)

    assert identifica not in primera
    assert len(demas) == 2
    assert all(identifica in hoja for hoja in demas)


def test_cada_hoja_dice_en_cual_va_y_cuantas_son():
    hojas = _hojas(_pedido_de(60))

    assert len(hojas) == 3
    assert [f"Página {n} de 3" in hoja for n, hoja in enumerate(hojas, start=1)] == [True] * 3
    assert sum(hoja.count("Página") for hoja in hojas) == 3


@pytest.mark.parametrize(
    "articulos, condiciones",
    [(14, ""), (8, "Entrega en una sola exhibición.\n" * 8)],
    ids=["sin-condiciones", "con-condiciones"],
)
def test_ni_los_totales_ni_la_firma_pasan_solos_a_otra_hoja(articulos, condiciones):
    pedido = _pedido_de(articulos, condiciones=condiciones)
    cuantas_hojas = set()

    for renglones in range(0, 50):
        hojas = _hojas(_con_domicilio_de(pedido, renglones))
        cuantas_hojas.add(len(hojas))

        for cierre in ("Subtotal", "Total", "Autorizó", DIRECTORA):
            (con_el_cierre,) = [hoja for hoja in hojas if cierre in hoja]
            assert "bolsa de la obra" in con_el_cierre, (renglones, cierre)
        assert sum(hoja.count("bolsa de la obra") for hoja in hojas) == articulos, renglones

    assert cuantas_hojas == {1, 2}  # control: el recorrido sí cruzó el borde de la hoja


def test_con_unas_condiciones_de_mas_de_una_hoja_el_pdf_sale_completo():
    condiciones = "\n".join(f"Condición {n}." for n in range(90))

    texto = " ".join(_hojas(_pedido_de(3, condiciones=condiciones)))

    assert "Condición 0." in texto and "Condición 89." in texto
    assert "Autorizó" in texto


# El residente de la ficha, si sigue de alta, va también en el renglón de arriba de cada hoja.


def _con_ana_de_residente(pedido):
    ana = get_user_model().objects.create_user(
        username="aruiz", first_name="Ana", last_name="Ruiz", telefono="618 555 1234"
    )
    pedido.obra.residente = ana
    pedido.obra.save()
    return ana


def test_con_el_residente_de_alta_la_segunda_hoja_dice_el_contacto_en_obra():
    pedido = _pedido_de(60)
    _con_ana_de_residente(pedido)

    primera, segunda, _ = _hojas(pedido)

    assert (
        f"Pedido {pedido.folio} Cemex · entregar en Bosques Arboleda · "
        "contacto en obra Ana Ruiz, 618 555 1234"
    ) in segunda
    assert "CONTACTO EN OBRA" in primera


def test_con_el_residente_de_baja_la_segunda_hoja_no_lleva_el_contacto_en_obra():
    pedido = _pedido_de(60)
    ana = _con_ana_de_residente(pedido)
    ana.is_active = False
    ana.save()

    primera, segunda, _ = _hojas(pedido)

    assert f"Pedido {pedido.folio} Cemex · entregar en Bosques Arboleda" in segunda  # control
    assert "contacto en obra" not in segunda
    assert "Ana Ruiz" not in segunda and "618 555 1234" not in segunda
    assert "CONTACTO EN OBRA" not in primera and "Ana Ruiz" not in primera
