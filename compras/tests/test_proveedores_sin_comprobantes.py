"""El aviso de la bandeja de facturas: los proveedores a los que la empresa elegida les emitió
pedidos en obras donde quien mira liga (todas, para el administrador) y que no reciben
comprobantes, con su motivo: les falta el RFC o la validación del administrador (ADR 0033).

Los datos son los del ticket #118: dos empresas, dos obras, seis proveedores y pedidos en cada
estado; Lucía liga en Torre Norte, Mateo en Casa Pino, Elena en las dos e Irene es la
administradora, sin rol en ninguna obra.
"""

import re
from dataclasses import dataclass
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas, proveedores
from compras.models import (
    ArticuloDeLaBolsa,
    EstadoDePedido,
    Pedido,
    Proveedor,
    RenglonDePedido,
)
from compras.tests.cfdis import EMISOR, RECEPTOR, factura_por
from cuentas.acciones import Accion
from obras.models import Obra
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

URL = "compras:facturas"
ENCABEZADO = "Proveedores con pedidos que no reciben comprobantes"
DE_BETA = "CAA010101AB1"
CEMENTOS = "CVA120303EF3"
ACEROS = "ANO130404GH4"
LADRILLERA = "ALB150606KL6"
SIN_RFC = "le falta el RFC."
SIN_VALIDAR = "le falta la validación del administrador."
PESTANAS = ("pedidos_por_facturar", "por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos")


@dataclass
class Escenario:
    irene: object
    lucia: object
    mateo: object
    elena: object
    alfa: object
    beta: object
    torre: Obra
    pino: Obra
    cementos: Proveedor
    aceros: Proveedor
    papeleria: Proveedor
    maderas: Proveedor
    ladrillera: Proveedor
    por_autorizar_de_maderas: Pedido


def _liga(irene, nombre: str, *obras: Obra):
    """Edita pedidos y ve costos en cada una de `obras`: liga ahí."""
    usuario = crear_usuario(nombre)
    for obra in obras:
        con_rol(irene, usuario, obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    return usuario


def _pedido(irene, obra, proveedor, empresa, estado, *, emitido: bool, precio="100.00") -> Pedido:
    """Un pedido de un artículo de la bolsa: una pieza a `precio` sin IVA, más 16 % de IVA. Con
    `emitido`, con folio y fecha de emisión; sin él, nunca le llegó al proveedor."""
    articulo = ArticuloDeLaBolsa.objects.create(
        obra=obra,
        numero=ArticuloDeLaBolsa.objects.filter(obra=obra).count() + 1,
        pedido_por=irene,
        descripcion="Andamio tubular",
        unidad="pieza",
        cantidad=D(1),
    )
    pedido = Pedido.objects.create(
        obra=obra,
        proveedor=proveedor,
        empresa=empresa,
        numero=Pedido.objects.filter(empresa=empresa).count() + 1 if emitido else None,
        estado=estado,
        emitido_en=timezone.now() if emitido else None,
        creado_por=irene,
    )
    RenglonDePedido.objects.create(
        pedido=pedido,
        articulo=articulo,
        descripcion=articulo.descripcion,
        unidad=articulo.unidad,
        cantidad=D(1),
        precio=D(precio),
    )
    return pedido


def _emitir(pedido: Pedido) -> None:
    """El pedido por autorizar se emite: le llega al proveedor."""
    Pedido.objects.filter(pk=pedido.pk).update(
        estado=EstadoDePedido.EMITIDO,
        numero=Pedido.objects.filter(empresa=pedido.empresa).count() + 1,
        emitido_en=timezone.now(),
    )


@pytest.fixture
def e(archivos_en_memoria) -> Escenario:
    irene = crear_administrador("irene")
    torre, pino = crear_obra("Torre Norte"), crear_obra("Casa Pino")
    alfa = empresas.dar_de_alta(irene, "Constructora Alfa", clave="ALF", rfc=RECEPTOR)
    beta = empresas.dar_de_alta(irene, "Inmobiliaria Beta", clave="BET", rfc=DE_BETA)
    alta = proveedores.dar_de_alta
    cementos = alta(irene, "Cementos del Valle", rfc=CEMENTOS)
    aceros = alta(irene, "Aceros del Norte", rfc=ACEROS)
    papeleria = alta(irene, "Papelería Centro")
    maderas = alta(irene, "Maderas del Sur")
    ladrillera = alta(irene, "Ladrillera del Bajío", rfc=LADRILLERA)
    alta(irene, "Pinturas del Poniente")  # sin RFC y sin ningún pedido
    proveedores.validar(irene, cementos)

    emitido, cerrado = EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO
    cancelado = EstadoDePedido.CANCELADO
    _pedido(irene, torre, cementos, alfa, emitido, emitido=True)
    _pedido(irene, torre, aceros, alfa, emitido, emitido=True, precio="8620.69")  # 10,000.00
    _pedido(irene, torre, papeleria, alfa, cancelado, emitido=True)
    por_autorizar = _pedido(
        irene, torre, maderas, alfa, EstadoDePedido.POR_AUTORIZAR, emitido=False
    )
    _pedido(irene, pino, maderas, alfa, EstadoDePedido.RECHAZADO, emitido=False)
    _pedido(irene, pino, ladrillera, alfa, emitido, emitido=True)
    _pedido(irene, torre, ladrillera, beta, cerrado, emitido=True)
    _pedido(irene, pino, aceros, beta, EstadoDePedido.POR_AUTORIZAR, emitido=False)

    # De Alfa, solo la factura A101 de Cementos del Valle, por ligar: 1,160.00.
    a101 = factura_por(101, "1000.00", "160.00").replace(
        f'Rfc="{EMISOR}"'.encode(), f'Rfc="{CEMENTOS}"'.encode()
    )
    (subida,) = facturas.subir(irene, [("A101.xml", a101)])
    assert subida.que_paso == facturas.QuePaso.NUEVA, subida

    return Escenario(
        irene=irene,
        lucia=_liga(irene, "lucia", torre),
        mateo=_liga(irene, "mateo", pino),
        elena=_liga(irene, "elena", torre, pino),
        alfa=alfa,
        beta=beta,
        torre=torre,
        pino=pino,
        cementos=cementos,
        aceros=aceros,
        papeleria=papeleria,
        maderas=maderas,
        ladrillera=ladrillera,
        por_autorizar_de_maderas=por_autorizar,
    )


def _bandeja(client, quien, empresa, pestana: str = "por_ligar") -> str:
    client.force_login(quien)
    respuesta = client.get(f"{reverse(URL)}?empresa={empresa.pk}&pestana={pestana}")
    assert respuesta.status_code == 200
    return respuesta.text


def _aviso(client, quien, empresa, pestana: str = "por_ligar") -> list[str]:
    """Los renglones del aviso, en su orden; [] si la bandeja no lo trae."""
    html = _bandeja(client, quien, empresa, pestana)
    if "data-sin-comprobantes" not in html:
        return []
    aviso = elemento(html, "[data-sin-comprobantes]")
    return [" ".join(_texto(r).split()) for r in elementos(aviso, "[data-sin-comprobantes-de]")]


def _texto(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", html))


LUCIA_EN_ALFA = [
    f"Aceros del Norte: {SIN_VALIDAR}",
    f"Papelería Centro: {SIN_RFC}",
]
TRES_DE_ALFA = [
    f"Aceros del Norte: {SIN_VALIDAR}",
    f"Ladrillera del Bajío: {SIN_VALIDAR}",
    f"Papelería Centro: {SIN_RFC}",
]


# La bandeja de una empresa avisa los proveedores de sus pedidos en las obras donde quien mira liga.


def test_lucia_en_alfa_ve_a_aceros_del_norte_y_a_papeleria_centro(client, e):
    assert _aviso(client, e.lucia, e.alfa) == LUCIA_EN_ALFA


def test_mateo_en_alfa_ve_solo_a_ladrillera_del_bajio(client, e):
    assert _aviso(client, e.mateo, e.alfa) == [f"Ladrillera del Bajío: {SIN_VALIDAR}"]


def test_elena_que_liga_en_las_dos_obras_ve_a_los_tres_por_nombre(client, e):
    assert _aviso(client, e.elena, e.alfa) == TRES_DE_ALFA


def test_la_administradora_sin_rol_en_ninguna_obra_ve_los_de_todas_las_obras(client, e):
    assert _aviso(client, e.irene, e.alfa) == TRES_DE_ALFA


# No nombra a los proveedores de obras donde quien mira no liga.


def test_no_nombra_proveedores_cuyos_pedidos_estan_solo_en_obras_donde_no_liga(client, e):
    lucia, mateo = _aviso(client, e.lucia, e.alfa), _aviso(client, e.mateo, e.alfa)
    assert not [r for r in lucia if r.startswith("Ladrillera del Bajío")]
    assert [r for r in mateo if r.startswith("Ladrillera del Bajío")]  # control
    for nombre in ("Aceros del Norte", "Papelería Centro"):
        assert not [r for r in mateo if r.startswith(nombre)]
        assert [r for r in lucia if r.startswith(nombre)]  # control


def test_editar_pedidos_sin_ver_costos_en_una_obra_no_trae_sus_proveedores(client, e):
    con_rol(e.irene, e.mateo, e.torre, Accion.EDITAR_PEDIDOS)  # otro rol, sin costos

    assert _aviso(client, e.mateo, e.alfa) == [f"Ladrillera del Bajío: {SIN_VALIDAR}"]


def test_un_proveedor_con_pedidos_en_las_dos_obras_sale_para_quien_liga_en_cualquiera(client, e):
    _pedido(e.irene, e.pino, e.aceros, e.alfa, EstadoDePedido.EMITIDO, emitido=True)

    assert _aviso(client, e.lucia, e.alfa) == LUCIA_EN_ALFA
    assert _aviso(client, e.mateo, e.alfa) == [
        f"Aceros del Norte: {SIN_VALIDAR}",
        f"Ladrillera del Bajío: {SIN_VALIDAR}",
    ]


# Solo cuentan los pedidos emitidos, cerrados o cancelados después de emitirse.


def test_el_pedido_cancelado_despues_de_emitirse_cuenta(client, e):
    assert f"Papelería Centro: {SIN_RFC}" in _aviso(client, e.lucia, e.alfa)


def test_el_por_autorizar_y_el_rechazado_no_cuentan_hasta_que_se_emite(client, e):
    for quien in (e.lucia, e.mateo):
        assert not [r for r in _aviso(client, quien, e.alfa) if r.startswith("Maderas del Sur")]

    _emitir(e.por_autorizar_de_maderas)

    assert _aviso(client, e.lucia, e.alfa) == [
        f"Aceros del Norte: {SIN_VALIDAR}",
        f"Maderas del Sur: {SIN_RFC}",
        f"Papelería Centro: {SIN_RFC}",
    ]
    assert not [r for r in _aviso(client, e.mateo, e.alfa) if r.startswith("Maderas del Sur")]


def test_el_cancelado_sin_emitirse_no_cuenta(client, e):
    Pedido.objects.filter(pk=e.por_autorizar_de_maderas.pk).update(estado=EstadoDePedido.CANCELADO)

    aviso = _aviso(client, e.lucia, e.alfa)
    assert not [r for r in aviso if r.startswith("Maderas del Sur")]
    assert f"Papelería Centro: {SIN_RFC}" in aviso  # control: cancelado después de emitirse


def test_en_beta_lucia_ve_solo_a_la_del_pedido_cerrado(client, e):
    assert _aviso(client, e.lucia, e.beta) == [f"Ladrillera del Bajío: {SIN_VALIDAR}"]


def test_un_proveedor_sin_pedidos_no_sale_en_ninguna_bandeja(client, e):
    for empresa in (e.alfa, e.beta):
        assert not [
            r for r in _aviso(client, e.irene, empresa) if r.startswith("Pinturas del Poniente")
        ]
    assert f"Papelería Centro: {SIN_RFC}" in _aviso(client, e.irene, e.alfa)  # control


# El aviso es de la empresa elegida.


def test_aceros_del_norte_sale_en_la_de_alfa_y_no_en_la_de_beta(client, e):
    assert f"Aceros del Norte: {SIN_VALIDAR}" in _aviso(client, e.lucia, e.alfa)
    assert not [r for r in _aviso(client, e.lucia, e.beta) if r.startswith("Aceros del Norte")]


def test_sin_proveedores_asi_la_bandeja_no_trae_el_aviso_ni_su_encabezado(client, e):
    html = _bandeja(client, e.mateo, e.beta)
    assert "data-sin-comprobantes" not in html
    assert ENCABEZADO not in html
    assert ENCABEZADO in _bandeja(client, e.mateo, e.alfa)  # control


def test_en_beta_la_administradora_ve_solo_a_la_ladrillera(client, e):
    assert _aviso(client, e.irene, e.beta) == [f"Ladrillera del Bajío: {SIN_VALIDAR}"]


# El motivo cambia al capturar el RFC y el proveedor sale al validarlo.


def _capturar_el_rfc(client, quien, proveedor, rfc: str) -> None:
    """Desde la ficha del proveedor, como compras lo hace hoy."""
    client.force_login(quien)
    respuesta = client.post(
        reverse("compras:proveedor", args=[proveedor.pk]),
        {"nombre": proveedor.nombre, "correo": "", "rfc": rfc},
    )
    assert respuesta.status_code == 302, respuesta.text
    proveedor.refresh_from_db()
    assert proveedor.rfc == rfc


def test_al_capturarle_el_rfc_le_falta_la_validacion(client, e):
    _capturar_el_rfc(client, e.lucia, e.papeleria, "PCE140505IJ5")

    assert _aviso(client, e.lucia, e.alfa) == [
        f"Aceros del Norte: {SIN_VALIDAR}",
        f"Papelería Centro: {SIN_VALIDAR}",
    ]


def test_al_validarlo_sale_del_aviso(client, e):
    proveedores.validar(e.irene, e.aceros)

    assert _aviso(client, e.lucia, e.alfa) == [f"Papelería Centro: {SIN_RFC}"]


def test_con_todos_validados_no_sale_el_aviso(client, e):
    _capturar_el_rfc(client, e.lucia, e.papeleria, "PCE140505IJ5")
    proveedores.validar(e.irene, e.aceros)
    assert ENCABEZADO in _bandeja(client, e.lucia, e.alfa)  # control: falta uno, y sale
    proveedores.validar(e.irene, e.papeleria)

    html = _bandeja(client, e.lucia, e.alfa)
    assert "data-sin-comprobantes" not in html
    assert ENCABEZADO not in html
    # La misma bandeja sigue mostrando su factura (control).
    assert "A101" in elemento(html, "[data-detalle]")


def test_el_proveedor_validado_no_sale_aunque_tenga_su_pedido_en_la_obra(client, e):
    aviso = _aviso(client, e.lucia, e.alfa)
    assert not [r for r in aviso if r.startswith("Cementos del Valle")]
    assert f"Aceros del Norte: {SIN_VALIDAR}" in aviso  # control


# Sale en las cinco pestañas, aunque no haya comprobantes, sin RFC ni importes.


def test_en_beta_sin_comprobantes_sale_en_las_cinco_pestanas(client, e):
    html = _bandeja(client, e.lucia, e.beta)
    assert "Nada aquí." in elemento(html, "[data-vacio]")
    html = _bandeja(client, e.lucia, e.beta, "egresos_y_pagos")
    assert "No hay egresos ni complementos de pago de esta empresa." in elemento(
        html, "[data-vacio]"
    )
    for pestana in PESTANAS:
        assert _aviso(client, e.lucia, e.beta, pestana) == [
            f"Ladrillera del Bajío: {SIN_VALIDAR}"
        ], pestana


def test_sale_ademas_de_la_lista_y_el_detalle(client, e):
    html = _bandeja(client, e.lucia, e.alfa)
    assert len(elementos(elemento(html, "[data-lista]"), "[data-factura]")) == 1
    assert "A101" in elemento(html, "[data-detalle]")
    assert _aviso(client, e.lucia, e.alfa) == LUCIA_EN_ALFA


def test_en_alfa_sale_el_mismo_aviso_en_las_cinco_pestanas(client, e):
    for pestana in PESTANAS:
        assert _aviso(client, e.lucia, e.alfa, pestana) == LUCIA_EN_ALFA, pestana


def test_no_muestra_rfc_ni_importes(client, e):
    aviso = elemento(_bandeja(client, e.elena, e.alfa), "[data-sin-comprobantes]")
    for dato in (ACEROS, LADRILLERA, "10,000.00", "10000"):
        assert dato not in aviso
    assert "Aceros del Norte" in aviso  # control
    assert "Ladrillera del Bajío" in aviso


# No sigue el filtro de proveedor (ticket #122): es de los que no reciben comprobantes, que el
# selector nunca lista.


def test_con_un_proveedor_elegido_sale_el_mismo_aviso(client, e):
    client.force_login(e.lucia)
    url = reverse(URL)
    filtrada = client.get(url, {"empresa": e.alfa.pk, "proveedor": e.cementos.pk}).text

    opciones = elementos(elemento(filtrada, "[data-filtro-de-proveedor]"), "[data-opcion]")
    (elegido,) = [o for o in opciones if " selected" in o.split(">")[0]]
    assert " ".join(_texto(elegido).split()) == "Cementos del Valle · 1 por ligar"
    renglones = elementos(
        elemento(filtrada, "[data-sin-comprobantes]"), "[data-sin-comprobantes-de]"
    )
    assert [" ".join(_texto(r).split()) for r in renglones] == LUCIA_EN_ALFA
    assert _aviso(client, e.lucia, e.alfa) == LUCIA_EN_ALFA  # con «Todos»
