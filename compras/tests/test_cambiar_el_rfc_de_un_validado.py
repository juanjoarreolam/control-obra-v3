"""Cambiar o quitar el RFC de un proveedor validado (ADR 0033, spec #110, ticket #121): lo edita
quien edita proveedores (compras o el administrador), pero antes de guardar la ficha pide
confirmar, porque el proveedor pierde la validación y sus comprobantes salen de la app; la cifra,
solo al administrador. Nada se guarda sin la confirmación. Al confirmar, pierde la validación, sus
comprobantes salen de la base y del bucket y el historial de cambios lo dice. Con facturas ligadas,
su RFC no se cambia ni se quita, como siempre.

Los datos son los de `compras.tests.validacion` (`escenario` y `con_comprobantes`).
"""

import datetime
import re
from html import unescape

import pytest
from django.db.models import Q
from django.urls import reverse

from compras import facturas
from compras import rfc as rfc_
from compras.models import Comprobante, Proveedor
from compras.tests.validacion import ACEROS, CEMENTOS, con_comprobantes, escenario
from cuentas.models import Cambio
from tests.elementos import elemento, mensajes, texto
from tests.pagos_por_factura import transferencia

pytestmark = pytest.mark.django_db

NUEVO = "CDV200101XY2"
PIDE = (
    "Cambiar el RFC le quita la validación a «Cementos del Valle» y sus comprobantes salen de la "
    "app. Vuelven si el administrador lo valida de nuevo."
)
YA_ES_DE_ACEROS = f"El RFC {ACEROS} ya es del proveedor «Aceros del Norte»."


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.c = con_comprobantes(g)
    return g


def _ficha(proveedor) -> str:
    return reverse("compras:proveedor", args=[proveedor.pk])


def _guardar(client, usuario, proveedor, *, rfc, nombre=None, correo=""):
    """Envía la ficha de `proveedor` como la llena `usuario`, sin confirmar nada."""
    client.force_login(usuario)
    datos = {"nombre": proveedor.nombre if nombre is None else nombre, "correo": correo, "rfc": rfc}
    return client.post(_ficha(proveedor), datos)


def _confirmacion(respuesta) -> str:
    assert respuesta.status_code == 200
    return texto(elemento(respuesta.text, "[data-confirmacion]"))


def _confirmar(client, respuesta):
    """Envía el formulario de la confirmación que trae `respuesta`, tal cual."""
    formulario = elemento(respuesta.text, "[data-confirmar]")
    (accion,) = re.findall(r'<form [^>]*action="([^"]+)"', formulario)
    campos = dict(re.findall(r'<input [^>]*name="([^"]+)" [^>]*value="([^"]*)"', formulario))
    campos.pop("csrfmiddlewaretoken", None)
    return client.post(unescape(accion), {k: unescape(v) for k, v in campos.items()})


def _como_esta(proveedor) -> tuple[str, bool, int]:
    """Su RFC en la base, si está validado y cuántos comprobantes de ese RFC hay."""
    proveedor = Proveedor.objects.get(pk=proveedor.pk)
    return (
        proveedor.rfc,
        proveedor.validado,
        Comprobante.objects.filter(rfc_emisor=CEMENTOS).count(),
    )


def _dejar(g, cuantos: int) -> None:
    """Deja a Cementos del Valle con solo `cuantos` de sus 4 comprobantes."""
    Comprobante.objects.filter(pk__in=[c.pk for c in g.c.de_cementos[cuantos:]]).delete()


# Cambiar o quitar el RFC de un proveedor validado pide confirmar antes de guardar, y nada se
# guarda sin la confirmación.


def test_compras_cambia_el_rfc_y_la_ficha_pide_confirmar_sin_cifra_y_sin_guardar(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=NUEVO)

    assert _confirmacion(respuesta) == PIDE
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


@pytest.mark.parametrize(
    "cuantos, agrega",
    [
        (4, "Saldrán de la app 4 comprobantes."),
        (1, "Saldrá de la app 1 comprobante."),
        (0, "No tiene comprobantes en la app."),
    ],
)
def test_al_administrador_la_confirmacion_le_agrega_cuantos_salen(client, g, cuantos, agrega):
    _dejar(g, cuantos)

    assert _confirmacion(_guardar(client, g.ana, g.cementos, rfc=NUEVO)) == f"{PIDE} {agrega}"
    # Compras lee la misma con 4, con 1 y con 0: sin cifra y sin decir si hay.
    confirmacion = _confirmacion(_guardar(client, g.luis, g.cementos, rfc=NUEVO))
    assert confirmacion == PIDE
    assert re.findall(r"\d", confirmacion) == []


def test_quitar_el_rfc_pide_la_misma_confirmacion(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc="")

    assert _confirmacion(respuesta) == PIDE
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_un_envio_directo_con_el_rfc_nuevo_sin_la_confirmacion_no_lo_guarda(client, g):
    client.force_login(g.luis)

    respuesta = client.post(
        _ficha(g.cementos), {"nombre": "Cementos del Valle", "correo": "", "rfc": NUEVO}
    )

    assert respuesta.status_code == 200
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert not Cambio.objects.filter(descripcion__startswith="Cambió el proveedor").exists()


def test_cambiar_solo_el_nombre_o_el_correo_se_guarda_de_una_vez_y_sigue_validado(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=CEMENTOS, correo="ventas@cdv.mx")

    assert respuesta.status_code == 302
    assert mensajes(client.get(respuesta.url).text) == ["Cementos del Valle guardado."]
    respuesta = _guardar(client, g.luis, g.cementos, rfc=CEMENTOS, nombre="Cementos Valle")
    assert respuesta.status_code == 302
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.nombre, cementos.correo, cementos.validado) == ("Cementos Valle", "", True)
    assert Comprobante.objects.filter(rfc_emisor=CEMENTOS).count() == 4


def test_el_mismo_rfc_en_minusculas_y_con_espacios_no_es_un_cambio(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc="cdv190315ab1 ")

    assert respuesta.status_code == 302
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_el_rfc_de_un_proveedor_sin_validar_cambia_de_una_vez(client, g):
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)

    respuesta = _guardar(client, g.luis, g.aceros, rfc="ANO210101ZZ9")

    assert respuesta.status_code == 302
    assert Proveedor.objects.get(pk=g.aceros.pk).rfc == "ANO210101ZZ9"
    # Control: el validado sí pide confirmar.
    assert _confirmacion(_guardar(client, g.luis, g.cementos, rfc=NUEVO)) == PIDE


def test_cancelar_la_confirmacion_vuelve_a_la_ficha_sin_cambiar_nada(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=NUEVO)

    cancelar = elemento(respuesta.text, "[data-cancelar]")
    (destino,) = re.findall(r'href="([^"]+)"', cancelar)
    assert (destino, texto(cancelar)) == (_ficha(g.cementos), "Cancelar")
    html = client.get(destino).text
    assert texto(elemento(html, "[data-rfc]")) == f"RFC {CEMENTOS}"
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


@pytest.mark.parametrize(
    "rfc, rechazo",
    [
        (ACEROS, YA_ES_DE_ACEROS),
        ("CDV19", rfc_.SIN_LA_FORMA.format("CDV19")),
    ],
    ids=["de-otro", "sin-la-forma"],
)
def test_las_reglas_de_siempre_rechazan_en_lugar_de_la_confirmacion(client, g, rfc, rechazo):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=rfc)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == rechazo
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


# Al confirmar el cambio del RFC, el proveedor pierde la validación, sus comprobantes salen y el
# historial lo registra.

PERDIO_PARA_COMPRAS = (
    "«Cementos del Valle» perdió la validación y sus comprobantes salieron de la app: vuelven si "
    "el administrador lo valida de nuevo."
)


def _renglones() -> list[str]:
    """Los renglones del historial de los cambios al proveedor: el de siempre y el de perder la
    validación."""
    return list(
        Cambio.objects.filter(
            Q(descripcion__startswith="Cambió el proveedor")
            | Q(descripcion__startswith="El proveedor")
        )
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )


def test_compras_confirma_y_pierde_la_validacion_y_salen_sus_comprobantes_y_sus_xml(
    client, g, archivos_en_memoria, django_capture_on_commit_callbacks
):
    de_aceros = sorted(c.xml for c in g.c.de_aceros)
    pide = _guardar(client, g.luis, g.cementos, rfc=NUEVO)

    with django_capture_on_commit_callbacks(execute=True):
        respuesta = _confirmar(client, pide)

    assert respuesta.status_code == 302
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.rfc, cementos.validado) == (NUEVO, False)
    assert not Comprobante.objects.filter(rfc_emisor__in=[CEMENTOS, NUEVO]).exists()
    assert sorted(archivos_en_memoria.objetos) == de_aceros
    assert Comprobante.objects.filter(rfc_emisor=ACEROS).count() == 2
    dicen = mensajes(client.get(respuesta.url).text)
    assert dicen == ["Cementos del Valle guardado.", PERDIO_PARA_COMPRAS]
    assert not any("en cuanto un proveedor tenga ese RFC" in m for m in dicen)


@pytest.mark.parametrize(
    "cuantos, aviso",
    [
        (
            4,
            "«Cementos del Valle» perdió la validación y salieron de la app 4 comprobantes: "
            "vuelven si lo validas de nuevo.",
        ),
        (
            1,
            "«Cementos del Valle» perdió la validación y salió de la app 1 comprobante: vuelve si "
            "lo validas de nuevo.",
        ),
        (
            0,
            "«Cementos del Valle» perdió la validación; no tenía comprobantes en la app. Sus "
            "comprobantes llegan si lo validas de nuevo.",
        ),
    ],
)
def test_al_administrador_el_aviso_le_dice_cuantos_salieron(client, g, cuantos, aviso):
    _dejar(g, cuantos)

    respuesta = _confirmar(client, _guardar(client, g.ana, g.cementos, rfc=NUEVO))

    assert mensajes(client.get(respuesta.url).text) == ["Cementos del Valle guardado.", aviso]
    assert not Proveedor.objects.get(pk=g.cementos.pk).validado


@pytest.mark.parametrize("cuantos", [4, 0])
def test_a_compras_el_aviso_no_delata_si_habia_comprobantes(client, g, cuantos):
    _dejar(g, cuantos)

    respuesta = _confirmar(client, _guardar(client, g.luis, g.cementos, rfc=NUEVO))

    assert mensajes(client.get(respuesta.url).text) == [
        "Cementos del Valle guardado.",
        PERDIO_PARA_COMPRAS,
    ]
    assert not Proveedor.objects.get(pk=g.cementos.pk).validado


def test_el_historial_dice_el_cambio_y_que_perdio_la_validacion_con_cuantos_salieron(client, g):
    _confirmar(client, _guardar(client, g.luis, g.cementos, rfc=NUEVO))

    assert _renglones() == [
        f"Cambió el proveedor «Cementos del Valle» (RFC {CEMENTOS}): RFC {CEMENTOS} → {NUEVO}.",
        "El proveedor «Cementos del Valle» perdió la validación al cambiar su RFC de "
        f"{CEMENTOS} a {NUEVO}: salieron de la app 4 comprobantes.",
    ]
    assert list(
        Cambio.objects.filter(descripcion__contains="perdió").values_list("quien", flat=True)
    ) == [g.luis.pk]


def test_al_quitarle_el_rfc_el_historial_lo_dice(client, g):
    _confirmar(client, _guardar(client, g.luis, g.cementos, rfc=""))

    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.rfc, cementos.validado) == ("", False)
    assert _renglones() == [
        f"Cambió el proveedor «Cementos del Valle» (RFC {CEMENTOS}): RFC {CEMENTOS} → vacío.",
        "El proveedor «Cementos del Valle» perdió la validación al quitarle su RFC "
        f"{CEMENTOS}: salieron de la app 4 comprobantes.",
    ]
    assert not Comprobante.objects.filter(rfc_emisor=CEMENTOS).exists()


CON_UNA_LIGADA = (
    "El proveedor «Cementos del Valle» tiene 1 factura ligada a sus pedidos: su RFC no se cambia "
    "ni se quita. Desliga antes las ligadas desde su pedido, en «Pedidos por facturar», o da de "
    "alta otro proveedor para el RFC nuevo."
)


def test_con_una_factura_ligada_el_primer_envio_ya_se_rechaza_sin_confirmacion(client, g):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)

    respuesta = _guardar(client, g.luis, g.cementos, rfc=NUEVO)

    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_LIGADA
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_si_la_ligan_despues_de_abrir_la_confirmacion_al_confirmar_se_rechaza(client, g):
    pide = _guardar(client, g.luis, g.cementos, rfc=NUEVO)
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)

    respuesta = _confirmar(client, pide)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_LIGADA
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []


# Ni con pagos que nombran una de sus facturas, ligada o ya no (spec #172). Con ella ligada, el
# motivo son los pagos: desligarla no lo arregla.

CON_UNA_PAGADA = (
    "El proveedor «Cementos del Valle» tiene 1 factura con pagos que la nombran: su RFC no se "
    "cambia ni se quita. Da de alta otro proveedor para el RFC nuevo."
)


@pytest.mark.parametrize("rfc", [NUEVO, ""], ids=["cambiarlo", "quitarlo"])
@pytest.mark.parametrize("ligada", [False, True], ids=["desligada", "ligada"])
def test_con_pagos_que_nombran_una_factura_el_primer_envio_ya_se_rechaza(client, g, ligada, rfc):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    transferencia(g.ana, (g.c.a1, "700.00"), fecha=datetime.date(2026, 12, 9))
    if not ligada:
        facturas.desligar(g.luis, g.c.a1, g.c.pedido_de_alfa)

    respuesta = _guardar(client, g.luis, g.cementos, rfc=rfc)

    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_PAGADA
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
    # Control: el RFC de Aceros del Norte, sin pagos, sí pide confirmar.
    assert "«Aceros del Norte»" in _confirmacion(_guardar(client, g.luis, g.aceros, rfc=rfc))


def test_si_la_pagan_despues_de_abrir_la_confirmacion_al_confirmar_se_rechaza(client, g):
    pide = _guardar(client, g.luis, g.cementos, rfc=NUEVO)
    transferencia(g.ana, (g.c.a1, "700.00"), fecha=datetime.date(2026, 12, 9))

    respuesta = _confirmar(client, pide)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_PAGADA
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
