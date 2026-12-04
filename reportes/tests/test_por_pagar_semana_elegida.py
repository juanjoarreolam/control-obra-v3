"""La semana elegida de «Por pagar a contratistas» (spec #909, #911): por omisión la semana en
curso; cualquier día lleva a su semana de lunes a domingo; una futura se regresa a la en curso; en
una semana pasada entra lo autorizado dentro de ella y no lo de después, con el saldo a hoy. Hoy es
el jueves 3 de diciembre de 2026 (semana en curso: del lunes 30 de noviembre al domingo 6 de
diciembre)."""

import datetime
from decimal import Decimal as D

import pytest

from reportes import por_pagar
from reportes.tests.utiles_por_pagar import autorizada, contrato, momento
from subcontratos.models import PagoDelContrato

pytestmark = pytest.mark.django_db

DEL_23 = (datetime.date(2026, 11, 23), datetime.date(2026, 11, 29))
DEL_30 = (datetime.date(2026, 11, 30), datetime.date(2026, 12, 6))
DEL_7 = (datetime.date(2026, 12, 7), datetime.date(2026, 12, 13))
# El domingo 6 de diciembre a las 23:30 en Ciudad de México: en UTC ya es el lunes 7.
DOMINGO_EN_LA_NOCHE = datetime.datetime(2026, 12, 7, 5, 30, tzinfo=datetime.UTC)
# El lunes 7 de diciembre a las 0:00 en Ciudad de México.
LUNES_A_LAS_0_00 = datetime.datetime(2026, 12, 7, 6, 0, tzinfo=datetime.UTC)


def _semana(usuario, dia=None) -> tuple[datetime.date, datetime.date]:
    semana = por_pagar.reporte(usuario, dia).semana
    return semana.inicio, semana.fin


def test_sin_elegir_es_la_semana_en_curso(director):
    assert _semana(director) == DEL_30


@pytest.mark.parametrize("dia", [25, 23, 29])
def test_un_dia_lleva_a_su_semana_de_lunes_a_domingo(director, dia):
    assert _semana(director, datetime.date(2026, 11, dia)) == DEL_23


def test_una_semana_futura_regresa_a_la_en_curso(director):
    assert _semana(director, datetime.date(2026, 12, 7)) == DEL_30


def test_el_domingo_de_la_semana_en_curso_se_queda_en_ella(director):
    assert _semana(director, datetime.date(2026, 12, 6)) == DEL_30


def test_la_semana_en_curso_cambia_el_lunes_a_las_0_00_de_ciudad_de_mexico(time_machine, director):
    time_machine.move_to(DOMINGO_EN_LA_NOCHE, tick=False)
    assert _semana(director) == DEL_30
    # El lunes 7 todavía no llega: sigue siendo una semana futura.
    assert _semana(director, datetime.date(2026, 12, 7)) == DEL_30

    # El control: media hora después ya es la semana siguiente.
    time_machine.move_to(LUNES_A_LAS_0_00, tick=False)
    assert _semana(director) == DEL_7
    assert _semana(director, datetime.date(2026, 12, 7)) == DEL_7


def test_el_domingo_en_la_noche_lo_autorizado_en_la_semana_no_pasa_a_anteriores(
    time_machine, bosques, admin, director
):
    autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280", autorizada_en=momento(2, 12)
    )

    time_machine.move_to(DOMINGO_EN_LA_NOCHE, tick=False)
    [de_la_semana] = por_pagar.reporte(director).obras
    time_machine.move_to(LUNES_A_LAS_0_00, tick=False)
    [de_la_siguiente] = por_pagar.reporte(director).obras

    assert [r.folio for r in de_la_semana.renglones] == ["C-1 · E-1"]
    assert de_la_semana.anteriores == []
    # El control: el lunes a las 0:00 ya es un pendiente de semanas anteriores.
    assert de_la_siguiente.renglones == []
    assert [r.folio for r in de_la_siguiente.anteriores] == ["C-1 · E-1"]


def _folios(reporte) -> dict[str, list[str]]:
    return {o.obra.nombre: [r.folio for r in o.renglones] for o in reporte.obras}


def test_en_una_semana_pasada_entra_lo_autorizado_en_ella_y_lo_de_despues_no(
    bosques, cerro, admin, director
):
    """Bosques: Alvarado autorizada el domingo 29 a las 23:59 y Ramírez el lunes 23 a las 0:00;
    Cerro: Zúñiga el lunes 30 a las 0:00, ya de la semana siguiente."""
    autorizada(
        contrato(bosques, "Alvarado", admin),
        admin,
        1,
        liquido="4640",
        autorizada_en=momento(29, 11, 23, 59),
    )
    autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="9280", autorizada_en=momento(23, 11)
    )
    autorizada(
        contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320", autorizada_en=momento(30, 11)
    )

    de_la_pasada = por_pagar.reporte(director, datetime.date(2026, 11, 25))
    en_curso = por_pagar.reporte(director)

    assert _folios(de_la_pasada) == {"Bosques": ["C-1 · E-1", "C-2 · E-1"]}
    assert [r.contratista for r in de_la_pasada.obras[0].renglones] == ["Alvarado", "Ramírez"]
    assert de_la_pasada.total == D("13920.00")
    # El control: la del lunes 30 sí es de la semana en curso.
    assert _folios(en_curso)["Cerro"] == ["C-1 · E-1"]


def test_en_una_semana_pasada_el_saldo_es_a_hoy(bosques, admin, director):
    elegida = autorizada(
        contrato(bosques, "Ramírez", admin), admin, 1, liquido="5800", autorizada_en=momento(25, 11)
    )
    PagoDelContrato.objects.create(
        contrato=elegida.contrato,
        estimacion=elegida,
        fecha=datetime.date(2026, 12, 2),
        monto=D("2000"),
        referencia="SPEI 1",
        registrado_por=admin,
    )

    [renglon] = por_pagar.reporte(director, datetime.date(2026, 11, 25)).obras[0].renglones

    assert (renglon.liquido, renglon.pagado, renglon.por_pagar) == (
        D("5800.00"),
        D("2000.00"),
        D("3800.00"),
    )
