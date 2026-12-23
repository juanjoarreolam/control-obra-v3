"""La migración de las retenciones al contratista a una lista (spec #3, ticket #10: `0006` a
`0008`). Cada prueba regresa la base a como estaba antes (`0006`: con la retención única del
contrato y de la estimación, y la lista vacía), le pone lo que había con los modelos de entonces y
migra otra vez hasta hoy. Mueve la estructura de la base: son transaccionales, como las de
navegador, y al terminar la base queda migrada aunque fallen.

El contrato de `el_mismo` (el de la carátula de antes y después): un subcontrato con IVA 16 %,
retención de 5 % y $3,000.00 retenidos a la fecha de alta, «Muro PB» del Edificio 1 a $24,691.34
y un anticipo de $2,469.14 del día siguiente a su alta. Su Estimación 1 (autorizada) lleva el
avance a 50 %: importe $12,345.67, amortización $1,234.57, IVA $1,777.78, retención $617.28 y una
deducción de $150.00; líquido $12,121.60. Su Estimación 2 (por autorizar) lo lleva a 100 %, con la
retención sobrescrita en $0.00 y una devolución de $2,000.00: líquido $14,888.88. Las cifras son
las que daba la carátula con la retención única, donde esa devolución era una liberación (la
retención sobrescrita en -$2,000.00; la migración `0012` de #12 la pasa a devolución)."""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.models import ContratoConContratista, EstadoDeContrato, EstimacionDeSubcontrato
from subcontratos.tests.utiles import (
    a_mediodia,
    autorizada_a_mano,
    autorizado,
    con_alcance,
    contratista,
    contrato,
    en_lotes,
)
from tests.fotos_de_avance import capturar_con_foto
from tests.migraciones import como_antes

ANTES = ("subcontratos", "0006_retenciones_del_contrato")

transaccional = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _retenciones(elegido) -> list[tuple[str, D, D]]:
    return [(r.nombre, r.porcentaje, r.retenido_al_alta) for r in elegido.retenciones.all()]


def _de_la_estimacion(estimacion) -> list[tuple[str, D | None, D | None, str]]:
    """Sus retenciones, como las lee su carátula: (nombre, calculada, sobrescrita, motivo)."""
    fila = estimaciones.de(estimacion).caratula.actual
    return [(r.retencion.nombre, r.calculada, r.sobrescrita, r.motivo) for r in fila.retenciones]


@pytest.fixture
def el_mismo(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    """El contrato del docstring, con sus dos estimaciones: (contrato, la 1, la 2)."""

    def a(paso):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], 1),
            paso,
            maistro=el_maistro(obra),
        )

    a_mediodia(time_machine, 6)
    elegido = contrato(obra, control, retencion=D("5"), retencion_acumulada=D("3000"))
    con_alcance(elegido, muros["Muro PB"], D("24691.34"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("2469.14"), datetime.date(2026, 10, 7))
    )
    autorizado(elegido, control, direccion)
    a(50)
    estimaciones.agregar_deduccion(
        elegido.creado_por, elegido, texto="Material surtido", monto=D("150")
    )
    primera = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, primera)
    a_mediodia(time_machine, 8)
    a(100)
    suya = elegido.retenciones.get()
    estimaciones.sobrescribir_retencion(
        elegido.creado_por, elegido, suya, monto=D("0"), motivo="Se libera el fondo"
    )
    estimaciones.agregar_devolucion(elegido.creado_por, elegido, suya, monto=D("2000"))
    segunda = estimaciones.enviar(control, elegido)
    return elegido, primera, segunda


def _cifras(estimacion) -> dict:
    """La carátula de la estimación: cada fila (número, importe, amortización, IVA, retención,
    devoluciones, deducciones y líquido) y los saldos del contrato."""
    hoja = estimaciones.de(estimacion).caratula
    return {
        "filas": [
            (
                f.estimacion.numero,
                f.importe,
                f.amortizacion.aplicada,
                f.iva,
                f.retenido,
                f.devuelto,
                f.deducciones,
                f.liquido,
            )
            for f in hoja.filas
        ],
        "retenido a la fecha de alta": hoja.alta.retenido,
        "retenido acumulado": hoja.retenido,
        "por retención": [
            (s.retencion.nombre, s.retenido, s.devuelto, s.por_devolver) for s in hoja.por_retencion
        ],
        "líquido acumulado": hoja.liquido_acumulado,
        "por amortizar": hoja.saldo_por_amortizar,
    }


CARATULA_DE_LA_2 = {
    "filas": [
        (
            1,
            D("12345.67"),
            D("1234.57"),
            D("1777.78"),
            D("617.28"),
            D("0.00"),
            D("150.00"),
            D("12121.60"),
        ),
        (
            2,
            D("12345.67"),
            D("1234.57"),
            D("1777.78"),
            D("0.00"),
            D("2000.00"),
            D("0.00"),
            D("14888.88"),
        ),
    ],
    "retenido a la fecha de alta": D("3000.00"),
    "retenido acumulado": D("3617.28"),
    "por retención": [("Retención", D("3617.28"), D("2000.00"), D("1617.28"))],
    "líquido acumulado": D("27010.48"),
    "por amortizar": D("0.00"),
}


@pytest.mark.django_db
def test_el_contrato_de_antes_da_su_caratula_con_la_lista(el_mismo):
    _, _, segunda = el_mismo

    assert _cifras(segunda) == CARATULA_DE_LA_2


@transaccional
def test_cada_contrato_con_porcentaje_o_acumulado_recibe_la_retencion_retencion(obra, control):
    casos = {
        contrato(obra, control): ("5", "3000"),
        contrato(obra, control): ("0", "0"),
        contrato(obra, control): ("0", "500"),
    }

    with como_antes(ANTES) as entonces:
        de_entonces = entonces.get_model("subcontratos", "ContratoConContratista")
        for elegido, (porcentaje, acumulado) in casos.items():
            de_entonces.objects.filter(pk=elegido.pk).update(
                retencion=D(porcentaje), retencion_acumulada=D(acumulado)
            )

    assert [_retenciones(elegido) for elegido in casos] == [
        [("Retención", D("5.00"), D("3000.00"))],
        [],
        [("Retención", D("0.00"), D("500.00"))],
    ]


def _autorizado(obra, quien, numero: int) -> ContratoConContratista:
    """Un subcontrato autorizado hecho directo en la base, sin alcance ni retenciones."""
    return ContratoConContratista.objects.create(
        obra=obra,
        numero=numero,
        tipo="subcontrato",
        contratista=contratista(),
        estado=EstadoDeContrato.AUTORIZADO,
        iva=D("16"),
        creado_por=quien,
        autorizado_por=quien,
        autorizado_en=timezone.now(),
    )


@transaccional
def test_cada_estimacion_conserva_su_retencion_como_la_de_retencion_y_su_liquido(
    obra, control, time_machine
):
    a_mediodia(time_machine, 20)
    con_5, bajo_a_0, sin_retener = (_autorizado(obra, control, n) for n in (1, 2, 3))
    calculada = autorizada_a_mano(con_5, control, 1, "11874.69")
    liberacion = autorizada_a_mano(con_5, control, 2, "14888.88")
    borrador = EstimacionDeSubcontrato.objects.create(contrato=con_5, numero=3)
    retuvo = autorizada_a_mano(bajo_a_0, control, 1, "12000.00")
    en_cero = autorizada_a_mano(sin_retener, control, 1, "12888.88")

    with como_antes(ANTES) as entonces:
        contratos_de_entonces = entonces.get_model("subcontratos", "ContratoConContratista")
        de_entonces = entonces.get_model("subcontratos", "EstimacionDeSubcontrato")
        contratos_de_entonces.objects.filter(pk=con_5.pk).update(retencion=D("5"))
        for estimacion, (calculo, sobrescrita, motivo) in {
            calculada: (D("617.28"), None, ""),
            liberacion: (D("617.28"), D("-2000"), "Se libera el fondo"),
            borrador: (None, D("250"), "Ajuste del fondo"),
            # Retuvo con 5 % antes de que un cambio le bajara el % a cero.
            retuvo: (D("400"), None, ""),
            en_cero: (D("0"), None, ""),
        }.items():
            de_entonces.objects.filter(pk=estimacion.pk).update(
                retencion_calculada=calculo,
                retencion_sobrescrita=sobrescrita,
                motivo_de_la_retencion=motivo,
            )

    assert _de_la_estimacion(calculada) == [("Retención", D("617.28"), None, "")]
    # La liberación queda en cero más una devolución (`0012`, #12), con el mismo líquido.
    assert _de_la_estimacion(liberacion) == [
        ("Retención", D("617.28"), D("0.00"), "Se libera el fondo")
    ]
    assert [
        EstimacionDeSubcontrato.objects.get(pk=e.pk).liquido for e in (calculada, liberacion)
    ] == [D("11874.69"), D("14888.88")]
    assert _de_la_estimacion(borrador) == [
        ("Retención", D("0.00"), D("250.00"), "Ajuste del fondo")
    ]
    assert _retenciones(bajo_a_0) == [("Retención", D("0.00"), D("0.00"))]
    assert _de_la_estimacion(retuvo) == [("Retención", D("400.00"), None, "")]
    # Control: sin % ni acumulado, y lo enviado no retuvo nada.
    assert (_retenciones(sin_retener), _de_la_estimacion(en_cero)) == ([], [])


@transaccional
def test_el_mismo_contrato_da_la_misma_caratula_antes_y_despues_de_migrar(el_mismo):
    elegido, primera, segunda = el_mismo
    assert _cifras(segunda) == CARATULA_DE_LA_2

    with como_antes(ANTES) as entonces:
        # Lo que dejó la migración de regreso es lo de antes: la retención única.
        de_entonces = entonces.get_model("subcontratos", "ContratoConContratista")
        estimaciones_de_entonces = entonces.get_model("subcontratos", "EstimacionDeSubcontrato")
        assert de_entonces.objects.values_list("retencion", "retencion_acumulada").get(
            pk=elegido.pk
        ) == (D("5.00"), D("3000.00"))
        assert [
            estimaciones_de_entonces.objects.values_list(
                "retencion_calculada", "retencion_sobrescrita", "motivo_de_la_retencion"
            ).get(pk=e.pk)
            for e in (primera, segunda)
        ] == [(D("617.28"), None, ""), (D("617.28"), D("-2000.00"), "Se libera el fondo")]

    assert _retenciones(elegido) == [("Retención", D("5.00"), D("3000.00"))]
    assert _cifras(segunda) == CARATULA_DE_LA_2
