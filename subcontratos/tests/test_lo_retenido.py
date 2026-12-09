"""Lo retenido por obra (spec #3, ticket #14): por contrato con contratista y por retención, lo
retenido, lo devuelto y lo por devolver, con el total por contratista y el de la obra; cuentan lo
de la fecha de alta y las estimaciones autorizadas, no las por autorizar ni el borrador. Por la
consulta (`retenido.de_los_contratos`), con los contratos de una obra; la de varias obras y su
pantalla, en Pagos, las prueban `pagos/tests/test_lo_retenido.py` y
`pagos/tests/test_pantalla_de_lo_retenido.py`.

Datos del ticket: el contratista A (Block y Acabados del Norte) con el C-1, un subcontrato con IVA
de 16 %: «Fondo de garantía» de 5 % con $3,000.00 a la fecha de alta y «Vicios ocultos» de 2 %;
su Estimación 1, autorizada, retiene $617.28 de Fondo y $246.91 de Vicios, y su Estimación 2,
autorizada, solo devuelve $1,000.00 de Fondo. El contratista B (Herrería Hermanos Soto) con el
C-2, un destajo sin IVA con «Fondo de garantía» de 5 %: su Estimación 1, autorizada, retiene
$400.00; la 2, por autorizar, $300.00; o, en su lugar, el borrador lleva $500.00."""

import datetime
from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from subcontratos import caratula, estimaciones, retenido
from subcontratos.contratos import RetencionDelAlta
from subcontratos.models import ContratoConContratista, DevolucionDeRetencion, EstadoDeEstimacion
from subcontratos.tests.utiles import (
    BLOCK,
    FONDO,
    HERRERIA,
    VICIOS,
    a_mediodia,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


def _dia(dia: int) -> datetime.date:
    return datetime.date(2026, 10, dia)


@pytest.fixture
def capturar(obra, residente, muros, archivos_en_memoria):
    """La `posicion` del `edificio` al `paso`, con foto."""

    def a(posicion: str, edificio: int, paso: int):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros[posicion], edificio),
            paso,
            maistro=el_maistro(obra),
        )

    return a


@pytest.fixture
def con_autorizadas(obra, control, direccion, muros, capturar, time_machine):
    """El C-1 y el C-2 de los datos, con sus estimaciones autorizadas: el C-1 con las dos y el C-2
    con la 1. El C-2 trae «Muro PB» a $8,000.00, «Muro N1» a $6,000.00 y «Muro N2» a $10,000.00
    en el Edificio 2; su Estimación 1 es la de «Muro PB»."""
    a_mediodia(time_machine, 6)
    retenciones = [RetencionDelAlta(FONDO, D("5"), D("3000")), RetencionDelAlta(VICIOS, D("2"))]
    c1 = contrato(obra, control, BLOCK, retenciones=retenciones)
    autorizado(con_alcance(c1, muros["Muro PB"], D("12345.67"), 1), control, direccion)
    c2 = contrato(
        obra,
        control,
        HERRERIA,
        tipo="destajo",
        iva=D("0"),
        retenciones=[RetencionDelAlta(FONDO, D("5"))],
    )
    for posicion, precio in (("Muro PB", "8000"), ("Muro N1", "6000"), ("Muro N2", "10000")):
        con_alcance(c2, muros[posicion], D(precio), 2)
    autorizado(c2, control, direccion)
    capturar("Muro PB", 1, 100)
    capturar("Muro PB", 2, 100)
    estimacion_autorizada(c1, control, direccion)
    estimaciones.cambiar_periodo(c2, inicio=_dia(6), fin=_dia(6))
    estimacion_autorizada(c2, control, direccion)

    a_mediodia(time_machine, 8)
    estimaciones.agregar_devolucion(c1, c1.retenciones.get(nombre=FONDO), monto=D("1000"))
    estimacion_autorizada(c1, control, direccion)
    return c1, c2


@pytest.fixture
def los_datos(con_autorizadas, control, capturar):
    """Los datos del ticket: además, la Estimación 2 del C-2, por autorizar, retiene $300.00 de
    «Muro N1»."""
    _, c2 = con_autorizadas
    capturar("Muro N1", 2, 100)
    estimaciones.cambiar_periodo(c2, inicio=_dia(7), fin=_dia(8))
    estimaciones.enviar(control, c2)
    return con_autorizadas


def _de_la_obra(obra):
    """Lo retenido de los contratos de la obra: su única obra en la lectura."""
    (de_la_obra,) = retenido.de_los_contratos(
        ContratoConContratista.objects.filter(obra=obra)
    ).obras
    assert de_la_obra.obra == obra
    return de_la_obra


def _filas(lo_retenido) -> list[tuple[str, str, str, D, D, D]]:
    return [
        (
            del_contratista.contratista.nombre,
            del_contrato.contrato.folio,
            renglon.saldo.retencion.nombre,
            renglon.saldo.retenido,
            renglon.saldo.devuelto,
            renglon.saldo.por_devolver,
        )
        for del_contratista in lo_retenido.contratistas
        for del_contrato in del_contratista.contratos
        for renglon in del_contrato.renglones
    ]


def _totales(lo_retenido) -> dict[str, D]:
    return {
        del_contratista.contratista.nombre: del_contratista.total.por_devolver
        for del_contratista in lo_retenido.contratistas
    }


# La consulta.


def test_cada_fila_da_lo_retenido_lo_devuelto_y_lo_por_devolver(obra, los_datos):
    assert _filas(_de_la_obra(obra)) == [
        (BLOCK, "C-1", FONDO, D("3617.28"), D("1000.00"), D("2617.28")),
        (BLOCK, "C-1", VICIOS, D("246.91"), D("0.00"), D("246.91")),
        (HERRERIA, "C-2", FONDO, D("400.00"), D("0.00"), D("400.00")),
    ]


def test_da_el_total_por_contratista_y_el_de_la_obra(obra, los_datos):
    lo_retenido = _de_la_obra(obra)

    assert _totales(lo_retenido) == {BLOCK: D("2864.19"), HERRERIA: D("400.00")}
    (de_a, _) = lo_retenido.contratistas
    assert (de_a.total.retenido, de_a.total.devuelto) == (D("3864.19"), D("1000.00"))
    total = lo_retenido.total
    assert (total.retenido, total.devuelto, total.por_devolver) == (
        D("4264.19"),
        D("1000.00"),
        D("3264.19"),
    )


def test_lo_por_autorizar_no_suma(obra, los_datos):
    _, c2 = los_datos
    por_autorizar = c2.estimaciones.get(estado=EstadoDeEstimacion.POR_AUTORIZAR)
    # Control: la por autorizar sí retiene sus $300.00.
    assert estimaciones.de(por_autorizar).caratula.actual.retenido == D("300.00")

    (fondo_de_b,) = [f for f in _filas(_de_la_obra(obra)) if f[0] == HERRERIA]

    assert fondo_de_b[3:] == (D("400.00"), D("0.00"), D("400.00"))


def test_el_borrador_no_suma(obra, con_autorizadas, capturar):
    _, c2 = con_autorizadas
    fondo = c2.retenciones.get(nombre=FONDO)
    capturar("Muro N2", 2, 100)
    estimaciones.sobrescribir_retencion(c2, fondo, monto=D("500"), motivo="Lo pactado")
    estimaciones.agregar_devolucion(c2, fondo, monto=D("100"))
    # Control: el borrador sí retiene sus $500.00 y devuelve $100.00.
    borrador = estimaciones.borrador(c2).caratula.actual
    assert (borrador.retenido, borrador.devuelto) == (D("500.00"), D("100.00"))

    lo_retenido = _de_la_obra(obra)

    assert _filas(lo_retenido)[-1] == (HERRERIA, "C-2", FONDO, D("400.00"), D("0.00"), D("400.00"))
    assert lo_retenido.total.por_devolver == D("3264.19")


@pytest.fixture
def c1_de_otra_obra(otra_obra, direccion):
    """El C-1 de otra obra, de Block y Acabados del Norte, autorizado: «Fondo de garantía» de 5 %
    con $999.00 retenidos a la fecha de alta."""
    de_valle, control, muros = otra_obra
    ajeno = contrato(
        de_valle, control, BLOCK, retenciones=[RetencionDelAlta(FONDO, D("5"), D("999"))]
    )
    con_alcance(ajeno, muros["Muro PB"], D("1000"), 1)
    return autorizado(ajeno, control, direccion)


def test_no_entran_contratos_de_otra_obra(obra, los_datos, c1_de_otra_obra):
    filas = _filas(_de_la_obra(obra))

    assert [f[1:3] for f in filas] == [("C-1", FONDO), ("C-1", VICIOS), ("C-2", FONDO)]
    assert D("999.00") not in [f[3] for f in filas]
    # Control: en su obra sí está.
    assert _filas(_de_la_obra(c1_de_otra_obra.obra)) == [
        (BLOCK, "C-1", FONDO, D("999.00"), D("0.00"), D("999.00"))
    ]


def test_lo_de_cada_contrato_es_lo_que_da_la_caratula_de_su_ultima_autorizada(obra, los_datos):
    c1, _ = los_datos
    ultima = c1.estimaciones.filter(estado=EstadoDeEstimacion.AUTORIZADA).order_by("numero").last()
    de_la_caratula = caratula.de(ultima).por_retencion

    (del_c1,) = _de_la_obra(obra).contratistas[0].contratos

    assert del_c1.saldos == de_la_caratula


def test_un_contrato_sin_autorizar_no_entra(obra, control, los_datos):
    contrato(obra, control, BLOCK, retenciones=[RetencionDelAlta(FONDO, D("5"), D("777"))])

    filas = _filas(_de_la_obra(obra))

    assert [f[1] for f in filas] == ["C-1", "C-1", "C-2"]  # el C-3, en borrador, no


def test_un_contrato_autorizado_sin_retenciones_no_entra_ni_su_contratista(
    obra, control, direccion, muros, los_datos
):
    sin_retenciones = contrato(obra, control, "Pintores del Centro", retenciones=[])
    autorizado(con_alcance(sin_retenciones, muros["Muro N3"], D("1000"), 3), control, direccion)

    lo_retenido = _de_la_obra(obra)

    assert [c.contratista.nombre for c in lo_retenido.contratistas] == [BLOCK, HERRERIA]
    assert [f[1] for f in _filas(lo_retenido)] == ["C-1", "C-1", "C-2"]


def test_los_contratistas_van_por_nombre_y_sus_contratos_por_numero(
    obra, control, direccion, muros, los_datos
):
    # El C-3 es de un contratista que va antes por nombre; el C-4, otro del primero.
    c3 = contrato(
        obra, control, "Acabados Ruiz", retenciones=[RetencionDelAlta(FONDO, D("5"), D("777"))]
    )
    autorizado(con_alcance(c3, muros["Muro N3"], D("1000"), 1), control, direccion)
    c4 = contrato(obra, control, BLOCK, retenciones=[RetencionDelAlta(VICIOS, D("2"), D("55"))])
    autorizado(con_alcance(c4, muros["Muro N3"], D("1000"), 3), control, direccion)

    filas = _filas(_de_la_obra(obra))

    assert [f[:3] for f in filas] == [
        ("Acabados Ruiz", "C-3", FONDO),
        (BLOCK, "C-1", FONDO),
        (BLOCK, "C-1", VICIOS),
        (BLOCK, "C-4", VICIOS),
        (HERRERIA, "C-2", FONDO),
    ]


PINTORES = "Pintores del Centro"


@pytest.fixture
def devuelto_de_mas(obra, control, direccion, muros, capturar, los_datos):
    """Además de los datos, el C-3 de Pintores del Centro, autorizado, con «Fondo de garantía» de
    0 % y nada retenido a la fecha de alta, y su Estimación 1, autorizada, con una devolución de
    $2,000.00 de Fondo: retenido $0.00 y devuelto $2,000.00. Así deja la migración `0012` a un
    contrato que liberó retención y al que no se le capturó lo retenido a la fecha de alta; la app
    no deja devolver más de lo retenido, por eso la devolución se pone directo en la base.

    El C-3 lleva además «Vicios ocultos» de 2 % con $200.00 retenidos a la fecha de alta, y su
    Estimación 1, de $1,000.00, le retiene $20.00; y Pintores del Centro tiene otro contrato, el
    C-4, con $150.00 de Fondo a la fecha de alta. Al C-3 le quedan $220.00 por devolver y al
    contratista, $370.00: con lo retenido menos lo devuelto sin bajar de cero (un piso que no es
    el de cada retención) saldrían $0.00 en los dos y $1,634.19 en la obra."""
    retenciones = [RetencionDelAlta(FONDO, D("0")), RetencionDelAlta(VICIOS, D("2"), D("200"))]
    c3 = contrato(obra, control, PINTORES, retenciones=retenciones)
    autorizado(con_alcance(c3, muros["Muro N3"], D("1000"), 3), control, direccion)
    capturar("Muro N3", 3, 100)
    autorizada = estimacion_autorizada(c3, control, direccion)
    DevolucionDeRetencion.objects.create(
        estimacion=autorizada, retencion=c3.retenciones.get(nombre=FONDO), monto=D("2000")
    )
    c4 = contrato(obra, control, PINTORES, retenciones=[RetencionDelAlta(FONDO, D("5"), D("150"))])
    autorizado(con_alcance(c4, muros["Muro N3"], D("1000"), 1), control, direccion)
    return c3


def test_lo_devuelto_de_mas_no_queda_por_devolver_en_negativo_ni_resta_de_los_totales(
    obra, devuelto_de_mas
):
    lo_retenido = _de_la_obra(obra)

    assert _filas(lo_retenido)[-3:] == [
        (PINTORES, "C-3", FONDO, D("0.00"), D("2000.00"), D("0.00")),
        (PINTORES, "C-3", VICIOS, D("220.00"), D("0.00"), D("220.00")),
        (PINTORES, "C-4", FONDO, D("150.00"), D("0.00"), D("150.00")),
    ]
    # Cada total suma lo por devolver de sus retenciones, una por una: lo devuelto de más de
    # Fondo no resta de lo de Vicios ocultos, ni de lo del C-4, ni de lo de los otros contratistas.
    del_c3, _ = lo_retenido.contratistas[-1].contratos
    assert del_c3.contrato == devuelto_de_mas
    assert (del_c3.total.retenido, del_c3.total.devuelto, del_c3.total.por_devolver) == (
        D("220.00"),
        D("2000.00"),
        D("220.00"),
    )
    assert _totales(lo_retenido) == {
        BLOCK: D("2864.19"),
        HERRERIA: D("400.00"),
        PINTORES: D("370.00"),
    }
    total = lo_retenido.total
    assert (total.retenido, total.devuelto, total.por_devolver) == (
        D("4634.19"),
        D("3000.00"),
        D("3634.19"),
    )
    de_fondo, de_vicios = del_c3.renglones
    assert de_fondo.saldo.devuelto_de_mas
    # Control: ni Vicios ocultos del mismo contrato ni el C-1, que devolvió menos de lo retenido.
    assert not de_vicios.saldo.devuelto_de_mas
    assert not any(r.saldo.devuelto_de_mas for r in lo_retenido.contratistas[0].renglones)


def test_sin_contratos_con_retenciones_no_hay_filas(obra):
    lo_retenido = retenido.de_los_contratos(ContratoConContratista.objects.filter(obra=obra))

    assert lo_retenido.obras == []
    assert lo_retenido.total.por_devolver == D("0.00")
