"""El cambio de IVA por autorizar dice qué pasa con el anticipo (spec #846, ticket #863): lo ya
pagado conserva el IVA con que se pagó (ADR 0028), así que la línea del IVA dice de cuánto a cuánto
pasa lo que falta por pagar, con la regla de `subcontratos.pagos`. Quien no ve costos lo lee sin
montos; un cambio ya autorizado o rechazado dice solo lo que se propuso: «El IVA pasa a …».

El caso base, el de P1 (#862): el C-1, autorizado, con IVA de 8 %, retención de 5 % y un anticipo
de $100,000.00 (`utiles.con_anticipo`), y un cambio por autorizar que control de obra propone y
pasa el IVA a 16 %. Con $54,000.00 pagados a 8 % quedan cubiertos $50,000.00 del anticipo: lo que
falta son los otros $50,000.00, $54,000.00 con el IVA de hoy y $58,000.00 con el propuesto."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from subcontratos import contratos, pagos
from subcontratos.tests.utiles import (
    anticipo_por_cambio,
    autorizado,
    cambio_de_iva,
    con_alcance,
    con_anticipo,
    con_rol,
    contrato,
    del_c2,
    iva_por_cambio,
    pago_del_anticipo,
    sin_anticipo_por_cambio,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PARTE_PAGADA = (
    "El IVA pasa a 16 %. Lo ya pagado del anticipo conserva su IVA; lo que falta por pagar pasa "
    "de $54,000.00 a $58,000.00."
)


@pytest.fixture
def c1(obra, control, direccion, muros):
    return con_anticipo(obra, control, direccion, muros)


def _pantalla(client, quien, cambio) -> str:
    """La pantalla del contrato del cambio, como la lee `quien`."""
    client.force_login(quien)
    return client.get(reverse("subcontratos:contrato", args=[cambio.contrato_id])).text


def _el_cambio(client, quien, cambio) -> str:
    """El bloque del cambio en la pantalla del contrato, como lo lee `quien`."""
    return elemento(_pantalla(client, quien, cambio), f"#cambio-{cambio.pk}")


def _lineas(client, quien, cambio) -> list[str]:
    """Lo que cambia, una línea por modificación, como lo lee `quien`."""
    return [texto(m) for m in elementos(_el_cambio(client, quien, cambio), "[data-modificacion]")]


# Quien ve costos lee de cuánto a cuánto pasa lo que falta por pagar del anticipo.


def test_con_parte_pagada_el_cambio_dice_que_lo_pagado_conserva_su_iva_y_cuanto_falta(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, cambio) == [PARTE_PAGADA]


def test_con_el_anticipo_pagado_completo_el_cambio_dice_que_no_cambia(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "108000")
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 16 %. El anticipo ya está pagado y no cambia."
    ]


def test_con_saldo_a_favor_el_cambio_dice_que_el_anticipo_ya_esta_pagado_y_no_cambia(
    client, control, direccion, contabilidad_de_serie, c1
):
    # Los $108,000.00 pagados cubren el anticipo de $100,000.00, que otro cambio quita; queda el
    # de $50,000.00 del 6 oct, que cuenta: $54,000.00 a 8 % y $54,000.00 a favor.
    quitado = c1.anticipos.get()
    anticipo_por_cambio(c1, control, direccion, 50000, 6)
    pago_del_anticipo(contabilidad_de_serie, c1, "108000")
    sin_anticipo_por_cambio(c1, control, direccion, quitado)
    assert pagos.saldo_por_pagar(c1) == D("-54000.00")
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 16 %. El anticipo ya está pagado y no cambia."
    ]
    # Y no cambia: lo de más se pagó a 8 % y a 8 % queda a favor.
    contratos.autorizar_cambio(direccion, cambio)
    assert pagos.saldo_por_pagar(c1) == D("-54000.00")


def test_con_nada_pagado_el_cambio_dice_de_cuanto_a_cuanto_pasa_el_anticipo(
    client, control, direccion, c1
):
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 16 %. Lo que falta por pagar del anticipo pasa de $108,000.00 a $116,000.00."
    ]


def test_al_reves_el_cambio_a_8_dice_que_lo_que_falta_baja(
    client, obra, control, direccion, contabilidad_de_serie, muros
):
    elegido = con_anticipo(obra, control, direccion, muros, iva="16")
    pago_del_anticipo(contabilidad_de_serie, elegido, "58000")
    cambio = cambio_de_iva(elegido, control, "8")

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 8 %. Lo ya pagado del anticipo conserva su IVA; lo que falta por pagar "
        "pasa de $58,000.00 a $54,000.00."
    ]


def test_el_cambio_a_0_tambien_dice_que_pasa_con_el_anticipo(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "0")

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 0 %. Lo ya pagado del anticipo conserva su IVA; lo que falta por pagar "
        "pasa de $54,000.00 a $50,000.00."
    ]
    # Y es lo que queda: los otros $50,000.00 del anticipo, sin IVA.
    contratos.autorizar_cambio(direccion, cambio)
    assert pagos.saldo_por_pagar(c1) == D("50000.00")


def test_lo_que_el_cambio_dice_es_lo_que_queda_al_autorizarlo(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")
    assert "a $58,000.00." in texto(_el_cambio(client, direccion, cambio))

    contratos.autorizar_cambio(direccion, cambio)

    client.force_login(contabilidad_de_serie)
    html = client.get(reverse("subcontratos:pagos", args=[c1.pk])).text
    assert texto(elemento(html, "[data-cuenta-del-contrato]")).endswith(
        "Saldo por pagar $58,000.00"
    )


# Sin anticipos que cuenten, o si el cambio no toca el IVA, la línea no dice nada del anticipo.


def test_sin_anticipos_el_cambio_dice_solo_que_el_iva_pasa(client, obra, control, direccion, muros):
    elegido = contrato(obra, control, iva=D("8"))
    con_alcance(elegido, muros["Muro PB"], D("400000"), 1)
    autorizado(elegido, control, direccion)
    cambio = cambio_de_iva(elegido, control, "16")

    assert _lineas(client, direccion, cambio) == ["El IVA pasa a 16 %"]


def test_el_contrato_que_ya_iba_con_solo_anticipos_de_antes_del_alta_dice_solo_que_el_iva_pasa(
    client, obra, control, direccion, contabilidad_de_serie, muros, c1
):
    # Su anticipo de $30,000.00 del 5 oct es de antes de su alta: ya va en su saldo por amortizar.
    elegido = del_c2(obra, control, direccion, muros, iva=D("8"))
    uno, dos = cambio_de_iva(elegido, control, "16"), cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, uno) == ["El IVA pasa a 16 %"]
    # Control: el C-1, nuevo, con su anticipo de $100,000.00 sin pagar, sí lo dice.
    assert _lineas(client, direccion, dos) == [
        "El IVA pasa a 16 %. Lo que falta por pagar del anticipo pasa de $108,000.00 a $116,000.00."
    ]


def test_el_anticipo_quitado_ya_pagado_no_cuenta_y_el_cambio_dice_solo_que_el_iva_pasa(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    sin_anticipo_por_cambio(c1, control, direccion, c1.anticipos.get())
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, cambio) == ["El IVA pasa a 16 %"]


def test_un_cambio_que_solo_mueve_la_retencion_no_dice_nada_del_anticipo(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    retencion = contratos.proponer_cambio(
        control, c1, "Corrige la retención", contratos.Retencion(D("3"), c1.retenciones.get())
    )
    iva = cambio_de_iva(c1, control, "16")

    assert _lineas(client, direccion, retencion) == ["Retención: de 5 % a 3 %"]
    # Control: el de IVA del mismo contrato sí dice qué pasa con el anticipo.
    assert _lineas(client, direccion, iva) == [PARTE_PAGADA]


# Quien no ve costos lo lee sin montos.


@pytest.fixture
def sin_costos(obra, direccion):
    return con_rol(obra, direccion, "Supervisor", "subcontratos.ver")


def test_sin_costos_con_parte_pagada_lee_que_lo_pagado_conserva_su_iva_sin_montos(
    client, control, direccion, contabilidad_de_serie, sin_costos, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")

    pantalla = _pantalla(client, sin_costos, cambio)

    assert _lineas(client, sin_costos, cambio) == [
        "El IVA pasa a 16 %. Lo ya pagado del anticipo conserva su IVA."
    ]
    assert "$" not in texto(elemento(pantalla, f"#cambio-{cambio.pk}"))
    # Ni en el resto de la pantalla, con ningún formato: lo que falta hoy y con el IVA propuesto.
    falta = (D("54000"), D("58000"))
    assert [m for m in falta if muestra_monto(pantalla, m)] == []
    # Control: quien ve costos lee en ese mismo cambio de cuánto a cuánto.
    assert "de $54,000.00 a $58,000.00" in texto(_el_cambio(client, direccion, cambio))
    assert all(muestra_monto(_pantalla(client, direccion, cambio), m) for m in falta)


def test_sin_costos_con_el_anticipo_pagado_completo_lee_lo_mismo_que_quien_los_ve(
    client, control, direccion, contabilidad_de_serie, sin_costos, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "108000")
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, sin_costos, cambio) == [
        "El IVA pasa a 16 %. El anticipo ya está pagado y no cambia."
    ]


def test_sin_costos_con_nada_pagado_lee_solo_que_el_iva_pasa(
    client, control, direccion, sin_costos, c1
):
    cambio = cambio_de_iva(c1, control, "16")

    assert _lineas(client, sin_costos, cambio) == ["El IVA pasa a 16 %"]
    # Control: quien ve costos sí lee lo que falta del anticipo.
    assert "de $108,000.00 a $116,000.00" in texto(_el_cambio(client, direccion, cambio))


# Lo lee quien lo propuso: control de obra o el residente, que no lo autorizan.


@pytest.mark.parametrize("propone", ["control", "residente"])
def test_quien_propuso_el_cambio_lee_lo_mismo_que_direccion(
    request, client, direccion, contabilidad_de_serie, c1, propone
):
    quien = request.getfixturevalue(propone)
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, quien, "16")

    assert _lineas(client, quien, cambio) == [PARTE_PAGADA]
    assert _lineas(client, direccion, cambio) == [PARTE_PAGADA]


# Un cambio ya autorizado o rechazado dice solo lo que se propuso.


def test_un_cambio_autorizado_dice_solo_que_el_iva_pasa(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")
    assert _lineas(client, direccion, cambio) == [PARTE_PAGADA]

    contratos.autorizar_cambio(direccion, cambio)

    assert _lineas(client, direccion, cambio) == ["El IVA pasa a 16 %"]


def test_un_cambio_rechazado_dice_solo_que_el_iva_pasa(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")
    assert _lineas(client, direccion, cambio) == [PARTE_PAGADA]

    contratos.rechazar_cambio(direccion, cambio, "No se justifica")

    assert _lineas(client, direccion, cambio) == ["El IVA pasa a 16 %"]


# La frase sale de lo que la autorización haría hoy: si hoy se rechazaría, o si ya no le cambia el
# IVA al contrato, el cambio dice solo lo que se propuso.


def test_un_cambio_que_hoy_se_rechazaria_dice_solo_que_el_iva_pasa(
    client, control, direccion, contabilidad_de_serie, c1
):
    otro = anticipo_por_cambio(c1, control, direccion, 50000, 6).anticipos.get(monto=50000)
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Corrige el IVA y quita el anticipo",
        contratos.Iva(D("16")),
        contratos.SinAnticipo(otro),
    )
    # Otro cambio quita antes ese anticipo: hoy la autorización rechazaría el primero.
    sin_anticipo_por_cambio(c1, control, direccion, otro)
    assert contratos.plan_del_cambio(cambio).rechazo == (
        "Un anticipo que el cambio quita ya no está en el contrato."
    )

    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 16 %",
        "Se quita el anticipo del 06/10/2026 por $50,000.00",
    ]
    # Control: un cambio de IVA que hoy sí se autorizaría, en el mismo contrato, lo dice.
    assert _lineas(client, direccion, cambio_de_iva(c1, control, "16")) == [PARTE_PAGADA]


def test_un_cambio_al_iva_que_el_contrato_ya_tiene_no_dice_nada_del_anticipo(
    client, control, direccion, contabilidad_de_serie, c1
):
    pago_del_anticipo(contabilidad_de_serie, c1, "54000")
    cambio = cambio_de_iva(c1, control, "16")
    # Otro cambio lo pasa antes a 16 %: autorizar el primero ya no le cambia el IVA.
    iva_por_cambio(c1, control, direccion, "16")

    assert _lineas(client, direccion, cambio) == ["El IVA pasa a 16 %"]
    # Control: uno que lo regresa a 8 %, en el mismo contrato, sí dice qué pasa con el anticipo.
    assert _lineas(client, direccion, cambio_de_iva(c1, control, "8")) == [
        "El IVA pasa a 8 %. Lo ya pagado del anticipo conserva su IVA; lo que falta por pagar "
        "pasa de $58,000.00 a $54,000.00."
    ]


# Los porcentajes, como los dice el contrato: sin decimales si no los tienen.


def test_el_iva_y_la_retencion_con_decimales_los_dicen_a_centesimos(client, control, direccion, c1):
    cambio = contratos.proponer_cambio(
        control,
        c1,
        "Corrige el IVA y la retención",
        contratos.Iva(D("10.5")),
        contratos.Retencion(D("2.5"), c1.retenciones.get()),
    )

    # El anticipo de $100,000.00, sin pagar: a 8 %, $108,000.00; a 10.50 %, $110,500.00.
    assert _lineas(client, direccion, cambio) == [
        "El IVA pasa a 10.50 %. Lo que falta por pagar del anticipo pasa de $108,000.00 a "
        "$110,500.00.",
        "Retención: de 5 % a 2.50 %",
    ]
