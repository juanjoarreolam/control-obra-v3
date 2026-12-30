"""Modelos de presupuesto: presupuestos de una obra, sus versiones publicadas y sus insumos.

Para leer un presupuesto, fuera de esta app, usa `presupuesto.vigente` (árbol, explosión e
identidad de renglones sobre la versión vigente). Para publicar, `presupuesto.publicacion`.

- `Renglon` es la **identidad estable** de un renglón de Opus dentro de un presupuesto: (archivo
  de Opus de origen, ID de renglón), ADR 0005. Todo lo que cuelga del presupuesto (lotes,
  partidas de control) apunta a él, no a una versión.
- `RenglonDeVersion` es ese renglón tal como vino en una versión concreta (cantidades e importes).
- `Insumo` es único por clave en la obra; la explosión de cada versión apunta a él. El salario
  base y el FSR de la mano de obra son de cada versión (`SalarioDeVersion`).
- `Lote` es un agrupador del nivel de lotificación (ADR 0009): apunta a su `Renglon` y, por su
  ficha, a una `Manzana` y una `Etapa` de los catálogos de la obra.
- `PartidaDeControl` es un agrupador o un concepto elegido por control de obra (ADR 0001 y
  0018), o varios conceptos de un agrupador juntos (ADR 0020): apunta a su `Renglon` (o a su
  agrupador y a sus conceptos, `ConceptoDeLaPartida`) y, si el presupuesto tiene lotes, al lote
  del que cuelga.
- `ViviendaDelPrototipo` es una vivienda de un nivel del prototipo; `ViviendaDelLote`, su réplica
  en un lote (o una excepción del lote). Se capturan con `presupuesto.viviendas` y se cuentan con
  `presupuesto.vigente.viviendas`.
"""

from django.conf import settings
from django.db import models
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce, Lower

from obras.models import Obra
from presupuesto import nombre_abreviado
from presupuesto.agrupar import sin_etiqueta
from presupuesto.opus import archivo as formato_opus
from presupuesto.tipo_de_presupuesto import URBANIZACION, VIVIENDA, TipoDePresupuesto


class TipoDeRenglon(models.TextChoices):
    RAIZ = "raiz", "Raíz"
    AGRUPADOR = "agrupador", "Agrupador"
    CONCEPTO = "concepto", "Concepto"


def con_su_agrupador(agrupador: str | None, propio: str) -> str:
    """Cómo se nombra un concepto: después de su agrupador, «MURO N1 › Malla» (ADR 0018). Sin
    agrupador (o sin nombre propio), lo que haya. La única copia de esa forma: la usan
    `PartidaDeControl.nombre` y los mensajes y la pantalla de `presupuesto.partidas`."""
    return " › ".join(p for p in (agrupador, propio) if p)


def con_su_clave(renglon) -> str:
    """Un renglón de Opus con su clave, «M-02 MURO N2»; sin clave ni descripción, su ID de Opus.
    `renglon`: un `Renglon` o el `versiones.Nodo` de un árbol."""
    return " ".join(p for p in (renglon.clave, renglon.descripcion) if p) or str(renglon.opus_id)


def nombre_de_la_partida(nombre_corto: str, renglon, agrupador: str | None) -> str:
    """Cómo se nombra la partida de un renglón, la única copia de la regla (ADR 0018): un
    agrupador, con su nombre corto o el de Opus con su clave; un concepto, «agrupador › nombre
    corto o concepto», sin su clave. `renglon`: su `Renglon` (`PartidaDeControl.nombre`) o su
    `versiones.Nodo` en el árbol vigente (la pantalla de partidas, que así no consulta el de cada
    partida); `agrupador`: la descripción del de un concepto."""
    return con_su_agrupador(*partes_del_nombre(nombre_corto, renglon, agrupador))


def partes_del_nombre(nombre_corto: str, renglon, agrupador: str | None) -> tuple[str, str]:
    """`nombre_de_la_partida` en sus dos partes, (agrupador, lo propio): las listas dibujan el
    agrupador en su columna (`templates/_nombre_en_cascada.html`). Sin «›» (una partida de un
    agrupador, o de un concepto sin agrupador o sin nombre propio), el agrupador va vacío y lo
    propio es el nombre entero."""
    if renglon.tipo != TipoDeRenglon.CONCEPTO:
        return "", nombre_corto or con_su_clave(renglon)
    agrupador, propio = _en_dos(agrupador, nombre_corto or renglon.descripcion)
    return agrupador, propio or con_su_clave(renglon)


def _en_dos(agrupador: str | None, propio: str) -> tuple[str, str]:
    """(agrupador, propio) si están los dos; si falta uno, ("", lo que haya)."""
    if agrupador and propio:
        return agrupador, propio
    return "", con_su_agrupador(agrupador, propio)


def _cantidad(**opciones):
    """Cantidades, precios e importes de Opus (`decimal(19,6)`)."""
    return models.DecimalField(max_digits=24, decimal_places=6, **opciones)


def _por_unidad(**opciones):
    """Explosión por unidad: productos de varias matrices anidadas, sin redondear."""
    return models.DecimalField(max_digits=50, decimal_places=30, **opciones)


class Presupuestos(models.QuerySet):
    def traen_los_dos_tipos(self) -> bool:
        """Si entre estos hay de vivienda y de urbanización, en una consulta:
        `vigente.presupuestos(obra).traen_los_dos_tipos()`. Repite en la base la regla de
        `Presupuesto.tipo` (con nivel de lotificación, vivienda): si una cambia, la otra también."""
        cuantos = self.aggregate(
            vivienda=Count("pk", filter=Q(nivel_de_lotificacion__isnull=False)),
            urbanizacion=Count("pk", filter=Q(nivel_de_lotificacion__isnull=True)),
        )
        return bool(cuantos["vivienda"] and cuantos["urbanizacion"])


class Presupuesto(models.Model):
    """Una parte de la obra tal como se elaboró en un archivo de Opus (prototipo, urbanización…).
    Su tipo, vivienda o urbanización, sale de si tiene nivel de lotificación (`tipo`,
    `presupuesto.tipo_de_presupuesto`)."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="presupuestos")
    nombre = models.CharField(max_length=200)
    archivo_de_opus = models.CharField(
        max_length=36,
        help_text="RecoveryForkID del respaldo: identifica el archivo de Opus de origen.",
    )
    familia_de_opus = models.CharField(
        max_length=36, help_text="FamilyGUID del respaldo: una copia del archivo lo conserva."
    )
    vigente = models.OneToOneField(
        "Version", on_delete=models.PROTECT, null=True, related_name="+", editable=False
    )
    nivel_de_lotificacion = models.SmallIntegerField(
        null=True,
        editable=False,
        help_text="Nivel de Opus en el que cada agrupador es un lote; vacío: sin lotes.",
    )
    rama_modelo = models.ForeignKey(
        "Lote",
        on_delete=models.SET_NULL,
        null=True,
        editable=False,
        related_name="+",
        help_text="Lote sobre el que control de obra elige las partidas de control; la app las "
        "replica en los demás lotes por su posición.",
    )

    objects = Presupuestos.as_manager()

    class Meta:
        ordering = ["obra", "nombre"]
        verbose_name = "presupuesto"
        verbose_name_plural = "presupuestos"
        constraints = [
            models.UniqueConstraint(fields=["obra", "nombre"], name="presupuesto_unico_por_nombre"),
            models.UniqueConstraint(
                fields=["obra", "archivo_de_opus"], name="presupuesto_unico_por_archivo_de_opus"
            ),
        ]

    def __str__(self) -> str:
        return self.nombre

    @property
    def tipo(self) -> TipoDePresupuesto:
        """De vivienda con nivel de lotificación, de urbanización sin él: la regla
        (`presupuesto.tipo_de_presupuesto`), que `Presupuestos.traen_los_dos_tipos` repite como
        consulta. Al cambiar el nivel, cambia el tipo."""
        return URBANIZACION if self.nivel_de_lotificacion is None else VIVIENDA

    @property
    def nombre_con_tipo(self) -> str:
        """Como se muestra en listas y opciones: «Prototipo Edificio A · Vivienda»."""
        return f"{self.nombre} · {self.tipo.label}"


class ArchivoSubido(models.Model):
    """Un archivo del importador que el administrador subió a una obra para publicarlo."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="archivos_de_opus")
    nombre = models.CharField(max_length=255)
    contenido = models.BinaryField()
    sha256 = models.CharField(max_length=64)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    subido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "archivo del importador"
        verbose_name_plural = "archivos del importador"

    def __str__(self) -> str:
        return self.nombre


class Version(models.Model):
    """El presupuesto tal como quedó en una importación; una vez publicada no se modifica."""

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT, related_name="versiones")
    numero = models.PositiveIntegerField()
    archivo = models.ForeignKey(ArchivoSubido, on_delete=models.PROTECT, related_name="versiones")
    origen = models.JSONField(help_text="Identidad del respaldo de Opus (formato del importador).")
    cambio_de_archivo = models.BooleanField(
        default=False,
        help_text="Viene de otro archivo de Opus que conserva la mayoría de los IDs "
        "(posible copia o restauración); desde ella, ese archivo es el origen.",
    )
    resoluciones = models.JSONField(
        default=dict,
        blank=True,
        help_text="Insumos con la misma clave y distinta unidad o descripción en otro "
        "presupuesto de la obra: clave → «obra» (se conservó) o «archivo» (se tomó la nueva).",
    )
    publicada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    publicada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["presupuesto", "-numero"]
        verbose_name = "versión de presupuesto"
        verbose_name_plural = "versiones de presupuesto"
        constraints = [
            models.UniqueConstraint(
                fields=["presupuesto", "numero"], name="version_unica_por_numero"
            )
        ]

    def __str__(self) -> str:
        return f"{self.presupuesto} v{self.numero}"

    @property
    def es_base(self) -> bool:
        return self.numero == 1


class Renglon(models.Model):
    """Identidad estable de un renglón de Opus entre versiones: (presupuesto, ID de Opus).

    Guarda cómo se veía en la última versión que lo trajo, para nombrar lo retirado: también el
    renglón del que colgaba (`padre`), que nombra a un concepto que es partida de control.
    """

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT, related_name="renglones")
    opus_id = models.BigIntegerField("ID de Opus")
    tipo = models.CharField(max_length=10, choices=TipoDeRenglon.choices)
    nivel = models.SmallIntegerField(help_text="Nivel de Opus: raíz -1, catálogo 0.")
    clave = models.CharField(max_length=100, blank=True)
    descripcion = models.TextField(blank=True)
    padre = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        db_index=False,
        help_text="El renglón del que colgaba en la última versión que lo trajo; vacío en la raíz.",
    )

    class Meta:
        verbose_name = "renglón"
        verbose_name_plural = "renglones"
        constraints = [
            models.UniqueConstraint(
                fields=["presupuesto", "opus_id"], name="renglon_unico_por_id_de_opus"
            )
        ]

    def __str__(self) -> str:
        return con_su_clave(self)


class _DelCatalogoDeLaObra(models.Model):
    """Un renglón de un catálogo de la obra que solo tiene nombre, único sin distinguir
    mayúsculas. Se lee y se da de alta con `presupuesto.ficha_del_lote`."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="%(class)ss")
    nombre = models.CharField(max_length=80)

    class Meta:
        abstract = True
        ordering = ["obra", "nombre"]

    def __str__(self) -> str:
        return self.nombre


class Manzana(_DelCatalogoDeLaObra):
    """Bloque del plano de lotificación de una obra; agrupa lotes."""

    class Meta(_DelCatalogoDeLaObra.Meta):
        verbose_name = "manzana"
        verbose_name_plural = "manzanas"
        constraints = [
            models.UniqueConstraint("obra", Lower("nombre"), name="manzana_unica_por_obra")
        ]


class Etapa(_DelCatalogoDeLaObra):
    """Agrupación de lotes de una obra que se construye y entrega junta; no tiene presupuesto."""

    class Meta(_DelCatalogoDeLaObra.Meta):
        verbose_name = "etapa"
        verbose_name_plural = "etapas"
        constraints = [
            models.UniqueConstraint("obra", Lower("nombre"), name="etapa_unica_por_obra")
        ]


class Lote(models.Model):
    """Un agrupador del nivel de lotificación de un presupuesto, con el nombre que trae de Opus.

    Se hereda por ID como su renglón; si el agrupador ya no está en la versión vigente, o ya no
    está en el nivel de lotificación, es un lote retirado: conserva lo que se le cargó (y su
    ficha) y no admite cargos nuevos. Así los lotes vigentes nunca se anidan.

    `manzana` y `etapa` son su ficha (`presupuesto.ficha_del_lote`): opcionales, de los catálogos
    de la obra, y se cambian libremente, sin historial.
    """

    renglon = models.OneToOneField(Renglon, on_delete=models.PROTECT, related_name="lote")
    manzana = models.ForeignKey(
        Manzana, on_delete=models.PROTECT, null=True, blank=True, related_name="lotes"
    )
    etapa = models.ForeignKey(
        Etapa, on_delete=models.PROTECT, null=True, blank=True, related_name="lotes"
    )
    orientacion = models.CharField(
        "orientación",
        max_length=40,
        blank=True,
        editable=False,
        help_text="Solo en un prototipo horizontal (sin niveles), donde el lote es la vivienda.",
    )
    viviendas_con_excepcion = models.BooleanField(
        "viviendas con excepción",
        default=False,
        editable=False,
        help_text="Sus viviendas se ajustaron en su ficha: cambiar las del prototipo ya no las "
        "replica en él.",
    )
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "lote"
        verbose_name_plural = "lotes"

    def __str__(self) -> str:
        return self.nombre

    @property
    def nombre(self) -> str:
        """El de Opus en la última versión que trajo el agrupador; no se edita."""
        return self.renglon.descripcion


class _Vivienda(models.Model):
    """Una vivienda de un nivel (la etiqueta de ubicación, PB, N1…) con su orientación; no lleva
    número ni nombre. Se captura y se lee con `presupuesto.viviendas`."""

    etiqueta = models.CharField("nivel", max_length=120)
    orientacion = models.CharField("orientación", max_length=40)

    class Meta:
        abstract = True
        ordering = ["pk"]  # en el orden en que se capturaron

    def __str__(self) -> str:
        return f"{self.etiqueta} {self.orientacion}"


class ViviendaDelPrototipo(_Vivienda):
    """Una vivienda de un nivel del prototipo (un presupuesto con lotes): se replica en cada uno
    de sus lotes vigentes."""

    presupuesto = models.ForeignKey(Presupuesto, on_delete=models.PROTECT, related_name="viviendas")

    class Meta(_Vivienda.Meta):
        verbose_name = "vivienda del prototipo"
        verbose_name_plural = "viviendas del prototipo"
        constraints = [
            models.UniqueConstraint(
                "presupuesto",
                "etiqueta",
                Lower("orientacion"),
                name="vivienda_del_prototipo_unica_por_orientacion",
            )
        ]


class ViviendaDelLote(_Vivienda):
    """Una vivienda de un lote vertical: su identidad es lote + nivel + orientación. Se borra
    con su lote (cambiar el nivel de lotificación rehace los lotes)."""

    lote = models.ForeignKey(Lote, on_delete=models.CASCADE, related_name="viviendas")

    class Meta(_Vivienda.Meta):
        verbose_name = "vivienda del lote"
        verbose_name_plural = "viviendas del lote"
        constraints = [
            models.UniqueConstraint(
                "lote", "etiqueta", Lower("orientacion"), name="vivienda_unica_por_orientacion"
            )
        ]


class PartidasDeControl(models.QuerySet):
    def por_su_renglon(self) -> "PartidasDeControl":
        """En el orden del ID de Opus de su renglón; una de varios conceptos, en el de su primer
        concepto. Las que empatan (una que se quedó sin conceptos), por pk."""
        primero = (
            ConceptoDeLaPartida.objects.filter(partida=OuterRef("pk"))
            .order_by("renglon__opus_id")
            .values("renglon__opus_id")[:1]
        )
        return self.order_by(Coalesce("renglon__opus_id", Subquery(primero)), "pk")


class PartidaDeControl(models.Model):
    """Agrupador o concepto del presupuesto al que se requisita y en el que se captura el avance
    (ADR 0018), o varios conceptos de un mismo agrupador juntos (ADR 0020).

    La de un agrupador o un concepto guarda su `renglon`. La de varios conceptos no tiene renglón
    propio: guarda su `agrupador` y sus conceptos (`ConceptoDeLaPartida`); la base exige uno de
    los dos, nunca ambos. Qué renglones ocupa cada una lo dice `vigente.renglones_ocupados`.

    Se hereda por ID como su renglón: los conceptos nuevos que cuelgan de un agrupador son de su
    partida, y si el renglón ya no está en la versión vigente, es una partida retirada. La de
    varios conceptos está en la vigente si alguno de sus conceptos lo está. `modelo`
    es la clave de su posición, la partida con que nació aunque esté retirada (vacío en esa
    partida y en las elegidas a mano en otro lote), que solo cambia si se quita la que llegó con
    su lote (`partidas.quitar`); qué partida manda en la posición lo dice
    `vigente.rama_modelo`. `etiqueta` es su etiqueta de ubicación: la de una réplica es la de la
    que manda en su posición (`presupuesto.partidas.etiquetar`). Sin ella, `etiqueta_o_rotulo`
    da el rótulo único, o nada si quedó fuera de los lotes; dónde está la partida lo dice
    `presupuesto/_ubicacion_de_la_partida.html`. `nombre_corto`, opcional, igual
    (`presupuesto.partidas.nombrar`).

    `presupuesto` es el de su renglón, guardado en la partida: lo que llega al presupuesto, a la
    obra o a la versión vigente de una partida pregunta por él y no por su renglón. Lo ponen la
    elección, las réplicas y la publicación.
    """

    renglon = models.OneToOneField(
        Renglon,
        on_delete=models.PROTECT,
        null=True,
        related_name="partida",
        help_text="El agrupador o el concepto que es la partida; vacío en una de varios conceptos.",
    )
    agrupador = models.ForeignKey(
        Renglon,
        on_delete=models.PROTECT,
        null=True,
        related_name="partidas_de_varios_conceptos",
        editable=False,
        help_text="Solo en una partida de varios conceptos: el agrupador del que son sus "
        "conceptos. Le da su lote, su etiqueta propuesta y el inicio de su nombre (ADR 0020).",
    )
    presupuesto = models.ForeignKey(
        Presupuesto, on_delete=models.PROTECT, related_name="partidas", editable=False
    )
    lote = models.ForeignKey(
        Lote, on_delete=models.PROTECT, null=True, related_name="partidas", editable=False
    )
    modelo = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, related_name="replicas", editable=False
    )
    etiqueta = models.CharField(
        "etiqueta de ubicación",
        max_length=120,
        blank=True,
        editable=False,
        help_text="El nivel del edificio (PB, N1…) o el área de urbanización; vacía, todo el "
        "edificio. Agrupa y reporta; en un prototipo, además, sus niveles definen qué viviendas "
        "cuentan (ADR 0011).",
    )
    nombre_corto = models.CharField(
        max_length=120,
        blank=True,
        editable=False,
        help_text="El que le pone control de obra («Fierro», «Escaleras»); vacío, el de Opus. "
        "Solo nombra (ADR 0018).",
    )
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creada_en = models.DateTimeField(auto_now_add=True)

    objects = PartidasDeControl.as_manager()

    class Meta:
        verbose_name = "partida de control"
        verbose_name_plural = "partidas de control"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(renglon__isnull=False, agrupador__isnull=True)
                | models.Q(renglon__isnull=True, agrupador__isnull=False),
                name="partida_de_un_renglon_o_de_varios_conceptos",
            )
        ]

    def __str__(self) -> str:
        return self.en(self.lote)

    def en(self, lote: "Lote | None") -> str:
        """«Partida · lote» con el lote de un cargo, que puede no ser el de hoy de la partida."""
        return self.nombre if lote is None else f"{self.nombre} · {lote.nombre}"

    @property
    def etiqueta_o_rotulo(self) -> str:
        """Su etiqueta de ubicación o, sin ella, el rótulo único (`agrupar.sin_etiqueta`):
        «Todo el edificio» con lote, «Sin área» en un presupuesto sin lotes. Si quedó fuera de
        los lotes (`fuera_de_los_lotes`), sin etiqueta no lleva rótulo, como su celda en el
        Excel de Por partida: «Sin área» es de urbanización, y su ubicación ya dice «Fuera de los
        lotes» (`presupuesto/_ubicacion_de_la_partida.html`).

        Pregunta por su presupuesto solo si no tiene etiqueta ni lote: donde todas van sin lote
        (urbanización), la consulta que las lee lo trae (`vigente.para_nombrar`)."""
        if self.etiqueta:
            return self.etiqueta
        if self.lote_id is not None:
            return sin_etiqueta(True)
        return "" if self.fuera_de_los_lotes else sin_etiqueta(False)

    @property
    def fuera_de_los_lotes(self) -> bool:
        """Si una versión la dejó vigente y sin lote, arriba del nivel de lotificación: sin lote en
        un presupuesto que sí los tiene. La de un presupuesto sin lotes tampoco trae lote, y no
        lo está."""
        return self.lote_id is None and self.presupuesto.nivel_de_lotificacion is not None

    @property
    def es_de_varios_conceptos(self) -> bool:
        """Si junta varios conceptos de un agrupador (ADR 0020): no tiene renglón propio. La
        única copia de la regla; desde fuera, sin leer su renglón ni su agrupador."""
        return self.renglon_id is None

    @property
    def renglon_o_agrupador_id(self) -> int:
        """El renglón (su id) del que toma su lugar en el árbol: el suyo o, en una de varios
        conceptos, su agrupador. De él toma su lote (`Arbol.lote_de`) y su ruta en el lote
        (`vigente.rutas_en_el_lote`)."""
        return self.agrupador_id if self.es_de_varios_conceptos else self.renglon_id

    @property
    def nombre(self) -> str:
        """Su nombre corto o, sin él, el de Opus en la última versión que trajo su renglón. Un
        agrupador, el nombre corto o el de Opus con su clave; un concepto, «agrupador › nombre
        corto o concepto», sin su clave (ADR 0018); una de varios conceptos, «agrupador › nombre
        corto» (ADR 0020). La regla es `nombre_de_la_partida`. Para no hacer una consulta por
        partida, la consulta trae `renglon__padre` y `agrupador` (`vigente.para_nombrar`)."""
        return con_su_agrupador(*self.partes_del_nombre)

    @property
    def partes_del_nombre(self) -> tuple[str, str]:
        """`nombre` en sus dos partes, (agrupador, lo propio), con la misma regla
        (`partes_del_nombre`): el agrupador vacío si el nombre no lleva «›»."""
        if self.es_de_varios_conceptos:
            return _en_dos(self.agrupador.descripcion, self.nombre_corto)
        renglon = self.renglon
        de_un_concepto = renglon.tipo == TipoDeRenglon.CONCEPTO and renglon.padre_id is not None
        agrupador = renglon.padre.descripcion if de_un_concepto else None
        return partes_del_nombre(self.nombre_corto, renglon, agrupador)

    @property
    def nombre_abreviado(self) -> "nombre_abreviado.NombreAbreviado":
        """Su nombre como lo pinta la hoja de avance: el agrupador como subtítulo y lo propio en
        tipo oración si es texto de Opus en mayúsculas (`presupuesto.nombre_abreviado`), con el
        nombre completo a la mano. Con lo mismo que `nombre` (`vigente.para_nombrar`)."""
        return nombre_abreviado.de(self)

    @property
    def por_que_retirada(self) -> str:
        """Qué ya no está en la versión vigente, si es una partida retirada, según su clase. La de
        varios conceptos pudo perderlos porque se retiraron o porque una versión se los desligó al
        moverlos a otro agrupador; el suyo puede seguir. Basta lo que trae `vigente.para_nombrar`.
        """
        if self.es_de_varios_conceptos:
            return "ya no le queda ninguno de sus conceptos"
        if self.renglon.tipo == TipoDeRenglon.CONCEPTO:
            return "su concepto ya no está"
        return "su agrupador ya no está"


class ConceptoDeLaPartida(models.Model):
    """Un concepto de una partida de varios conceptos (ADR 0020): un concepto está a lo más en
    una. Que no sea a la vez partida propia lo cuida la elección, como el choque entre partidas.

    Un concepto que una versión retira sigue ligado: no cuenta mientras no esté en la vigente.
    Uno que una versión mueve a otro agrupador, o que deja de ser concepto, se desliga al
    publicar (`partidas.al_publicar`)."""

    partida = models.ForeignKey(
        PartidaDeControl, on_delete=models.CASCADE, related_name="conceptos"
    )
    renglon = models.OneToOneField(Renglon, on_delete=models.PROTECT, related_name="en_la_partida")

    class Meta:
        verbose_name = "concepto de la partida"
        verbose_name_plural = "conceptos de la partida"

    def __str__(self) -> str:
        return f"{self.renglon} en {self.partida}"


class TipoRecurso(models.IntegerChoices):
    """El `TipoRecurso` de Opus de un insumo (`Insumo.tipo`). Qué insumo se compra con
    requisición, y por eso se almacena, lo responden `se_compra` y `que_se_compran`; en
    qué renglón del costo cae lo deciden las apps que lo leen."""

    MATERIAL = 1, "Material"
    MANO_DE_OBRA = formato_opus.TIPO_MANO_DE_OBRA, "Mano de obra"
    HERRAMIENTA = 3, "Herramienta"
    EQUIPO = 4, "Equipo"
    EQUIPO_CON_COSTO_HORARIO = 5, "Equipo con costo horario"
    AUXILIAR = 6, "Auxiliar"
    CONCEPTO = 7, "Concepto"
    TRABAJOS = 8, "Trabajos a precio alzado"
    FLETE = 10, "Flete"


class Insumo(models.Model):
    """Insumo de la obra: el mismo en todos sus presupuestos si tiene la misma clave."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="insumos")
    clave = models.CharField(max_length=100)
    descripcion = models.TextField()
    unidad = models.CharField("unidad de Opus", max_length=40)
    tipo = models.SmallIntegerField(help_text="TipoRecurso de Opus (1 material, 2 mano de obra…).")
    naturaleza = models.CharField(max_length=100)
    costo = _cantidad(help_text="Costo unitario de Opus en la última versión que lo trajo.")

    class Meta:
        ordering = ["obra", "clave"]
        verbose_name = "insumo"
        verbose_name_plural = "insumos"
        constraints = [
            models.UniqueConstraint(fields=["obra", "clave"], name="insumo_unico_por_clave")
        ]

    def __str__(self) -> str:
        return f"{self.clave} {self.descripcion}"

    @property
    def es_porcentaje(self) -> bool:
        """`(%)mo`: aporta importe, no cantidad (bolsa de la obra)."""
        return formato_opus.es_porcentaje(self.unidad)


# Qué insumo se compra con requisición, y por eso se almacena: material,
# herramienta, equipo (sin y con costo horario) y fletes, si no van en porcentaje. La mano de obra
# y los trabajos a precio alzado van por destajos y subcontratos; los insumos en `(%)mo` son de la
# bolsa de la obra. La pregunta y el filtro van juntos para que no se separen.
_TIPOS_QUE_SE_COMPRAN = frozenset(
    {
        TipoRecurso.MATERIAL,
        TipoRecurso.HERRAMIENTA,
        TipoRecurso.EQUIPO,
        TipoRecurso.EQUIPO_CON_COSTO_HORARIO,
        TipoRecurso.FLETE,
    }
)


def se_compra(insumo: Insumo) -> bool:
    """Si el insumo se compra con requisición, y por eso se almacena."""
    return se_compraria(insumo.tipo, insumo.unidad)


def se_compraria(tipo: str, unidad: str) -> bool:
    """`se_compra` de un insumo con ese tipo y esa unidad, aunque la obra aún no lo tenga."""
    return tipo in _TIPOS_QUE_SE_COMPRAN and not formato_opus.es_porcentaje(unidad)


def que_se_compran(insumos: models.QuerySet[Insumo]) -> models.QuerySet[Insumo]:
    """De esos insumos, los que se compran (`se_compra`), en la consulta: para cortar una
    búsqueda después de quitar los que no."""
    return insumos.filter(tipo__in=_TIPOS_QUE_SE_COMPRAN).exclude(unidad__contains="%")


class ExplosionPorUnidad(models.Model):
    """Insumos hoja de una unidad de un concepto de Opus, en una versión."""

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="+")
    recurso_id = models.BigIntegerField("RecursoId del concepto")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["version", "recurso_id"], name="explosion_unica_por_concepto"
            )
        ]

    def __str__(self) -> str:
        return f"Explosión del recurso {self.recurso_id} en {self.version_id}"


class InsumoPorUnidad(models.Model):
    explosion = models.ForeignKey(
        ExplosionPorUnidad, on_delete=models.CASCADE, related_name="insumos"
    )
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    cantidad = _por_unidad(null=True, help_text="Vacía en los insumos en porcentaje.")
    importe = _por_unidad()

    def __str__(self) -> str:
        return f"{self.insumo_id}: {self.cantidad}"


class SalarioDeVersion(models.Model):
    """El salario base y el factor de salario real (FSR) de una categoría de mano de obra en una
    versión, como los trajo Opus. Es por versión y no del `Insumo`, que es de la obra: dos
    presupuestos, o dos versiones, pueden pagar distinto la misma categoría. Las versiones
    publicadas antes de que el importador los leyera no los traen."""

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="salarios")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    salario_base = _cantidad(help_text="Lo que se paga por jornada (SalarioBase de Opus).")
    fsr = _cantidad(
        verbose_name="FSR", help_text="Factor de salario real (FactorDeSalarioReal de Opus)."
    )

    class Meta:
        verbose_name = "salario de una versión"
        verbose_name_plural = "salarios de una versión"
        constraints = [
            models.UniqueConstraint(
                fields=["version", "insumo"], name="salario_unico_por_version_e_insumo"
            )
        ]

    def __str__(self) -> str:
        return f"{self.insumo_id}: {self.salario_base} × {self.fsr} en {self.version_id}"


class RenglonDeVersion(models.Model):
    """Un renglón tal como vino en una versión. `orden` es el preorden del árbol y `fin`, el
    `orden` de su último descendiente: lo que cuelga de un renglón es `(orden, fin]`."""

    version = models.ForeignKey(Version, on_delete=models.CASCADE, related_name="renglones")
    renglon = models.ForeignKey(Renglon, on_delete=models.PROTECT, related_name="filas")
    padre = models.ForeignKey(
        Renglon, on_delete=models.PROTECT, null=True, related_name="+", db_index=False
    )
    orden = models.PositiveIntegerField()
    fin = models.PositiveIntegerField()
    indice = models.IntegerField("Indice de Opus")
    nivel = models.SmallIntegerField()
    tipo = models.CharField(max_length=10, choices=TipoDeRenglon.choices)
    clave = models.CharField(max_length=100, blank=True)
    descripcion = models.TextField(blank=True)
    unidad = models.CharField(max_length=40, blank=True)
    explosion = models.ForeignKey(
        ExplosionPorUnidad, on_delete=models.CASCADE, null=True, related_name="+"
    )
    cantidad = _cantidad()
    precio_unitario = _cantidad()
    total = _cantidad()
    nuevo = models.BooleanField(help_text="No venía en la versión anterior.")

    class Meta:
        verbose_name = "renglón de una versión"
        verbose_name_plural = "renglones de una versión"
        constraints = [
            models.UniqueConstraint(fields=["version", "renglon"], name="renglon_unico_en_version"),
            models.UniqueConstraint(fields=["version", "orden"], name="orden_unico_en_version"),
        ]

    def __str__(self) -> str:
        return f"{self.renglon} (v{self.version_id})"
