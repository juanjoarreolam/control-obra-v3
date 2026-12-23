"""Cambiar o quitar el RFC de un proveedor validado (ADR 0033, spec #110, ticket #121; enmienda
del 2026-12-21): cambiarlo saca de la app sus comprobantes de todas las empresas, así que el RFC de
un proveedor validado solo lo cambia o lo quita el administrador (la facultad «Subir facturas»).
Quien edita pedidos lo ve en la ficha deshabilitado, con la razón, y sigue editando el nombre y el
correo; lo que mande a mano con otro RFC se rechaza sin guardar nada. El de uno sin validar lo
cambia compras de una vez, como siempre.

Al administrador, antes de guardar, la ficha le pide confirmar con la cifra de los comprobantes que
saldrán. Nada se guarda sin la confirmación. Al confirmar, pierde la validación, sus comprobantes
salen de la base y del bucket y el historial de cambios lo dice. Con facturas ligadas, su RFC no se
cambia ni se quita, como siempre.

Los datos son los de `compras.tests.validacion` (`escenario` y `con_comprobantes`): Luis Mora
edita pedidos; Ana Ruiz administra.
"""

import datetime
import re
from html import unescape

import pytest
from django.db.models import Q
from django.urls import reverse

from compras import facturas, proveedores
from compras import rfc as rfc_
from compras.models import Comprobante, Proveedor
from compras.tests.validacion import ACEROS, CEMENTOS, con_comprobantes, escenario
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, etiqueta, mensajes, texto
from tests.pagos_por_factura import transferencia

pytestmark = pytest.mark.django_db

NUEVO = "CDV200101XY2"
PIDE = (
    "Cambiar el RFC le quita la validación a «Cementos del Valle» y sus comprobantes salen de la "
    "app. Vuelven si el administrador lo valida de nuevo."
)
SOLO_EL_ADMINISTRADOR = "Solo el administrador cambia el RFC de un proveedor validado. Pídeselo."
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


def _deshabilitado(html: str, campo: str) -> bool:
    return "disabled" in etiqueta(html, f"#id_{campo}")


# Quien edita pedidos ve el RFC de un validado sin poder cambiarlo; el administrador, sí.


def test_compras_ve_el_rfc_de_un_validado_deshabilitado_con_la_razon(client, g):
    client.force_login(g.luis)

    html = client.get(_ficha(g.cementos)).text

    assert _deshabilitado(html, "rfc")
    assert f'value="{CEMENTOS}"' in etiqueta(html, "#id_rfc")
    assert texto(elemento(html, "#id_rfc_helptext")) == SOLO_EL_ADMINISTRADOR
    # Control: el nombre y el correo sí los edita, y al administrador el RFC le sale editable.
    assert not _deshabilitado(html, "nombre") and not _deshabilitado(html, "correo")
    client.force_login(g.ana)
    del_administrador = client.get(_ficha(g.cementos)).text
    assert not _deshabilitado(del_administrador, "rfc")
    assert SOLO_EL_ADMINISTRADOR not in del_administrador


@pytest.mark.parametrize("rfc", [NUEVO, ""], ids=["otro", "vacio"])
def test_compras_manda_otro_rfc_a_mano_y_se_rechaza_sin_guardar_nada(client, g, rfc):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=rfc, nombre="Cementos Valle")

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == SOLO_EL_ADMINISTRADOR
    assert "data-confirmacion" not in respuesta.text
    assert Proveedor.objects.get(pk=g.cementos.pk).nombre == "Cementos del Valle"
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
    # Al volver con el error, el campo pinta el RFC guardado.
    assert f'value="{CEMENTOS}"' in etiqueta(respuesta.text, "#id_rfc")


def test_compras_guarda_el_nombre_y_el_correo_sin_el_rfc_como_lo_manda_el_navegador(client, g):
    client.force_login(g.luis)

    respuesta = client.post(
        _ficha(g.cementos), {"nombre": "Cementos Valle", "correo": "ventas@cdv.mx"}
    )

    assert respuesta.status_code == 302
    assert mensajes(client.get(respuesta.url).text) == ["Cementos Valle guardado."]
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.nombre, cementos.correo) == ("Cementos Valle", "ventas@cdv.mx")
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_el_mismo_rfc_en_minusculas_y_con_espacios_no_es_un_cambio(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc="cdv190315ab1 ")

    assert respuesta.status_code == 302
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_cambiar_solo_el_nombre_o_el_correo_se_guarda_de_una_vez_y_sigue_validado(client, g):
    respuesta = _guardar(client, g.luis, g.cementos, rfc=CEMENTOS, correo="ventas@cdv.mx")

    assert respuesta.status_code == 302
    assert mensajes(client.get(respuesta.url).text) == ["Cementos del Valle guardado."]
    respuesta = _guardar(client, g.luis, g.cementos, rfc=CEMENTOS, nombre="Cementos Valle")
    assert respuesta.status_code == 302
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.nombre, cementos.correo, cementos.validado) == ("Cementos Valle", "", True)
    assert Comprobante.objects.filter(rfc_emisor=CEMENTOS).count() == 4


def test_el_rfc_de_un_proveedor_sin_validar_lo_cambia_compras_de_una_vez(client, g):
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)
    client.force_login(g.luis)
    assert not _deshabilitado(client.get(_ficha(g.aceros)).text, "rfc")

    respuesta = _guardar(client, g.luis, g.aceros, rfc="ANO210101ZZ9")

    assert respuesta.status_code == 302
    assert Proveedor.objects.get(pk=g.aceros.pk).rfc == "ANO210101ZZ9"
    # Control: el del validado no.
    rechazo = _guardar(client, g.luis, g.cementos, rfc=NUEVO)
    assert texto(elemento(rechazo.text, "#id_rfc_error")) == SOLO_EL_ADMINISTRADOR


def test_si_lo_validan_entre_abrir_y_enviar_la_ficha_se_rechaza_y_no_dice_guardado(client, g):
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)
    client.force_login(g.luis)
    assert not _deshabilitado(client.get(_ficha(g.aceros)).text, "rfc")
    proveedores.validar(g.ana, Proveedor.objects.get(pk=g.aceros.pk))

    respuesta = _guardar(client, g.luis, g.aceros, rfc="ANO210101ZZ9")

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == SOLO_EL_ADMINISTRADOR
    assert "guardado" not in texto(respuesta.text)
    aceros = Proveedor.objects.get(pk=g.aceros.pk)
    assert (aceros.rfc, aceros.validado) == (ACEROS, True)


def _validado_mientras_se_guarda(monkeypatch, g, proveedor) -> None:
    """El administrador valida a `proveedor` justo antes de que `proveedores.cambiar` lo tome: la
    ficha ya se leyó sin validar, así que su RFC no llega fijo y lo que decide es lo que la vista
    le pasa a `cambiar`."""
    cambiar = proveedores.cambiar

    def validado_a_la_vez(quien, elegido, *args, **kwargs):
        proveedores.validar(g.ana, Proveedor.objects.get(pk=proveedor.pk))
        return cambiar(quien, elegido, *args, **kwargs)

    monkeypatch.setattr(proveedores, "cambiar", validado_a_la_vez)


def test_si_lo_validan_mientras_se_guarda_la_ficha_se_rechaza_igual(client, g, monkeypatch):
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)
    _validado_mientras_se_guarda(monkeypatch, g, g.aceros)

    respuesta = _guardar(client, g.luis, g.aceros, rfc="ANO210101ZZ9")

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == SOLO_EL_ADMINISTRADOR
    assert "data-confirmacion" not in respuesta.text
    aceros = Proveedor.objects.get(pk=g.aceros.pk)
    assert (aceros.rfc, aceros.validado) == (ACEROS, True)


def test_si_lo_validan_mientras_el_administrador_guarda_le_pide_confirmar(client, g, monkeypatch):
    """Control de la de arriba: al administrador, el mismo envío le pide confirmar, sin guardar."""
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)
    _validado_mientras_se_guarda(monkeypatch, g, g.aceros)

    respuesta = _guardar(client, g.ana, g.aceros, rfc="ANO210101ZZ9")

    assert _confirmacion(respuesta).startswith(
        "Cambiar el RFC le quita la validación a «Aceros del Norte» y sus comprobantes salen"
    )
    aceros = Proveedor.objects.get(pk=g.aceros.pk)
    assert (aceros.rfc, aceros.validado) == (ACEROS, True)


def test_el_servicio_tampoco_lo_cambia_sin_el_permiso(g):
    """`cambiar` no revisa permisos: la vista le dice si puede, y sin decirlo no puede."""
    with pytest.raises(proveedores.ProveedorRechazado) as rechazo:
        proveedores.cambiar(g.luis, g.cementos, g.cementos.nombre, rfc=NUEVO, confirmado=True)

    assert (str(rechazo.value), rechazo.value.campo) == (SOLO_EL_ADMINISTRADOR, "rfc")
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
    # Control: con el permiso, pide confirmar.
    with pytest.raises(proveedores.PideConfirmar):
        proveedores.cambiar(
            g.ana, g.cementos, g.cementos.nombre, rfc=NUEVO, puede_cambiar_el_rfc=True
        )


# Al administrador, cambiar o quitar el RFC de un validado le pide confirmar antes de guardar, y
# nada se guarda sin la confirmación.


@pytest.mark.parametrize(
    "cuantos, agrega",
    [
        (4, "Saldrán de la app 4 comprobantes."),
        (1, "Saldrá de la app 1 comprobante."),
        (0, "No tiene comprobantes en la app."),
    ],
)
def test_la_confirmacion_del_administrador_dice_cuantos_salen(client, g, cuantos, agrega):
    _dejar(g, cuantos)

    assert _confirmacion(_guardar(client, g.ana, g.cementos, rfc=NUEVO)) == f"{PIDE} {agrega}"
    assert _como_esta(g.cementos)[:2] == (CEMENTOS, True)


def test_quitar_el_rfc_pide_la_misma_confirmacion(client, g):
    respuesta = _guardar(client, g.ana, g.cementos, rfc="")

    assert _confirmacion(respuesta) == f"{PIDE} Saldrán de la app 4 comprobantes."
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_un_envio_directo_con_el_rfc_nuevo_sin_la_confirmacion_no_lo_guarda(client, g):
    client.force_login(g.ana)

    respuesta = client.post(
        _ficha(g.cementos), {"nombre": "Cementos del Valle", "correo": "", "rfc": NUEVO}
    )

    assert respuesta.status_code == 200
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert not Cambio.objects.filter(descripcion__startswith="Cambió el proveedor").exists()


def test_cancelar_la_confirmacion_vuelve_a_la_ficha_sin_cambiar_nada(client, g):
    respuesta = _guardar(client, g.ana, g.cementos, rfc=NUEVO)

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
    respuesta = _guardar(client, g.ana, g.cementos, rfc=rfc)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == rechazo
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_quien_sube_facturas_sin_rol_en_ninguna_obra_si_lo_cambia(client, g):
    otra = crear_administrador("otra-administradora")

    respuesta = _confirmar(client, _guardar(client, otra, g.cementos, rfc=NUEVO))

    assert respuesta.status_code == 302
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.rfc, cementos.validado) == (NUEVO, False)


# Al confirmar el cambio del RFC, el proveedor pierde la validación, sus comprobantes salen y el
# historial lo registra.


def test_al_confirmar_pierde_la_validacion_y_salen_sus_comprobantes_y_sus_xml(
    client, g, archivos_en_memoria, django_capture_on_commit_callbacks
):
    de_aceros = sorted(c.xml for c in g.c.de_aceros)
    pide = _guardar(client, g.ana, g.cementos, rfc=NUEVO)

    with django_capture_on_commit_callbacks(execute=True):
        respuesta = _confirmar(client, pide)

    assert respuesta.status_code == 302
    cementos = Proveedor.objects.get(pk=g.cementos.pk)
    assert (cementos.rfc, cementos.validado) == (NUEVO, False)
    assert not Comprobante.objects.filter(rfc_emisor__in=[CEMENTOS, NUEVO]).exists()
    assert sorted(archivos_en_memoria.objetos) == de_aceros
    assert Comprobante.objects.filter(rfc_emisor=ACEROS).count() == 2
    dicen = mensajes(client.get(respuesta.url).text)
    assert dicen == [
        "Cementos del Valle guardado.",
        "«Cementos del Valle» perdió la validación y salieron de la app 4 comprobantes: "
        "vuelven si lo validas de nuevo.",
    ]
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
    assert _como_esta(g.cementos) == (NUEVO, False, 0)
    assert len(_renglones()) == 2


def test_el_historial_dice_el_cambio_y_que_perdio_la_validacion_con_cuantos_salieron(client, g):
    _confirmar(client, _guardar(client, g.ana, g.cementos, rfc=NUEVO))

    assert _renglones() == [
        f"Cambió el proveedor «Cementos del Valle» (RFC {CEMENTOS}): RFC {CEMENTOS} → {NUEVO}.",
        "El proveedor «Cementos del Valle» perdió la validación al cambiar su RFC de "
        f"{CEMENTOS} a {NUEVO}: salieron de la app 4 comprobantes.",
    ]
    assert list(
        Cambio.objects.filter(descripcion__contains="perdió").values_list("quien", flat=True)
    ) == [g.ana.pk]


def test_al_quitarle_el_rfc_el_historial_lo_dice(client, g):
    _confirmar(client, _guardar(client, g.ana, g.cementos, rfc=""))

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


def test_con_una_factura_ligada_el_administrador_lee_el_motivo_de_las_ligadas(client, g):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)

    respuesta = _guardar(client, g.ana, g.cementos, rfc=NUEVO)

    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_LIGADA
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    # Compras lee el suyo: el RFC de un validado no lo cambia, tenga o no facturas ligadas.
    de_compras = _guardar(client, g.luis, g.cementos, rfc=NUEVO)
    assert texto(elemento(de_compras.text, "#id_rfc_error")) == SOLO_EL_ADMINISTRADOR
    with pytest.raises(proveedores.ProveedorRechazado) as rechazo:
        proveedores.cambiar(g.luis, g.cementos, g.cementos.nombre, rfc=NUEVO)
    assert str(rechazo.value) == SOLO_EL_ADMINISTRADOR
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)


def test_si_la_ligan_despues_de_abrir_la_confirmacion_al_confirmar_se_rechaza(client, g):
    pide = _guardar(client, g.ana, g.cementos, rfc=NUEVO)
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

    respuesta = _guardar(client, g.ana, g.cementos, rfc=rfc)

    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_PAGADA
    assert "data-confirmacion" not in respuesta.text
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
    # Control: el RFC de Aceros del Norte, sin pagos, sí pide confirmar.
    assert "«Aceros del Norte»" in _confirmacion(_guardar(client, g.ana, g.aceros, rfc=rfc))


def test_si_la_pagan_despues_de_abrir_la_confirmacion_al_confirmar_se_rechaza(client, g):
    pide = _guardar(client, g.ana, g.cementos, rfc=NUEVO)
    transferencia(g.ana, (g.c.a1, "700.00"), fecha=datetime.date(2026, 12, 9))

    respuesta = _confirmar(client, pide)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "#id_rfc_error")) == CON_UNA_PAGADA
    assert _como_esta(g.cementos) == (CEMENTOS, True, 4)
    assert _renglones() == []
