"""Configuración de Django para Control de Obra.

Todo lo que cambia entre equipos o ambientes sale de variables de entorno. En local se leen de un
`.env` en la raíz del worktree (no se commitea); las variables ya definidas en el ambiente ganan.
"""

import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def _bool(nombre: str, defecto: bool = False) -> bool:
    valor = os.environ.get(nombre)
    if valor is None:
        return defecto
    return valor.strip().lower() in {"1", "true", "si", "sí", "yes"}


def _lista(nombre: str, defecto: str = "") -> list[str]:
    return [v.strip() for v in os.environ.get(nombre, defecto).split(",") if v.strip()]


def _proxies_de_confianza() -> int:
    """Vacía es como no tenerla. Los settings también los lee el build (`collectstatic`): que falte
    en Render lo dice el web al arrancar (`gunicorn.conf.py`), y un valor que no es un número se
    dice aquí, con lo que hay que poner."""
    valor = os.environ.get("PROXIES_DE_CONFIANZA", "").strip()
    try:
        return int(valor or 0)
    except ValueError:
        raise ImproperlyConfigured(
            f"PROXIES_DE_CONFIANZA vale «{valor}» y debe ser un número entero. En Render pon 2: "
            "Render y su Cloudflare."
        ) from None


DEBUG = _bool("DEBUG")

# Render define RENDER=true en sus servicios (render.yaml): ahí corre obra.example.com.
EN_RENDER = bool(os.environ.get("RENDER"))

SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    if EN_RENDER:
        raise ImproperlyConfigured("Falta la variable de entorno SECRET_KEY.")
    SECRET_KEY = "django-insecure-solo-para-desarrollo-y-pruebas"

ALLOWED_HOSTS = _lista("ALLOWED_HOSTS", "localhost,127.0.0.1")
# El subdominio onrender.com del servicio: los health checks de Render llegan por ahí mientras
# no haya un dominio propio verificado.
if host_de_render := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(host_de_render)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    # Apps del dominio, en el único sentido permitido de dependencias (cada una solo importa
    # de las anteriores). Lo verifica tests/test_arquitectura.py.
    "cuentas",
    "obras",
    "presupuesto",
    "almacen",
    "compras",
    "avance",
    "cobro",
    "subcontratos",
    "programa",
    "nomina",
    "pagos",
    "reportes",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # Con hilos gunicorn no corta una petición lenta: pasado un minuto, la app no guarda más.
    "config.cortes.PlazoDeLaPeticion",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Los permisos de cada usuario se leen una vez por petición, con la vista y su plantilla.
    "cuentas.middleware.PermisosDeLaPeticion",
    # Toda vista pide sesión salvo las marcadas con @login_not_required.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "cuentas.middleware.CambioDeContrasenaObligatorio",
    # Apagado el cobro al cliente, sus pantallas responden 404 (`config.interruptores`).
    "config.interruptores.CobroAlCliente",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "obras.avisos.contexto",
            ],
            # La navegación se arma al pintar `base.html`, con la obra de la vista.
            "libraries": {"navegacion": "config.templatetags.navegacion"},
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Base de datos: Postgres siempre (también en pruebas). Cada worktree usa su propia base con
# POSTGRES_DB=co_t<n>; las pruebas crean test_<POSTGRES_DB>.
# En pruebas, POSTGRES_PRUEBAS_PORT las manda a otro Postgres: en local, el nativo
# (scripts/postgres-de-pruebas.ps1), que responde en una décima del tiempo del de Docker, con su
# propio usuario y clave (POSTGRES_PRUEBAS_USER y POSTGRES_PRUEBAS_PASSWORD), que no es
# superusuario. pytest define PYTEST_VERSION para él y para los procesos que lanza; el servidor de
# desarrollo, con el mismo `.env`, sigue en POSTGRES_PORT con POSTGRES_USER. El CI no las define.
_PUERTO = os.environ.get("POSTGRES_PORT", "5432")
_USUARIO = os.environ.get("POSTGRES_USER", "control_obra")
_CLAVE = os.environ.get("POSTGRES_PASSWORD", "control_obra")
if os.environ.get("PYTEST_VERSION"):
    _PUERTO = os.environ.get("POSTGRES_PRUEBAS_PORT", _PUERTO)
    _USUARIO = os.environ.get("POSTGRES_PRUEBAS_USER") or _USUARIO
    _CLAVE = os.environ.get("POSTGRES_PRUEBAS_PASSWORD") or _CLAVE
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "control_obra"),
        "USER": _USUARIO,
        "PASSWORD": _CLAVE,
        # 127.0.0.1 y no localhost: en Windows localhost intenta IPv6 primero.
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": _PUERTO,
        "CONN_HEALTH_CHECKS": True,
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cuentas y acceso (ADR 0004).
AUTH_USER_MODEL = "cuentas.Usuario"
AUTHENTICATION_BACKENDS = ["cuentas.backends.BackendConBloqueo"]
LOGIN_URL = "cuentas:entrar"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "cuentas:entrar"

# La sesión dura 30 días mientras se use: cada petición la renueva.
SESSION_COOKIE_AGE = int(timedelta(days=30).total_seconds())
SESSION_SAVE_EVERY_REQUEST = True

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]

# Número de proxies de confianza delante de la app (Render, Cloudflare). Con 0 la IP del
# cliente es REMOTE_ADDR; con n>0 se toma la n-ésima desde la derecha de X-Forwarded-For.
PROXIES_DE_CONFIANZA = _proxies_de_confianza()

# El interruptor «Cobro al cliente» (#487): los contratos con el cliente, sus estimaciones y el
# programa de entregas. Apagado salvo que se encienda: `render.yaml` no lo define, así que
# producción queda apagada; las pruebas corren encendidas (`conftest.py`). Qué apaga:
# `config.interruptores`.
COBRO_AL_CLIENTE = _bool("COBRO_AL_CLIENTE")

# Cloudflare R2 (S3 compatible) para fotos (`archivos`). En local, el S3 de Docker o vacío:
# nunca credenciales reales.
R2_ENDPOINT_URL = os.environ.get("R2_ENDPOINT_URL", "")
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "")
R2_BUCKET = os.environ.get("R2_BUCKET", "")

# El navegador sube las fotos directo al bucket y las ve desde ahí (URL firmadas con estilo de
# ruta, así que su origen es el del endpoint).
_partes = urlsplit(R2_ENDPOINT_URL)
ORIGEN_DEL_BUCKET = f"{_partes.scheme}://{_partes.netloc}" if _partes.netloc else ""
_BUCKET = [ORIGEN_DEL_BUCKET] if ORIGEN_DEL_BUCKET else []

# Content Security Policy integrada de Django 6: sin scripts ni estilos en línea.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:", *_BUCKET],
    "connect-src": [CSP.SELF, *_BUCKET],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "object-src": [CSP.NONE],
}

LANGUAGE_CODE = "es-mx"
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Archivos por envío. «Subir facturas» acepta a lo más 20 comprobantes y lo dice con su mensaje
# (`compras.facturas.COMPROBANTES_POR_SUBIDA`); con los 100 de Django, más archivos sueltos darían
# un 400 sin mensaje. Hasta 500, el tope de la subida es el que habla.
DATA_UPLOAD_MAX_NUMBER_FILES = 500

# Campos por envío. Vale para toda petición, también sin sesión: el middleware de CSRF lee el envío
# antes de la vista. Con los 1 000 de Django, una captura llena («Agregar por insumo» con «Lo que
# falta, en todos sus lotes», el pedido nuevo con todo lo por pedir) daría un 400 sin mensaje.
# Hasta 10 000 cabe un envío; lo que pasa de ahí lo avisa la pantalla, contando lo que viaja
# (`compras.campos_por_envio`).
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10_000

# Errores y avisos a la salida estándar: en Render es lo que muestra la pestaña Logs.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"consola": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["consola"], "level": "WARNING"},
    # Un Host ajeno ya recibe un 400; su traceback solo ensucia la bitácora.
    "loggers": {"django.security.DisallowedHost": {"handlers": [], "propagate": False}},
}

if EN_RENDER:
    # WhiteNoise sirve los estáticos de collectstatic (corre en el build), con nombres con hash
    # y comprimidos. En local los sirve runserver.
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }

    # Solo HTTPS. El proxy de Render termina TLS y avisa con X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # Los health checks de Render no dicen si llegan por HTTPS: que no reciban un 301.
    SECURE_REDIRECT_EXEMPT = [r"^salud/$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(timedelta(days=365).total_seconds())
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

    # La lista de precarga de HSTS compromete a todo example.com, no solo a esta app.
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
