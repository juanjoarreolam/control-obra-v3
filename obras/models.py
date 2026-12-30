"""Modelos de obras: la obra, la asignación de roles a usuarios por obra, los avisos y los
maistros mayores."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from cuentas.models import Rol


class DiaDeLaSemana(models.IntegerChoices):
    """Un día de la semana, con el número de `date.weekday()` (lunes = 0)."""

    LUNES = 0, "Lunes"
    MARTES = 1, "Martes"
    MIERCOLES = 2, "Miércoles"
    JUEVES = 3, "Jueves"
    VIERNES = 4, "Viernes"
    SABADO = 5, "Sábado"
    DOMINGO = 6, "Domingo"


class Obra(models.Model):
    """Desarrollo físico contratado. La surte exactamente un almacén, que puede surtir a otras obras
    (`almacen.almacenes`, ADR 0039); de una obra cuelga todo lo demás."""

    nombre = models.CharField(max_length=120, unique=True)
    fecha_de_corte = models.DateField(
        help_text="Desde cuándo se controla en la app. En una obra nueva, el día en que empieza."
    )
    umbral_de_autorizacion = models.DecimalField(
        "umbral de autorización de pedidos",
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal(0))],
        help_text="Un pedido que pasa de este importe requiere autorización de dirección. Cuenta "
        "con IVA de 16 % y sin restar ajustes, junto con los pedidos de la obra al mismo "
        "proveedor de los últimos 7 días.",
    )
    # El % de la bolsa de indirectos (ADR 0030): no es parámetro de control ni de la ficha. Lo fija
    # en la casa de la obra quien tiene «Fijar el % de indirectos» (`obras.indirectos`).
    porcentaje_de_indirectos = models.DecimalField(
        "% de indirectos",
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal(0)), MaxValueValidator(Decimal(100))],
        help_text="De 0 a 100, sobre el importe de Opus de la obra sin la bolsa de la obra.",
    )
    # Ficha de la obra: datos generales, aparte de los parámetros de control de arriba.
    domicilio = models.TextField(
        blank=True, help_text="Dónde está la obra; se propone como lugar de entrega."
    )
    residente = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        help_text="Sale con su teléfono en el PDF de los pedidos de la obra.",
    )
    # La semana de la obra: la aritmética vive en `programa.semanas`; qué impide cambiar su día
    # de inicio, en `obras.ficha`.
    inicio_de_semana = models.PositiveSmallIntegerField(
        "día de inicio de semana",
        choices=DiaDeLaSemana,
        default=DiaDeLaSemana.LUNES,
        help_text="La semana del programa va de este día al anterior de la siguiente.",
    )

    class Meta:
        ordering = ["nombre"]
        verbose_name = "obra"
        verbose_name_plural = "obras"

    def __str__(self) -> str:
        return self.nombre

    @property
    def residente_de_alta(self):
        """El residente de la ficha, si sigue de alta; si no hay o está de baja, `None`. Es el que
        se ofrece como contacto en obra (el PDF de los pedidos). Uno de baja se queda en la ficha
        hasta que alguien elija otro: `tiene_residente_de_baja` lo dice."""
        residente = self.residente
        return residente if residente is not None and residente.is_active else None

    @property
    def tiene_residente_de_baja(self) -> bool:
        """Si la ficha tiene un residente que ya no está de alta: hay que elegir otro."""
        return self.residente_id is not None and self.residente_de_alta is None


class Maistro(models.Model):
    """Maistro mayor: encabeza una cuadrilla de mano de obra propia que la empresa paga cada
    semana (ADR 0015). Es un catálogo de la constructora, sin usuario en la app; está en una o
    varias obras a la vez, sin historial. La baja es lógica: dado de baja ya no se elige, pero
    sus capturas y su nómina se quedan. Su nombre, su categoría y su baja son los mismos en todas
    sus obras: los cambia quien mantiene los maistros en todas ellas. Guarda solo su último cambio,
    con quién y cuándo (`cambiado_por`, `cambiado_en`): vacíos en los que no se han cambiado
    desde que se anota (también en los que se cambiaron antes). Para leerlo y cambiarlo usa
    `obras.maistros`."""

    nombre = models.CharField(max_length=120)
    categoria = models.CharField(
        "categoría", max_length=120, blank=True, help_text="En texto libre, p. ej. «albañil»."
    )
    activo = models.BooleanField(
        default=True, help_text="Dado de baja, ya no se elige al capturar avance ni nómina."
    )
    obras = models.ManyToManyField(Obra, blank=True, related_name="maistros")
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    cambiado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    cambiado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["nombre", "pk"]
        verbose_name = "maistro mayor"
        verbose_name_plural = "maistros mayores"

    def __str__(self) -> str:
        return self.nombre


class Asignacion(models.Model):
    """Un rol de un usuario en una obra o, sin obra, en todas (incluidas las futuras).

    Solo `cuentas.permisos` la interpreta; para leer o cambiar asignaciones usa
    `obras.asignaciones`.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="asignaciones"
    )
    rol = models.ForeignKey(Rol, on_delete=models.PROTECT, related_name="asignaciones")
    obra = models.ForeignKey(
        Obra, on_delete=models.PROTECT, null=True, blank=True, related_name="asignaciones"
    )

    class Meta:
        verbose_name = "asignación de rol"
        verbose_name_plural = "asignaciones de roles"
        constraints = [
            models.UniqueConstraint(
                fields=["usuario", "rol", "obra"],
                nulls_distinct=False,
                name="asignacion_unica_por_usuario_rol_y_obra",
            )
        ]

    def __str__(self) -> str:
        return f"{self.rol} en {self.obra or 'todas las obras'}"


class Aviso(models.Model):
    """Algo que alguien debe saber en una obra (un rechazo, un saldo rebasado…), o fuera de una
    (sin obra: a dirección, que alguien restableció una contraseña, dio o quitó un rol en todas las
    obras, dio de baja a quien tenía Dirección o le agregó una autorización a un rol).

    Se emite y se lee con `obras.avisos`; cada destinatario lo recibe en su bandeja
    (`AvisoRecibido`), con su propia marca de leído. Uno con asunto reemplaza, en la bandeja de
    cada destinatario, al anterior de la obra con ese asunto que aún no leyó. Una emisión puede
    crear dos: uno con enlace, para quienes abren su pantalla, y el mismo sin él, para los demás.
    El que no es de una obra no lleva enlace ni asunto, y lo ve quien tenga algún rol.
    """

    obra = models.ForeignKey(
        Obra,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="avisos",
        help_text="Vacía: no es de una obra.",
    )
    texto = models.TextField()
    enlace = models.CharField(
        max_length=300, blank=True, help_text="Ruta de la app a la que lleva el aviso."
    )
    de = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        related_name="+",
        help_text="Quien hizo lo que generó el aviso (vacío: la app).",
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    asunto = models.CharField(
        max_length=60,
        blank=True,
        help_text="De qué trata, p. ej. «sin programa»: el nuevo reemplaza al anterior sin leer.",
    )

    class Meta:
        ordering = ["-creado_en", "-pk"]
        verbose_name = "aviso"
        verbose_name_plural = "avisos"

    def __str__(self) -> str:
        return self.texto


class AvisoRecibido(models.Model):
    """Un aviso en la bandeja de un usuario."""

    aviso = models.ForeignKey(Aviso, on_delete=models.CASCADE, related_name="recibidos")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="avisos_recibidos"
    )
    leido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "aviso recibido"
        verbose_name_plural = "avisos recibidos"
        constraints = [
            models.UniqueConstraint(fields=["aviso", "usuario"], name="aviso_recibido_una_vez")
        ]

    def __str__(self) -> str:
        return f"{self.aviso} → {self.usuario}"
