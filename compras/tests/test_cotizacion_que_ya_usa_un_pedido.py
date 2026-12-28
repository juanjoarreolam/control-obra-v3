"""La cotización que ya usa un pedido: el renglón del pedido guarda la vigencia que tenía al
crearlo, de ahí sale la señal «cotización vencida», y corregirla después queda en el historial de
cambios, con los pedidos que la usan (también la que nadie pidió queda ahí:
`test_cotizacion_corregida_en_el_historial.py`)."""

import datetime
import importlib
from decimal import Decimal as D

import pytest
from django.db.migrations.loader import MigrationLoader
from django.urls import reverse
from django.utils import timezone

from compras import cotizaciones, pedidos, proveedores
from compras.cotizaciones import Condiciones, Precio
from compras.models import Cotizacion, Flete, RenglonDePedido
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    arboleda,
    constructora_robledo,
    requisitar,
)
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MIGRACION = "0039_vigencia_de_la_cotizacion_en_el_renglon_de_pedido"
PRECIOS = {"MAT-CEM": "190", "MAT-ARE": "290"}


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    return g


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def otra(g):
    otra = crear_usuario("otra-compradora")
    asignar(otra, "compras", g.obra)
    return otra


def _dia(cuantos: int) -> datetime.date:
    """El día de hoy más `cuantos`."""
    return timezone.localdate() + datetime.timedelta(days=cuantos)


def _cotizar(g, cemex, clave="MAT-CEM", vigencia=None):
    requisitar(g, (g.muros(1), clave, "2"))
    return cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo(clave), D(PRECIOS[clave]))],
        fecha=_dia(-20),
        condiciones=Condiciones(vigencia=vigencia),
    )


def _pedir(g, cemex):
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        constructora_robledo(),
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _corregir(quien, g, cotizacion, precio="190", **condiciones):
    cotizaciones.corregir(
        quien,
        cotizacion,
        [Precio(g.insumo("MAT-CEM"), D(precio))],
        fecha=cotizacion.fecha,
        condiciones=Condiciones(**condiciones),
    )


def _detalle_del_cemento(client, g, pedido) -> tuple[str, str]:
    """La sección de autorización y el detalle del cemento, como los lee dirección."""
    client.force_login(g.direccion)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text
    (del_cemento,) = [
        d for d in elementos(pantalla, "[data-detalle-del-insumo]") if "Cemento gris" in d
    ]
    return elemento(pantalla, "[data-autorizacion]"), del_cemento


def test_cada_renglon_guarda_la_vigencia_de_su_cotizacion(g, cemex):
    _cotizar(g, cemex, "MAT-CEM", vigencia=_dia(-1))
    _cotizar(g, cemex, "MAT-ARE")

    pedido = _pedir(g, cemex)

    assert {r.descripcion: r.vigencia_de_la_cotizacion for r in pedido.renglones.all()} == {
        "Cemento gris": _dia(-1),
        "Arena": None,
    }


def test_mover_la_vigencia_despues_no_quita_la_senal_de_vencida(client, g, cemex, otra):
    cotizacion = _cotizar(g, cemex, vigencia=_dia(-1))
    pedido = _pedir(g, cemex)

    _corregir(otra, g, cotizacion, vigencia=_dia(30))

    valia = f"{_dia(-1).day} "
    autorizacion, del_cemento = _detalle_del_cemento(client, g, pedido)
    senales = texto(elemento(autorizacion, "[data-senales]"))
    assert f"Cemento gris: cotización vencida, valía hasta el {valia}" in senales
    aviso = texto(elemento(del_cemento, "[data-cotizacion-vencida]"))
    assert f"La cotización de Cemex está vencida: valía hasta el {valia}" in aviso


def test_acortar_la_vigencia_despues_no_pone_la_senal(client, g, cemex, otra):
    cotizacion = _cotizar(g, cemex, vigencia=_dia(0))  # vigente hasta hoy: aún no vence
    pedido = _pedir(g, cemex)

    _corregir(otra, g, cotizacion, vigencia=_dia(-1))

    autorizacion, del_cemento = _detalle_del_cemento(client, g, pedido)
    assert MOTIVO_DE_AUTORIZACION in autorizacion
    assert "vencida" not in autorizacion
    assert "data-ofertas" in del_cemento
    assert "data-cotizacion-vencida" not in del_cemento


def test_corregir_la_que_ya_usa_un_pedido_queda_en_el_historial(g, cemex, otra):
    cotizacion = _cotizar(g, cemex, vigencia=_dia(-1))
    pedido = _pedir(g, cemex)
    antes = Cambio.objects.count()

    _corregir(otra, g, cotizacion, precio="175.5", vigencia=_dia(30), flete=Flete.INCLUIDO)

    (cambio,) = Cambio.objects.order_by("pk")[antes:]
    escrita = "{:%d/%m/%Y}".format
    assert (cambio.quien, cambio.descripcion) == (
        otra,
        f"Corrigió la cotización de Cemex · {escrita(_dia(-20))} en {g.obra}, ya usada en "
        f"{pedido}: vigencia {escrita(_dia(-1))} → {escrita(_dia(30))}; "
        f"flete vacío → Flete incluido; precio de {g.insumo('MAT-CEM')}.",
    )
    assert cambio.detalle == {
        "cotizacion": cotizacion.pk,
        "obra": g.obra.pk,
        "pedidos": [pedido.pk],
        "antes": {
            "vigencia": _dia(-1).isoformat(),
            "flete": "",
            "precio de MAT-CEM": "190 por bulto",
        },
        "despues": {
            "vigencia": _dia(30).isoformat(),
            "flete": "Flete incluido",
            "precio de MAT-CEM": "175.5 por bulto",
        },
        "montos": {
            "precio de MAT-CEM": {"nombre": f"precio de {g.insumo('MAT-CEM')}", "en_pesos": False}
        },
    }


def test_el_historial_dice_lo_que_la_cotizacion_tenia_en_la_base_y_no_lo_que_traia_la_pantalla(
    g, cemex, otra
):
    cotizacion = _cotizar(g, cemex, vigencia=_dia(-1))
    _pedir(g, cemex)
    vieja = Cotizacion.objects.get(pk=cotizacion.pk)
    _corregir(g.compras, g, cotizacion, precio="175.5", vigencia=_dia(30), dias_de_entrega=4)

    _corregir(otra, g, vieja, precio="160", vigencia=_dia(45), dias_de_entrega=9)

    cambio = Cambio.objects.get(quien=otra)
    assert "días de entrega 4 → 9" in cambio.descripcion
    assert cambio.detalle["antes"] == {
        "vigencia": _dia(30).isoformat(),
        "dias_de_entrega": 4,
        "precio de MAT-CEM": "175.5 por bulto",
    }
    assert cambio.detalle["despues"] == {
        "vigencia": _dia(45).isoformat(),
        "dias_de_entrega": 9,
        "precio de MAT-CEM": "160 por bulto",
    }


def test_un_pedido_que_no_guardo_la_vigencia_usa_la_de_su_cotizacion(client, g, cemex):
    """El que se creó mientras se desplegaba la columna quedó sin ella."""
    cotizacion = _cotizar(g, cemex, vigencia=_dia(-1))
    pedido = _pedir(g, cemex)
    RenglonDePedido.objects.update(vigencia_de_la_cotizacion=None)

    autorizacion, del_cemento = _detalle_del_cemento(client, g, pedido)
    valia = f"valía hasta el {_dia(-1).day} "
    assert f"Cemento gris: cotización vencida, {valia}" in texto(
        elemento(autorizacion, "[data-senales]")
    )
    assert valia in texto(elemento(del_cemento, "[data-cotizacion-vencida]"))

    # Controles: la de su cotización aún vale, o la cotización no la dijo.
    for vigencia in (_dia(0), None):
        Cotizacion.objects.filter(pk=cotizacion.pk).update(vigencia=vigencia)
        autorizacion, del_cemento = _detalle_del_cemento(client, g, pedido)
        assert MOTIVO_DE_AUTORIZACION in autorizacion
        assert "vencida" not in autorizacion
        assert "data-cotizacion-vencida" not in del_cemento


def test_las_otras_condiciones_que_pueden_llevar_montos_van_solo_en_el_detalle(g, cemex, otra):
    cotizacion = _cotizar(g, cemex)
    _pedir(g, cemex)

    _corregir(otra, g, cotizacion, otras="Maniobras $1,234 por viaje")

    cambio = Cambio.objects.latest("pk")
    assert cambio.descripcion.endswith(": otras condiciones.")
    assert cambio.detalle["despues"] == {"otras_condiciones": "Maniobras $1,234 por viaje"}


def test_guardarla_igual_no_deja_renglon_la_use_un_pedido_o_no(g, cemex, otra):
    usada = _cotizar(g, cemex, vigencia=_dia(5))
    _pedir(g, cemex)
    libre = _cotizar(g, cemex, vigencia=_dia(5))
    antes = Cambio.objects.count()

    _corregir(otra, g, usada, vigencia=_dia(5))
    _corregir(otra, g, libre, vigencia=_dia(5))
    assert Cambio.objects.count() == antes

    _corregir(otra, g, usada, vigencia=_dia(6))  # control: la usada, con otra vigencia, sí
    assert Cambio.objects.count() == antes + 1


def test_corregir_una_que_nadie_pidio_deja_su_renglon(g, cemex, otra):
    _cotizar(g, cemex, vigencia=_dia(5))
    _pedir(g, cemex)
    libre = _cotizar(g, cemex, vigencia=_dia(5))
    antes = Cambio.objects.count()

    _corregir(otra, g, libre, precio="180", vigencia=_dia(6))

    (cambio,) = Cambio.objects.order_by("pk")[antes:]
    assert cambio.detalle["cotizacion"] == libre.pk
    assert cambio.detalle["pedidos"] == []
    assert "ya usada en" not in cambio.descripcion


def test_los_pedidos_que_ya_existian_toman_la_vigencia_de_su_cotizacion(g, cemex):
    _cotizar(g, cemex, "MAT-CEM", vigencia=_dia(-3))
    _cotizar(g, cemex, "MAT-ARE", vigencia=_dia(8))
    pedido = _pedir(g, cemex)
    requisitar(g, (g.muros(2), "MAT-CEM", "1"))
    (suelto,) = [
        r for r in pedidos.propuesta(g.obra, cemex) if r.fila.insumo == g.insumo("MAT-CEM")
    ]
    sin_cotizacion = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        pedido.empresa,
        [pedidos.Renglon(suelto.fila, D(1), D("190"))],
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    RenglonDePedido.objects.update(vigencia_de_la_cotizacion=None)
    modelos = MigrationLoader(None).project_state(("compras", MIGRACION)).apps

    importlib.import_module(f"compras.migrations.{MIGRACION}").llenar(modelos, None)

    assert {r.descripcion: r.vigencia_de_la_cotizacion for r in pedido.renglones.all()} == {
        "Cemento gris": _dia(-3),
        "Arena": _dia(8),
    }
    assert sin_cotizacion.renglones.get().vigencia_de_la_cotizacion is None
