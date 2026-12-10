"""La pantalla de los gastos indirectos en Pagos (spec #36, #53): quien entra a Pagos ve la lista de
gastos de las obras que ve ahí, con el filtro por obra de Pagos, y quien tiene ahí «Registrar
pagos» los captura, los corrige y los quita. La pantalla pregunta lo mismo que el dominio: un envío
a una obra donde no registra pagos responde 403.

Los datos están en `pagos.tests.casos_de_los_gastos_indirectos`: el reloj, en el miércoles 21 oct
a las 10:00, hora de la app.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from pagos.models import GastoIndirecto
from pagos.tests.casos_de_los_gastos_indirectos import (
    HOY,
    RENTA,
    TOPOGRAFIA,
    VIGILANCIA,
    Gastos,
    dia,
)
from tests.a_la_hora import a_las
from tests.elementos import elemento, elementos, mensajes, texto
from tests.enviados import IDS, NO_SE_LEEN

pytestmark = pytest.mark.django_db

URL = reverse("pagos:gastos_indirectos")


@pytest.fixture
def c(time_machine):
    return Gastos(time_machine)


def _corregir(gasto) -> str:
    return reverse("pagos:gasto_indirecto", args=[gasto.pk])


def _quitar(gasto) -> str:
    return reverse("pagos:quitar_gasto_indirecto", args=[gasto.pk])


def _abrir(client, usuario, obra=None):
    client.force_login(usuario)
    return client.get(URL, {"obra": obra.pk} if obra else {})


def _enviar(client, usuario, obra, concepto, fecha, monto, url=URL):
    client.force_login(usuario)
    datos = {"concepto": concepto, "fecha": fecha.isoformat(), "monto": monto}
    if obra is not None:
        datos["obra"] = obra.pk
    return client.post(url, datos)


def _renglones(html: str) -> list[dict]:
    """Cada gasto de la lista, celda por celda, como se lee."""
    return [
        {
            celda: texto(elemento(renglon, f"[data-{celda}]"))
            for celda in ("fecha", "concepto", "obra", "monto", "capturo")
        }
        for renglon in elementos(elemento(html, "[data-gastos]"), "[data-gasto]")
    ]


def _conceptos(html: str) -> list[str]:
    return [r["concepto"] for r in _renglones(html)]


def _opciones(html: str, selector: str) -> list[str]:
    """Lo que ofrece el selector `selector`, como se lee."""
    return [texto(o) for o in re.findall(r"<option[^>]*>(.*?)</option>", elemento(html, selector))]


# Contabilidad captura un gasto con su obra, concepto, fecha y monto sin IVA, y queda quién y
# cuándo.


def test_c1_captura_la_renta_y_la_vigilancia_y_la_lista_de_arboleda_los_muestra(
    client, time_machine
):
    c = Gastos(time_machine, con_gastos=False)

    for concepto, fecha, monto in [
        (RENTA, dia(10, 5), "1200.00"),
        (VIGILANCIA, dia(10, 14), "850.50"),
    ]:
        respuesta = _enviar(client, c.c1, c.arboleda, concepto, fecha, monto)
        assert respuesta.status_code == 302

    html = _abrir(client, c.c1, c.arboleda).text
    assert _renglones(html) == [
        {
            "fecha": "5 Oct 2026",
            "concepto": RENTA,
            "obra": "Arboleda",
            "monto": "$1,200.00",
            "capturo": "c1 21 Oct 2026, 10:00",
        },
        {
            "fecha": "14 Oct 2026",
            "concepto": VIGILANCIA,
            "obra": "Arboleda",
            "monto": "$850.50",
            "capturo": "c1 21 Oct 2026, 10:00",
        },
    ]


def test_al_capturar_lo_dice_y_regresa_a_la_lista_con_su_filtro(client, c):
    client.force_login(c.c1)
    respuesta = client.post(
        f"{URL}?obra={c.arboleda.pk}",
        {"obra": c.arboleda.pk, "concepto": "Papelería", "fecha": "2026-10-20", "monto": "99.00"},
        follow=True,
    )

    assert respuesta.redirect_chain == [(f"{URL}?obra={c.arboleda.pk}", 302)]
    assert mensajes(respuesta.text) == ["Gasto indirecto «Papelería» capturado en Arboleda."]
    assert "Papelería" in _conceptos(respuesta.text)


@pytest.mark.parametrize(
    ("concepto", "fecha", "monto", "por_que"),
    [
        ("Papelería", dia(10, 20), "0.00", "mayor que cero"),
        ("Papelería", dia(10, 20), "-10.00", "mayor que cero"),
        ("Papelería", dia(10, 20), "10.005", "dos decimales"),
        ("", dia(10, 20), "99.00", "obligatorio"),
        ("Papelería", dia(10, 22), "99.00", "aún no llega"),
    ],
    ids=["en-cero", "negativo", "medio-centavo", "sin-concepto", "futura"],
)
def test_un_gasto_invalido_no_se_guarda_y_la_pantalla_dice_por_que(
    client, c, concepto, fecha, monto, por_que
):
    respuesta = _enviar(client, c.c1, c.arboleda, concepto, fecha, monto)

    assert respuesta.status_code == 200
    assert por_que in texto(elemento(respuesta.text, "[data-capturar-gasto]"))
    assert GastoIndirecto.objects.filter(obra=c.arboleda).count() == 2


def test_un_centavo_y_la_fecha_de_hoy_se_aceptan_en_la_pantalla(client, c):
    respuesta = _enviar(client, c.c1, c.arboleda, "Papelería", HOY, "0.01")

    assert respuesta.status_code == 302
    assert GastoIndirecto.objects.get(concepto="Papelería").monto == D("0.01")


def test_el_formulario_ofrece_las_obras_donde_registra_pagos(client, c):
    elige = "Elige una opción"
    assert _opciones(_abrir(client, c.c1).text, "#id_obra") == [elige, "Arboleda", "Cumbres"]
    # C2 registra pagos solo en Arboleda; en Cumbres es control de obra.
    assert _opciones(_abrir(client, c.c2).text, "#id_obra") == [elige, "Arboleda"]


# Corregir deja quién y cuándo lo corrigió; quitarlo lo borra.


def test_c2_corrige_la_renta_a_1300_y_la_lista_dice_1300_con_c2_y_la_hora(client, c, time_machine):
    a_las(time_machine, HOY, 12, 40)

    respuesta = _enviar(client, c.c2, None, RENTA, dia(10, 5), "1300.00", url=_corregir(c.renta))

    assert respuesta.status_code == 302
    (renta,) = [
        r for r in _renglones(_abrir(client, c.c2, c.arboleda).text) if r["concepto"] == RENTA
    ]
    assert (renta["monto"], renta["capturo"]) == ("$1,300.00", "c2 21 Oct 2026, 12:40")


def test_la_pantalla_de_la_correccion_trae_el_gasto_como_esta(client, c):
    client.force_login(c.c1)
    html = client.get(_corregir(c.renta)).text

    formulario = elemento(html, "[data-corregir-gasto]")
    assert f'value="{RENTA}"' in formulario
    assert 'value="2026-10-05"' in formulario
    assert 'value="1200.00"' in formulario


def test_una_correccion_invalida_no_cambia_el_gasto(client, c):
    respuesta = _enviar(client, c.c1, None, RENTA, dia(10, 5), "0.00", url=_corregir(c.renta))

    assert respuesta.status_code == 200
    assert "mayor que cero" in texto(elemento(respuesta.text, "[data-corregir-gasto]"))
    assert GastoIndirecto.objects.get(pk=c.renta.pk).monto == D("1200.00")


def test_c1_quita_la_vigilancia_y_ya_no_sale_en_la_lista(client, c):
    client.force_login(c.c1)
    respuesta = client.post(_quitar(c.vigilancia), follow=True)

    assert mensajes(respuesta.text) == ["Gasto indirecto «Vigilancia nocturna» quitado."]
    assert _conceptos(_abrir(client, c.c1, c.arboleda).text) == [RENTA]


def test_quitar_no_se_hace_con_get(client, c):
    client.force_login(c.c1)

    assert client.get(_quitar(c.vigilancia)).status_code == 405
    assert GastoIndirecto.objects.filter(pk=c.vigilancia.pk).exists()


# Solo quien tiene «Registrar pagos» en la obra captura, corrige o quita.


def test_c2_captura_en_cumbres_responde_403_y_en_arboleda_se_acepta(client, c):
    assert _enviar(client, c.c2, c.cumbres, "Papelería", dia(10, 20), "99.00").status_code == 403
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()

    # Control: en Arboleda, donde es contabilidad, sí.
    assert _enviar(client, c.c2, c.arboleda, "Papelería", dia(10, 20), "99.00").status_code == 302
    assert GastoIndirecto.objects.get(concepto="Papelería").obra == c.arboleda


def test_c2_corrige_o_quita_la_topografia_de_cumbres_y_responde_403_y_c1_si_la_corrige(client, c):
    corregir = _enviar(
        client, c.c2, None, TOPOGRAFIA, dia(10, 8), "600.00", url=_corregir(c.topografia)
    )
    assert corregir.status_code == 403
    assert client.post(_quitar(c.topografia)).status_code == 403
    assert GastoIndirecto.objects.get(pk=c.topografia.pk).monto == D("500.00")

    # Control: C1, contabilidad en Cumbres, sí la corrige.
    corregir = _enviar(
        client, c.c1, None, TOPOGRAFIA, dia(10, 8), "600.00", url=_corregir(c.topografia)
    )
    assert corregir.status_code == 302
    assert GastoIndirecto.objects.get(pk=c.topografia.pk).monto == D("600.00")


def test_w_sin_ver_costos_no_entra_a_pagos(client, c):
    client.force_login(c.w)

    assert client.get(URL).status_code == 403
    assert client.get(reverse("pagos:lo_por_pagar")).status_code == 403
    assert _enviar(client, c.w, c.arboleda, "Papelería", dia(10, 20), "99.00").status_code == 403
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()
    # Control: C1, que registra pagos y ve costos en Arboleda, sí entra y captura lo mismo.
    assert _abrir(client, c.c1).status_code == 200
    assert _enviar(client, c.c1, c.arboleda, "Papelería", dia(10, 20), "99.00").status_code == 302
    assert GastoIndirecto.objects.filter(concepto="Papelería").exists()


def test_direccion_ve_la_lista_sin_el_formulario_y_su_envio_responde_403(client, c):
    html = _abrir(client, c.direccion).text

    assert _conceptos(html) == [RENTA, VIGILANCIA, TOPOGRAFIA]
    assert "data-capturar-gasto" not in html
    assert "data-corregir" not in html
    assert "data-quitar" not in html
    assert (
        _enviar(client, c.direccion, c.arboleda, "Papelería", dia(10, 20), "99.00").status_code
        == 403
    )
    assert client.post(_quitar(c.renta)).status_code == 403
    assert not GastoIndirecto.objects.filter(concepto="Papelería").exists()
    # Control: C1 sí tiene el formulario y sí captura.
    html = _abrir(client, c.c1).text
    assert "data-capturar-gasto" in html
    assert elementos(elemento(html, "[data-gastos]"), "[data-corregir]")
    assert _enviar(client, c.c1, c.arboleda, "Papelería", dia(10, 20), "99.00").status_code == 302


def test_direccion_abre_la_correccion_sin_formulario_y_su_envio_responde_403(client, c):
    client.force_login(c.direccion)
    respuesta = client.get(_corregir(c.renta))

    assert respuesta.status_code == 200
    assert RENTA in texto(elemento(respuesta.text, "[data-gasto-indirecto]"))
    assert "data-corregir-gasto" not in respuesta.text
    assert "data-quitar" not in respuesta.text
    enviado = _enviar(client, c.direccion, None, RENTA, dia(10, 5), "1.00", url=_corregir(c.renta))
    assert enviado.status_code == 403
    assert GastoIndirecto.objects.get(pk=c.renta.pk).monto == D("1200.00")


def test_la_correccion_de_un_gasto_de_una_obra_que_no_ve_responde_403(client, c):
    """V ve Pagos en Arboleda y no en Cumbres, donde no ve costos."""
    client.force_login(c.v)

    assert client.get(_corregir(c.topografia)).status_code == 403
    assert client.get(_corregir(c.renta)).status_code == 200  # control


# Quien entra a Pagos ve la lista de gastos de las obras que ve ahí.


def test_direccion_ve_los_tres_y_con_el_filtro_de_cumbres_solo_la_topografia(client, c):
    assert _conceptos(_abrir(client, c.direccion).text) == [RENTA, VIGILANCIA, TOPOGRAFIA]
    html = _abrir(client, c.direccion, c.cumbres).text
    assert _conceptos(html) == [TOPOGRAFIA]
    assert "selected" in elemento(
        elemento(html, "[data-filtro-de-obra]"), f"[data-opcion={c.cumbres.pk}]"
    )


def test_v_ve_la_renta_y_la_vigilancia_y_no_la_topografia(client, c):
    html = _abrir(client, c.v).text

    assert _conceptos(html) == [RENTA, VIGILANCIA]
    assert TOPOGRAFIA not in html
    # El filtro de obra le ofrece solo Arboleda, y la lista no le ofrece corregir.
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda"]
    assert "data-corregir" not in html


def test_el_filtro_de_obra_va_sin_el_de_empresa(client, c):
    html = _abrir(client, c.c1).text

    assert "data-filtro-de-empresa" not in html
    assert _opciones(html, "[data-filtro-de-obra]") == ["Todas", "Arboleda", "Cumbres"]


@pytest.mark.parametrize("malo", ["999999", *NO_SE_LEEN], ids=["no-existe", *IDS])
def test_un_filtro_de_obra_que_no_existe_o_no_se_lee_responde_404(client, c, malo):
    client.force_login(c.c1)

    assert client.get(URL, {"obra": malo}).status_code == 404
    assert client.get(URL, {"obra": c.arboleda.pk}).status_code == 200  # control


def test_sin_gastos_la_lista_lo_dice(client, time_machine):
    c = Gastos(time_machine, con_gastos=False)

    html = _abrir(client, c.c1).text

    assert texto(elemento(html, "[data-sin-gastos]")) == "Aún no hay gastos indirectos."
    assert elementos(html, "[data-gasto]") == []


def test_pagos_liga_a_los_gastos_indirectos(client, c):
    client.force_login(c.direccion)
    html = client.get(reverse("pagos:lo_por_pagar")).text

    assert f'href="{URL}"' in elemento(html, "[data-pantallas-de-pagos]")
