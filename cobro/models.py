"""Cobro al cliente: el contrato con sus lotes, anticipos, convenios modificatorios, firmantes y
planos de conjunto (#201), su catálogo con la liga de cada concepto a posiciones (#202) y sus
estimaciones al cliente (#204). Las reglas viven en `cobro.contratos`, `cobro.firmantes`,
`cobro.catalogo`, `cobro.unidades`, `cobro.borradores`, `cobro.estimaciones` y `cobro.caratula`."""

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models.functions import Lower

from avance.models import FotoDeAvance
from compras.models import Empresa
from obras.models import Obra
from presupuesto.models import Lote, PartidaDeControl

_MONTO = {"max_digits": 16, "decimal_places": 2}


class Contrato(models.Model):
    """Acuerdo con el cliente para ejecutar toda o parte de una obra. Lo captura control de obra;
    su monto vigente es el original más sus convenios (`cobro.contratos.monto_vigente`).

    El proyecto y la ubicación del encabezado de la estimación salen de la obra (su nombre y su
    domicilio); la empresa es la razón social del grupo que firma el contrato."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    numero = models.CharField("número", max_length=80)
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="+")
    inicio = models.DateField("inicio del periodo")
    fin = models.DateField("fin del periodo")
    monto_original = models.DecimalField(**_MONTO)
    viviendas = models.PositiveIntegerField("viviendas contractuales")
    retencion = models.DecimalField("% de retención", max_digits=5, decimal_places=2)
    apoyo_complementario = models.DecimalField(**_MONTO, null=True, blank=True)
    fecha_del_apoyo = models.DateField("fecha del apoyo complementario", null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    # El catálogo original se captura libremente mientras está abierto; control de obra lo
    # cierra (o lo cierra el primer borrador de estimación) y desde entonces todo cambio a sus
    # conceptos cita un convenio (`cobro.catalogo`).
    catalogo_cerrado_en = models.DateTimeField(
        "catálogo original cerrado el", null=True, blank=True, editable=False
    )
    catalogo_cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        editable=False,
        related_name="+",
    )

    class Meta:
        verbose_name = "contrato"
        verbose_name_plural = "contratos"
        ordering = ["obra", "inicio", "pk"]
        constraints = [
            models.UniqueConstraint("obra", Lower("numero"), name="contrato_unico_por_obra"),
            models.CheckConstraint(
                condition=models.Q(apoyo_complementario__isnull=True, fecha_del_apoyo__isnull=True)
                | models.Q(apoyo_complementario__isnull=False, fecha_del_apoyo__isnull=False),
                name="apoyo_complementario_con_fecha",
            ),
        ]

    def __str__(self) -> str:
        return f"Contrato {self.numero}"

    @property
    def catalogo_abierto(self) -> bool:
        return self.catalogo_cerrado_en is None


class LoteDelContrato(models.Model):
    """Un lote que cubre el contrato. Un lote es de una sola obra y está a lo más en un contrato:
    el lote es único."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="lotes")
    lote = models.OneToOneField(Lote, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "lote del contrato"
        verbose_name_plural = "lotes del contrato"

    def __str__(self) -> str:
        return f"{self.lote} en {self.contrato}"


class Anticipo(models.Model):
    """Monto que el cliente adelanta sobre un contrato; un contrato puede tener varios."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="anticipos")
    numero = models.CharField("número", max_length=40)
    fecha = models.DateField()
    monto = models.DecimalField(**_MONTO)

    class Meta:
        verbose_name = "anticipo"
        verbose_name_plural = "anticipos"
        ordering = ["fecha", "pk"]
        constraints = [
            models.UniqueConstraint("contrato", Lower("numero"), name="anticipo_unico_por_contrato")
        ]

    def __str__(self) -> str:
        return f"Anticipo {self.numero}"


class TipoDeConvenio(models.TextChoices):
    MONTO = "monto", "Monto"
    PLAZO = "plazo", "Plazo"
    CATALOGO = "catalogo", "Catálogo"


class ConvenioModificatorio(models.Model):
    """Cambio formal a un contrato. Nunca reescribe lo ya estimado; su monto (positivo o
    negativo) se suma al monto vigente del contrato."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="convenios")
    numero = models.CharField("número", max_length=40)
    fecha = models.DateField()
    inicio = models.DateField("inicio del periodo")
    fin = models.DateField("fin del periodo")
    monto = models.DecimalField(**_MONTO)
    tipos = ArrayField(models.CharField(max_length=10, choices=TipoDeConvenio.choices))
    descripcion = models.TextField("descripción")
    capturado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "convenio modificatorio"
        verbose_name_plural = "convenios modificatorios"
        ordering = ["fecha", "pk"]
        constraints = [
            models.UniqueConstraint("contrato", Lower("numero"), name="convenio_unico_por_contrato")
        ]

    def __str__(self) -> str:
        return f"Convenio {self.numero}"

    @property
    def tipos_legibles(self) -> str:
        return ", ".join(TipoDeConvenio(t).label.lower() for t in self.tipos)


class Papel(models.TextChoices):
    REALIZO = "realizo", "Realizó"
    AUTORIZO = "autorizo", "Autorizó"


class Firmante(models.Model):
    """Quien firma las estimaciones al cliente de un contrato: «Realizó» (de la empresa) o
    «Autorizó» (del cliente). Solo el administrador lo da de alta o lo cambia; la imagen de
    firma solo la ve él y solo entra en una estimación al emitirla (ADR 0007)."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="firmantes")
    papel = models.CharField(max_length=10, choices=Papel.choices)
    nombre = models.CharField(max_length=120)
    cargo = models.CharField(max_length=120)
    firma = models.CharField("clave de la imagen de firma", max_length=300)

    class Meta:
        verbose_name = "firmante"
        verbose_name_plural = "firmantes"
        ordering = ["contrato", "-papel"]
        constraints = [
            models.UniqueConstraint(fields=["contrato", "papel"], name="un_firmante_por_papel")
        ]

    def __str__(self) -> str:
        return f"{self.get_papel_display()}: {self.nombre}"


class PlanoDeConjunto(models.Model):
    """Plano de la lotificación de un contrato, en PDF o PNG, que sube control de obra. Se
    reemplaza por otro archivo; el anterior se queda en el bucket (nada se borra de él)."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="planos")
    nombre = models.CharField(max_length=120)
    archivo = models.CharField("clave del archivo", max_length=300)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    subido_en = models.DateTimeField()

    class Meta:
        verbose_name = "plano de conjunto"
        verbose_name_plural = "planos de conjunto"
        ordering = ["nombre", "pk"]
        constraints = [
            models.UniqueConstraint("contrato", Lower("nombre"), name="plano_unico_por_nombre")
        ]

    def __str__(self) -> str:
        return self.nombre

    @property
    def es_pdf(self) -> bool:
        return self.archivo.endswith(".pdf")


class UnidadDeConteo(models.TextChoices):
    """Qué cuenta como una unidad de un concepto del contrato (ADR 0006 y 0012)."""

    NIVEL = "nivel", "Nivel"
    VIVIENDA = "vivienda", "Vivienda"
    EDIFICIO = "edificio", "Edificio"


class ConceptoDelContrato(models.Model):
    """Renglón del catálogo del contrato: con lo que se le cobra al cliente. Se liga a posiciones
    (`PosicionLigada`) y cuenta por su unidad de conteo; sin posiciones ligadas se estima a mano.
    Un extraordinario entró por un convenio con el catálogo original ya cerrado."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="conceptos")
    clave = models.CharField("clave del cliente", max_length=40)
    grupo = models.CharField(max_length=120, help_text="P. ej. «4.2 Obra civil».")
    descripcion = models.TextField("descripción")
    unidad = models.CharField(max_length=20)
    cantidad = models.DecimalField("cantidad contractual", max_digits=16, decimal_places=4)
    precio_alzado = models.DecimalField("precio alzado (P.A.)", **_MONTO)
    unidad_de_conteo = models.CharField(
        max_length=10, choices=UnidadDeConteo.choices, blank=True, help_text="Vacía: a mano."
    )
    convenio = models.ForeignKey(
        ConvenioModificatorio,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="El que lo trajo, si es extraordinario.",
    )
    planos = models.ManyToManyField(PlanoDeConjunto, blank=True, related_name="conceptos")

    class Meta:
        verbose_name = "concepto del contrato"
        verbose_name_plural = "conceptos del contrato"
        ordering = ["contrato", "pk"]  # en el orden en que se capturaron
        constraints = [
            models.UniqueConstraint("contrato", Lower("clave"), name="concepto_unico_por_clave")
        ]

    def __str__(self) -> str:
        return f"{self.clave} {self.descripcion}"

    @property
    def extraordinario(self) -> bool:
        return self.convenio_id is not None


class PosicionLigada(models.Model):
    """Una posición (la partida de la rama modelo, que la identifica) ligada a un concepto del
    contrato, y con ella todos los lotes del contrato de ese prototipo. Una posición se liga a lo
    más a un concepto del contrato (ADR 0006); otro contrato puede ligarla a uno suyo."""

    contrato = models.ForeignKey(Contrato, on_delete=models.CASCADE, related_name="+")
    concepto = models.ForeignKey(
        ConceptoDelContrato, on_delete=models.CASCADE, related_name="posiciones"
    )
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = "posición ligada"
        verbose_name_plural = "posiciones ligadas"
        constraints = [
            models.UniqueConstraint(
                fields=["contrato", "partida"], name="posicion_ligada_una_vez_por_contrato"
            )
        ]

    def __str__(self) -> str:
        return f"{self.partida} en {self.concepto}"


class CambioDeConcepto(models.Model):
    """Historial de un concepto con el catálogo original cerrado: un extraordinario que entra o
    un dato que cambia, con el convenio que lo respalda. No se edita ni se borra."""

    concepto = models.ForeignKey(
        ConceptoDelContrato, on_delete=models.CASCADE, related_name="cambios"
    )
    que = models.CharField("qué cambió", max_length=40)
    anterior = models.TextField("valor anterior", blank=True)
    nuevo = models.TextField("valor nuevo")
    convenio = models.ForeignKey(ConvenioModificatorio, on_delete=models.PROTECT, related_name="+")
    hecho_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    hecho_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cambio de concepto"
        verbose_name_plural = "cambios de concepto"
        ordering = ["-hecho_en", "-pk"]

    def __str__(self) -> str:
        return f"{self.concepto.clave}: {self.que}"


class EstadoDeEstimacion(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    EMITIDA = "emitida", "Emitida"
    CANCELADA = "cancelada", "Cancelada"


class EstimacionAlCliente(models.Model):
    """Cobro periódico al cliente sobre un contrato, con número consecutivo por contrato desde 1.

    Mientras es borrador (a lo más uno por contrato) sus unidades y sus montos se calculan al
    vuelo (`cobro.estimaciones`, `cobro.caratula`): aquí solo se guarda lo que captura control de
    obra (periodo, viviendas a construir, unidades excluidas, conceptos a mano, fotos,
    sobrescrituras, liberaciones, deducciones y penalizaciones). Emitirla congela sus unidades
    (`UnidadEstimada`), los datos contractuales de sus conceptos (`ConceptoDeLaEstimacion`) y
    sus montos calculados (`importe`, `retencion_calculada`, `monto_vigente` y la `calculada`
    y el monto del adelanto de cada amortización), que en el borrador quedan vacíos, y guarda su PDF
    definitivo en el bucket (`pdf`), con quién y cuándo (`cobro.emision`). Una emitida solo se
    cancela, con motivo; la cancelada se conserva con su PDF y su número vuelve a quedar libre."""

    contrato = models.ForeignKey(Contrato, on_delete=models.PROTECT, related_name="estimaciones")
    numero = models.PositiveIntegerField("número")
    estado = models.CharField(
        max_length=10, choices=EstadoDeEstimacion.choices, default=EstadoDeEstimacion.BORRADOR
    )
    inicio = models.DateField("inicio del periodo")
    fin = models.DateField("fin del periodo")
    viviendas = models.PositiveIntegerField(
        "viviendas a construir en el periodo",
        null=True,
        blank=True,
        help_text="Vacío: la propuesta (las viviendas con alguna unidad en la estimación).",
    )
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    # Lo calculado, congelado al emitir; vacío en el borrador, que lo calcula al vuelo. El monto
    # vigente del contrato a esa fecha da su % de avance financiero y su saldo por ejercer.
    importe = models.DecimalField(**_MONTO, null=True, blank=True, editable=False)
    retencion_calculada = models.DecimalField(**_MONTO, null=True, blank=True, editable=False)
    monto_vigente = models.DecimalField(**_MONTO, null=True, blank=True, editable=False)
    # Lo que control de obra sobrescribe, siempre con motivo; lo calculado se conserva aparte.
    retencion_sobrescrita = models.DecimalField(**_MONTO, null=True, blank=True)
    motivo_de_la_retencion = models.TextField(blank=True)
    # Al emitir: quién, cuándo y la clave en el bucket del PDF definitivo, que ya no cambia.
    emitida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    emitida_en = models.DateTimeField(null=True, blank=True)
    pdf = models.CharField("clave del PDF emitido", max_length=300, blank=True, editable=False)
    # Al cancelar: quién, cuándo y por qué. La cancelada conserva su PDF.
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    cancelada_en = models.DateTimeField(null=True, blank=True)
    motivo_de_la_cancelacion = models.TextField("motivo de la cancelación", blank=True)
    # El borrador que crea cancelar una emitida la reemplaza: trae precargadas sus unidades.
    reemplaza_a = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name="+"
    )

    class Meta:
        verbose_name = "estimación al cliente"
        verbose_name_plural = "estimaciones al cliente"
        ordering = ["contrato", "numero", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["contrato"],
                condition=models.Q(estado="borrador"),
                name="un_borrador_de_estimacion_por_contrato",
            ),
            models.UniqueConstraint(
                fields=["contrato", "numero"],
                condition=models.Q(estado="emitida"),
                name="un_numero_emitido_por_contrato",
            ),
            models.CheckConstraint(
                condition=models.Q(retencion_sobrescrita__isnull=True)
                | ~models.Q(motivo_de_la_retencion=""),
                name="retencion_sobrescrita_con_motivo",
            ),
            models.CheckConstraint(
                condition=models.Q(estado="borrador")
                | (
                    models.Q(emitida_por__isnull=False, emitida_en__isnull=False)
                    & ~models.Q(pdf="")
                ),
                name="estimacion_emitida_con_pdf",
            ),
            models.CheckConstraint(
                condition=models.Q(estado="borrador")
                | models.Q(
                    importe__isnull=False,
                    retencion_calculada__isnull=False,
                    monto_vigente__isnull=False,
                ),
                name="estimacion_emitida_congelada",
            ),
            models.CheckConstraint(
                condition=~models.Q(estado="cancelada")
                | (
                    models.Q(cancelada_por__isnull=False, cancelada_en__isnull=False)
                    & ~models.Q(motivo_de_la_cancelacion="")
                ),
                name="estimacion_cancelada_con_motivo",
            ),
        ]

    def __str__(self) -> str:
        return f"Estimación {self.numero}"

    @property
    def es_borrador(self) -> bool:
        return self.estado == EstadoDeEstimacion.BORRADOR

    @property
    def es_emitida(self) -> bool:
        return self.estado == EstadoDeEstimacion.EMITIDA

    @property
    def es_cancelada(self) -> bool:
        return self.estado == EstadoDeEstimacion.CANCELADA


class AmortizacionDeLaEstimacion(models.Model):
    """La amortización de un adelanto en una estimación: de un anticipo o, sin anticipo, del
    apoyo complementario. Hay renglón cuando control de obra la sobrescribe (con motivo) y, al
    emitir, uno por cada adelanto del contrato, que congela la calculada y el monto del adelanto
    a esa fecha; en el borrador se calcula al vuelo (`cobro.caratula`). Un adelanto sin renglón
    en una emitida (porque llegó después) no amortiza nada en ella."""

    estimacion = models.ForeignKey(
        EstimacionAlCliente, on_delete=models.CASCADE, related_name="amortizaciones"
    )
    anticipo = models.ForeignKey(
        Anticipo,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacío: el apoyo complementario.",
    )
    # Al emitir: lo calculado y el monto del adelanto en ese momento (de él salen los saldos).
    calculada = models.DecimalField(**_MONTO, null=True, blank=True, editable=False)
    monto_del_adelanto = models.DecimalField(**_MONTO, null=True, blank=True, editable=False)
    sobrescrita = models.DecimalField(**_MONTO, null=True, blank=True)
    motivo = models.TextField(blank=True)

    class Meta:
        verbose_name = "amortización de la estimación"
        verbose_name_plural = "amortizaciones de la estimación"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "anticipo"],
                nulls_distinct=False,
                name="una_amortizacion_por_adelanto",
            ),
            models.CheckConstraint(
                condition=models.Q(calculada__isnull=True, monto_del_adelanto__isnull=True)
                | models.Q(calculada__isnull=False, monto_del_adelanto__isnull=False),
                name="amortizacion_congelada_con_su_adelanto",
            ),
            models.CheckConstraint(
                condition=models.Q(sobrescrita__isnull=True) | ~models.Q(motivo=""),
                name="amortizacion_sobrescrita_con_motivo",
            ),
        ]

    def __str__(self) -> str:
        return f"Amortización de {self.anticipo or 'apoyo complementario'} en {self.estimacion}"


class ConceptoDeLaEstimacion(models.Model):
    """Los datos contractuales de un concepto del catálogo como estaban al emitir la estimación:
    un convenio de catálogo posterior (otro P.A., otra cantidad, otra descripción) no cambia lo
    emitido. Hay uno por cada concepto que tenía el catálogo al emitir."""

    estimacion = models.ForeignKey(
        EstimacionAlCliente, on_delete=models.CASCADE, related_name="conceptos"
    )
    concepto = models.ForeignKey(ConceptoDelContrato, on_delete=models.PROTECT, related_name="+")
    clave = models.CharField("clave del cliente", max_length=40)
    grupo = models.CharField(max_length=120)
    descripcion = models.TextField("descripción")
    unidad = models.CharField(max_length=20)
    cantidad = models.DecimalField("cantidad contractual", max_digits=16, decimal_places=4)
    precio_alzado = models.DecimalField("precio alzado (P.A.)", **_MONTO)

    class Meta:
        verbose_name = "concepto de la estimación"
        verbose_name_plural = "conceptos de la estimación"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "concepto"], name="concepto_congelado_una_vez"
            )
        ]

    def __str__(self) -> str:
        return f"{self.clave} en {self.estimacion}"


class TipoDeRenglon(models.TextChoices):
    LIBERACION = "liberacion", "Liberación de retención"
    DEDUCCION = "deduccion", "Deducción"
    PENALIZACION = "penalizacion", "Penalización"


class RenglonDeLaCaratula(models.Model):
    """Una liberación de retención (cuenta como retención negativa), una deducción o una
    penalización de la estimación: texto libre con monto, que sale como nota al pie."""

    estimacion = models.ForeignKey(
        EstimacionAlCliente, on_delete=models.CASCADE, related_name="renglones"
    )
    tipo = models.CharField(max_length=12, choices=TipoDeRenglon.choices)
    texto = models.TextField()
    monto = models.DecimalField(**_MONTO)

    class Meta:
        verbose_name = "renglón de la carátula"
        verbose_name_plural = "renglones de la carátula"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(monto__gt=0), name="renglon_con_monto")
        ]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()}: {self.texto}"


class _UnidadDeLaEstimacion(models.Model):
    """La identidad de una unidad de conteo de un concepto, congelada como texto (lote, nivel y
    orientación) además de la referencia al lote: sobrevive a cambios de etiquetas, de viviendas
    y de versiones."""

    estimacion = models.ForeignKey(EstimacionAlCliente, on_delete=models.CASCADE, related_name="+")
    concepto = models.ForeignKey(ConceptoDelContrato, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="+")
    nombre_del_lote = models.CharField(max_length=300)
    manzana = models.CharField(max_length=120, blank=True)
    etiqueta = models.CharField("nivel", max_length=10, blank=True)
    orientacion = models.CharField("orientación", max_length=40, blank=True)

    class Meta:
        abstract = True
        ordering = ["pk"]

    @property
    def texto(self) -> str:
        """Dónde está dentro del lote: «PB», «PB Norte» o, la de un edificio, «Lote completo»."""
        return " ".join(t for t in (self.etiqueta, self.orientacion) if t) or "Lote completo"


class UnidadExcluida(_UnidadDeLaEstimacion):
    """Una unidad estimable que control de obra deja fuera del borrador: pasa a la siguiente."""

    class Meta(_UnidadDeLaEstimacion.Meta):
        verbose_name = "unidad excluida"
        verbose_name_plural = "unidades excluidas"
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "concepto", "lote", "etiqueta", "orientacion"],
                name="unidad_excluida_una_vez",
            )
        ]

    def __str__(self) -> str:
        return f"{self.nombre_del_lote} · {self.texto} (excluida)"


class UnidadEstimada(_UnidadDeLaEstimacion):
    """Una unidad que entró en una estimación al emitirla. Mientras esa estimación siga emitida
    (no cancelada), la unidad ya no se propone en otra aunque una partida baje después, se
    renombre su nivel o cambie la orientación de la vivienda (`cobro.estimaciones`): por eso
    guarda también las partidas ligadas que la completaban."""

    partidas = ArrayField(
        models.PositiveBigIntegerField(),
        default=list,
        blank=True,
        help_text="Las pk de las partidas de control ligadas que la completaban al emitir.",
    )

    class Meta(_UnidadDeLaEstimacion.Meta):
        verbose_name = "unidad estimada"
        verbose_name_plural = "unidades estimadas"
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "concepto", "lote", "etiqueta", "orientacion"],
                name="unidad_estimada_una_vez",
            )
        ]

    def __str__(self) -> str:
        return f"{self.nombre_del_lote} · {self.texto}"


class VolumenAMano(models.Model):
    """El volumen de un concepto a mano (sin posiciones ligadas) en una estimación; los
    renglones de su generador suman el volumen."""

    estimacion = models.ForeignKey(
        EstimacionAlCliente, on_delete=models.CASCADE, related_name="a_mano"
    )
    concepto = models.ForeignKey(ConceptoDelContrato, on_delete=models.PROTECT, related_name="+")
    volumen = models.DecimalField(max_digits=16, decimal_places=4)

    class Meta:
        verbose_name = "volumen a mano"
        verbose_name_plural = "volúmenes a mano"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "concepto"], name="un_volumen_a_mano_por_concepto"
            )
        ]

    def __str__(self) -> str:
        return f"{self.concepto.clave} en {self.estimacion}"


class RenglonDelGenerador(models.Model):
    """Un renglón del generador de un concepto a mano: dónde está una parte del volumen
    (en texto) y cuánto."""

    volumen = models.ForeignKey(VolumenAMano, on_delete=models.CASCADE, related_name="renglones")
    texto = models.CharField("dónde", max_length=200)
    cantidad = models.DecimalField(max_digits=16, decimal_places=4)

    class Meta:
        verbose_name = "renglón del generador"
        verbose_name_plural = "renglones del generador"
        ordering = ["volumen", "pk"]

    def __str__(self) -> str:
        return self.texto


class FotoDeLaEstimacion(models.Model):
    """Una foto que sale en el reporte fotográfico de un concepto: elegida de las del avance
    capturado de sus unidades (`de_avance`) o subida aparte desde el borrador."""

    estimacion = models.ForeignKey(
        EstimacionAlCliente, on_delete=models.CASCADE, related_name="fotos"
    )
    concepto = models.ForeignKey(ConceptoDelContrato, on_delete=models.PROTECT, related_name="+")
    clave = models.CharField("clave en el bucket", max_length=300)
    de_avance = models.ForeignKey(
        FotoDeAvance, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "foto de la estimación"
        verbose_name_plural = "fotos de la estimación"
        ordering = ["estimacion", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["estimacion", "concepto", "clave"], name="foto_una_vez_por_concepto"
            )
        ]

    def __str__(self) -> str:
        return self.clave
