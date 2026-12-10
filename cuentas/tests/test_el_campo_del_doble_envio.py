"""El campo oculto del registro común de formularios ya enviados (`cuentas.doble_envio.ConToken`,
ADR 0032): el token nace distinto cada vez que el formulario se abre y no caduca por tiempo. Sin
él, vacío o ilegible, el formulario no valida y dice «El formulario caducó: vuelve a abrirlo.»
entre sus errores generales, tal cual: también pintado entero por la plantilla común de
formularios, donde Django le antepone «(Campo oculto token)» a los errores de un campo oculto."""

import datetime
import re
import uuid
from zoneinfo import ZoneInfo

import pytest
from django import forms
from django.template.loader import render_to_string
from django.test import RequestFactory

from cuentas import doble_envio

CADUCO = "El formulario caducó: vuelve a abrirlo."
MEXICO = ZoneInfo("America/Mexico_City")


class _DePrueba(doble_envio.ConToken):
    nota = forms.CharField(required=False, label="Nota")


def _token_pintado(form) -> str:
    """El valor con que el formulario pinta su campo oculto `token`, como lo manda el navegador."""
    (valor,) = re.findall(r'<input type="hidden" name="token" value="([^"]*)"', str(form["token"]))
    return valor


def _abierto() -> str:
    """El token de un formulario recién abierto."""
    return _token_pintado(_DePrueba())


def test_cada_apertura_nace_con_otro_token():
    primero, segundo = _abierto(), _abierto()

    assert primero != segundo
    # El formato de hoy: el UUID con sus guiones, como lo pintaban el pedido nuevo y Devolver.
    assert primero == str(uuid.UUID(primero))
    assert segundo == str(uuid.UUID(segundo))


@pytest.mark.parametrize(
    "datos",
    [{}, {"token": ""}, {"token": "no-es-un-token"}],
    ids=["sin-el-campo", "vacio", "ilegible"],
)
def test_sin_token_vacio_o_ilegible_caduca_entre_los_errores_generales(datos):
    form = _DePrueba({"nota": "Llegó tarde", **datos})

    assert not form.is_valid()
    assert form.non_field_errors() == [CADUCO]
    assert "token" not in form.errors
    # Control: con el token con que nació, valida.
    abierto = _abierto()
    con_su_token = _DePrueba({"nota": "Llegó tarde", "token": abierto})
    assert con_su_token.is_valid(), con_su_token.errors
    assert con_su_token.cleaned_data["token"] == uuid.UUID(abierto)


def test_caduco_dice_si_no_valido_por_el_token_y_no_por_otro_campo():
    class _ConCantidad(doble_envio.ConToken):
        cantidad = forms.DecimalField()

    sin_token = _ConCantidad({"cantidad": "3"})
    sin_cantidad = _ConCantidad({"token": _abierto()})
    ni_uno_ni_otro = _ConCantidad({"token": "no-es-un-token"})

    assert not sin_token.is_valid() and sin_token.caduco()
    assert not ni_uno_ni_otro.is_valid() and ni_uno_ni_otro.caduco()
    # Control: el que no valida por otro campo no caducó, aunque traiga errores.
    assert not sin_cantidad.is_valid() and not sin_cantidad.caduco()
    assert "cantidad" in sin_cantidad.errors


def _pintado_entero(form) -> str:
    """El formulario pintado por la plantilla común de formularios (`_formulario.html`)."""
    request = RequestFactory().get("/")
    return render_to_string("_formulario.html", {"form": form, "boton": "Guardar"}, request)


def _errores(html: str) -> list[str]:
    """Los renglones de las listas de errores del formulario pintado: los únicos `<li>`."""
    return [
        " ".join(re.sub(r"<[^>]+>", " ", li).split()) for li in re.findall(r"<li>(.*?)</li>", html)
    ]


def test_pintado_entero_por_la_plantilla_comun_dice_caduco_tal_cual():
    form = _DePrueba({"nota": "Llegó tarde"})
    assert not form.is_valid()

    html = _pintado_entero(form)

    assert _errores(html) == [CADUCO]
    assert "Campo oculto" not in html
    # Control: el mismo campo, con su error como error del campo oculto, sí lleva el prefijo.

    class _SinElRegistro(forms.Form):
        token = doble_envio.ConToken.base_fields["token"]
        nota = forms.CharField(required=False)

    sin_el_registro = _SinElRegistro({"nota": "Llegó tarde"})
    assert not sin_el_registro.is_valid()
    assert _errores(_pintado_entero(sin_el_registro)) == [f"(Campo oculto token) {CADUCO}"]


def test_el_token_no_caduca_por_tiempo(time_machine):
    time_machine.move_to(datetime.datetime(2026, 12, 1, 8, 0, tzinfo=MEXICO), tick=False)
    abierto = _abierto()
    time_machine.move_to(datetime.datetime(2026, 12, 3, 23, 59, tzinfo=MEXICO), tick=False)

    form = _DePrueba({"nota": "Llegó tarde", "token": abierto})

    assert form.is_valid(), form.errors
    assert form.cleaned_data["token"] == uuid.UUID(abierto)
