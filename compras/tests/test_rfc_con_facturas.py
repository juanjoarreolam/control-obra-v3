"""El RFC de un proveedor que ya tiene comprobantes en la bandeja: el proveedor de un comprobante
no se guarda, es el que tiene el RFC de su emisor (`proveedores.comprobantes`). Con facturas
ligadas a sus pedidos, su RFC no se cambia ni se quita; sin ellas, se cambia y el mensaje avisa
cuántas facturas, egresos y complementos de pago dejan de mostrarse.

Los XML son los inventados de `compras.tests.cfdis` (`factura_por`, `egreso_por`, `xml`), de María
Rosales a Constructora Obra Demo; el pedido, el de `test_ligar_facturas`.
"""

import ast
import html
import re
from pathlib import Path

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import empresas, facturas, proveedores
from compras.models import Comprobante, TipoDeComprobante
from compras.tests.cfdis import (
    EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    xml,
)
from compras.tests.test_ligar_facturas import _pedido, _subir
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

NUEVO = "ROGM750312K46"
ACEROS = "AMA0907223T8"
FACTURA, EGRESO, COMPLEMENTO_DE_PAGO = TipoDeComprobante


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra("Real de Minas")


@pytest.fixture
def compras(admin, obra):
    """Edita pedidos y ve costos en Real de Minas: liga ahí y edita proveedores."""
    return con_rol(admin, crear_usuario("compras"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def rosales(admin, demo, obra):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de la Obra
    Demo."""
    proveedores.dar_de_alta(admin, "María Rosales Gómez", correo="maria@rosales.mx", rfc=EMISOR)
    return proveedor_validado(demo, EMISOR, quien=admin, obra=obra)


@pytest.fixture
def otro(admin, demo, obra):
    """Otro proveedor con facturas: las suyas no cuentan para Rosales."""
    return proveedor_validado(demo, ACEROS, "Aceros del Arboleda", quien=admin, obra=obra)


def _tres_facturas(admin, obra, compras, demo, rosales):
    """A1532 ligada a un pedido de Rosales; A1540 y A1541, por ligar."""
    ligada, *_ = _subir(
        admin,
        factura_por(1532, "1000.00", "160.00"),
        factura_por(1540, "2000.00", "320.00"),
        factura_por(1541, "3000.00", "480.00"),
    )
    facturas.ligar(compras, ligada, _pedido(admin, obra, rosales, demo, 12, "1000.00"))


def _de_aceros(contenido: bytes) -> bytes:
    """La misma factura, emitida por Aceros del Arboleda."""
    return contenido.replace(f'Rfc="{EMISOR}"'.encode(), f'Rfc="{ACEROS}"'.encode())


def _texto(fragmento: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragmento)).split())


def _editar(client, proveedor, *, rfc, correo="maria@rosales.mx"):
    return client.post(
        reverse("compras:proveedor", args=[proveedor.pk]),
        {"nombre": proveedor.nombre, "correo": correo, "rfc": rfc},
        follow=True,
    )


def _mensajes(respuesta) -> list[str]:
    return [_texto(m) for m in elementos(respuesta.text, "[data-mensaje]")]


def _de_todo(admin):
    """De Rosales, tres facturas por ligar, dos egresos de la primera y un complemento de pago;
    de Aceros del Arboleda, una factura."""
    _subir(
        admin,
        factura_por(1540, "2000.00", "320.00"),
        factura_por(1541, "3000.00", "480.00"),
        factura_por(1543, "1500.00", "240.00"),
        egreso_por(88, "100.00", "16.00", (("01", uuid_de_la_factura(1540)),)),
        egreso_por(89, "50.00", "8.00", (("01", uuid_de_la_factura(1540)),)),
        xml("pago"),
        _de_aceros(factura_por(1542, "4000.00", "640.00")),
    )


# Servicio.


@pytest.mark.parametrize("rfc", [NUEVO, ""], ids=["cambiarlo", "quitarlo"])
def test_con_una_factura_ligada_su_rfc_no_se_cambia_ni_se_quita(
    admin, obra, compras, demo, rosales, rfc, archivos_en_memoria
):
    _tres_facturas(admin, obra, compras, demo, rosales)

    with pytest.raises(proveedores.ProveedorRechazado) as error:
        proveedores.cambiar(compras, rosales, rosales.nombre, correo=rosales.correo, rfc=rfc)

    assert error.value.campo == "rfc"
    assert "1 factura ligada" in str(error.value)
    rosales.refresh_from_db()
    assert rosales.rfc == EMISOR
    assert proveedores.comprobantes(rosales).count() == 3


def test_con_dos_facturas_ligadas_el_rechazo_dice_las_dos(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    _tres_facturas(admin, obra, compras, demo, rosales)
    otra = proveedores.comprobantes(rosales).get(folio="1540")
    facturas.ligar(compras, otra, _pedido(admin, obra, rosales, demo, 13, "2000.00"))

    with pytest.raises(proveedores.ProveedorRechazado) as error:
        proveedores.cambiar(compras, rosales, rosales.nombre, correo=rosales.correo, rfc=NUEVO)

    assert str(error.value).startswith(
        "El proveedor «María Rosales Gómez» tiene 2 facturas ligadas a sus pedidos:"
    )


def test_con_facturas_ligadas_cambiar_solo_el_nombre_o_el_correo_se_guarda(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    _tres_facturas(admin, obra, compras, demo, rosales)

    ocultos = proveedores.cambiar(
        compras, rosales, "María Rosales", correo="ventas@rosales.mx", rfc=" rogm 750312 k45 "
    )

    assert ocultos == {FACTURA: 0, EGRESO: 0, COMPLEMENTO_DE_PAGO: 0}
    rosales.refresh_from_db()
    assert (rosales.nombre, rosales.correo, rosales.rfc) == (
        "María Rosales",
        "ventas@rosales.mx",
        EMISOR,
    )


def test_sin_facturas_ligadas_el_rfc_cambia_y_dice_cuantas_dejan_de_mostrarse(
    admin, compras, demo, rosales, otro, archivos_en_memoria
):
    _subir(admin, factura_por(1540, "2000.00", "320.00"), factura_por(1541, "3000.00", "480.00"))
    rosales_marcada, *_ = proveedores.comprobantes(rosales)
    facturas.marcar(compras, rosales_marcada)  # «no es de pedido»: también deja de mostrarse

    ocultos = proveedores.cambiar(compras, rosales, rosales.nombre, rfc=NUEVO)

    assert ocultos == {FACTURA: 2, EGRESO: 0, COMPLEMENTO_DE_PAGO: 0}
    rosales.refresh_from_db()
    assert rosales.rfc == NUEVO
    assert not proveedores.comprobantes(rosales).exists()


def test_las_facturas_del_proveedor_son_las_de_su_rfc_y_ninguna_si_no_tiene(
    admin, compras, demo, rosales, otro, archivos_en_memoria
):
    _subir(admin, factura_por(1540, "2000.00", "320.00"), factura_por(1541, "3000.00", "480.00"))
    sin_rfc = proveedores.dar_de_alta(admin, "Ferretería El Clavo")

    assert sorted(f.folio for f in proveedores.comprobantes(rosales)) == ["1540", "1541"]
    assert not proveedores.comprobantes(otro).exists()
    assert not proveedores.comprobantes(sin_rfc).exists()


# Pantalla del proveedor.


@pytest.mark.parametrize("rfc", [NUEVO, ""], ids=["cambiarlo", "quitarlo"])
def test_en_su_pantalla_el_rechazo_dice_cuantas_ligadas_y_las_dos_salidas(
    client, admin, obra, compras, demo, rosales, rfc, archivos_en_memoria
):
    _tres_facturas(admin, obra, compras, demo, rosales)
    client.force_login(compras)

    respuesta = _editar(client, rosales, rfc=rfc)

    assert respuesta.status_code == 200
    error = _texto(elemento(respuesta.text, "#id_rfc_error"))
    assert "1 factura ligada" in error
    assert "desliga" in error.lower()
    assert "da de alta otro proveedor" in error.lower()
    rosales.refresh_from_db()
    assert rosales.rfc == EMISOR

    # Control: el correo solo, con el mismo RFC, se guarda.
    guardado = _editar(client, rosales, rfc=EMISOR, correo="ventas@rosales.mx")
    assert _mensajes(guardado) == ["María Rosales Gómez guardado."]
    rosales.refresh_from_db()
    assert (rosales.correo, rosales.rfc) == ("ventas@rosales.mx", EMISOR)


@pytest.mark.parametrize(
    "folios, mensaje",
    [
        (
            [1540, 1541],
            f"2 facturas del RFC {EMISOR} dejan de mostrarse en la bandeja de facturas: vuelven "
            "en cuanto un proveedor tenga ese RFC.",
        ),
        (
            [1540],
            f"1 factura del RFC {EMISOR} deja de mostrarse en la bandeja de facturas: vuelve en "
            "cuanto un proveedor tenga ese RFC.",
        ),
    ],
    ids=["dos", "una"],
)
def test_en_su_pantalla_el_cambio_avisa_cuantas_facturas_dejan_de_mostrarse(
    client, admin, compras, demo, rosales, otro, folios, mensaje, archivos_en_memoria
):
    _subir(
        admin,
        *(factura_por(folio, "2000.00", "320.00") for folio in folios),
        _de_aceros(factura_por(1542, "4000.00", "640.00")),
    )
    client.force_login(compras)

    respuesta = _editar(client, rosales, rfc=NUEVO)

    assert _mensajes(respuesta) == ["María Rosales Gómez guardado.", mensaje]
    rosales.refresh_from_db()
    assert rosales.rfc == NUEVO


def test_en_su_pantalla_sin_facturas_de_su_rfc_solo_dice_guardado(
    client, admin, compras, demo, rosales, otro, archivos_en_memoria
):
    _subir(admin, _de_aceros(factura_por(1542, "4000.00", "640.00")))
    client.force_login(compras)

    respuesta = _editar(client, rosales, rfc=NUEVO)

    assert _mensajes(respuesta) == ["María Rosales Gómez guardado."]
    rosales.refresh_from_db()
    assert rosales.rfc == NUEVO
    assert proveedores.comprobantes(otro).count() == 1  # control: la factura sí está guardada


@pytest.mark.parametrize("rfc", [NUEVO, ""], ids=["cambiarlo", "quitarlo"])
def test_el_mensaje_cuenta_sus_facturas_egresos_y_complementos_de_pago(
    client, admin, compras, demo, rosales, otro, rfc, archivos_en_memoria
):
    _de_todo(admin)
    client.force_login(compras)

    respuesta = _editar(client, rosales, rfc=rfc)

    assert _mensajes(respuesta) == [
        "María Rosales Gómez guardado.",
        f"3 facturas, 2 egresos y 1 complemento de pago del RFC {EMISOR} dejan de mostrarse en "
        "la bandeja de facturas: vuelven en cuanto un proveedor tenga ese RFC.",
    ]
    rosales.refresh_from_db()
    assert rosales.rfc == rfc


def test_con_solo_un_egreso_el_mensaje_lo_dice(
    client, admin, compras, demo, rosales, otro, archivos_en_memoria
):
    _subir(
        admin,
        egreso_por(88, "100.00", "16.00", (("01", uuid_de_la_factura(1540)),)),
        _de_aceros(factura_por(1542, "4000.00", "640.00")),
    )
    client.force_login(compras)

    respuesta = _editar(client, rosales, rfc=NUEVO)

    assert _mensajes(respuesta) == [
        "María Rosales Gómez guardado.",
        f"1 egreso del RFC {EMISOR} deja de mostrarse en la bandeja de facturas: vuelve en "
        "cuanto un proveedor tenga ese RFC.",
    ]


def test_lo_que_el_mensaje_cuenta_es_lo_que_la_bandeja_deja_de_mostrar(
    client, admin, compras, demo, rosales, otro, archivos_en_memoria
):
    _de_todo(admin)
    client.force_login(compras)

    def pestana(clave: str) -> str:
        return client.get(reverse("compras:facturas"), {"empresa": demo.pk, "pestana": clave}).text

    def folios(html_: str, marca: str) -> list[str]:
        return sorted(_texto(elemento(r, "[data-folio]")) for r in elementos(html_, marca))

    assert folios(pestana("egresos_y_pagos"), "[data-egreso-o-pago]") == ["88", "89", "P41"]

    _editar(client, rosales, rfc=NUEVO)

    assert folios(pestana("egresos_y_pagos"), "[data-egreso-o-pago]") == []
    # Control: la factura de Aceros del Arboleda sigue en la bandeja; las de Rosales, ya no.
    assert folios(pestana("por_ligar"), "[data-factura]") == ["A1542"]


def _nombrados(fuente: str, paquete: str) -> set[str]:
    """Lo que nombran los imports de `fuente`, un módulo de `paquete`, también los de dentro de
    una función: cada módulo y cada nombre que trae de él, con los relativos (`from . import x`,
    `from .x import y`) ya resueltos contra el paquete."""
    nombrados = set()
    for nodo in ast.walk(ast.parse(fuente)):
        if isinstance(nodo, ast.Import):
            nombrados |= {alias.name for alias in nodo.names}
        elif isinstance(nodo, ast.ImportFrom):
            base = paquete.split(".")[: len(paquete.split(".")) - (nodo.level - 1)]
            modulo = ".".join([*(base if nodo.level else []), *filter(None, [nodo.module])])
            nombrados.add(modulo)
            nombrados |= {f"{modulo}.{alias.name}" for alias in nodo.names}
    return nombrados


def _nombra_a_facturas(nombrados: set[str]) -> bool:
    return any(n == "compras.facturas" or n.startswith("compras.facturas.") for n in nombrados)


def test_proveedores_no_importa_facturas_ni_dentro_de_una_funcion():
    import compras.proveedores as modulo

    nombrados = _nombrados(Path(modulo.__file__).read_text(encoding="utf-8"), "compras")

    assert not _nombra_a_facturas(nombrados)
    assert "compras.models" in nombrados  # control: sí lee sus imports
    # Control: lo encontraría de cualquiera de las formas en que se escribe, también relativo.
    for forma in (
        "import compras.facturas",
        "from compras import facturas",
        "from compras.facturas import ligar",
        "def f():\n    from . import facturas",
        "def f():\n    from .facturas import ligar",
    ):
        assert _nombra_a_facturas(_nombrados(forma, "compras")), forma
    assert not _nombra_a_facturas(_nombrados("from .models import Comprobante", "compras"))


def test_al_cambiar_el_rfc_el_candado_es_de_sus_facturas_y_por_pk(
    admin, compras, demo, rosales, otro, archivos_en_memoria
):
    """ADR 0010: el candado va sobre las facturas del proveedor, no sobre sus egresos ni sus
    complementos de pago, y por pk: el mismo orden para todo el que bloquea varias."""
    _de_todo(admin)

    with CaptureQueriesContext(connection) as consultas:
        proveedores.cambiar(compras, rosales, rosales.nombre, rfc=NUEVO)

    (candado,) = [c["sql"] for c in consultas if "FOR UPDATE" in c["sql"]]
    tabla = Comprobante._meta.db_table
    assert f'"{tabla}"."rfc_emisor" = \'{EMISOR}\'' in candado
    assert f'"{tabla}"."tipo" = \'{FACTURA.value}\'' in candado
    assert candado.endswith(f'ORDER BY "{tabla}"."id" ASC FOR UPDATE OF "{tabla}"')
