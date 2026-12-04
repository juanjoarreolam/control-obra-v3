"""Formularios de obras."""

from django import forms

from cuentas.models import Rol
from obras import ficha
from obras.models import Obra


def _no_se_cambia(usos: list[str]) -> str:
    """El rechazo de un campo que la obra ya usa, con lo que lo usa (`obras.ficha`)."""
    *primeros, ultimo = usos
    lista = f"{', '.join(primeros)} y {ultimo}" if primeros else ultimo
    return f"No se cambia: la obra ya tiene {lista}."


class FormularioDeObra(forms.ModelForm):
    """Los parámetros de control de la obra.

    La fecha de corte no se cambia si la obra ya la usa (`obras.ficha`)."""

    class Meta:
        model = Obra
        fields = ["nombre", "fecha_de_corte", "umbral_de_autorizacion"]
        widgets = {"fecha_de_corte": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean(self):
        datos = super().clean()
        if (
            self.instance.pk
            and "fecha_de_corte" in self.changed_data
            and (usos := ficha.usos_de_la_fecha_de_corte(self.instance))
        ):
            self.add_error("fecha_de_corte", _no_se_cambia(usos))
        return datos


class FormularioDeLaFicha(forms.ModelForm):
    """Los datos generales de la obra; los parámetros de control van en `FormularioDeObra`.

    El día de inicio de semana no se cambia si la obra ya usa su semana (`obras.ficha`)."""

    class Meta:
        model = Obra
        fields = ["domicilio", "inicio_de_semana"]
        widgets = {"domicilio": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        datos = super().clean()
        if "inicio_de_semana" in self.changed_data and (
            usos := ficha.usos_de_la_semana(self.instance)
        ):
            self.add_error("inicio_de_semana", _no_se_cambia(usos))
        return datos


class FormularioDeAsignacion(forms.Form):
    rol = forms.ModelChoiceField(queryset=Rol.objects.all())
    obra = forms.ModelChoiceField(
        queryset=Obra.objects.all(),
        required=False,
        empty_label="Todas las obras (incluidas las futuras)",
    )
