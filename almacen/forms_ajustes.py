from decimal import Decimal
from typing import NamedTuple

from django import forms

from almacen.forms import elegibles_al_reabrir, opciones_de_unidad, selector_al_reabrir
from almacen.models import MotivoDeAjuste, RenglonDeConteo, UnidadDeCompra

# «Conteo físico» no se elige: lo pone el conteo a los ajustes que arma.
_MOTIVOS_SUELTOS = [(m.value, m.label) for m in MotivoDeAjuste if m != MotivoDeAjuste.CONTEO_FISICO]


class FormularioDeAjuste(forms.Form):
    en_mas = forms.TypedChoiceField(
        label="Ajuste",
        choices=[("0", "En menos: hay menos de lo registrado"), ("1", "En más: hay de más")],
        coerce=lambda valor: valor == "1",
        widget=forms.RadioSelect,
    )
    cantidad = forms.DecimalField(
        min_value=Decimal("0.0001"),
        max_digits=14,
        decimal_places=4,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
    )
    unidad = forms.TypedChoiceField(required=False, empty_value=None)
    motivo = forms.ChoiceField(choices=_MOTIVOS_SUELTOS)
    detalle = forms.CharField(
        required=False,
        label="Detalle (opcional)",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, insumo, unidades: list[UnidadDeCompra], **kwargs):
        super().__init__(*args, **kwargs)
        self._unidades = {str(u.pk): u for u in unidades}
        self.fields["unidad"].choices = opciones_de_unidad(insumo, unidades)

    def clean_unidad(self):
        valor = self.cleaned_data.get("unidad")
        return self._unidades.get(valor) if valor else None


def lo_contado(renglon: RenglonDeConteo) -> RenglonDeConteo | None:
    """Lo que reabre la captura de un renglón del conteo: el renglón, si ya está contado. Uno sin
    contar es algo nuevo, y no se le ofrece la unidad que dejó de aplicar."""
    return renglon if renglon.contado is not None else None


class _EnLaQueYaNoAplica(NamedTuple):
    """Lo que el selector de unidad lee de lo escrito en una unidad que dejó de aplicar y ya no es
    la del renglón, como de un renglón capturado (`almacen.forms.selector_al_reabrir`)."""

    unidad_de_compra: UnidadDeCompra
    unidad: str  # su nombre


class UnidadesDelConteo(forms.Form):
    """Los selectores de unidad de la captura del conteo, uno por renglón (`u-<pk>`, vacía = la
    de Opus), para `almacen/_selector_de_unidad.html`: la de Opus, las que le aplican a su insumo
    y, en un renglón ya contado, la suya si dejó de aplicar (`selector_al_reabrir`); arranca en la
    de `elegidas`. Si la elegida dejó de aplicar y no es la del renglón (otra persona lo cambió
    mientras se capturaba, o estaba sin contar), también se ofrece, rotulada: sin ella, lo escrito
    quedaría en la de Opus. Lo capturado lo lee la vista (`c-<pk>` y `u-<pk>`)."""

    def __init__(self, *, renglones, unidades: dict[int, list[UnidadDeCompra]], elegidas):
        """`unidades`: {insumo_pk: las que le aplican}; `elegidas`: {renglón_pk: la unidad con
        que arranca} (sin él, la de Opus)."""
        super().__init__(auto_id="%s")
        for renglon in renglones:
            elegida = elegidas.get(renglon.pk)
            campo = forms.ChoiceField(
                required=False,
                label="Unidad",
                initial=str(elegida.pk) if elegida else "",
                # Como el campo de lo contado: con «Atrás» vuelven juntos a lo guardado.
                widget=forms.Select(attrs={"autocomplete": "off"}),
            )
            suyas = unidades.get(renglon.insumo_id, [])
            capturado = lo_contado(renglon)
            if elegida and str(elegida.pk) not in elegibles_al_reabrir(suyas, capturado):
                capturado = _EnLaQueYaNoAplica(elegida, elegida.nombre)
            selector_al_reabrir(campo, renglon.insumo, suyas, capturado)
            self.fields[f"u-{renglon.pk}"] = campo
