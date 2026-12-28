"""La siembra para medir las listas de facturas (`scripts/sembrar_facturas_para_medir.py`): su
reparto, leído de la bandeja, y las bases en las que se niega a sembrar."""

import importlib.util
import re
from pathlib import Path

import pytest
from django.urls import reverse

from compras import cuadre
from compras.models import Comprobante, Pedido
from cuentas.models import Usuario
from obras.tests.utiles import crear_obra
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sembrar_facturas_para_medir.py"
DE_MEDIR = {"HOST": "127.0.0.1", "NAME": "medir_187_1000"}


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("sembrar_facturas_para_medir", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _cuentas(html: str) -> list[str]:
    return [texto(p) for p in elementos(elemento(html, "[data-pestanas]"), "[data-pestana]")]


def test_mil_facturas_se_reparten_en_700_100_200_y_500_pedidos(client, script):
    script.sembrar(1000)

    client.force_login(Usuario.objects.get(username="control"))
    html = client.get(reverse("compras:facturas"), {"pestana": "egresos_y_pagos"}).text
    assert _cuentas(html) == [
        "Pedidos por facturar 100",
        "Por ligar 200",
        "Ligadas 700",
        "No son de pedido 100",
        "Egresos y complementos de pago 0",
    ]
    assert Pedido.objects.count() == 500
    faltas = cuadre.faltas_por_facturar(Pedido.objects.all())
    # Los 400 completos lo están al centavo, y a los demás les falta algo.
    assert sorted(f == 0 for f in faltas.values()) == [False] * 100 + [True] * 400
    assert all(f >= 0 for f in faltas.values())


def test_cada_factura_lleva_cinco_conceptos_y_cada_pedido_cinco_renglones(script):
    script.sembrar(20)

    assert [f.conceptos.count() for f in Comprobante.objects.all()] == [5] * 20
    assert [p.renglones.count() for p in Pedido.objects.all()] == [5] * 10
    # Todos sus nombres son inventados y dicen para qué son.
    nombres = {str(p.proveedor) for p in Pedido.objects.all()} | {
        str(p.obra) for p in Pedido.objects.all()
    }
    assert all(re.search("de medir", nombre) for nombre in nombres)


@pytest.mark.parametrize(
    ("base", "cuantas", "dice"),
    [
        ({"HOST": "db.ejemplo.com", "NAME": "medir_187_1000"}, 1000, "no es local"),
        ({"HOST": "127.0.0.1", "NAME": "control_obra"}, 1000, "no empieza con «medir_»"),
        (DE_MEDIR, 1005, "múltiplos de 10"),
        (DE_MEDIR, 0, "múltiplos de 10"),
    ],
)
def test_se_niega_a_sembrar(script, base, cuantas, dice):
    assert dice in script.por_que_no(base, cuantas)


def test_se_niega_con_obras_y_siembra_en_la_vacia(script):
    assert script.por_que_no(DE_MEDIR, 1000) == ""
    crear_obra()
    assert "ya tiene obras" in script.por_que_no(DE_MEDIR, 1000)
