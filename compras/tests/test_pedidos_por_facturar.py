"""La pestaña «Pedidos por facturar» de la bandeja de facturas (ticket #141, spec #129; en dos
columnas desde el ticket #152, spec #150): los pedidos emitidos o cerrados de la empresa, de las
obras donde quien mira liga (todas, el administrador), con falta por facturar de más de $1 y
alguna candidata; cada uno con su obra y su falta (solo a quien ve costos en su obra), por el
número de su folio. Es la que abre la bandeja sin pestaña pedida; los regresos a «Por ligar» la
nombran. Lo del pedido elegido lo vigila `test_pedidos_por_facturar_en_dos_columnas`.

Los datos son los comunes del ticket: Promotora Estrella (PE) y Desarrollos Laguna (DL), las obras
Residencial Encinos y Torre Mirador, y cuatro proveedores validados. Las facturas se guardan
directo en la base, con sus conceptos (`ligar_al_pedido.Escenario`)."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from compras import acceso, bandeja, cuadre, empresas, facturas, proveedores
from compras.models import (
    ArticuloDeLaBolsa,
    EstadoDePedido,
    Pedido,
    Proveedor,
    RenglonDePedido,
    SituacionDeLaFactura,
)
from compras.tests.ligar_al_pedido import (
    CANCELADA,
    LAGUNA,
    LIGADA,
    PROMOTORA,
    RIOS,
    TUBOS,
    Concepto,
    Escenario,
    _a_las_diez,
    dia,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

DELTA = "FDE190505IJ5"
ALTAMIRA = "AAL200606KL6"
NO_ES_DE_PEDIDO = SituacionDeLaFactura.NO_ES_DE_PEDIDO

TUBO = "Tubo PVC sanitario 4 pulg"
CODO = "Codo PVC 4 pulg x 90°"
LLAVE = "Llave de paso 1/2 pulg"
CEMENTO = "Cemento gris 50 kg"
DISCO = "Disco de corte 4 1/2 pulg"


@dataclass
class Datos:
    e: Escenario
    delta: Proveedor
    altamira: Proveedor
    renata: object
    hugo: object
    paula: object
    tomas: object

    def pedido(self, folio: str) -> Pedido:
        return self.e.pedidos[folio]

    def factura(self, folio: str):
        return self.e.facturas[folio]


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


def _pedido(e: Escenario, folio, obra, fecha, lineas, *, proveedor, unidad="pza", **kw) -> Pedido:
    """Un pedido de `e.pedido`, con su fecha de creación y de emisión el día `fecha` y sus
    líneas en `unidad`. `lineas`: (descripción, cantidad, precio)."""
    pedido = e.pedido(folio, obra, lineas, proveedor=proveedor, **kw)
    momento = _a_las_diez(fecha)
    Pedido.objects.filter(pk=pedido.pk).update(
        creado_en=momento, emitido_en=momento if pedido.emitido_en else None
    )
    RenglonDePedido.objects.filter(pedido=pedido).update(unidad=unidad)
    ArticuloDeLaBolsa.objects.filter(pedidos__pedido=pedido).update(unidad=unidad)
    pedido.refresh_from_db()
    return pedido


def _concepto(descripcion: str, cantidad: str, unidad: str, precio: str) -> Concepto:
    return Concepto("", descripcion, cantidad, unidad, precio)


@pytest.fixture
def d() -> Datos:
    admin = crear_administrador("admin-de-la-spec")
    promotora = empresas.dar_de_alta(admin, "Promotora Estrella", clave="PE", rfc=PROMOTORA)
    laguna = empresas.dar_de_alta(admin, "Desarrollos Laguna", clave="DL", rfc=LAGUNA)
    encinos, mirador = (crear_obra(n) for n in ("Residencial Encinos", "Torre Mirador"))
    tubos = _validado(admin, "Tubos y Conexiones del Bajío", TUBOS)
    rios = _validado(admin, "Materiales Ríos", RIOS)
    delta = _validado(admin, "Ferretera Delta", DELTA)
    altamira = _validado(admin, "Aceros Altamira", ALTAMIRA)
    e = Escenario(admin, promotora, laguna, encinos, mirador, None, tubos, rios)

    # Los pedidos de Promotora Estrella.
    _pedido(
        e,
        "PE-407",
        encinos,
        dia(8, 20),
        ((CEMENTO, "50", "210.00"),),
        proveedor=rios,
        unidad="bulto",
    )
    pe401 = _pedido(
        e,
        "PE-401",
        encinos,
        dia(9, 1),
        ((TUBO, "40", "392.00"), (CODO, "80", "54.00")),
        proveedor=tubos,
    )
    pe402 = _pedido(
        e,
        "PE-402",
        encinos,
        dia(9, 5),
        ((CEMENTO, "200", "210.00"),),
        proveedor=rios,
        unidad="bulto",
        estado=EstadoDePedido.CERRADO,
    )
    pe403 = _pedido(e, "PE-403", encinos, dia(9, 8), ((DISCO, "50", "100.00"),), proveedor=delta)
    _pedido(
        e,
        "PE-404",
        mirador,
        dia(9, 10),
        (("Tubo PVC hidráulico 2 pulg", "100", "145.00"),),
        proveedor=tubos,
        unidad="tramo",
    )
    pe405 = _pedido(
        e,
        "PE-405",
        encinos,
        dia(9, 12),
        (("Disco de corte 7 pulg", "30", "100.00"),),
        proveedor=delta,
    )
    _pedido(
        e,
        "PE-406",
        encinos,
        dia(9, 15),
        ((TUBO, "10", "392.00"), (CODO, "30", "54.00"), (LLAVE, "5", "500.00")),
        proveedor=tubos,
        estado=EstadoDePedido.CERRADO,
    )
    _pedido(
        e, "PE-408", encinos, dia(9, 16), (("Varilla 3/8", "100", "90.00"),), proveedor=altamira
    )
    pe409 = _pedido(
        e,
        "PE-409",
        encinos,
        dia(9, 17),
        ((CEMENTO, "20", "210.00"),),
        proveedor=rios,
        unidad="bulto",
        estado=EstadoDePedido.CERRADO,
    )
    _pedido(
        e,
        "PE-410",
        encinos,
        dia(9, 18),
        ((TUBO, "10", "392.00"),),
        proveedor=tubos,
        estado=EstadoDePedido.CANCELADO,
    )
    _pedido(
        e,
        "por autorizar",
        encinos,
        dia(9, 19),
        ((CODO, "10", "54.00"),),
        proveedor=tubos,
        estado=EstadoDePedido.POR_AUTORIZAR,
        emitido=False,
    )
    # De Desarrollos Laguna.
    _pedido(
        e,
        "DL-201",
        encinos,
        dia(9, 2),
        ((TUBO, "40", "392.00"),),
        proveedor=tubos,
        empresa=laguna,
    )

    # Las ligadas y el egreso.
    e.factura(
        "BV-1301",
        "9094.40",
        dia(10, 8),
        retenido="98.00",
        pedido=pe401,
        situacion=LIGADA,
        conceptos=(_concepto("TUBO PVC SANIT 4 PULG", "20", "pza", "392.00"),),
    )
    e.egreso("NC-12", "1160.00", dia(10, 25), acredita=("BV-1301",))
    e.factura(
        "MR-501",
        "46400.00",
        dia(10, 9),
        emisor=RIOS,
        pedido=pe402,
        situacion=LIGADA,
        conceptos=(
            _concepto("CEMENTO GRIS 50 KG", "190", "bulto", "210.00"),
            _concepto("FLETE", "1", "servicio", "100.00"),
        ),
    )
    e.factura("FD-701", "5798.99", dia(10, 10), emisor=DELTA, pedido=pe403, situacion=LIGADA)
    e.factura("FD-702", "3479.00", dia(10, 11), emisor=DELTA, pedido=pe405, situacion=LIGADA)
    e.factura("MR-505", "6032.00", dia(10, 12), emisor=RIOS, pedido=pe409, situacion=LIGADA)

    # Las por ligar a Promotora Estrella.
    e.factura(
        "BV-1310",
        "4547.20",
        dia(11, 2),
        conceptos=(_concepto("TUBO PVC SANIT 4 PULG", "10", "pza", "392.00"),),
    )
    e.factura(
        "BV-1311",
        "1879.20",
        dia(11, 3),
        conceptos=(_concepto("CODO PVC 4 X 90", "30", "pza", "54.00"),),
    )
    e.factura(
        "BV-1314",
        "2900.00",
        dia(11, 4),
        conceptos=(_concepto("LLAVE DE PASO 1/2", "5", "pza", "500.00"),),
    )
    e.factura("BV-1318", "400.00", dia(11, 5), moneda="USD")
    e.factura(
        "MR-510",
        "2436.00",
        dia(11, 6),
        emisor=RIOS,
        conceptos=(_concepto("CEMENTO GRIS 50 KG", "10", "bulto", "210.00"),),
    )
    e.factura(
        "MR-511",
        "4292.00",
        dia(11, 7),
        emisor=RIOS,
        conceptos=(_concepto("MORTERO 50 KG", "20", "bulto", "185.00"),),
    )
    e.factura(
        "FD-710",
        "330.60",
        dia(11, 8),
        emisor=DELTA,
        conceptos=(_concepto("DISCO DE CORTE 4 1/2", "3", "pza", "95.00"),),
    )
    e.factura("AA-901", "1160.00", dia(11, 9), emisor=ALTAMIRA, sat=CANCELADA)
    e.factura("AA-902", "2320.00", dia(11, 10), emisor=ALTAMIRA)
    e.factura(
        "AA-903",
        "2320.00",
        dia(11, 11),
        emisor=ALTAMIRA,
        sustituye=("AA-902",),
        situacion=NO_ES_DE_PEDIDO,
    )
    # La por ligar a Desarrollos Laguna.
    e.factura(
        "BV-1330",
        "4547.20",
        dia(11, 12),
        empresa=laguna,
        conceptos=(_concepto("TUBO PVC SANIT 4 PULG", "10", "pza", "392.00"),),
    )

    renata = con_rol(
        admin, crear_usuario("renata"), encinos, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )
    hugo = con_rol(admin, crear_usuario("hugo"), mirador, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    tomas = con_rol(
        admin,
        crear_usuario("tomas"),
        encinos,
        Accion.VER_PEDIDOS,
        Accion.AUTORIZAR_PEDIDOS,
        Accion.VER_COSTOS,
    )
    paula = crear_administrador("paula")
    return Datos(e, delta, altamira, renata, hugo, paula, tomas)


CINCO = ["PE-401", "PE-402", "PE-403", "PE-406", "PE-407"]
PESTANAS = ["pedidos_por_facturar", "por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos"]


def _bandeja(client, quien, empresa=None, **parametros):
    client.force_login(quien)
    if empresa is not None:
        parametros = {"empresa": empresa.pk, **parametros}
    respuesta = client.get(reverse("compras:facturas"), parametros)
    assert respuesta.status_code == 200
    return respuesta


def _seguir(client, href: str):
    """Sigue una liga de la página; una que empieza con «?» es de la bandeja."""
    href = href.replace("&amp;", "&")
    if href.startswith("?"):
        href = reverse("compras:facturas") + href
    respuesta = client.get(href)
    assert respuesta.status_code == 200
    return respuesta


def _abierta(html: str) -> str:
    """La clave de la pestaña abierta."""
    (abierta,) = re.findall(
        r'data-pestana="(\w+)" aria-current="page"', elemento(html, "[data-pestanas]")
    )
    return abierta


def _fila_de_pestanas(html: str) -> list[str]:
    """Cada pestaña como se lee, en su orden: «Pedidos por facturar 5»."""
    return [texto(p) for p in elementos(elemento(html, "[data-pestanas]"), "[data-pestana]")]


def _cuenta(html: str, clave: str = "pedidos_por_facturar") -> int:
    return int(texto(elemento(html, f"[data-pestana={clave}]")).rsplit(" ", 1)[1])


def _pedidos(html: str) -> list[str]:
    """Los folios de los renglones de la pestaña, en su orden; [] si dice «Nada aquí.»."""
    if not elementos(html, "[data-pedidos-por-facturar]"):
        assert texto(elemento(html, "[data-vacio]")) == "Nada aquí."
        return []
    tabla = elemento(html, "[data-pedidos-por-facturar]")
    return re.findall(r'data-pedido-por-facturar="([^"]+)"', tabla)


def _renglon(html: str, folio: str) -> str:
    return elemento(
        elemento(html, "[data-pedidos-por-facturar]"), f"[data-pedido-por-facturar={folio}]"
    )


def _falta(html: str, folio: str) -> str:
    return texto(elemento(_renglon(html, folio), "[data-falta]"))


def _lista_de_facturas(html: str) -> list[str]:
    lista = elemento(html, "[data-lista]")
    return [texto(f) for f in elementos(lista, "[data-folio]")]


def _detalle(html: str) -> str:
    return texto(elemento(elemento(html, "[data-detalle]"), "#factura-elegida"))


# La pestaña, primera y la que abre la bandeja.


def test_sin_pestana_la_bandeja_abre_en_pedidos_por_facturar(client, d):
    html = _bandeja(client, d.renata, d.e.promotora).text
    fila = _fila_de_pestanas(html)
    assert fila[0] == "Pedidos por facturar 5"
    assert [p.rsplit(" ", 1)[0] for p in fila[1:]] == [
        "Por ligar",
        "Ligadas",
        "No son de pedido",
        "Egresos y complementos de pago",
    ]
    assert re.findall(r'data-pestana="(\w+)"', elemento(html, "[data-pestanas]")) == PESTANAS
    assert _abierta(html) == "pedidos_por_facturar"
    assert _pedidos(html) == CINCO
    # Sin la lista de comprobantes de «Por ligar»: BV-1310 sale solo entre las facturas por ligar
    # del pedido elegido (ticket #153), no en la lista de la izquierda.
    assert not elementos(html, "[data-lista]")
    assert "BV-1310" not in elemento(html, "[data-pedidos-por-facturar]")
    assert "MR-510" not in html


def test_con_por_ligar_abre_por_ligar_con_su_lista_de_facturas(client, d):
    html = _bandeja(client, d.renata, d.e.promotora, pestana="por_ligar").text
    assert _abierta(html) == "por_ligar"
    assert {"BV-1310", "MR-510"} <= set(_lista_de_facturas(html))
    assert _fila_de_pestanas(html)[0] == "Pedidos por facturar 5"
    assert not elementos(html, "[data-pedidos-por-facturar]")


def test_una_factura_en_la_direccion_sin_pestana_no_abre_su_detalle(client, d):
    bv1310 = d.factura("BV-1310")
    html = _bandeja(client, d.renata, d.e.promotora, factura=bv1310.pk).text
    assert _abierta(html) == "pedidos_por_facturar"
    assert not elementos(html, "[data-detalle]")
    # Control: con «Por ligar», su detalle.
    html = _bandeja(client, d.renata, d.e.promotora, pestana="por_ligar", factura=bv1310.pk).text
    assert _detalle(html).startswith("BV-1310")


def test_la_liga_facturas_del_menu_abre_pedidos_por_facturar(client, d):
    html = _bandeja(client, d.renata, d.e.promotora, pestana="por_ligar").text
    (href,) = re.findall(r'href="(/compras/facturas/[^"]*)"', elemento(html, "#menu"))
    html = _seguir(client, href).text
    assert _abierta(html) == "pedidos_por_facturar"


def test_el_selector_de_empresas_abre_pedidos_por_facturar(client, d):
    html = _bandeja(client, d.renata, d.e.promotora, pestana="por_ligar").text
    href = re.search(r'href="([^"]*)"', elemento(html, "[data-empresa=DL]"))[1]
    html = _seguir(client, href).text
    assert _abierta(html) == "pedidos_por_facturar"
    assert _pedidos(html) == ["DL-201"]


def test_saltar_vuelve_a_por_ligar_con_la_siguiente(client, d):
    bv1310 = d.factura("BV-1310")
    html = _bandeja(client, d.renata, d.e.promotora, pestana="por_ligar", factura=bv1310.pk).text
    href = re.search(r'href="([^"]*)"', elemento(html, "[data-saltar]"))[1]
    html = _seguir(client, href).text
    assert _abierta(html) == "por_ligar"
    assert _detalle(html).startswith("BV-1311")


def test_revisar_estatus_vuelve_a_por_ligar_con_la_misma(client, d):
    bv1310 = d.factura("BV-1310")
    client.force_login(d.renata)
    respuesta = client.post(
        reverse("compras:revisar_estatus_de_la_factura", args=[bv1310.pk]), follow=True
    )
    html = respuesta.content.decode()
    assert _abierta(html) == "por_ligar"
    assert _detalle(html).startswith("BV-1310")


def test_marcar_no_es_de_pedido_lleva_a_la_siguiente_en_por_ligar(client, d):
    fd710 = d.factura("FD-710")
    client.force_login(d.renata)
    respuesta = client.post(reverse("compras:marcar_factura", args=[fd710.pk]), follow=True)
    html = respuesta.content.decode()
    fd710.refresh_from_db()
    assert fd710.situacion == NO_ES_DE_PEDIDO
    assert _abierta(html) == "por_ligar"
    assert elementos(html, "[data-detalle]")


def test_el_contador_sale_en_cualquier_pestana(client, d):
    html = _bandeja(client, d.renata, d.e.promotora, pestana="ligadas").text
    assert _abierta(html) == "ligadas"
    assert _cuenta(html) == 5


def test_quien_no_abre_la_bandeja_recibe_403(client, d):
    client.force_login(d.tomas)
    assert client.get(reverse("compras:facturas")).status_code == 403


# Qué pedidos lista.


def test_el_borde_del_umbral_de_un_peso(client, d):
    pedidos = _pedidos(_bandeja(client, d.renata, d.e.promotora).text)
    assert "PE-403" in pedidos  # falta $1.01
    assert "PE-405" not in pedidos  # falta $1.00


def test_la_falta_negativa_no_sale(client, d):
    pedidos = _pedidos(_bandeja(client, d.renata, d.e.promotora).text)
    assert "PE-409" not in pedidos  # falta de -$1,160.00, con MR-510 y MR-511 por ligar
    assert "PE-402" in pedidos  # del mismo proveedor


def test_sin_candidatas_vigentes_no_sale(client, d):
    pedidos = _pedidos(_bandeja(client, d.renata, d.e.promotora).text)
    assert "PE-408" not in pedidos  # solo AA-901 (cancelada) y AA-902 (sustituida)
    assert "PE-401" in pedidos


def test_ni_el_cancelado_ni_el_por_autorizar(client, d):
    pedidos = _pedidos(_bandeja(client, d.renata, d.e.promotora).text)
    assert "PE-410" not in pedidos
    assert not [p for p in pedidos if not p.startswith("PE-")]  # el por autorizar, sin folio
    assert len(_pedidos(_bandeja(client, d.paula, d.e.promotora).text)) == 6
    assert {"PE-401", "PE-406"} <= set(pedidos)


def test_cada_empresa_sus_pedidos(client, d):
    html = _bandeja(client, d.renata, d.e.promotora).text
    assert "DL-201" not in _pedidos(html)
    html = _bandeja(client, d.renata, d.e.laguna).text
    assert _pedidos(html) == ["DL-201"]
    assert _cuenta(html) == 1


def test_un_egreso_que_acredita_tambien_una_por_ligar_no_resta(client, d):
    d.e.egreso("NC-14", "580.00", dia(11, 20), acredita=("BV-1301", "BV-1310"))
    html = _bandeja(client, d.renata, d.e.promotora).text
    assert _falta(html, "PE-401") == "$15,265.60"


# De qué obras.


def test_solo_las_obras_donde_liga(client, d):
    pedidos = _pedidos(_bandeja(client, d.renata, d.e.promotora).text)
    assert "PE-404" not in pedidos
    assert "PE-401" in pedidos


def test_hugo_ve_los_de_torre_mirador(client, d):
    html = _bandeja(client, d.hugo, d.e.promotora).text
    assert _pedidos(html) == ["PE-404"]
    assert _cuenta(html) == 1


def test_el_administrador_ve_los_de_todas_las_obras(client, d):
    html = _bandeja(client, d.paula, d.e.promotora).text
    assert _pedidos(html) == ["PE-401", "PE-402", "PE-403", "PE-404", "PE-406", "PE-407"]
    assert _cuenta(html) == 6


def test_hugo_en_desarrollos_laguna_no_ve_nada(client, d):
    html = _bandeja(client, d.hugo, d.e.laguna).text
    assert _pedidos(html) == []
    assert _cuenta(html) == 0
    assert _pedidos(_bandeja(client, d.renata, d.e.laguna).text) == ["DL-201"]


# Cada renglón.


def test_el_renglon_del_pe401(client, d):
    html = _bandeja(client, d.renata, d.e.promotora).text
    renglon = _renglon(html, "PE-401")
    assert texto(elemento(renglon, "[data-proveedor]")) == "Tubos y Conexiones del Bajío"
    assert texto(elemento(renglon, "[data-folio]")) == "PE-401"
    assert texto(elemento(renglon, "[data-obra]")) == "Residencial Encinos"
    assert _falta(html, "PE-401") == "$15,265.60"
    assert "candidata" not in renglon


def test_la_falta_resta_el_egreso_y_toma_el_importe_con_iva(client, d):
    html = _bandeja(client, d.renata, d.e.promotora).text
    falta = _falta(html, "PE-401")
    assert falta == "$15,265.60"
    assert falta not in ("$14,105.60", "$15,363.60")


def test_la_falta_al_borde(client, d):
    assert _falta(_bandeja(client, d.renata, d.e.promotora).text, "PE-403") == "$1.01"


def test_la_factura_repetida_baja_la_falta(client, d):
    d.e.factura(
        "BV-1340",
        "4547.20",
        dia(10, 20),
        pedido=d.pedido("PE-406"),
        situacion=LIGADA,
        conceptos=(_concepto("TUBO PVC SANIT 4 PULG", "10", "pza", "392.00"),),
    )
    html = _bandeja(client, d.renata, d.e.promotora).text
    assert _falta(html, "PE-406") == "$4,779.20"


def test_el_renglon_elige_su_pedido_en_la_pestana(client, d):
    html = _bandeja(client, d.renata, d.e.promotora).text
    href = re.search(r'href="([^"]*)"', _renglon(html, "PE-406"))[1]
    pe406 = d.pedido("PE-406")
    assert href == (
        f"?empresa={d.e.promotora.pk}&amp;pestana=pedidos_por_facturar&amp;pedido={pe406.pk}#detalle"
    )
    respuesta = _seguir(client, href)
    assert respuesta.templates[0].name == "compras/facturas.html"
    elegido = elemento(respuesta.text, "[data-pedido-elegido]")
    assert texto(elemento(elegido, "[data-dato=folio]")) == "PE-406"


# El orden.


def test_van_por_el_numero_del_folio(client, d):
    assert _pedidos(_bandeja(client, d.renata, d.e.promotora).text) == CINCO
    pedidos = _pedidos(_bandeja(client, d.paula, d.e.promotora).text)
    assert pedidos == ["PE-401", "PE-402", "PE-403", "PE-404", "PE-406", "PE-407"]


# El filtro de proveedor.


@pytest.mark.parametrize(
    ("quien", "proveedor", "pedidos"),
    [
        ("renata", TUBOS, ["PE-401", "PE-406"]),
        ("renata", RIOS, ["PE-402", "PE-407"]),
        ("paula", TUBOS, ["PE-401", "PE-404", "PE-406"]),
        ("paula", DELTA, ["PE-403"]),
    ],
)
def test_el_filtro_de_proveedor_filtra_la_pestana_y_su_contador(
    client, d, quien, proveedor, pedidos
):
    elegido = Proveedor.objects.get(rfc=proveedor)
    html = _bandeja(client, getattr(d, quien), d.e.promotora, proveedor=elegido.pk).text
    assert _pedidos(html) == pedidos
    assert _cuenta(html) == len(pedidos)


def test_con_todos_los_cinco(client, d):
    html = _bandeja(client, d.renata, d.e.promotora, proveedor="").text
    assert _pedidos(html) == CINCO
    assert _cuenta(html) == 5


# Los montos.


def test_el_administrador_sin_rol_no_recibe_la_falta(client, d):
    de_renata = _bandeja(client, d.renata, d.e.promotora)
    de_paula = _bandeja(client, d.paula, d.e.promotora)
    assert muestra_monto(de_renata, D("15265.60"))
    assert not muestra_monto(de_paula, D("15265.60"))
    renglon = _renglon(de_paula.text, "PE-401")
    assert texto(elemento(renglon, "[data-obra]")) == "Residencial Encinos"
    assert texto(elemento(renglon, "[data-folio]")) == "PE-401"
    assert not elementos(de_paula.text, "[data-falta]")


def test_el_administrador_que_liga_en_una_obra_recibe_solo_su_falta(client, d):
    con_rol(d.e.admin, d.paula, d.e.encinos, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    respuesta = _bandeja(client, d.paula, d.e.promotora)
    assert muestra_monto(respuesta, D("15265.60"))
    assert not muestra_monto(respuesta, D("16820.00"))
    assert "PE-404" in _pedidos(respuesta.text)


def _pe404_con_sku_y_una_ligada(d: Datos) -> None:
    """El PE-404 con el SKU de su línea y una factura ligada de $5,800.00."""
    pe404 = d.pedido("PE-404")
    RenglonDePedido.objects.filter(pedido=pe404).update(sku="TUB-HID-2")
    d.e.factura("BV-1340", "5800.00", dia(10, 20), pedido=pe404, situacion=LIGADA)


def _el_pe404(client, quien, d: Datos) -> str:
    html = _bandeja(client, quien, d.e.promotora).text
    href = re.search(r'href="([^"]*)"', _renglon(html, "PE-404"))[1]
    return elemento(_seguir(client, href).text, "[data-pedido-elegido]")


def test_el_administrador_abre_el_pedido_sin_sus_montos(client, d):
    """Sin rol en la obra ve, para dar soporte, el proveedor, las cantidades y las facturas con sus
    importes, pero no los precios del pedido, su total ni su falta (ADR 0002)."""
    _pe404_con_sku_y_una_ligada(d)

    elegido = _el_pe404(client, d.paula, d)

    assert texto(elemento(elegido, "[data-dato=folio]")) == "PE-404"
    assert texto(elemento(elegido, "[data-dato=obra]")) == "Torre Mirador"
    assert texto(elemento(elegido, "[data-dato=proveedor]")) == "Tubos y Conexiones del Bajío"
    assert texto(elemento(elegido, "[data-de-linea=sku]")) == "SKU TUB-HID-2"
    assert texto(elemento(elegido, "[data-de-linea=cantidad]")) == "100 tramo"
    (ligada,) = elementos(elegido, "[data-ligada]")
    assert texto(elemento(ligada, "[data-importe]")) == "$5,800.00"
    assert not elementos(elegido, "[data-de-linea=precio]")
    assert "145.00" not in elegido
    assert not elementos(elegido, "[data-cifras]")
    assert not elementos(elegido, "[data-dato=falta]")


def test_quien_liga_en_la_obra_ve_tambien_los_montos_del_pedido(client, d):
    """El control del anterior: con un rol que ve costos en la obra, el mismo pedido trae su
    total, su falta y el precio de la línea."""
    _pe404_con_sku_y_una_ligada(d)

    elegido = _el_pe404(client, d.hugo, d)

    assert elementos(elegido, "[data-cifras]")
    assert "$11,020.00" in texto(elemento(elegido, "[data-dato=falta]"))
    assert texto(elemento(elegido, "[data-de-linea=precio]")) == "$145.00"
    assert texto(elemento(elegido, "[data-de-linea=cantidad]")) == "100 tramo"


# Las consultas.


def _mas_pedidos(d: Datos, cuantos: int) -> None:
    """`cuantos` pedidos más de Tubos y Conexiones del Bajío en Residencial Encinos, cada uno con
    las cuatro candidatas de Tubos y una ligada."""
    for _ in range(cuantos):
        n = Pedido.objects.count() + 500
        pedido = _pedido(
            d.e,
            f"PE-{n}",
            d.e.encinos,
            dia(10, 1),
            ((TUBO, "40", "392.00"), (CODO, "80", "54.00")),
            proveedor=d.e.tubos,
        )
        d.e.factura(
            f"BV-{n}",
            "1879.20",
            dia(10, 2),
            pedido=pedido,
            situacion=LIGADA,
            conceptos=(_concepto("CODO PVC 4 X 90", "30", "pza", "54.00"),),
        )


def _consultas(client, quien, empresa, **parametros) -> tuple[int, str]:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(reverse("compras:facturas"), {"empresa": empresa.pk, **parametros})
    return len(consultas), respuesta.content.decode()


def test_la_pestana_en_un_numero_fijo_de_consultas(client, d):
    _mas_pedidos(d, 3)  # con los cinco: 8
    con_8, html = _consultas(client, d.renata, d.e.promotora)
    assert len(_pedidos(html)) == 8
    _mas_pedidos(d, 32)
    con_40, html = _consultas(client, d.renata, d.e.promotora)
    assert len(_pedidos(html)) == 40
    assert con_40 == con_8


def test_el_contador_en_un_numero_fijo_de_consultas(client, d):
    _mas_pedidos(d, 3)
    con_8, html = _consultas(client, d.renata, d.e.promotora, pestana="por_ligar")
    assert _cuenta(html) == 8
    _mas_pedidos(d, 32)
    con_40, html = _consultas(client, d.renata, d.e.promotora, pestana="por_ligar")
    assert _cuenta(html) == 40
    assert con_40 == con_8


def test_la_pestana_y_su_contador_leen_los_pedidos_una_vez(client, d, monkeypatch):
    """La lista y el contador de la pestaña son los mismos pedidos: su falta por facturar se
    calcula una vez por petición."""
    calculadas = []
    faltas_por_facturar = cuadre.faltas_por_facturar

    def contadas(pedidos):
        calculadas.append(len(pedidos))
        return faltas_por_facturar(pedidos)

    monkeypatch.setattr(cuadre, "faltas_por_facturar", contadas)

    _, html = _consultas(client, d.renata, d.e.promotora)

    assert len(calculadas) == 1
    assert _cuenta(html) == len(_pedidos(html)) == 5  # control: la lista y el contador salieron


# Sale con la regla de las candidatas (`facturas.candidatas`).


@pytest.mark.parametrize("quien", ["renata", "hugo", "paula"])
def test_sale_con_la_regla_de_las_candidatas(d, quien):
    """`pedidos_por_facturar` vuelve a escribir la regla de `facturas.candidatas` (bandeja no
    puede llamar a facturas, que la importa): sale el pedido con falta que tiene alguna, y solo
    él. Además de las comunes, una «no es de pedido», un egreso por su lado y una sustituida cuya
    sustituta el SAT canceló, que vuelve a ligarse."""
    d.e.factura("BV-1340", "116.00", dia(11, 13), situacion=NO_ES_DE_PEDIDO)
    d.e.factura("BV-1341", "232.00", dia(11, 14))
    d.e.factura("BV-1342", "232.00", dia(11, 15), sat=CANCELADA, sustituye=("BV-1341",))
    quien = getattr(d, quien)
    salieron = 0
    for empresa in (d.e.promotora, d.e.laguna):
        filas = {f.pedido.pk for f in bandeja.pedidos_por_facturar(quien, empresa)}
        for pedido in Pedido.objects.filter(
            empresa=empresa,
            estado__in=facturas.PEDIDOS_QUE_SE_LIGAN,
            obra__in=acceso.FACTURAS.obras_donde_abre(quien),
        ):
            de_la_pantalla = facturas.cuantas_candidatas(quien, pedido)
            falta = cuadre.como_queda(cuadre.de(pedido).falta_por_facturar) == cuadre.Queda.FALTA
            if falta and de_la_pantalla:
                filas.remove(pedido.pk)
                salieron += 1
            else:
                assert pedido.pk not in filas, pedido.folio
        assert filas == set()
    assert salieron  # control: la pestaña listó pedidos con sus candidatas
