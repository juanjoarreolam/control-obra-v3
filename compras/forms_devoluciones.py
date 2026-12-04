"""Formulario de devolución a proveedor (aparte de `compras.forms` para no chocar con otros
tickets)."""

from decimal import Decimal

from django import forms

from almacen import topes
from compras.forms_pedidos import campo_del_token
from compras.recibido_por_insumo import InsumoRecibido


class FormularioDeDevolucion(forms.Form):
    """Cuánto se devuelve de cada insumo de la recepción (`cantidad-<clave del insumo>`, en la
    unidad de su pedido; vacío = nada) y por qué. Solo los insumos con algo que llegó al almacén:
    lo directo al frente no se devuelve desde aquí. Lleva un token de un solo uso, nuevo cada vez
    que se abre: repetir el envío (doble toque, reenvío del celular) no registra otra devolución
    (`devoluciones.devolver`)."""

    token = campo_del_token()
    motivo = forms.CharField(
        label="Motivo",
        help_text="Dañado, otra medida, no es lo pedido…",
        widget=forms.Textarea(attrs={"rows": 2}),
        error_messages={"required": "Anota el motivo de la devolución."},
    )

    def __init__(self, *args, insumos: list[InsumoRecibido], **kwargs):
        super().__init__(*args, **kwargs)
        self._insumos = insumos
        for insumo in insumos:
            self.fields[f"cantidad-{insumo.clave}"] = forms.DecimalField(
                required=False,
                min_value=Decimal(0),
                max_digits=24,
                decimal_places=10,
                label=f"Se devuelve ({insumo.unidad})",
                widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "any"}),
            )
        self.order_fields([f"cantidad-{i.clave}" for i in insumos])

    def insumos(self):
        """Para la plantilla: [(insumo de la recepción, lo que queda por devolver como
        `almacen.topes.EnUnidad`, campo)]. Lo que queda es el tope del insumo (su máx)."""
        return [
            (i, topes.del_documento(i.renglon, i.por_devolver), self[f"cantidad-{i.clave}"])
            for i in self._insumos
        ]

    def por_insumo(self) -> list[tuple[InsumoRecibido, Decimal]]:
        """Lo que se devuelve de cada insumo (tras `is_valid`), sin los que van en cero."""
        return [
            (insumo, self.cleaned_data[f"cantidad-{insumo.clave}"])
            for insumo in self._insumos
            if self.cleaned_data.get(f"cantidad-{insumo.clave}")
        ]
