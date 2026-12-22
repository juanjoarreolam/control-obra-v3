"""«Registrar pago» de la estimación abre el pago de esa estimación; lo ya pagado no se ofrece, y el
contrato que ya no debe nada lleva una nota en lugar del registro.

El C-1 es el del caso base (`conftest.el_c1`): anticipo de 30 000 ($34,800.00 con IVA) y su
estimación 1, de $7,620.00; la 2, con «Muro PB» de 25 a 75 %, de $15,240.00."""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from subcontratos import contratos, pagos
from subcontratos.tests.utiles import (
    a_mediodia,
    con_rol,
    del_caso_base,
    en_lotes,
    estimacion_autorizada,
    pago_del_anticipo,
)
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto
from tests.envio import envio_al_abrir
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

NOTA = "No hay nada por pagar en este contrato."


@pytest.fixture
def estima(obra, control, residente, direccion, muros, el_c1, time_machine, archivos_en_memoria):
    """`estima(paso, dia)`: «Muro PB» del C-1 a ese paso y su siguiente estimación, autorizada."""

    def autorizada(paso, dia):
        a_mediodia(time_machine, dia)
        pb = en_lotes(muros["Muro PB"], 1)
        capturar_con_foto(archivos_en_memoria, residente, obra, pb, paso)
        return estimacion_autorizada(el_c1, control, direccion)

    return autorizada


@pytest.fixture
def e1(estima):
    return estima(25, 8)


def _url(elegido, documento=None) -> str:
    url = reverse("subcontratos:pagos", args=[elegido.pk])
    return url if documento is None else f"{url}?documento={documento}"


def _abrir(client, quien, url) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _liga_a_registrar(client, quien, estimacion) -> str | None:
    """A dónde lleva «Registrar pago» en las acciones de la página de la estimación; None si no
    sale, ni ahí ni en el resto de la página."""
    html = _abrir(client, quien, reverse("subcontratos:estimacion", args=[estimacion.pk]))
    assert "líquido a pagar" in elemento(html, "#contenido")
    if "Registrar pago" not in html:
        return None
    acciones = elemento(html, "[data-acciones-de-la-estimacion]")
    return unescape(re.search(r'<a [^>]*href="([^"]*)"[^>]*>Registrar pago</a>', acciones)[1])


def _paga(quien, estimacion, monto) -> None:
    pagos.registrar(
        quien,
        estimacion.contrato,
        estimacion=estimacion,
        fecha=datetime.date(2026, 10, 8),
        monto=D(monto),
        referencia="SPEI",
    )


def _se_ofrecen(html) -> list[str]:
    """Los documentos con «Pagar» o «Se paga» en la tabla."""
    return [
        re.search(r'data-documento="([^"]*)"', d)[1]
        for d in elementos(html, "[data-documento]")
        if "Pagar" in d or "Se paga" in d
    ]


def test_registrar_pago_de_la_estimacion_abre_su_pago_aunque_se_deba_el_anticipo(
    client, contabilidad_de_serie, el_c1, e1
):
    liga = _liga_a_registrar(client, contabilidad_de_serie, e1)
    assert liga == pagos.para_registrar(el_c1, e1)

    html = _abrir(client, contabilidad_de_serie, liga)
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Estimación 1"
    assert 'value="7620.00"' in elemento(html, "#id_monto")
    # Control: sin documento en la dirección, el primero con saldo.
    sin_documento = _abrir(client, contabilidad_de_serie, _url(el_c1))
    assert texto(elemento(sin_documento, "#registrar")) == "Registrar pago · Anticipo"
    assert 'value="34800.00"' in elemento(sin_documento, "#id_monto")


def test_quien_ve_la_estimacion_y_no_registra_pagos_no_ve_registrar_pago(
    client, direccion, contabilidad_de_serie, el_c1, e1
):
    assert _liga_a_registrar(client, direccion, e1) is None
    # Control: la misma estimación, con su saldo, a quien sí registra.
    assert _liga_a_registrar(client, contabilidad_de_serie, e1) == _url(el_c1, e1.pk)


def test_sin_anticipo_ni_estimaciones_autorizadas_sigue_su_texto_y_no_la_nota(
    client, obra, control, direccion, contabilidad_de_serie, muros
):
    sin_documentos = del_caso_base(obra, control, direccion, muros, anticipos=())

    html = _abrir(client, contabilidad_de_serie, _url(sin_documentos))
    assert texto(elemento(html, "[data-que-se-le-debe]")) == (
        "Qué se le debe Sin anticipo ni estimaciones autorizadas."
    )
    assert NOTA not in html and "data-registrar-pago" not in html


def test_con_todo_pagado_una_nota_toma_el_lugar_del_registro(
    client, obra, direccion, contabilidad_de_serie, el_c1, e1
):
    pago_del_anticipo(contabilidad_de_serie, el_c1, "34800")
    _paga(contabilidad_de_serie, e1, "7619.99")
    # Control: con un centavo por pagar, sigue el registro.
    casi = _abrir(client, contabilidad_de_serie, _url(el_c1))
    assert "data-registrar-pago" in casi and NOTA not in casi

    _paga(contabilidad_de_serie, e1, "0.01")
    sin_costos = con_rol(obra, direccion, "Paga", "pagos.registrar")
    for quien in (contabilidad_de_serie, sin_costos):
        for documento in (None, e1.pk):
            html = _abrir(client, quien, _url(el_c1, documento))
            assert texto(elemento(html, "[data-nada-por-pagar]")) == NOTA
            assert "data-registrar-pago" not in html
            assert len(elementos(html, "[data-documento]")) == 2
            assert _se_ofrecen(html) == []
            assert "Pagar</span></th>" not in html and 'aria-current="true"' not in html
    assert "$" not in elemento(html, "#contenido")

    # Quien no registra pagos nunca tuvo el registro: tampoco la nota.
    assert NOTA not in _abrir(client, direccion, _url(el_c1))


@pytest.mark.parametrize(
    ("pagado", "por_pagar"),
    [(None, "7620.00"), ("7120", "500.00"), ("7520", "100.00")],
    ids=["se-debe-mas", "se-debe-lo-mismo", "se-debe-menos"],
)
def test_lo_que_esta_a_favor_no_se_resta_de_lo_que_se_debe(
    client, control, direccion, contabilidad_de_serie, el_c1, e1, pagado, por_pagar
):
    """$500.00 a favor en el anticipo: el neto del contrato es de más, de cero o de menos, y se
    sigue registrando lo que falta de la estimación."""
    # Paga $29,500.00 y el anticipo de 30 000 se cambia por uno que con IVA es de $29,000.00.
    pago_del_anticipo(contabilidad_de_serie, el_c1, "29500")
    cambio = contratos.proponer_cambio(
        control,
        el_c1,
        "Baja el anticipo",
        contratos.SinAnticipo(el_c1.anticipos.get()),
        contratos.Anticipo(D("25000"), datetime.date(2026, 10, 5)),
    )
    contratos.autorizar_cambio(direccion, cambio)
    assert pagos.saldo_por_pagar(el_c1) == D("-500.00")
    if pagado:
        _paga(contabilidad_de_serie, e1, pagado)

    html = _abrir(client, contabilidad_de_serie, _url(el_c1))
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Estimación 1"
    assert f'value="{por_pagar}"' in elemento(html, "#id_monto")
    assert _se_ofrecen(html) == [str(e1.pk)]
    assert NOTA not in html

    # Control: pagada la estimación, ya no se debe nada aunque sigan los $500.00 a favor.
    _paga(contabilidad_de_serie, e1, por_pagar)
    pagada = _abrir(client, contabilidad_de_serie, _url(el_c1))
    assert texto(elemento(pagada, "[data-nada-por-pagar]")) == NOTA
    assert "data-registrar-pago" not in pagada


def test_un_envio_de_una_pestana_vieja_a_un_contrato_pagado_se_contesta_como_siempre(
    client, contabilidad_de_serie, el_c1
):
    client.force_login(contabilidad_de_serie)
    datos = {"fecha": "2026-10-06", "referencia": "SPEI 1", "monto": "34800"}
    primera = envio_al_abrir(client, _url(el_c1)) | datos
    otra = envio_al_abrir(client, _url(el_c1)) | datos

    registrado = client.post(_url(el_c1), primera, follow=True).text
    assert mensajes(registrado) == ["Pago registrado."]
    assert texto(elemento(registrado, "[data-nada-por-pagar]")) == NOTA

    assert mensajes(client.post(_url(el_c1), otra, follow=True).text) == [
        "El C-1 no tiene qué pagar."
    ]
    (repetido,) = mensajes(client.post(_url(el_c1), primera, follow=True).text)
    assert "ya se había enviado" in repetido
    assert len(pagos.de(el_c1)) == 1


def test_la_estimacion_pagada_no_ofrece_pagarla_y_la_pagada_en_parte_si(
    client, obra, direccion, contabilidad_de_serie, el_c1, e1, estima
):
    e2 = estima(75, 9)
    pago_del_anticipo(contabilidad_de_serie, el_c1, "34800")
    _paga(contabilidad_de_serie, e1, "7000")
    # A quien no ve costos se le ofrece lo mismo, sin montos.
    sin_costos = con_rol(obra, direccion, "Paga", "pagos.registrar")
    # Control: la 1, pagada en parte.
    for quien in (contabilidad_de_serie, sin_costos):
        html = _abrir(client, quien, _url(el_c1, e2.pk))
        assert _se_ofrecen(html) == [str(e1.pk), str(e2.pk)]
    assert "$" not in elemento(html, "[data-que-se-le-debe]")
    assert _liga_a_registrar(client, contabilidad_de_serie, e1) == _url(el_c1, e1.pk)

    _paga(contabilidad_de_serie, e1, "620")
    for quien in (contabilidad_de_serie, sin_costos):
        html = _abrir(client, quien, _url(el_c1))
        assert _se_ofrecen(html) == [str(e2.pk)]
    assert _liga_a_registrar(client, contabilidad_de_serie, e1) is None
    assert _liga_a_registrar(client, contabilidad_de_serie, e2) == _url(el_c1, e2.pk)


def test_una_direccion_vieja_de_la_estimacion_pagada_la_sigue_nombrando_y_rechaza_el_monto(
    client, contabilidad_de_serie, el_c1, e1, estima
):
    e2 = estima(75, 9)
    _paga(contabilidad_de_serie, e1, "7620")

    vieja = _url(el_c1, e1.pk)
    html = _abrir(client, contabilidad_de_serie, vieja)
    assert texto(elemento(html, "#registrar")) == "Registrar pago · Estimación 1"
    # Su renglón es el elegido: se marca y dice «Se paga», aunque ya no deba nada.
    renglon = elemento(html, f"[data-documento={e1.pk}]")
    assert 'aria-current="true"' in etiqueta(html, f"[data-documento={e1.pk}]")
    assert texto(elemento(renglon, "[data-pagar]")) == "Se paga"
    datos = {"fecha": "2026-10-09", "referencia": "SPEI 2", "monto": "100"}
    rechazo = client.post(vieja, envio_al_abrir(client, vieja) | datos).text
    assert "rebasa el saldo por pagar de la Estimación 1" in elemento(
        rechazo, "[data-registrar-pago]"
    )
    assert texto(elemento(rechazo, "#registrar")) == "Registrar pago · Estimación 1"
    assert pagos.saldo_por_pagar(el_c1, e2) == e2.liquido
