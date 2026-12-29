"""Bandeja de pendientes: a cada quien lo que espera su acción, en las obras donde puede hacerla.

En el sintético, 3 bultos de cemento a 195 sin IVA son 585 + 93.60 de IVA = 678.60; con el umbral
de la obra en 100, el pedido queda por autorizar.
"""

import datetime
import re
from collections import Counter
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

import archivos
from almacen import ajustes, almacenes, conteos, libro, traspasos, unidades
from almacen.models import MotivoDeAjuste
from almacen.unidades import Cantidad
from avance import saldo_inicial
from avance.tests.utiles import el_maistro
from compras import (
    bolsa,
    cotizaciones,
    empresas,
    facturas,
    pagos,
    pedidos,
    por_pagar,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import Comprobante, EstadoDePedido, Pedido, Proveedor, SituacionDeLaFactura
from compras.tests import test_ajuste_de_iva as ajuste_de_iva
from compras.tests.cfdis import EMISOR, RECEPTOR, egreso_por, factura_por
from compras.tests.utiles import arboleda, pedido_de_cemento_en_kilos
from config import pendientes
from config.pendientes import Firma
from config.tests import utiles
from config.tests.utiles import HOY
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
)
from presupuesto.models import Insumo
from subcontratos import contratos as subcontratos
from subcontratos import estimaciones as estimaciones_de_subcontrato
from subcontratos import pagos as pagos_de_contratos
from subcontratos.tests.utiles import iva_por_cambio, pago_del_anticipo_de_antes_del_alta
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 1"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def g(admin):
    return arboleda()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


def _que(usuario) -> list[tuple[str, str]]:
    return [(p.que, p.folio) for p in pendientes.de(usuario)]


def _uno(usuario, que):
    (pendiente,) = [p for p in pendientes.de(usuario) if p.que == que]
    return pendiente


# Pedidos por autorizar.


def test_el_pedido_por_autorizar_le_espera_a_direccion_con_su_importe(g, robledo):
    utiles.por_autorizar(g)
    pedido = utiles.pedido(g, robledo)

    pendiente = _uno(g.direccion, "Pedido por autorizar")

    assert pendiente.obra == g.obra
    assert pendiente.folio == ""  # sin folio hasta que se emite
    assert pendiente.titulo == "Cemex"
    assert (pendiente.cifra, pendiente.unidad) == ("$678.60", "")
    assert pendiente.url == reverse("compras:pedido", args=[pedido.pk])
    assert pendiente.accion == "Autorizar"
    assert pendiente.firmas == (
        Firma("Capturó", "compras", pedido.creado_en, False),
        Firma("Autoriza", "Tú", None, True),
    )
    assert pendiente.desde == pedido.creado_en
    assert not any(q == "Pedido por autorizar" for q, _ in _que(g.compras))
    assert not any(q == "Pedido por autorizar" for q, _ in _que(g.residente))


def test_quien_autoriza_pedidos_no_ve_por_autorizar_el_que_creo_y_direccion_si(g, robledo, admin):
    utiles.por_autorizar(g)
    autoriza = con_rol(admin, crear_usuario("autoriza"), g.obra, "pedidos.autorizar")
    asignar(autoriza, "compras", g.obra)
    asignar(g.direccion, "compras", g.obra)
    suyo = utiles.pedido(g, robledo, quien=autoriza)
    de_direccion = utiles.pedido(g, robledo, quien=g.direccion)

    def url(pedido):
        return reverse("compras:pedido", args=[pedido.pk])

    assert [p.url for p in pendientes.de(autoriza) if p.que == "Pedido por autorizar"] == [
        url(de_direccion)
    ]
    assert sorted(
        p.url for p in pendientes.de(g.direccion) if p.que == "Pedido por autorizar"
    ) == sorted([url(suyo), url(de_direccion)])
    assert pendientes.contar(autoriza) == len(pendientes.de(autoriza))


def test_quien_autoriza_sin_ver_costos_ve_cuantos_insumos_y_no_el_importe(g, robledo, admin):
    utiles.por_autorizar(g)
    autoriza = con_rol(admin, crear_usuario("autoriza"), g.obra, "pedidos.autorizar")
    utiles.requisitar(g)  # otra requisición del mismo cemento: el pedido lleva las dos
    pedido = utiles.pedido(g, robledo)
    assert pedido.renglones.count() == 2  # control: 2 renglones de 1 insumo del pedido

    pendiente = _uno(autoriza, "Pedido por autorizar")

    assert (pendiente.cifra, pendiente.unidad) == ("1", "insumo")
    assert "$" not in pendiente.cifra


def test_direccion_de_otra_obra_no_ve_los_pedidos_de_esta(g, robledo):
    utiles.por_autorizar(g)
    utiles.pedido(g, robledo)
    alameda = crear_obra("Alameda")
    de_alameda = crear_usuario("direccion-alameda")
    asignar(de_alameda, "direccion", alameda)

    assert pendientes.de(de_alameda) == []
    assert pendientes.contar(de_alameda) == 0


# Pedidos por recibir.


def test_el_pedido_emitido_le_espera_al_almacenista_con_lo_recibido_en_el_medidor(
    g, robledo, almacenista, archivos_en_memoria
):
    pedido = utiles.pedido(g, robledo)
    assert pedido.estado == EstadoDePedido.EMITIDO

    pendiente = _uno(almacenista, "Pedido por recibir")
    assert pendiente.folio == "CA-1"
    assert (pendiente.cifra, pendiente.unidad) == ("3", "bulto por recibir")
    assert (pendiente.hecho, pendiente.total) == (D(0), D(3))
    assert pendiente.medida == "Recibido 0 de 3 bulto · falta 3"
    assert pendiente.url == reverse("compras:recibir", args=[pedido.pk])
    assert pendiente.accion == "Recibir entrega"
    assert pendiente.firmas == (
        Firma("Emitió", "compras", pedido.emitido_en, False),
        Firma("Recibe", "Tú", None, True),
    )

    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("1")}, ficha_de_la_foto=subida.ficha
    )

    pendiente = _uno(almacenista, "Pedido por recibir")
    assert (pendiente.cifra, pendiente.hecho, pendiente.total) == ("2", D(1), D(3))
    assert pendiente.medida == "Recibido 1 de 3 bulto · falta 2"
    assert not any(q == "Pedido por recibir" for q, _ in _que(g.compras))


def test_el_pedido_autorizado_lleva_la_firma_de_quien_lo_autorizo(g, robledo, almacenista):
    utiles.por_autorizar(g)
    pedido = utiles.pedido(g, robledo)
    pedidos.autorizar(g.direccion, pedido)

    pendiente = _uno(almacenista, "Pedido por recibir")

    assert [(f.papel, f.quien, f.falta) for f in pendiente.firmas] == [
        ("Capturó", "compras", False),
        ("Autorizó", "direccion", False),
        ("Recibe", "Tú", True),
    ]
    assert not any(q == "Pedido por autorizar" for q, _ in _que(g.direccion))


# Traspasos.


def test_el_traspaso_en_transito_le_espera_al_almacenista_del_destino(g, almacenista):
    alameda = crear_obra("Alameda")
    de_alameda = crear_usuario("almacenista-alameda")
    asignar(de_alameda, "almacenista", alameda)
    cemento = g.insumo("MAT-CEM")
    libro.registrar_entrada(
        cemento, Cantidad(D("5")), costo_unitario=D("190"), origen=g.obra, quien=almacenista
    )
    traspaso = traspasos.enviar(
        almacenista, g.obra, alameda, [traspasos.PorEnviar(cemento, D("2"))]
    )

    pendiente = _uno(de_alameda, "Traspaso por recibir")
    assert pendiente.obra == alameda
    assert pendiente.titulo == f"De {g.obra}"
    assert (pendiente.cifra, pendiente.unidad) == ("2", "bulto")
    assert pendiente.url == reverse("almacen:recibir_traspaso", args=[traspaso.pk])
    assert pendiente.firmas[0] == Firma("Envió", "almacenista", traspaso.enviado_en, False)
    assert not any(q == "Traspaso por recibir" for q, _ in _que(almacenista))

    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(de_alameda, traspaso, {renglon: D("2")})

    assert pendientes.de(de_alameda) == []


# Ajustes y conteos físicos.


def test_el_ajuste_por_autorizar_le_espera_a_quien_autoriza_y_no_a_quien_lo_pidio(
    g, almacenista, admin
):
    cemento = utiles.con_existencia(g, almacenista)
    autoriza = con_rol(admin, crear_usuario("autoriza"), g.obra, "ajustes.autorizar")
    asignar(autoriza, "almacenista", g.obra)
    del_almacenista = ajustes.solicitar(
        almacenista, cemento, D("2"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )

    pendiente = _uno(g.direccion, "Ajuste por autorizar")
    assert pendiente.folio == ""  # los ajustes no tienen folio
    assert pendiente.detalle == "En menos · Merma"
    assert (pendiente.cifra, pendiente.unidad) == ("2", "bulto")
    assert pendiente.url.endswith(f"#ajuste-{del_almacenista.pk}")
    assert pendiente.firmas[-1] == Firma("Autoriza", "Tú", None, True)
    assert _uno(autoriza, "Ajuste por autorizar").url.endswith(f"#ajuste-{del_almacenista.pk}")
    assert not any(q == "Ajuste por autorizar" for q, _ in _que(almacenista))

    ajustes.rechazar(g.direccion, del_almacenista, "Se recontó")
    suyo = ajustes.solicitar(autoriza, cemento, D("1"), en_mas=True, motivo=MotivoDeAjuste.ROBO)

    assert not any(q == "Ajuste por autorizar" for q, _ in _que(autoriza))
    assert _uno(g.direccion, "Ajuste por autorizar").url.endswith(f"#ajuste-{suyo.pk}")


def test_direccion_ve_por_autorizar_el_ajuste_que_ella_misma_solicito(g, almacenista):
    cemento = utiles.con_existencia(g, almacenista)
    asignar(g.direccion, "almacenista", g.obra)
    suyo = ajustes.solicitar(g.direccion, cemento, D("1"), en_mas=True, motivo=MotivoDeAjuste.ROBO)

    assert _uno(g.direccion, "Ajuste por autorizar").url.endswith(f"#ajuste-{suyo.pk}")


def test_el_conteo_en_captura_le_espera_a_quien_lo_abrio_y_enviado_a_quien_autoriza(g, almacenista):
    cemento = utiles.con_existencia(g, almacenista)
    otro = crear_usuario("otro-almacenista")
    asignar(otro, "almacenista", g.obra)  # también capturaría un conteo, pero no abrió este
    conteo = conteos.crear(almacenista, g.obra, todos=True)

    pendiente = _uno(almacenista, "Conteo en captura")
    assert (pendiente.cifra, pendiente.hecho, pendiente.total) == ("1", D(0), D(1))
    assert pendiente.url == reverse("almacen:conteo", args=[conteo.pk])
    assert pendiente.accion == "Seguir capturando"
    assert pendientes.de(otro) == []

    (renglon,) = conteo.renglones.all()
    conteos.contar(renglon.conteo.creado_por, renglon, D("9"))
    conteos.terminar(almacenista, conteo)

    assert not any(q.startswith("Conteo") for q, _ in _que(almacenista))
    pendiente = _uno(g.direccion, "Conteo por autorizar")
    assert (pendiente.cifra, pendiente.unidad) == ("1", "diferencia")
    assert pendiente.firmas[0].papel == "Envió"
    # Los ajustes del conteo se autorizan con él: no van sueltos.
    assert not any(q == "Ajuste por autorizar" for q, _ in _que(g.direccion))
    assert cemento.pk  # el insumo contado


def test_nadie_autoriza_el_conteo_que_envio_salvo_direccion(g, almacenista, admin):
    utiles.con_existencia(g, almacenista)
    autoriza = con_rol(admin, crear_usuario("autoriza"), g.obra, "ajustes.autorizar")
    asignar(autoriza, "almacenista", g.obra)
    conteo = utiles.conteo_enviado(autoriza, g.obra)

    assert not any(q == "Conteo por autorizar" for q, _ in _que(autoriza))
    assert _uno(g.direccion, "Conteo por autorizar").url == reverse(
        "almacen:conteo", args=[conteo.pk]
    )


def test_direccion_ve_por_autorizar_el_conteo_que_ella_misma_envio(g, almacenista):
    utiles.con_existencia(g, almacenista)
    asignar(g.direccion, "almacenista", g.obra)
    conteo = utiles.conteo_enviado(g.direccion, g.obra)

    assert _uno(g.direccion, "Conteo por autorizar").url == reverse(
        "almacen:conteo", args=[conteo.pk]
    )


def test_cada_quien_ve_en_captura_solo_el_conteo_de_la_familia_que_edita(admin):
    """La pareja abre las dos clases: `solicita` solicita ajustes y solo ve el almacén; `edita`
    edita el almacén y solo ve los ajustes. Cada uno abre un conteo de cada clase, en obras
    distintas (hay un solo conteo abierto por obra), y el otro es el control."""
    solicita = con_rol(admin, crear_usuario("solicita"), None, "ajustes.solicitar", "almacen.ver")
    edita = con_rol(admin, crear_usuario("edita"), None, "almacen.editar", "ajustes.ver")
    abiertos = {}
    for usuario in (solicita, edita):
        fisico = conteos.crear(usuario, crear_obra(f"Físico de {usuario.username}"))
        inicial = conteos.crear_inventario_inicial(
            usuario, crear_obra(f"Inicial de {usuario.username}")
        )
        abiertos[usuario] = {"Conteo en captura": fisico, "Inventario inicial en captura": inicial}

    def en_captura(usuario):
        return [(p.que, p.url) for p in pendientes.de(usuario) if p.que.endswith("en captura")]

    def de(usuario, que):
        return (que, reverse("almacen:conteo", args=[abiertos[usuario][que].pk]))

    assert en_captura(solicita) == [de(solicita, "Conteo en captura")]
    assert en_captura(edita) == [de(edita, "Inventario inicial en captura")]


# Lo por pedir y el borrador.


def test_lo_por_pedir_de_la_obra_es_un_solo_pendiente_para_compras(g):
    utiles.requisitar(g)
    utiles.requisitar(g, "1")
    bolsa.pedir(g.residente, g.obra, "Casco de seguridad", "pieza", D("4"))

    (pendiente,) = [p for p in pendientes.de(g.compras) if p.que == "Renglones por pedir"]

    assert (pendiente.cifra, pendiente.unidad) == ("3", "renglones")
    assert pendiente.titulo == "R-1, R-2 y Bolsa"
    assert pendiente.detalle == "2 de requisición · 1 de la bolsa de la obra"
    assert pendiente.url == reverse("compras:cotizaciones", args=[g.obra.pk])
    assert pendiente.firmas == (
        Firma("Solicitó", "residente", pendiente.desde, False),
        Firma("Pide", "Tú", None, True),
    )
    assert not any(q == "Renglones por pedir" for q, _ in _que(g.residente))
    assert not any(q == "Renglones por pedir" for q, _ in _que(g.direccion))


def test_lo_ya_pedido_sale_de_lo_por_pedir(g, robledo):
    utiles.pedido(g, robledo)

    assert not any(q == "Renglones por pedir" for q, _ in _que(g.compras))


def test_el_borrador_propio_le_espera_a_quien_lo_captura(g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    requisicion = requisiciones.crear(g.residente, g.obra)

    pendiente = _uno(g.residente, "Borrador sin enviar")
    assert pendiente.folio == "Borrador"
    assert (pendiente.cifra, pendiente.unidad) == ("0", "renglones")
    assert pendiente.url == reverse("compras:requisicion", args=[requisicion.pk])
    assert pendiente.accion == "Seguir capturando"
    assert pendientes.de(otro) == []

    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="P")
    assert _uno(g.residente, "Borrador sin enviar").cifra == "1"

    requisiciones.enviar(g.residente, requisicion)
    assert pendientes.de(g.residente) == []


# Pagos.


def test_lo_por_pagar_de_la_obra_le_espera_a_contabilidad_con_el_saldo(g, robledo, contabilidad):
    pedido = utiles.pedido(g, robledo)

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.unidad) == ("$678.60", "")
    assert pendiente.titulo == "Cemex"
    assert pendiente.url == f"{reverse('pagos:lo_por_pagar')}?obra={g.obra.pk}"
    assert not any(q == "Lo por pagar" for q, _ in _que(g.compras))

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("600"), referencia="SPEI 1")
    assert _uno(contabilidad, "Lo por pagar").cifra == "$78.60"

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("78.60"), referencia="SPEI 2")
    assert pendientes.de(contabilidad) == []


def test_quien_registra_pagos_sin_ver_costos_no_tiene_lo_por_pagar(g, robledo, admin, contabilidad):
    """Pagos exige ver costos (spec #35, #46): sin ellos, quien registra pagos en la obra ya no
    tiene el pendiente; antes lo tenía con el número de documentos."""
    paga = con_rol(admin, crear_usuario("paga"), g.obra, "pagos.registrar")
    utiles.pedido(g, robledo)

    assert "Lo por pagar" not in {p.que for p in pendientes.de(paga)}
    assert pendientes.contar(paga) == len(pendientes.de(paga))
    # Control: contabilidad sí lo tiene, en la misma obra.
    assert _uno(contabilidad, "Lo por pagar").obra == g.obra


def test_el_pendiente_de_lo_por_pagar_lleva_a_pagos_con_la_obra_elegida(
    client, g, robledo, contabilidad
):
    utiles.pedido(g, robledo)
    client.force_login(contabilidad)

    pagos_de_la_obra = client.get(_uno(contabilidad, "Lo por pagar").url)

    assert pagos_de_la_obra.status_code == 200
    filtro = elemento(pagos_de_la_obra.text, "[data-filtro-de-obra]")
    elegida = elemento(filtro, f"[data-opcion={g.obra.pk}]")
    assert "selected" in elegida
    assert g.obra.nombre in elegida
    # Control: la opción «Todas» no va elegida.
    todas = elementos(filtro, "[data-opcion]")[0]
    assert "Todas" in todas
    assert "selected" not in todas


def test_lo_por_pagar_no_cuenta_el_pedido_por_autorizar_y_lo_cuenta_al_autorizarlo(
    g, robledo, contabilidad, admin
):
    """El pedido por autorizar es vigente pero no tiene folio: `por_pagar.con_saldo` lo deja fuera
    solo por eso. Sin ese filtro, contabilidad vería $1,809.60 y 2 pedidos desde antes de
    autorizarlo."""
    utiles.por_autorizar(g)
    por_autorizar = utiles.pedido(g, robledo, bultos="5")  # 975.00 + 156.00 de IVA = 1,131.00
    g.obra.umbral_de_autorizacion = D("50000")
    g.obra.save()
    utiles.pedido(g, robledo)  # emitido: 678.60
    assert por_autorizar.numero is None

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert pendiente.cifra == "$678.60"
    assert pendiente.detalle == "1 pedido con saldo por pagar"

    pedidos.autorizar(g.direccion, por_autorizar)

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert pendiente.cifra == "$1,809.60"
    assert pendiente.detalle == "2 pedidos con saldo por pagar"


def test_el_saldo_por_pagar_se_redondea_como_el_del_pedido(g, robledo, contabilidad):
    """0.125 sin IVA es 0.13 (HALF_UP; con half-even serían 0.12) y su IVA, 0.02: 0.15."""
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("1"))
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Seguridad del Norte")
    pedido = pedidos.crear(
        g.compras, g.obra, proveedor, robledo, [pedidos.Renglon(casco, D("1"), D("0.125"))]
    )
    assert pagos.saldo_por_pagar(pedido) == D("0.15")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("0.14"), referencia="SPEI 1")

    assert _uno(contabilidad, "Lo por pagar").cifra == "$0.01"

    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("0.01"), referencia="SPEI 2")
    assert pendientes.de(contabilidad) == []


# Lo por pagar cuenta el ajuste de IVA (spec #681): el saldo es el total con el ajuste que vale hoy
# menos lo pagado, como `pagos.saldo_por_pagar`. El caso base, el de `test_ajuste_de_iva`: el pedido
# a Cemex con cemento (4 bultos en Muros E1 y 6 en Muros E2, a 195, al 16 %) y arena (0.8 m3 en
# Muros E1, a 380, al 0 %): importes 2,254.00, IVA calculado 312.00.


def _con_ajuste_de_iva(g, robledo, ajuste, *, requisitado=None, tasas=None):
    """El pedido del caso base con `ajuste` de IVA, emitido: `requisitado` va a
    `test_ajuste_de_iva._caso_base` y `tasas` a su `_pedir`."""
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    ajuste_de_iva._caso_base(g, cemex, **(requisitado or {}))
    pedido = ajuste_de_iva._pedir(g, cemex, robledo, ajuste, **(tasas or {}))
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


@pytest.mark.parametrize(
    ("ajuste", "pagado", "saldo", "cifra"),
    [
        ("12.50", None, D("2578.50"), "$2,578.50"),  # sin el ajuste, $2,566.00
        ("12.50", "2566.00", D("12.50"), "$12.50"),  # sin el ajuste, ya no saldría
        ("-0.40", "2565.60", D("0.00"), None),  # sin el ajuste, quedarían $0.40
    ],
)
def test_lo_por_pagar_es_el_total_con_el_ajuste_de_iva_menos_lo_pagado(
    g, robledo, contabilidad, ajuste, pagado, saldo, cifra
):
    pedido = _con_ajuste_de_iva(g, robledo, ajuste)
    if pagado:
        pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D(pagado), referencia="SPEI 1")

    assert pagos.saldo_por_pagar(pedido) == saldo
    if cifra is None:
        assert pendientes.de(contabilidad) == []
    else:
        assert _uno(contabilidad, "Lo por pagar").cifra == cifra


def _cerrar_con_faltante(g, pedido, almacenista, archivos_en_memoria, llegan):
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(almacenista, pedido, llegan, ficha_de_la_foto=subida.ficha)
    recepciones.cerrar_con_faltante(g.compras, pedido)


def test_lo_por_pagar_lleva_el_ajuste_de_iva_que_le_toca_a_lo_que_sigue_pedido(
    g, robledo, contabilidad, almacenista, archivos_en_memoria
):
    pedido = _con_ajuste_de_iva(g, robledo, "12.50")
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1000.00"), referencia="SPEI 1")
    llegan = {
        r: r.cantidad
        for r in pedido.renglones.all()
        if r.renglon_de_requisicion.partida != g.muros(2)
    }

    _cerrar_con_faltante(g, pedido, almacenista, archivos_en_memoria, llegan)

    # 1,213.80 (el ajuste baja a 12.50 × 124.80 ÷ 312.00 = 5.00) menos 1,000.00. Con el ajuste
    # completo saldrían $221.30; sin ajuste, $208.80.
    assert pagos.saldo_por_pagar(pedido) == D("213.80")
    assert _uno(contabilidad, "Lo por pagar").cifra == "$213.80"


@pytest.mark.parametrize(
    ("ajuste", "saldo", "cifra"),
    [
        # 0.25 × 31.20 ÷ 312.00 = 0.025: la mitad hacia arriba, también en los negativos.
        ("0.25", D("226.23"), "$226.23"),
        ("-0.25", D("226.17"), "$226.17"),
        # 0.21 × 31.20 ÷ 312.00 = 0.021: bajo la mitad, 0.02 (siempre hacia arriba, 0.03).
        ("0.21", D("226.22"), "$226.22"),
    ],
)
def test_lo_por_pagar_redondea_el_ajuste_de_iva_como_el_pedido(
    g, robledo, contabilidad, almacenista, archivos_en_memoria, ajuste, saldo, cifra
):
    requisitado = {"e1": "1", "e2": "9", "arena": False}
    pedido = _con_ajuste_de_iva(g, robledo, ajuste, requisitado=requisitado)
    e1 = next(r for r in pedido.renglones.all() if r.renglon_de_requisicion.partida == g.muros(1))

    _cerrar_con_faltante(g, pedido, almacenista, archivos_en_memoria, {e1: D("1")})

    assert pagos.saldo_por_pagar(pedido) == saldo
    assert _uno(contabilidad, "Lo por pagar").cifra == cifra


def test_un_pedido_sin_iva_queda_por_pagar_sin_ajuste(g, robledo, contabilidad):
    # Sin IVA calculado al crearlo no hay proporción que medir: el ajuste es cero.
    _con_ajuste_de_iva(g, robledo, None, tasas={"cemento": 0, "arena": 0})

    assert _uno(contabilidad, "Lo por pagar").cifra == "$2,254.00"


def _contrato_con_anticipo(g):
    """El destajo de `utiles.contrato_por_autorizar` con IVA de 16 % y anticipo de 30 000."""
    return utiles.contrato_por_autorizar(
        g, utiles.control_de_obra(g), iva=D("16"), anticipo=D("30000")
    )


def test_el_anticipo_de_un_contrato_autorizado_queda_por_pagar_con_iva(g, contabilidad):
    elegido = _contrato_con_anticipo(g)
    assert "Lo por pagar" not in {p.que for p in pendientes.de(contabilidad)}

    subcontratos.autorizar(g.direccion, elegido)

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.titulo) == ("$34,800.00", "Block y Acabados del Norte")
    assert pendiente.detalle == "1 anticipo con saldo por pagar"
    assert pendiente.url == f"{reverse('pagos:lo_por_pagar')}?obra={g.obra.pk}"
    assert pendientes.contar(contabilidad) == len(pendientes.de(contabilidad))

    pagos_de_contratos.registrar(
        contabilidad, elegido, fecha=HOY, monto=D("34800"), referencia="SPEI 1"
    )
    assert pendientes.de(contabilidad) == []


# Lo ya pagado del anticipo conserva el IVA con que se pagó (spec #846, ADR 0028).


def _anticipo_pagado_antes_del_cambio_a_16(g, contabilidad, pagado, **datos):
    """Un destajo autorizado con IVA de 8 %, retención de 5 % y anticipo de 100 000, del que se
    pagan `pagado` antes de que un cambio autorizado pase el IVA a 16 %."""
    control = utiles.control_de_obra(g)
    elegido = utiles.contrato_por_autorizar(
        g, control, iva=D("8"), retencion=D("5"), anticipo=D("100000"), **datos
    )
    subcontratos.autorizar(g.direccion, elegido)
    pagos_de_contratos.registrar(
        contabilidad, elegido, fecha=HOY, monto=D(pagado), referencia=f"SPEI {pagado}"
    )
    return iva_por_cambio(elegido, control, g.direccion, "16")


def test_lo_por_pagar_cuenta_lo_que_falta_del_anticipo_con_el_iva_de_hoy(g, contabilidad):
    _anticipo_pagado_antes_del_cambio_a_16(g, contabilidad, "54000")

    pendiente = _uno(contabilidad, "Lo por pagar")
    # No $62,000.00: lo pagado no se vuelve a medir con 16 %.
    assert (pendiente.cifra, pendiente.detalle) == ("$58,000.00", "1 anticipo con saldo por pagar")


def test_lo_por_pagar_no_cuenta_el_anticipo_pagado_completo_aunque_suba_el_iva(g, contabilidad):
    _anticipo_pagado_antes_del_cambio_a_16(g, contabilidad, "108000")

    assert "Lo por pagar" not in {p.que for p in pendientes.de(contabilidad)}

    # Control: el de la mitad pagada, en la misma obra, sí sale.
    _anticipo_pagado_antes_del_cambio_a_16(
        g, contabilidad, "54000", posicion="Cimentación", edificios=(1,)
    )
    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.detalle) == ("$58,000.00", "1 anticipo con saldo por pagar")


def test_la_estimacion_de_subcontrato_autorizada_queda_por_pagar_con_su_liquido(
    g, contabilidad, archivos_en_memoria
):
    elegido = utiles.contrato_por_autorizar(
        g, utiles.control_de_obra(g), iva=D("16"), retencion=D("5")
    )
    subcontratos.autorizar(g.direccion, elegido)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100)
    hoy = timezone.localdate()
    estimaciones_de_subcontrato.cambiar_periodo(elegido.creado_por, elegido, inicio=hoy, fin=hoy)
    enviada = estimaciones_de_subcontrato.enviar(utiles.control_de_obra(g), elegido)
    assert "Lo por pagar" not in {p.que for p in pendientes.de(contabilidad)}

    estimaciones_de_subcontrato.autorizar(g.direccion, enviada)
    # Importe 1,500 + IVA 240 - retención 75: el líquido no es el importe.
    assert _uno(contabilidad, "Lo por pagar").cifra == "$1,665.00"

    pagos_de_contratos.registrar(
        contabilidad, elegido, estimacion=enviada, fecha=hoy, monto=D("1000"), referencia="1"
    )
    assert _uno(contabilidad, "Lo por pagar").cifra == "$665.00"


def test_pedidos_y_contratos_con_saldo_son_un_solo_pendiente_por_obra(
    g, robledo, admin, contabilidad
):
    utiles.pedido(g, robledo)
    subcontratos.autorizar(g.direccion, _contrato_con_anticipo(g))

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert pendiente.cifra == "$35,478.60"  # 678.60 + 34 800
    assert pendiente.titulo == "Cemex y Block y Acabados del Norte"
    assert pendiente.detalle == "1 pedido y 1 anticipo con saldo por pagar"
    assert pendientes.contar(contabilidad) == len(pendientes.de(contabilidad)) == 1
    # Sin ver costos, quien registra pagos no tiene el pendiente (spec #35, #46).
    paga = con_rol(admin, crear_usuario("paga"), g.obra, "pagos.registrar")
    assert pendientes.contar(paga) == len(pendientes.de(paga)) == 0


# Contratos con contratistas y cambios al contrato por autorizar.


def test_el_contrato_por_autorizar_le_espera_a_direccion_con_su_monto(g):
    control = utiles.control_de_obra(g)
    elegido = utiles.contrato_por_autorizar(g, control)

    pendiente = _uno(g.direccion, "Contrato por autorizar")
    assert (pendiente.folio, pendiente.titulo, pendiente.detalle) == (
        "C-1",
        "Block y Acabados del Norte",
        "Destajo",
    )
    assert (pendiente.cifra, pendiente.unidad) == ("$3,000.00", "")
    assert pendiente.url == reverse("subcontratos:contrato", args=[elegido.pk])
    assert [(f.papel, f.falta) for f in pendiente.firmas] == [
        ("Capturó", False),
        ("Autoriza", True),
    ]
    assert "Contrato por autorizar" not in {p.que for p in pendientes.de(control)}
    for usuario in (g.direccion, control):
        assert pendientes.contar(usuario) == len(pendientes.de(usuario))

    subcontratos.autorizar(g.direccion, elegido)
    assert "Contrato por autorizar" not in {p.que for p in pendientes.de(g.direccion)}


def test_con_el_saldo_inicial_abierto_el_contrato_sigue_esperando_a_direccion(client, g):
    """Pendientes no lee el saldo de cada obra (spec #792, E9): el contrato sigue por autorizar y
    su liga lleva al contrato, que dice por qué aún no se autoriza."""
    control = utiles.control_de_obra(g)
    saldo_inicial.abrir(control, g.obra)
    elegido = utiles.contrato_por_autorizar(g, control, edificios=(1,))

    pendiente = _uno(g.direccion, "Contrato por autorizar")

    assert pendiente.folio == elegido.folio
    client.force_login(g.direccion)
    detalle = client.get(pendiente.url).text
    assert subcontratos.SALDO_ABIERTO in elemento(detalle, "[data-autorizacion]")


def test_el_contrato_por_autorizar_dice_el_monto_que_direccion_va_a_autorizar(
    client, g, archivos_en_memoria
):
    """El de su detalle: lo que ya traía estimado más cada fila desde su paso de hoy."""
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )
    elegido = utiles.contrato_por_autorizar(g, utiles.control_de_obra(g), ya_estimado=D("400"))

    pendiente = _uno(g.direccion, "Contrato por autorizar")

    assert pendiente.cifra == "$2,650.00"  # 400 + 750 + 1,500
    client.force_login(g.direccion)
    detalle = client.get(reverse("subcontratos:contrato", args=[elegido.pk])).text
    assert "$2,650.00" in elemento(detalle, "[data-monto-del-titulo]")


def _gerente(g, admin):
    """El «gerente» de la spec #805: ve, edita y autoriza contratos con contratistas y ve costos."""
    return con_rol(
        admin,
        crear_usuario("gerente"),
        g.obra,
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
        "costos.ver",
    )


def test_quien_autoriza_contratos_no_ve_el_que_capturo_y_direccion_si(g, admin):
    gerente = _gerente(g, admin)
    utiles.contrato_por_autorizar(g, gerente)
    utiles.contrato_por_autorizar(g, g.direccion)

    assert [p.folio for p in pendientes.de(gerente) if p.que == "Contrato por autorizar"] == ["C-2"]
    assert [p.folio for p in pendientes.de(g.direccion) if p.que == "Contrato por autorizar"] == [
        "C-1",
        "C-2",
    ]
    assert pendientes.contar(gerente) == len(pendientes.de(gerente))


def test_el_contrato_por_autorizar_no_le_espera_a_quien_lo_capturo_ni_a_quien_lo_envio(g, admin):
    gerente = _gerente(g, admin)
    control = utiles.control_de_obra(g)
    utiles.contrato_por_autorizar(g, g.residente, envia=gerente)
    utiles.contrato_por_autorizar(g, gerente, envia=control)
    utiles.contrato_por_autorizar(g, control)

    que = "Contrato por autorizar"
    assert [p.folio for p in pendientes.de(gerente) if p.que == que] == ["C-3"]
    de_direccion = [p for p in pendientes.de(g.direccion) if p.que == que]
    assert [p.folio for p in de_direccion] == ["C-1", "C-2", "C-3"]
    assert [(f.papel, f.falta) for f in de_direccion[0].firmas] == [
        ("Capturó", False),
        ("Envió", False),
        ("Autoriza", True),
    ]
    for usuario in (gerente, g.direccion):
        assert pendientes.contar(usuario) == len(pendientes.de(usuario))


def test_a_quien_es_direccion_en_una_obra_y_no_en_otra_solo_se_le_quita_lo_suyo_de_la_otra(
    g, admin
):
    """Lo propio se quita obra por obra: dirección de Arboleda, que en Real del Valle autoriza
    contratos sin ser dirección, sigue viendo el suyo de Arboleda."""
    valle = arboleda(obra="Real del Valle", sufijo="-valle")
    control_del_valle = utiles.control_de_obra(valle, "-valle")
    con_rol(
        admin,
        g.direccion,
        valle.obra,
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
        "costos.ver",
    )
    utiles.contrato_por_autorizar(g, g.direccion)  # el C-1 de Arboleda: suyo, y ahí es dirección
    utiles.contrato_por_autorizar(valle, g.direccion, edificios=(1,))  # C-1: lo capturó
    utiles.contrato_por_autorizar(  # C-2: lo envió
        valle, control_del_valle, edificios=(2,), envia=g.direccion
    )
    utiles.contrato_por_autorizar(valle, control_del_valle, posicion="Cimentación")  # C-3: de otro

    por_autorizar = [
        (p.obra.nombre, p.folio)
        for p in pendientes.de(g.direccion)
        if p.que == "Contrato por autorizar"
    ]

    assert sorted(por_autorizar) == [("Bosques Arboleda", "C-1"), ("Real del Valle", "C-3")]
    assert pendientes.contar(g.direccion) == len(pendientes.de(g.direccion))


def test_el_cambio_al_contrato_sigue_con_quien_lo_propuso(g, admin):
    gerente = _gerente(g, admin)
    control = utiles.control_de_obra(g)
    c1 = utiles.contrato_por_autorizar(g, g.residente, envia=gerente)
    subcontratos.autorizar(g.direccion, c1)
    uno = subcontratos.proponer_cambio(
        control, c1, "Sube la retención", subcontratos.RetencionNueva("Fondo de garantía", D("5"))
    )

    subcontratos.autorizar_cambio(gerente, uno)  # envió el C-1, pero el cambio no es suyo

    uno.refresh_from_db()
    assert uno.resuelto_por == gerente
    dos = subcontratos.proponer_cambio(gerente, c1, "Baja el IVA", subcontratos.Iva(D("8")))
    with pytest.raises(
        subcontratos.ContratoRechazado,
        match=r"^No puedes autorizar el cambio 2: nadie autoriza lo que creó, salvo dirección\.$",
    ):
        subcontratos.autorizar_cambio(gerente, dos)
    que = "Cambio al contrato por autorizar"
    assert que not in {p.que for p in pendientes.de(gerente)}
    assert _uno(g.direccion, que).url.endswith(f"#cambio-{dos.pk}")


def test_quien_autoriza_contratos_sin_ver_costos_ve_cuantas_partidas_lote(g, admin):
    utiles.contrato_por_autorizar(g, utiles.control_de_obra(g))
    sin_costos = con_rol(admin, crear_usuario("sin-costos"), g.obra, "subcontratos.autorizar")

    pendiente = _uno(sin_costos, "Contrato por autorizar")
    assert (pendiente.cifra, pendiente.unidad) == ("2", "partidas × lote")


def test_el_cambio_por_autorizar_le_espera_a_direccion_y_no_a_quien_lo_propuso(g, admin):
    # El gerente autoriza cambios: solo el que él propuso no le espera.
    gerente = con_rol(
        admin,
        crear_usuario("gerente"),
        g.obra,
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
    )
    elegido = utiles.contrato_por_autorizar(g, utiles.control_de_obra(g))
    subcontratos.autorizar(g.direccion, elegido)
    cambio = subcontratos.proponer_cambio(
        gerente,
        elegido,
        "Baja el IVA",
        subcontratos.Iva(D("8")),
        subcontratos.RetencionNueva("Fondo de garantía", D("5")),
    )

    que = "Cambio al contrato por autorizar"
    pendiente = _uno(g.direccion, que)
    assert (pendiente.folio, pendiente.detalle) == ("C-1", "Cambio 1: Baja el IVA")
    assert (pendiente.cifra, pendiente.unidad) == ("2", "modificaciones")
    assert pendiente.url.endswith(f"#cambio-{cambio.pk}")
    assert [f.papel for f in pendiente.firmas] == ["Propuso", "Autoriza"]
    assert que not in {p.que for p in pendientes.de(gerente)}
    assert pendientes.contar(g.direccion) == len(pendientes.de(g.direccion))

    subcontratos.rechazar_cambio(g.direccion, cambio, "No")
    assert que not in {p.que for p in pendientes.de(g.direccion)}
    otro = subcontratos.proponer_cambio(
        utiles.control_de_obra(g),
        elegido,
        "Sube la retención",
        subcontratos.RetencionNueva("Fondo de garantía", D("5")),
    )
    assert _uno(gerente, que).url.endswith(f"#cambio-{otro.pk}")  # el de otro sí le espera


def test_direccion_ve_por_autorizar_el_cambio_que_ella_misma_propuso(g):
    elegido = utiles.contrato_por_autorizar(g, utiles.control_de_obra(g))
    subcontratos.autorizar(g.direccion, elegido)
    suyo = subcontratos.proponer_cambio(
        g.direccion, elegido, "Baja el IVA", subcontratos.Iva(D("8"))
    )

    assert _uno(g.direccion, "Cambio al contrato por autorizar").url.endswith(f"#cambio-{suyo.pk}")


def test_la_estimacion_de_subcontrato_por_autorizar_le_espera_a_direccion_con_su_liquido(
    client, g, admin, archivos_en_memoria
):
    control = utiles.control_de_obra(g)
    elegido = utiles.contrato_por_autorizar(g, control, iva=D("16"), retencion=D("5"))
    subcontratos.autorizar(g.direccion, elegido)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=el_maistro(g.obra)
    )
    hoy = timezone.localdate()  # un destajo propone la semana pasada: se estima la de hoy
    estimaciones_de_subcontrato.cambiar_periodo(elegido.creado_por, elegido, inicio=hoy, fin=hoy)
    enviada = estimaciones_de_subcontrato.enviar(control, elegido)

    que = "Estimación de subcontrato por autorizar"
    pendiente = _uno(g.direccion, que)
    assert (pendiente.folio, pendiente.titulo) == ("C-1 · E-1", "Block y Acabados del Norte")
    # Importe 1,500 + IVA 240 - retención 75: el líquido no es el importe.
    assert (pendiente.cifra, pendiente.unidad) == ("$1,665.00", "líquido")
    assert pendiente.url == reverse("subcontratos:estimacion", args=[enviada.pk])
    assert [f.papel for f in pendiente.firmas] == ["Envió", "Autoriza"]
    assert que not in {p.que for p in pendientes.de(control)}
    # La estimación es toda montos: sin «ver costos» en su obra no la abre, y no le espera
    # (aunque los vea en otra obra).
    sin_costos = con_rol(admin, crear_usuario("sin-costos"), g.obra, "subcontratos.autorizar")
    con_rol(admin, sin_costos, crear_obra("Real del Valle"), "costos.ver")
    assert que not in {p.que for p in pendientes.de(sin_costos)}
    client.force_login(sin_costos)
    assert client.get(pendiente.url).status_code == 403
    con_costos = con_rol(
        admin, crear_usuario("con-costos"), g.obra, "subcontratos.autorizar", "costos.ver"
    )
    assert (_uno(con_costos, que).cifra, _uno(con_costos, que).unidad) == ("$1,665.00", "líquido")
    client.force_login(con_costos)
    assert client.get(_uno(con_costos, que).url).status_code == 200
    for usuario in (g.direccion, control, sin_costos, con_costos):
        assert pendientes.contar(usuario) == len(pendientes.de(usuario))

    estimaciones_de_subcontrato.autorizar(g.direccion, enviada)
    assert que not in {p.que for p in pendientes.de(g.direccion)}


# Unidades nuevas por revisar y correcciones de factor por autorizar: del administrador.


@pytest.fixture
def fresnos(g):
    """Otra obra con el mismo presupuesto que Arboleda: comparte sus unidades de compra."""
    return arboleda(obra="Fresnos", sufijo="-f")


@pytest.fixture
def en_kilos(g):
    """Mezquital tiene el cemento en kg: «kg» es una unidad de Opus, y ya está en el catálogo."""
    m = arboleda(obra="Mezquital", sufijo="-m")
    Insumo.objects.filter(obra=m.obra, clave="MAT-CEM").update(unidad="kg")
    return m


def _pagina_de_unidades(obra, unidad) -> str:
    insumo = Insumo.objects.get(obra=obra.obra, clave=unidad.clave)
    return f"{reverse('compras:unidades', args=[insumo.pk])}#unidad-{unidad.pk}"


def test_cada_unidad_nueva_le_espera_al_administrador_en_la_obra_desde_la_que_se_dio_de_alta(
    g, fresnos, en_kilos, admin, robledo
):
    # El cemento de Arboleda y Fresnos va en bulto. Desde Fresnos, un nombre nuevo; desde
    # Arboleda, «kg», que ya es del catálogo (la unidad de Opus del cemento de Mezquital).
    costal = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "KG.", D("0.02"))
    utiles.por_autorizar(g)
    utiles.pedido(g, robledo)

    que = "Unidad nueva por revisar"
    por_revisar = [p for p in pendientes.de(admin) if p.que == que]
    assert [(p.obra, p.titulo, p.detalle, p.url) for p in por_revisar] == [
        (g.obra, "1 kg = 0.02 bulto", "MAT-CEM Cemento gris", _pagina_de_unidades(g, kilo)),
        (
            fresnos.obra,
            "1 Costal = 0.5 bulto",
            "MAT-CEM Cemento gris · Nombre nuevo en el catálogo",
            _pagina_de_unidades(fresnos, costal),
        ),
    ]
    assert [[(f.papel, f.quien, f.falta) for f in p.firmas] for p in por_revisar] == [
        [("Dio de alta", "residente", False), ("Revisa", "Tú", True)],
        [("Dio de alta", "compras-f", False), ("Revisa", "Tú", True)],
    ]
    assert [p.que for p in pendientes.de_la_obra(admin, fresnos.obra)] == [que]
    assert pendientes.contar(admin) == len(pendientes.de(admin))
    # Nadie más: ni quien la dio de alta ni dirección, a quien sí le espera el pedido.
    for usuario in (g.residente, fresnos.compras, g.direccion, fresnos.direccion):
        assert que not in {p.que for p in pendientes.de(usuario)}, usuario
    assert "Pedido por autorizar" in {p.que for p in pendientes.de(g.direccion)}
    # Se usa desde el primer momento, sin esperar la revisión.
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("2"), unidad=costal)
    assert (renglon.unidad, renglon.cantidad_en_opus) == ("Costal", D("1"))


def test_la_unidad_que_el_administrador_marca_revisada_desde_su_pagina_sale_de_sus_pendientes(
    client, g, fresnos, admin
):
    # El mismo nombre nuevo para el cemento, desde Fresnos, y para la arena, desde Arboleda.
    costal = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    unidades.definir(g.compras, g.insumo("MAT-ARE"), "costal.", D("0.04"))
    que = "Unidad nueva por revisar"
    nuevo = " · Nombre nuevo en el catálogo"
    assert [(p.titulo, p.detalle) for p in pendientes.de(admin) if p.que == que] == [
        ("1 Costal = 0.04 m3", f"MAT-ARE Arena{nuevo}"),
        ("1 Costal = 0.5 bulto", f"MAT-CEM Cemento gris{nuevo}"),
    ]

    # Desde el pendiente, a la página de la unidad en Fresnos: ahí la marca revisada.
    (pendiente,) = [p for p in pendientes.de_la_obra(admin, fresnos.obra) if p.que == que]
    client.force_login(admin)
    pagina = client.get(pendiente.url.partition("#")[0]).text
    revisar = elemento(elemento(pagina, f"#unidad-{costal.pk}"), "[data-revisar]")
    (accion,) = re.findall(r'action="([^"]+)"', revisar)
    assert client.post(accion).status_code == 302

    # Sale de sus pendientes, y con ella el nombre, que ya revisó: la arena sigue, sin él.
    assert [(p.titulo, p.detalle) for p in pendientes.de(admin) if p.que == que] == [
        ("1 Costal = 0.04 m3", "MAT-ARE Arena"),
    ]
    assert pendientes.contar(admin) == len(pendientes.de(admin))


def test_la_unidad_que_ya_no_aplica_en_la_obra_del_alta_liga_a_una_obra_donde_aplica(
    client, g, fresnos, admin
):
    costal = unidades.definir(g.residente, g.insumo("MAT-CEM"), "Costal", D("0.5"))
    unidades.proponer(g.compras, costal, D("0.45"), "Costal de 22.5 kg.", obra=g.obra)
    # Después, Arboleda toma su cemento en kg: el costal (contra bulto) ya no le aplica ahí,
    # pero sí en Fresnos, que lo tiene en bulto.
    Insumo.objects.filter(obra=g.obra, clave="MAT-CEM").update(unidad="kg")

    (correccion,) = [p for p in pendientes.de(admin) if p.que.startswith("Corrección")]
    assert (correccion.obra, correccion.url) == (g.obra, _pagina_de_unidades(fresnos, costal))
    (pendiente,) = [p for p in pendientes.de(admin) if p.que == "Unidad nueva por revisar"]
    assert pendiente.obra == g.obra  # sigue en la obra desde la que se dio de alta
    assert pendiente.url == _pagina_de_unidades(fresnos, costal)
    assert pendiente.detalle == "MAT-CEM Cemento gris · Nombre nuevo en el catálogo"
    client.force_login(admin)
    pagina = client.get(pendiente.url.partition("#")[0]).text
    revisar = elemento(elemento(pagina, f"#unidad-{costal.pk}"), "[data-revisar]")
    (accion,) = re.findall(r'action="([^"]+)"', revisar)
    assert client.post(accion).status_code == 302

    assert "Unidad nueva por revisar" not in {p.que for p in pendientes.de(admin)}


def test_la_unidad_que_ya_no_aplica_en_ninguna_obra_liga_a_la_del_alta(g, fresnos, admin):
    costal = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    que = "Unidad nueva por revisar"
    # Arboleda, que va antes por nombre, también tiene el cemento.
    assert Insumo.objects.filter(clave="MAT-CEM").update(unidad="kg") == 2

    (pendiente,) = [p for p in pendientes.de(admin) if p.que == que]

    assert (pendiente.obra, pendiente.url) == (fresnos.obra, _pagina_de_unidades(fresnos, costal))


def test_la_unidad_dada_de_alta_desde_una_obra_del_almacen_sin_la_clave_liga_al_insumo_de_la_otra(
    client, g, fresnos, admin
):
    # Arboleda y Fresnos comparten almacén y el tabique solo está en Arboleda (#213).
    assert almacenes.conectar(admin, fresnos.obra, almacenes.de(g.obra))
    tabique = Insumo.objects.create(
        obra=g.obra,
        clave="MAT-TAB",
        descripcion="Tabique rojo recocido",
        unidad="pza",
        tipo=1,
        naturaleza="Material",
        costo=D("4"),
    )
    millar = unidades.definir(fresnos.compras, tabique, "millar", D("1000"), desde=fresnos.obra)
    que = "Unidad nueva por revisar"

    def comprobar():
        for suyos in (pendientes.de(admin), pendientes.de_la_obra(admin, fresnos.obra)):
            (pendiente,) = [p for p in suyos if p.que == que]
            assert (pendiente.obra, pendiente.titulo) == (fresnos.obra, "1 millar = 1000 pza")
            assert pendiente.detalle.startswith("MAT-TAB Tabique rojo recocido")
            assert pendiente.url == _pagina_de_unidades(g, millar)
        client.force_login(admin)
        assert client.get(reverse("inicio")).status_code == 200

    comprobar()  # control: mientras le aplica al tabique de Arboleda

    # Arboleda lo toma en otra unidad de Opus: ya no le aplica a ninguno, y Fresnos no lo tiene.
    Insumo.objects.filter(pk=tabique.pk).update(unidad="m2")
    comprobar()


def test_la_correccion_de_factor_le_espera_al_administrador_en_la_obra_desde_la_que_se_propuso(
    g, fresnos, admin, robledo
):
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    unidades.proponer(g.compras, kilo, D("0.025"), "Bulto de 40 kg.", obra=g.obra)
    # La de Fresnos reemplaza a la de Arboleda: queda una sola por autorizar.
    unidades.proponer(
        fresnos.compras, kilo, D("0.0222222222"), "Bulto de 45 kg.", obra=fresnos.obra
    )
    utiles.por_autorizar(g)
    utiles.pedido(g, robledo)

    que = "Corrección de factor por autorizar"
    (pendiente,) = [p for p in pendientes.de(admin) if p.que == que]
    assert (pendiente.obra, pendiente.titulo, pendiente.detalle) == (
        fresnos.obra,
        "1 kilo de 0.02 a 0.0222222222 bulto",
        "MAT-CEM Cemento gris · Bulto de 45 kg.",
    )
    assert pendiente.url == _pagina_de_unidades(fresnos, kilo)
    assert [(f.papel, f.quien, f.falta) for f in pendiente.firmas] == [
        ("Propuso", "compras-f", False),
        ("Autoriza", "Tú", True),
    ]
    assert pendientes.contar(admin) == len(pendientes.de(admin))
    # Nadie más: ni quien la propuso ni dirección, a quien sí le espera el pedido.
    for usuario in (fresnos.compras, g.compras, g.direccion, fresnos.direccion):
        assert que not in {p.que for p in pendientes.de(usuario)}, usuario
    assert "Pedido por autorizar" in {p.que for p in pendientes.de(g.direccion)}

    unidades.autorizar(admin, unidades.pendiente(kilo), obra=g.obra)
    assert que not in {p.que for p in pendientes.de(admin)}


def test_un_nombre_agregado_a_mano_le_espera_al_administrador_hasta_que_lo_marca_revisado(
    client, g, fresnos, admin, robledo
):
    catalogo = reverse("almacen:catalogo")
    client.force_login(fresnos.residente)
    assert client.post(catalogo, {"nombre": "Cubeta"}).status_code == 302
    # Otro a mano que después ya es unidad de compra: lo cubre «Unidad nueva por revisar».
    client.force_login(g.residente)
    assert client.post(catalogo, {"nombre": "Costal"}).status_code == 302
    costal = unidades.definir(g.residente, g.insumo("MAT-CEM"), "Costal", D("0.5"))
    utiles.por_autorizar(g)
    utiles.pedido(g, robledo)

    que = "Nombre nuevo por revisar"
    (cubeta,) = [p for p in pendientes.de(admin) if p.que == que]
    assert (cubeta.obra, cubeta.titulo, cubeta.url.partition("#")[0]) == (
        fresnos.obra,
        "Cubeta",
        catalogo,
    )
    assert [(f.papel, f.quien, f.falta) for f in cubeta.firmas] == [
        ("Agregó", "residente-f", False),
        ("Revisa", "Tú", True),
    ]
    (del_costal,) = [p for p in pendientes.de(admin) if p.que == "Unidad nueva por revisar"]
    assert del_costal.detalle == "MAT-CEM Cemento gris · Nombre nuevo en el catálogo"
    assert pendientes.contar(admin) == len(pendientes.de(admin))
    # Nadie más: ni quien lo agregó ni dirección, a quien sí le espera el pedido.
    for usuario in (fresnos.residente, g.residente, g.direccion, fresnos.direccion):
        assert que not in {p.que for p in pendientes.de(usuario)}, usuario
    assert "Pedido por autorizar" in {p.que for p in pendientes.de(g.direccion)}

    # Quien lo agregó no lo marca revisado; el administrador, desde la liga del pendiente, sí.
    fila = cubeta.url.partition("#")[2]
    client.force_login(fresnos.residente)
    renglon = elemento(client.get(catalogo).text, f"#{fila}")
    assert "Cubeta" in renglon and "data-revisar-nombre" not in renglon
    client.force_login(admin)
    revisar = elemento(elemento(client.get(catalogo).text, f"#{fila}"), "[data-revisar-nombre]")
    (accion,) = re.findall(r'action="([^"]+)"', revisar)
    client.force_login(fresnos.residente)
    assert client.post(accion).status_code == 403
    assert que in {p.que for p in pendientes.de(admin)}
    client.force_login(admin)
    assert client.post(accion).status_code == 302

    assert que not in {p.que for p in pendientes.de(admin)}
    assert "Unidad nueva por revisar" in {p.que for p in pendientes.de(admin)}  # el costal, aún
    assert pendientes.contar(admin) == len(pendientes.de(admin))
    costal.refresh_from_db()
    assert not costal.revisada


# Obras, conteo y orden.


def test_contar_coincide_con_los_pendientes_de_cada_quien(
    g, robledo, almacenista, contabilidad, archivos_en_memoria, admin
):
    utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    todos = crear_usuario("todo-en-todas")
    asignar(todos, "direccion")
    asignar(todos, "compras")
    asignar(todos, "almacenista")
    asignar(todos, "contabilidad")
    asignar(todos, "residente")

    for usuario in (g.residente, g.compras, g.direccion, almacenista, contabilidad, todos, admin):
        assert pendientes.contar(usuario) == len(pendientes.de(usuario)), usuario
    # El administrador, sin roles, solo los suyos (primero el que no es de ninguna obra); los
    # demás, todo menos esos.
    assert [p.que for p in pendientes.de(admin)] == [
        "Proveedor por validar",
        "Unidad nueva por revisar",
        "Corrección de factor por autorizar",
        "Nombre nuevo por revisar",
    ]
    assert {p.que for p in pendientes.de(todos)} == {
        "Pedido por autorizar",
        "Pedido por recibir",
        "Traspaso por recibir",
        "Ajuste por autorizar",
        "Conteo por autorizar",
        "Renglones por pedir",
        "Lo por pagar",
        "Contrato por autorizar",
        "Cambio al contrato por autorizar",
        "Estimación de subcontrato por autorizar",
    }
    assert pendientes.contar(todos) == 10


def test_los_de_una_obra_y_el_orden_por_obra_y_antiguedad(
    g, robledo, almacenista, contabilidad, archivos_en_memoria
):
    alameda = utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    # En Arboleda, tras el pedido emitido de `de_todo`, un conteo y otro pedido emitido: ni el
    # orden de las fuentes (los pedidos antes que el conteo) ni el del folio (el conteo no lleva)
    # es el de antigüedad.
    conteos.crear(almacenista, g.obra, todos=True)
    utiles.pedido(g, robledo)

    todos = pendientes.de(almacenista)
    assert [p.obra for p in todos] == [alameda, g.obra, g.obra, g.obra]
    de_arboleda = pendientes.de_la_obra(almacenista, g.obra)
    assert de_arboleda == todos[1:]
    assert [(p.que, p.folio) for p in de_arboleda] == [
        ("Pedido por recibir", "CA-1"),
        ("Conteo en captura", ""),
        ("Pedido por recibir", "CA-2"),
    ]
    assert [p.desde for p in de_arboleda] == sorted(p.desde for p in de_arboleda)
    assert [p.que for p in pendientes.de_la_obra(almacenista, alameda)] == ["Traspaso por recibir"]


def test_el_inicio_pinta_una_banda_por_obra_con_su_cuenta_y_el_orden_por_antiguedad(
    client, g, robledo, almacenista, contabilidad, archivos_en_memoria
):
    alameda = utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    # El almacenista también está en Las Palmas, donde nada le espera.
    las_palmas = crear_obra("Las Palmas")
    asignar(almacenista, "almacenista", las_palmas)
    conteos.crear(almacenista, g.obra, todos=True)
    utiles.pedido(g, robledo)
    client.force_login(almacenista)

    respuesta = client.get(reverse("inicio"))
    html = respuesta.text

    # La vista entrega la lista plana, tal cual: la agrupación es de la plantilla.
    assert respuesta.context["pendientes"] == pendientes.de(almacenista)
    de_alameda, de_arboleda = elementos(html, "[data-grupo]")
    for grupo, obra, cuantos in ((de_alameda, alameda, 1), (de_arboleda, g.obra, 3)):
        liga = elemento(elemento(grupo, "[data-banda]"), "[data-enlace]")
        assert f'href="{reverse("obras:obra", args=[obra.pk])}"' in liga
        assert f">{obra.nombre}</a>" in liga
        assert elemento(grupo, "[data-cuenta]").endswith(f">{cuantos}</span>")
        renglones = elementos(grupo, "[data-pendiente]")
        assert len(renglones) == cuantos
        assert all(obra.nombre not in renglon for renglon in renglones)
    # Dentro de Arboleda, por antigüedad: ni el orden de las fuentes ni el del folio.
    primero, segundo, tercero = elementos(de_arboleda, "[data-pendiente]")
    assert "CA-1" in primero and "Conteo en captura" in segundo and "CA-2" in tercero
    assert "Traspaso por recibir" in de_alameda
    # La obra sin pendientes no lleva banda, y sigue en «Mis obras» al corriente.
    tabla = elemento(html, "[data-pendientes]")
    assert las_palmas.nombre not in tabla
    mis_obras = elemento(html, "[data-mis-obras]")
    assert "Al corriente" in elemento(mis_obras, f"[data-mi-obra={las_palmas.pk}]")
    assert "3 pendientes" in elemento(mis_obras, f"[data-mi-obra={g.obra.pk}]")
    assert "1 pendiente" in elemento(mis_obras, f"[data-mi-obra={alameda.pk}]")


def test_en_el_inicio_la_banda_de_una_obra_que_el_administrador_no_abre_va_sin_liga(
    client, g, fresnos, admin
):
    # El administrador tiene rol en Arboleda, no en Fresnos: sus pendientes salen en las dos.
    asignar(admin, "direccion", g.obra)
    unidades.definir(g.compras, g.insumo("MAT-ARE"), "lata", D("0.019"))
    unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    client.force_login(admin)

    de_arboleda, de_fresnos = elementos(client.get(reverse("inicio")).text, "[data-grupo]")

    a_arboleda = reverse("obras:obra", args=[g.obra.pk])
    assert f'href="{a_arboleda}"' in elemento(de_arboleda, "[data-enlace]")  # control: la abre
    banda = elemento(de_fresnos, "[data-banda]")
    assert fresnos.obra.nombre in banda
    assert "data-enlace" not in banda
    assert client.get(reverse("obras:obra", args=[fresnos.obra.pk])).status_code == 403
    assert "Unidad nueva por revisar" in elemento(de_fresnos, "[data-pendiente]")


def _consultas(funcion, usuario) -> int:
    with CaptureQueriesContext(connection) as hechas:
        funcion(usuario)
    return len(hechas)


@pytest.mark.parametrize("funcion", [pendientes.contar, pendientes.de])
def test_las_consultas_no_crecen_con_los_pendientes(
    funcion, g, robledo, almacenista, contabilidad, archivos_en_memoria
):
    alameda = utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    todos = crear_usuario("todo-en-todas")
    for rol in ("direccion", "compras", "almacenista", "contabilidad", "residente"):
        asignar(todos, rol)
    con_pocos = _consultas(funcion, todos)
    antes = Counter(p.que for p in pendientes.de(todos))

    for _ in range(3):
        utiles.pedido(g, robledo)  # emitidos: por recibir y por pagar
    # Con varios insumos del pedido en unidades distintas: el cemento en kilos, la arena y unos
    # guantes de la bolsa (Pendientes los junta sin leer el árbol).
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("40"))])
    emitido = pedido_de_cemento_en_kilos(g, cemex, robledo, m3_de_arena="0.8")
    assert emitido.estado == EstadoDePedido.EMITIDO
    assert emitido.renglones.count() == 3
    utiles.por_autorizar(g)
    utiles.pedido(g, robledo)
    por_autorizar = pedido_de_cemento_en_kilos(g, cemex, robledo, m3_de_arena="0.8", unidad="kg")
    assert por_autorizar.estado == EstadoDePedido.POR_AUTORIZAR
    assert por_autorizar.renglones.count() == 2
    utiles.requisitar(g)  # los pedidos se llevaron lo por pedir
    arena = g.insumo("MAT-ARE")  # el cemento ya tiene su ajuste por autorizar
    traspasos.enviar(almacenista, g.obra, alameda, [traspasos.PorEnviar(arena, D("1"))])
    ajustes.solicitar(almacenista, arena, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA)
    utiles.por_autorizar_en_otra_obra(archivos_en_memoria, "Las Palmas", "-palmas")

    despues = Counter(p.que for p in pendientes.de(todos))
    assert {que for que in despues if despues[que] > antes[que]} == {
        "Pedido por autorizar",
        "Pedido por recibir",
        "Traspaso por recibir",
        "Ajuste por autorizar",
        "Conteo por autorizar",
        "Contrato por autorizar",
        "Cambio al contrato por autorizar",
        "Estimación de subcontrato por autorizar",
    }
    assert _consultas(funcion, todos) == con_pocos


@pytest.mark.parametrize("funcion", [pendientes.contar, pendientes.de])
def test_las_consultas_del_administrador_no_crecen_con_sus_pendientes(
    funcion, g, fresnos, robledo, almacenista, contabilidad, archivos_en_memoria, admin
):
    utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    con_pocos = _consultas(funcion, admin)
    antes = Counter(p.que for p in pendientes.de(admin))

    for obra, nombre, factor in ((g, "kilo", "0.02"), (fresnos, "costal", "0.5")):
        unidad = unidades.definir(obra.compras, obra.insumo("MAT-CEM"), nombre, D(factor))
        unidades.proponer(obra.compras, unidad, D(factor) * 2, "Otro bulto.", obra=obra.obra)
    unidades.definir(fresnos.residente, fresnos.insumo("MAT-ARE"), "lata", D("0.019"))
    for obra, nombre in ((g, "Garrafa"), (fresnos, "Tambo")):
        unidades.agregar_nombre(obra.residente, nombre, obra=obra.obra)
    # Otro proveedor por validar: con RFC y un pedido emitido (cancelado después), sin validar.
    otro = proveedores.dar_de_alta(g.compras, "Cementos del Valle", rfc="CDV190315AB1")
    Pedido.objects.create(
        obra=fresnos.obra,
        proveedor=otro,
        empresa=robledo,
        estado=EstadoDePedido.CANCELADO,
        emitido_en=timezone.now(),
        creado_por=g.compras,
    )

    despues = Counter(p.que for p in pendientes.de(admin))
    assert {que: despues[que] - antes[que] for que in despues} == {
        "Unidad nueva por revisar": 3,
        "Corrección de factor por autorizar": 2,
        "Nombre nuevo por revisar": 2,
        "Proveedor por validar": 1,
    }
    assert _consultas(funcion, admin) == con_pocos


def _con_una_factura_y_un_egreso(admin, compras, pedido) -> None:
    """Al `pedido` (3 bultos a 195 más IVA: 678.60) `compras` le liga la factura de dos de sus
    bultos (452.40), y `admin` sube un egreso de 100 que la acredita: debe 578.60."""
    Proveedor.objects.filter(pk=pedido.proveedor_id).update(rfc=EMISOR)
    pedido.proveedor.refresh_from_db()
    proveedor_validado(pedido.empresa, EMISOR, quien=admin)  # sus XML llegan a la app

    def subir(nombre: str, xml: bytes) -> Comprobante:
        receptor = f'Rfc="{RECEPTOR}"'.encode()
        assert receptor in xml
        xml = xml.replace(receptor, f'Rfc="{pedido.empresa.rfc}"'.encode())
        (subida,) = facturas.subir(admin, [(nombre, xml)])
        assert subida.que_paso == facturas.QuePaso.NUEVA, subida
        return Comprobante.objects.get(pk=subida.comprobante.pk)

    factura = subir("F1.xml", factura_por(1, "390.00", "62.40"))
    if factura.situacion != SituacionDeLaFactura.LIGADA:
        facturas.ligar(compras, factura, pedido)
    subir("E88.xml", egreso_por(88, "100.00", "0.00", (("01", factura.uuid),)))
    assert por_pagar.de(pedido).por_pagar == D("578.60")


def test_contar_es_una_consulta_mas_una_pregunta_de_permisos_por_accion(
    admin, g, robledo, almacenista, contabilidad, archivos_en_memoria
):
    utiles.de_todo(g, robledo, almacenista, contabilidad, archivos_en_memoria)
    emitido = Pedido.objects.get(obra=g.obra, estado=EstadoDePedido.EMITIDO)
    _con_una_factura_y_un_egreso(admin, g.compras, emitido)
    todos = crear_usuario("todo-en-todas")
    for rol in ("direccion", "compras", "almacenista", "contabilidad"):
        asignar(todos, rol)

    # 9 acciones (lo por pagar pide además ver costos, spec #35), 6 autorizaciones (¿hay algo
    # suyo?) y el conteo de todas las fuentes juntas,
    # más 3 de la familia de las estimaciones de subcontrato (#272): la estimación por autorizar
    # solo espera donde se abre (`obras_donde_abre`: ver o autorizar contratos con contratistas, y
    # ver costos), que pregunta por sus tres permisos. Y 2 de las familias de los conteos en
    # captura (`almacen.acceso.conteos_que_captura`, #298): solicitar ajustes y editar el almacén,
    # que vuelve a preguntar aunque los pedidos por recibir ya lo hayan hecho. Y 1 de lo por pagar
    # (#40): la de los pedidos cuyo saldo depende de sus egresos, que decide la lectura
    # (`compras.por_pagar.con_saldo`). El pedido emitido tiene un egreso que acredita su factura,
    # y lo decide la base: debe más de lo que esa factura cobra. Decisión del dueño (P1, ADR 0029):
    # un pedido cuyo saldo depende de sus egresos sube la cuenta en consultas fijas, sean cuantos
    # sean (ver `test_lo_por_pagar_sale_de_las_facturas`); no se copia el cuadre en SQL. Y 2 de
    # lo facturado de más (`compras.facturado_de_mas`): la de los pedidos candidatos a tenerlo, en
    # «Lo por pagar» (`por_pagar.con_algo_pagable`) y en su propia fuente
    # (`por_pagar.de_los_que_esperan`); la lectura decide a los candidatos y no se copia en SQL.
    assert _consultas(pendientes.contar, todos) <= 23
    assert _consultas(pendientes.contar, g.residente) <= 23
    # Control: el pedido con el egreso sí está en lo por pagar, con lo que el egreso le dejó.
    assert _uno(contabilidad, "Lo por pagar").cifra == "$578.60"


# El anticipo de un contrato que ya iba (spec #805, F1): «Lo por pagar» lo cuenta como Pagos del
# contrato. El C-1 es nuevo y el C-2 ya iba; los dos, dados de alta y autorizados el 6 oct al
# mediodía, con un anticipo de 30 000 del 5 oct e IVA de 16 %.


def _el_6_de_octubre(time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)


def _autorizado(g, **datos):
    elegido = utiles.contrato_por_autorizar(
        g,
        utiles.control_de_obra(g),
        iva=D("16"),
        retencion=D("5"),
        anticipo=D("30000"),
        del_anticipo=datetime.date(2026, 10, 5),
        **datos,
    )
    subcontratos.autorizar(g.direccion, elegido)
    return elegido


def _el_c1(g):
    return _autorizado(g, edificios=(1,))


def _el_c2(g):
    return _autorizado(
        g,
        edificios=(2,),
        de="Herrería Hermanos Soto",
        ya_estimado=D("40000"),
        anticipo_por_amortizar=D("12000"),
    )


def test_lo_por_pagar_no_cuenta_el_anticipo_de_antes_del_alta_del_que_ya_iba(
    g, admin, contabilidad, time_machine
):
    _el_6_de_octubre(time_machine)
    _el_c1(g)
    _el_c2(g)

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.detalle) == ("$34,800.00", "1 anticipo con saldo por pagar")
    assert pendiente.titulo == "Block y Acabados del Norte"
    assert "Herrería Hermanos Soto" not in pendiente.titulo
    paga = con_rol(admin, crear_usuario("paga"), g.obra, "pagos.registrar", "costos.ver")
    assert _uno(paga, "Lo por pagar").cifra == "$34,800.00"
    for usuario in (contabilidad, paga):
        assert pendientes.contar(usuario) == len(pendientes.de(usuario)) == 1


def test_solo_con_el_c2_no_hay_nada_por_pagar_y_con_un_pedido_solo_el_pedido(
    g, robledo, contabilidad, time_machine
):
    _el_6_de_octubre(time_machine)
    _el_c2(g)
    assert "Lo por pagar" not in {p.que for p in pendientes.de(contabilidad)}
    assert pendientes.contar(contabilidad) == len(pendientes.de(contabilidad))

    # Control: un pedido emitido con saldo sí queda por pagar.
    utiles.pedido(g, robledo)
    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.detalle) == ("$678.60", "1 pedido con saldo por pagar")


def test_el_anticipo_posterior_al_alta_del_que_ya_iba_si_queda_por_pagar(
    g, contabilidad, time_machine
):
    _el_6_de_octubre(time_machine)
    elegido = _el_c2(g)
    control = utiles.control_de_obra(g)
    cambio = subcontratos.proponer_cambio(
        control,
        elegido,
        "Otro anticipo",
        subcontratos.Anticipo(D("5000"), datetime.date(2026, 10, 7)),
    )
    subcontratos.autorizar_cambio(g.direccion, cambio)

    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.detalle) == ("$5,800.00", "1 anticipo con saldo por pagar")


def test_el_pago_ya_registrado_del_anticipo_de_antes_del_alta_no_deja_nada_por_pagar(
    g, robledo, contabilidad, time_machine
):
    _el_6_de_octubre(time_machine)
    elegido = _el_c2(g)
    pago_del_anticipo_de_antes_del_alta(elegido, contabilidad)

    assert "Lo por pagar" not in {p.que for p in pendientes.de(contabilidad)}
    # Control: lo que ese pago deja a favor no se le resta a otro adeudo de la obra.
    utiles.pedido(g, robledo)
    pendiente = _uno(contabilidad, "Lo por pagar")
    assert (pendiente.cifra, pendiente.detalle) == ("$678.60", "1 pedido con saldo por pagar")
