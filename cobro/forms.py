from django import forms

from cobro.models import Papel, TipoDeConvenio, TipoDeRenglon, UnidadDeConteo
from compras.models import Empresa
from cuentas.campos import CampoDeFecha

VIVIENDAS = 99_999  # las que lleva a lo más un contrato, o un periodo


def _fecha(etiqueta: str, *, requerida: bool = True) -> CampoDeFecha:
    return CampoDeFecha(label=etiqueta, required=requerida)


def _monto(etiqueta: str, *, requerido: bool = True, **opciones) -> forms.DecimalField:
    return forms.DecimalField(
        label=etiqueta,
        required=requerido,
        max_digits=16,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


class FormularioDeContrato(forms.Form):
    numero = forms.CharField(label="Número del contrato", max_length=80)
    empresa = forms.ModelChoiceField(
        Empresa.objects.order_by("nombre"),
        label="Empresa",
        help_text="La razón social del grupo que firma el contrato; encabeza la estimación.",
    )
    inicio = _fecha("Inicio del periodo")
    fin = _fecha("Fin del periodo")
    monto_original = _monto("Monto original (sin IVA)")
    viviendas = forms.IntegerField(
        label="Viviendas contractuales", min_value=0, max_value=VIVIENDAS
    )
    retencion = forms.DecimalField(
        label="% de retención", max_digits=5, decimal_places=2, min_value=0, max_value=100
    )
    apoyo_complementario = _monto(
        "Apoyo complementario (opcional)",
        requerido=False,
        help_text="Aparte de los anticipos, con su propio saldo por amortizar.",
    )
    fecha_del_apoyo = _fecha("Fecha del apoyo complementario", requerida=False)


class FormularioDeAnticipo(forms.Form):
    numero = forms.CharField(label="Número", max_length=40)
    fecha = _fecha("Fecha")
    monto = _monto("Monto")


class FormularioDeConvenio(forms.Form):
    numero = forms.CharField(label="Número del convenio", max_length=40)
    fecha = _fecha("Fecha")
    inicio = _fecha("Inicio del periodo")
    fin = _fecha("Fin del periodo")
    tipos = forms.MultipleChoiceField(
        label="Qué cambia",
        choices=TipoDeConvenio.choices,
        widget=forms.CheckboxSelectMultiple,
    )
    monto = _monto(
        "Monto",
        requerido=False,
        help_text="Lo que suma al contrato; negativo si lo reduce. Vacío si no cambia el monto.",
    )
    descripcion = forms.CharField(label="Descripción", widget=forms.Textarea(attrs={"rows": 3}))


class FormularioDeFirmante(forms.Form):
    papel = forms.ChoiceField(choices=Papel.choices, widget=forms.HiddenInput)
    nombre = forms.CharField(label="Nombre", max_length=120)
    cargo = forms.CharField(label="Cargo", max_length=120)
    firma = forms.CharField(required=False, widget=forms.HiddenInput)


class FormularioDeConcepto(forms.Form):
    """Un concepto del catálogo del contrato. Con el catálogo original cerrado pide el convenio
    que respalda el cambio (o el extraordinario)."""

    clave = forms.CharField(label="Clave del cliente", max_length=40)
    grupo = forms.CharField(label="Grupo", max_length=120, help_text="P. ej. «4.2 Obra civil».")
    descripcion = forms.CharField(label="Descripción", widget=forms.Textarea(attrs={"rows": 2}))
    unidad = forms.CharField(label="Unidad", max_length=20)
    cantidad = forms.DecimalField(
        label="Cantidad contractual",
        max_digits=16,
        decimal_places=4,
        min_value=0,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    precio_alzado = _monto("Precio alzado (P.A.) por unidad")
    unidad_de_conteo = forms.ChoiceField(
        label="Unidad de conteo",
        choices=[("", "Ninguna: se estima a mano"), *UnidadDeConteo.choices],
        required=False,
        help_text="Qué cuenta como una unidad terminada cuando se le ligan posiciones.",
    )
    convenio = forms.ModelChoiceField(
        queryset=None,
        label="Convenio que lo respalda",
        required=False,
        empty_label="Ninguno",
        help_text="El catálogo original ya está cerrado: el cambio cita un convenio de catálogo.",
    )

    def __init__(self, *args, contrato, **kwargs):
        super().__init__(*args, **kwargs)
        if contrato.catalogo_abierto:
            del self.fields["convenio"]
        else:
            self.fields["convenio"].queryset = contrato.convenios.filter(
                tipos__contains=[TipoDeConvenio.CATALOGO]
            )


class FormularioDePeriodo(forms.Form):
    """El periodo del borrador de estimación y sus viviendas a construir."""

    inicio = _fecha("Inicio del periodo")
    fin = _fecha("Fin del periodo")
    viviendas = forms.IntegerField(
        label="Viviendas a construir en el periodo",
        min_value=0,
        max_value=VIVIENDAS,
        required=False,
        help_text="Vacío: la propuesta (las viviendas con alguna unidad en el borrador).",
    )


class FormularioDeSobrescritura(forms.Form):
    """Un monto de la carátula que control de obra sobrescribe, con su motivo."""

    monto = _monto("Monto sobrescrito", requerido=False, help_text="Vacío: vuelve al calculado.")
    motivo = forms.CharField(
        label="Motivo", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )


class FormularioDeCancelacion(forms.Form):
    """El motivo de cancelar una estimación emitida y, si hay un borrador después, la
    confirmación de que se borra."""

    motivo = forms.CharField(
        label="Motivo de la cancelación",
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Queda en el historial del contrato junto con quién canceló y cuándo.",
    )
    borrar_borrador = forms.BooleanField(required=False)

    def __init__(self, *args, borrador=None, **kwargs):
        super().__init__(*args, **kwargs)
        if borrador is None:
            del self.fields["borrar_borrador"]
        else:
            campo = self.fields["borrar_borrador"]
            campo.required = True
            campo.label = f"Borrar el borrador de la {borrador.numero}"
            campo.help_text = "Lo que se le capturó se pierde; no se puede deshacer."


class FormularioDeRenglon(forms.Form):
    """Una liberación de retención, una deducción o una penalización."""

    tipo = forms.ChoiceField(label="Qué es", choices=TipoDeRenglon.choices)
    texto = forms.CharField(
        label="Nota",
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="Sale como nota al pie de la carátula.",
    )
    monto = _monto("Monto")
