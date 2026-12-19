"""Los campos de formulario que comparten todas las apps.

    CampoDeFecha   # de 2000 a 2100, con el calendario del navegador en ese rango

Toda fecha de un formulario es un `CampoDeFecha`, también la que un `ModelForm` saca de su modelo
(`field_classes`): va en el mismo rango que la que se lee sin formulario (`enviados.fecha`), porque
en los extremos del calendario no hay día siguiente, semana anterior ni mes siguiente que calcular.
El calendario lleva el rango, y el navegador dice que el año no es antes de enviar. La entrada de
fecha escrita a mano en una plantilla lo toma de `{% primer_dia %}` y `{% ultimo_dia %}`
(`de_la_pantalla`). La guarda: `tests/test_un_solo_campo_de_fecha.py`."""

from django import forms
from django.core.validators import MaxValueValidator, MinValueValidator

from cuentas.enviados import PRIMER_DIA, ULTIMO_DIA

_FUERA = f"La fecha va de {PRIMER_DIA.year} a {ULTIMO_DIA.year}: revisa el año."


class CampoDeFecha(forms.DateField):
    widget = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    default_validators = [
        MinValueValidator(PRIMER_DIA, _FUERA),
        MaxValueValidator(ULTIMO_DIA, _FUERA),
    ]

    def widget_attrs(self, widget):
        return {
            **super().widget_attrs(widget),
            "min": PRIMER_DIA.isoformat(),
            "max": ULTIMO_DIA.isoformat(),
        }
