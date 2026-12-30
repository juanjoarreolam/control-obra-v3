"""Los formularios del catálogo de almacenes (`almacen.views_almacenes`)."""

from django import forms

from almacen.models import Almacen
from cuentas.lo_mostrado import ConLoMostrado
from obras.models import Obra


class FormularioDelAlmacen(ConLoMostrado, forms.Form):
    """El nombre; manda el que mostraba, para no regresar el que otro le puso mientras tanto."""

    nombre = forms.CharField(max_length=Almacen._meta.get_field("nombre").max_length)


class FormularioDeConexion(forms.Form):
    """La obra que se conecta a `almacen`. Al pintarla ofrece las que surten otros almacenes; al
    recibirla acepta cualquiera, porque un segundo envío trae una que ya está en este."""

    obra = forms.ModelChoiceField(Obra.objects.none(), empty_label="Elige la obra")
    confirmadas = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, almacen: Almacen, **kwargs):
        super().__init__(*args, **kwargs)
        todas = Obra.objects.all()
        self.fields["obra"].queryset = (
            todas if self.is_bound else todas.exclude(en_su_almacen__almacen=almacen)
        )
