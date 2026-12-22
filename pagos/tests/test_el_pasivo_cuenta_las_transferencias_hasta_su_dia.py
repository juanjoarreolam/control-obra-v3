"""El pasivo al cierre de un día (el del reporte de pagos, `lo_por_pagar.al_cierre`) cuenta las
transferencias con fecha hasta ese día, también las que nombran una factura (spec #172, ticket
#175). Los datos comunes están en `tests.pagos_por_factura`."""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from compras.models import Pedido
from pagos import lo_por_pagar
from tests.pagos_por_factura import DatosComunes, transferencia

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(archivos_en_memoria):
    comunes = DatosComunes(archivos_en_memoria)
    # PE-10 ya estaba emitido el 1 Dic 2026: sale en el pasivo al cierre de los días del caso.
    emitido = datetime.datetime(2026, 12, 1, 12, tzinfo=timezone.get_current_timezone())
    Pedido.objects.filter(pk=comunes["PE-10"].pk).update(emitido_en=emitido)
    transferencia(comunes.rosa, (comunes["F-102"], "4000.00"), fecha=datetime.date(2026, 12, 10))
    return comunes


def _de_pe10_al_cierre(c, dia: int) -> list[tuple[str, D]]:
    """Los renglones de PE-10 en el pasivo de Rosa al cierre de ese día de diciembre: el folio de
    su factura (vacío en lo por facturar) y su saldo."""
    al_cierre = lo_por_pagar.al_cierre(c.rosa, datetime.date(2026, 12, dia))
    return [(r.folio, r.saldo) for r in al_cierre.renglones if r.pedido == c["PE-10"]]


def test_al_cierre_del_9_dic_f102_debe_los_4000_que_le_pagan_el_10(c):
    assert _de_pe10_al_cierre(c, 9) == [
        ("F-101", D("6000.00")),
        ("F-102", D("4000.00")),
        ("", D("9940.00")),
    ]


def test_al_cierre_del_10_dic_f102_ya_no_debe_y_f101_sigue_en_6000(c):
    assert _de_pe10_al_cierre(c, 10) == [("F-101", D("6000.00")), ("", D("9940.00"))]
