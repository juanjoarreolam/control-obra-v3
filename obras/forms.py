"""Formularios de obras."""

from django import forms
from django.contrib.auth import get_user_model

from cuentas.acciones import Accion
from cuentas.campos import CampoDeFecha
from cuentas.lo_mostrado import ConLoMostrado
from cuentas.models import Rol
from cuentas.permisos import quienes_tienen
from cuentas.pesos import pesos
from obras import ficha
from obras.models import Obra

AVISO_DEL_RESIDENTE_DE_BAJA = (
    "Está de baja: el PDF de los pedidos de la obra sale sin «Contacto en obra» hasta que se "
    "elija otro residente."
)


class FormularioDeObra(ConLoMostrado, forms.ModelForm):
    """Los parámetros de control de la obra; al editarla los guarda `obras.parametros`, solo los
    que cambió quien la edita (`cuentas.lo_mostrado`).

    La fecha de corte no se cambia si la obra ya la usa (`obras.ficha`); al guardarla lo vuelve a
    preguntar `obras.parametros`, con la obra ya tomada."""

    SE_LEE = {"umbral_de_autorizacion": pesos}

    class Meta:
        model = Obra
        fields = ["nombre", "fecha_de_corte", "umbral_de_autorizacion"]
        field_classes = {"fecha_de_corte": CampoDeFecha}

    def clean(self):
        datos = super().clean()
        if (
            self.instance.pk
            and "fecha_de_corte" in self.changed_data
            and (usos := ficha.usos_de_la_fecha_de_corte(self.instance))
        ):
            self.add_error("fecha_de_corte", ficha.no_se_cambia(usos))
        return datos


class FormularioDeLaFicha(forms.ModelForm):
    """Los datos generales de la obra; los parámetros de control van en `FormularioDeObra`.

    El día de inicio de semana no se cambia si la obra ya usa su semana (`obras.ficha`). Como
    residente se elige a quien captura el programa semanal en la obra (se pregunta el permiso, no
    el nombre del rol: ADR 0002); el ya elegido se queda aunque haya dejado de tenerlo. Si está
    de baja (`Obra.tiene_residente_de_baja`), su opción lo dice y el campo avisa que el PDF de los
    pedidos sale sin «Contacto en obra» hasta que se elija otro."""

    class Meta:
        model = Obra
        fields = ["domicilio", "residente", "inicio_de_semana"]
        widgets = {"domicilio": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        elegibles = quienes_tienen([Accion.CAPTURAR_PROGRAMA], self.instance)
        pks = [usuario.pk for usuario in elegibles] + [self.instance.residente_id]
        campo = self.fields["residente"]
        campo.queryset = get_user_model().objects.filter(pk__in=[pk for pk in pks if pk])
        campo.empty_label = "Sin residente"
        if self.instance.tiene_residente_de_baja:
            de_baja = self.instance.residente_id
            campo.label_from_instance = lambda usuario: (
                f"{usuario} · de baja" if usuario.pk == de_baja else str(usuario)
            )
            campo.help_text = AVISO_DEL_RESIDENTE_DE_BAJA

    def save(self, commit=True):
        """Guarda solo los campos de la ficha: otro administrador pudo cambiar mientras tanto lo
        demás de la obra (el umbral, la fecha de corte), y eso deja su renglón en el historial."""
        obra = super().save(commit=False)
        if commit:
            obra.save(update_fields=self._meta.fields)
        return obra

    def clean(self):
        datos = super().clean()
        if "inicio_de_semana" in self.changed_data and (
            usos := ficha.usos_de_la_semana(self.instance)
        ):
            self.add_error("inicio_de_semana", ficha.no_se_cambia(usos))
        return datos


class FormularioDeIndirectos(forms.Form):
    """El % de indirectos de la obra, en la casa de la obra (spec #36). Lo valida y lo guarda
    `obras.indirectos.fijar`: de 0 a 100, con dos decimales; vacío no (para quitarlo, 0)."""

    porcentaje_de_indirectos = Obra._meta.get_field("porcentaje_de_indirectos").formfield()


EN_TODAS = "todas"  # el valor de «Todas las obras» al dar un rol


def _donde_se_da_un_rol() -> list[tuple[object, str]]:
    return [
        ("", "Elige una obra"),
        (EN_TODAS, "Todas las obras (incluidas las futuras)"),
        *((obra.pk, str(obra)) for obra in Obra.objects.all()),
    ]


class FormularioDeAsignacion(forms.Form):
    """Dar un rol en una obra o en todas (`obra` None). La obra abre sin elegir y es obligatoria:
    el acceso más amplio se escoge a propósito, no por descuido."""

    rol = forms.ModelChoiceField(queryset=Rol.objects.all())
    obra = forms.TypedChoiceField(
        choices=_donde_se_da_un_rol,
        coerce=lambda valor: None if valor == EN_TODAS else Obra.objects.get(pk=valor),
    )
