"""La devolución de retención (spec #3, ticket #12): en el borrador de una estimación de
subcontrato, control de obra le regresa al contratista lo que una de sus retenciones tiene por
devolver, sin rebasarlo. Suma al líquido sin IVA, una estimación que solo devuelve se envía sin
avance, la retención ya no se sobrescribe en negativo y la carátula da, por retención, lo
retenido, lo devuelto y lo por devolver.

Datos comunes de la spec: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import re
from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from subcontratos import estimaciones
from subcontratos.models import EstadoDeEstimacion, RetencionDelContrato
from subcontratos.tests.utiles import (
    FONDO,
    FONDO_DE_ANTES_Y_VICIOS,
    VICIOS,
    a_mediodia,
    de_la_spec_3,
    devolucion_en_la_base,
    en_lotes,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def capturar(obra, residente, muros, archivos_en_memoria):
    """«Muro PB» del `edificio` al `paso`, con foto; `motivo` si baja."""

    def a(edificio: int, paso: int, motivo: str = ""):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], edificio),
            paso,
            maistro=el_maistro(obra),
            **({"motivo": motivo} if motivo else {}),
        )

    return a


@pytest.fixture
def con_fondo(obra, control, direccion, muros, capturar, time_machine):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con «Muro PB» del Edificio 1 a
    $12,345.67 capturado a 100 % (el importe del periodo), un anticipo de $1,234.57 (su
    amortización) y la deducción de $150.00. Fondo tiene $3,000.00 por devolver: lo de la fecha de
    alta."""
    a_mediodia(time_machine, 6)
    # El anticipo, del 7 oct: posterior al día de su alta, cuenta aunque el contrato ya iba.
    elegido = de_la_spec_3(obra, control, direccion, muros, FONDO_DE_ANTES_Y_VICIOS, anticipo_del=7)
    capturar(1, 100)
    estimaciones.agregar_deduccion(
        elegido.creado_por, elegido, texto="Material surtido", monto=D("150")
    )
    return elegido


def _retencion(elegido, nombre: str) -> RetencionDelContrato:
    return elegido.retenciones.get(nombre=nombre)


def test_la_devolucion_suma_al_liquido_y_no_lleva_iva(con_fondo):
    estimaciones.agregar_devolucion(
        con_fondo.creado_por, con_fondo, _retencion(con_fondo, FONDO), monto=D("1000")
    )

    fila = estimaciones.borrador(con_fondo).caratula.actual
    assert (fila.subtotal, fila.iva, fila.retenido) == (D("11111.10"), D("1777.78"), D("864.19"))
    assert (fila.devuelto, fila.liquido) == (D("1000.00"), D("12874.69"))


@pytest.mark.parametrize("monto", [None, D("0"), D("-10")])
def test_la_devolucion_es_de_un_monto_mayor_que_cero(con_fondo, monto):
    fondo = _retencion(con_fondo, FONDO)

    with pytest.raises(
        estimaciones.EstimacionRechazada, match="El monto de la devolución es mayor que cero"
    ):
        estimaciones.agregar_devolucion(con_fondo.creado_por, con_fondo, fondo, monto=monto)
    assert estimaciones.borrador(con_fondo).devoluciones == ()
    # Control: de un centavo sí.
    estimaciones.agregar_devolucion(con_fondo.creado_por, con_fondo, fondo, monto=D("0.01"))
    assert [d.monto for d in estimaciones.borrador(con_fondo).devoluciones] == [D("0.01")]


def test_quitar_la_devolucion_del_borrador_la_saca_del_liquido(con_fondo):
    devolucion = estimaciones.agregar_devolucion(
        con_fondo.creado_por, con_fondo, _retencion(con_fondo, FONDO), monto=D("1000")
    )
    assert estimaciones.borrador(con_fondo).caratula.actual.liquido == D("12874.69")

    estimaciones.quitar_devolucion(devolucion.estimacion.contrato.creado_por, devolucion)

    fila = estimaciones.borrador(con_fondo).caratula.actual
    assert (fila.devoluciones, fila.liquido) == ((), D("11874.69"))


@pytest.fixture
def con_una_autorizada(obra, control, direccion, muros, capturar, time_machine):
    """Un subcontrato de «Muro PB» a $12,345.67 en los Edificios 1 y 2, con $3,000.00 de Fondo a
    la fecha de alta. Su Estimación 1, del Edificio 1 a 100 %, autorizada, retiene $617.28 de Fondo
    y $246.91 de Vicios; el borrador de la 2, con el Edificio 2 a 100 % el 8 oct, vuelve a
    retenerlos. Fondo tiene $3,617.28 por devolver y Vicios $246.91."""
    a_mediodia(time_machine, 6)
    elegido = de_la_spec_3(obra, control, direccion, muros, FONDO_DE_ANTES_Y_VICIOS, 1, 2)
    capturar(1, 100)
    estimaciones.autorizar(direccion, estimaciones.enviar(control, elegido))
    a_mediodia(time_machine, 8)
    capturar(2, 100)
    return elegido


def test_la_devolucion_no_rebasa_lo_que_la_retencion_tiene_por_devolver(con_una_autorizada):
    fondo = _retencion(con_una_autorizada, FONDO)

    with pytest.raises(
        estimaciones.EstimacionRechazada,
        match=re.escape(f"{FONDO} tiene $3,617.28 por devolver: la devolución no lo rebasa."),
    ):
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("3617.29")
        )
    assert estimaciones.borrador(con_una_autorizada).caratula.actual.devoluciones == ()


def _con_4000_devueltos_de_fondo(elegido) -> RetencionDelContrato:
    """Fondo, con $4,000.00 devueltos en la Estimación 1 (`devolucion_en_la_base`)."""
    autorizada = elegido.estimaciones.get(estado=EstadoDeEstimacion.AUTORIZADA)
    return devolucion_en_la_base(autorizada, FONDO, "4000").retencion


def test_a_la_devuelta_de_mas_la_rechaza_con_cero_por_devolver_y_el_tope_es_por_retencion(
    con_una_autorizada,
):
    fondo = _con_4000_devueltos_de_fondo(con_una_autorizada)
    vicios = _retencion(con_una_autorizada, VICIOS)

    with pytest.raises(estimaciones.EstimacionRechazada) as rechazo:
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("0.01")
        )
    assert str(rechazo.value) == f"{FONDO} tiene $0.00 por devolver: la devolución no lo rebasa."
    assert estimaciones.borrador(con_una_autorizada).caratula.actual.devoluciones == ()
    # Control: Vicios ocultos tiene su propio tope.
    with pytest.raises(estimaciones.EstimacionRechazada) as rechazo:
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, vicios, monto=D("246.92")
        )
    assert str(rechazo.value) == (
        f"{VICIOS} tiene $246.91 por devolver: la devolución no lo rebasa."
    )
    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, vicios, monto=D("246.91")
    )
    fila = estimaciones.borrador(con_una_autorizada).caratula.actual
    assert [(d.retencion.nombre, d.monto) for d in fila.devoluciones] == [(VICIOS, D("246.91"))]


def test_el_tope_de_la_devuelta_de_mas_no_cuenta_lo_que_el_borrador_le_retiene(
    con_una_autorizada,
):
    fondo = _con_4000_devueltos_de_fondo(con_una_autorizada)
    estimaciones.sobrescribir_retencion(
        con_una_autorizada.creado_por,
        con_una_autorizada,
        fondo,
        monto=D("500"),
        motivo="Lo pactado",
    )
    # Control: la carátula del borrador sí cuenta los $500.00 que él retiene, y con ellos a Fondo
    # le quedan 3,617.28 + 500.00 - 4,000.00 por devolver. El tope no los cuenta.
    (en_la_caratula,) = (
        s
        for s in estimaciones.borrador(con_una_autorizada).caratula.por_retencion
        if s.retencion == fondo
    )
    assert en_la_caratula.por_devolver == D("117.28")

    with pytest.raises(estimaciones.EstimacionRechazada) as rechazo:
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("0.01")
        )

    assert str(rechazo.value) == f"{FONDO} tiene $0.00 por devolver: la devolución no lo rebasa."
    assert estimaciones.borrador(con_una_autorizada).caratula.actual.devoluciones == ()


def _por_devolver(contenido) -> dict[str, D]:
    """Lo que cada retención tiene por devolver al capturar una devolución en el borrador."""
    return {s.retencion.nombre: s.por_devolver for s in contenido.caratula.para_devolver}


def test_la_devolucion_puede_llegar_justo_a_lo_que_tiene_por_devolver(con_una_autorizada):
    fondo = _retencion(con_una_autorizada, FONDO)

    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("3617.28")
    )

    contenido = estimaciones.borrador(con_una_autorizada)
    assert contenido.caratula.actual.devuelto == D("3617.28")
    assert _por_devolver(contenido) == {FONDO: D("0.00"), VICIOS: D("246.91")}


def test_lo_que_retiene_el_borrador_no_cuenta_para_el_tope(con_una_autorizada):
    contenido = estimaciones.borrador(con_una_autorizada)

    fila = contenido.caratula.actual
    assert [(r.retencion.nombre, r.aplicada) for r in fila.retenciones] == [
        (FONDO, D("617.28")),
        (VICIOS, D("246.91")),
    ]
    assert _por_devolver(contenido) == {FONDO: D("3617.28"), VICIOS: D("246.91")}


@pytest.mark.parametrize(
    ("segunda", "se_acepta"), [("1617.28", True), ("1617.29", False)], ids=["justo", "un-centavo"]
)
def test_las_demas_devoluciones_del_borrador_cuentan_para_el_tope(
    con_una_autorizada, segunda, se_acepta
):
    fondo = _retencion(con_una_autorizada, FONDO)
    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("2000")
    )

    if se_acepta:
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D(segunda)
        )
    else:
        with pytest.raises(
            estimaciones.EstimacionRechazada, match=re.escape("$1,617.28 por devolver")
        ):
            estimaciones.agregar_devolucion(
                con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D(segunda)
            )

    fila = estimaciones.borrador(con_una_autorizada).caratula.actual
    montos = [d.monto for d in fila.devoluciones]
    assert montos == ([D("2000.00"), D(segunda)] if se_acepta else [D("2000.00")])


def test_cada_retencion_tiene_su_propio_tope(con_una_autorizada):
    fondo, vicios = (_retencion(con_una_autorizada, n) for n in (FONDO, VICIOS))
    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("3617.28")
    )

    with pytest.raises(
        estimaciones.EstimacionRechazada, match=re.escape(f"{VICIOS} tiene $246.91")
    ):
        estimaciones.agregar_devolucion(
            con_una_autorizada.creado_por, con_una_autorizada, vicios, monto=D("246.92")
        )
    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, vicios, monto=D("246.91")
    )

    fila = estimaciones.borrador(con_una_autorizada).caratula.actual
    assert [(d.retencion.nombre, d.monto) for d in fila.devoluciones] == [
        (FONDO, D("3617.28")),
        (VICIOS, D("246.91")),
    ]


def test_lo_devuelto_en_las_autorizadas_ya_no_esta_por_devolver(
    con_una_autorizada, control, direccion, capturar, time_machine
):
    fondo = _retencion(con_una_autorizada, FONDO)
    estimaciones.agregar_devolucion(
        con_una_autorizada.creado_por, con_una_autorizada, fondo, monto=D("1000")
    )
    estimaciones.autorizar(direccion, estimaciones.enviar(control, con_una_autorizada))
    a_mediodia(time_machine, 10)

    # 3,000.00 + 617.28 + 617.28 retenidos, menos los 1,000.00 devueltos en la 2.
    assert _por_devolver(estimaciones.borrador(con_una_autorizada)) == {
        FONDO: D("3234.56"),
        VICIOS: D("493.82"),
    }


def test_la_retencion_no_se_sobrescribe_en_negativo_sino_con_una_devolucion(con_fondo):
    fondo = _retencion(con_fondo, FONDO)

    with pytest.raises(
        estimaciones.EstimacionRechazada,
        match=re.escape(
            "La retención es de cero o más: para regresarle al contratista lo retenido, agrega "
            "una devolución de retención."
        ),
    ):
        estimaciones.sobrescribir_retencion(
            con_fondo.creado_por, con_fondo, fondo, monto=D("-100"), motivo="Libera"
        )
    assert estimaciones.borrador(con_fondo).caratula.actual.retenciones[0].sobrescrita is None

    # Control: en cero sí se sobrescribe.
    estimaciones.sobrescribir_retencion(
        con_fondo.creado_por, con_fondo, fondo, monto=D("0"), motivo="Sin fondo"
    )
    (en_cero, _) = estimaciones.borrador(con_fondo).caratula.actual.retenciones
    assert (en_cero.retencion, en_cero.calculada, en_cero.aplicada) == (
        fondo,
        D("617.28"),
        D("0.00"),
    )


@pytest.fixture
def sin_avance(obra, control, direccion, muros, time_machine):
    """Un subcontrato de «Muro PB» a $1,000.00 en el Edificio 1, sin anticipo y con $3,000.00 de
    Fondo a la fecha de alta, autorizado el 6 oct, sin avance capturado: su borrador lleva importe
    $0.00."""
    a_mediodia(time_machine, 6)
    return de_la_spec_3(obra, control, direccion, muros, FONDO_DE_ANTES_Y_VICIOS, precio="1000")


def test_la_estimacion_que_solo_devuelve_se_envia_sin_avance(sin_avance, control):
    estimaciones.agregar_devolucion(
        sin_avance.creado_por, sin_avance, _retencion(sin_avance, FONDO), monto=D("1000")
    )
    assert estimaciones.borrador(sin_avance).importe == D("0.00")

    enviada = estimaciones.enviar(control, sin_avance)

    assert (enviada.importe, enviada.iva, enviada.liquido) == (D("0.00"), D("0.00"), D("1000.00"))
    fila = estimaciones.de(enviada).caratula.actual
    assert [(d.retencion.nombre, d.monto) for d in fila.devoluciones] == [(FONDO, D("1000.00"))]


def test_sin_importe_y_sin_devolucion_no_se_envia(sin_avance, control):
    contenido = estimaciones.borrador(sin_avance)
    assert (contenido.importe, contenido.devoluciones) == (D("0.00"), ())

    with pytest.raises(estimaciones.EstimacionRechazada, match="no tiene importe"):
        estimaciones.enviar(control, sin_avance)
    assert not contenido.enviable


def test_con_importe_negativo_no_se_envia_aunque_devuelva(
    sin_avance, control, direccion, capturar, time_machine
):
    capturar(1, 100)
    estimaciones.autorizar(direccion, estimaciones.enviar(control, sin_avance))
    a_mediodia(time_machine, 8)
    capturar(1, 50, motivo="Se demolió")
    estimaciones.agregar_devolucion(
        sin_avance.creado_por, sin_avance, _retencion(sin_avance, FONDO), monto=D("1000")
    )

    contenido = estimaciones.borrador(sin_avance)
    assert (contenido.importe, contenido.caratula.actual.devuelto) == (D("-500.00"), D("1000.00"))
    with pytest.raises(estimaciones.EstimacionRechazada, match="no tiene importe positivo"):
        estimaciones.enviar(control, sin_avance)
    assert not contenido.enviable


def _saldos(contenido) -> list[tuple[str, D, D, D]]:
    return [
        (s.retencion.nombre, s.retenido, s.devuelto, s.por_devolver)
        for s in contenido.caratula.por_retencion
    ]


def test_enviar_congela_las_devoluciones_y_la_caratula_da_lo_devuelto_y_lo_por_devolver(
    con_fondo, control, direccion
):
    fondo = _retencion(con_fondo, FONDO)
    devolucion = estimaciones.agregar_devolucion(
        con_fondo.creado_por, con_fondo, fondo, monto=D("1000")
    )

    enviada = estimaciones.enviar(control, con_fondo)

    assert enviada.liquido == D("12874.69")
    por_autorizar = estimaciones.de(enviada)
    assert [(d.retencion.nombre, d.monto) for d in por_autorizar.devoluciones] == [
        (FONDO, D("1000.00"))
    ]
    with pytest.raises(estimaciones.EstimacionRechazada, match="solo se cambia el borrador"):
        estimaciones.quitar_devolucion(devolucion.estimacion.contrato.creado_por, devolucion)
    with pytest.raises(estimaciones.EstimacionRechazada, match="por autorizar"):
        estimaciones.agregar_devolucion(con_fondo.creado_por, con_fondo, fondo, monto=D("10"))

    estimaciones.autorizar(direccion, enviada)

    autorizada = estimaciones.de(enviada)
    assert (autorizada.caratula.actual.liquido, autorizada.devoluciones) == (
        D("12874.69"),
        (devolucion,),
    )
    assert _saldos(autorizada) == [
        (FONDO, D("3617.28"), D("1000.00"), D("2617.28")),
        (VICIOS, D("246.91"), D("0.00"), D("246.91")),
    ]
