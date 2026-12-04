"""Programa semanal: lo que se espera de cada partida de control en cada lote (en urbanización,
en el presupuesto) al terminar cada semana de la obra (ADR 0008 con su enmienda y 0013). Se
captura en las 4 semanas siguientes a la en curso; cumplimiento y suministros se calculan al
vuelo, nada se guarda calculado."""

from django.conf import settings
from django.db import models

from avance.models import Paso
from cobro.models import Contrato
from cuentas.fechas import fecha
from obras.models import Obra
from presupuesto.models import Lote, PartidaDeControl, Presupuesto


class ActividadProgramada(models.Model):
    """El paso esperado (acumulado, uno de los del avance) de una partida de control en un lote
    (vacío en un presupuesto sin lotes) al terminar una semana de la obra, guardada con la fecha
    de su día de inicio (`programa.semanas.de(obra, actividad.semana)`).

    Única por partida, lote y semana. Se crea, se cambia o se borra sin historial: guarda quién
    y cuándo la capturó por última vez. El lote es el de la partida al programarla, como en una
    captura de avance: si una versión nueva la retira, la mueve de lote o la deja pendiente, se
    conserva marcada, no se edita y no cuenta (`programa.reglas`). Lleva su obra y su
    presupuesto para consultarla sin pasar por el árbol."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT, related_name="+")
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, related_name="+")
    semana = models.DateField(help_text="El día de inicio de la semana de la obra.")
    paso = models.PositiveSmallIntegerField("paso esperado", choices=Paso.choices)
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "actividad programada"
        verbose_name_plural = "actividades programadas"
        constraints = [
            models.UniqueConstraint(
                fields=["partida", "lote", "semana"],
                nulls_distinct=False,
                name="una_actividad_por_pareja_y_semana",
            )
        ]
        indexes = [models.Index(fields=["obra", "semana"], name="programa_por_obra_y_semana")]

    def __str__(self) -> str:
        semana = fecha(self.semana)
        return f"{self.partida.en(self.lote)}, semana del {semana}: {self.get_paso_display()}"


class SugerenciaDescartada(models.Model):
    """La reprogramación sugerida de un lote (vacío en un presupuesto sin lotes) que alguien
    descartó: lo no cumplido de esa semana ya no se sugiere en su hoja. `semana` es la de lo no
    cumplido, por su día de inicio; al congelarse la siguiente, la sugerencia es otra y vuelve a
    salir. No es un cálculo guardado: es lo que alguien decidió (`programa.sugerencia`).

    Sin historial y sin peso: se va con su lote o su presupuesto si alguna vez se borran, y no
    impide quitarlos."""

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.CASCADE, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, null=True, related_name="+")
    semana = models.DateField(help_text="El día de inicio de la semana de lo no cumplido.")
    descartada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    descartada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "sugerencia descartada"
        verbose_name_plural = "sugerencias descartadas"
        constraints = [
            models.UniqueConstraint(
                fields=["presupuesto", "lote", "semana"],
                nulls_distinct=False,
                name="una_sugerencia_descartada_por_hoja_y_semana",
            )
        ]

    def __str__(self) -> str:
        donde = self.lote.nombre if self.lote else self.presupuesto.nombre
        return f"{donde}: sugerencia de la semana del {fecha(self.semana)} descartada"


# Programa de entregas (#218).


class FechaComprometida(models.Model):
    """La fecha en que se comprometió con el cliente entregar un lote del contrato (el edificio
    en vertical, la vivienda en horizontal): una por lote, la vigente. Cada vez que se pone o se
    cambia queda un `CambioDeFechaComprometida`; la original es la del primero. Un lote con
    fecha ya no sale de su contrato, y uno entregado ya no la cambia (`programa.entregas`)."""

    contrato = models.ForeignKey(Contrato, on_delete=models.PROTECT, related_name="+")
    lote = models.OneToOneField(Lote, on_delete=models.PROTECT, related_name="+")
    fecha = models.DateField("fecha comprometida")

    class Meta:
        verbose_name = "fecha comprometida"
        verbose_name_plural = "fechas comprometidas"

    def __str__(self) -> str:
        return f"{self.lote.nombre}: {fecha(self.fecha)}"


class CambioDeFechaComprometida(models.Model):
    """Un registro del historial de la fecha comprometida de un lote: la anterior (vacía en el
    primero, que da la fecha original), la nueva, el motivo (obligatorio si había anterior),
    quién y cuándo."""

    comprometida = models.ForeignKey(
        FechaComprometida, on_delete=models.PROTECT, related_name="cambios"
    )
    anterior = models.DateField(null=True, blank=True)
    nueva = models.DateField()
    motivo = models.TextField(blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cambio de fecha comprometida"
        verbose_name_plural = "cambios de fecha comprometida"
        ordering = ["registrado_en", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(anterior__isnull=True) | ~models.Q(motivo=""),
                name="cambio_de_fecha_con_motivo",
            )
        ]

    def __str__(self) -> str:
        if self.anterior is None:
            return f"{fecha(self.nueva)} (original)"
        return f"{fecha(self.anterior)} → {fecha(self.nueva)}"


class Entrega(models.Model):
    """El registro de que el cliente recibió un lote del contrato, con la fecha del acta. Se
    captura, no se deduce del avance; una por lote, y bloquea su fecha comprometida."""

    contrato = models.ForeignKey(Contrato, on_delete=models.PROTECT, related_name="+")
    lote = models.OneToOneField(Lote, on_delete=models.PROTECT, related_name="+")
    fecha_del_acta = models.DateField("fecha del acta")
    registrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "entrega"
        verbose_name_plural = "entregas"

    def __str__(self) -> str:
        return f"Entrega de {self.lote.nombre}: acta del {fecha(self.fecha_del_acta)}"
