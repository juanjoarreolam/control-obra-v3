"""El anticipo del contrato con el cliente con el año mal escrito, en Chromium: el calendario va de
2000 a 2100 (`cuentas.campos.CampoDeFecha`), así que el navegador detiene el envío y lo capturado
se queda a la vista. Su vista contesta un rechazo con un mensaje y la captura vacía."""

import datetime

import pytest
from django.urls import reverse

from cobro.models import Anticipo
from tests.navegador import LAPTOP, abrir
from tests.recargar_al_elegir import ESPERA

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def test_con_el_ano_mal_escrito_no_se_envia_y_lo_capturado_se_queda(navegador, control, del_valle):
    pagina = abrir(navegador, control, reverse("cobro:contrato", args=[del_valle.pk]), LAPTOP)
    pagina.get_by_text("Agregar anticipo", exact=True).click()
    captura = pagina.locator(f"form[action='{reverse('cobro:anticipos', args=[del_valle.pk])}']")
    numero, fecha, monto = (captura.locator(f"[name={n}]") for n in ("numero", "fecha", "monto"))
    agregar = captura.get_by_role("button", name="Agregar", exact=True)
    numero.fill("7")
    monto.fill("1500")
    enviados = []
    pagina.on("request", lambda r: enviados.append(r.url) if r.method == "POST" else None)

    for mal, falla in (("0026-12-01", "rangeUnderflow"), ("2101-01-01", "rangeOverflow")):
        fecha.fill(mal)
        agregar.click()
        assert fecha.evaluate("(e, falla) => e.validity[falla]", falla)
        assert (numero.input_value(), monto.input_value()) == ("7", "1500")
    assert enviados == []

    # Control: con el año corregido, el mismo botón lo envía.
    fecha.fill("2026-12-01")
    with pagina.expect_navigation(timeout=ESPERA):
        agregar.click()
    assert Anticipo.objects.get().fecha == datetime.date(2026, 12, 1)
