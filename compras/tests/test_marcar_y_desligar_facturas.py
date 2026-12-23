"""Despachar las facturas de la bandeja que no se ligan: marcar la que no es de pedido, regresar
a por ligar una marcada, desligar una ligada y saltar la que no se quiere decidir todavía.

Los XML son los inventados de `compras.tests.cfdis` (el ingreso de María Rosales trae un importe
con IVA de 9,955.24); los pedidos, los de `test_ligar_facturas`, de un artículo con IVA de 16 %.
"""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por, xml
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.test_ligar_facturas import SEGUNDA, _pedido, _propuestos, _subir, _texto
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra("Real de Minas")


@pytest.fixture
def compras(admin, obra):
    """Edita pedidos y ve costos en Real de Minas: ahí liga."""
    return con_rol(admin, crear_usuario("compras"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def rosales(admin, demo, obra):
    """La emisora de los XML de prueba: proveedor validado, con un pedido emitido de la Obra
    Demo."""
    return proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=obra)


def _decision(factura) -> tuple:
    factura.refresh_from_db()
    return (factura.situacion, factura.pedido, factura.decidida_por)


# Servicio: marcar «no es de pedido».


def test_marcar_la_pasa_a_no_es_de_pedido_con_quien_y_cuando_y_queda_en_el_historial(
    admin, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    antes, cambios = timezone.now(), Cambio.objects.count()

    facturas.marcar(compras, factura)

    assert _decision(factura) == (SituacionDeLaFactura.NO_ES_DE_PEDIDO, None, compras)
    assert antes <= factura.decidida_en <= timezone.now()
    assert Cambio.objects.count() == cambios + 1
    renglon = Cambio.objects.latest("pk")
    assert renglon.quien == compras
    assert renglon.descripcion == (
        "Marcó la factura A1532 de María Rosales Gómez como «no es de pedido»."
    )


# Servicio: regresar a por ligar.


def test_regresar_devuelve_una_marcada_a_por_ligar_y_queda_en_el_historial(
    admin, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    facturas.marcar(admin, factura)
    cambios = Cambio.objects.count()

    facturas.regresar(compras, factura)

    assert _decision(factura) == (SituacionDeLaFactura.POR_LIGAR, None, None)
    assert factura.decidida_en is None
    assert Cambio.objects.count() == cambios + 1
    renglon = Cambio.objects.latest("pk")
    assert renglon.quien == compras
    assert renglon.descripcion == "Regresó a por ligar la factura A1532 de María Rosales Gómez."


# Servicio: desligar.


def test_desligar_la_regresa_a_por_ligar_y_baja_lo_ya_facturado_de_su_pedido(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    primera, segunda = _subir(admin, xml("ingreso"), xml("ingreso", uuid=SEGUNDA))
    pedido = _pedido(admin, obra, rosales, demo, 7, "17164.69")  # 19,911.04
    facturas.ligar(compras, primera, pedido)
    facturas.ligar(compras, segunda, pedido)
    cambios = Cambio.objects.count()

    facturas.desligar(compras, segunda, pedido)

    assert _decision(segunda) == (SituacionDeLaFactura.POR_LIGAR, None, None)
    assert segunda.decidida_en is None
    assert Cambio.objects.count() == cambios + 1
    renglon = Cambio.objects.latest("pk")
    assert renglon.quien == compras
    assert renglon.descripcion == (
        "Desligó la factura A1532 de María Rosales Gómez del pedido COD-7 de Real de Minas."
    )
    # Ya facturado: de 19,910.48 con las dos, a 9,955.24 con la primera.
    assert _propuestos(compras, segunda) == [
        (pedido, D("19911.04"), D("9955.24"), D("9955.80")),
    ]
    assert list(pedido.facturas.all()) == [primera]


def test_solo_desliga_quien_liga_en_la_obra_del_pedido(
    admin, obra, compras, demo, rosales, archivos_en_memoria
):
    otra = crear_obra("Los Arcos")
    de_otra_obra = con_rol(
        admin, crear_usuario("arcos"), otra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    (factura,) = _subir(admin, xml("ingreso"))
    pedido = _pedido(admin, obra, rosales, demo, 7, "8582.59")
    facturas.ligar(compras, factura, pedido)
    cambios = Cambio.objects.count()

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.desligar(de_otra_obra, factura, pedido)
    assert str(rechazo.value) == "No puedes desligar facturas de los pedidos de Real de Minas."
    assert _decision(factura) == (SituacionDeLaFactura.LIGADA, pedido, compras)
    assert Cambio.objects.count() == cambios

    facturas.desligar(compras, factura, pedido)  # control: quien liga en Real de Minas, sí
    assert _decision(factura) == (SituacionDeLaFactura.POR_LIGAR, None, None)


# Servicio: cada acción, solo desde su situación.

POR_LIGAR = "La factura A1532 ya está por ligar."
LIGADA = "La factura A1532 ya está ligada al pedido COD-7."
MARCADA = "La factura A1532 ya está marcada como «no es de pedido»."
EGRESO = "El comprobante 88 no es una factura."
# Desligar se pide desde la pantalla de un pedido: la que ya no está ligada a él no lo está.
NO_ESTA = "La factura A1532 ya no está ligada a este pedido."


@pytest.mark.parametrize(
    ("accion", "desde", "motivo"),
    [
        ("marcar", "ligada", LIGADA),
        ("marcar", "marcada", MARCADA),
        ("marcar", "egreso", EGRESO),
        ("regresar", "por_ligar", POR_LIGAR),
        ("regresar", "ligada", LIGADA),
        ("desligar", "por_ligar", NO_ESTA),
        ("desligar", "marcada", NO_ESTA),
        ("desligar", "egreso", EGRESO),
    ],
)
def test_cada_accion_se_rechaza_fuera_de_su_situacion_sin_cambiar_nada(
    accion, desde, motivo, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    factura, egreso = _subir(admin, xml("ingreso"), xml("egreso"))
    pedido = _pedido(admin, obra, rosales, demo, 7, "8582.59")
    if desde == "ligada":
        facturas.ligar(compras, factura, pedido)
    elif desde == "marcada":
        facturas.marcar(compras, factura)
    comprobante = egreso if desde == "egreso" else factura
    antes, cambios = _decision(comprobante), Cambio.objects.count()

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        getattr(facturas, accion)(compras, comprobante, *([pedido] if accion == "desligar" else []))
    assert str(rechazo.value) == motivo
    assert _decision(comprobante) == antes
    assert Cambio.objects.count() == cambios


# Pantalla: la bandeja de facturas.

URL = "compras:facturas"
TERCERA = "5f3c9a1e-7b2d-4c8e-9a41-000000000003"


def _tres(admin) -> list:
    """Tres facturas por ligar de María Rosales, en este orden en la lista: A1532, A1600, A1601."""
    return _subir(
        admin,
        xml("ingreso"),
        xml("ingreso", uuid=SEGUNDA, cambios={'Folio="1532"': 'Folio="1600"'}),
        xml("ingreso", uuid=TERCERA, cambios={'Folio="1532"': 'Folio="1601"'}),
    )


def _detalle(client, empresa, **pedido) -> str:
    return elemento(
        client.get(reverse(URL), {"empresa": empresa.pk, "pestana": "por_ligar", **pedido}).text,
        "[data-detalle]",
    )


def test_no_es_de_pedido_la_marca_sin_motivo_y_la_lista_avanza_a_la_siguiente(
    client, admin, compras, demo, rosales, archivos_en_memoria
):
    _, a1600, a1601 = _tres(admin)
    client.force_login(compras)
    assert elementos(_detalle(client, demo, factura=a1600.pk), "[data-marcar]")

    respuesta = client.post(reverse("compras:marcar_factura", args=[a1600.pk]))

    bandeja = f"{reverse(URL)}?empresa={demo.pk}&pestana=por_ligar"
    assert respuesta.status_code == 302
    assert respuesta.url == f"{bandeja}&factura={a1601.pk}#detalle"
    html = client.get(respuesta.url).text
    assert _texto(elemento(html, "[data-mensajes]")) == (
        "Marcaste la factura A1600 como «no es de pedido»."
    )
    assert _texto(elemento(html, "#factura-elegida")) == "A1601 · María Rosales Gómez"

    # En su pestaña, con quién y cuándo (ya de noche: en UTC es el día siguiente).
    Comprobante.objects.filter(pk=a1600.pk).update(
        decidida_en=datetime.datetime(2026, 11, 8, 5, 30, tzinfo=datetime.UTC)
    )
    detalle = _detalle(client, demo, pestana="no_son_de_pedido")
    assert _texto(elemento(detalle, "[data-marcada]")) == (
        "Marcada como «no es de pedido» · compras · 7 Nov 2026, 23:30"
    )


def test_la_marca_quien_liga_en_alguna_obra(
    client, admin, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    url = reverse("compras:marcar_factura", args=[factura.pk])

    # El administrador abre la bandeja, pero no liga en ninguna obra.
    client.force_login(admin)
    assert not elementos(_detalle(client, demo), "[data-marcar]")
    assert client.post(url).status_code == 403
    assert _decision(factura) == (SituacionDeLaFactura.POR_LIGAR, None, None)

    client.force_login(compras)  # control: quien liga en alguna obra, sí
    assert elementos(_detalle(client, demo), "[data-marcar]")
    assert client.post(url).status_code == 302
    assert _decision(factura) == (SituacionDeLaFactura.NO_ES_DE_PEDIDO, None, compras)


def test_regresar_a_por_ligar_devuelve_la_marcada_a_la_bandeja(
    client, admin, compras, demo, rosales, archivos_en_memoria
):
    (factura,) = _subir(admin, xml("ingreso"))
    facturas.marcar(compras, factura)
    url = reverse("compras:regresar_factura", args=[factura.pk])

    client.force_login(admin)  # abre la bandeja, pero no liga en ninguna obra
    assert not elementos(_detalle(client, demo, pestana="no_son_de_pedido"), "[data-regresar]")
    assert client.post(url).status_code == 403
    assert _decision(factura) == (SituacionDeLaFactura.NO_ES_DE_PEDIDO, None, compras)

    client.force_login(compras)  # control: quien liga en alguna obra, sí
    assert elementos(_detalle(client, demo, pestana="no_son_de_pedido"), "[data-regresar]")
    respuesta = client.post(url)
    assert respuesta.status_code == 302
    assert respuesta.url == f"{reverse(URL)}?empresa={demo.pk}&pestana=no_son_de_pedido"
    html = client.get(respuesta.url).text
    assert _texto(elemento(html, "[data-mensajes]")) == "Regresaste la factura A1532 a por ligar."
    detalle = _detalle(client, demo)  # de nuevo por ligar
    assert _texto(elemento(detalle, "#factura-elegida")) == "A1532 · María Rosales Gómez"
    assert elementos(detalle, "[data-marcar]")


def _liga_en_los_arcos(admin, demo, rosales):
    """Quien liga en Los Arcos, donde la Obra Demo también le emitió un pedido a María Rosales (y
    se canceló): ve sus facturas en la bandeja, pero no liga en Real de Minas."""
    los_arcos = crear_obra("Los Arcos")
    Pedido.objects.create(
        obra=los_arcos,
        proveedor=rosales,
        empresa=demo,
        estado=EstadoDePedido.CANCELADO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    return con_rol(
        admin, crear_usuario("arcos"), los_arcos, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )


def test_desligar_es_de_quien_liga_en_la_obra_del_pedido_desde_la_pestana(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    arcos = _liga_en_los_arcos(admin, demo, rosales)
    (factura,) = _subir(admin, xml("ingreso"))
    pedido = _pedido(admin, obra, rosales, demo, 7, "8582.59")
    facturas.ligar(compras, factura, pedido)
    url = reverse("compras:desligar_factura", args=[factura.pk])
    pantalla = pestana_del_pedido(pedido, ancla="detalle")

    # Abren la bandeja y ven la ligada, pero no ligan en Real de Minas: «Ligadas» ya no desliga
    # (#138), y desde el pedido elegido en «Pedidos por facturar» su envío no la desliga. Quien
    # liga en Los Arcos no abre el pedido (404); el administrador sí, en solo lectura (403).
    for otro, abre in ((arcos, False), (admin, True)):
        client.force_login(otro)
        detalle = _detalle(client, demo, pestana="ligadas")
        assert elementos(detalle, "[data-ligada]")
        assert not elementos(detalle, "[data-desligar]")
        assert bool(elementos(detalle, "[data-a-la-pantalla]")) is abre
        assert client.post(url, {"pedido": pedido.pk}).status_code == (403 if abre else 404)
    assert _decision(factura) == (SituacionDeLaFactura.LIGADA, pedido, compras)

    client.force_login(compras)  # control: quien liga en Real de Minas, sí, desde la pestaña
    detalle = _detalle(client, demo, pestana="ligadas")
    assert not elementos(detalle, "[data-desligar]")
    assert f'href="{pantalla.replace("&", "&amp;")}"' in elemento(detalle, "[data-a-la-pantalla]")
    assert elementos(client.get(pantalla).text, f"[data-desligar={factura.pk}]")
    respuesta = client.post(url, {"pedido": pedido.pk})
    assert respuesta.status_code == 302
    assert respuesta.url == pantalla
    html = client.get(respuesta.url).text
    assert _texto(elemento(html, "[data-mensajes]")) == "Desligaste A1532: saldo a favor $0.00"
    assert _decision(factura) == (SituacionDeLaFactura.POR_LIGAR, None, None)


def test_en_ligadas_el_pedido_y_su_obra_solo_los_ve_quien_abre_los_pedidos_de_esa_obra(
    client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    arcos = _liga_en_los_arcos(admin, demo, rosales)
    (factura,) = _subir(admin, xml("ingreso"))
    facturas.ligar(compras, factura, _pedido(admin, obra, rosales, demo, 7, "8582.59"))
    Comprobante.objects.filter(pk=factura.pk).update(
        decidida_en=datetime.datetime(2026, 11, 8, 5, 30, tzinfo=datetime.UTC)
    )

    def ligada(quien) -> str:
        client.force_login(quien)
        detalle = _detalle(client, demo, pestana="ligadas")
        return _texto(elemento(detalle, "[data-ligada]"))

    for otro in (arcos, admin):  # abren la bandeja, pero no los pedidos de Real de Minas
        assert ligada(otro) == "Ligada a un pedido de otra obra · compras · 7 Nov 2026, 23:30"
        assert "COD-7" not in _detalle(client, demo, pestana="ligadas")
    # Control: quien abre los pedidos de Real de Minas ve cuál.
    assert ligada(compras) == "Ligada al pedido COD-7 · Real de Minas · compras · 7 Nov 2026, 23:30"


@pytest.mark.parametrize("accion", ["marcar_factura", "regresar_factura"])
def test_al_rechazarla_por_ligada_el_pedido_solo_se_le_nombra_a_quien_abre_los_de_esa_obra(
    accion, client, admin, obra, compras, demo, rosales, archivos_en_memoria
):
    arcos = _liga_en_los_arcos(admin, demo, rosales)
    (factura,) = _subir(admin, xml("ingreso"))
    pedido = _pedido(admin, obra, rosales, demo, 7, "8582.59")
    facturas.ligar(compras, factura, pedido)

    def rechazo(quien) -> str:
        client.force_login(quien)
        respuesta = client.post(reverse(f"compras:{accion}", args=[factura.pk]), follow=True)
        return _texto(elemento(respuesta.text, "[data-mensajes]"))

    assert rechazo(arcos) == "La factura A1532 ya está ligada a un pedido de otra obra."
    # Control: quien abre los pedidos de Real de Minas lee cuál.
    assert rechazo(compras) == LIGADA
    assert _decision(factura) == (SituacionDeLaFactura.LIGADA, pedido, compras)


SIN_REGISTRAR = "GOPJ800101AB3"  # un emisor que no es proveedor: la bandeja no lo muestra


@pytest.mark.parametrize(
    ("accion", "situacion"),
    [
        ("marcar_factura", SituacionDeLaFactura.POR_LIGAR),
        ("regresar_factura", SituacionDeLaFactura.NO_ES_DE_PEDIDO),
        ("desligar_factura", SituacionDeLaFactura.LIGADA),
        ("revisar_estatus_de_la_factura", SituacionDeLaFactura.POR_LIGAR),
    ],
)
def test_las_acciones_de_la_bandeja_no_encuentran_la_factura_de_un_emisor_que_no_es_proveedor(
    accion,
    situacion,
    client,
    admin,
    obra,
    compras,
    demo,
    rosales,
    archivos_en_memoria,
    sat_en_memoria,
):
    oculta, suya = _subir(admin, xml("ingreso", uuid=SEGUNDA), xml("ingreso"))
    # Su emisor no es proveedor, directo en la base: como la dejaba la subida de antes del ADR 0033,
    # que la guardaba sin mostrarla.
    Comprobante.objects.filter(pk=oculta.pk).update(rfc_emisor=SIN_REGISTRAR)
    pedido = _pedido(admin, obra, rosales, demo, 7, "8582.59")
    ligada = situacion == SituacionDeLaFactura.LIGADA
    Comprobante.objects.filter(pk__in=[oculta.pk, suya.pk]).update(
        situacion=situacion,
        pedido=pedido if ligada else None,
        decidida_por=None if situacion == SituacionDeLaFactura.POR_LIGAR else compras,
    )
    antes, consultas = _decision(oculta), len(sat_en_memoria.expresiones)
    client.force_login(compras)

    def pulsar(factura):
        return client.post(reverse(f"compras:{accion}", args=[factura.pk]), {"pedido": pedido.pk})

    assert pulsar(oculta).status_code == 404
    assert _decision(oculta) == antes
    assert len(sat_en_memoria.expresiones) == consultas
    # Control: la del proveedor registrado, en la misma situación, sí.
    assert pulsar(suya).status_code == 302
    if accion == "revisar_estatus_de_la_factura":
        assert len(sat_en_memoria.expresiones) == consultas + 1
    else:
        assert _decision(suya) != antes


def _saltar(detalle: str) -> str:
    """A dónde lleva «Saltar»."""
    (enlace,) = elementos(detalle, "[data-saltar]")
    return unescape(re.search(r'href="([^"]+)"', enlace).group(1))


def test_saltar_no_pasa_a_una_factura_de_otra_empresa(
    client, admin, compras, demo, rosales, archivos_en_memoria
):
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    proveedor_validado(robledo, EMISOR, quien=admin)
    temprana, de_robledo, tardia = _subir(
        admin,
        factura_por(1, "100.00", "16.00", fecha="2026-11-01T10:00:00"),
        _con_receptor(
            factura_por(2, "100.00", "16.00", fecha="2026-11-02T10:00:00"), "CAA010101AB1"
        ),
        factura_por(3, "100.00", "16.00", fecha="2026-11-03T10:00:00"),
    )
    client.force_login(compras)

    # La de Robledo tiene fecha de en medio, pero es de otra empresa.
    assert _saltar(_detalle(client, demo, factura=temprana.pk)) == (
        f"?empresa={demo.pk}&pestana=por_ligar&factura={tardia.pk}#detalle"
    )
    assert de_robledo.empresa != demo


def _con_receptor(contenido: bytes, rfc: str) -> bytes:
    assert f'Rfc="{RECEPTOR}"'.encode() in contenido
    return contenido.replace(f'Rfc="{RECEPTOR}"'.encode(), f'Rfc="{rfc}"'.encode())


def test_saltar_pasa_a_la_siguiente_sin_cambiar_nada_y_desde_la_ultima_a_la_primera(
    client, admin, compras, demo, rosales, archivos_en_memoria
):
    a1532, a1600, a1601 = _tres(admin)
    cambios = Cambio.objects.count()
    client.force_login(compras)
    bandeja = f"?empresa={demo.pk}&pestana=por_ligar"  # la liga es relativa a la bandeja

    a_la_siguiente = _saltar(_detalle(client, demo, factura=a1600.pk))
    assert a_la_siguiente == f"{bandeja}&factura={a1601.pk}#detalle"
    detalle = elemento(client.get(reverse(URL) + a_la_siguiente).text, "[data-detalle]")
    assert _texto(elemento(detalle, "#factura-elegida")) == "A1601 · María Rosales Gómez"
    assert _saltar(detalle) == f"{bandeja}&factura={a1532.pk}#detalle"

    assert [_decision(f) for f in (a1532, a1600, a1601)] == [
        (SituacionDeLaFactura.POR_LIGAR, None, None)
    ] * 3
    assert Cambio.objects.count() == cambios
