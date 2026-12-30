"""Modelos del almacén: cada obra tiene uno y un almacén surte a una o varias obras (ADR 0039).

- `Almacen` y `ObraDelAlmacen` (la liga: qué almacén surte a cada obra): con
  `almacen.almacenes`.
- `Existencia`: una clave de insumo en un almacén. Es identidad y candado; las cifras están en
  los movimientos.
- `Movimiento`: el libro de movimientos. Se escribe y se lee con `almacen.libro`.
- `Ajuste` (ajuste de inventario), `Conteo` y `RenglonDeConteo` (conteo físico): se solicitan,
  capturan y resuelven con `almacen.ajustes` y `almacen.conteos`.
- `ObraEnInventarioInicial` y `ParteDelInventarioInicial`: qué obras entraron en un inventario
  inicial y qué le tocó a cada una de sus diferencias; con `almacen.reparto`.
- `NombreDeUnidad` (el catálogo de unidades), `UnidadDeCompra` y su historial
  `CambioDeUnidadDeCompra`: en qué se requisita, cotiza, pide, recibe y cuenta un insumo, con su
  factor a la unidad de Opus; la comparten las obras cuyo insumo tiene su clave y su unidad de
  Opus (ADR 0019). Viven aquí, abajo de `compras`, porque el almacén también cuenta en ellas; se
  dan de alta y cambian con `almacen.unidades`. Venían de `compras` (mismas filas; ver la
  migración 0003) y eran de un insumo hasta la 0013. `UnidadPorOmision`: la última con que se
  capturó cada insumo en cada tipo de documento (`TipoDeDocumento`).
- `Traspaso` y `RenglonDeTraspaso`: envío de material a otro almacén; se escriben con
  `almacen.traspasos`.
- `Salida` y `DevolucionAlAlmacen`: material que sale a una partida de control y lo que regresa
  del frente; se escriben con `almacen.salidas`.
"""

from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MinValueValidator
from django.db import models

from almacen.cifras import equivale
from cuentas.fechas import fecha
from obras.models import Obra
from presupuesto.models import Insumo, Lote, PartidaDeControl


class Sentido(models.TextChoices):
    ENTRADA = "entrada", "Entrada"
    SALIDA = "salida", "Salida"


class Almacen(models.Model):
    """Un inventario físico, que surte a una o varias obras (`ObraDelAlmacen`). Nace con su obra y
    con su nombre (`almacen.almacenes.dar_a`).

    El nombre es único entre dos restricciones: la que no lo deja vacío y un índice único
    **parcial** a propósito, en lugar de `unique=True`. En PostgreSQL, un UPDATE que cambia una
    columna con un índice único que una llave foránea podría usar toma la fila con `FOR UPDATE`,
    que choca con el `FOR KEY SHARE` de quien da de alta algo con llave al almacén; los índices
    parciales no cuentan, y renombrarlo se queda en `FOR NO KEY UPDATE` (ADR 0010, enmienda del
    2026-12-29)."""

    nombre = models.CharField(max_length=140, help_text="Cabe el de una obra más « (2)».")

    class Meta:
        ordering = ["nombre"]
        verbose_name = "almacén"
        verbose_name_plural = "almacenes"
        constraints = [
            models.CheckConstraint(condition=~models.Q(nombre=""), name="almacen_con_nombre"),
            models.UniqueConstraint(
                fields=["nombre"], condition=~models.Q(nombre=""), name="un_almacen_por_nombre"
            ),
        ]

    def __str__(self) -> str:
        return self.nombre


class ObraDelAlmacen(models.Model):
    """La liga de una obra con el almacén que la surte: exactamente uno por obra. Vive aquí porque
    `obras` no conoce el almacén. Toda operación que depende de ella la toma compartida
    (`almacen.almacenes.fijar`)."""

    obra = models.OneToOneField(Obra, on_delete=models.PROTECT, related_name="en_su_almacen")
    almacen = models.ForeignKey(Almacen, on_delete=models.PROTECT, related_name="surte")

    class Meta:
        ordering = ["almacen", "obra"]
        verbose_name = "obra del almacén"
        verbose_name_plural = "obras del almacén"

    def __str__(self) -> str:
        return f"{self.almacen} surte a {self.obra}"


class Existencia(models.Model):
    """Una clave de insumo en un almacén: de qué es cada movimiento y qué fila se bloquea para
    moverla (`almacen.libro.unidad_de_trabajo`). **No guarda cifras**: el saldo, el valor y el costo
    promedio están en su último movimiento. Una sin movimientos no significa nada: alguien tomó su
    candado y no movió nada. La clave va como viene de Opus y se compara exacta."""

    # El índice de la llave lo cubre el único.
    almacen = models.ForeignKey(
        Almacen, on_delete=models.PROTECT, related_name="existencias", db_index=False
    )
    clave = models.CharField("clave del insumo", max_length=100)

    class Meta:
        ordering = ["almacen", "clave"]
        verbose_name = "existencia"
        verbose_name_plural = "existencias"
        constraints = [
            models.UniqueConstraint(
                fields=["almacen", "clave"], name="una_existencia_por_almacen_y_clave"
            )
        ]

    def __str__(self) -> str:
        return f"{self.clave} en {self.almacen}"


class Movimiento(models.Model):
    """Una entrada o salida de un insumo en el almacén que surte a su obra, en unidad de Opus y
    valuada por unidad de Opus sin IVA. `insumo` es la ficha con que se registró (la clave en una
    obra) y `existencia`, lo que mueve: esa clave en ese almacén. `origen` es el registro que la
    causó (una recepción, una salida, un traspaso…): el almacén no sabe de qué app viene. `obra`
    dice de qué obra es; el de un traspaso, un ajuste o un conteo es del almacén y no lleva.
    `partida` y `lote` son su imputación, fijada el día del registro (vacía: sin partida). No se
    edita ni se borra."""

    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    # El índice de la llave lo cubre `movimiento_por_existencia`.
    existencia = models.ForeignKey(
        Existencia, on_delete=models.PROTECT, related_name="movimientos", db_index=False
    )
    obra = models.ForeignKey(
        Obra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="De qué obra es; vacía: del almacén (traspaso, ajuste o conteo).",
    )
    sentido = models.CharField(max_length=10, choices=Sentido.choices)
    cantidad = models.DecimalField(
        max_digits=24, decimal_places=10, help_text="En unidad de Opus; siempre positiva."
    )
    costo_unitario = models.DecimalField(
        max_digits=28, decimal_places=10, help_text="Por unidad de Opus, sin IVA."
    )
    partida = models.ForeignKey(
        PartidaDeControl,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Imputación: la salida se carga a la partida de control y a su lote; una "
        "entrada con partida (devolución al almacén) le resta. Vacía: a la obra, sin partida.",
    )
    lote = models.ForeignKey(
        Lote,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Imputación: el lote al que se carga con la partida, el de su origen al "
        "registrarlo (no cambia si una versión mueve la partida a otro lote). Vacío sin "
        "partida o en urbanización.",
    )
    origen_tipo = models.ForeignKey(ContentType, on_delete=models.PROTECT, related_name="+")
    origen_id = models.PositiveBigIntegerField()
    origen = GenericForeignKey("origen_tipo", "origen_id")
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrado_en = models.DateTimeField(auto_now_add=True)
    # Cómo queda la existencia tras el movimiento (los escribe `almacen.libro`, en orden de pk con
    # ella bloqueada): la salida y el costo promedio parten del último y no recorren la historia.
    saldo = models.DecimalField(
        max_digits=24, decimal_places=10, help_text="Existencia tras el movimiento."
    )
    valor = models.DecimalField(
        max_digits=40, decimal_places=20, help_text="Valor de la existencia tras el movimiento."
    )
    promedio = models.DecimalField(
        max_digits=28, decimal_places=10, help_text="Costo promedio tras el movimiento."
    )

    class Meta:
        ordering = ["registrado_en", "pk"]
        verbose_name = "movimiento de almacén"
        verbose_name_plural = "movimientos de almacén"
        indexes = [
            models.Index(fields=["origen_tipo", "origen_id"]),
            models.Index(fields=["existencia", "id"], name="movimiento_por_existencia"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="movimiento_con_cantidad_positiva"
            ),
            models.CheckConstraint(
                condition=models.Q(costo_unitario__gte=0), name="movimiento_sin_costo_negativo"
            ),
            models.CheckConstraint(
                condition=models.Q(partida__isnull=True) | models.Q(obra__isnull=False),
                name="movimiento_con_partida_es_de_una_obra",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_sentido_display()} de {self.cantidad.normalize():f} {self.insumo.unidad}"


class NombreDeUnidad(models.Model):
    """Un nombre del catálogo de unidades (PZA, SACO, TON…), único para toda la app sin importar
    mayúsculas, acentos, espacios ni puntos (`normalizado`, de `almacen.unidades.normalizado`).
    El catálogo que se busca y se muestra suma las unidades de Opus de los insumos, que no se
    copian aquí hasta que se usan como unidad de compra (y entonces llegan ya revisadas). Solo
    nombra: no guarda equivalencias. Uno agregado a mano en su página guarda quién, cuándo y
    desde qué obra; el que llega con su unidad de compra no (lo dice la unidad)."""

    nombre = models.CharField(max_length=40)
    normalizado = models.CharField(max_length=40, unique=True)
    revisado = models.BooleanField(default=False, help_text="Ya lo revisó el administrador.")
    agregado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Quien lo agregó a mano.",
    )
    agregado_desde = models.ForeignKey(
        Obra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="La obra desde la que se agregó a mano.",
    )
    agregado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["normalizado"]
        verbose_name = "nombre del catálogo de unidades"
        verbose_name_plural = "catálogo de unidades"

    def __str__(self) -> str:
        return self.nombre


class UnidadDeCompra(models.Model):
    """«1 SACO = 0.05 TON»: un nombre del catálogo con su factor a la unidad de Opus de una clave
    de insumo. Aplica a todo insumo, de cualquier obra, con esa clave y esa unidad de Opus
    normalizada (`almacen.unidades.aplica`; ADR 0019)."""

    del_catalogo = models.ForeignKey(
        NombreDeUnidad, on_delete=models.PROTECT, related_name="unidades_de_compra"
    )
    clave = models.CharField("clave del insumo", max_length=100)
    unidad_de_opus = models.CharField(
        max_length=40, help_text="Como la escribe el insumo con que se dio de alta."
    )
    unidad_de_opus_normalizada = models.CharField(max_length=40)
    factor = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        validators=[MinValueValidator(Decimal("0.0000000001"))],
        help_text="Cuántas unidades de Opus son una de esta unidad.",
    )
    obra = models.ForeignKey(
        Obra, on_delete=models.PROTECT, related_name="+", help_text="Desde la que se dio de alta."
    )
    dada_de_alta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    revisada = models.BooleanField(default=False, help_text="Ya la revisó el administrador.")

    class Meta:
        ordering = ["clave", "unidad_de_opus_normalizada", "del_catalogo__normalizado"]
        verbose_name = "unidad de compra"
        verbose_name_plural = "unidades de compra"
        constraints = [
            models.UniqueConstraint(
                fields=["clave", "unidad_de_opus_normalizada", "del_catalogo"],
                name="unidad_de_compra_unica_por_clave",
            )
        ]

    def __str__(self) -> str:
        return equivale(self.nombre, self.factor, self.unidad_de_opus)

    @property
    def nombre(self) -> str:
        return self.del_catalogo.nombre


class CambioDeUnidadDeCompra(models.Model):
    """Historial de una unidad de compra: quién la dio de alta, propuso corregir su factor,
    autorizó o rechazó la corrección o la corrigió directo, y desde qué obra."""

    unidad = models.ForeignKey(UnidadDeCompra, on_delete=models.CASCADE, related_name="cambios")
    factor = models.DecimalField(max_digits=24, decimal_places=10)
    descripcion = models.TextField()
    quien = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    obra = models.ForeignKey(
        Obra, on_delete=models.PROTECT, related_name="+", help_text="Desde la que se hizo."
    )
    cuando = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cuando", "-pk"]
        verbose_name = "cambio de unidad de compra"
        verbose_name_plural = "cambios de unidades de compra"

    def __str__(self) -> str:
        return self.descripcion


class EstadoDeCorreccion(models.TextChoices):
    PENDIENTE = "pendiente", "Pendiente"
    AUTORIZADA = "autorizada", "Autorizada"
    RECHAZADA = "rechazada", "Rechazada"
    REEMPLAZADA = "reemplazada", "Reemplazada"


class CorreccionDeFactor(models.Model):
    """Una propuesta de otro factor para una unidad de compra, con su motivo, que el
    administrador autoriza o rechaza (`almacen.unidades.proponer`). Mientras está pendiente vale
    el factor actual. A lo más hay una pendiente por unidad: la nueva reemplaza a la anterior."""

    unidad = models.ForeignKey(
        UnidadDeCompra, on_delete=models.CASCADE, related_name="correcciones"
    )
    factor = models.DecimalField(
        "factor propuesto",
        max_digits=24,
        decimal_places=10,
        validators=[MinValueValidator(Decimal("0.0000000001"))],
    )
    motivo = models.TextField()
    propuesta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    obra = models.ForeignKey(
        Obra, on_delete=models.PROTECT, related_name="+", help_text="Desde la que se propuso."
    )
    propuesta_en = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(
        max_length=12, choices=EstadoDeCorreccion.choices, default=EstadoDeCorreccion.PENDIENTE
    )
    resuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Quien la autorizó o la rechazó, o quien propuso la que la reemplazó.",
    )
    resuelta_en = models.DateTimeField(null=True, blank=True)
    motivo_de_rechazo = models.TextField(blank=True)

    class Meta:
        ordering = ["-propuesta_en", "-pk"]
        verbose_name = "corrección de factor"
        verbose_name_plural = "correcciones de factor"
        constraints = [
            models.UniqueConstraint(
                fields=["unidad"],
                condition=models.Q(estado="pendiente"),
                name="una_correccion_pendiente_por_unidad",
            )
        ]

    def __str__(self) -> str:
        return f"Corrección de 1 {self.unidad.nombre} a {self.factor.normalize():f}"


class TipoDeDocumento(models.TextChoices):
    """Las capturas que anotan su unidad por omisión. El inventario inicial cuenta como conteo."""

    REQUISICION = "requisicion", "requisición"
    COMPRA_PREVIA = "compra_previa", "compra previa"
    RECEPCION = "recepcion", "recepción"
    DEVOLUCION_A_PROVEEDOR = "devolucion_a_proveedor", "devolución a proveedor"
    SALIDA = "salida", "salida"
    DEVOLUCION_AL_ALMACEN = "devolucion_al_almacen", "devolución al almacén"
    ENVIO_DE_TRASPASO = "envio_de_traspaso", "envío de traspaso"
    RECEPCION_DE_TRASPASO = "recepcion_de_traspaso", "recepción de traspaso"
    AJUSTE = "ajuste", "ajuste"
    CONTEO = "conteo", "conteo"


class UnidadPorOmision(models.Model):
    """La última unidad con que se capturó un insumo de una obra en un tipo de documento (vacía:
    la de Opus): la siguiente captura de ese tipo arranca en ella. Se anota y se lee con
    `almacen.unidades` (`anotar`, `por_omision`)."""

    insumo = models.ForeignKey(Insumo, on_delete=models.CASCADE, related_name="+")
    tipo = models.CharField(max_length=30, choices=TipoDeDocumento.choices)
    unidad = models.ForeignKey(
        UnidadDeCompra,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: la de Opus.",
    )
    anotada_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "unidad por omisión"
        verbose_name_plural = "unidades por omisión"
        constraints = [
            models.UniqueConstraint(
                fields=["insumo", "tipo"], name="una_unidad_por_omision_por_insumo_y_tipo"
            )
        ]

    def __str__(self) -> str:
        return f"{self.insumo} · {self.get_tipo_display()}"


class Traspaso(models.Model):
    """Envío de material de un almacén a otro: los que surten a las obras `origen` (desde la que se
    envió) y `destino`, que con un traspaso ya no cambian de almacén. Sin
    `recibido_en` está en tránsito: ya salió del origen y aún no entra al destino. Se escribe
    con `almacen.traspasos`."""

    origen = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    destino = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    nota = models.TextField(blank=True)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    enviado_en = models.DateTimeField(auto_now_add=True)
    nota_de_recepcion = models.TextField(blank=True)
    recibido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recibido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-enviado_en", "-pk"]
        verbose_name = "traspaso"
        verbose_name_plural = "traspasos"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(origen=models.F("destino")), name="traspaso_entre_dos_obras"
            )
        ]

    def __str__(self) -> str:
        return f"Traspaso {self.pk}"

    @property
    def almacen_de_origen(self) -> Almacen:
        return self.origen.en_su_almacen.almacen

    @property
    def almacen_de_destino(self) -> Almacen:
        return self.destino.en_su_almacen.almacen

    @property
    def en_transito(self) -> bool:
        return self.recibido_en is None


class RenglonDeTraspaso(models.Model):
    """Un insumo del traspaso. Se envía y se recibe en la misma unidad (`unidad` y `factor`
    capturados al enviar; vacía = unidad de Opus). `insumo` es el de una obra
    del almacén de origen e `insumo_destino`, el de la misma clave en una del de destino (si ninguna
    lo tenía, el envío lo da de alta). `salida` y `entrada` son sus movimientos en el libro."""

    traspaso = models.ForeignKey(Traspaso, on_delete=models.CASCADE, related_name="renglones")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    insumo_destino = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    unidad = models.CharField(
        "unidad de compra", max_length=40, blank=True, help_text="Vacía: unidad de Opus."
    )
    factor = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(1))
    enviada = models.DecimalField(
        max_digits=24, decimal_places=10, help_text="En la unidad del renglón."
    )
    recibida = models.DecimalField(
        max_digits=24,
        decimal_places=10,
        null=True,
        blank=True,
        help_text="En la unidad del renglón; vacía mientras está en tránsito.",
    )
    salida = models.OneToOneField(Movimiento, on_delete=models.PROTECT, related_name="+")
    entrada = models.OneToOneField(
        Movimiento, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["traspaso", "pk"]
        verbose_name = "renglón de traspaso"
        verbose_name_plural = "renglones de traspaso"
        constraints = [
            models.UniqueConstraint(fields=["traspaso", "insumo"], name="insumo_unico_por_traspaso")
        ]

    def __str__(self) -> str:
        return f"{self.insumo} en el {self.traspaso}"

    @property
    def su_unidad(self):
        """La unidad del renglón (`almacen.unidades.Unidad`): vacía es la de Opus."""
        from almacen.unidades import Unidad

        return Unidad(self.unidad, self.factor)

    @property
    def nombre_de_unidad(self) -> str:
        return self.su_unidad.nombre_en(self.insumo)

    @property
    def faltante(self) -> Decimal | None:
        """Lo enviado que no llegó, en la unidad del renglón; None mientras está en tránsito."""
        return None if self.recibida is None else self.enviada - self.recibida


class MotivoDeAjuste(models.TextChoices):
    MERMA = "merma", "Merma"
    ROBO = "robo", "Robo"
    ERROR_DE_CAPTURA = "error_de_captura", "Error de captura"
    CONTEO_FISICO = "conteo_fisico", "Conteo físico"


class EstadoDeAjuste(models.TextChoices):
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    AUTORIZADO = "autorizado", "Autorizado"
    RECHAZADO = "rechazado", "Rechazado"
    # Solo los del inventario inicial que se cerraban sin autorización, antes de que se autorizara.
    APLICADO = "aplicado", "Aplicado sin autorización"


class EstadoDeConteo(models.TextChoices):
    CAPTURANDO = "capturando", "Capturando"
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    AUTORIZADO = "autorizado", "Autorizado"
    RECHAZADO = "rechazado", "Rechazado"
    # Sin diferencias; también el inventario inicial que se cerraba sin autorización antes.
    CERRADO = "cerrado", "Cerrado sin autorización"


CONTEOS_ABIERTOS = (EstadoDeConteo.CAPTURANDO, EstadoDeConteo.POR_AUTORIZAR)
# El inventario inicial que ya fijó las existencias de su obra: autorizado, o cerrado (sin
# diferencias, o de antes de que se autorizara).
INVENTARIO_INICIAL_HECHO = (EstadoDeConteo.CERRADO, EstadoDeConteo.AUTORIZADO)


def _cantidad(**opciones):
    return models.DecimalField(max_digits=24, decimal_places=10, **opciones)


class Salida(models.Model):
    """Material que sale del almacén a la obra, cargado a una partida de control y al lote que
    tenía al registrarla, y con quién lo recibe: un usuario, un contratista o un nombre. Se
    registra con `almacen.salidas`; su movimiento en el libro la tiene como origen. No se edita
    ni se borra."""

    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(
        Lote,
        on_delete=models.PROTECT,
        null=True,
        editable=False,
        related_name="+",
        help_text="El de la partida al registrarla; vacío sin lotes. No cambia si una versión "
        "nueva mueve la partida a otro lote.",
    )
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: se capturó en la unidad de Opus.",
    )
    unidad = models.CharField(max_length=40, help_text="Nombre de la unidad al capturarla.")
    factor = _cantidad(help_text="Unidades de Opus por unidad, al capturarla.")
    cantidad = _cantidad(help_text="En `unidad`.")
    cantidad_en_opus = _cantidad()
    recibe_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recibe_contratista = models.ForeignKey(
        "cuentas.Contratista", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    recibe_nombre = models.CharField(max_length=120, blank=True)
    fuera_de_explosion = models.BooleanField(
        default=False,
        help_text="El insumo no está en la explosión de la partida o lo cargado ya la rebasa.",
    )
    nota = models.TextField(blank=True)
    registrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrada_en", "-pk"]
        verbose_name = "salida"
        verbose_name_plural = "salidas"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="salida_con_cantidad_positiva"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(recibe_usuario__isnull=False, recibe_contratista__isnull=True)
                    & models.Q(recibe_nombre="")
                )
                | (
                    models.Q(recibe_usuario__isnull=True, recibe_contratista__isnull=False)
                    & models.Q(recibe_nombre="")
                )
                | (
                    models.Q(recibe_usuario__isnull=True, recibe_contratista__isnull=True)
                    & ~models.Q(recibe_nombre="")
                ),
                name="salida_con_quien_recibe",
            ),
        ]

    def __str__(self) -> str:
        return f"salida de {self.cantidad.normalize():f} {self.unidad} de {self.insumo.descripcion}"

    @property
    def cargado_a(self) -> str:
        """La partida y el lote de la salida (el suyo, no el de hoy de la partida)."""
        return self.partida.en(self.lote)

    @property
    def recibe(self):
        """El usuario, el contratista o el nombre de quien recibió."""
        return self.recibe_usuario or self.recibe_contratista or self.recibe_nombre


class FotoDeSalida(models.Model):
    """Una de las fotos (hasta cinco) de una salida, en el bucket: se guarda la clave, no la
    imagen. Las fotos de un envío a varios conceptos quedan en cada salida del envío: una fila por
    salida con la misma `clave`."""

    salida = models.ForeignKey(Salida, on_delete=models.PROTECT, related_name="fotos")
    clave = models.CharField(max_length=300)

    class Meta:
        verbose_name = "foto de salida"
        verbose_name_plural = "fotos de salida"
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["salida", "clave"], name="foto_de_salida_unica")
        ]

    def __str__(self) -> str:
        return self.clave


class DevolucionAlAlmacen(models.Model):
    """Lo que regresa del frente de una salida, en la unidad de la salida: vuelve a la
    existencia y resta de la partida de control (y el lote) de la salida, a su mismo costo."""

    salida = models.ForeignKey(Salida, on_delete=models.PROTECT, related_name="devoluciones")
    cantidad = _cantidad(help_text="En la unidad de la salida.")
    cantidad_en_opus = _cantidad()
    nota = models.TextField(blank=True)
    registrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["registrada_en", "pk"]
        verbose_name = "devolución al almacén"
        verbose_name_plural = "devoluciones al almacén"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="devolucion_al_almacen_positiva"
            ),
        ]

    def __str__(self) -> str:
        return f"devolución de {self.cantidad.normalize():f} {self.salida.unidad}"


class Conteo(models.Model):
    """Conteo físico de un almacén, de algunos o de todos los insumos. Al enviarlo,
    cada diferencia contra la existencia que se alcanza a ver en pantalla se vuelve un ajuste de
    inventario (`ajustes`) y el conteo se autoriza completo; sin diferencias, se cierra solo. Hay a
    lo más uno abierto por almacén. Se maneja con `almacen.conteos`. El `inicial` (inventario
    inicial) se envía y se autoriza igual; cada obra entra en uno (`ObraEnInventarioInicial`)."""

    almacen = models.ForeignKey(Almacen, on_delete=models.PROTECT, related_name="+")
    obra = models.ForeignKey(
        Obra,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="Desde la que se abrió: sus insumos nombran lo que se cuenta y dan su costo.",
    )
    inicial = models.BooleanField(
        default=False,
        help_text="Inventario inicial: fija las existencias del almacén al autorizarse.",
    )
    estado = models.CharField(
        max_length=20, choices=EstadoDeConteo.choices, default=EstadoDeConteo.CAPTURANDO
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Quien lo envió a autorizar (o lo cerró): uno de sus autores.",
    )
    enviado_en = models.DateTimeField(null=True, blank=True)
    intervinieron = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="+",
        blank=True,
        help_text="Quienes lo contaron: agregaron, quitaron, contaron o vaciaron un renglón; "
        "cambiar solo la unidad no es contarlo. Con quien lo abrió y quien lo envió, sus autores, "
        "que no lo autorizan salvo dirección.",
    )
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(
        null=True, blank=True, help_text="Cuándo se autorizó, rechazó o cerró."
    )
    motivo_de_rechazo = models.TextField(blank=True)

    class Meta:
        ordering = ["-creado_en", "-pk"]
        verbose_name = "conteo físico"
        verbose_name_plural = "conteos físicos"
        constraints = [
            models.UniqueConstraint(
                fields=["almacen"],
                condition=models.Q(estado__in=CONTEOS_ABIERTOS),
                name="un_conteo_abierto_por_almacen",
            ),
        ]

    def __str__(self) -> str:
        nombre = "inventario inicial" if self.inicial else "conteo físico"
        return f"{nombre} del {fecha(self.creado_en)}"


class ObraEnInventarioInicial(models.Model):
    """Una obra que ya entró en un inventario inicial, y en cuál: el de su almacén, al autorizarse o
    cerrarse. Entra una sola vez; la que llega después al almacén puede entrar en otro. Se escribe
    con `almacen.reparto`."""

    conteo = models.ForeignKey(Conteo, on_delete=models.PROTECT, related_name="+")
    obra = models.OneToOneField(Obra, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["conteo", "obra"]
        verbose_name = "obra en un inventario inicial"
        verbose_name_plural = "obras en un inventario inicial"

    def __str__(self) -> str:
        return f"{self.obra} en el {self.conteo}"


class ParteDelInventarioInicial(models.Model):
    """Lo que le toca a una obra de una diferencia del inventario inicial de su almacén: del
    sobrante, lo que era de sus compras previas; del faltante, su consumo previo. Las partes de un
    movimiento suman su cantidad y no cambian después; su importe es `cantidad` por el costo del
    movimiento. Sin partes, la diferencia es del almacén y de ninguna obra. Se escribe con
    `almacen.reparto`."""

    movimiento = models.ForeignKey(Movimiento, on_delete=models.PROTECT, related_name="partes")
    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    cantidad = _cantidad(help_text="En unidad de Opus; siempre positiva.")

    class Meta:
        ordering = ["movimiento", "obra"]
        verbose_name = "parte del inventario inicial"
        verbose_name_plural = "partes del inventario inicial"
        constraints = [
            models.UniqueConstraint(
                fields=["movimiento", "obra"], name="una_parte_por_movimiento_y_obra"
            ),
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="parte_con_cantidad_positiva"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.cantidad.normalize():f} {self.movimiento.insumo.unidad} de {self.obra}"


class RenglonDeConteo(models.Model):
    """Lo contado de un insumo. `registrado` es la existencia (unidad de Opus) en el momento de
    capturar lo contado: la diferencia es contra ella, así que lo que se mueva después (una
    salida mientras se autoriza) no se pierde. Cambiar solo la unidad conserva `registrado` y
    `contado_en_opus`, que entonces puede diferir de `contado` × `factor` en el redondeo."""

    conteo = models.ForeignKey(Conteo, on_delete=models.CASCADE, related_name="renglones")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    unidad = models.CharField(max_length=40, blank=True, help_text="Nombre al capturar.")
    factor = _cantidad(default=1)
    contado = _cantidad(null=True, blank=True, help_text="En `unidad`; vacío: falta contarlo.")
    contado_en_opus = _cantidad(null=True, blank=True)
    registrado = _cantidad(null=True, blank=True, help_text="Existencia al capturar lo contado.")
    contado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["insumo__descripcion", "insumo__clave"]
        verbose_name = "renglón de conteo físico"
        verbose_name_plural = "renglones de conteo físico"
        constraints = [
            models.UniqueConstraint(fields=["conteo", "insumo"], name="insumo_una_vez_por_conteo")
        ]

    def __str__(self) -> str:
        return f"{self.insumo.descripcion} en el {self.conteo}"

    @property
    def su_unidad(self):
        """La unidad en que se contó (`almacen.unidades.Unidad`): vacía es la de Opus."""
        from almacen.unidades import Unidad

        return Unidad(self.unidad, self.factor)

    @property
    def diferencia(self) -> Decimal | None:
        """Contado menos registrado, en unidad de Opus; None si falta contarlo."""
        if self.contado_en_opus is None:
            return None
        return self.contado_en_opus - self.registrado


class Ajuste(models.Model):
    """Ajuste de inventario: corrige la existencia de un insumo en más o en menos, con motivo.
    Surte efecto (un movimiento del libro con el ajuste como origen) al autorizarse. Se solicita
    y resuelve con `almacen.ajustes`."""

    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    en_mas = models.BooleanField(help_text="En más (sobra) o en menos (falta).")
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    unidad = models.CharField(max_length=40, help_text="Nombre de la unidad al capturar.")
    factor = _cantidad(default=1, help_text="Unidades de Opus por una de `unidad`.")
    cantidad = _cantidad(help_text="En `unidad`; siempre positiva.")
    # Lo que va al libro: si se solicitó, `unidades.Cantidad(cantidad, unidad).en_opus` en más y,
    # en menos, lo que el libro sacaría al solicitarlo (`trabajo.lo_que_sale`); si viene de un
    # conteo, la diferencia exacta (`cantidad` es ella en la unidad, redondeada).
    cantidad_en_opus = _cantidad()
    motivo = models.CharField(max_length=20, choices=MotivoDeAjuste.choices)
    detalle = models.TextField(blank=True)
    estado = models.CharField(
        max_length=20, choices=EstadoDeAjuste.choices, default=EstadoDeAjuste.POR_AUTORIZAR
    )
    solicitado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    solicitado_en = models.DateTimeField(auto_now_add=True)
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True, blank=True)
    motivo_de_rechazo = models.TextField(blank=True)
    conteo = models.ForeignKey(
        Conteo,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ajustes",
        help_text="El conteo físico que lo generó: se autoriza o rechaza con él.",
    )

    class Meta:
        ordering = ["-solicitado_en", "-pk"]
        verbose_name = "ajuste de inventario"
        verbose_name_plural = "ajustes de inventario"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="ajuste_con_cantidad_positiva"
            ),
        ]

    def __str__(self) -> str:
        sentido = "en más" if self.en_mas else "en menos"
        return (
            f"ajuste {sentido} de {self.cantidad.normalize():f} {self.unidad} "
            f"de {self.insumo.descripcion}"
        )
