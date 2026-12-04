"""«Por pagar a contratistas» de la semana (spec #909, #910): por obra, las estimaciones de
subcontrato autorizadas en la semana de lunes a domingo (hora de Ciudad de México) que siguen con
saldo, con su subtotal, y el total general; solo de las obras donde el usuario abre los pagos o
los contratos con contratistas y además ve costos. Hoy es el jueves 3 de diciembre de 2026."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import con_rol, crear_obra, crear_usuario
from presupuesto.models import PartidaDeControl, Presupuesto, Renglon, TipoDeRenglon
from presupuesto.tipo_de_presupuesto import TipoDePresupuesto
from reportes import por_pagar
from reportes.tests.utiles_por_pagar import (
    autorizada,
    borrador,
    contrato,
    momento,
    pagar,
    por_autorizar,
)
from subcontratos import pagos
from subcontratos.models import EstimacionDeSubcontrato, RenglonDelAlcance

pytestmark = pytest.mark.django_db


def _por_pagar(reporte) -> dict[str, list[tuple[str, D]]]:
    """Por obra, el folio y lo por pagar de cada renglón."""
    return {o.obra.nombre: [(r.folio, r.por_pagar) for r in o.renglones] for o in reporte.obras}


def test_por_pagar_es_el_liquido_menos_lo_pagado(bosques, admin, director):
    pagar(autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280"), admin, "3000")

    [renglon] = por_pagar.reporte(director).obras[0].renglones

    assert (renglon.liquido, renglon.pagado, renglon.por_pagar) == (
        D("9280.00"),
        D("3000.00"),
        D("6280.00"),
    )


def test_con_un_centavo_por_pagar_aparece_y_pagada_por_completo_no(bosques, admin, director):
    con_un_centavo = autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")
    pagar(con_un_centavo, admin, "9279.99")
    pagada = autorizada(contrato(bosques, "Alvarado", admin), admin, 1, liquido="9280")
    pagar(pagada, admin, "9280")

    assert _por_pagar(por_pagar.reporte(director)) == {"Bosques": [("C-1 · E-1", D("0.01"))]}


def _como_una_autorizada_con_saldo(abierta: EstimacionDeSubcontrato, quien, liquido: str) -> None:
    """Le deja a una estimación abierta lo que la consulta mira en una autorizada, salvo el
    estado: un líquido sin pagar y una autorización del martes 1 de diciembre. La app no deja
    así a una abierta (el borrador no congela nada y solo al autorizarla se firma); la base sí."""
    EstimacionDeSubcontrato.objects.filter(pk=abierta.pk).update(
        liquido=D(liquido), autorizada_por=quien, autorizada_en=momento(1, 12, 9)
    )


def test_solo_entran_las_autorizadas(bosques, admin, director):
    """Un contrato tiene a lo más una estimación abierta (en borrador o por autorizar): la por
    autorizar va en el contrato de la autorizada y el borrador, en otro del mismo contratista.
    Las dos llevan saldo y una autorización de la semana: solo su estado las deja fuera."""
    del_contrato = contrato(bosques, "Ramírez", admin)
    autorizada(del_contrato, admin, 1, liquido="9280")
    enviada = por_autorizar(del_contrato, admin, 2, liquido="5800")
    abierta = borrador(contrato(bosques, "Ramírez", admin), 1)
    _como_una_autorizada_con_saldo(enviada, admin, "5800")
    _como_una_autorizada_con_saldo(abierta, admin, "4640")

    assert _por_pagar(por_pagar.reporte(director)) == {"Bosques": [("C-1 · E-1", D("9280.00"))]}


def test_la_semana_empieza_el_lunes_a_las_0_00_de_ciudad_de_mexico(bosques, admin, director):
    del_lunes = autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280", autorizada_en=momento(30, 11)
    )
    del_domingo = autorizada(
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="4640",
        autorizada_en=momento(29, 11, 23, 59),
    )
    # En UTC, la del domingo ya es del lunes.
    assert del_domingo.autorizada_en == datetime.datetime(2026, 11, 30, 5, 59, tzinfo=datetime.UTC)

    reporte = por_pagar.reporte(director)

    assert (reporte.semana.inicio, reporte.semana.fin) == (
        datetime.date(2026, 11, 30),
        datetime.date(2026, 12, 6),
    )
    assert _por_pagar(reporte) == {"Bosques": [(del_lunes.folio, D("9280.00"))]}


def test_el_renglon_lleva_contratista_tipo_folio_periodo_y_sus_montos(bosques, admin, director):
    del_contrato = contrato(bosques, "Ramírez", admin, tipo="destajo")
    autorizada(del_contrato, admin, 1, liquido="1000", autorizada_en=momento(16, 11))
    segunda = autorizada(
        del_contrato,
        admin,
        2,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1280",
        liquido="9280",
        inicio=datetime.date(2026, 11, 23),
        fin=datetime.date(2026, 11, 29),
    )
    pagar(segunda, admin, "3000")

    [renglon] = por_pagar.reporte(director).obras[0].renglones

    assert (
        renglon.contratista,
        renglon.tipo,
        renglon.folio,
        renglon.inicio,
        renglon.fin,
        renglon.importe,
        renglon.amortizacion,
        renglon.retencion,
        renglon.iva,
        renglon.liquido,
        renglon.pagado,
        renglon.por_pagar,
    ) == (
        "Ramírez",
        "Destajo",
        "C-1 · E-2",
        datetime.date(2026, 11, 23),
        datetime.date(2026, 11, 29),
        D("10000.00"),
        D("1500.00"),
        D("500.00"),
        D("1280.00"),
        D("9280.00"),
        D("3000.00"),
        D("6280.00"),
    )


def test_la_amortizacion_y_la_retencion_son_las_sobrescritas_si_las_hay(bosques, admin, director):
    """Como en la carátula: una liberación es una retención sobrescrita negativa."""
    elegida = autorizada(
        contrato(bosques, "Ramírez", admin, tipo="subcontrato"),
        admin,
        1,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1280",
        liquido="10280",
    )
    elegida.amortizacion_sobrescrita, elegida.motivo_de_la_amortizacion = D("1000"), "Acuerdo"
    elegida.retencion_sobrescrita, elegida.motivo_de_la_retencion = D("-200"), "Liberación"
    elegida.save()

    [renglon] = por_pagar.reporte(director).obras[0].renglones

    assert (renglon.tipo, renglon.amortizacion, renglon.retencion) == (
        "Subcontrato",
        D("1000.00"),
        D("-200.00"),
    )


def test_las_obras_van_por_nombre_y_sus_renglones_por_contratista_y_folio(
    bosques, cerro, admin, director
):
    ramirez = contrato(bosques, "Ramírez", admin)
    zuniga = contrato(cerro, "Zúñiga", admin)
    alvarado = contrato(bosques, "Alvarado", admin)
    autorizada(ramirez, admin, 2, liquido="5800")
    autorizada(alvarado, admin, 1, liquido="4640")
    autorizada(ramirez, admin, 1, liquido="9280")
    autorizada(zuniga, admin, 1, liquido="2320")

    reporte = por_pagar.reporte(director)

    assert [
        (o.obra.nombre, [(r.contratista, r.folio) for r in o.renglones]) for o in reporte.obras
    ] == [
        (
            "Bosques",
            [("Alvarado", "C-2 · E-1"), ("Ramírez", "C-1 · E-1"), ("Ramírez", "C-1 · E-2")],
        ),
        ("Cerro", [("Zúñiga", "C-1 · E-1")]),
    ]


def test_los_contratos_de_un_contratista_van_por_folio(bosques, admin, director):
    """El folio empieza por el contrato: las dos estimaciones del C-1 van antes que la del C-2."""
    primero = contrato(bosques, "Ramírez", admin)
    segundo = contrato(bosques, "Ramírez", admin)
    autorizada(segundo, admin, 1, liquido="4640")
    autorizada(primero, admin, 2, liquido="5800")
    autorizada(primero, admin, 1, liquido="9280")

    [de_bosques] = por_pagar.reporte(director).obras

    assert [r.folio for r in de_bosques.renglones] == ["C-1 · E-1", "C-1 · E-2", "C-2 · E-1"]


def _con_alcance_en(elegido, presupuesto: str, quien, *, lotes: bool):
    """El contrato con una partida de control del `presupuesto` de su obra (se crea si no existe:
    de vivienda con `lotes`, de urbanización sin ellos) en su alcance. Directo en la base: el
    presupuesto sin versiones y la partida sin lote."""
    del_presupuesto, _ = Presupuesto.objects.get_or_create(
        obra=elegido.obra,
        nombre=presupuesto,
        defaults={
            "archivo_de_opus": presupuesto,
            "familia_de_opus": presupuesto,
            "nivel_de_lotificacion": 2 if lotes else None,
        },
    )
    concepto = Renglon.objects.create(
        presupuesto=del_presupuesto,
        opus_id=Renglon.objects.count() + 1,
        tipo=TipoDeRenglon.CONCEPTO,
        nivel=2,
        descripcion=f"Concepto de {presupuesto}",
    )
    partida = PartidaDeControl.objects.create(
        renglon=concepto, presupuesto=del_presupuesto, creada_por=quien
    )
    RenglonDelAlcance.objects.create(contrato=elegido, posicion=partida, precio=D("1000"))
    return elegido


def test_las_de_vivienda_y_las_de_urbanizacion_van_juntas_bajo_su_obra(bosques, admin, director):
    """Historia 30: el pago es al contratista del contrato, no por presupuesto. En Bosques, Ramírez
    trabaja en el prototipo (vivienda) y Alvarado en los accesos (urbanización)."""
    ramirez = _con_alcance_en(contrato(bosques, "Ramírez", admin), "Prototipo", admin, lotes=True)
    alvarado = _con_alcance_en(
        contrato(bosques, "Alvarado", admin, tipo="subcontrato"), "Accesos", admin, lotes=False
    )
    autorizada(ramirez, admin, 1, liquido="9280")
    autorizada(alvarado, admin, 1, liquido="4640")
    assert {p.nombre: p.tipo for p in Presupuesto.objects.filter(obra=bosques)} == {
        "Accesos": TipoDePresupuesto.URBANIZACION,
        "Prototipo": TipoDePresupuesto.VIVIENDA,
    }

    [de_bosques] = por_pagar.reporte(director).obras

    assert [(r.contratista, r.por_pagar) for r in de_bosques.renglones] == [
        ("Alvarado", D("4640.00")),
        ("Ramírez", D("9280.00")),
    ]
    assert de_bosques.subtotal == D("13920.00")


def test_cada_obra_lleva_su_subtotal_y_el_reporte_su_total(director, de_la_semana):
    reporte = por_pagar.reporte(director)

    assert [(o.obra.nombre, o.subtotal) for o in reporte.obras] == [
        ("Bosques", D("10920.00")),
        ("Cerro", D("2320.00")),
    ]
    assert reporte.total == D("13240.00")


def test_una_obra_sin_nada_por_pagar_no_aparece(bosques, cerro, admin, director):
    autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")
    pagada = autorizada(contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320")
    pagar(pagada, admin, "2320")

    assert [o.obra.nombre for o in por_pagar.reporte(director).obras] == ["Bosques"]


def test_sin_nada_por_pagar_en_ninguna_obra_el_reporte_va_vacio(bosques, cerro, admin, director):
    de_bosques = autorizada(contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280")
    de_cerro = autorizada(contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320")
    # El control: antes de pagarlas, las dos obras salen.
    assert [o.obra.nombre for o in por_pagar.reporte(director).obras] == ["Bosques", "Cerro"]
    pagar(de_bosques, admin, "9280")
    pagar(de_cerro, admin, "2320")

    reporte = por_pagar.reporte(director)

    assert (reporte.obras, reporte.total) == ([], D("0.00"))


def test_solo_entran_las_obras_donde_abre_los_pagos_y_ve_costos(
    bosques, cerro, admin, de_la_semana
):
    usuario = con_rol(admin, crear_usuario("pagos-en-bosques"), bosques, "pagos.ver", "costos.ver")
    con_rol(admin, usuario, cerro, "subcontratos.ver")

    reporte = por_pagar.reporte(usuario)

    assert [o.obra.nombre for o in reporte.obras] == ["Bosques"]
    assert reporte.total == D("10920.00")


def test_tambien_entran_las_obras_donde_abre_los_contratos_y_ve_costos(cerro, admin, de_la_semana):
    usuario = con_rol(
        admin, crear_usuario("contratos-en-cerro"), cerro, "subcontratos.ver", "costos.ver"
    )

    reporte = por_pagar.reporte(usuario)

    assert [o.obra.nombre for o in reporte.obras] == ["Cerro"]
    assert reporte.total == D("2320.00")


def test_lo_por_pagar_es_el_saldo_de_la_cuenta_de_pagos_del_contrato(bosques, admin, director):
    del_contrato = contrato(bosques, "Ramírez", admin)
    elegida = autorizada(del_contrato, admin, 1, liquido="9280")
    pagar(elegida, admin, "1000", "2000")

    [renglon] = por_pagar.reporte(director).obras[0].renglones
    [documento] = pagos.cuenta(del_contrato).documentos

    assert renglon.por_pagar == documento.saldo == pagos.saldo_por_pagar(del_contrato, elegida)
    assert renglon.por_pagar == D("6280.00")


def _consultas(usuario) -> int:
    with CaptureQueriesContext(connection) as consultas:
        reporte = por_pagar.reporte(usuario)
        assert all(r.contratista for o in reporte.obras for r in o.renglones)
    return len(consultas)


def test_el_numero_de_consultas_no_crece_con_las_obras(bosques, admin, director):
    def con_dos(obra):
        autorizada(contrato(obra, "Ramírez", admin), admin, 1, liquido="9280")
        autorizada(contrato(obra, "Alvarado", admin, tipo="subcontrato"), admin, 1, liquido="4640")

    con_dos(bosques)
    con_una = _consultas(director)
    con_dos(crear_obra("Lomas"))
    con_dos(crear_obra("Valle"))

    assert len(por_pagar.reporte(director).obras) == 3
    assert _consultas(director) == con_una
