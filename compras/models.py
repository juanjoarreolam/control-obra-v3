"""Modelos de compras: requisiciones y unidades de compra.

- `Requisicion` y `RenglonDeRequisicion`: se arman y cambian con `compras.requisiciones`. La
  requisición propuesta (estado `PROPUESTA`, ADR 0013) se crea con `compras.propuestas`; hasta
  enviarse no tiene dueño (`pedida_por` vacío) y, como el borrador, está «sin enviar»
  (`SIN_ENVIAR`): no descuenta saldo ni la ve compras.
- Cada renglón se carga a una `PartidaDeControl` y a su lote (vacío en urbanización). El lote
  se guarda en el renglón al enviarlo: si una versión nueva mueve la partida a otro lote, lo ya
  requisitado conserva el suyo y lo nuevo va al vigente (`presupuesto.partidas`).
- `UnidadDeCompra` vive en `almacen.models` (el almacén también cuenta en ella) y se da de alta
  con `almacen.unidades`. Cada renglón guarda el nombre y el factor con que se capturó, así que
  cambiar el factor después no lo altera.
- El saldo por requisitar se lleva siempre en unidad de Opus (`compras.saldo`).
- `ArticuloDeLaBolsa`: lo que el residente pide a la bolsa de la obra o a la de indirectos
  (`BolsaDelArticulo`), en texto libre, sin insumo ni partida (`compras.bolsa`). Sigue los
  estados de un renglón de requisición.
- Lo pedido se lleva **por cantidades**: cada renglón de requisición y cada artículo de la bolsa
  guarda su `cantidad_pedida` (en su propia unidad) y `por_pedir` es lo que falta. El estado
  `PEDIDO` quiere decir que ya no falta nada; un renglón pedido en parte sigue `POR_PEDIR`.
- `Empresa`, `Pedido` y `RenglonDePedido`: se arman con `compras.empresas` y `compras.pedidos`.
  Cada renglón de pedido viene de un renglón de requisición o de un artículo de la bolsa.
- `Transferencia` y `RenglonDeTransferencia`: lo que contabilidad pagó a un proveedor, con lo
  que paga de cada factura o de cada pedido sin factura (`compras.pagos`).
- `Recepcion` y `DevolucionAProveedor`, con sus renglones: lo que llegó de un pedido y lo que
  regresó al proveedor (`compras.recepciones`, `compras.devoluciones`).
- `Comprobante`: un CFDI de un proveedor (factura, egreso o complemento de pago), con sus
  conceptos y sus impuestos, sus CFDI relacionados y los documentos que paga; se sube con
  `compras.facturas`. Una factura se liga a un solo pedido.
"""

import datetime
from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Greatest, Lower
from django.utils import timezone

from almacen.models import UnidadDeCompra
from almacen.unidades import Cantidad, Unidad
from cfdi.estatus import Estatus
from cuentas.fechas import fecha
from obras.models import Obra
from presupuesto.models import Insumo, Lote, PartidaDeControl, que_se_compran, se_compra


def es_requisitable(insumo: Insumo) -> bool:
    """Si el insumo se requisita: la regla es la de `presupuesto.models.se_compra`."""
    return se_compra(insumo)


def requisitables(insumos: models.QuerySet[Insumo]) -> models.QuerySet[Insumo]:
    """De esos insumos, los que se requisitan, en la consulta (`presupuesto.models.que_se_compran`):
    para cortar una búsqueda después de quitar los que no."""
    return que_se_compran(insumos)


# La cantidad de un renglón de requisición se captura a 4 decimales.
DECIMALES_DE_LA_CAPTURA = 4
# Lo menos que se captura, 0.0001.
UN_PASO_DE_LA_CAPTURA = Decimal(1).scaleb(-DECIMALES_DE_LA_CAPTURA)


def se_puede_pedir(queda: Decimal) -> bool:
    """¿Llega `queda` (lo por requisitar, en unidad de Opus) a lo menos que se captura? Un resto
    menor no se puede pedir: cuenta como nada (#689)."""
    return queda >= UN_PASO_DE_LA_CAPTURA


def como_se_lee(queda: Decimal) -> Decimal:
    """Lo que se lee de lo que le queda a un insumo (en unidad de Opus): a menos de un paso de la
    captura de cero, de un lado o del otro, «0» (#740); -0.0001 exacto y lo demás, con su cifra.
    Del lado positivo es el resto que `se_puede_pedir` no deja pedir; del negativo, el rebase que
    la captura no puede escribir."""
    return Decimal(0) if abs(queda) < UN_PASO_DE_LA_CAPTURA else queda


def _cantidad(**opciones):
    return models.DecimalField(max_digits=24, decimal_places=10, **opciones)


class EstadoDeRequisicion(models.TextChoices):
    BORRADOR = "borrador", "Borrador"
    PROPUESTA = "propuesta", "Propuesta"
    ENVIADA = "enviada", "Enviada"
    PARCIALMENTE_PEDIDA = "parcialmente_pedida", "Parcialmente pedida"
    ATENDIDA = "atendida", "Atendida"
    CANCELADA = "cancelada", "Cancelada"


class EstadoDeRenglon(models.TextChoices):
    POR_PEDIR = "por_pedir", "Por pedir"
    PEDIDO = "pedido", "Pedido"
    CANCELADO = "cancelado", "Cancelado"
    RECHAZADO = "rechazado", "Rechazado"


# Los renglones que cuentan como requisitados (descuentan del saldo).
VIVOS = (EstadoDeRenglon.POR_PEDIR, EstadoDeRenglon.PEDIDO)

# Los renglones que se cancelan o se rechazan: por pedir y sin nada en pedidos. El pedido en parte
# se queda por pedir. En Python, `RenglonDeRequisicion.sin_nada_pedido`.
SIN_NADA_PEDIDO = models.Q(estado=EstadoDeRenglon.POR_PEDIR, cantidad_pedida=0)

# Las requisiciones que aún no llegan a compras: no descuentan del saldo (salvo la que se está
# armando), no salen en lo por pedir ni en la lista, y se editan.
SIN_ENVIAR = (EstadoDeRequisicion.BORRADOR, EstadoDeRequisicion.PROPUESTA)


class Requisicion(models.Model):
    """Solicitud de insumos que un residente envía a compras para una obra.

    El borrador solo lo ve y lo edita quien la pidió; el folio (`numero`) se asigna al enviarla.
    La propuesta (ADR 0013) la arma la app desde el programa de una `semana` de la obra, a lo más
    una por obra y semana; no tiene dueño hasta que alguien la envía, y la `semana` se queda como
    su origen.
    """

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="requisiciones")
    numero = models.PositiveIntegerField(null=True, editable=False)
    pedida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        related_name="requisiciones",
        help_text="Vacío solo en la propuesta: al enviarla queda quien la envía.",
    )
    estado = models.CharField(
        max_length=20, choices=EstadoDeRequisicion.choices, default=EstadoDeRequisicion.BORRADOR
    )
    creada_en = models.DateTimeField(auto_now_add=True)
    enviada_en = models.DateTimeField(null=True, editable=False)
    semana = models.DateField(
        null=True,
        editable=False,
        help_text="Solo si salió del programa: el inicio de la semana de la obra a la que "
        "corresponde (su origen, aun enviada).",
    )
    programa = models.JSONField(
        null=True,
        editable=False,
        help_text="Lo que pedía el programa al generar la propuesta, por insumo y partida de "
        "control, para avisar si cambió (`compras.propuestas`).",
    )

    class Meta:
        ordering = ["obra", "-numero", "-pk"]
        verbose_name = "requisición"
        verbose_name_plural = "requisiciones"
        constraints = [
            models.UniqueConstraint(fields=["obra", "numero"], name="requisicion_unica_por_numero"),
            models.UniqueConstraint(
                fields=["obra", "pedida_por"],
                condition=models.Q(estado="borrador"),
                name="un_borrador_por_usuario_y_obra",
            ),
            models.UniqueConstraint(
                fields=["obra", "semana"],
                condition=models.Q(estado="propuesta"),
                name="una_propuesta_por_obra_y_semana",
            ),
            models.CheckConstraint(
                condition=models.Q(pedida_por__isnull=False)
                | models.Q(estado="propuesta", semana__isnull=False),
                name="sin_dueno_solo_la_propuesta_de_una_semana",
            ),
        ]

    def __str__(self) -> str:
        return self.folio

    @property
    def folio(self) -> str:
        if self.numero:
            return f"R-{self.numero}"
        return "Propuesta" if self.es_propuesta else "Borrador"

    @property
    def es_borrador(self) -> bool:
        return self.estado == EstadoDeRequisicion.BORRADOR

    @property
    def es_propuesta(self) -> bool:
        return self.estado == EstadoDeRequisicion.PROPUESTA

    @property
    def sin_enviar(self) -> bool:
        """Borrador o propuesta: aún no llega a compras y se edita."""
        return self.estado in SIN_ENVIAR

    @property
    def origen(self) -> str:
        """De dónde salió, si fue del programa: «programa, semana del 26/10/2026»."""
        return f"programa, semana del {fecha(self.semana)}" if self.semana else ""

    def propuso(self, renglon: "RenglonDeRequisicion") -> Decimal | None:
        """Lo que propuso el programa en el cargo de `renglon`, exacto y en unidad de Opus, como se
        guardó al generarla (en `programa`, `compras.propuestas.crear`): sigue ahí aunque
        `cantidad_propuesta` guarde lo que se escribió hacia abajo. None si no lo propuso, o si se
        generó antes de que se guardara."""
        propuesto = (self.programa or {}).get("propuesto", {})
        cantidad = propuesto.get(f"{renglon.insumo_id}:{renglon.partida_id}")
        return None if cantidad is None else Decimal(cantidad)


class RenglonDeRequisicion(models.Model):
    """Un insumo requisitado, cargado a una partida de control (y por ella, a un lote)."""

    requisicion = models.ForeignKey(Requisicion, on_delete=models.CASCADE, related_name="renglones")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
    partida = models.ForeignKey(PartidaDeControl, on_delete=models.PROTECT, related_name="+")
    lote = models.ForeignKey(
        Lote,
        on_delete=models.PROTECT,
        null=True,
        editable=False,
        related_name="+",
        help_text="El de la partida al enviar la requisición (en el borrador, el de hoy); vacío "
        "sin lotes. No cambia si una versión nueva mueve la partida a otro lote.",
    )
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: se capturó en la unidad de Opus.",
    )
    unidad = models.CharField(max_length=40, help_text="Nombre de la unidad al capturarlo.")
    factor = _cantidad(help_text="Unidades de Opus por unidad, al capturarlo.")
    cantidad = _cantidad(validators=[MinValueValidator(Decimal("0.0000000001"))])
    cantidad_en_opus = _cantidad(editable=False)
    cantidad_propuesta = _cantidad(
        null=True,
        editable=False,
        help_text="En unidad de Opus: lo que propuso el programa (requisición propuesta). Vacía: "
        "se agregó a mano, con el cargo que eligió el residente.",
    )
    motivo_de_exceso = models.TextField(
        blank=True, help_text="Por qué se requisita más que el saldo por requisitar."
    )
    exceso = _cantidad(
        null=True,
        editable=False,
        help_text="En unidad de Opus: cuánto rebasaba el saldo por requisitar al enviarse.",
    )
    cantidad_pedida = _cantidad(
        default=Decimal(0),
        editable=False,
        help_text="En `unidad`: lo que está en pedidos vigentes (`compras.pedidos`).",
    )
    estado = models.CharField(
        max_length=20, choices=EstadoDeRenglon.choices, default=EstadoDeRenglon.POR_PEDIR
    )
    motivo = models.TextField(blank=True, help_text="De la cancelación o del rechazo.")
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True)

    class Meta:
        ordering = ["requisicion", "pk"]
        verbose_name = "renglón de requisición"
        verbose_name_plural = "renglones de requisición"

    def __str__(self) -> str:
        return f"{self.insumo} · {self.cargado_a}"

    def save(self, *args, **kwargs):
        self.cantidad_en_opus = Cantidad(self.cantidad, self.su_unidad).en_opus
        super().save(*args, **kwargs)

    @property
    def su_unidad(self) -> Unidad:
        """La unidad en que se capturó (`almacen.unidades.Unidad`)."""
        return Unidad(self.unidad, self.factor)

    @property
    def es_propuesto(self) -> bool:
        """Lo puso el programa (requisición propuesta): su cargo no se cambia."""
        return self.cantidad_propuesta is not None

    # Sin enviar, lo que rebasa hoy el saldo por requisitar y el motivo que le vale
    # (`requisiciones.Rebase`): lo deja en el renglón quien lo leyó con
    # `requisiciones.lo_que_rebasa` (la pantalla de la requisición, y `enviar` en los que lista
    # «Antes de enviar»: los que piden motivo y los que rebasan con el suyo ya escrito). La enviada
    # no lo lee: dice lo que registró al enviarse.
    rebase_de_hoy = None
    # El motivo que ese envío traía escrito para el renglón (vacío si falta): no se guarda, lo deja
    # `enviar` en los mismos para que «Antes de enviar» lo conserve.
    motivo_escrito = ""

    @property
    def dice_que_rebasa(self) -> bool:
        """Si su pantalla dice «Rebasa el saldo…» (`compras/_avisos_del_renglon.html`): sin
        enviar, si hoy rebasa (`rebase_de_hoy`), tenga o no motivo; el motivo guardado solo no lo
        dice. Enviado, como hoy: con el exceso que registró al enviarse o con su motivo (el de antes
        de que el envío registrara el exceso). Sin enviar y sin leer antes lo que rebasa hoy, falla:
        no contesta «no» porque nadie leyó el saldo."""
        if not self.requisicion.sin_enviar:
            return bool(self.exceso) or bool(self.motivo_de_exceso)
        if self.rebase_de_hoy is None:
            raise RuntimeError(
                "Sin enviar, lo que rebasa hoy se lee antes con requisiciones.lo_que_rebasa."
            )
        return self.rebase_de_hoy.exceso > 0

    @property
    def propuesta_en_su_unidad(self) -> Decimal | None:
        """Lo que propuso el programa, en la unidad del renglón y a los decimales de la captura,
        al medio hacia arriba: 3 bulto propuestos son 0.4286 caja de 7. Lo que se escribió hacia
        abajo para no rebasar el saldo (0.4285) se guardó ya así
        (`requisiciones.como_se_escribio`) y se lee igual. None si no es propuesto."""
        if self.cantidad_propuesta is None:
            return None
        return self.su_unidad.desde_opus(self.cantidad_propuesta, decimales=DECIMALES_DE_LA_CAPTURA)

    @property
    def cargado_a(self) -> str:
        """La partida y el lote del renglón (el suyo, no el de hoy de la partida)."""
        return self.partida.en(self.lote)

    @property
    def por_pedir(self) -> Decimal:
        """En `unidad`: lo que falta pedir (cero si se canceló o rechazó)."""
        if self.estado not in VIVOS:
            return Decimal(0)
        return max(self.cantidad - self.cantidad_pedida, Decimal(0))

    @property
    def sin_nada_pedido(self) -> bool:
        """Sigue por pedir y nada de él está en pedidos: se cancela o se rechaza
        (`SIN_NADA_PEDIDO`)."""
        return self.estado == EstadoDeRenglon.POR_PEDIR and not self.cantidad_pedida

    @property
    def pedido_en_parte(self) -> bool:
        """Sigue por pedir con algo ya en pedidos: ya no se cancela ni se rechaza, y lo que le
        falta sigue por pedir."""
        return self.estado == EstadoDeRenglon.POR_PEDIR and self.cantidad_pedida > 0


class BolsaDelArticulo(models.TextChoices):
    """A qué bolsa va un artículo (spec #36): la de la obra o la de indirectos. Su etiqueta es la
    marca que lleva el artículo en las pantallas, el pedido y su PDF."""

    OBRA = "obra", "bolsa de la obra"
    INDIRECTOS = "indirectos", "bolsa de indirectos"


class ArticuloDeLaBolsa(models.Model):
    """Un artículo que el residente pide en texto libre a la bolsa de la obra (herramienta menor,
    equipo de seguridad o lo que no viene en el presupuesto) o a la de indirectos (`bolsa`). Los
    de las dos bolsas comparten la numeración de folio. Se cotiza, se pide y se recibe como un
    renglón de requisición; lo que se compra con cualquiera de las dos no entra al almacén. Lo de
    indirectos no cuenta en la bolsa de la obra."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="articulos_de_la_bolsa")
    numero = models.PositiveIntegerField(editable=False)
    pedido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    descripcion = models.CharField(max_length=200)
    unidad = models.CharField(max_length=40)
    cantidad = _cantidad(validators=[MinValueValidator(Decimal("0.0000000001"))])
    nota = models.TextField(blank=True, help_text="Para qué o dónde se necesita.")
    bolsa = models.CharField(
        max_length=20, choices=BolsaDelArticulo.choices, default=BolsaDelArticulo.OBRA
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    cantidad_pedida = _cantidad(
        default=Decimal(0),
        editable=False,
        help_text="Lo que está en pedidos vigentes (`compras.pedidos`).",
    )
    estado = models.CharField(
        max_length=20, choices=EstadoDeRenglon.choices, default=EstadoDeRenglon.POR_PEDIR
    )
    motivo = models.TextField(blank=True, help_text="De la cancelación o del rechazo.")
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True)

    class Meta:
        ordering = ["obra", "numero"]
        verbose_name = "artículo de la bolsa"
        verbose_name_plural = "artículos de la bolsa"
        constraints = [
            models.UniqueConstraint(
                fields=["obra", "numero"], name="articulo_de_la_bolsa_unico_por_numero"
            )
        ]

    def __str__(self) -> str:
        return f"{self.folio} {self.descripcion}"

    @property
    def folio(self) -> str:
        return f"B-{self.numero}"

    @property
    def de_indirectos(self) -> bool:
        return self.bolsa == BolsaDelArticulo.INDIRECTOS

    @property
    def marca(self) -> str:
        """«bolsa de la obra» o «bolsa de indirectos»."""
        return BolsaDelArticulo(self.bolsa).label

    @property
    def con_su_bolsa(self) -> str:
        """Su folio con la marca de su bolsa, como lo dicen el pedido y su PDF: «B-2 · bolsa de
        indirectos»."""
        return f"{self.folio} · {self.marca}"

    @property
    def por_pedir(self) -> Decimal:
        """Lo que falta pedir (cero si se canceló o rechazó)."""
        if self.estado not in VIVOS:
            return Decimal(0)
        return max(self.cantidad - self.cantidad_pedida, Decimal(0))


class Proveedor(models.Model):
    """Empresa que vende material a la constructora. No entra a la app: sus cotizaciones las
    captura compras. Uno para todas las obras; se da de alta con `compras.proveedores`. Su RFC es
    opcional (sin él es que no factura) y, si lo tiene, no lo comparte con otro.

    Está validado si tiene fecha de validación (ADR 0033): una sola, para todas las empresas del
    grupo. Solo de un proveedor validado llegan a la app comprobantes (`proveedores.permite`)."""

    nombre = models.CharField(max_length=200)
    correo = models.EmailField(blank=True, help_text="Para enviarle los pedidos (opcional).")
    rfc = models.CharField("RFC", max_length=13, blank=True)
    dado_de_alta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    dado_de_alta_en = models.DateTimeField(auto_now_add=True)
    validado_en = models.DateTimeField(
        "validado en", null=True, blank=True, help_text="Vacío: sin validar."
    )
    validado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacío con fecha: lo validó la migración al desplegar el ADR 0033.",
    )

    class Meta:
        ordering = ["nombre"]
        verbose_name = "proveedor"
        verbose_name_plural = "proveedores"
        constraints = [
            models.UniqueConstraint(Lower("nombre"), name="proveedor_unico_por_nombre"),
            models.UniqueConstraint(
                fields=["rfc"], condition=~models.Q(rfc=""), name="proveedor_unico_por_rfc"
            ),
        ]

    def __str__(self) -> str:
        return self.nombre

    @property
    def validado(self) -> bool:
        return self.validado_en is not None


def _monto(**opciones):
    return models.DecimalField(max_digits=18, decimal_places=4, **opciones)


def _ya_vencio(vigencia) -> bool:
    """Vence el día después de la vigencia, en la zona horaria de la app; sin vigencia, nunca."""
    return vigencia is not None and vigencia < timezone.localdate()


def credito_en_palabras(dias: int) -> str:
    """Los días de crédito como se leen: «Crédito a 15 días» o, sin días, «De contado»."""
    return f"Crédito a {dias} día{'s' * (dias != 1)}" if dias else "De contado"


class Flete(models.TextChoices):
    INCLUIDO = "incluido", "Flete incluido"
    APARTE = "aparte", "Flete aparte"


class FormaDePago(models.TextChoices):
    CONTADO = "contado", "Contado"
    CREDITO = "credito", "Crédito"


# Los días de crédito van hasta 999: los de la cotización, los del contrato con contratista y los
# que su estimación de subcontrato congela.
TOPE_DE_LOS_DIAS_DE_CREDITO = 999


class Cotizacion(models.Model):
    """Precio y condiciones que un proveedor ofrece en una obra para uno o varios insumos
    requisitados o artículos de la bolsa. Se captura con `compras.cotizaciones`; sus precios
    quedan registrados aunque ya no se usen. Cada condición es opcional: en blanco, el proveedor
    no la dijo."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="cotizaciones")
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="cotizaciones")
    fecha = models.DateField(help_text="Cuándo la dio el proveedor.")
    vigencia = models.DateField(null=True, blank=True, help_text="Hasta cuándo vale el precio.")
    dias_de_entrega = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Tiempo de entrega, en días."
    )
    flete = models.CharField(max_length=10, choices=Flete.choices, blank=True)
    forma_de_pago = models.CharField(max_length=10, choices=FormaDePago.choices, blank=True)
    dias_de_credito = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Solo con crédito."
    )
    otras_condiciones = models.TextField(blank=True, help_text="Lo que no cabe en los campos.")
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["obra", "-fecha", "-pk"]
        verbose_name = "cotización"
        verbose_name_plural = "cotizaciones"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(dias_de_credito__isnull=True)
                | models.Q(forma_de_pago=FormaDePago.CREDITO, dias_de_credito__gt=0),
                name="dias_de_credito_solo_con_credito",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.proveedor} · {fecha(self.fecha)}"

    @property
    def vencida(self) -> bool:
        """¿Pasó su vigencia (`_ya_vencio`)? Se puede elegir igual: la pantalla avisa."""
        return _ya_vencio(self.vigencia)

    @property
    def condiciones_en_palabras(self) -> list[str]:
        """Entrega, flete y forma de pago como se leen («Entrega en 3 días», «Flete incluido»,
        «Crédito a 30 días»), sin lo que el proveedor no dijo. La vigencia va aparte: avisa."""
        dichas = []
        if self.dias_de_entrega is not None:
            dias = self.dias_de_entrega
            dichas.append(
                "Entrega inmediata" if dias == 0 else f"Entrega en {dias} día{'s' * (dias != 1)}"
            )
        if self.flete:
            dichas.append(self.get_flete_display())
        if self.dias_de_credito:
            dichas.append(credito_en_palabras(self.dias_de_credito))
        elif self.forma_de_pago:
            dichas.append(self.get_forma_de_pago_display())
        return dichas


class RenglonDeCotizacion(models.Model):
    """El precio unitario sin IVA de un insumo (en una de sus unidades) o de un artículo de la
    bolsa (en la unidad del artículo, sin factor: no tiene costo de Opus)."""

    cotizacion = models.ForeignKey(Cotizacion, on_delete=models.CASCADE, related_name="renglones")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, null=True, related_name="+")
    articulo = models.ForeignKey(
        ArticuloDeLaBolsa, on_delete=models.PROTECT, null=True, related_name="+"
    )
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: en la unidad de Opus (o en la del artículo de la bolsa).",
    )
    unidad = models.CharField(max_length=40, help_text="Nombre de la unidad al capturarlo.")
    factor = _cantidad(null=True, help_text="Unidades de Opus por unidad; vacío en la bolsa.")
    precio = _monto(
        validators=[MinValueValidator(Decimal("0.0001"))], help_text="Por unidad, sin IVA."
    )

    class Meta:
        ordering = ["cotizacion", "pk"]
        verbose_name = "renglón de cotización"
        verbose_name_plural = "renglones de cotización"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    insumo__isnull=False, articulo__isnull=True, factor__isnull=False
                )
                | models.Q(insumo__isnull=True, articulo__isnull=False, factor__isnull=True),
                name="renglon_de_cotizacion_de_insumo_o_de_articulo",
            ),
            models.UniqueConstraint(
                fields=["cotizacion", "insumo"], name="un_precio_por_insumo_en_la_cotizacion"
            ),
            models.UniqueConstraint(
                fields=["cotizacion", "articulo"], name="un_precio_por_articulo_en_la_cotizacion"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.insumo or self.articulo} · {self.precio} / {self.unidad}"

    @property
    def item(self):
        return self.insumo or self.articulo

    @property
    def su_unidad(self) -> Unidad | None:
        """La unidad en que se cotizó (`almacen.unidades.Unidad`); None en la bolsa."""
        return None if self.factor is None else Unidad(self.unidad, self.factor)


class Eleccion(models.Model):
    """El proveedor que compras eligió en el comparativo para un insumo o artículo de la bolsa."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="+")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, null=True, related_name="+")
    articulo = models.ForeignKey(
        ArticuloDeLaBolsa, on_delete=models.PROTECT, null=True, related_name="+"
    )
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="+")
    elegida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    elegida_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "elección de proveedor"
        verbose_name_plural = "elecciones de proveedor"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(insumo__isnull=False, articulo__isnull=True)
                | models.Q(insumo__isnull=True, articulo__isnull=False),
                name="eleccion_de_insumo_o_de_articulo",
            ),
            models.UniqueConstraint(fields=["insumo"], name="una_eleccion_por_insumo"),
            models.UniqueConstraint(fields=["articulo"], name="una_eleccion_por_articulo"),
        ]

    def __str__(self) -> str:
        return f"{self.insumo or self.articulo} → {self.proveedor}"


class CompraPrevia(models.Model):
    """Lo que se compró para una obra en curso antes de su fecha de corte: un insumo, cuánto, a
    qué precio y cuándo. Saldo inicial sin pedidos ni pagos; descuenta del saldo por requisitar
    (de su partida de control, o de la obra si no la tiene) y cuenta en el costo real, menos lo
    que de ellas siga en el almacén al hacer el inventario inicial; su precio valúa ese sobrante,
    que cuenta en el costo real cuando sale.

    Se cargan una vez con la plantilla de Excel y se corrigen en pantalla (`compras.previas`).
    Guarda su lote como el renglón de requisición: si una versión nueva mueve la partida a otro
    lote, la compra conserva el suyo (y lo protege: `presupuesto.lotificacion.usos`).
    """

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="compras_previas")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT, related_name="+")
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
    # La cantidad y el precio los revisa `compras.previas`, con la regla de las dos entradas.
    cantidad = _cantidad()
    cantidad_en_opus = _cantidad(editable=False)
    precio = _monto(help_text="Por unidad, sin IVA.")
    fecha = models.DateField(help_text="Anterior a la fecha de corte de la obra.")
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    referencia = models.CharField(
        max_length=100, blank=True, help_text="Folio de factura, nota o remisión."
    )
    partida = models.ForeignKey(
        PartidaDeControl,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: la compra queda a nivel obra.",
    )
    lote = models.ForeignKey(
        Lote,
        on_delete=models.PROTECT,
        null=True,
        editable=False,
        related_name="+",
        help_text="El de la partida al capturarla o al cambiarla de partida; vacío sin lotes o "
        "sin partida. No cambia si una versión nueva mueve la partida a otro lote.",
    )
    fila = models.PositiveIntegerField(
        null=True, editable=False, help_text="Fila de la plantilla; vacía si se capturó a mano."
    )
    capturada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    capturada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["obra", "fecha", "pk"]
        verbose_name = "compra previa"
        verbose_name_plural = "compras previas"

    def __str__(self) -> str:
        return f"{self.insumo} · {fecha(self.fecha)}"

    def save(self, *args, **kwargs):
        self.poner_en_opus()
        super().save(*args, **kwargs)

    def poner_en_opus(self) -> None:
        """Deja `cantidad_en_opus` como dicen la cantidad y la unidad. Lo hace `save`; quien
        guarda varias juntas, que no pasan por `save`, lo llama antes."""
        self.cantidad_en_opus = Cantidad(self.cantidad, self.su_unidad).en_opus

    @property
    def su_unidad(self) -> Unidad:
        """La unidad en que se capturó (`almacen.unidades.Unidad`)."""
        return Unidad(self.unidad, self.factor)

    @property
    def cargado_a(self) -> str:
        """La partida y el lote de la compra (el suyo, no el de hoy de la partida)."""
        return self.partida.en(self.lote) if self.partida else ""

    @property
    def importe(self) -> Decimal:
        """Cantidad × precio, sin IVA."""
        return self.cantidad * self.precio


class UsoDelCfdi(models.TextChoices):
    """Las claves del catálogo `c_UsoCFDI` del SAT (CFDI 4.0) con que un pedido o una solicitud
    de cotización le dice al proveedor cómo timbrar su factura: el único lugar donde están, para
    la empresa, el pedido y los dos formularios. Se guarda la clave y se imprime su etiqueta,
    «clave descripción»; vacío es «sin uso». El catálogo del SAT trae erratas en tres
    descripciones («mercancias», «Mobilario», «computo»): aquí van corregidas."""

    G01 = "G01", "G01 Adquisición de mercancías"
    G03 = "G03", "G03 Gastos en general"
    I01 = "I01", "I01 Construcciones"
    I02 = "I02", "I02 Mobiliario y equipo de oficina por inversiones"
    I03 = "I03", "I03 Equipo de transporte"
    I04 = "I04", "I04 Equipo de cómputo y accesorios"
    I05 = "I05", "I05 Dados, troqueles, moldes, matrices y herramental"
    I06 = "I06", "I06 Comunicaciones telefónicas"
    I07 = "I07", "I07 Comunicaciones satelitales"
    I08 = "I08", "I08 Otra maquinaria y equipo"
    S01 = "S01", "S01 Sin efectos fiscales"


SIN_USO_DEL_CFDI = "Sin uso del CFDI"


def _uso_del_cfdi(nombre: str, help_text: str):
    return models.CharField(
        nombre, max_length=3, choices=UsoDelCfdi.choices, blank=True, help_text=help_text
    )


# La firma de autorización, en la obra y en cada pedido que se emite con ella: la imagen (la clave
# de su copia reducida en el bucket), el cargo de quien firma y, si se quiere, su nombre.
def _imagen_de_la_firma():
    return models.CharField(
        "imagen de la firma de autorización",
        max_length=300,
        blank=True,
        help_text="Clave en el bucket de la copia reducida que se imprime; vacía: sin firma.",
    )


def _cargo_de_la_firma():
    return models.CharField(max_length=120, blank=True, help_text="Obligatorio con la firma.")


def _nombre_de_la_firma():
    return models.CharField(max_length=200, blank=True, help_text="Vacío: solo el cargo.")


# Los campos de la firma de autorización, los mismos en la obra (`FirmaDeAutorizacion`) y en el
# pedido, que los copia al emitirse.
CAMPOS_DE_LA_FIRMA = ("firma", "cargo_de_la_firma", "nombre_de_la_firma")


def _firma_con_su_cargo(nombre: str) -> models.CheckConstraint:
    """Sin firma, ni cargo ni nombre; con ella, su cargo."""
    return models.CheckConstraint(
        condition=models.Q(firma="", cargo_de_la_firma="", nombre_de_la_firma="")
        | (~models.Q(firma="") & ~models.Q(cargo_de_la_firma="")),
        name=nombre,
    )


class Empresa(models.Model):
    """Razón social del grupo a la que el proveedor factura un pedido. La da de alta el
    administrador (`compras.empresas`); sus folios de pedido son consecutivos y propios. Su RFC,
    obligatorio y único, es el que la reconoce como receptora de una factura. Su uso habitual
    del CFDI es el que proponen los formularios del pedido y de la solicitud de cotización."""

    nombre = models.CharField("razón social", max_length=200)
    clave = models.CharField(
        max_length=10, help_text="Corta y única; encabeza los folios de sus pedidos («CA-12»)."
    )
    rfc = models.CharField("RFC", max_length=13)
    domicilio = models.TextField(blank=True, help_text="Para el PDF del pedido.")
    uso_del_cfdi = _uso_del_cfdi(
        "uso habitual del CFDI", "El que se propone en sus pedidos; vacío: sin uso."
    )
    logo = models.CharField(
        max_length=300,
        blank=True,
        help_text="Clave en el bucket de la copia reducida que imprimen sus PDF; vacía: sin logo.",
    )

    class Meta:
        ordering = ["nombre"]
        verbose_name = "empresa"
        verbose_name_plural = "empresas"
        constraints = [
            models.UniqueConstraint(Lower("nombre"), name="empresa_unica_por_nombre"),
            models.UniqueConstraint(Lower("clave"), name="empresa_unica_por_clave"),
            models.UniqueConstraint(fields=["rfc"], name="empresa_unica_por_rfc"),
            models.CheckConstraint(condition=~models.Q(rfc=""), name="empresa_con_rfc"),
        ]

    def __str__(self) -> str:
        return self.nombre


class FirmaDeAutorizacion(models.Model):
    """La firma de autorización de una obra: la imagen con que respalda sus pedidos, sea cual sea
    la empresa a cuyo nombre se emiten, con el cargo de quien firma y, si se quiere, su nombre.
    A lo más una por obra; la fila vacía (quitada) es una obra sin firma, igual que no tener fila.
    La toma cada pedido al emitirse (`Pedido.firma`). Se maneja con
    `compras.firmas_de_autorizacion`."""

    obra = models.OneToOneField(
        Obra, on_delete=models.CASCADE, related_name="firma_de_autorizacion"
    )
    firma = _imagen_de_la_firma()
    cargo_de_la_firma = _cargo_de_la_firma()
    nombre_de_la_firma = _nombre_de_la_firma()

    class Meta:
        verbose_name = "firma de autorización"
        verbose_name_plural = "firmas de autorización"
        constraints = [_firma_con_su_cargo("firma_de_la_obra_con_su_cargo")]

    def __str__(self) -> str:
        return f"firma de autorización de {self.obra}"


class EstadoDePedido(models.TextChoices):
    POR_AUTORIZAR = "por_autorizar", "Por autorizar"
    EMITIDO = "emitido", "Emitido"
    RECHAZADO = "rechazado", "Rechazado"
    CANCELADO = "cancelado", "Cancelado"
    CERRADO = "cerrado", "Cerrado"


# Los pedidos cuyos renglones comprometen lo por pedir y la bolsa. Uno cerrado (recibido todo, o
# cerrado con faltante) sigue comprometiendo lo recibido, y se paga.
PEDIDOS_VIGENTES = (EstadoDePedido.POR_AUTORIZAR, EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO)


class TasaDeIva(models.IntegerChoices):
    DIECISEIS = 16, "16 %"
    OCHO = 8, "8 %"
    CERO = 0, "0 %"


CENTAVO = Decimal("0.01")


def importe_al_centavo(cantidad: Decimal, precio: Decimal) -> Decimal:
    """`cantidad` a `precio` (sin IVA), al centavo con la mitad hacia arriba: el importe de un
    renglón de pedido, lo mismo en el pedido que en su PDF, en el pedido nuevo y en lo recibido
    de la bolsa de la obra y de indirectos (`recepciones.valuado` y `valuado_por_articulo`)."""
    return (cantidad * precio).quantize(CENTAVO, ROUND_HALF_UP)


def iva_al_centavo(sin_iva: Decimal, tasa_de_iva: int) -> Decimal:
    """El IVA de un importe sin IVA a `tasa_de_iva` %, al centavo con la mitad hacia arriba."""
    return (sin_iva * tasa_de_iva / 100).quantize(CENTAVO, ROUND_HALF_UP)


class ConFechasPuestas(models.Model):
    """Las fechas de un documento por pagar que contabilidad le puso en Pagos (spec #35), cada una
    con quién y cuándo: su fecha de vencimiento y su fecha programada. Vacías, valen las de
    `pagos.fechas`: el vencimiento calculado y, como programada, el vencimiento vigente. Son del
    documento: desligar una factura las borra (`compras.facturas`)."""

    vencimiento_puesto = models.DateField(
        "vencimiento puesto",
        null=True,
        blank=True,
        help_text="La fecha de vencimiento que le puso contabilidad; vacía, vale la calculada.",
    )
    vencimiento_puesto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    vencimiento_puesto_en = models.DateTimeField(null=True)
    programada_puesta = models.DateField(
        "programada puesta",
        null=True,
        blank=True,
        help_text="La fecha programada que le puso contabilidad; vacía, es la de vencimiento "
        "vigente.",
    )
    programada_puesta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    programada_puesta_en = models.DateTimeField(null=True)

    class Meta:
        abstract = True


class Pedido(models.Model):
    """Compromiso de compra a un proveedor, a nombre de una empresa, con renglones de
    requisiciones o de la bolsa de una obra. Si al crearlo lo que cuenta para el umbral (con IVA de
    16 % y sin restar ajustes), sumado a lo de los pedidos de la obra al mismo proveedor de los
    últimos 7 días, rebasa el umbral de la obra, no se emite (ni tiene folio) hasta que dirección
    lo autoriza (`compras.umbral`, ADR 0036). Al emitirse toma la firma de autorización de su obra.
    Se arma con `compras.pedidos`."""

    obra = models.ForeignKey(Obra, on_delete=models.PROTECT, related_name="pedidos")
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT, related_name="pedidos")
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="pedidos")
    numero = models.PositiveIntegerField(null=True, editable=False)
    estado = models.CharField(max_length=20, choices=EstadoDePedido.choices)
    condiciones = models.TextField(
        blank=True, help_text="Lugar y tiempo de entrega, forma de pago… (sale en el PDF)."
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    autorizado_en = models.DateTimeField(null=True)
    emitido_en = models.DateTimeField(null=True)
    motivo = models.TextField(
        blank=True, help_text="Del rechazo, de la cancelación o del cierre con faltante."
    )
    motivo_de_autorizacion = models.TextField(
        "motivo de autorización",
        blank=True,
        editable=False,
        help_text="Por qué rebasa el umbral de la obra: lo escribe quien lo crea sobre el umbral "
        "y no se edita. Vacío bajo el umbral.",
    )
    # Cómo se midió contra el umbral de la obra al crearlo (ADR 0036, `compras.umbral`): lo que
    # contó él, lo que contaron los pedidos recientes de la obra al mismo proveedor y cuáles
    # fueron. Se guardan también si se emitió. Vacíos en los creados antes de que se guardaran.
    valor_para_el_umbral = models.DecimalField(
        "valor para el umbral",
        max_digits=14,
        decimal_places=2,
        null=True,
        editable=False,
        help_text="Lo que contó al crearlo: lo mayor entre lo pedido con IVA de 16 % por renglón, "
        "sin ajuste de IVA, y su total. Vacío en los de antes.",
    )
    recientes_para_el_umbral = models.DecimalField(
        "recientes para el umbral",
        max_digits=14,
        decimal_places=2,
        null=True,
        editable=False,
        help_text="Lo que contaron al crearlo los demás pedidos de la obra al mismo proveedor de "
        "los últimos 7 días. Vacío en los de antes.",
    )
    # Sin llave foránea en la base: guardarlos no toma candado de los pedidos que suma, así que
    # crear un pedido no espera a quien tiene bloqueado uno de ellos (cancelarlo, devolverle o
    # cerrarlo con faltante), que a su vez espera las requisiciones que el nuevo ya tomó (ADR 0010).
    sumados_al_umbral = models.ManyToManyField(
        "self",
        symmetrical=False,
        blank=True,
        editable=False,
        related_name="+",
        db_constraint=False,
        verbose_name="sumados al umbral",
        help_text="Los pedidos recientes que se le sumaron al crearlo.",
    )
    resuelto_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    resuelto_en = models.DateTimeField(null=True)
    uso_del_cfdi = _uso_del_cfdi(
        "uso del CFDI", "Con el que el proveedor factura; fijo al crearlo. Vacío: sin uso."
    )
    ajuste_de_iva = models.DecimalField(
        "ajuste de IVA",
        max_digits=14,
        decimal_places=2,
        default=Decimal(0),
        help_text="En pesos y con signo, lo que se suma al IVA calculado de todo el pedido; fijo "
        "al crearlo. Baja en proporción al IVA calculado de lo que sigue pedido.",
    )
    dias_de_credito = models.PositiveSmallIntegerField(
        "días de crédito",
        default=0,
        editable=False,
        help_text="Con los que vencen sus facturas, fijos al crearlo: los menores de las "
        "cotizaciones de sus renglones. Cero (de contado) si un renglón es de contado, no tiene "
        "cotización o la suya no dice los días. Corregir después una cotización no los cambia.",
    )
    # La fecha programada que contabilidad le puso en Pagos a lo por facturar del pedido, con
    # quién y cuándo (`pagos.fechas`); lo por facturar no tiene fecha de vencimiento.
    por_facturar_programada = models.DateField(
        "programada de lo por facturar",
        null=True,
        blank=True,
        help_text="La que le puso contabilidad a lo por facturar; vacía, no tiene.",
    )
    por_facturar_programada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    por_facturar_programada_en = models.DateTimeField(null=True)
    # La firma de autorización de su obra al emitirse (al darle folio): la conserva aunque la obra
    # la cambie o la quite. Vacía si se emitió sin firma (o antes de que la hubiera). Los emitidos
    # cuando la firma era de la empresa conservan la de su empresa.
    firma = _imagen_de_la_firma()
    cargo_de_la_firma = _cargo_de_la_firma()
    nombre_de_la_firma = _nombre_de_la_firma()

    class Meta:
        ordering = ["obra", "-creado_en", "-pk"]
        verbose_name = "pedido"
        verbose_name_plural = "pedidos"
        constraints = [
            models.UniqueConstraint(fields=["empresa", "numero"], name="pedido_unico_por_folio"),
            _firma_con_su_cargo("firma_del_pedido_con_su_cargo"),
        ]

    def __str__(self) -> str:
        return f"pedido {self.folio}" if self.numero else f"pedido a {self.proveedor}"

    @property
    def folio(self) -> str:
        return f"{self.empresa.clave}-{self.numero}" if self.numero else "Sin folio"

    @property
    def subtotal(self) -> Decimal:
        return sum((r.subtotal for r in self.renglones.all()), Decimal(0))

    @property
    def iva_calculado(self) -> Decimal:
        """El IVA de lo que sigue pedido, renglón por renglón al centavo, sin el ajuste."""
        return sum((r.iva for r in self.renglones.all()), Decimal(0))

    @property
    def iva_calculado_al_crearlo(self) -> Decimal:
        """El IVA de lo pedido al crearlo (`RenglonDePedido.cantidad`, que no cambia), renglón
        por renglón al centavo: contra él se mide el ajuste de IVA. No se guarda."""
        return sum((r.iva_de(r.cantidad) for r in self.renglones.all()), Decimal(0))

    def ajuste_de_iva_para(self, iva_calculado: Decimal) -> Decimal:
        """La regla del ajuste de IVA (spec #681): el que le toca a `iva_calculado` (el de lo que
        sigue pedido, o el de lo recibido en el cuadre) es el ajuste × `iva_calculado` ÷ el IVA
        calculado al crearlo, al centavo con la mitad hacia arriba (también en los negativos:
        -0.025 → -0.03). Sin ajuste, o sin IVA al crearlo, cero. `config.pendientes` la repite en
        la base para lo por pagar."""
        if not self.ajuste_de_iva:
            return Decimal("0.00")
        al_crearlo = self.iva_calculado_al_crearlo
        if not al_crearlo:
            return Decimal("0.00")
        return (self.ajuste_de_iva * iva_calculado / al_crearlo).quantize(CENTAVO, ROUND_HALF_UP)

    @property
    def ajuste_de_iva_que_le_toca(self) -> Decimal:
        """El ajuste de IVA que le toca a lo que sigue pedido: el que suma en `iva`."""
        return self.ajuste_de_iva_para(self.iva_calculado)

    @property
    def iva(self) -> Decimal:
        """El IVA calculado de lo que sigue pedido más el ajuste de IVA que le toca."""
        calculado = self.iva_calculado
        return calculado + self.ajuste_de_iva_para(calculado)

    @property
    def total(self) -> Decimal:
        """Con IVA (y su ajuste de IVA), de lo que sigue pedido (baja si algo vuelve a quedar por
        pedir). `config.pendientes` lo repite en la base para lo por pagar; las pruebas de «Lo por
        pagar» de `config/tests/test_pendientes.py` comparan las dos (ver `compras.pagos`)."""
        return self.subtotal + self.iva

    @property
    def total_al_emitirlo(self) -> Decimal:
        """Con IVA y el ajuste de IVA completo, de lo pedido al emitirlo
        (`RenglonDePedido.cantidad`, que no cambia): lo que valía antes de que algo dejara de
        contar. `total` no lo rebasa."""
        return self.con_iva_de({r.pk: r.cantidad for r in self.renglones.all()})

    @property
    def credito(self) -> str:
        """Sus días de crédito como se leen (`credito_en_palabras`)."""
        return credito_en_palabras(self.dias_de_credito)

    @property
    def rotulo_del_motivo(self) -> str:
        """Cómo se rotula `motivo` en su pantalla: del rechazo, de la cancelación o, en uno
        cerrado con faltante, del cierre."""
        if self.estado == EstadoDePedido.RECHAZADO:
            return "Motivo del rechazo"
        if self.estado == EstadoDePedido.CANCELADO:
            return "Motivo de la cancelación"
        return "Motivo del cierre"

    @property
    def ahorro_de_compra(self) -> Decimal | None:
        """La suma, con signo, del ahorro de compra de sus renglones con costo de Opus (los de la
        bolsa no cuentan); negativo es sobrecosto. None si ninguno lo tiene (uno solo de la
        bolsa): no tiene ahorro, ni en cero. Es un monto: solo para quien ve costos."""
        ahorros = [a for r in self.renglones.all() if (a := r.ahorro_de_compra) is not None]
        return sum(ahorros, Decimal(0)) if ahorros else None

    def con_iva_de(self, cantidades: Mapping[int, Decimal]) -> Decimal:
        """`cantidades` de sus renglones (por pk, en su unidad) a su precio, con su IVA y el
        ajuste de IVA que le toca a ese IVA calculado, cada parte al centavo: lo recibido neto,
        en el cuadre. Sin tope: lo que llegó de más lleva más que el ajuste completo."""
        renglones = self.renglones.all()
        importe = sum((r.importe_de(cantidades[r.pk]) for r in renglones), Decimal(0))
        iva = sum((r.iva_de(cantidades[r.pk]) for r in renglones), Decimal(0))
        return importe + iva + self.ajuste_de_iva_para(iva)


# El tope de largo del SKU (spec #86), en el renglón de pedido y en el recordado.
TOPE_DEL_SKU = 60


class RenglonDePedido(models.Model):
    """Lo que se pide de un renglón de requisición o de un artículo de la bolsa, en la unidad y al
    precio sin IVA de la cotización (copiados: corregir la cotización no cambia el pedido)."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="renglones")
    renglon_de_requisicion = models.ForeignKey(
        RenglonDeRequisicion, on_delete=models.PROTECT, null=True, related_name="pedidos"
    )
    articulo = models.ForeignKey(
        ArticuloDeLaBolsa, on_delete=models.PROTECT, null=True, related_name="pedidos"
    )
    # Sin tope, como la del insumo: la copia al crear el pedido la guarda completa.
    descripcion = models.TextField(help_text="La del insumo o el artículo al crear el pedido.")
    unidad_de_compra = models.ForeignKey(
        UnidadDeCompra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Vacía: en la unidad de Opus (o en la del artículo de la bolsa).",
    )
    unidad = models.CharField(max_length=40)
    factor = _cantidad(null=True, help_text="Unidades de Opus por unidad; vacío en la bolsa.")
    cantidad = _cantidad(
        validators=[MinValueValidator(Decimal("0.0000000001"))], help_text="Pedida al emitir."
    )
    regresada = _cantidad(
        default=Decimal(0),
        editable=False,
        help_text="Lo que dejó de contar en el pedido (faltante, devolución, cancelación, "
        "rechazo). Vuelve a quedar por pedir en su origen, salvo lo que consume su excedente.",
    )
    precio = _monto(
        validators=[MinValueValidator(Decimal("0.0001"))], help_text="Por unidad, sin IVA."
    )
    tasa_de_iva = models.PositiveSmallIntegerField(
        choices=TasaDeIva.choices, default=TasaDeIva.DIECISEIS
    )
    cotizacion = models.ForeignKey(
        Cotizacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    vigencia_de_la_cotizacion = models.DateField(
        "vigencia de la cotización",
        null=True,
        editable=False,
        help_text="La que tenía su cotización al crear el pedido: corregirla después no la cambia. "
        "Vacía si no la dijo o el renglón no tiene cotización.",
    )
    costo_de_opus = models.DecimalField(
        max_digits=24,
        decimal_places=6,
        null=True,
        editable=False,
        help_text="Por unidad de Opus, el de su insumo en la versión vigente del presupuesto de su "
        "partida al crear el pedido; vacío en la bolsa (o si no se supo): no cuenta en el ahorro "
        "de compra.",
    )
    excedente = _cantidad(
        default=Decimal(0),
        editable=False,
        help_text="Su parte del excedente del pedido de su insumo: lo pedido por encima de lo por "
        "pedir de su origen, ya incluido en la cantidad. No aparta nada del origen.",
    )
    motivo_del_excedente = models.TextField(
        "motivo del excedente",
        blank=True,
        editable=False,
        help_text="Por qué se pidió de más su insumo (el mismo en todos sus renglones del pedido). "
        "Vacío sin excedente.",
    )
    sku = models.CharField(
        "SKU",
        max_length=TOPE_DEL_SKU,
        blank=True,
        help_text="La clave con que el proveedor identifica lo que vende (spec #86), copiada al "
        "crear el pedido: el mismo en todos los renglones de su insumo del pedido. Vacío si no "
        "lleva.",
    )

    class Meta:
        ordering = ["pedido", "pk"]
        verbose_name = "renglón de pedido"
        verbose_name_plural = "renglones de pedido"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    renglon_de_requisicion__isnull=False,
                    articulo__isnull=True,
                    factor__isnull=False,
                )
                | models.Q(
                    renglon_de_requisicion__isnull=True, articulo__isnull=False, factor__isnull=True
                ),
                name="renglon_de_pedido_de_requisicion_o_de_la_bolsa",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.descripcion} · {self.cantidad} {self.unidad}"

    @property
    def origen(self) -> RenglonDeRequisicion | ArticuloDeLaBolsa:
        return self.renglon_de_requisicion or self.articulo

    @property
    def insumo(self) -> Insumo | None:
        """None si es de la bolsa (no entra al almacén)."""
        return self.renglon_de_requisicion.insumo if self.renglon_de_requisicion_id else None

    @property
    def cotizacion_vencida(self) -> bool:
        """¿Pasó la vigencia con que se pidió (`vigencia_con_que_se_pidio`)?"""
        return _ya_vencio(self.vigencia_con_que_se_pidio)

    @property
    def vigencia_con_que_se_pidio(self) -> datetime.date | None:
        """La guardada al crear el pedido, no la de hoy de su cotización. Si no se guardó ninguna,
        la de su cotización: no se distingue la que entonces no la dijo de un pedido que se creó
        mientras se desplegaba la columna, y la señal de vencida no debe perderse."""
        if self.vigencia_de_la_cotizacion is None and self.cotizacion is not None:
            return self.cotizacion.vigencia
        return self.vigencia_de_la_cotizacion

    @property
    def comprometida(self) -> Decimal:
        """Lo que sigue pedido: la cantidad menos lo que dejó de contar (`regresada`)."""
        return self.cantidad - self.regresada

    @property
    def apartada(self) -> Decimal:
        """Lo que apartó de su origen al crearse: su cantidad sin su parte del excedente del
        pedido, que no aparta nada."""
        return self.cantidad - self.excedente

    @property
    def vuelta_al_origen(self) -> Decimal:
        """De lo que dejó de contar (`regresada`), lo que volvió a quedar por pedir en su origen:
        primero se consume su excedente y después lo que apartó, así que nunca pasa de lo que
        apartó (`apartada`) ni lo por pedir de lo requisitado."""
        return max(self.regresada - self.excedente, Decimal(0))

    @property
    def su_unidad(self) -> Unidad | None:
        """La unidad en que se pidió (`almacen.unidades.Unidad`); None en la bolsa."""
        return None if self.factor is None else Unidad(self.unidad, self.factor)

    @property
    def cantidad_en_opus(self) -> Decimal | None:
        """Lo que sigue pedido, en unidad de Opus; None si es de la bolsa."""
        unidad = self.su_unidad
        return None if unidad is None else Cantidad(self.comprometida, unidad).en_opus

    @property
    def subtotal(self) -> Decimal:
        return self.importe_de(self.comprometida)

    @property
    def iva(self) -> Decimal:
        return self._iva(self.subtotal)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.iva

    @property
    def a_costo_de_opus(self) -> Decimal | None:
        """Lo que sigue pedido, en unidad de Opus, a su costo de Opus, sin IVA y al centavo. None
        si no tiene costo de Opus (la bolsa)."""
        if self.costo_de_opus is None:
            return None
        return importe_al_centavo(self.cantidad_en_opus, self.costo_de_opus)

    @property
    def ahorro_de_compra(self) -> Decimal | None:
        """Lo que sigue pedido a su costo de Opus menos su importe sin IVA, cada uno al centavo:
        negativo es sobrecosto. None si no tiene costo de Opus (la bolsa)."""
        opus = self.a_costo_de_opus
        return None if opus is None else opus - self.subtotal

    def importe_de(self, cantidad: Decimal) -> Decimal:
        """`cantidad` (en su unidad) a su precio, sin IVA, al centavo."""
        return importe_al_centavo(cantidad, self.precio)

    def iva_de(self, cantidad: Decimal) -> Decimal:
        """El IVA de `cantidad` (en su unidad) a su precio, al centavo, como el del renglón: el
        IVA calculado de lo pedido al crearlo, de lo que sigue pedido o de lo recibido."""
        return self._iva(self.importe_de(cantidad))

    def _iva(self, sin_iva: Decimal) -> Decimal:
        return iva_al_centavo(sin_iva, self.tasa_de_iva)


class SkuRecordado(models.Model):
    """El último SKU escrito para un proveedor, una clave de insumo y la unidad en que se pide
    (spec #86): la unidad, por su nombre normalizado (el del catálogo de unidades, o el de la
    unidad de Opus si se pide en ella), sin su factor, así que corregir el factor de una unidad de
    compra no lo pierde. Como la unidad de compra (ADR 0019), vale en toda obra cuyo insumo tiene
    esa clave y esa unidad de Opus normalizada. No lleva historial ni es único entre insumos. Lo
    guarda y lo lee `compras.skus`."""

    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE, related_name="+")
    clave = models.CharField("clave del insumo", max_length=100)
    unidad_de_opus_normalizada = models.CharField(max_length=40)
    unidad_normalizada = models.CharField(
        max_length=40, help_text="El nombre normalizado de la unidad en que se pide."
    )
    sku = models.CharField("SKU", max_length=TOPE_DEL_SKU)

    class Meta:
        verbose_name = "SKU recordado"
        verbose_name_plural = "SKU recordados"
        constraints = [
            models.UniqueConstraint(
                fields=["proveedor", "clave", "unidad_de_opus_normalizada", "unidad_normalizada"],
                name="sku_recordado_unico_por_proveedor_clave_y_unidad",
            )
        ]

    def __str__(self) -> str:
        return f"{self.sku} ({self.clave} en {self.unidad_normalizada})"


class Transferencia(models.Model):
    """El pago a un proveedor: lo que contabilidad transfirió (fecha, monto, referencia) de una
    empresa a un proveedor; el pago ocurre fuera de la app. Lo que paga va en sus renglones
    (`RenglonDeTransferencia`), que suman su monto. Se registra con `compras.pagos`; el saldo
    por pagar no se guarda: sale de `compras.por_pagar`."""

    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="transferencias")
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.PROTECT, related_name="transferencias"
    )
    fecha = models.DateField()
    monto = _monto(validators=[MinValueValidator(Decimal("0.01"))], help_text="Con IVA.")
    referencia = models.CharField(max_length=100, help_text="De la transferencia o el cheque.")
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["fecha", "pk"]
        verbose_name = "transferencia"
        verbose_name_plural = "transferencias"

    def __str__(self) -> str:
        return f"transferencia {self.referencia} a {self.proveedor} · {fecha(self.fecha)}"


class RenglonDeTransferencia(models.Model):
    """Lo que una transferencia paga de un documento, con IVA: una factura (`factura`) o un
    pedido sin factura (`pedido`: un anticipo o un contado), nunca los dos ni ninguno. El renglón
    de factura no guarda el pedido: lo toma de la factura al leer (`compras.cuadre` dice cuál), así
    que el pago la sigue si se desliga y se vuelve a ligar, y se queda en su último pedido si ya no
    cuenta.

    Los pagos registrados antes de que el pago nombrara facturas son renglones sin factura, cada
    uno el único de su transferencia, con el folio de factura que se les capturó como texto
    (`folio_de_factura`): solo se muestra."""

    transferencia = models.ForeignKey(
        Transferencia, on_delete=models.CASCADE, related_name="renglones"
    )
    factura = models.ForeignKey(
        "Comprobante", on_delete=models.PROTECT, null=True, blank=True, related_name="pagos"
    )
    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, null=True, blank=True, related_name="pagos_sin_factura"
    )
    monto = _monto(validators=[MinValueValidator(Decimal("0.01"))], help_text="Con IVA.")
    folio_de_factura = models.CharField(
        max_length=60,
        blank=True,
        help_text="El folio de factura capturado como texto en un pago sin factura; solo se "
        "muestra.",
    )

    class Meta:
        ordering = ["transferencia", "pk"]
        verbose_name = "renglón de transferencia"
        verbose_name_plural = "renglones de transferencia"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(factura__isnull=False, pedido__isnull=True)
                | models.Q(factura__isnull=True, pedido__isnull=False),
                name="renglon_de_transferencia_de_una_factura_o_de_un_pedido",
            ),
        ]

    def __str__(self) -> str:
        de = self.pedido if self.factura_id is None else self.factura
        return f"pago de {de} · {fecha(self.transferencia.fecha)}"


class Recepcion(models.Model):
    """Lo que llegó de un pedido emitido en una entrega, con la foto de la remisión (en el bucket,
    `archivos`). Se registra con `compras.recepciones`; no se edita ni se borra."""

    pedido = models.ForeignKey(Pedido, on_delete=models.PROTECT, related_name="recepciones")
    foto = models.CharField(
        "foto de la remisión", max_length=300, help_text="Clave del archivo en el bucket."
    )
    remision = models.CharField("número de remisión", max_length=60, blank=True)
    nota = models.TextField(blank=True, help_text="Lo que llegó distinto de lo pedido.")
    recibida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recibida_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pedido", "recibida_en", "pk"]
        verbose_name = "recepción"
        verbose_name_plural = "recepciones"

    def __str__(self) -> str:
        return f"recepción del {self.pedido} ({fecha(self.recibida_en)})"


class RenglonDeRecepcion(models.Model):
    """Lo que llegó de un renglón de pedido, en su unidad. Si es de una requisición, entra al
    almacén (`almacen.libro`, con este renglón como origen); si llegó directo al frente, además
    sale cargado a la partida de su requisición. Lo de la bolsa no entra."""

    recepcion = models.ForeignKey(Recepcion, on_delete=models.CASCADE, related_name="renglones")
    renglon = models.ForeignKey(
        RenglonDePedido, on_delete=models.PROTECT, related_name="recepciones"
    )
    cantidad = _cantidad(
        validators=[MinValueValidator(Decimal("0.0000000001"))],
        help_text="En la unidad del renglón de pedido.",
    )
    directo_al_frente = models.BooleanField(
        default=False,
        help_text="Llegó directo a la obra: entró y salió a la vez, cargado a la partida de "
        "control de su requisición (entrega directa al frente).",
    )

    class Meta:
        ordering = ["recepcion", "pk"]
        verbose_name = "renglón de recepción"
        verbose_name_plural = "renglones de recepción"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="renglon_de_recepcion_positivo"
            ),
            models.UniqueConstraint(
                fields=["recepcion", "renglon"], name="renglon_de_recepcion_unico"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.renglon.descripcion} · {self.cantidad.normalize():f} {self.renglon.unidad}"

    @property
    def cantidad_en_opus(self) -> Decimal | None:
        """Lo que entró al almacén (o directo al frente), como lo registró el libro; None si
        es de la bolsa."""
        unidad = self.renglon.su_unidad
        return None if unidad is None else Cantidad(self.cantidad, unidad).en_opus


class DevolucionAProveedor(models.Model):
    """Material ya recibido que regresa al proveedor, contra una recepción de su pedido. Se
    registra con `compras.devoluciones`; no se edita ni se borra. Lo devuelto sale del almacén
    al costo promedio y deja de contar en el pedido (`RenglonDePedido.regresada`): vuelve a
    quedar por pedir, salvo lo que consume el excedente del renglón
    (`RenglonDePedido.vuelta_al_origen`)."""

    recepcion = models.ForeignKey(Recepcion, on_delete=models.PROTECT, related_name="devoluciones")
    motivo = models.TextField(help_text="Por qué se devuelve (dañado, otra medida…).")
    devuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    devuelta_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["recepcion", "devuelta_en", "pk"]
        verbose_name = "devolución a proveedor"
        verbose_name_plural = "devoluciones a proveedor"

    def __str__(self) -> str:
        return f"devolución del {self.recepcion.pedido} ({fecha(self.devuelta_en)})"


class RenglonDeDevolucion(models.Model):
    """Lo que se devuelve de un renglón de recepción, en la unidad del renglón de pedido. Si es
    de una requisición, sale del almacén (`almacen.libro`, con este renglón como origen)."""

    devolucion = models.ForeignKey(
        DevolucionAProveedor, on_delete=models.CASCADE, related_name="renglones"
    )
    renglon = models.ForeignKey(
        RenglonDeRecepcion, on_delete=models.PROTECT, related_name="devoluciones"
    )
    cantidad = _cantidad(
        validators=[MinValueValidator(Decimal("0.0000000001"))],
        help_text="En la unidad del renglón de pedido.",
    )

    class Meta:
        ordering = ["devolucion", "pk"]
        verbose_name = "renglón de devolución"
        verbose_name_plural = "renglones de devolución"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="renglon_de_devolucion_positivo"
            ),
            models.UniqueConstraint(
                fields=["devolucion", "renglon"], name="renglon_de_devolucion_unico"
            ),
        ]

    def __str__(self) -> str:
        pedido = self.renglon.renglon
        return f"{pedido.descripcion} · {self.cantidad.normalize():f} {pedido.unidad}"


# Facturas de los proveedores.


class TipoDeComprobante(models.TextChoices):
    """El tipo de comprobante del CFDI: el `TipoDeComprobante` de su XML."""

    FACTURA = "I", "Factura"
    EGRESO = "E", "Egreso"
    COMPLEMENTO_DE_PAGO = "P", "Complemento de pago"


class SituacionDeLaFactura(models.TextChoices):
    """Lo que compras decidió de una factura en la bandeja de facturas."""

    POR_LIGAR = "por_ligar", "Por ligar"
    LIGADA = "ligada", "Ligada"
    NO_ES_DE_PEDIDO = "no_es_de_pedido", "No es de pedido"


def _del_cfdi(**opciones):
    """Un monto o una cantidad como viene en el CFDI: hasta 18 enteros y 6 decimales."""
    return models.DecimalField(max_digits=24, decimal_places=6, **opciones)


class Comprobante(ConFechasPuestas):
    """Un CFDI que un proveedor emitió a una empresa del grupo: una factura, un egreso o un
    complemento de pago, con todo lo que trae y su XML original (en el bucket, `archivos`). Se
    sube con `compras.facturas`; lo que trae no se edita.

    La empresa sale de su RFC receptor al subirlo. El proveedor no se guarda: es el que tiene el
    RFC del emisor; solo se sube si es un proveedor validado al que esa empresa le emitió algún
    pedido (ADR 0033).
    Que esté sustituida o que reste de un pedido tampoco: sale de los relacionados al leer.

    Solo una factura tiene situación en la bandeja (por ligar, ligada a un pedido o «no es de
    pedido»); la de un egreso o un complemento de pago queda vacía.
    """

    uuid = models.CharField(
        "UUID", max_length=36, unique=True, help_text="Del timbre fiscal, en mayúsculas."
    )
    tipo = models.CharField(max_length=1, choices=TipoDeComprobante.choices)
    empresa = models.ForeignKey(Empresa, on_delete=models.PROTECT, related_name="comprobantes")
    rfc_emisor = models.CharField("RFC del emisor", max_length=13, db_index=True)
    nombre_emisor = models.CharField(max_length=300)
    serie = models.CharField(max_length=25, blank=True, help_text="Solo para mostrar.")
    folio = models.CharField(max_length=40, blank=True, help_text="Solo para mostrar.")
    fecha_emision = models.DateTimeField(
        help_text="La hora que escribió el emisor, que no trae zona: en la de la app se lee igual."
    )
    fecha_timbrado = models.DateTimeField()
    metodo_pago = models.CharField(max_length=3, blank=True)
    forma_pago = models.CharField(max_length=2, blank=True)
    moneda = models.CharField(max_length=3)
    tipo_cambio = _del_cfdi(null=True, help_text="Vacío si el CFDI no lo trae.")
    subtotal = _del_cfdi()
    descuento = _del_cfdi()
    total = _del_cfdi(help_text="El del CFDI: ya resta lo retenido.")
    trasladados = _del_cfdi(help_text="Impuestos trasladados.")
    retenidos = _del_cfdi(help_text="Impuestos retenidos.")
    sello = models.CharField(max_length=8, help_text="Los 8 últimos caracteres del sello.")
    # La respuesta del SAT a la consulta de estatus. Sin `consultado_en`, «sin consultar».
    estado = models.CharField(max_length=60, blank=True)
    codigo_estatus = models.CharField(max_length=200, blank=True)
    es_cancelable = models.CharField(max_length=60, blank=True)
    estatus_cancelacion = models.CharField(max_length=60, blank=True)
    validacion_efos = models.CharField(max_length=10, blank=True)
    consultado_en = models.DateTimeField(null=True)
    xml = models.CharField(
        "XML original", max_length=300, help_text="Clave del archivo en el bucket."
    )
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    subido_en = models.DateTimeField(auto_now_add=True)
    situacion = models.CharField(
        max_length=20,
        choices=SituacionDeLaFactura.choices,
        blank=True,
        help_text="En la bandeja de facturas; vacía si no es factura.",
    )
    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, null=True, blank=True, related_name="facturas"
    )
    decidida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    decidida_en = models.DateTimeField(null=True)
    # Lo facturado de más que se autorizó de esta factura en su pedido (`compras.facturado_de_mas`):
    # su parte de más completa al autorizar, quién, cuándo y con qué facturas del pedido, las que
    # contaban. Lo que pase de ese monto vuelve a esperar, y todo si una de esas facturas deja de
    # contar. Se borran al dejarla por ligar (desligarla o cancelar su pedido).
    de_mas_autorizado = _del_cfdi(
        verbose_name="facturado de más autorizado",
        null=True,
        editable=False,
        help_text="Su parte de lo facturado de más de su pedido al autorizarla. Vacío: nada.",
    )
    de_mas_autorizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    de_mas_autorizado_en = models.DateTimeField(null=True)
    de_mas_autorizado_con = ArrayField(
        models.PositiveBigIntegerField(),
        null=True,
        editable=False,
        help_text="Las pk de las facturas del pedido que contaban al autorizarla, con la suya.",
    )
    # El último pedido del que se desligó, para el pago que la nombra si ya no cuenta
    # (`compras.cuadre`). Lo escribe `compras.facturas` al quitarle la liga.
    ultimo_pedido = models.ForeignKey(
        Pedido,
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        help_text="El último pedido del que se desligó.",
    )

    class Meta:
        ordering = ["fecha_emision", "pk"]
        verbose_name = "comprobante"
        verbose_name_plural = "comprobantes"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tipo=TipoDeComprobante.FACTURA) & ~models.Q(situacion="")
                | ~models.Q(tipo=TipoDeComprobante.FACTURA) & models.Q(situacion=""),
                name="comprobante_con_situacion_solo_si_es_factura",
            ),
            models.CheckConstraint(
                condition=models.Q(situacion=SituacionDeLaFactura.LIGADA, pedido__isnull=False)
                | ~models.Q(situacion=SituacionDeLaFactura.LIGADA) & models.Q(pedido__isnull=True),
                name="comprobante_ligado_a_un_pedido",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_tipo_display().lower()} {self.folio_mostrado} de {self.nombre_emisor}"

    @property
    def importe_con_iva(self) -> Decimal:
        """Subtotal - descuento + trasladados: el total sin restarle lo retenido."""
        return self.subtotal - self.descuento + self.trasladados

    @property
    def consume_del_pedido(self) -> Decimal:
        """Lo que una factura consume de lo que sigue pedido: su importe con IVA o, si es más, su
        total más lo retenido. Son lo mismo salvo cuando el total trae lo que la app no guarda
        aparte (los impuestos locales): un traslado local también consume del pedido, y una
        retención local no baja lo que consume. Es la única regla de cuánto consume: la leen lo
        facturado del cuadre (`compras.cuadre`) y lo por facturar de lo por pagar
        (`compras.por_pagar`); `consume_del_pedido_en_la_base` es la misma, para sumar en una
        consulta."""
        return max(self.importe_con_iva, self.total + self.retenidos)

    @staticmethod
    def consume_del_pedido_en_la_base() -> Greatest:
        """`consume_del_pedido` como expresión sobre `Comprobante`."""
        return Greatest(
            models.F("subtotal") - models.F("descuento") + models.F("trasladados"),
            models.F("total") + models.F("retenidos"),
        )

    @property
    def sin_consultar(self) -> bool:
        """Su estatus aún no se ha consultado en el SAT, o el SAT no respondió."""
        return self.consultado_en is None

    @property
    def del_sat(self) -> Estatus | None:
        """La última respuesta del SAT; None sin consultar."""
        if self.sin_consultar:
            return None
        return Estatus(
            codigo_estatus=self.codigo_estatus,
            estado=self.estado,
            es_cancelable=self.es_cancelable,
            estatus_cancelacion=self.estatus_cancelacion,
            validacion_efos=self.validacion_efos,
        )

    @property
    def cancelado(self) -> bool:
        """El SAT dice que está cancelado: no cuenta en el cuadre ni se liga. Uno sin consultar
        cuenta como vigente."""
        return self.del_sat is not None and self.del_sat.cancelado

    @property
    def no_encontrado(self) -> bool:
        """El SAT, al consultarlo, no lo encuentra («No Encontrado»). Uno sin consultar no lo
        está: cuenta como vigente."""
        return self.del_sat is not None and self.del_sat.no_encontrado

    @property
    def no_cuenta_en_el_sat(self) -> bool:
        """El SAT lo reporta cancelado o no lo encuentra: no cuenta en el cuadre, no resta ni se
        liga mientras el SAT no lo reconozca. Uno sin consultar sí cuenta, para que una caída del
        SAT no frene los pagos."""
        return self.cancelado or self.no_encontrado

    @property
    def estatus_sin_novedad(self) -> bool:
        """Vigente en el SAT y sin una cancelación pedida: su estatus no hace falta mostrarlo. Uno
        sin consultar no lo está, aunque cuente como vigente en el cuadre."""
        return self.del_sat is not None and self.del_sat.vigente and not self.estatus_cancelacion

    @property
    def emisor_en_el_69b(self) -> bool:
        """El SAT reporta a su emisor en la lista del 69-B (operaciones simuladas)."""
        return self.del_sat is not None and self.del_sat.emisor_en_el_69b

    @property
    def estatus(self) -> str:
        """Su estatus en el SAT, para mostrar: «Sin consultar», o el estado tal como lo dio el SAT
        («Vigente», «Cancelado», «No Encontrado»…), con la cancelación pedida si no está
        cancelado («Vigente · cancelación: en proceso»)."""
        if self.sin_consultar:
            return "Sin consultar"
        texto = self.estado or "Sin estado"
        if self.estatus_cancelacion and not self.cancelado:
            texto += f" · cancelación: {self.estatus_cancelacion.lower()}"
        return texto

    @property
    def folio_mostrado(self) -> str:
        """Como se muestra en pantalla, en los mensajes y en el historial: su serie y su folio
        («A1532») o, si el CFDI no trae ninguno, su UUID."""
        return f"{self.serie}{self.folio}" or self.uuid

    @property
    def antiguedad(self) -> tuple:
        """Su clave para ordenar de la más antigua a la más reciente: por fecha de emisión y, en
        los empates, por fecha de subida y pk. Es la única forma de esa regla: quien ordena
        comprobantes por antigüedad lo hace en memoria, con ella."""
        return (self.fecha_emision, self.subido_en, self.pk)


class CfdiRelacionado(models.Model):
    """Un CFDI al que se refiere un comprobante, con su tipo de relación: el que sustituye (04),
    las facturas que acredita un egreso (01, 03, 07)… Puede no haberse subido."""

    comprobante = models.ForeignKey(
        Comprobante, on_delete=models.CASCADE, related_name="relacionados"
    )
    tipo_relacion = models.CharField(max_length=2)
    uuid = models.CharField("UUID", max_length=36, db_index=True, help_text="En mayúsculas.")

    class Meta:
        ordering = ["comprobante", "pk"]
        verbose_name = "CFDI relacionado"
        verbose_name_plural = "CFDI relacionados"

    def __str__(self) -> str:
        return f"{self.tipo_relacion} {self.uuid}"


class ConceptoDelComprobante(models.Model):
    """Un concepto del CFDI, con sus traslados y retenciones (`ImpuestoDelConcepto`)."""

    comprobante = models.ForeignKey(Comprobante, on_delete=models.CASCADE, related_name="conceptos")
    clave_prod_serv = models.CharField(max_length=8)
    no_identificacion = models.CharField(max_length=100, blank=True)
    cantidad = _del_cfdi()
    clave_unidad = models.CharField(max_length=3)
    unidad = models.CharField(max_length=20, blank=True)
    descripcion = models.TextField()
    valor_unitario = _del_cfdi()
    importe = _del_cfdi(help_text="Cantidad × valor unitario: sin IVA ni descuento.")
    descuento = _del_cfdi()
    objeto_imp = models.CharField("objeto de impuesto", max_length=2)

    class Meta:
        ordering = ["comprobante", "pk"]
        verbose_name = "concepto del comprobante"
        verbose_name_plural = "conceptos del comprobante"

    def __str__(self) -> str:
        return self.descripcion


class ImpuestoDelConcepto(models.Model):
    """Un traslado o una retención de un concepto del CFDI."""

    concepto = models.ForeignKey(
        ConceptoDelComprobante, on_delete=models.CASCADE, related_name="impuestos"
    )
    es_retencion = models.BooleanField(help_text="Una retención; si no, un traslado.")
    base = _del_cfdi()
    impuesto = models.CharField(max_length=3, help_text="001 ISR, 002 IVA, 003 IEPS.")
    tipo_factor = models.CharField(max_length=6, help_text="Tasa, Cuota o Exento.")
    tasa_o_cuota = _del_cfdi(null=True, help_text="Vacía en un traslado exento.")
    importe = _del_cfdi(null=True, help_text="Vacío en un traslado exento.")

    class Meta:
        ordering = ["concepto", "pk"]
        verbose_name = "impuesto del concepto"
        verbose_name_plural = "impuestos del concepto"

    def __str__(self) -> str:
        return f"{'retención' if self.es_retencion else 'traslado'} {self.impuesto}"


class TokenDelScript(models.Model):
    """El token con el que el script de descarga sube facturas sin la sesión de nadie (ADR 0025);
    no sirve para nada más. Hay a lo más uno: lo genera, regenera y revoca el administrador con
    `compras.token_del_script`. Del token se guarda solo su huella."""

    huella = models.CharField(
        max_length=64, unique=True, help_text="SHA-256 del token: el token no se guarda."
    )
    generado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="A su nombre quedan las subidas del script.",
    )
    generado_en = models.DateTimeField(auto_now_add=True)
    usado_en = models.DateTimeField(null=True, help_text="La última vez que el script entró.")

    class Meta:
        verbose_name = "token del script de descarga"
        verbose_name_plural = "tokens del script de descarga"
        constraints = [
            models.UniqueConstraint(models.Value(True), name="un_solo_token_del_script"),
        ]

    def __str__(self) -> str:
        return f"token del script de {self.generado_por}"


class DocumentoPagado(models.Model):
    """Una factura que abona un complemento de pago, con lo pagado y lo que le queda por pagar."""

    comprobante = models.ForeignKey(
        Comprobante, on_delete=models.CASCADE, related_name="documentos_pagados"
    )
    uuid_factura = models.CharField(
        "UUID de la factura", max_length=36, db_index=True, help_text="En mayúsculas."
    )
    parcialidad = models.PositiveIntegerField()
    importe_pagado = _del_cfdi()
    saldo_insoluto = _del_cfdi()

    class Meta:
        ordering = ["comprobante", "pk"]
        verbose_name = "documento pagado"
        verbose_name_plural = "documentos pagados"

    def __str__(self) -> str:
        return f"parcialidad {self.parcialidad} de {self.uuid_factura}"


class ComprobanteSacado(models.Model):
    """Un comprobante que el administrador sacó de la app porque no debió entrar
    (`compras.sacar_comprobantes`): solo su UUID, quién, cuándo y por qué. Su fila, sus conceptos,
    sus relacionados y su XML ya no están. Mientras esté aquí, el script de descarga no lo vuelve
    a subir; el administrador sí puede subirlo a mano, y entonces sale de aquí."""

    uuid = models.CharField(
        "UUID", max_length=36, unique=True, help_text="Del timbre fiscal, en mayúsculas."
    )
    motivo = models.CharField(max_length=300)
    sacado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    sacado_en = models.DateTimeField()

    class Meta:
        ordering = ["sacado_en", "pk"]
        verbose_name = "comprobante sacado"
        verbose_name_plural = "comprobantes sacados"

    def __str__(self) -> str:
        return f"comprobante sacado {self.uuid}"
