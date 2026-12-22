"""Pendientes lee una sola vez, por carga, lo facturado de más que espera autorización
(`compras.por_pagar.de_los_que_esperan`): la lectura que filtra a los pedidos es la que los arma.

Umbral de $50,000.00. Los pedidos son de $11,600.00 (`compras.tests.facturado_de_mas`).
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import por_pagar
from compras.tests.facturado_de_mas import Caso
from config import pendientes
from cuentas.models import Rol
from obras import asignaciones

pytestmark = pytest.mark.django_db

QUE = "Facturado de más por autorizar"


@pytest.fixture
def a(archivos_en_memoria):
    return Caso(archivos_en_memoria)


def test_pendientes_lee_una_sola_vez_a_los_que_esperan(a, monkeypatch):
    con_46400 = a.de_11600()
    a.factura(con_46400, 1, "58000.00")
    con_58000 = a.de_11600()
    a.factura(con_58000, 2, "69600.00")
    sin_espera = a.de_11600()
    a.factura(sin_espera, 3, "11600.00")
    lecturas = []
    leer = por_pagar.de_los_que_esperan

    def contada(pedidos):
        lecturas.append(pedidos)
        return leer(pedidos)

    monkeypatch.setattr(por_pagar, "de_los_que_esperan", contada)

    de_mas = [p for p in pendientes.de(a.g.direccion) if p.que == QUE]

    assert len(lecturas) == 1
    assert sorted((p.url, p.cifra) for p in de_mas) == sorted(
        [
            (reverse("compras:pedido", args=[con_46400.pk]), "$46,400.00"),
            (reverse("compras:pedido", args=[con_58000.pk]), "$58,000.00"),
        ]
    )
    assert por_pagar.de(sin_espera).en_espera == D("0")  # control: el tercero no espera nada
    assert pendientes.contar(a.g.direccion) == len(pendientes.de(a.g.direccion))


def _de_mas(lista) -> list[tuple[str, str]]:
    return sorted((p.url, p.cifra) for p in lista if p.que == QUE)


def test_los_de_una_obra_salen_con_la_lectura_de_esa_obra(a):
    """Dirección autoriza pedidos en Arboleda y en Alameda, y en cada una espera un pedido: en los
    pendientes de Arboleda sale solo el suyo; en los de todas, los dos."""
    pedido = a.de_11600()
    a.factura(pedido, 1, "58000.00")
    alameda = a.otra("Alameda", "-alameda")
    asignaciones.asignar_rol(
        a.admin, a.g.direccion, Rol.objects.get(clave="direccion"), alameda.obra
    )
    en_alameda = alameda.pedido(2, "11600.00")
    alameda.factura(en_alameda, 2, "69600.00")
    de_arboleda = (reverse("compras:pedido", args=[pedido.pk]), "$46,400.00")
    de_alameda = (reverse("compras:pedido", args=[en_alameda.pk]), "$58,000.00")

    assert _de_mas(pendientes.de_la_obra(a.g.direccion, a.obra)) == [de_arboleda]
    assert _de_mas(pendientes.de_la_obra(a.g.direccion, alameda.obra)) == [de_alameda]
    assert _de_mas(pendientes.de(a.g.direccion)) == sorted([de_arboleda, de_alameda])  # control


def test_el_armado_arma_solo_los_pedidos_que_recibe(a):
    """El contrato de las fuentes de Pendientes: `armar(consulta, quien)` arma las filas de
    `consulta`. La lectura de cada una es la que su fuente guardó; las demás no salen."""
    uno = a.de_11600()
    a.factura(uno, 1, "58000.00")
    otro = a.de_11600()
    a.factura(otro, 2, "69600.00")
    quien = pendientes._Quien(a.g.direccion)
    consulta = pendientes._facturado_de_mas_por_autorizar(quien, None)
    assert set(consulta) == {uno, otro}  # control: la fuente leyó a los dos

    armados = pendientes._armar_facturado_de_mas(consulta.filter(pk=otro.pk), quien)

    assert _de_mas(armados) == [(reverse("compras:pedido", args=[otro.pk]), "$58,000.00")]
