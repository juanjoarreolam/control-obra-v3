"""La siembra para medir las listas de facturas (`scripts/sembrar_facturas_para_medir.py`): su
reparto, leído de la bandeja, lo que hace comparables dos medidas (las mismas fechas y cifras en
cada siembra, 20 proveedores y el IVA en cada factura) y, al correrla, las bases en las que se
niega a sembrar."""

import datetime
import importlib.util
import re
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.urls import reverse

from almacen.models import Almacen
from compras import cuadre
from compras.models import Comprobante, Pedido
from cuentas.models import Usuario
from obras.models import Obra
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


def test_cada_obra_sembrada_lleva_su_almacen(script):
    script.sembrar(10)

    obras = list(Obra.objects.all())
    assert len(obras) == 4
    assert [str(almacen) for almacen in Almacen.objects.all()] == [obra.nombre for obra in obras]


def _enero(dia: int, hora: int, minuto: int = 0) -> datetime.datetime:
    return datetime.datetime(2025, 1, dia, hora, minuto, tzinfo=ZoneInfo("America/Mexico_City"))


def test_las_fechas_y_las_cifras_no_dependen_de_cuando_se_siembra(script):
    script.sembrar(20)

    pedidos = list(Pedido.objects.order_by("numero"))
    assert [p.emitido_en for p in pedidos] == [_enero(6, 9)] * 5 + [_enero(6, 10)] * 5
    facturas = list(Comprobante.objects.order_by("fecha_emision"))
    cada_media_hora = [_enero(7, 9 + n // 2, 30 * (n % 2)) for n in range(1, 21)]
    assert [f.fecha_emision for f in facturas] == cada_media_hora
    # El primer pedido, de $26,750.00 más IVA, y sus dos facturas, por la mitad cada una.
    assert pedidos[0].total == D("31030.00")
    assert [(f.pedido, f.total) for f in facturas[:2]] == [(pedidos[0], D("15515.00"))] * 2


def test_los_proveedores_son_20_y_se_turnan_por_bloque(script):
    script.sembrar(220)

    turnos = [f"Proveedor de medir {n:02d}" for n in (*range(1, 21), 1, 2)]
    de_los_pedidos = Pedido.objects.order_by("numero").values_list("proveedor__nombre", flat=True)
    assert list(de_los_pedidos) == [nombre for nombre in turnos for _ in range(5)]
    de_las_facturas = Comprobante.objects.order_by("fecha_emision")
    assert [f.nombre_emisor for f in de_las_facturas] == [
        nombre.upper() for nombre in turnos for _ in range(10)
    ]


def test_cada_factura_lleva_el_iva_de_16_de_sus_conceptos(script):
    script.sembrar(20)

    facturas = Comprobante.objects.prefetch_related("conceptos__impuestos")
    assert len(facturas) == 20
    for factura in facturas:
        conceptos = factura.conceptos.all()
        sin_iva = sum(c.importe for c in conceptos)
        assert sum(i.importe for c in conceptos for i in c.impuestos.all()) == sin_iva * D("0.16")
        assert (factura.subtotal, factura.trasladados, factura.total) == (
            sin_iva,
            sin_iva * D("0.16"),
            sin_iva * D("1.16"),
        )


@pytest.fixture
def correr(script, monkeypatch, capsys):
    """Corre el script como una persona, contra la base de pruebas con los datos de `base`:
    (con qué sale, lo que dice en el error)."""

    def _correr(base: dict, cuantas: int) -> tuple[int, str]:
        for dato, valor in base.items():
            monkeypatch.setitem(settings.DATABASES["default"], dato, valor)
        return script.main(["--facturas", str(cuantas)]), capsys.readouterr().err

    return _correr


@pytest.mark.parametrize(
    ("base", "cuantas", "dice"),
    [
        ({"HOST": "db.ejemplo.com", "NAME": "medir_187_1000"}, 1000, "no es local"),
        ({"HOST": "127.0.0.1", "NAME": "control_obra"}, 1000, "no empieza con «medir_»"),
        (DE_MEDIR, 1005, "múltiplos de 10"),
        (DE_MEDIR, 0, "múltiplos de 10"),
    ],
)
def test_se_niega_a_sembrar(correr, base, cuantas, dice):
    salida, error = correr(base, cuantas)

    assert salida == 1
    assert dice in error
    assert not Obra.objects.exists()
    assert not Usuario.objects.filter(username="control").exists()


def test_se_niega_si_ya_tiene_obras(correr):
    crear_obra()

    salida, error = correr(DE_MEDIR, 10)

    assert salida == 1
    assert "ya tiene obras" in error
    assert Obra.objects.count() == 1
    assert not Comprobante.objects.exists()


def test_control_en_una_de_medir_local_y_vacia_si_siembra(correr):
    assert correr(DE_MEDIR, 10) == (0, "")
    assert (Comprobante.objects.count(), Pedido.objects.count()) == (10, 5)
