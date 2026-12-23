"""Contratos con contratistas (#224): subcontratos y destajos con su alcance por posición, sus
anticipos, los tres saldos a la fecha de alta y sus cambios al contrato. Las reglas viven en
`subcontratos.contratos`; qué partida × lote es de qué contratista, en `subcontratos.alcance`.
Sus estimaciones (#227), en `subcontratos.estimaciones` y `subcontratos.caratula`; sus pagos
(#228), en `subcontratos.pagos`."""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from compras.models import TOPE_DE_LOS_DIAS_DE_CREDITO, ConFechasPuestas, Empresa
from cuentas import fechas
from cuentas.models import Contratista
from obras.models import Obra
from presupuesto.models import Lote, PartidaDeControl

_MONTO = {"max_digits": 16, "decimal_places": 2}
_PORCENTAJE = {"max_digits": 5, "decimal_places": 2}
# Los días de crédito que la base guarda en el contrato y en su estimación.
_DIAS_DE_CREDITO = Q(dias_de_credito__gte=0, dias_de_credito__lte=TOPE_DE_LOS_DIAS_DE_CREDITO)


class TipoDeContrato(models.TextChoices):
    SUBCONTRATO = "subcontrato", "Subcontrato"
    DESTAJO = "destajo", "Destajo"


class EstadoDeContrato(models.TextChoices):
    """Rechazar no es un estado: el contrato vuelve a borrador con el motivo a la vista."""

    BORRADOR = "borrador", "Borrador"
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    AUTORIZADO = "autorizado", "Autorizado"


class ContratoConContratista(models.Model):
    """Un subcontrato o un destajo con un contratista en una obra (no cruza obras, sí sus
    presupuestos). Lo capturan control de obra o el residente y lo autoriza dirección; en
    borrador se edita libre y autorizado solo cambia con cambios al contrato autorizados.

    Su monto no se guarda: es lo ya estimado a su fecha de alta, más lo que sigue en su alcance de
    su paso base a 100 %, más lo devengado por lo que salió (`contratos.monto`). Los saldos a la
    fecha de alta (lo ya estimado, el anticipo por amortizar y lo retenido de cada una de sus
    retenciones al contratista, `RetencionDelContrato`) son de un contrato que ya iba antes de la
    app (en cero para uno nuevo).

    Lleva la empresa que le paga al contratista y sus días de crédito (de 0 a 999; cero: de
    contado; spec #35): los pide el alta y, en cualquier estado, los cambia quien edita contratos
    en la obra sin un cambio al contrato (`contratos.cambiar_empresa_y_dias`); la empresa no se
    vacía una vez puesta. Los contratos de antes de la spec quedaron sin empresa y de contado."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    numero = models.PositiveIntegerField("número", help_text="Consecutivo por obra: C-1, C-2…")
    tipo = models.CharField(max_length=12, choices=TipoDeContrato.choices)
    contratista = models.ForeignKey(Contratista, on_delete=models.PROTECT, related_name="+")
    empresa = models.ForeignKey(
        Empresa,
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        help_text="La que le paga al contratista. Vacía solo en los contratos de antes de Pagos.",
    )
    dias_de_credito = models.PositiveIntegerField(
        "días de crédito",
        default=0,
        help_text="Cero: de contado. Valen para las estimaciones que se autoricen después.",
    )
    estado = models.CharField(
        max_length=14, choices=EstadoDeContrato.choices, default=EstadoDeContrato.BORRADOR
    )
    iva = models.DecimalField("% de IVA", **_PORCENTAJE, default=0)
    ya_estimado = models.DecimalField("importe ya estimado a la fecha de alta", **_MONTO, default=0)
    anticipo_por_amortizar = models.DecimalField(
        "saldo del anticipo por amortizar a la fecha de alta", **_MONTO, default=0
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    enviado_en = models.DateTimeField(null=True)
    intervinieron = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="+",
        blank=True,
        help_text="Quienes lo llenaron o lo enviaron en cualquier momento (ni un rechazo ni un "
        "reenvío los borra): con quien lo creó y quien lo envió, sus autores, que no lo autorizan "
        "salvo dirección.",
    )
    autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    autorizado_en = models.DateTimeField(null=True)
    rechazado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    rechazado_en = models.DateTimeField(null=True)
    motivo_del_rechazo = models.TextField(blank=True)

    class Meta:
        verbose_name = "contrato con contratista"
        verbose_name_plural = "contratos con contratistas"
        ordering = ["obra", "numero"]
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "numero"], name="contrato_con_contratista_unico"
            ),
            models.CheckConstraint(
                condition=Q(iva__gte=0, iva__lte=100),
                name="porcentajes_del_contrato_con_contratista",
            ),
            models.CheckConstraint(
                condition=Q(ya_estimado__gte=0, anticipo_por_amortizar__gte=0),
                name="saldos_a_la_fecha_de_alta_no_negativos",
            ),
            models.CheckConstraint(
                condition=~Q(estado=EstadoDeContrato.AUTORIZADO)
                | Q(autorizado_por__isnull=False, autorizado_en__isnull=False),
                name="contrato_con_contratista_autorizado_firmado",
            ),
            models.CheckConstraint(
                condition=_DIAS_DE_CREDITO,
                name="dias_de_credito_del_contrato_de_0_a_999",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.folio} de {self.contratista}"

    @property
    def folio(self) -> str:
        return f"C-{self.numero}"

    @property
    def editable(self) -> bool:
        """En borrador (también el rechazado) se edita libre; autorizado, solo con cambios."""
        return self.estado == EstadoDeContrato.BORRADOR


class AnticipoDelContrato(ConFechasPuestas):
    """Un anticipo al contratista: monto sin IVA y fecha; un contrato tiene cero o varios. Entra
    con el alta del contrato o por un cambio al contrato autorizado (`cambio`): lo por pagar al
    cierre de un día (el pasivo del reporte de pagos, spec #35) lo cuenta desde la autorización
    del contrato o desde la de ese cambio."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.CASCADE, related_name="anticipos"
    )
    monto = models.DecimalField(**_MONTO)
    fecha = models.DateField()
    cambio = models.ForeignKey(
        "CambioAlContrato",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="anticipos_que_agrego",
        help_text="El cambio al contrato que lo agregó; vacío, entró con el alta.",
    )

    class Meta:
        verbose_name = "anticipo del contrato"
        verbose_name_plural = "anticipos del contrato"
        ordering = ["fecha", "pk"]
        constraints = [
            models.CheckConstraint(condition=Q(monto__gt=0), name="anticipo_del_contrato_positivo")
        ]

    def __str__(self) -> str:
        return f"Anticipo del {fechas.fecha(self.fecha)}"


# El largo del nombre de una retención al contratista: el de la lista del contrato y el del cambio
# que la agrega o la nombra.
LARGO_DEL_NOMBRE_DE_RETENCION = 80


class RetencionDelContrato(models.Model):
    """Una retención al contratista: lo que la constructora le retiene de cada estimación, con
    nombre (único en su contrato, sin distinguir mayúsculas), un % sobre el importe sin IVA de la
    estimación y lo retenido a la fecha de alta (cero en un contrato nuevo), que arranca su
    acumulado. Un contrato tiene cero o varias, en el orden en que se dieron de alta."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.CASCADE, related_name="retenciones"
    )
    nombre = models.CharField(max_length=LARGO_DEL_NOMBRE_DE_RETENCION)
    porcentaje = models.DecimalField("% de retención", **_PORCENTAJE)
    retenido_al_alta = models.DecimalField("retenido a la fecha de alta", **_MONTO, default=0)

    class Meta:
        verbose_name = "retención del contrato"
        verbose_name_plural = "retenciones del contrato"
        ordering = ["contrato", "pk"]
        constraints = [
            models.UniqueConstraint(
                "contrato", Lower("nombre"), name="un_nombre_por_retencion_del_contrato"
            ),
            models.CheckConstraint(
                condition=~Q(nombre="") & Q(porcentaje__gte=0, porcentaje__lte=100),
                name="retencion_del_contrato_con_nombre_y_porcentaje",
            ),
            models.CheckConstraint(
                condition=Q(retenido_al_alta__gte=0), name="retenido_al_alta_no_negativo"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.nombre} del {self.contrato.folio}"


class RenglonDelAlcance(models.Model):
    """Una posición (la partida de la rama modelo que la identifica, o la partida misma sin
    lotes) a un precio sin IVA por partida × lote; sus partidas × lote son `partidas`."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.CASCADE, related_name="renglones"
    )
    posicion = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    precio = models.DecimalField("precio sin IVA", **_MONTO)

    class Meta:
        verbose_name = "renglón del alcance"
        verbose_name_plural = "renglones del alcance"
        ordering = ["contrato", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["contrato", "posicion"], name="una_posicion_por_contrato"
            ),
            models.CheckConstraint(condition=Q(precio__gt=0), name="precio_del_alcance_positivo"),
        ]

    def __str__(self) -> str:
        return f"{self.posicion.nombre} en {self.contrato}"


class PartidaDelAlcance(models.Model):
    """Una partida de control × lote (vacío sin lotes) del alcance del contrato.

    `vigente`: el contrato está autorizado y no se ha quitado; una partida × lote está a lo más
    en un alcance vigente (la base lo garantiza). Al volverse vigente guarda su **paso base** (el
    validado ese día) y su fecha de entrada; al quitarse por un cambio guarda la fecha y el paso
    validado ese día, hasta donde se le estima a este contrato."""

    renglon = models.ForeignKey(
        RenglonDelAlcance, on_delete=models.CASCADE, related_name="partidas"
    )
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, related_name="+")
    vigente = models.BooleanField(default=False)
    paso_base = models.PositiveSmallIntegerField(null=True)
    entro_el = models.DateField(null=True)
    quitada_el = models.DateField(null=True)
    paso_al_quitar = models.PositiveSmallIntegerField(null=True)

    class Meta:
        verbose_name = "partida del alcance"
        verbose_name_plural = "partidas del alcance"
        ordering = ["renglon", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["partida", "lote"],
                condition=Q(vigente=True),
                nulls_distinct=False,
                name="una_partida_por_alcance_vigente",
            ),
            models.UniqueConstraint(
                fields=["renglon", "partida", "lote"],
                condition=Q(quitada_el__isnull=True),
                nulls_distinct=False,
                name="una_vez_en_el_alcance_del_contrato",
            ),
            models.CheckConstraint(
                condition=Q(vigente=False)
                | Q(paso_base__isnull=False, entro_el__isnull=False, quitada_el__isnull=True),
                name="partida_vigente_con_paso_base",
            ),
        ]

    def __str__(self) -> str:
        return self.partida.en(self.lote)


class EstadoDeCambio(models.TextChoices):
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    AUTORIZADO = "autorizado", "Autorizado"
    RECHAZADO = "rechazado", "Rechazado"


class CambioAlContrato(models.Model):
    """Una modificación propuesta a un contrato autorizado, con su descripción; surte efecto al
    autorizarse. Rechazado no se reabre: se propone otro."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.CASCADE, related_name="cambios"
    )
    numero = models.PositiveIntegerField("número", help_text="Consecutivo por contrato.")
    descripcion = models.TextField("descripción")
    estado = models.CharField(
        max_length=14, choices=EstadoDeCambio.choices, default=EstadoDeCambio.POR_AUTORIZAR
    )
    propuesto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    propuesto_en = models.DateTimeField(auto_now_add=True)
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True)
    motivo = models.TextField(blank=True, help_text="El del rechazo.")

    class Meta:
        verbose_name = "cambio al contrato"
        verbose_name_plural = "cambios al contrato"
        ordering = ["contrato", "numero"]
        constraints = [
            models.UniqueConstraint(fields=["contrato", "numero"], name="cambio_al_contrato_unico"),
            models.CheckConstraint(
                condition=~Q(estado=EstadoDeCambio.RECHAZADO) | ~Q(motivo=""),
                name="cambio_rechazado_con_motivo",
            ),
        ]

    def __str__(self) -> str:
        return f"Cambio {self.numero} al {self.contrato.folio}"


class QueCambia(models.TextChoices):
    ENTRA = "entra", "Entra al alcance"
    SALE = "sale", "Sale del alcance"
    PRECIO = "precio", "Precio"
    IVA = "iva", "% de IVA"
    RETENCION = "retencion", "% de retención"
    RETENCION_NUEVA = "retencion_nueva", "Retención nueva"
    SIN_RETENCION = "sin_retencion", "Retención que se quita"
    ANTICIPO = "anticipo", "Anticipo nuevo"
    SIN_ANTICIPO = "sin_anticipo", "Anticipo que se quita"


class ModificacionDelCambio(models.Model):
    """Una de las modificaciones de un cambio al contrato. Según `que`: una partida × lote que
    entra (con su posición y el precio del renglón nuevo) o sale; el precio nuevo de una posición;
    el % de IVA; el % nuevo de una retención al contratista (`retencion`, con su `nombre` y el %
    del que pasa, `porcentaje_anterior`: el de hoy al proponerlo y el que reemplazó al
    autorizarlo; vacío si no se sabe), una retención nueva (`nombre` y `porcentaje`) o una que se
    quita (`retencion`, copia su `nombre`); un anticipo nuevo (monto y fecha) o uno que se quita
    (copia su monto y fecha)."""

    cambio = models.ForeignKey(
        CambioAlContrato, on_delete=models.CASCADE, related_name="modificaciones"
    )
    que = models.CharField(max_length=20, choices=QueCambia.choices)
    posicion = models.ForeignKey(
        PartidaDeControl, on_delete=models.PROTECT, null=True, related_name="+"
    )
    partida = models.ForeignKey(
        PartidaDeControl, on_delete=models.PROTECT, null=True, related_name="+"
    )
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, null=True, related_name="+")
    precio = models.DecimalField(**_MONTO, null=True)
    porcentaje = models.DecimalField(**_PORCENTAJE, null=True)
    monto = models.DecimalField(**_MONTO, null=True)
    fecha = models.DateField(null=True)
    anticipo = models.ForeignKey(
        AnticipoDelContrato, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    retencion = models.ForeignKey(
        RetencionDelContrato, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    nombre = models.CharField(max_length=LARGO_DEL_NOMBRE_DE_RETENCION, blank=True)
    porcentaje_anterior = models.DecimalField(**_PORCENTAJE, null=True)

    class Meta:
        verbose_name = "modificación del cambio"
        verbose_name_plural = "modificaciones del cambio"
        ordering = ["cambio", "pk"]

    def __str__(self) -> str:
        return self.get_que_display()


class EstadoDeEstimacion(models.TextChoices):
    """Rechazar no es un estado: la estimación vuelve a borrador con el motivo a la vista."""

    BORRADOR = "borrador", "Borrador"
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    AUTORIZADA = "autorizada", "Autorizada"


class EstimacionDeSubcontrato(ConFechasPuestas):
    """Lo que se le paga a un contratista (subcontrato o destajo) por los incrementos de paso
    validados de su alcance, con su carátula (#227). Las reglas viven en
    `subcontratos.estimaciones` y la carátula en `subcontratos.caratula`. Al autorizarse congela
    los días de crédito de su contrato (spec #35): Pagos la vence a esos días de su autorización.

    El borrador no guarda lo calculado: su fila existe desde que control de obra le captura algo
    (periodo, deducciones, sobrescrituras) y solo guarda eso; sus renglones y su carátula se
    arman al abrirlo. Al enviarla se congelan (`RenglonEstimado`, `RetencionDeLaEstimacion` y los
    montos de aquí); al rechazarla vuelve a borrador sin ellos. Sus deducciones y sus devoluciones
    de retención (`DevolucionDeRetencion`) son suyas desde el borrador. Con importe cero se envía
    solo si devuelve algo (`estimaciones`). Autorizada no se cancela ni se edita. Un contrato
    tiene a lo más una abierta (en borrador o por autorizar)."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.PROTECT, related_name="estimaciones"
    )
    numero = models.PositiveIntegerField("número", help_text="Consecutivo por contrato, desde 1.")
    estado = models.CharField(
        max_length=14, choices=EstadoDeEstimacion.choices, default=EstadoDeEstimacion.BORRADOR
    )
    inicio = models.DateField(null=True, help_text="Vacío en el borrador: el periodo propuesto.")
    fin = models.DateField(null=True)
    amortizacion_sobrescrita = models.DecimalField(**_MONTO, null=True)
    motivo_de_la_amortizacion = models.TextField(blank=True)

    # Lo congelado al enviarla (vacío en el borrador).
    importe = models.DecimalField(
        **_MONTO, null=True, help_text="Neto del periodo: Σ renglones, ya sin lo por descontar."
    )
    por_descontar = models.DecimalField(
        **_MONTO, null=True, help_text="Σ renglones negativos (avance que bajó), en positivo."
    )
    amortizacion_calculada = models.DecimalField(**_MONTO, null=True)
    tasa_de_iva = models.DecimalField(**_PORCENTAJE, null=True)
    iva = models.DecimalField(**_MONTO, null=True)
    liquido = models.DecimalField("líquido", **_MONTO, null=True)
    monto_del_contrato = models.DecimalField(**_MONTO, null=True)
    por_amortizar_inicial = models.DecimalField(
        **_MONTO,
        null=True,
        help_text="El saldo por amortizar del contrato antes de su primera estimación.",
    )

    enviada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    enviada_en = models.DateTimeField(null=True)
    intervinieron = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="+",
        blank=True,
        help_text="Quienes la llenaron o la enviaron en cualquier momento (ni un rechazo ni un "
        "reenvío los borra): con quien la envió, sus autores, que no la autorizan salvo dirección.",
    )
    autorizada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    autorizada_en = models.DateTimeField(null=True)
    dias_de_credito = models.PositiveIntegerField(
        "días de crédito",
        default=0,
        help_text="Los de su contrato al autorizarla; cero en las autorizadas antes de Pagos.",
    )
    rechazada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    rechazada_en = models.DateTimeField(null=True)
    motivo_del_rechazo = models.TextField(blank=True)

    class Meta:
        verbose_name = "estimación de subcontrato"
        verbose_name_plural = "estimaciones de subcontrato"
        ordering = ["contrato", "numero"]
        constraints = [
            models.UniqueConstraint(
                fields=["contrato", "numero"], name="estimacion_de_subcontrato_unica"
            ),
            models.UniqueConstraint(
                fields=["contrato"],
                condition=Q(estado__in=["borrador", "por_autorizar"]),
                name="una_estimacion_abierta_por_contrato",
            ),
            models.CheckConstraint(
                condition=Q(estado="borrador")
                | Q(
                    inicio__isnull=False,
                    fin__isnull=False,
                    importe__gte=0,
                    por_descontar__gte=0,
                    amortizacion_calculada__isnull=False,
                    tasa_de_iva__isnull=False,
                    iva__isnull=False,
                    liquido__gte=0,
                    monto_del_contrato__isnull=False,
                    por_amortizar_inicial__isnull=False,
                    enviada_por__isnull=False,
                    enviada_en__isnull=False,
                ),
                name="estimacion_enviada_congelada",
            ),
            models.CheckConstraint(
                condition=~Q(estado="autorizada")
                | Q(autorizada_por__isnull=False, autorizada_en__isnull=False),
                name="estimacion_autorizada_firmada",
            ),
            models.CheckConstraint(
                condition=Q(inicio__isnull=True, fin__isnull=True)
                | Q(inicio__isnull=False, inicio__lte=models.F("fin")),
                name="periodo_de_la_estimacion_en_orden",
            ),
            models.CheckConstraint(
                condition=Q(amortizacion_sobrescrita__isnull=True)
                | Q(amortizacion_sobrescrita__gte=0) & ~Q(motivo_de_la_amortizacion=""),
                name="amortizacion_de_subcontrato_sobrescrita_con_motivo",
            ),
            models.CheckConstraint(
                condition=_DIAS_DE_CREDITO,
                name="dias_de_credito_de_la_estimacion_de_0_a_999",
            ),
        ]

    def __str__(self) -> str:
        return f"Estimación {self.numero} del {self.contrato.folio}"

    @property
    def folio(self) -> str:
        return f"{self.contrato.folio} · E-{self.numero}"

    @property
    def es_borrador(self) -> bool:
        return self.estado == EstadoDeEstimacion.BORRADOR


class RetencionDeLaEstimacion(models.Model):
    """Una retención del contrato en una estimación de subcontrato. En el borrador existe solo si
    se sobrescribió: guarda la sobrescrita y su motivo (la calculada se arma al abrirlo). Al
    enviarla, cada retención del contrato congela aquí su calculada; al rechazarla se borra lo
    congelado y la sobrescritura se queda."""

    estimacion = models.ForeignKey(
        EstimacionDeSubcontrato, on_delete=models.CASCADE, related_name="retenciones"
    )
    retencion = models.ForeignKey(RetencionDelContrato, on_delete=models.PROTECT, related_name="+")
    calculada = models.DecimalField(**_MONTO, null=True, help_text="Vacía en el borrador.")
    sobrescrita = models.DecimalField(
        **_MONTO,
        null=True,
        help_text="De cero o más: lo retenido se regresa con una devolución de retención.",
    )
    motivo = models.TextField(blank=True)

    class Meta:
        verbose_name = "retención de la estimación"
        verbose_name_plural = "retenciones de la estimación"
        ordering = ["estimacion", "retencion"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "retencion"], name="una_vez_cada_retencion_por_estimacion"
            ),
            models.CheckConstraint(
                condition=Q(sobrescrita__isnull=True) | ~Q(motivo=""),
                name="retencion_de_la_estimacion_sobrescrita_con_motivo",
            ),
            models.CheckConstraint(
                condition=Q(sobrescrita__isnull=True) | Q(sobrescrita__gte=0),
                name="retencion_de_la_estimacion_sobrescrita_no_negativa",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.retencion.nombre} de la {self.estimacion}"


class DevolucionDeRetencion(models.Model):
    """Lo que una estimación de subcontrato le regresa al contratista de una de las retenciones de
    su contrato: un monto mayor que cero, sin IVA, que suma al líquido. Se agrega y se quita en el
    borrador, sin rebasar lo que esa retención tiene por devolver (`estimaciones`), y se queda
    con la estimación al enviarla, como sus deducciones."""

    estimacion = models.ForeignKey(
        EstimacionDeSubcontrato, on_delete=models.CASCADE, related_name="devoluciones"
    )
    retencion = models.ForeignKey(RetencionDelContrato, on_delete=models.PROTECT, related_name="+")
    monto = models.DecimalField("monto sin IVA", **_MONTO)

    class Meta:
        verbose_name = "devolución de retención"
        verbose_name_plural = "devoluciones de retención"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(monto__gt=0), name="devolucion_de_retencion_positiva"
            )
        ]

    def __str__(self) -> str:
        return f"Devolución de {self.retencion.nombre} de la {self.estimacion}"


class RenglonEstimado(models.Model):
    """Una partida × lote del alcance en una estimación enviada: del paso estimado anterior (o
    el paso base) al validado al fin del periodo, a su precio. Negativo si el avance bajó."""

    estimacion = models.ForeignKey(
        EstimacionDeSubcontrato, on_delete=models.CASCADE, related_name="renglones"
    )
    partida_del_alcance = models.ForeignKey(
        PartidaDelAlcance, on_delete=models.PROTECT, related_name="+"
    )
    paso_anterior = models.PositiveSmallIntegerField()
    paso = models.PositiveSmallIntegerField()
    precio = models.DecimalField(**_MONTO)
    importe = models.DecimalField(**_MONTO)

    class Meta:
        verbose_name = "renglón estimado"
        verbose_name_plural = "renglones estimados"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "partida_del_alcance"],
                name="un_renglon_por_partida_estimada",
            ),
            models.CheckConstraint(
                condition=~Q(paso=models.F("paso_anterior")),
                name="renglon_estimado_con_incremento",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.partida_del_alcance} en la {self.estimacion}"


class DeduccionDeLaEstimacion(models.Model):
    """Lo que se le descuenta al contratista en una estimación, ajeno al anticipo y a las
    retenciones (material que surtió la constructora, préstamos, multas): texto libre y monto."""

    estimacion = models.ForeignKey(
        EstimacionDeSubcontrato, on_delete=models.CASCADE, related_name="deducciones"
    )
    texto = models.CharField(max_length=200)
    monto = models.DecimalField(**_MONTO)

    class Meta:
        verbose_name = "deducción de la estimación"
        verbose_name_plural = "deducciones de la estimación"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(monto__gt=0) & ~Q(texto=""), name="deduccion_con_texto_y_monto"
            )
        ]

    def __str__(self) -> str:
        return self.texto


class PagoDelContrato(models.Model):
    """Registro de que contabilidad pagó (fecha, monto con IVA si el contrato lo lleva,
    referencia) parte de una estimación autorizada del contrato o, sin estimación, de su anticipo;
    el pago ocurre fuera de la app (#228). Se registra con `subcontratos.pagos`; los saldos no se
    guardan: el de una estimación es su líquido menos sus pagos; el del anticipo, lo que sus pagos
    no han cubierto, con el IVA de hoy. Por eso un pago del anticipo guarda la tasa de IVA del
    contrato al registrarse: cubre su monto entre uno más esa tasa (ADR 0028). Uno de estimación
    no la guarda: la estimación congela la suya al enviarse."""

    contrato = models.ForeignKey(
        ContratoConContratista, on_delete=models.PROTECT, related_name="pagos"
    )
    estimacion = models.ForeignKey(
        EstimacionDeSubcontrato,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="pagos",
        help_text="Vacía: pago del anticipo.",
    )
    fecha = models.DateField()
    monto = models.DecimalField(**_MONTO, help_text="Con IVA, si el contrato lo lleva.")
    tasa_de_iva = models.DecimalField(
        "% de IVA",
        **_PORCENTAJE,
        null=True,
        blank=True,
        help_text="La del contrato al registrar un pago del anticipo; vacía en uno de estimación.",
    )
    referencia = models.CharField(max_length=100, help_text="De la transferencia o el cheque.")
    folio_de_factura = models.CharField(max_length=60, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "pago del contrato"
        verbose_name_plural = "pagos del contrato"
        ordering = ["contrato", "fecha", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(monto__gt=0) & ~Q(referencia=""), name="pago_del_contrato_completo"
            ),
            models.CheckConstraint(
                condition=Q(estimacion__isnull=True, tasa_de_iva__isnull=False)
                | Q(estimacion__isnull=False, tasa_de_iva__isnull=True),
                name="tasa_de_iva_solo_del_pago_del_anticipo",
            ),
        ]

    def __str__(self) -> str:
        return f"Pago del {self.contrato.folio} · {fechas.fecha(self.fecha)}"

    @property
    def concepto(self) -> str:
        """A qué se pagó: «Estimación n» o «Anticipo»."""
        if self.estimacion_id is None:
            return "Anticipo"
        return f"Estimación {self.estimacion.numero}"
