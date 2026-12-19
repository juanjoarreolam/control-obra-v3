"""El campo de fecha de los formularios (`cuentas.campos`): de 2000 a 2100, como
`cuentas.enviados.fecha`."""

import datetime

import pytest
from django import forms

from cuentas.campos import CampoDeFecha
from tests.enviados import FECHAS_FUERA

FUERA = "La fecha va de 2000 a 2100: revisa el año."


class _Formulario(forms.Form):
    fecha = CampoDeFecha(label="Fecha del pago")
    vigencia = CampoDeFecha(required=False)


@pytest.mark.parametrize("fuera", FECHAS_FUERA)
def test_una_fecha_fuera_de_2000_a_2100_se_rechaza_con_su_mensaje(fuera):
    form = _Formulario({"fecha": fuera, "vigencia": fuera})

    assert not form.is_valid()
    assert form.errors == {"fecha": [FUERA], "vigencia": [FUERA]}


@pytest.mark.parametrize("borde", ["2000-01-01", "2100-12-31"])
def test_los_dos_bordes_si_valen(borde):
    form = _Formulario({"fecha": borde})

    assert form.is_valid(), form.errors
    assert form.cleaned_data == {"fecha": datetime.date.fromisoformat(borde), "vigencia": None}


def test_se_pinta_como_el_calendario_del_navegador_con_su_fecha():
    html = str(_Formulario(initial={"fecha": datetime.date(2026, 10, 5)})["fecha"])

    assert 'type="date"' in html
    assert 'value="2026-10-05"' in html


@pytest.mark.parametrize("nombre", ["fecha", "vigencia"])
def test_el_calendario_lleva_el_mismo_rango(nombre):
    """Así el navegador dice que el año no es antes de enviar, con lo capturado a la vista."""
    html = str(_Formulario()[nombre])

    assert 'min="2000-01-01"' in html
    assert 'max="2100-12-31"' in html
