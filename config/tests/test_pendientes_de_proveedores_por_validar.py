"""Los proveedores por validar llegan a los pendientes del administrador (spec #110, ADR 0033):
uno por cada proveedor con RFC y algún pedido emitido (emitido, cerrado o cancelado después de
emitirse) que aún no está validado. No son de ninguna obra: en el inicio van en su propia sección,
«General», antes de las obras, y los de una obra nunca los incluyen."""

import datetime
import re

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import empresas, proveedores
from compras.models import EstadoDePedido, Pedido, Proveedor
from compras.tests.utiles import arboleda
from config import pendientes
from config.pendientes import Firma
from config.tests import utiles
from obras.tests.utiles import asignar, crear_administrador, crear_obra, nombrar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

POR_VALIDAR = "Proveedor por validar"


def _el(dia: int, hora: int = 10) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime(2026, 12, dia, hora, 0))


@pytest.fixture
def ana():
    """La administradora, sin rol en ninguna obra."""
    return nombrar(crear_administrador("ana"), "Ana", "Ruiz")


@pytest.fixture
def alfa(ana):
    return empresas.dar_de_alta(ana, "Constructora Alfa", clave="CA", rfc="CAL010101AB1")


@pytest.fixture
def beta(ana):
    return empresas.dar_de_alta(ana, "Inmobiliaria Beta", clave="IB", rfc="IBE020202CD3")


@pytest.fixture
def torre(ana):
    return arboleda(obra="Torre Norte")


@pytest.fixture
def casa_pino(ana):
    return crear_obra("Casa Pino")


@pytest.fixture
def luis(torre, casa_pino):
    """Compras en Torre Norte y Casa Pino: edita pedidos y ve costos; no es administrador."""
    asignar(torre.compras, "compras", casa_pino)
    return nombrar(torre.compras, "Luis", "Mora")


@pytest.fixture
def elena(torre, casa_pino):
    """Dirección en Torre Norte y Casa Pino: autoriza pedidos; no es administradora."""
    asignar(torre.direccion, "direccion", casa_pino)
    return nombrar(torre.direccion, "Elena", "Vega")


def _proveedor(quien, nombre: str, rfc: str = "", **validacion) -> Proveedor:
    proveedor = proveedores.dar_de_alta(quien, nombre, rfc=rfc)
    if validacion:
        Proveedor.objects.filter(pk=proveedor.pk).update(**validacion)
        proveedor.refresh_from_db()
    return proveedor


def _pedido(proveedor, empresa, obra, estado, *, quien, emitido_en=None, creado_en=None):
    pedido = Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        estado=estado,
        emitido_en=emitido_en,
        creado_por=quien,
    )
    if creado_en is not None:
        Pedido.objects.filter(pk=pedido.pk).update(creado_en=creado_en)
    return pedido


@pytest.fixture
def cementos(ana, alfa, torre):
    """Cementos del Valle, con un pedido emitido de Alfa el 05/12/2026 en Torre Norte."""
    proveedor = _proveedor(ana, "Cementos del Valle", "CDV190315AB1")
    _pedido(proveedor, alfa, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(5))  # fmt: skip
    return proveedor


@pytest.fixture
def aceros(ana, beta, torre):
    """Aceros del Norte, con solo un pedido de Beta cancelado después de emitirse el 08/12/2026."""
    proveedor = _proveedor(ana, "Aceros del Norte", "ANO200610CD2")
    _pedido(proveedor, beta, torre.obra, EstadoDePedido.CANCELADO, quien=torre.compras,
            emitido_en=_el(8))  # fmt: skip
    return proveedor


@pytest.fixture
def dos_por_validar(cementos, aceros):
    return cementos, aceros


def _por_validar(usuario) -> list[str]:
    return [p.titulo for p in pendientes.de(usuario) if p.que == POR_VALIDAR]


def _por_autorizar(obra, quien, empresa, ana):
    """Un pedido por autorizar en `obra`, capturado por `quien`, a un proveedor sin RFC."""
    sin_rfc = proveedores.buscar("Cemex") or _proveedor(ana, "Cemex")
    return _pedido(sin_rfc, empresa, obra, EstadoDePedido.POR_AUTORIZAR, quien=quien)


def _inicio(client, usuario) -> str:
    client.force_login(usuario)
    return client.get(reverse("inicio")).text


def _cuenta_del_menu(html: str) -> int | None:
    """La cuenta de «Pendientes» en el menú, o None si no la lleva."""
    cuentas = set(
        re.findall(r'aria-label="Pendientes: (\d+) por atender"', elemento(html, "#menu"))
    )
    assert len(cuentas) <= 1, cuentas
    return int(cuentas.pop()) if cuentas else None


def _total_del_titulo(html: str) -> int | None:
    hallados = elementos(html, "[data-total-de-pendientes]")
    return int(texto(hallados[0])) if hallados else None


# Un pendiente por proveedor por validar.


def test_el_administrador_tiene_un_pendiente_por_cada_proveedor_por_validar(
    ana, alfa, beta, torre, dos_por_validar
):
    t = torre.obra
    compras = torre.compras
    ferreteria = _proveedor(ana, "Ferretería Sol", "FSO170808GH4")
    _pedido(ferreteria, alfa, t, EstadoDePedido.POR_AUTORIZAR, quien=compras)
    pinturas = _proveedor(ana, "Pinturas Sur", "PSU180505JK5")
    _pedido(pinturas, alfa, t, EstadoDePedido.RECHAZADO, quien=compras)
    papeleria = _proveedor(ana, "Papelería Centro")
    _pedido(papeleria, alfa, t, EstadoDePedido.EMITIDO, quien=compras, emitido_en=_el(6))
    maderas = _proveedor(ana, "Maderas Roble", "MRO160404LM6", validado_en=_el(1), validado_por=ana)
    _pedido(maderas, alfa, t, EstadoDePedido.EMITIDO, quien=compras, emitido_en=_el(7))
    # Se canceló estando por autorizar: nunca se emitió. Cuenta la emisión, no el estado.
    ladrillera = _proveedor(ana, "Ladrillera Sur", "LSU150202NP7")
    _pedido(ladrillera, beta, t, EstadoDePedido.CANCELADO, quien=compras)

    assert _por_validar(ana) == ["Cementos del Valle", "Aceros del Norte"]


def test_el_validado_por_la_migracion_no_queda_por_validar(ana, alfa, torre, cementos):
    migrado = _proveedor(ana, "Grava Fina", "GFI140101QR8", validado_en=_el(1), validado_por=None)
    _pedido(migrado, alfa, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(4))  # fmt: skip

    assert migrado.validado
    assert _por_validar(ana) == ["Cementos del Valle"]  # control: el que sí está por validar


def test_cada_pendiente_dice_el_proveedor_su_rfc_y_la_firma_que_falta(ana, dos_por_validar):
    cementos, aceros = dos_por_validar

    de_cementos, de_aceros = [p for p in pendientes.de(ana) if p.que == POR_VALIDAR]

    assert de_cementos.obra is None
    assert de_cementos.folio == ""
    assert de_cementos.titulo == "Cementos del Valle"
    assert de_cementos.detalle == "RFC CDV190315AB1"
    assert (de_cementos.cifra, de_cementos.unidad) == (None, "")
    assert (de_cementos.hecho, de_cementos.total, de_cementos.medida) == (None, None, "")
    assert de_cementos.firmas == (Firma("Valida", "Tú", None, True),)
    assert de_cementos.accion == "Validar"
    assert de_cementos.url == reverse("compras:proveedor", args=[cementos.pk])
    assert de_cementos.desde == _el(5)
    assert (de_aceros.titulo, de_aceros.detalle) == ("Aceros del Norte", "RFC ANO200610CD2")
    assert de_aceros.url == reverse("compras:proveedor", args=[aceros.pk])


def test_el_renglon_del_inicio_dice_que_es_su_rfc_y_su_boton_sin_cifra(client, ana, cementos):
    html = _inicio(client, ana)

    renglon = elemento(elemento(html, "[data-general]"), "[data-pendiente]")
    assert "Proveedor por validar" in renglon
    assert "<strong>Cementos del Valle</strong>" in renglon
    assert "RFC CDV190315AB1" in renglon
    assert 'Valida</span> <span class="pendiente__quien">Tú</span>' in renglon
    assert f'href="{reverse("compras:proveedor", args=[cementos.pk])}">Validar</a>' in renglon
    assert "pendiente__monto" not in renglon


def test_con_varios_pedidos_emitidos_de_varias_empresas_es_un_solo_pendiente(
    ana, alfa, beta, torre, cementos
):
    _pedido(cementos, alfa, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(9))  # fmt: skip
    _pedido(cementos, beta, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(10))  # fmt: skip

    assert _por_validar(ana) == ["Cementos del Valle"]


def test_lo_rechazado_no_cuenta_y_lo_cerrado_si(ana, alfa, torre):
    pinturas = _proveedor(ana, "Pinturas Sur", "PSU180505JK5")
    _pedido(pinturas, alfa, torre.obra, EstadoDePedido.RECHAZADO, quien=torre.compras)
    assert _por_validar(ana) == []

    _pedido(pinturas, alfa, torre.obra, EstadoDePedido.CERRADO, quien=torre.compras,
            emitido_en=_el(3))  # fmt: skip

    assert _por_validar(ana) == ["Pinturas Sur"]


def test_validar_lleva_a_la_ficha_de_ese_proveedor_y_el_administrador_sin_rol_la_abre(
    client, ana, dos_por_validar
):
    cementos, aceros = dos_por_validar
    assert not ana.asignaciones.exists()
    html = _inicio(client, ana)

    primero, segundo = elementos(elemento(html, "[data-general]"), "[data-pendiente]")
    a_cementos = reverse("compras:proveedor", args=[cementos.pk])
    assert f'href="{a_cementos}"' in primero
    assert f'href="{reverse("compras:proveedor", args=[aceros.pk])}"' in segundo
    assert f'href="{a_cementos}"' not in segundo
    assert client.get(a_cementos).status_code == 200


def test_sin_proveedores_por_validar_no_hay_seccion_ni_pendiente_de_proveedor(
    client, ana, alfa, torre
):
    asignar(ana, "direccion", torre.obra)
    _por_autorizar(torre.obra, torre.compras, alfa, ana)

    html = _inicio(client, ana)

    assert elementos(html, "[data-general]") == []
    assert POR_VALIDAR not in html
    assert _por_validar(ana) == []
    # Control: lo suyo de la obra sí sale.
    assert "Pedido por autorizar" in elemento(html, "[data-grupo='Torre Norte']")


# Solo el administrador.


def test_solo_el_administrador_recibe_los_proveedores_por_validar(
    ana, alfa, torre, luis, elena, dos_por_validar
):
    _por_autorizar(torre.obra, luis, alfa, ana)

    assert _por_validar(luis) == []
    assert _por_validar(elena) == []
    # Control: Elena sí ve lo suyo de esas obras, y Ana los dos proveedores.
    assert [(p.que, p.obra) for p in pendientes.de(elena)] == [("Pedido por autorizar", torre.obra)]
    assert _por_validar(ana) == ["Cementos del Valle", "Aceros del Norte"]


def test_el_administrador_los_recibe_con_o_sin_rol_en_una_obra(ana, torre, dos_por_validar):
    assert not ana.asignaciones.exists()
    assert _por_validar(ana) == ["Cementos del Valle", "Aceros del Norte"]

    asignar(ana, "compras", torre.obra)
    utiles.requisitar(torre)  # lo por pedir de Torre Norte: lo suyo como compras

    assert [(p.que, p.obra) for p in pendientes.de(ana)] == [
        (POR_VALIDAR, None),
        (POR_VALIDAR, None),
        ("Renglones por pedir", torre.obra),
    ]


# La sección no es de ninguna obra.


@pytest.fixture
def ana_en_dos_obras(ana, alfa, torre, casa_pino, luis, dos_por_validar):
    """Ana, dirección en Torre Norte y Casa Pino, con un pedido por autorizar en cada una (los
    capturó Luis) y los dos proveedores por validar."""
    asignar(ana, "direccion", torre.obra)
    asignar(ana, "direccion", casa_pino)
    _por_autorizar(torre.obra, luis, alfa, ana)
    _por_autorizar(casa_pino, luis, alfa, ana)
    return ana


def test_el_inicio_muestra_la_seccion_general_antes_de_las_obras(
    client, ana_en_dos_obras, torre, casa_pino
):
    html = _inicio(client, ana_en_dos_obras)

    tabla = elemento(html, "[data-pendientes]")
    general = elemento(tabla, "[data-general]")
    de_casa_pino = elemento(tabla, "[data-grupo='Casa Pino']")
    de_torre = elemento(tabla, "[data-grupo='Torre Norte']")
    assert tabla.index(general) < tabla.index(de_casa_pino) < tabla.index(de_torre)
    banda = elemento(general, "[data-banda]")
    assert "General" in banda
    assert elemento(banda, "[data-cuenta]").endswith(">2</span>")
    primero, segundo = elementos(general, "[data-pendiente]")
    assert "Cementos del Valle" in primero and "Aceros del Norte" in segundo
    for grupo in (de_casa_pino, de_torre):
        (renglon,) = elementos(grupo, "[data-pendiente]")
        assert "Pedido por autorizar" in renglon
        assert POR_VALIDAR not in grupo


def test_la_portada_de_una_obra_no_lleva_los_proveedores_por_validar(
    client, ana_en_dos_obras, torre, casa_pino
):
    client.force_login(ana_en_dos_obras)

    html = client.get(reverse("obras:obra", args=[casa_pino.pk])).text

    contenido = elemento(html, "#contenido")
    assert POR_VALIDAR not in contenido
    assert "Cementos del Valle" not in contenido
    assert "Pedido por autorizar" in contenido  # control: su pedido sí
    # Aunque sus pedidos sean de Torre Norte, no pasan a los de esa obra.
    assert [p.que for p in pendientes.de_la_obra(ana_en_dos_obras, torre.obra)] == [
        "Pedido por autorizar"
    ]


def test_mis_obras_cuenta_solo_los_pendientes_de_cada_obra(
    client, ana_en_dos_obras, torre, casa_pino
):
    mis_obras = elemento(_inicio(client, ana_en_dos_obras), "[data-mis-obras]")

    assert "1 pendiente<" in elemento(mis_obras, f"[data-mi-obra={casa_pino.pk}]")
    assert "1 pendiente<" in elemento(mis_obras, f"[data-mi-obra={torre.obra.pk}]")


def test_la_banda_general_no_liga_a_ninguna_obra_y_no_se_confunde_con_una_obra_general(
    client, ana_en_dos_obras, alfa, luis, ana
):
    obra_general = crear_obra("General")
    asignar(ana, "direccion", obra_general)
    _por_autorizar(obra_general, luis, alfa, ana)

    tabla = elemento(_inicio(client, ana), "[data-pendientes]")

    general = elemento(tabla, "[data-general]")
    assert "data-enlace" not in elemento(general, "[data-banda]")
    assert len(elementos(general, "[data-pendiente]")) == 2
    de_la_obra = elemento(tabla, "[data-grupo='General']")
    a_la_obra = reverse("obras:obra", args=[obra_general.pk])
    assert f'href="{a_la_obra}"' in elemento(de_la_obra, "[data-enlace]")
    (renglon,) = elementos(de_la_obra, "[data-pendiente]")
    assert "Pedido por autorizar" in renglon
    # Los de proveedor primero; la obra «General», en su lugar alfabético (antes de Torre Norte).
    de_torre = elemento(tabla, "[data-grupo='Torre Norte']")
    de_casa_pino = elemento(tabla, "[data-grupo='Casa Pino']")
    assert tabla.index(general) < tabla.index(de_casa_pino) < tabla.index(de_la_obra)
    assert tabla.index(de_la_obra) < tabla.index(de_torre)
    # Control: las bandas de las obras sí ligan.
    assert "data-enlace" in elemento(de_torre, "[data-banda]")


# El total cuenta los proveedores por validar.


def test_el_total_cuenta_los_proveedores_por_validar_igual_que_lo_listado(
    client, ana, alfa, torre, luis, dos_por_validar
):
    asignar(ana, "direccion", torre.obra)
    _por_autorizar(torre.obra, luis, alfa, ana)

    html = _inicio(client, ana)

    assert _total_del_titulo(html) == 3
    assert _cuenta_del_menu(html) == 3
    assert len(elementos(elemento(html, "[data-pendientes]"), "[data-pendiente]")) == 3
    assert pendientes.contar(ana) == len(pendientes.de(ana)) == 3


def test_un_solo_proveedor_por_validar_da_total_uno_y_ninguno_dice_que_no_hay_nada(
    client, ana, alfa, torre
):
    html = _inicio(client, ana)
    assert "No tienes nada pendiente." in elemento(html, "[data-sin-pendientes]")
    assert _total_del_titulo(html) is None
    assert _cuenta_del_menu(html) is None

    pinturas = _proveedor(ana, "Pinturas Sur", "PSU180505JK5")
    _pedido(pinturas, alfa, torre.obra, EstadoDePedido.CERRADO, quien=torre.compras,
            emitido_en=_el(3))  # fmt: skip
    html = _inicio(client, ana)

    assert _total_del_titulo(html) == 1
    assert _cuenta_del_menu(html) == 1
    assert elementos(html, "[data-sin-pendientes]") == []


def test_a_quien_no_es_administrador_el_total_no_le_cuenta_los_proveedores(
    client, torre, luis, dos_por_validar
):
    utiles.requisitar(torre)  # lo por pedir de Torre Norte

    html = _inicio(client, luis)

    assert _total_del_titulo(html) == 1
    assert _cuenta_del_menu(html) == 1
    assert len(elementos(html, "[data-pendiente]")) == 1


def test_al_validar_un_proveedor_baja_el_total(client, ana, alfa, torre, luis, dos_por_validar):
    cementos, _ = dos_por_validar
    asignar(ana, "direccion", torre.obra)
    _por_autorizar(torre.obra, luis, alfa, ana)

    assert proveedores.validar(ana, cementos)
    html = _inicio(client, ana)

    assert _total_del_titulo(html) == 2
    assert _cuenta_del_menu(html) == 2
    renglones = elementos(elemento(html, "[data-pendientes]"), "[data-pendiente]")
    assert len(renglones) == 2
    assert "Cementos del Valle" not in elemento(html, "[data-pendientes]")
    assert "Aceros del Norte" in elemento(html, "[data-general]")


# El que lleva más tiempo esperando primero.


def test_va_primero_el_que_lleva_mas_tiempo_desde_su_primer_pedido_emitido(
    ana, alfa, beta, torre, cementos, aceros
):
    # Cementos: el 05/12 de Alfa (el de la fixture) y el 12/12 de Beta; Aceros, el 08/12.
    _pedido(cementos, beta, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(12))  # fmt: skip

    assert _por_validar(ana) == ["Cementos del Valle", "Aceros del Norte"]
    assert [p.desde for p in pendientes.de(ana)] == [_el(5), _el(8)]


def test_con_la_misma_espera_van_por_nombre(ana, alfa, beta, torre):
    # Cementos se da de alta primero: por alta iría antes.
    cementos = _proveedor(ana, "Cementos del Valle", "CDV190315AB1")
    aceros = _proveedor(ana, "Aceros del Norte", "ANO200610CD2")
    for proveedor, empresa in ((cementos, alfa), (aceros, beta)):
        _pedido(proveedor, empresa, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
                emitido_en=_el(8))  # fmt: skip

    assert _por_validar(ana) == ["Aceros del Norte", "Cementos del Valle"]


def test_lo_por_autorizar_o_rechazado_no_cuenta_como_espera(ana, alfa, torre, cementos):
    aceros = _proveedor(ana, "Aceros del Norte", "ANO200610CD2")
    _pedido(aceros, alfa, torre.obra, EstadoDePedido.EMITIDO, quien=torre.compras,
            emitido_en=_el(3))  # fmt: skip
    for estado in (EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.RECHAZADO):
        _pedido(cementos, alfa, torre.obra, estado, quien=torre.compras, creado_en=_el(1))

    de_cementos = next(p for p in pendientes.de(ana) if p.titulo == "Cementos del Valle")
    assert de_cementos.desde == _el(5)
    assert _por_validar(ana) == ["Aceros del Norte", "Cementos del Valle"]


# La descripción del módulo.


def test_la_descripcion_del_modulo_dice_que_esta_fuente_no_es_de_ninguna_obra():
    descripcion = " ".join(pendientes.__doc__.split())

    assert (
        "Proveedor por validar: al administrador, sin obra; liga a la ficha del proveedor"
        in descripcion
    )
    assert "en la obra del registro" not in descripcion
