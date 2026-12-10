"""La nómina de la mano de obra propia (ADR 0015): lo que salió de la empresa para la cuadrilla
de cada maistro mayor, por semana de la obra, y lo pagado antes de usar la app; y las cuotas de
mano de obra de cada mes (spec #36). Sin estados, sin autorización y sin pago en la app: solo el
último valor con quién y cuándo."""

from django.conf import settings
from django.db import models

from cuentas.fechas import fecha
from cuentas.pesos import pesos
from obras.models import Maistro, Obra


class NominaSemanal(models.Model):
    """El monto pagado en una semana de la obra a la cuadrilla de un maistro mayor, guardado con
    la fecha del día de inicio de la semana (`programa.semanas.de(obra, nomina.semana)`).

    A lo más una por obra, maistro y semana, y solo de semanas pasadas o la en curso. El maistro
    estaba en la obra al capturarla; si después sale, el renglón se queda. Se cambia o se borra
    sin historial: guarda quién y cuándo la capturó por última vez. Para leerla o guardarla usa
    `nomina.semanal`."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    maistro = models.ForeignKey(Maistro, on_delete=models.PROTECT, related_name="+")
    semana = models.DateField(help_text="El día de inicio de la semana de la obra.")
    monto = models.DecimalField(max_digits=16, decimal_places=2)
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "nómina semanal"
        verbose_name_plural = "nóminas semanales"
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "maistro", "semana"], name="una_nomina_por_maistro_y_semana"
            ),
            models.CheckConstraint(
                condition=models.Q(monto__gte=0), name="nomina_semanal_sin_monto_negativo"
            ),
        ]
        indexes = [models.Index(fields=["obra", "semana"], name="nomina_por_obra_y_semana")]

    def __str__(self) -> str:
        return f"{self.maistro}, semana del {fecha(self.semana)}: ${self.monto}"


class NominaPrevia(models.Model):
    """Lo pagado de mano de obra propia en una obra en curso antes de usar la app: un solo monto
    por obra, a una fecha (la del saldo inicial de avance, si lo hay). Se edita sin historial:
    guarda quién y cuándo la capturó por última vez. Para leerla o guardarla usa
    `nomina.previa`."""

    obra = models.OneToOneField(Obra, on_delete=models.PROTECT, related_name="+")
    fecha = models.DateField()
    monto = models.DecimalField(max_digits=16, decimal_places=2)
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "nómina previa"
        verbose_name_plural = "nóminas previas"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(monto__gte=0), name="nomina_previa_sin_monto_negativo"
            ),
        ]

    def __str__(self) -> str:
        return f"Nómina previa de {self.obra} al {fecha(self.fecha)}: ${self.monto}"


class CuotaDeManoDeObra(models.Model):
    """Lo pagado en un mes de un tipo de cuota (IMSS, Infonavit o impuesto sobre nómina) por la
    mano de obra de una obra, ya repartido entre obras (spec #36), guardado con la fecha del día
    1 del mes. Cubre a la mano de obra propia y a las cuadrillas de los destajos.

    A lo más una por obra, mes y tipo, de cero o más, y solo de meses que ya empezaron (los de
    antes de la app también). Se cambia o se borra sin historial: guarda quién y cuándo la
    capturó por última vez. Para leerla o guardarla usa `nomina.cuotas`."""

    class Tipo(models.TextChoices):
        IMSS = "imss", "IMSS"
        INFONAVIT = "infonavit", "Infonavit"
        IMPUESTO_SOBRE_NOMINA = "isn", "Impuesto sobre nómina"

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    mes = models.DateField(help_text="El día 1 del mes.")
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    monto = models.DecimalField(max_digits=16, decimal_places=2)
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "cuota de mano de obra"
        verbose_name_plural = "cuotas de mano de obra"
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "mes", "tipo"], name="una_cuota_por_mes_y_tipo"
            ),
            models.CheckConstraint(
                condition=models.Q(monto__gte=0), name="cuota_sin_monto_negativo"
            ),
            models.CheckConstraint(condition=models.Q(mes__day=1), name="cuota_del_dia_1_del_mes"),
        ]

    def __str__(self) -> str:
        de_quien = f"{self.get_tipo_display()} de {self.obra}"
        return f"{de_quien}, mes del {fecha(self.mes)}: {pesos(self.monto)}"
