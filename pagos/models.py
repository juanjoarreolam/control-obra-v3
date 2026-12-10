"""Los gastos indirectos de una obra (spec #36, ADR 0030): lo que se carga a la bolsa de
indirectos sin pasar por un pedido. Contabilidad los captura ya pagados y sin IVA, así que no son
por pagar: ni lo por pagar ni el reporte de pagos los leen."""

from django.conf import settings
from django.db import models

from cuentas.fechas import fecha
from cuentas.pesos import pesos
from obras.models import Obra


class GastoIndirecto(models.Model):
    """Un gasto de la obra que no pasa por un pedido (la renta de la oficina, un sueldo, una
    fianza), con su concepto, su fecha y su monto sin IVA, mayor que cero y a centavos. Se corrige
    o se quita (se borra) sin historial: guarda quién y cuándo lo capturó o lo corrigió por última
    vez. Para leerlo o guardarlo usa `pagos.gastos_indirectos`."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    concepto = models.CharField(max_length=200)
    fecha = models.DateField()
    monto = models.DecimalField(max_digits=16, decimal_places=2, help_text="Sin IVA.")
    capturado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "gasto indirecto"
        verbose_name_plural = "gastos indirectos"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(monto__gt=0), name="gasto_indirecto_mayor_que_cero"
            ),
        ]
        indexes = [models.Index(fields=["obra", "fecha"], name="gasto_indirecto_por_fecha")]

    def __str__(self) -> str:
        return f"{self.concepto}, del {fecha(self.fecha)}: {pesos(self.monto)}"
