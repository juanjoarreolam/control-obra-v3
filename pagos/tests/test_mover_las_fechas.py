"""Contabilidad mueve la fecha de vencimiento y la programada de lo por pagar (#47): cada
documento guarda las fechas que le pusieron, con quién y cuándo; sin vencimiento puesto vale el
calculado, y sin programada puesta, la programada es el vencimiento vigente. A lo por facturar solo
se le pone la programada. Las fechas son del documento. Mover una fecha no cambia el saldo, y solo
la mueve quien tiene «Registrar pagos» en la obra del documento, también llamando directo a
`pagos.fechas`.

Los datos son los de #44 (`pagos.tests.casos_de_las_fechas`): hoy es el miércoles 4 nov de 2026,
y CA-1 tiene 30 días de crédito.

| Documento                   | Obra     | Vence (calculado)           |
|-----------------------------|----------|-----------------------------|
| Factura Fa (F1)             | Arboleda | 31 oct                      |
| Factura Fd (F4)             | Arboleda | 19 nov                      |
| Lo por facturar de CA-1     | Arboleda | —                           |
| Estimación 2 de C-1         | Arboleda | 1 oct (de antes de Pagos)   |
| Anticipo A2 de C-1          | Arboleda | 10 nov                      |
| Lo por facturar de CI-1     | Cumbres  | —                           |
"""

from decimal import Decimal as D

import pytest
from django.utils import timezone

from cfdi.memoria import CANCELADO
from compras import facturas, pedidos
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.cfdis import factura_por
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_usuario
from pagos import fechas, lo_por_pagar
from pagos.lo_por_pagar import Color
from pagos.tests.casos_de_las_fechas import HOY, Fechas, dia
from subcontratos.models import (
    AnticipoDelContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
)
from tests.a_la_hora import a_las

pytestmark = pytest.mark.django_db

VENCIDO, ESTA_SEMANA, LA_PROXIMA, DESPUES = (
    Color.VENCIDO,
    Color.ESTA_SEMANA,
    Color.LA_PROXIMA,
    Color.DESPUES,
)


@pytest.fixture
def c(archivos_en_memoria):
    return Fechas(archivos_en_memoria)


def _renglones(c, quien=None) -> dict:
    """Los renglones de lo por pagar de `quien` (contabilidad) hoy, por su nombre."""
    lectura = lo_por_pagar.de(quien or c.contabilidad, HOY)
    renglones = {c.nombre(r): r for r in lectura.renglones}
    assert len(renglones) == len(lectura.renglones)
    return renglones


def _de(c, nombre: str) -> tuple:
    """El vencimiento, la programada y el color del renglón `nombre`."""
    renglon = _renglones(c)[nombre]
    return renglon.vence, renglon.programada, renglon.color


# Mover el vencimiento cambia si el documento está vencido, y la programada lo sigue mientras no
# la muevan.


def test_fa_vencida_el_31_oct_movida_al_20_nov_deja_de_estar_vencida_y_sale_despues(c):
    assert _de(c, "Fa") == (dia(10, 31), dia(10, 31), VENCIDO)  # antes

    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))

    assert _de(c, "Fa") == (dia(11, 20), dia(11, 20), DESPUES)


def test_la_estimacion_2_de_antes_de_pagos_movida_al_12_nov_sale_la_proxima(c):
    assert _de(c, "Estimación 2") == (dia(10, 1), dia(10, 1), VENCIDO)  # antes

    fechas.mover_vencimiento(c.contabilidad, c.e2, dia(11, 12))

    assert _de(c, "Estimación 2") == (dia(11, 12), dia(11, 12), LA_PROXIMA)


def test_a2_movido_al_6_nov_sale_esta_semana(c):
    assert _de(c, "A2") == (dia(11, 10), dia(11, 10), LA_PROXIMA)  # antes

    fechas.mover_vencimiento(c.contabilidad, c.a2, dia(11, 6))

    assert _de(c, "A2") == (dia(11, 6), dia(11, 6), ESTA_SEMANA)


def test_el_saldo_de_fa_es_el_mismo_antes_y_despues_de_moverla(c):
    antes = _renglones(c)["Fa"].saldo

    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))

    assert antes == _renglones(c)["Fa"].saldo == 1160


# Mover la programada no toca el vencimiento.


def test_fd_programada_al_6_nov_sale_esta_semana_y_sigue_venciendo_el_19_nov(c):
    assert _de(c, "Fd") == (dia(11, 19), dia(11, 19), DESPUES)  # antes

    fechas.mover_programada(c.contabilidad, c.fd, dia(11, 6))

    assert _de(c, "Fd") == (dia(11, 19), dia(11, 6), ESTA_SEMANA)


def test_fd_programada_al_30_oct_que_ya_paso_pero_aun_no_vence_sale_esta_semana_no_vencida(c):
    fechas.mover_programada(c.contabilidad, c.fd, dia(10, 30))

    assert _de(c, "Fd") == (dia(11, 19), dia(10, 30), ESTA_SEMANA)


def test_fa_programada_al_20_nov_sin_mover_su_vencimiento_sigue_vencida(c):
    fechas.mover_programada(c.contabilidad, c.fa, dia(11, 20))

    assert _de(c, "Fa") == (dia(10, 31), dia(11, 20), VENCIDO)


def test_fd_programada_al_6_nov_y_despues_vencida_al_25_nov_sigue_programada_el_6_nov(c):
    fechas.mover_programada(c.contabilidad, c.fd, dia(11, 6))
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))

    assert _de(c, "Fd") == (dia(11, 25), dia(11, 6), ESTA_SEMANA)


def test_fd_con_solo_el_vencimiento_movido_al_25_nov_queda_programada_el_25_nov(c):
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))

    assert _de(c, "Fd") == (dia(11, 25), dia(11, 25), DESPUES)


# A lo por facturar solo se le pone fecha programada, y nunca está vencido.


def test_lo_por_facturar_de_ca1_programado_al_12_nov_sale_la_proxima(c):
    assert _de(c, "Por facturar CA-1") == (None, None, DESPUES)  # antes

    fechas.mover_programada(c.contabilidad, c.ca1, dia(11, 12))

    assert _de(c, "Por facturar CA-1") == (None, dia(11, 12), LA_PROXIMA)


def test_lo_por_facturar_de_ca1_programado_al_30_oct_sale_esta_semana_no_vencido(c):
    fechas.mover_programada(c.contabilidad, c.ca1, dia(10, 30))

    assert _de(c, "Por facturar CA-1") == (None, dia(10, 30), ESTA_SEMANA)


def test_a_lo_por_facturar_no_se_le_pone_fecha_de_vencimiento(c):
    with pytest.raises(fechas.FechaRechazada, match="Lo por facturar no tiene fecha de venc"):
        fechas.mover_vencimiento(c.contabilidad, c.ca1, dia(10, 30))

    assert _de(c, "Por facturar CA-1") == (None, None, DESPUES)
    assert fechas.de(c.ca1).vencimiento_puesto is None
    # Control: a la factura Fd del mismo pedido sí.
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(10, 30))
    assert _de(c, "Fd")[0] == dia(10, 30)


# Las fechas movidas son del documento.


def test_fd_desligada_pierde_sus_fechas_movidas_y_ligada_otra_vez_vence_el_19_nov(c):
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))
    fechas.mover_programada(c.contabilidad, c.fd, dia(11, 6))
    assert _de(c, "Fd")[:2] == (dia(11, 25), dia(11, 6))  # control: movidas

    facturas.desligar(c.g.compras, c.fd, c.ca1)
    assert "Fd" not in _renglones(c)
    facturas.ligar(c.g.compras, c.fd, c.ca1)

    assert _de(c, "Fd") == (dia(11, 19), dia(11, 19), DESPUES)


def test_cancelar_el_pedido_borra_las_fechas_movidas_de_sus_facturas(c):
    """El tercer lugar que desliga una factura: cancelar su pedido la deja por ligar."""
    fechas.mover_vencimiento(c.contabilidad, c.ga, dia(11, 25))
    fechas.mover_programada(c.contabilidad, c.ga, dia(11, 6))

    pedidos.cancelar(c.g.compras, c.ca2, "Ya no se necesita")

    ga = Comprobante.objects.get(pk=c.ga.pk)
    assert ga.situacion == SituacionDeLaFactura.POR_LIGAR
    assert (fechas.de(ga).vencimiento_puesto, fechas.de(ga).programada_puesta) == (None, None)


def _sustituta_de_fd(c):
    """Fd2, del 25 oct, que sustituye a Fd: se liga sola a CA-1."""
    xml = factura_por(
        13, "200.00", "32.00", fecha="2026-10-25T12:00:00", relaciona=(("04", c.fd.uuid),)
    )
    assert b'Serie="A"' in xml
    (subida,) = facturas.subir(c.admin, [("F13.xml", xml.replace(b'Serie="A"', b'Serie="F"'))])
    fd2 = Comprobante.objects.get(pk=subida.comprobante.pk)
    assert (fd2.situacion, fd2.pedido) == (SituacionDeLaFactura.LIGADA, c.ca1)
    c._nombres[("factura", fd2.pk)] = "Fd2"
    return fd2


def test_fd2_que_sustituye_a_fd_arranca_con_sus_fechas_y_no_hereda_el_25_nov(c):
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))

    _sustituta_de_fd(c)

    renglones = _renglones(c)
    assert "Fd" not in renglones
    fd2 = renglones["Fd2"]
    assert (fd2.vence, fd2.programada) == (dia(11, 24), dia(11, 24))


def test_si_el_sat_cancela_fd2_fd_vuelve_a_contar_y_vence_otra_vez_el_25_nov(c, sat_en_memoria):
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))
    fd2 = _sustituta_de_fd(c)
    assert "Fd" not in _renglones(c)  # control: sustituida

    sat_en_memoria.responder(fd2.uuid, CANCELADO)
    facturas.revisar_estatus([fd2])

    renglones = _renglones(c)
    assert "Fd2" not in renglones
    assert (renglones["Fd"].vence, renglones["Fd"].programada) == (dia(11, 25), dia(11, 25))


# La app guarda quién movió cada fecha y cuándo.


def test_queda_guardado_que_contabilidad_movio_el_vencimiento_de_fa_el_4_nov(c, time_machine):
    a_las(time_machine, HOY, 23, 30)  # 05:30 del 5 nov en UTC

    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))

    puesto = fechas.de(Comprobante.objects.get(pk=c.fa.pk)).vencimiento_puesto
    assert (puesto.fecha, puesto.por, timezone.localdate(puesto.en)) == (
        dia(11, 20),
        c.contabilidad,
        HOY,
    )


def test_queda_guardado_quien_movio_la_programada_y_cuando_aparte_del_vencimiento(c, time_machine):
    otro = con_rol(c.admin, crear_usuario("otra-contabilidad"), None, Accion.REGISTRAR_PAGOS)
    a_las(time_machine, dia(11, 3))
    fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))
    a_las(time_machine, HOY)
    fechas.mover_programada(otro, c.fd, dia(11, 6))

    de_fd = fechas.de(Comprobante.objects.get(pk=c.fd.pk))
    puesto, puesta = de_fd.vencimiento_puesto, de_fd.programada_puesta
    assert (puesto.por, timezone.localdate(puesto.en)) == (c.contabilidad, dia(11, 3))
    assert (puesta.fecha, puesta.por, timezone.localdate(puesta.en)) == (dia(11, 6), otro, HOY)
    assert de_fd.calculado == dia(11, 19)


def _movio(quien) -> list[tuple[str, dict]]:
    """Lo que el historial de cambios dice que movió `quien`, en orden."""
    suyos = Cambio.objects.filter(quien=quien, descripcion__startswith="Movió").order_by("pk")
    return [(cambio.descripcion, cambio.detalle) for cambio in suyos]


def test_cada_fecha_movida_queda_en_el_historial_de_cambios_con_su_documento(c):
    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))
    fechas.mover_programada(c.contabilidad, c.ca1, dia(11, 12))
    fechas.mover_programada(c.contabilidad, c.e2, dia(11, 6))
    fechas.mover_vencimiento(c.contabilidad, c.a2, dia(11, 13))

    assert _movio(c.contabilidad) == [
        (
            "Movió la fecha de vencimiento de la factura F1 del pedido CA-1 de Arboleda al "
            "20/11/2026.",
            {"documento": "Comprobante", "pk": c.fa.pk, "vencimiento_puesto": "2026-11-20"},
        ),
        (
            "Movió la fecha programada de lo por facturar del pedido CA-1 de Arboleda al "
            "12/11/2026.",
            {"documento": "Pedido", "pk": c.ca1.pk, "por_facturar_programada": "2026-11-12"},
        ),
        (
            "Movió la fecha programada de la estimación 2 del contrato C-1 de Arboleda al "
            "06/11/2026.",
            {
                "documento": "EstimacionDeSubcontrato",
                "pk": c.e2.pk,
                "programada_puesta": "2026-11-06",
            },
        ),
        (
            "Movió la fecha de vencimiento de el anticipo del 10/11/2026 del contrato C-1 de "
            "Arboleda al 13/11/2026.",
            {
                "documento": "AnticipoDelContrato",
                "pk": c.a2.pk,
                "vencimiento_puesto": "2026-11-13",
            },
        ),
    ]


def test_una_fecha_rechazada_no_deja_nada_en_el_historial_de_cambios(c):
    with pytest.raises(fechas.FechaRechazada):
        fechas.mover_vencimiento(c.direccion, c.fa, dia(11, 20))
    with pytest.raises(fechas.FechaRechazada):
        fechas.mover_vencimiento(c.contabilidad, c.ca1, dia(11, 20))

    assert not Cambio.objects.filter(descripcion__startswith="Movió").exists()
    # Control: la que sí se mueve queda.
    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))
    assert len(_movio(c.contabilidad)) == 1


# Solo quien tiene «Registrar pagos» en la obra del documento mueve sus fechas, también llamando
# directo a la función.


def test_direccion_con_ver_pagos_no_mueve_fa_y_fa_sigue_vencida(c):
    with pytest.raises(fechas.FechaRechazada, match="No puedes mover las fechas"):
        fechas.mover_vencimiento(c.direccion, c.fa, dia(11, 20))
    with pytest.raises(fechas.FechaRechazada, match="No puedes mover las fechas"):
        fechas.mover_programada(c.direccion, c.fa, dia(11, 20))

    assert _de(c, "Fa") == (dia(10, 31), dia(10, 31), VENCIDO)
    # Control: contabilidad sí la mueve.
    fechas.mover_vencimiento(c.contabilidad, c.fa, dia(11, 20))
    assert _de(c, "Fa")[2] == DESPUES


@pytest.mark.parametrize(
    ("cual", "nombre"), [("e2", "Estimación 2"), ("a2", "A2")], ids=["la-estimacion", "el-anticipo"]
)
def test_direccion_con_ver_pagos_no_mueve_las_fechas_de_la_estimacion_2_ni_las_de_a2(
    c, cual, nombre
):
    documento, antes = getattr(c, cual), _de(c, nombre)

    with pytest.raises(fechas.FechaRechazada, match="No puedes mover las fechas"):
        fechas.mover_vencimiento(c.direccion, documento, dia(11, 20))
    with pytest.raises(fechas.FechaRechazada, match="No puedes mover las fechas"):
        fechas.mover_programada(c.direccion, documento, dia(11, 20))

    assert _de(c, nombre) == antes
    # Control: contabilidad sí las mueve.
    fechas.mover_vencimiento(c.contabilidad, documento, dia(11, 20))
    assert _de(c, nombre)[:2] == (dia(11, 20), dia(11, 20))


@pytest.fixture
def otro(c):
    """El otro usuario de contabilidad: «Registrar pagos» en Arboleda y solo «Ver pagos» en
    Cumbres, con ver costos en las dos."""
    usuario = con_rol(
        c.admin,
        crear_usuario("otra-contabilidad"),
        c.arboleda,
        Accion.REGISTRAR_PAGOS,
        Accion.VER_COSTOS,
    )
    return con_rol(c.admin, usuario, c.cumbres, Accion.VER_PAGOS, Accion.VER_COSTOS)


def test_el_otro_de_contabilidad_no_programa_lo_por_facturar_de_ci1_en_cumbres(c, otro):
    assert "Por facturar CI-1" in _renglones(c, otro)  # lo ve en Pagos

    with pytest.raises(fechas.FechaRechazada, match="No puedes mover las fechas"):
        fechas.mover_programada(otro, c.ci1, dia(11, 12))

    assert _renglones(c, otro)["Por facturar CI-1"].programada is None


def test_el_otro_de_contabilidad_si_programa_lo_por_facturar_de_ca1_en_arboleda(c, otro):
    fechas.mover_programada(otro, c.ca1, dia(11, 12))

    assert _renglones(c, otro)["Por facturar CA-1"].programada == dia(11, 12)


def test_las_fechas_de_un_documento_que_no_esta_por_pagar_no_se_mueven(c):
    facturas.desligar(c.g.compras, c.fd, c.ca1)
    with pytest.raises(fechas.FechaRechazada, match="no está ligada a un pedido"):
        fechas.mover_vencimiento(c.contabilidad, c.fd, dia(11, 25))
    pedidos.cancelar(c.g.compras, c.ca2, "Ya no se necesita")
    with pytest.raises(fechas.FechaRechazada, match="no está por pagar: está cancelado"):
        fechas.mover_programada(c.contabilidad, c.ca2, dia(11, 25))
    # Control: el de CA-1, emitido, sí.
    fechas.mover_programada(c.contabilidad, c.ca1, dia(11, 25))


def _puestas(documento) -> tuple:
    """Las fechas que le pusieron al documento, como quedaron en la base."""
    guardado = type(documento).objects.get(pk=documento.pk)
    return guardado.vencimiento_puesto, guardado.programada_puesta


def test_las_fechas_de_una_estimacion_sin_autorizar_no_se_mueven(c):
    por_autorizar = c._estimacion(3, liquido="2030", autorizada=(dia(11, 3), 12, 0))
    EstimacionDeSubcontrato.objects.filter(pk=por_autorizar.pk).update(
        estado=EstadoDeEstimacion.POR_AUTORIZAR, autorizada_por=None, autorizada_en=None
    )

    with pytest.raises(fechas.FechaRechazada, match="no está autorizada: no está por pagar"):
        fechas.mover_vencimiento(c.contabilidad, por_autorizar, dia(11, 25))
    with pytest.raises(fechas.FechaRechazada, match="no está autorizada: no está por pagar"):
        fechas.mover_programada(c.contabilidad, por_autorizar, dia(11, 25))

    assert _puestas(por_autorizar) == (None, None)
    # Control: las de la estimación 2 del mismo contrato, autorizada, sí.
    fechas.mover_vencimiento(c.contabilidad, c.e2, dia(11, 25))
    assert _puestas(c.e2) == (dia(11, 25), None)


@pytest.mark.parametrize("mover", [fechas.mover_vencimiento, fechas.mover_programada])
def test_lo_que_no_es_un_documento_de_lo_por_pagar_se_rechaza(c, mover):
    with pytest.raises(fechas.FechaRechazada, match="Solo se mueven las fechas de una factura"):
        mover(c.contabilidad, c.arboleda, dia(11, 25))

    assert not Cambio.objects.filter(descripcion__startswith="Movió").exists()
    # Control: las de Fd, una factura, sí, con su cambio.
    mover(c.contabilidad, c.fd, dia(11, 25))
    assert Cambio.objects.filter(descripcion__startswith="Movió").count() == 1


def test_las_fechas_del_anticipo_de_un_contrato_sin_autorizar_no_se_mueven(c):
    c2 = c.otro_contrato(c.arboleda, 2, autorizado=False)
    anticipo = AnticipoDelContrato.objects.create(contrato=c2, monto=D("20000"), fecha=dia(11, 10))

    with pytest.raises(fechas.FechaRechazada, match="no está autorizado: su anticipo no está"):
        fechas.mover_vencimiento(c.contabilidad, anticipo, dia(11, 25))
    with pytest.raises(fechas.FechaRechazada, match="no está autorizado: su anticipo no está"):
        fechas.mover_programada(c.contabilidad, anticipo, dia(11, 25))

    assert _puestas(anticipo) == (None, None)
    # Control: las de A2, del C-1 autorizado, sí.
    fechas.mover_programada(c.contabilidad, c.a2, dia(11, 25))
    assert _puestas(c.a2) == (None, dia(11, 25))
