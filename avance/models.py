"""Avance: el paso de una partida de control en un lote (en urbanización, en el presupuesto), un %
entero de 0 a 100 (ADR 0001 y 0011; los atajos son los pasos de `Paso`). Las capturas no se editan
ni se borran: el paso de hoy es el de la última."""

from django.conf import settings
from django.db import models

from avance.porciento import porciento
from obras.models import Maistro, Obra
from presupuesto.models import Lote, PartidaDeControl


class Paso(models.IntegerChoices):
    """Los pasos: los atajos de la captura de avance y los del programa (la actividad programada
    sigue en pasos)."""

    CERO = 0, "0 %"
    CUARTO = 25, "25 %"
    MITAD = 50, "50 %"
    TRES_CUARTOS = 75, "75 %"
    COMPLETO = 100, "100 %"


class _ConSuMedida(models.Model):
    """La instantánea de la medida del avance con que se capturó (ADR 0031): la cantidad
    acumulada hecha, el total y la unidad de la medida en ese momento. Vacía si se capturó en %.
    No manda dinero: el avance guardado es el paso, un % entero.

    La base exige que vayan los tres juntos o ninguno, con total mayor que cero y cantidad mayor o
    igual a cero (`_medida_completa_o_ninguna`); no topa la cantidad en el total: lo de más que lo
    presupuestado se guarda tal cual."""

    # Con la precisión y el largo de la cantidad y la unidad de la versión (`RenglonDeVersion`).
    medida_cantidad = models.DecimalField(
        max_digits=24, decimal_places=6, null=True, blank=True, help_text="La cantidad hecha."
    )
    medida_total = models.DecimalField(
        max_digits=24, decimal_places=6, null=True, blank=True, help_text="El total de la medida."
    )
    medida_unidad = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        abstract = True

    @property
    def campos_de_su_medida(self) -> dict:
        """Su instantánea como la recibe otro modelo que la lleva (`campos_de_la_medida`): el
        cierre del saldo la pasa tal cual a su captura."""
        return campos_de_la_medida(self.medida_cantidad, self.medida_total, self.medida_unidad)

    @property
    def mas_de_lo_presupuestado(self) -> bool:
        """Si se capturó en cantidad y la cantidad pasó del total de su medida: se guardó al 100 %
        con la cantidad real (ADR 0031)."""
        return self.medida_total is not None and self.medida_cantidad > self.medida_total


def campos_de_la_medida(cantidad, total, unidad) -> dict:
    """Los campos de la instantánea de la medida (`_ConSuMedida`) con que se capturó en cantidad,
    para crear la captura o el paso del saldo que la lleva: el único lugar que los nombra."""
    return {"medida_cantidad": cantidad, "medida_total": total, "medida_unidad": unidad}


def _medida_completa_o_ninguna(nombre: str) -> models.CheckConstraint:
    ninguna = models.Q(medida_cantidad__isnull=True, medida_total__isnull=True, medida_unidad="")
    completa = models.Q(
        medida_cantidad__isnull=False,
        medida_cantidad__gte=0,
        medida_total__isnull=False,
        medida_total__gt=0,
    ) & ~models.Q(medida_unidad="")
    return models.CheckConstraint(condition=ninguna | completa, name=nombre)


class CapturaDeAvance(_ConSuMedida):
    """Registro del paso de una partida de control en un lote (vacío en un presupuesto sin
    lotes), con la fecha de hoy y quien lo capturó. Inmutable: se corrige con otra captura.

    El lote es el de hoy de la partida al capturar, como el de un cargo: si una versión nueva
    la mueve a otro lote, lo ya capturado conserva el suyo. Toda captura es de la constructora
    y cuenta desde su `fecha`, la única que tiene. `saldo_inicial` marca las del saldo inicial de
    avance de la obra, que no cuentan en ningún periodo. Quién hizo el trabajo queda escrito al
    capturar: `maistro` es el maistro mayor en lo que no es de un contratista (#233) y
    `de_contratista` marca lo que ese día era de un contratista, que va sin maistro. Sin
    ninguno de los dos van el saldo inicial y lo capturado antes del corte 7."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, related_name="+")
    paso = models.PositiveSmallIntegerField(help_text="El % de avance, un entero de 0 a 100.")
    fecha = models.DateField(help_text="La de hoy al capturar; no se edita.")
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now_add=True)
    comentario = models.TextField(blank=True)
    motivo = models.TextField(blank=True, help_text="Obligatorio si baja el paso.")
    saldo_inicial = models.BooleanField(default=False)
    maistro = models.ForeignKey(
        Maistro, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    de_contratista = models.BooleanField(
        default=False, help_text="La partida × lote era de un contratista al capturarla."
    )

    class Meta:
        verbose_name = "captura de avance"
        verbose_name_plural = "capturas de avance"
        indexes = [models.Index(fields=["partida", "lote", "-id"], name="avance_por_pareja")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(paso__gte=0, paso__lte=100), name="captura_de_0_a_100"
            ),
            _medida_completa_o_ninguna("captura_con_su_medida_completa_o_sin_ella"),
        ]

    def __str__(self) -> str:
        return f"{self.partida.en(self.lote)}: {porciento(self.paso)}"


class FotoDeAvance(models.Model):
    """Una de las fotos (hasta cinco) de una captura de avance, en el bucket. Las fotos de una
    captura de varias partidas quedan en cada una: una fila por captura con la misma `clave`."""

    captura = models.ForeignKey(CapturaDeAvance, on_delete=models.PROTECT, related_name="fotos")
    clave = models.CharField(max_length=300)

    class Meta:
        verbose_name = "foto de avance"
        verbose_name_plural = "fotos de avance"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["captura", "clave"], name="foto_de_avance_unica")
        ]

    def __str__(self) -> str:
        return self.clave


class SaldoInicialDeAvance(models.Model):
    """El saldo inicial de avance de una obra en curso, a lo más uno: abierto mientras control
    de obra lo captura (y nadie captura avance) y cerrado una sola vez, cuando sus pasos se
    vuelven capturas con la fecha de corte de la obra."""

    obra = models.OneToOneField(Obra, on_delete=models.PROTECT, related_name="+")
    abierto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    abierto_en = models.DateTimeField(auto_now_add=True)
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    cerrado_en = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "saldo inicial de avance"
        verbose_name_plural = "saldos iniciales de avance"

    def __str__(self) -> str:
        return f"saldo inicial de avance de {self.obra}"

    @property
    def abierto(self) -> bool:
        return self.cerrado_en is None


class PasoDelSaldoInicial(_ConSuMedida):
    """El paso de una partida de control en un lote (vacío sin lotes) mientras se captura el
    saldo inicial. Se guarda lote por lote y se cambia hasta cerrar; no es avance todavía."""

    saldo = models.ForeignKey(SaldoInicialDeAvance, on_delete=models.CASCADE, related_name="pasos")
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.CASCADE, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, null=True, related_name="+")
    paso = models.PositiveSmallIntegerField(help_text="El % de avance, un entero de 0 a 100.")

    class Meta:
        verbose_name = "paso del saldo inicial"
        verbose_name_plural = "pasos del saldo inicial"
        constraints = [
            models.UniqueConstraint(
                fields=["saldo", "partida", "lote"],
                nulls_distinct=False,
                name="un_paso_por_pareja_en_el_saldo",
            ),
            models.CheckConstraint(
                condition=models.Q(paso__gte=0, paso__lte=100), name="saldo_de_0_a_100"
            ),
            _medida_completa_o_ninguna("saldo_con_su_medida_completa_o_sin_ella"),
        ]

    def __str__(self) -> str:
        return f"{self.partida.en(self.lote)}: {porciento(self.paso)}"
