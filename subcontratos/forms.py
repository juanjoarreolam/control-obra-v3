from django import forms

from compras.forms_pagos import FormularioDePago
from cuentas.models import Contratista
from subcontratos.models import TipoDeContrato


def _monto(etiqueta: str, *, requerido: bool = True, **opciones) -> forms.DecimalField:
    return forms.DecimalField(
        label=etiqueta,
        required=requerido,
        max_digits=16,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


def _porcentaje(etiqueta: str, **opciones) -> forms.DecimalField:
    return forms.DecimalField(
        label=etiqueta,
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
        **opciones,
    )


def _descripcion() -> forms.CharField:
    return forms.CharField(
        label="Descripción del cambio",
        help_text="La verá dirección al autorizarlo y queda en el historial del contrato.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class FormularioDeContrato(forms.Form):
    """El alta y los datos del contrato en borrador."""

    tipo = forms.ChoiceField(label="Tipo", choices=TipoDeContrato.choices)
    contratista = forms.ModelChoiceField(
        Contratista.objects.order_by("nombre"), label="Contratista"
    )
    iva = _porcentaje("% de IVA", help_text="El que lleva el contrato; 0 si no lleva.")
    retencion = _porcentaje("% de retención", help_text="Sobre el importe sin IVA; 0 si no lleva.")
    ya_estimado = _monto(
        "Importe ya estimado a la fecha de alta",
        min_value=0,
        initial=0,
        help_text="Solo si el contrato ya iba antes de la app; si no, 0.",
    )
    anticipo_por_amortizar = _monto(
        "Saldo del anticipo por amortizar a la fecha de alta",
        min_value=0,
        initial=0,
        help_text=(
            "Solo si el contrato ya iba antes de la app; los anticipos con fecha hasta el alta se "
            "dan por pagados."
        ),
    )
    retencion_acumulada = _monto("Retención acumulada a la fecha de alta", min_value=0, initial=0)


class FormularioDeCondiciones(forms.Form):
    """El IVA y la retención de un contrato autorizado: se cambian con un cambio al contrato."""

    iva = _porcentaje("% de IVA")
    retencion = _porcentaje("% de retención")
    descripcion = _descripcion()


class FormularioDeAnticipo(forms.Form):
    monto = _monto("Monto sin IVA", min_value=0.01)
    fecha = forms.DateField(
        label="Fecha", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )

    def __init__(self, *args, con_descripcion: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if con_descripcion:
            self.fields["descripcion"] = _descripcion()


class FormularioDelRenglon(forms.Form):
    """El precio de la posición en el contrato; los lotes van como casillas aparte."""

    precio = _monto("Precio sin IVA por lote", min_value=0.01)

    def __init__(self, *args, con_descripcion: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if con_descripcion:
            self.fields["descripcion"] = _descripcion()


def _fecha(etiqueta: str) -> forms.DateField:
    return forms.DateField(
        label=etiqueta, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )


class FormularioDePeriodo(forms.Form):
    """El periodo del borrador de estimación."""

    inicio = _fecha("Inicio")
    fin = _fecha("Fin")


class FormularioDeDeduccion(forms.Form):
    texto = forms.CharField(
        label="Qué se deduce",
        max_length=200,
        help_text="Material que surtió la constructora, préstamo, multa… Lo verá el contratista.",
    )
    monto = _monto("Monto", min_value=0.01)


class FormularioDeSobrescritura(forms.Form):
    """La amortización o la retención del borrador: un monto con motivo, o vacío para volver a
    la calculada."""

    monto = _monto("Monto", requerido=False, help_text="Vacío: vuelve a la calculada.")
    motivo = forms.CharField(label="Motivo", required=False, max_length=500)

    def __init__(self, *args, negativo: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if negativo:
            self.fields[
                "monto"
            ].help_text = "Negativa para liberar retención. Vacío: vuelve a la calculada."
            self.fields["motivo"].label = "Motivo (nota al pie)"
        else:
            self.fields["monto"].validators.append(_cero_o_mas)


def _cero_o_mas(valor) -> None:
    if valor is not None and valor < 0:
        raise forms.ValidationError("Es de cero o más.")


ANTICIPO = "anticipo"


class FormularioDePagoDelContrato(FormularioDePago):
    """Un pago del anticipo o de una estimación autorizada: los datos de un pago de pedido más a
    qué se paga (`documentos`: los de `subcontratos.pagos.cuenta`), con el primero que tiene
    saldo ya elegido."""

    documento = forms.ChoiceField(label="Qué se paga")
    field_order = ["documento"]

    def __init__(self, *args, documentos, **kwargs):
        super().__init__(*args, **kwargs)
        valores = [str(d.estimacion.pk) if d.estimacion else ANTICIPO for d in documentos]
        self._estimaciones = {v: d.estimacion for v, d in zip(valores, documentos, strict=True)}
        campo = self.fields["documento"]
        campo.choices = [(v, d.concepto) for v, d in zip(valores, documentos, strict=True)]
        con_saldo = [v for v, d in zip(valores, documentos, strict=True) if d.saldo > 0]
        if con_saldo:
            campo.initial = con_saldo[0]

    @property
    def datos_del_pago(self) -> dict:
        """Lo que `subcontratos.pagos.registrar` recibe (con `estimacion`: None es el anticipo)."""
        datos = dict(self.cleaned_data)
        datos["estimacion"] = self._estimaciones[datos.pop("documento")]
        return datos
