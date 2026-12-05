"""Las retenciones al contratista de un contrato son una lista (spec #3, ticket #10): cada una con
nombre, % sobre el importe sin IVA y lo retenido a la fecha de alta; la estimación guarda, por
retención, la calculada, la sobrescrita y su motivo. Las pantallas siguen capturando una sola,
«Retención»: el alta se la da al contrato que lleva % o acumulado.

Datos comunes de la spec: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import datetime
from decimal import Decimal as D

import pytest

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones, pagos
from subcontratos.models import RetencionDelContrato
from subcontratos.tests.utiles import (
    HERRERIA,
    autorizado,
    con_alcance,
    contrato,
    del_caso_base,
    en_lotes,
)
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"


def _retenciones(elegido) -> list[tuple[str, D, D]]:
    return [(r.nombre, r.porcentaje, r.retenido_al_alta) for r in elegido.retenciones.all()]


@pytest.mark.parametrize(
    ("porcentaje", "acumulado", "retenciones"),
    [
        ("5", "3000.00", [("Retención", D("5.00"), D("3000.00"))]),
        ("0", "0.00", []),
        ("0", "500.00", [("Retención", D("0.00"), D("500.00"))]),
    ],
    ids=["5-y-3000", "0-y-0", "0-y-500"],
)
def test_el_alta_le_da_la_retencion_al_contrato_con_porcentaje_o_acumulado(
    obra, control, porcentaje, acumulado, retenciones
):
    elegido = contrato(obra, control, retencion=D(porcentaje), retencion_acumulada=D(acumulado))

    assert _retenciones(elegido) == retenciones


@pytest.fixture
def con_dos(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con «Muro PB» del Edificio 1 a
    $12,345.67 capturado a 100 % (el importe del periodo) y un anticipo de $1,234.57 (su
    amortización). Las dos retenciones se le ponen directo en la lista: el alta con varias es de
    otro ticket."""
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    elegido = contrato(obra, control, retencion=D("0"))
    for nombre, porcentaje in ((FONDO, "5"), (VICIOS, "2")):
        RetencionDelContrato.objects.create(contrato=elegido, nombre=nombre, porcentaje=porcentaje)
    con_alcance(elegido, muros["Muro PB"], D("12345.67"), 1)
    contratos.editar(elegido, contratos.Anticipo(D("1234.57"), datetime.date(2026, 10, 5)))
    autorizado(elegido, control, direccion)
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        obra,
        en_lotes(muros["Muro PB"], 1),
        100,
        maistro=el_maistro(obra),
    )
    estimaciones.agregar_deduccion(elegido, texto="Material surtido", monto=D("150"))
    return elegido


def _por_retencion(fila) -> list[tuple[str, D]]:
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def test_el_borrador_calcula_cada_retencion_y_el_liquido_resta_su_suma(con_dos):
    fila = estimaciones.borrador(con_dos).caratula.actual

    assert (fila.importe, fila.amortizacion.aplicada) == (D("12345.67"), D("1234.57"))
    assert (fila.subtotal, fila.iva) == (D("11111.10"), D("1777.78"))
    assert _por_retencion(fila) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert fila.liquido == D("11874.69")


def test_enviar_congela_cada_retencion_aunque_despues_cambie_su_porcentaje(con_dos, control):
    enviada = estimaciones.enviar(control, con_dos)
    # Directo en la lista: el cambio al contrato que mueve el % de una es de otro ticket.
    RetencionDelContrato.objects.filter(contrato=con_dos).update(porcentaje=D("3"))

    fila = estimaciones.de(enviada).caratula.actual
    assert _por_retencion(fila) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert (fila.liquido, enviada.liquido) == (D("11874.69"), D("11874.69"))


def _sobrescritas(fila) -> list[tuple[str, D, D, str]]:
    return [(r.retencion.nombre, r.calculada, r.aplicada, r.motivo) for r in fila.retenciones]


def test_cada_retencion_se_sobrescribe_aparte_y_el_rechazo_conserva_la_sobrescritura(
    con_dos, control, direccion
):
    vicios = con_dos.retenciones.get(nombre=VICIOS)
    estimaciones.sobrescribir_retencion(con_dos, vicios, monto=D("0"), motivo="Sin vicios")
    esperadas = [
        (FONDO, D("617.28"), D("617.28"), ""),
        (VICIOS, D("246.91"), D("0.00"), "Sin vicios"),
    ]

    fila = estimaciones.borrador(con_dos).caratula.actual
    assert (_sobrescritas(fila), fila.liquido) == (esperadas, D("12121.60"))

    enviada = estimaciones.enviar(control, con_dos)
    assert _sobrescritas(estimaciones.de(enviada).caratula.actual) == esperadas
    estimaciones.rechazar(direccion, enviada, "Revisa el periodo")
    assert _sobrescritas(estimaciones.borrador(con_dos).caratula.actual) == esperadas

    estimaciones.sobrescribir_retencion(con_dos, vicios, monto=None, motivo="")
    fila = estimaciones.borrador(con_dos).caratula.actual
    assert (_por_retencion(fila), fila.liquido) == (
        [(FONDO, D("617.28")), (VICIOS, D("246.91"))],
        D("11874.69"),
    )


def test_no_se_sobrescribe_la_retencion_de_otro_contrato(obra, control, con_dos):
    otro = contrato(obra, control, retencion=D("5"))

    with pytest.raises(estimaciones.EstimacionRechazada, match="no es de este contrato"):
        estimaciones.sobrescribir_retencion(
            con_dos, contratos.la_retencion(otro), monto=D("10"), motivo="Por error"
        )
    assert _por_retencion(estimaciones.borrador(con_dos).caratula.actual) == [
        (FONDO, D("617.28")),
        (VICIOS, D("246.91")),
    ]


def test_con_solo_lo_retenido_a_la_fecha_de_alta_ya_iba_y_su_anticipo_del_alta_esta_pagado(
    obra, control, direccion, muros, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    # Los dos con un anticipo de 30 000 del día de su alta, el 6 oct.
    del_alta = {"anticipos": ((30000, 6),), "retencion": D("0")}
    ya_iba = del_caso_base(
        obra, control, direccion, muros, HERRERIA, 2, retencion_acumulada=D("500"), **del_alta
    )
    nuevo = del_caso_base(obra, control, direccion, muros, edificio=1, **del_alta)

    assert (ya_iba.ya_estimado, ya_iba.anticipo_por_amortizar) == (D("0.00"), D("0.00"))
    assert _retenciones(ya_iba) == [("Retención", D("0.00"), D("500.00"))]
    assert pagos.tiene_anticipos_de_antes_del_alta(ya_iba)
    assert pagos.saldo_por_pagar(ya_iba) == D("0.00")
    # Control: el nuevo, con el mismo anticipo, sí lo paga.
    assert _retenciones(nuevo) == []
    assert not pagos.tiene_anticipos_de_antes_del_alta(nuevo)
    assert pagos.saldo_por_pagar(nuevo) == D("34800.00")


def test_en_borrador_los_datos_le_ponen_cambian_o_quitan_la_retencion(obra, control):
    elegido = contrato(obra, control, retencion=D("0"))
    datos = contratos.datos_de(elegido)

    contratos.cambiar_datos(elegido, retencion=D("5"), retencion_acumulada=D("200"))
    assert _retenciones(elegido) == [("Retención", D("5.00"), D("200.00"))]
    contratos.cambiar_datos(elegido, retencion=D("3"))
    assert _retenciones(elegido) == [("Retención", D("3.00"), D("200.00"))]
    assert (contratos.datos_de(elegido)["retencion"], datos["retencion"]) == (D("3"), D("0"))
    contratos.cambiar_datos(elegido, retencion=D("0"), retencion_acumulada=D("0"))
    assert _retenciones(elegido) == []


def test_un_cambio_autorizado_le_da_la_retencion_al_contrato_que_no_la_llevaba(
    obra, control, direccion, muros
):
    elegido = del_caso_base(obra, control, direccion, muros, retencion=D("0"))
    with pytest.raises(contratos.ContratoRechazado, match="no modifica nada"):
        contratos.proponer_cambio(control, elegido, "Sin retención", contratos.Retencion(D("0")))

    cambio = contratos.proponer_cambio(control, elegido, "Retiene 5 %", contratos.Retencion(D("5")))
    assert (contratos.plan_del_cambio(cambio).retencion, _retenciones(elegido)) == (D("5"), [])

    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [("Retención", D("5.00"), D("0.00"))]
