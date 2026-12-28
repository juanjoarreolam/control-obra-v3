"""El crédito con que queda un pedido (los menores días de las cotizaciones de sus renglones, ADR
0029) se dice antes de crearlo, con el insumo que lo deja de contado, y en su página."""

from decimal import Decimal as D

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from compras import bolsa, cotizaciones, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import FormaDePago, Pedido
from compras.tests.utiles import (
    arboleda,
    clave_en_el_pedido_nuevo,
    constructora_robledo,
    requisitar,
)
from tests.elementos import elemento, texto
from tests.envio import como_datos, lo_que_manda
from tests.navegador import LAPTOP, abrir

A_15 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=15)
A_30 = Condiciones(forma_de_pago=FormaDePago.CREDITO, dias_de_credito=30)
A_CREDITO_SIN_DIAS = Condiciones(forma_de_pago=FormaDePago.CREDITO)
SIN_DECIR = Condiciones()


def _por_pedir(cemento: Condiciones, arena: Condiciones, guantes: Condiciones):
    """Cemento, arena y unos guantes de la bolsa por pedir, cada uno en su cotización de Cemex con
    esas condiciones."""
    g = arboleda()
    constructora_robledo()
    requisitar(g, (g.muros(1), "MAT-CEM", "4"), (g.muros(1), "MAT-ARE", "0.8"))
    g.guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    for item, precio, condiciones in (
        (g.insumo("MAT-CEM"), "195", cemento),
        (g.insumo("MAT-ARE"), "380", arena),
        (g.guantes, "85", guantes),
    ):
        cotizaciones.capturar(
            g.compras, g.obra, cemex, [Precio(item, D(precio))], condiciones=condiciones
        )
    g.nuevo = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    return g


def _dice(pantalla: str) -> str:
    return texto(elemento(pantalla, "[data-credito-del-pedido]"))


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("condiciones", "antes", "despues"),
    [
        ((A_15, A_15, A_15), "Crédito a 15 días", "Crédito a 15 días"),
        (
            (A_30, A_15, A_30),
            "Crédito a 15 días, el menor plazo de sus cotizaciones",
            "Crédito a 15 días",
        ),
        (
            (A_15, A_30, SIN_DECIR),
            "Queda de contado: Guantes de carnaza no trae días de crédito",
            "De contado",
        ),
        (
            (A_CREDITO_SIN_DIAS, A_30, SIN_DECIR),
            "Queda de contado: Cemento gris y Guantes de carnaza no traen días de crédito",
            "De contado",
        ),
        ((SIN_DECIR, SIN_DECIR, SIN_DECIR), "De contado", "De contado"),
    ],
    ids=["todas-igual", "el-menor", "uno-sin-dias", "dos-sin-dias", "ninguna-dice"],
)
def test_el_pedido_nuevo_y_el_pedido_dicen_su_credito(client, condiciones, antes, despues):
    g = _por_pedir(*condiciones)
    client.force_login(g.compras)
    nuevo = client.get(g.nuevo).text

    assert _dice(nuevo) == antes

    client.post(g.nuevo, como_datos(lo_que_manda(nuevo, "[data-enviar-una-vez]")))
    pedido = client.get(reverse("compras:pedido", args=[Pedido.objects.get().pk])).text
    assert _dice(pedido) == despues


@pytest.mark.django_db
def test_al_regresar_con_un_error_el_credito_no_cuenta_lo_que_se_quito(client):
    g = _por_pedir(A_15, A_15, SIN_DECIR)
    client.force_login(g.compras)
    enviado = como_datos(lo_que_manda(client.get(g.nuevo).text, "[data-enviar-una-vez]"))
    sin_empresa = enviado | {"empresa": ""}

    # Control: con los guantes en el pedido, queda de contado.
    assert _dice(client.post(g.nuevo, sin_empresa).text).startswith("Queda de contado: Guantes")
    sin_guantes = {f"quitar-{clave_en_el_pedido_nuevo(g.guantes)}": "on"}
    assert _dice(client.post(g.nuevo, sin_empresa | sin_guantes).text) == "Crédito a 15 días"


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_el_credito_sigue_lo_que_se_quita_del_pedido(navegador):
    g = _por_pedir(A_15, A_30, SIN_DECIR)
    pagina = abrir(navegador, g.compras, g.nuevo, LAPTOP)
    credito = pagina.locator("[data-credito-del-pedido]")
    lista = pagina.locator("[data-insumos] [data-insumo]")
    expect(credito).to_have_text("Queda de contado: Guantes de carnaza no trae días de crédito")

    lista.filter(has_text="Guantes de carnaza").click()
    pagina.locator("[data-de-insumo]:visible").get_by_label("Quitar del pedido").check()
    expect(credito).to_have_text("Crédito a 15 días, el menor plazo de sus cotizaciones")

    lista.filter(has_text="Cemento gris").click()
    pagina.locator("[data-de-insumo]:visible input[name^=cantidad]").fill("0")
    expect(credito).to_have_text("Crédito a 30 días")
