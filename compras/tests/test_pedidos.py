"""Pedidos: compras pide a un proveedor, a nombre de una empresa, lo por pedir de la obra.

En el sintético el cemento gris (MAT-CEM) cuesta 200 por bulto en Opus y la arena (MAT-ARE) se
pide en m3. Con «1 kilo = 0.02 bulto», 3 bultos son 150 kilos.
"""

import io
import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse
from pypdf import PdfReader

from almacen import unidades
from compras import bolsa, comprometido, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, EstadoDeRenglon, EstadoDeRequisicion, Pedido
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas import doble_envio
from cuentas.acciones import Accion
from cuentas.models import Cambio, Rol
from obras import avisos
from obras.asignaciones import asignar_rol
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_usuario,
    le_cambian_el_rol,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _requisitar(g, partida, clave, cantidad, unidad=None):
    requisicion = requisiciones.crear(g.residente, g.obra)
    renglones = requisiciones.agregar(
        requisicion, [partida], g.insumo(clave), D(cantidad), unidad=unidad, motivo="Prueba"
    )
    requisiciones.enviar(g.residente, requisicion)
    return renglones


def _cotizar(g, proveedor, *precios):
    cotizaciones.capturar(g.compras, g.obra, proveedor, list(precios))


def test_un_pedido_bajo_el_umbral_se_emite_con_el_siguiente_folio_de_la_empresa(
    g, cemento, cemex, robledo
):
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "3")
    _cotizar(g, cemex, Precio(cemento, D("195")))

    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    assert (pedido.folio, pedido.estado, pedido.empresa) == (
        "CA-1",
        EstadoDePedido.EMITIDO,
        robledo,
    )
    assert [
        (r.descripcion, r.cantidad, r.unidad, r.precio, r.tasa_de_iva)
        for r in pedido.renglones.all()
    ] == [(cemento.descripcion, D("3"), "bulto", D("195"), 16)]
    assert (pedido.subtotal, pedido.iva, pedido.total) == (D("585.00"), D("93.60"), D("678.60"))
    renglon.refresh_from_db()
    assert (renglon.estado, renglon.por_pedir) == (EstadoDeRenglon.PEDIDO, D(0))
    assert renglon.requisicion.estado == EstadoDeRequisicion.ATENDIDA


def _pedir_cemento(g, proveedor, empresa, cantidad="1", precio="195"):
    """Requisita y pide `cantidad` bultos de cemento a `proveedor`."""
    _requisitar(g, g.muros(1), "MAT-CEM", cantidad)
    _cotizar(g, proveedor, Precio(g.insumo("MAT-CEM"), D(precio)))
    return pedidos.crear(
        g.compras, g.obra, proveedor, empresa, pedidos.propuesta(g.obra, proveedor)
    )


def test_dos_empresas_llevan_folios_independientes(g, admin, robledo, cemex):
    norte = empresas.dar_de_alta(
        admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2"
    )

    folios = [
        _pedir_cemento(g, cemex, empresa).folio
        for empresa in (robledo, norte, robledo, norte, norte)
    ]

    assert folios == ["CA-1", "EN-1", "CA-2", "EN-2", "EN-3"]


@pytest.fixture
def jefes_de_compras(g, admin):
    """Dos usuarios de un rol que emite y autoriza pedidos, sin ser dirección."""
    rol = Rol.objects.create(
        nombre="Jefe de compras",
        permisos=[Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
    )
    jefes = [crear_usuario("jefe1"), crear_usuario("jefe2")]
    for jefe in jefes:
        asignar_rol(admin, jefe, rol, g.obra)
    return jefes


def _sobre_el_umbral(g, quien, proveedor, empresa, ajuste_de_iva=D(0)):
    """Un pedido de 3 bultos a 195 (678.60 con IVA) en una obra con umbral de 500."""
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    _requisitar(g, g.muros(1), "MAT-CEM", "3")
    _cotizar(g, proveedor, Precio(g.insumo("MAT-CEM"), D("195")))
    return pedidos.crear(
        quien,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        ajuste_de_iva=ajuste_de_iva,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def test_un_pedido_sobre_el_umbral_queda_por_autorizar_sin_folio_y_avisa_a_direccion(
    g, cemex, robledo
):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    assert (pedido.estado, pedido.numero, pedido.folio) == (
        EstadoDePedido.POR_AUTORIZAR,
        None,
        "Sin folio",
    )
    assert pedido.renglones.get().origen.estado == EstadoDeRenglon.PEDIDO
    (recibido,) = avisos.bandeja(g.direccion)
    assert "por autorizar" in recibido.aviso.texto
    assert not avisos.bandeja(g.compras).exists()


def test_su_autor_no_lo_autoriza_y_otro_con_el_permiso_si(g, cemex, robledo, jefes_de_compras):
    autor, otro = jefes_de_compras
    pedido = _sobre_el_umbral(g, autor, cemex, robledo)

    with pytest.raises(pedidos.PedidoRechazado, match="No puedes autorizar"):
        pedidos.autorizar(autor, pedido)
    with pytest.raises(pedidos.PedidoRechazado, match="No puedes autorizar"):
        pedidos.autorizar(g.compras, pedido)
    pedidos.autorizar(otro, pedido)

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.folio, pedido.autorizado_por) == (
        EstadoDePedido.EMITIDO,
        "CA-1",
        otro,
    )
    cambio = Cambio.objects.get(quien=otro)
    assert "Autorizó el pedido CA-1" in cambio.descripcion
    assert cambio.detalle["pedido"] == pedido.pk
    assert "autorizó" in avisos.bandeja(autor).get().aviso.texto


def test_direccion_autoriza_lo_que_ella_creo(g, cemex, robledo):
    asignar(g.direccion, "compras", g.obra)
    pedido = _sobre_el_umbral(g, g.direccion, cemex, robledo)

    pedidos.autorizar(g.direccion, pedido)

    assert pedido.estado == EstadoDePedido.EMITIDO


def test_un_pedido_emitido_no_se_vuelve_a_autorizar(g, cemex, robledo):
    pedido = _pedir_cemento(g, cemex, robledo)

    with pytest.raises(pedidos.PedidoRechazado, match="no está por autorizar"):
        pedidos.autorizar(g.direccion, pedido)


def test_al_rechazarlo_lo_pedido_vuelve_a_quedar_por_pedir_y_su_autor_recibe_aviso(
    g, cemex, robledo
):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)
    origen = pedido.renglones.get().origen

    with pytest.raises(pedidos.PedidoRechazado, match="motivo"):
        pedidos.rechazar(g.direccion, pedido, " ")
    pedidos.rechazar(g.direccion, pedido, "Muy caro: pide otra cotización")

    pedido.refresh_from_db()
    origen.refresh_from_db()
    assert (pedido.estado, pedido.motivo, pedido.numero) == (
        EstadoDePedido.RECHAZADO,
        "Muy caro: pide otra cotización",
        None,
    )
    assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("3"))
    assert origen.requisicion.estado == EstadoDeRequisicion.ENVIADA
    assert "rechazó" in avisos.bandeja(g.compras).get().aviso.texto
    assert Cambio.objects.filter(quien=g.direccion, descripcion__contains="Rechazó").exists()


def test_el_rechazo_anota_el_total_que_el_pedido_tenia_antes_de_rechazarlo(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    assert Cambio.objects.get(quien=g.direccion).detalle["total"] == "678.60"


def test_al_autorizarlo_anota_el_mismo_total_que_al_rechazarlo(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    pedidos.autorizar(g.direccion, pedido)

    assert Cambio.objects.get(quien=g.direccion).detalle["total"] == "678.60"


@pytest.mark.parametrize(("ajuste", "total"), [(D("0.40"), "679.00"), (D("-0.60"), "678.00")])
def test_el_total_anotado_al_rechazarlo_lleva_el_ajuste_de_iva(g, cemex, robledo, ajuste, total):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo, ajuste_de_iva=ajuste)

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    assert Cambio.objects.get(quien=g.direccion).detalle["total"] == total


def test_lo_demas_del_rechazo_no_cambia(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)
    origen = pedido.renglones.get().origen

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    pedido.refresh_from_db()
    origen.refresh_from_db()
    assert (pedido.estado, pedido.total) == (EstadoDePedido.RECHAZADO, D("0.00"))
    assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("3"))
    assert "rechazó" in avisos.bandeja(g.compras).get().aviso.texto
    assert (
        Cambio.objects.get(quien=g.direccion).descripcion
        == "Rechazó el pedido a Cemex de Bosques Arboleda: Muy caro"
    )


def test_sin_motivo_no_lo_rechaza_ni_anota_nada(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)
    cambios = Cambio.objects.count()

    with pytest.raises(pedidos.PedidoRechazado, match=r"^Escribe el motivo\.$"):
        pedidos.rechazar(g.direccion, pedido, "")

    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR
    assert Cambio.objects.count() == cambios
    pedidos.rechazar(g.direccion, pedido, "Muy caro")
    assert Cambio.objects.count() == cambios + 1


def test_su_autor_tampoco_lo_rechaza(g, cemex, robledo, jefes_de_compras):
    autor, _ = jefes_de_compras
    pedido = _sobre_el_umbral(g, autor, cemex, robledo)

    with pytest.raises(pedidos.PedidoRechazado, match="No puedes autorizar"):
        pedidos.rechazar(autor, pedido, "No")


def test_al_cancelarlo_lo_pedido_vuelve_a_quedar_por_pedir_y_conserva_su_folio(g, cemex, robledo):
    pedido = _pedir_cemento(g, cemex, robledo, cantidad="2")
    origen = pedido.renglones.get().origen

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    pedido.refresh_from_db()
    origen.refresh_from_db()
    assert (pedido.estado, pedido.folio, pedido.motivo, pedido.resuelto_por) == (
        EstadoDePedido.CANCELADO,
        "CA-1",
        "El proveedor no surte",
        g.compras,
    )
    assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("2"))
    assert _pedir_cemento(g, cemex, robledo).folio == "CA-2"
    with pytest.raises(pedidos.PedidoRechazado, match="ya está cancelado"):
        pedidos.cancelar(g.compras, pedido, "Otra vez")


def test_un_pedido_cancelado_deja_de_comprometer_y_su_total_queda_en_cero(g, cemex, robledo):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("10"))
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "3")
    _cotizar(g, cemex, Precio(g.insumo("MAT-CEM"), D("195")), Precio(guantes, D("30")))
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.total == D("1026.60")

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    pedido.refresh_from_db()
    assert (pedido.subtotal, pedido.iva, pedido.total) == (D(0), D(0), D(0))
    assert sorted((r.regresada, r.comprometida) for r in pedido.renglones.all()) == [
        (D("3"), D(0)),
        (D("10"), D(0)),
    ]
    # Como hoy, lo pedido vuelve a quedar por pedir en su requisición y en la bolsa.
    renglon.refresh_from_db()
    guantes.refresh_from_db()
    assert (renglon.estado, renglon.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("3"))
    assert guantes.por_pedir == D("10")
    assert bolsa.de(g.obra).comprometido == 0
    assert sorted(r.cantidad for r in pedidos.propuesta(g.obra, cemex)) == [D("3"), D("10")]


def test_un_pedido_rechazado_deja_de_comprometer_y_su_total_queda_en_cero(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    pedidos.rechazar(g.direccion, pedido, "Muy caro")

    pedido.refresh_from_db()
    assert pedido.total == 0
    assert [r.comprometida for r in pedido.renglones.all()] == [D(0)]
    assert [r.cantidad for r in pedidos.propuesta(g.obra, cemex)] == [D("3")]


def test_se_puede_pedir_parte_de_un_renglon_y_el_resto_sigue_por_pedir(g, cemex, robledo):
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "10")
    _cotizar(g, cemex, Precio(g.insumo("MAT-CEM"), D("195")))
    (propuesto,) = pedidos.propuesta(g.obra, cemex)
    assert propuesto.cantidad == D("10")

    pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("4"), propuesto.precio)]
    )

    renglon.refresh_from_db()
    assert (renglon.estado, renglon.cantidad_pedida, renglon.por_pedir) == (
        EstadoDeRenglon.POR_PEDIR,
        D("4"),
        D("6"),
    )
    assert renglon.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA
    assert [r.cantidad for r in pedidos.propuesta(g.obra, cemex)] == [D("6")]
    with pytest.raises(pedidos.PedidoRechazado, match="solo faltan por pedir 6 bulto"):
        pedidos.crear(
            g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D("7"), D("195"))]
        )
    with pytest.raises(requisiciones.RequisicionRechazada, match="pedido en parte"):
        requisiciones.cancelar_renglon(g.residente, renglon, "Ya no")


def test_el_mismo_token_emite_el_pedido_una_sola_vez(g, cemex, robledo):
    """Un doble clic o una recarga repiten el formulario con el mismo token: con 10 por pedir y 4
    pedidos, repetirlo no emite un segundo pedido de 4. El segundo sale con `YaSeEnvio`, con el
    pedido que creó el primero, y el registro común dice que ese formulario ya se envió."""
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "10")
    _cotizar(g, cemex, Precio(g.insumo("MAT-CEM"), D("195")))
    token = uuid.uuid4()
    a_pedir = [pedidos.Renglon(renglon, D("4"), D("195"))]

    primero = pedidos.crear(g.compras, g.obra, cemex, robledo, a_pedir, token=token)
    with pytest.raises(doble_envio.YaSeEnvio) as segundo:
        pedidos.crear(g.compras, g.obra, cemex, robledo, a_pedir, token=token)

    assert segundo.value.registrado == primero.pk
    assert Pedido.objects.count() == 1
    renglon.refresh_from_db()
    assert (renglon.cantidad_pedida, renglon.por_pedir) == (D("4"), D("6"))
    ya = doble_envio.preguntar(token, pedidos.formulario_nuevo(g.obra))
    assert (ya.formulario, ya.registrado) == (pedidos.formulario_nuevo(g.obra), primero.pk)


def test_otro_token_si_crea_otro_pedido(g, cemex, robledo):
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "10")
    _cotizar(g, cemex, Precio(g.insumo("MAT-CEM"), D("195")))
    a_pedir = [pedidos.Renglon(renglon, D("4"), D("195"))]

    folios = [
        pedidos.crear(g.compras, g.obra, cemex, robledo, a_pedir, token=uuid.uuid4()).folio
        for _ in range(2)
    ]

    assert folios == ["CA-1", "CA-2"]
    renglon.refresh_from_db()
    assert renglon.por_pedir == D("2")


def test_en_una_unidad_de_compra_aparta_lo_equivalente_en_la_unidad_de_la_requisicion(
    g, cemento, cemex, robledo
):
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "3")
    _cotizar(g, cemex, Precio(cemento, D("4.10"), kilo))

    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    pedido_de_cemento = pedido.renglones.get()
    assert (pedido_de_cemento.cantidad, pedido_de_cemento.unidad, pedido_de_cemento.factor) == (
        D("150"),
        "kilo",
        D("0.02"),
    )
    assert pedido_de_cemento.cantidad_en_opus == D("3")
    assert pedido.subtotal == D("615.00")
    renglon.refresh_from_db()
    assert renglon.estado == EstadoDeRenglon.PEDIDO


def test_la_cantidad_propuesta_en_la_unidad_de_la_cotizacion_redondea_half_up(
    g, cemento, cemex, robledo
):
    """0.5 bolsita (1 bolsita = 0.3333333333 bulto) son 0.16666666665 bultos: HALF_EVEN daría
    0.1666666666; el valor redondea HALF_UP, como el libro."""
    bolsita = unidades.definir(g.compras, cemento, "bolsita", D("0.3333333333"))
    (renglon,) = _requisitar(g, g.muros(1), "MAT-CEM", "0.5", unidad=bolsita)
    _cotizar(g, cemex, Precio(cemento, D("200")))

    (propuesto,) = pedidos.propuesta(g.obra, cemex)
    assert propuesto.cantidad == D("0.1666666667")

    pedidos.crear(g.compras, g.obra, cemex, robledo, [propuesto])
    renglon.refresh_from_db()
    assert (renglon.estado, renglon.por_pedir) == (EstadoDeRenglon.PEDIDO, D("0"))


def test_un_pedido_junta_renglones_de_varias_requisiciones_y_de_la_bolsa(
    g, cemento, cemex, robledo
):
    primero = _requisitar(g, g.muros(1), "MAT-CEM", "2")
    segundo = _requisitar(g, g.muros(2), "MAT-CEM", "1")
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    _cotizar(g, cemex, Precio(cemento, D("195")), Precio(guantes, D("45")))

    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    assert [(r.origen, r.cantidad) for r in pedido.renglones.all()] == [
        (primero[0], D("2")),
        (segundo[0], D("1")),
        (guantes, D("12")),
    ]
    guantes.refresh_from_db()
    assert guantes.estado == EstadoDeRenglon.PEDIDO
    assert pedido.renglones.get(articulo=guantes).insumo is None


def test_no_mezcla_obras_ni_pide_dos_veces_lo_mismo(g, cemento, cemex, robledo):
    otra = arboleda(obra="Otra obra", sufijo="-otra")
    (ajeno,) = _requisitar(otra, otra.muros(1), "MAT-CEM", "1")
    (propio,) = _requisitar(g, g.muros(1), "MAT-CEM", "2")

    with pytest.raises(pedidos.PedidoRechazado, match="es de otra obra"):
        pedidos.crear(g.compras, g.obra, cemex, robledo, [pedidos.Renglon(ajeno, D(1), D(195))])
    with pytest.raises(pedidos.PedidoRechazado, match="dos veces"):
        pedidos.crear(
            g.compras,
            g.obra,
            cemex,
            robledo,
            [pedidos.Renglon(propio, D(1), D(195)), pedidos.Renglon(propio, D(1), D(195))],
        )
    propio.refresh_from_db()
    assert propio.por_pedir == D("2")


def test_lo_que_vuelve_a_quedar_por_pedir_baja_el_importe_del_pedido(g, cemex, robledo):
    pedido = _pedir_cemento(g, cemex, robledo, cantidad="10")
    renglon = pedido.renglones.get()

    comprometido.regresar([(renglon, D("4"))])

    renglon.refresh_from_db()
    origen = renglon.origen
    assert (renglon.cantidad, renglon.comprometida) == (D("10"), D("6"))
    assert (pedido.subtotal, pedido.total) == (D("1170.00"), D("1357.20"))
    assert (origen.estado, origen.por_pedir) == (EstadoDeRenglon.POR_PEDIR, D("4"))
    assert origen.requisicion.estado == EstadoDeRequisicion.PARCIALMENTE_PEDIDA
    assert [r.cantidad for r in pedidos.propuesta(g.obra, cemex)] == [D("4")]


def test_lo_pedido_contra_la_bolsa_la_compromete_sin_iva_y_avisa_si_la_rebasa(g, cemex, robledo):
    # La bolsa del sintético es de $374.40 (al centavo, de 374.40288).
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("10"))
    _cotizar(g, cemex, Precio(guantes, D("30")))

    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    assert bolsa.de(g.obra).comprometido == D("300.00")
    assert not avisos.bandeja(g.direccion).exists()

    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("1"))
    _cotizar(g, cemex, Precio(casco, D("80")))
    segundo = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    assert bolsa.de(g.obra).rebasada
    assert f"el {segundo}" in avisos.bandeja(g.direccion).get().aviso.texto
    comprometido.regresar([(pedido.renglones.get(), D("5"))])
    pedidos.cancelar(g.compras, segundo, "Ya no")
    assert bolsa.de(g.obra).comprometido == D("150.00")


def test_propone_la_ultima_empresa_usada_con_ese_proveedor(g, admin, robledo, cemex):
    norte = empresas.dar_de_alta(
        admin, "Edificaciones del Norte SA", clave="EN", rfc="EDN020202CD2"
    )
    holcim = proveedores.obtener_o_dar_de_alta(g.compras, "Holcim")
    assert pedidos.empresa_propuesta(cemex) is None

    _requisitar(g, g.muros(1), "MAT-ARE", "1")
    _cotizar(g, holcim, Precio(g.insumo("MAT-ARE"), D("300")))
    pedidos.crear(g.compras, g.obra, holcim, robledo, pedidos.propuesta(g.obra, holcim))
    _pedir_cemento(g, cemex, robledo)
    _pedir_cemento(g, cemex, norte)

    assert pedidos.empresa_propuesta(cemex) == norte  # la del último, no la del primero
    # La de su proveedor, no la del último pedido de todos (Cemex con Edificaciones del Norte).
    assert pedidos.empresa_propuesta(holcim) == robledo


def test_con_una_sola_empresa_la_propone(g, robledo, cemex):
    assert pedidos.empresa_propuesta(cemex) == robledo


def _texto_del_pdf(contenido: bytes) -> str:
    lector = PdfReader(io.BytesIO(contenido))
    return "\n".join(pagina.extract_text() for pagina in lector.pages)


def test_el_pedido_emitido_sale_como_pdf_con_empresa_proveedor_renglones_e_importes(
    g, admin, cemex, cemento
):
    empresa = empresas.dar_de_alta(
        admin,
        "Constructora Robledo SA de CV",
        clave="CA",
        rfc="caa010101ab1",
        domicilio="Av. Siempre Viva 742, Durango",
    )
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    _requisitar(g, g.muros(1), "MAT-CEM", "3")
    _cotizar(g, cemex, Precio(cemento, D("195")), Precio(guantes, D("45.5")))
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        empresa,
        pedidos.propuesta(g.obra, cemex),
        condiciones="Entrega en obra, lunes a viernes",
    )

    contenido = pedidos.pdf(pedido)
    texto = _texto_del_pdf(contenido)

    assert PdfReader(io.BytesIO(contenido)).metadata.title == "Pedido CA-1"
    for esperado in (
        "PEDIDO",
        "CA-1",
        "Constructora Robledo SA de CV",
        "CAA010101AB1",
        "Cemex",
        "Bosques Arboleda",
        cemento.descripcion,
        "R-1",
        "Guantes de carnaza",
        "B-1",
        "585.00",
        "546.00",
        "1,131.00",
        "180.96",
        "1,311.96",
        "Entrega en obra, lunes a viernes",
    ):
        assert esperado in texto, esperado


def test_el_pdf_de_un_pedido_cancelado_dice_bien_visible_que_esta_cancelado(g, cemex, robledo):
    pedido = _pedir_cemento(g, cemex, robledo, cantidad="3")
    # Emitido, sin recuadro de anulado: pintado sin mirar el estado, diría «PEDIDO EMITIDO».
    texto = _texto_del_pdf(pedidos.pdf(pedido))
    for ausente in ("CANCELADO", "PEDIDO EMITIDO", "ya no es vigente"):
        assert ausente not in texto, ausente

    pedidos.cancelar(g.compras, pedido, "El proveedor no surte")

    texto = _texto_del_pdf(pedidos.pdf(pedido))
    for esperado in (
        "CA-1",
        "PEDIDO CANCELADO",
        "ya no es vigente",
        "El proveedor no surte",
        "678.60",
    ):
        assert esperado in texto, esperado


def test_un_pedido_por_autorizar_no_sale_como_pdf(g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    with pytest.raises(pedidos.PedidoRechazado, match="no se ha emitido"):
        pedidos.pdf(pedido)


def test_el_correo_al_proveedor_queda_listo_con_el_pdf_si_tiene_correo(g, cemex, robledo):
    pedido = _pedir_cemento(g, cemex, robledo)
    assert pedidos.correo(pedido) is None

    proveedores.cambiar(g.compras, cemex, "Cemex", correo="ventas@cemex.example")
    pedido.refresh_from_db()
    mensaje = pedidos.correo(pedido)

    assert mensaje.to == ["ventas@cemex.example"]
    assert "CA-1" in mensaje.subject
    ((nombre, contenido, tipo),) = mensaje.attachments
    assert (nombre, tipo) == ("pedido-CA-1.pdf", "application/pdf")
    assert PdfReader(io.BytesIO(contenido)).metadata.title == "Pedido CA-1"
    assert "CA-1" in _texto_del_pdf(contenido)


def test_la_migracion_deja_en_cero_los_pedidos_que_ya_estaban_cancelados_o_rechazados(
    g, cemex, robledo
):
    import importlib

    from django.apps import apps

    from compras.models import RenglonDePedido

    migracion = importlib.import_module(
        "compras.migrations.0011_pedidos_cancelados_sin_comprometer"
    )

    def volver_a_pedir():
        return pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))

    # Los mismos 3 bultos: se rechazan, se vuelven a pedir y se cancelan, y se piden otra vez.
    rechazado = _sobre_el_umbral(g, g.compras, cemex, robledo)
    pedidos.rechazar(g.direccion, rechazado, "Muy caro")
    g.obra.umbral_de_autorizacion = D("100000")
    g.obra.save()
    cancelado = volver_a_pedir()
    pedidos.cancelar(g.compras, cancelado, "Ya no")
    vigente = volver_a_pedir()
    comprometido.regresar([(vigente.renglones.get(), D("1"))])
    # Como quedaban antes de la corrección: cancelados y rechazados seguían comprometidos.
    RenglonDePedido.objects.filter(pedido__in=[rechazado, cancelado]).update(regresada=0)
    assert cancelado.total == D("678.60")

    migracion.regresar_lo_cancelado(apps, None)

    assert [(p.total, p.renglones.get().regresada) for p in (rechazado, cancelado, vigente)] == [
        (D(0), D("3")),
        (D(0), D("3")),
        (D("452.40"), D("1")),
    ]


# El aviso al autor del pedido autorizado o rechazado (#822): la liga al pedido, solo a quien abre
# Pedidos. Compras y compras-2 crean cada uno un pedido a Cemex sobre el umbral, por Constructora
# Robledo; los dos esperan autorización.

RESOLVER_PEDIDO = {
    "autorizar": (pedidos.autorizar, "direccion autorizó el pedido {folio} a Cemex."),
    "rechazar": (
        lambda quien, pedido: pedidos.rechazar(quien, pedido, "Precio alto"),
        "direccion rechazó el pedido a Cemex: Precio alto",
    ),
}


def _el_mas_nuevo(usuario):
    aviso = avisos.bandeja(usuario).first().aviso
    return aviso.texto, aviso.enlace


@pytest.mark.parametrize("resolver", RESOLVER_PEDIDO)
@pytest.mark.parametrize(
    "le_dejan, con_liga", [(Accion.VER_PAGOS, False), (Accion.AUTORIZAR_PEDIDOS, True)]
)
def test_el_pedido_resuelto_liga_al_pedido_solo_a_quien_abre_pedidos(
    client, g, admin, cemex, robledo, resolver, le_dejan, con_liga
):
    compras_2 = crear_usuario("compras-2")
    asignar(compras_2, "compras", g.obra)
    del_1 = _sobre_el_umbral(g, g.compras, cemex, robledo)
    del_2 = _sobre_el_umbral(g, compras_2, cemex, robledo)
    le_cambian_el_rol(admin, g.compras, g.obra, "compras", le_dejan)
    resolver_pedido, texto = RESOLVER_PEDIDO[resolver]

    for pedido in (del_1, del_2):  # primero el de compras, después el de compras-2
        resolver_pedido(g.direccion, pedido)

    # El más nuevo de cada bandeja (la segunda requisición rebasa el saldo y también les avisa).
    liga_1, liga_2 = (reverse("compras:pedido", args=[p.pk]) for p in (del_1, del_2))
    assert _el_mas_nuevo(g.compras) == (texto.format(folio="CA-1"), liga_1 if con_liga else "")
    client.force_login(g.compras)
    assert client.get(liga_1).status_code == (200 if con_liga else 403)
    # Control: compras-2 sigue con su rol y recibe el suyo con la liga, que abre.
    assert _el_mas_nuevo(compras_2) == (texto.format(folio="CA-2"), liga_2)
    client.force_login(compras_2)
    assert client.get(liga_2).status_code == 200


# El aviso a quienes autorizan pedidos (#823) pasa la pregunta de Pedidos: con los roles de serie,
# dirección la abre y lo recibe con la liga al pedido, como hoy.


def test_el_pedido_por_autorizar_llega_a_direccion_con_la_liga_al_pedido(client, g, cemex, robledo):
    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    liga = reverse("compras:pedido", args=[pedido.pk])
    por_autorizar = [
        (r.aviso.texto, r.aviso.enlace)
        for r in avisos.bandeja(g.direccion)
        if "por autorizar" in r.aviso.texto
    ]
    assert por_autorizar == [
        (
            "Hay un pedido a Cemex por autorizar (de compras): rebasa el umbral de la obra.",
            liga,
        )
    ]
    client.force_login(g.direccion)
    assert client.get(liga).status_code == 200


def test_el_pedido_por_autorizar_liga_a_quien_solo_autoriza_pedidos(
    client, g, admin, cemex, robledo
):
    """La pregunta es la de Pedidos y no otra de Compras: dirección las abre todas y no las
    distingue; un rol a la medida que solo autoriza pedidos abre el pedido y no la bolsa."""
    autoriza = con_rol(admin, crear_usuario("autoriza"), g.obra, Accion.AUTORIZAR_PEDIDOS)

    pedido = _sobre_el_umbral(g, g.compras, cemex, robledo)

    liga = reverse("compras:pedido", args=[pedido.pk])
    por_autorizar = [
        (r.aviso.texto, r.aviso.enlace)
        for r in avisos.bandeja(autoriza)
        if "por autorizar" in r.aviso.texto
    ]
    assert por_autorizar == [
        (
            "Hay un pedido a Cemex por autorizar (de compras): rebasa el umbral de la obra.",
            liga,
        )
    ]
    client.force_login(autoriza)
    assert client.get(liga).status_code == 200
    assert client.get(reverse("compras:bolsa", args=[g.obra.pk])).status_code == 403
