"""Modelos de cuentas: usuarios, contratistas, roles, historial de cambios, intentos de entrada y
el registro común de formularios ya enviados.

La asignación de roles a usuarios por obra vive en `obras` (que conoce el modelo `Obra`);
`cuentas.permisos` la lee a través de la fuente que `obras` registra al arrancar.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from cuentas.acciones import ACCIONES_DE_ROL, Accion
from cuentas.fechas import fecha_y_hora


class Contratista(models.Model):
    """Empresa o persona externa con subcontratos o destajos. No tiene usuario en la app
    (ADR 0017); su catálogo lo mantiene quien administra usuarios."""

    nombre = models.CharField(max_length=200, unique=True)
    rfc = models.CharField("RFC", max_length=13, blank=True)
    contacto = models.CharField(max_length=120, blank=True, help_text="A quién buscar.")
    telefono = models.CharField("teléfono", max_length=30, blank=True)
    notas = models.TextField(blank=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "contratista"
        verbose_name_plural = "contratistas"

    def __str__(self) -> str:
        return self.nombre


class UsuarioManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        # El superusuario de consola es el primer administrador de la app.
        extra_fields.setdefault("es_administrador", True)
        return super().create_superuser(username, email, password, **extra_fields)


class Usuario(AbstractUser):
    """Persona de la constructora con inicio de sesión propio (usuario y contraseña); el email
    es opcional. Los contratistas no tienen usuario (ADR 0017).

    Los permisos sobre la app y las obras se preguntan siempre a `cuentas.permisos`.
    """

    es_administrador = models.BooleanField(
        "administrador",
        default=False,
        help_text="Da de alta usuarios, asigna roles y administra obras. "
        "Por sí solo no da acceso a ninguna obra.",
    )
    debe_cambiar_contrasena = models.BooleanField(
        default=False, help_text="Tiene una contraseña temporal que debe cambiar al entrar."
    )
    telefono = models.CharField(
        "teléfono",
        max_length=30,
        blank=True,
        help_text="Sale como contacto en los pedidos que crea.",
    )

    objects = UsuarioManager()

    class Meta:
        ordering = ["username"]
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def __str__(self) -> str:
        nombre = self.get_full_name()
        return f"{nombre} ({self.username})" if nombre else self.username


def _validar_permisos(valor: list[str]) -> None:
    desconocidos = sorted(set(valor) - set(ACCIONES_DE_ROL))
    if desconocidos:
        raise ValidationError(f"Permisos que no se reparten por rol: {', '.join(desconocidos)}.")


class Rol(models.Model):
    """Conjunto de permisos con nombre que un usuario desempeña en una obra o en todas.

    Los roles de serie traen `clave`; los que crea el administrador no. `cuentas.permisos` solo
    reconoce por clave a dirección (ADR 0002).
    """

    nombre = models.CharField(max_length=80, unique=True)
    clave = models.SlugField(max_length=40, unique=True, null=True, blank=True, editable=False)
    permisos = ArrayField(
        models.CharField(max_length=40, choices=Accion.choices),
        default=list,
        blank=True,
        validators=[_validar_permisos],
    )

    class Meta:
        ordering = ["nombre"]
        verbose_name = "rol"
        verbose_name_plural = "roles"

    def __str__(self) -> str:
        return self.nombre


class Cambio(models.Model):
    """Un renglón del historial de cambios: permanente, no se edita ni se borra."""

    cuando = models.DateTimeField(auto_now_add=True, db_index=True)
    quien = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cambios_hechos"
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cambios_recibidos",
        help_text="Usuario afectado, si lo hay.",
    )
    descripcion = models.TextField()
    detalle = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-cuando", "-id"]
        verbose_name = "cambio del historial"
        verbose_name_plural = "historial de cambios"

    def __str__(self) -> str:
        return self.descripcion

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("El historial de cambios no se edita.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("El historial de cambios no se borra.")


class IntentoFallido(models.Model):
    """Un intento fallido de entrada o de «Cambiar contraseña», para el bloqueo por usuario, el
    límite por IP y la cuenta aparte de cada navegador conocido. Se anota antes de revisar la
    contraseña y se borra si acierta (`cuentas.acceso`)."""

    class Pantalla(models.TextChoices):
        ENTRADA = "entrada", "Entrada"
        CAMBIO = "cambio", "Cambiar contraseña"

    usuario = models.CharField(max_length=150, help_text="Usuario tecleado, normalizado.")
    # Con su valor también en la base: mientras se despliega, la versión anterior sigue anotando.
    pantalla = models.CharField(
        max_length=10,
        choices=Pantalla.choices,
        default=Pantalla.ENTRADA,
        db_default=Pantalla.ENTRADA,
        help_text="Cada una cuenta los suyos.",
    )
    ip = models.GenericIPAddressField(null=True, blank=True)
    # Vacío, de un navegador desconocido; si no, el id del navegador conocido desde el que se
    # intentó, que cuenta aparte (`cuentas.acceso.navegador_conocido`). También con su valor en la
    # base, como `pantalla`.
    navegador = models.CharField(
        max_length=32,
        blank=True,
        default="",
        db_default="",
        help_text="El navegador conocido; vacío, uno desconocido.",
    )
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "intento fallido"
        verbose_name_plural = "intentos fallidos"
        indexes = [
            models.Index(fields=["usuario", "-creado"]),
            models.Index(fields=["ip", "-creado"]),
            models.Index(fields=["creado"]),
        ]

    def __str__(self) -> str:
        return f"{self.usuario} desde {self.ip} el {fecha_y_hora(self.creado)}"


class FormularioEnviado(models.Model):
    """Un formulario ya enviado, en el registro común del doble envío (ADR 0032; lo opera solo
    `cuentas.doble_envio`): su token, único en toda la base; el formulario que lo apartó, como
    datos sueltos (su clase y el pk del documento o de la obra de su pantalla); lo que registró su
    primer envío cuando el destino del segundo depende de ello; quién lo mandó y cuándo. No liga
    con llaves a modelos de otras apps ni guarda la dirección a la que lleva. No se limpia: un
    token no caduca por tiempo."""

    token = models.UUIDField(unique=True)
    clase = models.CharField(
        max_length=80, help_text="La clase de formulario, como la da su pantalla: «pedido nuevo»."
    )
    de = models.PositiveBigIntegerField(
        help_text="El pk del documento o de la obra de la pantalla del formulario."
    )
    registrado = models.PositiveBigIntegerField(
        null=True,
        help_text="El pk del documento al que lleva el segundo envío; vacío, a ninguno.",
    )
    enviado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    enviado_en = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "formulario enviado"
        verbose_name_plural = "formularios enviados"

    def __str__(self) -> str:
        return f"{self.clase} de {self.de}: {self.token}"
